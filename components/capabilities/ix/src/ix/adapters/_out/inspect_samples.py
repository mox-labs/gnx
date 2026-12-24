"""Inspect AI's tasks: the ``inspect`` subject, the ``inspect-sample`` probe and the
``inspect-score`` sensor.

**A trial is one sample, run once, by Inspect itself**: ``inspect eval <task> --sample-id <id>
--epochs 1``, as a program in the task's own environment, as k6 is for load. Inspect's own loop
is what is under test, with its solvers, tools, sandboxes and scorers; ix keeps every trial its
own (order, repeats, ``ix stop``) and combines them. ix imports nothing of Inspect.

**The subject offers what is under test** as the facet ``inspect_model``: the model, its roles
and arguments, the solver, the generation settings and the sandbox. The probe adds the task and
the sample, reads the one JSON log Inspect writes, and leaves ``response`` and ``usage`` as an
agent session does, and ``inspect_scores`` (:class:`~ix.extension.InspectScores`).

**The task is read before any sample runs**, in its own environment
(``inspect_side/read_inspect_task.py``), once for a task in a run: which samples it has, what
each asks, and the sandbox each would run in. So a sample that is not there is told by ``ix
plan``; a ``local`` sandbox, which runs what a model wrote on this machine, is refused before
the sample runs unless the subject says ``sandbox: local``; and a trial whose log asks something
else than what was read is the harness's failure, since a task that shuffles samples with no ids
gives another question under the same number each time.

**What a run does is in its file.** Every ``INSPECT_EVAL_*`` variable sets an option of ``inspect
eval`` (a model, a limit), so none reaches it, from this process or from the ``.env`` file
Inspect reads by itself.

**Whose failure.** The solver raising is the subject's, and so is a sample stopped at a limit
with nothing scored; one stopped at a limit and scored is an observation, with ``stop`` in its
usage. Everything else is the harness's: Inspect or the task that would not start, a sandbox that
did not come up, a scorer that raised, a call to a model provider that failed (Inspect does not
say whether the provider or the request was at fault), a trial past its time.

**A model that grades is a judge.** A scorer is read into ``judged_*`` metrics, which never
decide, unless it is one of Inspect's that call no model or the sensor says ``judged: false``;
and the log shows which models a scorer called, so one that called a model is never read as if
it had not; a call made while scoring, in no scorer that gave a score, counts for each that did.
Without a ``grader`` role Inspect lets the model under test grade itself, and that reading is
refused.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from contextlib import asynccontextmanager
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Self

from gnx.config import Config
from pydantic import AfterValidator, Field, model_validator

from ix.adapters._out.evaluators import READS_NO_SPANS, EvaluatorConfig
from ix.adapters._out.inspect_side.read_inspect_task import digest_of
from ix.adapters._out.processes import run_to_end, startable, without_secrets
from ix.extension import (
    Duration,
    Files,
    HarnessError,
    InspectScore,
    InspectScores,
    LeftOut,
    Requirement,
    Response,
    Sensed,
    SubjectError,
    Target,
    Text,
    TrialError,
    Usage,
    Within,
    misfit,
    placeholders,
    problem,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Collection, Mapping, Sequence

    from gnx.problems import Problem

    from ix.extension import Facet, Interaction, Launcher, Surroundings

READER = Path(__file__).resolve().parent / "inspect_side" / "read_inspect_task.py"

#: The provider of Inspect's mock model, whose replies are canned: a stand-in.
MOCK = "mockllm/"

#: The role a model-graded scorer asks for.
GRADER = "grader"

#: Inspect's scorers that call no model.
DETERMINISTIC = frozenset(
    {"answer", "choice", "exact", "f1", "includes", "match", "math", "pattern"}
)
#: Inspect's scorers that call one.
MODEL_GRADED = frozenset({"model_graded_fact", "model_graded_qa"})

#: The metrics of a scorer that are its mean over samples, or that mean's spread, which ix's
#: own say of the trials; any other is over a whole dataset.
_OVER_TRIALS = frozenset(
    {"accuracy", "mean", "bootstrap_stderr", "ci", "ci_wilson", "std", "stderr", "var"}
)

#: Time allowed for a task to load, and for Inspect to start and bring a sandbox up.
READ_S = 300.0
START_S = 300.0
#: How long Inspect has to bring its sandbox down when it is stopped early: it does on Ctrl-C,
#: and not when it is terminated.
TEARDOWN_S = 60.0

_AMBIENT = "INSPECT_EVAL_"


def _without_retries(value: dict[str, Any]) -> dict[str, Any]:
    if "max_retries" in value:
        raise ValueError("max_retries is an option of its own, beside generate: write it there")
    return value


def _one_id(value: str) -> str:
    if not value or set(value) & set(",*?[]"):
        raise ValueError(
            f"{value!r} is not one sample's whole id: Inspect reads a comma in it as a list of "
            "ids, and * ? [ ] as a pattern, so it could run more samples than one"
        )
    return value


class InspectConfig(Config):
    """The ``inspect`` subject's options, and the facet ``inspect_model``."""

    model: str = Field(
        description="the model, as Inspect names it (anthropic/claude-sonnet-4-5). There is no "
        "default, so a model provider is never called implicitly; mockllm/model is Inspect's "
        "mock, whose replies are canned"
    )
    model_args: dict[str, Any] = Field(
        default={}, description="the model provider's own arguments, as Inspect takes them (-M)"
    )
    model_base_url: str | None = Field(
        default=None, description="the provider's address, in place of its own"
    )
    model_roles: dict[str, str | dict[str, Any]] = Field(
        default={},
        description="the model of each named role: {grader: openai/gpt-5}. A scorer that asks a "
        "model to grade uses grader; with none, Inspect lets the model under test grade itself, "
        "and that reading is refused",
    )
    solver: Annotated[str | None, LeftOut("the task's own solver")] = Field(
        default=None,
        description="a solver in place of the task's own, as Inspect names it: solvers.py@react, "
        "relative to the probe's cwd",
    )
    solver_args: dict[str, Any] = Field(default={}, description="the solver's arguments")
    generate: Annotated[dict[str, Any], AfterValidator(_without_retries)] = Field(
        default={},
        description="Inspect's generation settings, by its names: {temperature: 0, max_tokens: "
        "1024}. ix adds seed, drawn from the trial's (a provider that takes no seed ignores it), "
        "unless it is given",
    )
    max_retries: int = Field(
        default=5,
        ge=0,
        description="how many times Inspect makes a failed call to a model again; left to itself "
        "it tries without end",
    )
    sandbox: Annotated[
        str | None, LeftOut("the sandbox the task or its sample names; local is refused")
    ] = Field(
        default=None,
        description="the sandbox samples run in, in place of the one the task names (docker, "
        "docker:compose.yaml). local runs what the model writes on this machine, and is allowed "
        "only when it is written here",
    )
    files: Annotated[tuple[str, ...], Files()] = Field(
        default=(),
        description="the files that hold the solver, relative to the experiment: digested as "
        "what was tested",
    )

    @model_validator(mode="after")
    def _arguments_have_a_solver(self) -> Self:
        if self.solver_args and self.solver is None:
            raise misfit(
                "solver_args",
                "they are the arguments of a solver, and none is named: name the solver, or "
                "remove solver_args",
            )
        return self


class InspectSampleConfig(Config):
    """The ``inspect-sample`` probe's options."""

    task: str = Field(
        description="the task, as Inspect names it: arith.py@sums, relative to cwd, or "
        "inspect_evals/gsm8k"
    )
    task_args: dict[str, Any] = Field(default={}, description="the task's arguments")
    sample: Annotated[Text, AfterValidator(_one_id)] = Field(
        description="the id of one sample, whole; a comma or a pattern (* ? [ ]), which Inspect "
        "reads as several, is refused. A sample with no id has its number, from 1"
    )
    sample_digest: Annotated[
        str | None,
        LeftOut("the sample as the task holds it when the run starts, the same for every trial"),
    ] = Field(
        default=None,
        description="the digest of what the sample asks (sha256:...), as `ix plan` prints it, to "
        "pin it across runs; a sample that differs is refused",
    )
    python: Annotated[str | None, Within("cwd"), LeftOut("that of the inspect on PATH")] = Field(
        default=None,
        description="the Python of the environment that has the task and Inspect: on PATH, or a "
        "path relative to cwd (.venv/bin/python)",
    )
    cwd: str = Field(
        default=".", description="the directory Inspect runs in, relative to the experiment"
    )
    timeout: Duration = Field(
        default=600.0,
        description="the sample's time limit, which Inspect enforces unless the task sets a "
        "shorter one: a sample that reaches it is scored as it stands and reads hit_limit. "
        "Inspect has half as long again to score, and five minutes to start",
    )
    files: Annotated[tuple[str, ...], Files()] = Field(
        default=(),
        description="the files that hold the task and its data, relative to the experiment: "
        "digested as what was asked",
    )

    def interpreter(self) -> str:
        """The task's Python, from anywhere. Raises :class:`HarnessError` (``tool_missing``)
        when none is named and ``inspect`` is not on PATH."""
        if self.python is not None:
            named = Path(self.python).name == self.python
            return self.python if named else str(Path(self.cwd, self.python))
        found = shutil.which("inspect")
        if found is None:
            raise HarnessError("tool_missing", "inspect is not on PATH, and no python is named")
        return str(Path(found).resolve().parent / "python")

    def limit_s(self) -> float:
        """How long Inspect may run: the sample's time, half of it again, which Inspect allows
        for scoring, and its start."""
        return self.timeout * 1.5 + START_S


class InspectScoreConfig(Config):
    """The ``inspect-score`` sensor's options."""

    scorer: Annotated[str | None, LeftOut("the sample's only scorer")] = Field(
        default=None,
        description="the scorer, by the name Inspect gives it. answer, choice, exact, f1, "
        "includes, match, math and pattern call no model; any other is read as judged",
    )
    judged: Annotated[
        bool | None, LeftOut("judged, unless scorer is one of Inspect's that call no model")
    ] = Field(
        default=None,
        description="whether a model produces the score: false for a scorer of your own that "
        "calls none. The log shows what a scorer called, so one that called a model is refused "
        "all the same",
    )
    pass_at: float = Field(
        default=1.0,
        description="the score at which the sample passed: C is 1, P is 0.5, I and N are 0, and "
        "a number is itself",
    )

    @property
    def by_a_model(self) -> bool:
        return self.scorer not in DETERMINISTIC if self.judged is None else self.judged


# --- the subject ---


class InspectSubject:
    """What runs a sample: see the module docstring. It starts nothing itself.

    A :class:`~ix.extension.Review`: what this subject cannot give the sensors and probes beside
    it. A :class:`~ix.extension.ModelCalls`: one session a trial, and one judge's run when a
    grader is named; none on Inspect's mock model."""

    def __init__(self, config: InspectConfig) -> None:
        self._config = config

    def review(self, around: Surroundings) -> list[Problem]:
        return [
            problem(
                around.path,
                kind="type_unfit",
                message=f"{sensor.config.evaluator} reads the spans of a session in ix's own "
                "process, and Inspect runs in one of its own, so it would have none to read",
                fix="read the trial with inspect-score, tool-usage or an evaluator that reads no "
                "spans, or put an agent-session under test",
                got=sensor.config.evaluator,
            )
            for sensor in around.sensors
            if isinstance(sensor.config, EvaluatorConfig)
            and sensor.config.evaluator not in READS_NO_SPANS
        ]

    def model_calls(self) -> int:
        grader = self._config.model_roles.get(GRADER)
        named = grader.get("model", "") if isinstance(grader, dict) else grader
        return sum(1 for m in (self._config.model, named) if m and not str(m).startswith(MOCK))

    @asynccontextmanager
    async def reach(self, name: str, *, base: str) -> AsyncIterator[Target]:
        yield Target(
            subject=name,
            facets={"inspect_model": self._config},
            simulated=self._config.model.startswith(MOCK),
        )


# --- the probe ---


@cache
def _held(interpreter: str, cwd: str, task: str, arguments: str, changed: int) -> dict[str, Any]:
    """What ``task`` holds, read once in its own environment (the ``interpreter``'s), until its
    file has ``changed``. Raises :class:`HarnessError` when it cannot be read."""
    with tempfile.TemporaryDirectory(prefix="ix-inspect-") as scratch:
        read = Path(scratch, "task.json")
        try:
            ran = subprocess.run(
                [interpreter, str(READER), str(read)],
                cwd=cwd,
                env=_environment(cwd),
                input=json.dumps({"task": task, "task_args": json.loads(arguments)}),
                capture_output=True,
                text=True,
                timeout=READ_S,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise HarnessError("task_unread", f"{task}: {error}") from error
        if ran.returncode != 0 or not read.is_file():
            said = without_secrets((ran.stderr.strip().splitlines() or ["no reason"])[-1])
            raise HarnessError("task_unread", f"{task} could not be loaded: {said}")
        found: dict[str, Any] = json.loads(read.read_text(encoding="utf-8"))
        return found


class InspectSampleProbe:
    """One sample, run once: see the module docstring. A :class:`~ix.extension.Preflight`: the
    task's Python starts, and Inspect loads the task there and finds the sample in it."""

    def __init__(self, config: InspectSampleConfig, launcher: Launcher) -> None:
        self._config = config
        self._launcher = launcher

    def requirements(self, *, base: str) -> list[Requirement]:
        config = self._config
        if placeholders(dict(config)):
            return []
        program = startable(config.python or "inspect", base=base, cwd=config.cwd)
        assert program is not None  # no placeholder is left
        if not program.holds:
            fix = "install Inspect in the task's environment (`uv pip install inspect-ai`), and "
            fix += "name its Python as python (.venv/bin/python, relative to cwd)"
            return [Requirement(need=program.need, holds=False, why=program.why, fix=fix)]
        config = config.model_copy(update={"cwd": str(Path(base, config.cwd))})
        why, held = "", ""
        try:
            sample = _sample(config)
            held = f" (sandbox {sample['sandbox'] or 'none'}, sample_digest {sample['digest']})"
        except HarnessError as error:
            why = str(error)
        return [
            program,
            Requirement(
                need=f"Inspect loads {config.task} and finds sample {config.sample} in it{held}",
                holds=not why,
                why=why,
                fix="load it by hand in the task's environment, `inspect eval <task> --sample-id "
                "<id> --model mockllm/model`, and correct what it names"
                if why
                else "",
            ),
        ]

    def budget_s(self) -> float:
        # Past Inspect's own limit, by the time it has to bring a sandbox down.
        return self._config.limit_s() + TEARDOWN_S + 30

    async def apply(self, target: Target, *, seed: int) -> dict[str, Facet]:
        config = self._config
        under: InspectConfig = target.facets["inspect_model"]
        sample = await asyncio.to_thread(_sample, config)
        task = _task(config)
        _refuse_local(under, sample["sandbox"])
        with tempfile.TemporaryDirectory(prefix="ix-inspect-") as scratch:
            logs = Path(scratch, "logs")
            ended = await run_to_end(
                self._launcher,
                [
                    *(config.interpreter(), "-m", "inspect_ai", "eval", config.task),
                    *_arguments(config, under, task, Path(scratch), seed=seed),
                    *("--log-dir", str(logs)),
                ],
                cwd=config.cwd,
                env=_environment(config.cwd),
                timeout_s=config.limit_s(),
                interrupt_s=TEARDOWN_S,
            )
            found = sorted(logs.glob("*.json")) if logs.is_dir() else []
            if len(found) != 1:
                said = without_secrets((ended.stderr or ended.stdout).strip()[-600:])
                raise HarnessError(
                    "tool_failed",
                    f"inspect exited {ended.code} and wrote {len(found)} logs, not one: {said}",
                )
            log = json.loads(found[0].read_text(encoding="utf-8"))
        ran = one_sample(log, config.sample, sample)
        for held in (ran, log["eval"]):  # what it ran in, whatever was read of the task
            _refuse_local(under, (held.get("sandbox") or {}).get("type"))
        return read_sample(
            log,
            ran,
            under,
            sample["digest"],
            reducers=task["reducers"],
            simulated=target.simulated,
        )


def _task(config: InspectSampleConfig) -> dict[str, Any]:
    """What the probe's task holds."""
    file = Path(config.cwd, config.task.partition("@")[0])
    changed = file.stat().st_mtime_ns if file.is_file() else 0
    arguments = json.dumps(config.task_args, sort_keys=True)
    return _held(config.interpreter(), config.cwd, config.task, arguments, changed)


def _sample(config: InspectSampleConfig) -> dict[str, Any]:
    """What was read of the probe's sample. Raises :class:`HarnessError` for one the task does
    not have, and for one that asks something else than ``sample_digest`` pins."""
    samples = _task(config)["samples"]
    if config.sample not in samples:
        some = ", ".join(list(samples)[:5])
        raise HarnessError(
            "no_sample",
            f"{config.task} has no sample {config.sample}; it has {len(samples)}: {some}",
        )
    sample: dict[str, Any] = samples[config.sample]
    if config.sample_digest not in (None, sample["digest"]):
        raise HarnessError(
            "sample_changed",
            f"sample {config.sample} of {config.task} asks something else than sample_digest "
            f"pins: it is {sample['digest']}",
        )
    return sample


def _refuse_local(under: InspectConfig, sandbox: str | None) -> None:
    """Raise :class:`HarnessError` when a sample's own sandbox is ``local`` and the subject names
    none."""
    if under.sandbox is None and sandbox == "local":
        raise HarnessError(
            "sandbox_local",
            "the sample runs in Inspect's local sandbox, which runs what the model wrote on this "
            "machine: name another as the subject's sandbox (docker), or write sandbox: local "
            "there to allow it",
        )


def _environment(cwd: str) -> dict[str, str]:
    """This process's environment without a variable that sets an option of ``inspect eval``.
    One a ``.env`` file sets (Inspect reads the nearest from ``cwd`` up) is set to nothing,
    which that file does not replace and Inspect reads as not given."""
    kept = {name: value for name, value in os.environ.items() if not name.startswith(_AMBIENT)}
    folder = Path(cwd).resolve()
    for near in (folder, *folder.parents):
        file = near / ".env"
        if file.is_file():
            text = file.read_text(encoding="utf-8", errors="replace")
            names = re.findall(rf"^\s*(?:export\s+)?({_AMBIENT}\w+)\s*=", text, re.MULTILINE)
            return kept | dict.fromkeys(names, "")
    return kept


def _arguments(
    config: InspectSampleConfig,
    under: InspectConfig,
    task: Mapping[str, Any],
    scratch: Path,
    *,
    seed: int,
) -> list[str]:
    """The options of ``inspect eval`` for one sample run once, each mapping as a JSON file."""

    def written(flag: str, values: Mapping[str, Any]) -> list[str]:
        if not values:
            return []
        file = scratch / f"{flag.strip('-')}.json"
        file.write_text(json.dumps(values), encoding="utf-8")
        return [flag, str(file)]

    def given(flag: str, value: str | None) -> list[str]:
        return [] if value is None else [flag, value]

    own = task["time_limit"]
    time_limit = config.timeout if own is None else min(own, config.timeout)
    generate = {
        "max_retries": under.max_retries,
        "seed": seed % (2**31 - 1) + 1,
        **under.generate,
    }
    roles = [
        ["--model-role", f"{role}={model if isinstance(model, str) else json.dumps(model)}"]
        for role, model in under.model_roles.items()
    ]
    return [
        *("--sample-id", config.sample, "--epochs", "1", "--no-epochs-reducer"),
        *("--model", under.model),
        *given("--model-base-url", under.model_base_url),
        *written("--model-config", under.model_args),
        *(part for role in roles for part in role),
        *given("--solver", under.solver),
        *written("--solver-config", under.solver_args),
        *written("--task-config", config.task_args),
        *written("--generate-config", generate),
        *given("--sandbox", under.sandbox),
        *("--time-limit", str(max(1, math.ceil(time_limit)))),
        *("--log-format", "json", "--display", "none", "--ctl-server", "false"),
    ]


# --- reading a log ---


def one_sample(log: Mapping[str, Any], asked: str, held: Mapping[str, Any]) -> dict[str, Any]:
    """The one sample a log holds, once it is the one asked for, asks what the task ``held``
    beforehand, and was run to its end. Raises :class:`HarnessError` or :class:`SubjectError`
    when it was not (whose: the module's docstring)."""
    samples = log.get("samples") or []
    if len(samples) != 1 or str(samples[0]["id"]) != asked:
        ids = ", ".join(str(sample["id"]) for sample in samples) or "none"
        why = str((log.get("error") or {}).get("message", ""))
        raise HarnessError(
            "not_one_sample",
            f"Inspect was asked for sample {asked} and ran {ids}"
            + (f": {without_secrets(why)}" if why else ""),
        )
    sample: dict[str, Any] = samples[0]
    # As it was when it began: a solver may write to the metadata the log ends with.
    began = next((e["sample"] for e in sample["events"] if e["event"] == "sample_init"), None)
    if began is None:
        raise _errored(sample)
    found = digest_of(began, sample.get("attachments"), held.get("addresses", ()))
    if found != held["digest"]:
        raise HarnessError(
            "sample_changed",
            f"sample {asked} asked something else than when the task was read ({found}, not "
            f"{held['digest']}): give the samples ids, seed the shuffle, or leave out of its "
            "metadata what changes at each load",
        )
    if sample.get("error"):
        raise _errored(sample)
    if log.get("status") != "success":
        raise HarnessError("tool_failed", f"Inspect's log ends as {log.get('status')}")
    if sample.get("limit") and not sample.get("scores"):
        raise SubjectError("limit", f"stopped at its {sample['limit']['type']} limit, unscored")
    return sample


def _errored(sample: Mapping[str, Any]) -> TrialError:
    """Whose failure an errored sample is, by where its events stop. A failed call to a model
    ended it when the error is the call's own, or was raised while handling another."""
    error = sample.get("error") or {}
    message, trace = str(error.get("message", "")), str(error.get("traceback", ""))
    said = without_secrets(message)[:600]
    begun = {event.get("type") for event in sample["events"] if event["event"] == "span_begin"}
    called = [event for event in sample["events"] if event["event"] == "model"]
    failed = called[-1].get("error") if called else None
    if "scorers" in begun:
        return HarnessError("scorer_failed", f"scoring failed: {said}")
    if failed and (failed == message or "above exception" in trace):
        return HarnessError("model_call_failed", f"a call to {called[-1]['model']} failed: {said}")
    if "solver" in begun:
        return SubjectError("solver_failed", f"the solver raised: {said}")
    return HarnessError("sample_failed", f"the sample could not be set up: {said}")


def _scorers(events: Sequence[Mapping[str, Any]]) -> list[tuple[str | None, Mapping[str, Any]]]:
    """Each model call, with the name of the span it was made in while scoring, a scorer's
    unless it was made beside them; None for the subject's."""
    spans = {event["id"]: event for event in events if event["event"] == "span_begin"}

    def inside(span: str | None) -> str | None:
        while span is not None and (begun := spans.get(span)) is not None:
            if begun.get("type") in ("scorer", "scorers"):
                return str(begun["name"])
            span = begun.get("parent_id")
        return None

    return [(inside(event.get("span_id")), event) for event in events if event["event"] == "model"]


def read_sample(
    log: Mapping[str, Any],
    sample: Mapping[str, Any],
    under: InspectConfig,
    digest: str,
    *,
    reducers: Sequence[str],
    simulated: bool,
) -> dict[str, Facet]:
    """The facets a sample leaves: ``response``, ``usage`` (the subject's calls alone, never a
    grader's) and ``inspect_scores``."""
    calls = _scorers(sample["events"])
    own = [call for scorer, call in calls if scorer is None]
    used = [(call.get("output") or {}).get("usage") or {} for call in own]
    scores = sample.get("scores") or {}
    subjects = {under.model, *(str(call["model"]) for call in own)}

    def total(key: str) -> int:
        return sum(int(usage.get(key) or 0) for usage in used)

    asked_for = [
        {"name": call["function"], "input": call.get("arguments") or {}}
        for message in sample["messages"]
        if message["role"] == "assistant"
        for call in message.get("tool_calls") or ()
    ]
    tokens_input = sum(
        total(key)
        for key in ("input_tokens", "input_tokens_cache_read", "input_tokens_cache_write")
    )
    costs = [found["total_cost"] for found in used if found.get("total_cost") is not None]
    asked = sample["input"]
    prompt = asked if isinstance(asked, str) else "\n".join(str(m.get("content")) for m in asked)
    return {
        "response": Response(
            prompt=prompt,
            text=(sample.get("output") or {}).get("completion", ""),
            tool_calls=tuple(asked_for),
        ),
        "usage": Usage(
            runtime="inspect_ai",
            version=log["eval"]["packages"].get("inspect_ai", ""),
            model=under.model,
            tokens_input=tokens_input,
            tokens_output=total("output_tokens"),
            tokens_total=tokens_input + total("output_tokens"),
            cache_read_tokens=total("input_tokens_cache_read"),
            cache_write_tokens=total("input_tokens_cache_write"),
            cost_usd=sum(costs) if costs else None,
            duration_ms=float(sample.get("working_time") or sample.get("total_time") or 0) * 1000,
            turns=len(own),
            tool_calls=len(asked_for),
            stop=f"{limit['type']}_limit" if (limit := sample.get("limit")) else "completed",
            simulated=simulated,
        ),
        "inspect_scores": InspectScores(
            sample_digest=digest,
            scorers={
                name: _score(
                    score,
                    [
                        str(call["model"])
                        for scorer, call in calls
                        if scorer == name or (scorer is not None and scorer not in scores)
                    ],
                    () if GRADER in under.model_roles else subjects,
                )
                for name, score in scores.items()
            },
            aggregates=(*(r for r in reducers if r != "mean"), *_over_a_dataset(log)),
        ),
    }


def _score(
    score: Mapping[str, Any], graded_by: Sequence[str], subjects: Collection[str]
) -> InspectScore:
    """One scorer's score. ``subjects`` are the models that would grade themselves."""
    value = score.get("value")
    none = value is None or (isinstance(value, float) and not math.isfinite(value))
    why = str(score.get("reason") or score.get("explanation") or "no reason given")[:600]
    return InspectScore(
        value=None if none else value,
        unscored=f"its value is {value} ({why})" if none else "",
        answer=score.get("answer"),
        explanation=score.get("explanation"),
        graded_by=tuple(dict.fromkeys(graded_by)),
        self_graded=not set(graded_by).isdisjoint(subjects),
    )


def _over_a_dataset(log: Mapping[str, Any]) -> list[str]:
    """Each metric of the task's scorers that is over a whole dataset."""
    declared = [
        metric["name"].rpartition("/")[2]
        for scorer in log["eval"].get("scorers") or ()
        for metric in (scorer.get("metrics") or ())
        if isinstance(metric, dict) and "name" in metric
    ]
    return [name for name in dict.fromkeys(declared) if name not in _OVER_TRIALS]


# --- the sensor ---


def _number(value: Any) -> float:
    """A score as Inspect's own ``value_to_float`` reads it. Raises :class:`ValueError` for one
    that is no finite number, which Inspect counts as 0 or as itself and is no reading here."""
    known = {"C": 1.0, "P": 0.5, "I": 0.0, "N": 0.0}
    said = {"yes": 1.0, "true": 1.0, "no": 0.0, "false": 0.0}
    if isinstance(value, str):
        value = known.get(value, said.get(value.lower(), value))
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = math.nan
    if math.isfinite(number):
        return number
    raise ValueError(
        f"the score is {str(value)[:200]!r}, which is no single number: score one with a scorer "
        "that gives a number, a truth value, or C, P, I or N"
    )


class InspectScoreSensor:
    """One scorer's reading of the sample: whether it passed (the score reached ``pass_at``)
    and the score as a number, as ``judged_*`` when a model produces it.

    A :class:`~ix.extension.Review`: a metric this scorer never gives, and a scorer known to
    call a model that is said not to."""

    def __init__(self, config: InspectScoreConfig) -> None:
        self._config = config

    def review(self, around: Surroundings) -> list[Problem]:
        config = self._config
        if config.scorer in MODEL_GRADED and not config.by_a_model:
            return [
                problem(
                    f"{around.path}.judged",
                    kind="judged_gate",
                    message=f"{config.scorer} calls a model, so its score is a model's",
                    fix="remove judged, and read judged_inspect_passed or judged_inspect_score",
                    got=False,
                )
            ]
        given = _given(config)
        how = "a model's, or not known to be otherwise" if config.by_a_model else "no model's"
        return [
            problem(
                f"{around.path}.scorer" if config.scorer else around.path,
                kind="metric_unprovided",
                message=f"{config.scorer or 'an unnamed scorer'} is read as {how}, so it gives "
                f"{' and '.join(given)}, not {metric}",
                fix=f"name {' or '.join(given)}"
                + (
                    "; or name the scorer (match, includes), or write judged: false for one of "
                    "your own that calls no model"
                    if config.by_a_model
                    else ""
                ),
                allowed=given,
                got=metric,
            )
            for sensor in around.sensors
            if isinstance(sensor.config, InspectScoreConfig)
            for metric in sensor.metrics
            if metric.removeprefix("judged_").startswith("inspect_")
            and metric not in (*given, "inspect_aggregated")
        ]

    def watch(self, target: Target) -> None:
        return None

    async def sense(self, interaction: Interaction, *, truth: Mapping[str, Any]) -> Sensed:
        config = self._config
        found = InspectScores.of(interaction)
        name = config.scorer or (next(iter(found.scorers)) if len(found.scorers) == 1 else None)
        score = found.scorers.get(name) if name is not None else None
        if score is None:
            raise ValueError(
                f"no one scorer to read: the sample was scored by "
                f"{', '.join(found.scorers) or 'none'}, and the sensor names {config.scorer}"
            )
        if score.self_graded:
            raise ValueError(
                f"{name} was graded by the model under test: name a grader as the subject's "
                "model_roles, {grader: <provider/model>}"
            )
        if score.graded_by and not config.by_a_model:
            raise ValueError(
                f"{name} called {', '.join(score.graded_by)}, so its score is a model's: read "
                f"{' or '.join(_given(InspectScoreConfig(scorer=name, judged=True)))}"
            )
        if score.value is None:
            raise ValueError(f"{name} gave no score: {score.unscored}")
        number = _number(score.value)
        passed, scored = _given(config)
        return Sensed(
            values={
                passed: number >= config.pass_at,
                scored: number,
                "inspect_aggregated": bool(found.aggregates),
            },
            detail={
                "scorer": name,
                "value": score.value,
                "answer": score.answer,
                "explanation": without_secrets((score.explanation or "")[:2000]),
                "graded_by": list(score.graded_by),
                "aggregates": list(found.aggregates),
            },
        )


def _given(config: InspectScoreConfig) -> tuple[str, str]:
    prefix = "judged_" if config.by_a_model else ""
    return f"{prefix}inspect_passed", f"{prefix}inspect_score"
