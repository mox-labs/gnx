"""Agent sessions over matrix's agent runtimes: the ``agent-session`` subject, and the
``prompt`` probe, which puts a prompt to whatever answers it.

**A trial is one fresh session in a working directory of its own.** Reaching an
``agent-session`` subject makes a new temporary directory outside the experiment, copies the
subject's ``fixtures`` into it and its ``skills`` to where its runtime says a session finds
them (``skills_dir``: claude-sdk's ``.claude/skills``), runs its ``setup`` command there, and
opens a
:class:`Session`: an agent definition and the runtime that will play it, nothing started yet.
The target carries the session's handle (``respondent``) and its directory (``workdir``),
never the session itself; the ``prompt`` probe looks it up by its handle in the
:class:`~ix.extension.Sessions` both were built with. Leaving the subject closes the
session and removes the directory, however the trial ended. A ``model-call`` subject
(:mod:`ix.adapters._out.matrix_calls`) opens a call under a handle the same way, and the
probe asks either alike: each is a :class:`~ix.extension.Respondent`.

**What runs the agent is matrix's.** A session builds its runtime from the registry's
``agent-runtime`` point by name (``claude-sdk``, ``mock``, or any agent runtime installed).
The subject must name it: there is no default, because a runtime may call a model provider,
which is never implicit. The runtime takes the subject's ``runtime_options`` as its config,
as written, and the working directory as its ``cwd``; ix maps no option by a runtime's name,
and the runtime's own config and ``check`` refuse what it cannot take. The session runs its
definition through a :class:`matrix.BoundAgent`, so matrix reports each session as
``invoke_agent`` and each tool call it timed as ``execute_tool``, and records it as a row of
the run's session table under its runtime's type URL, failed or not; ix adds no span of its
own for them, and the trial's interaction names the rows (``sessions``). A runtime
registered as a stand-in (``stand_in``: matrix's ``mock``) gives canned replies: its trials
are marked ``simulated`` and measure the harness, not the subject.

**Rounds.** Without a ``loop`` a session is one round: the prompt, and what the agent said
and did. A ``self-review`` loop asks again with the previous answer until the answer carries
``until`` or the rounds run out; a ``test-feedback`` loop runs the probe's ``feedback``
tests on the answer's code and asks again with what failed, until nothing does. The loop's
rounds, its ``until``, its tests' time and each strategy's prompt are the config's own
defaults, which the loop is given with what is written. Each round is a fresh session in
the same working directory, so a file the agent wrote is there for the next; tokens, turns
and cost are added up over the rounds.

**What validation learns from it.** As a :class:`~ix.extension.Review` the subject
tells ``validate`` what only it knows: a runtime option the runtime does not declare,
plugins for a runtime that mounts none, and a session that leaves its sensors nothing to
observe (a skill that cannot fire because the tool that fires one is not among its
``tools``, files to collect that no tool can write). Whether a session loads its skills, where
they go, which tool fires one, and whether it can write files are the runtime's to say, as its
configured options make it (:class:`matrix.AgentCapabilities`): ix asks, and reads none of its
options by name and knows no runtime's tool or directory. A runtime that names no place for
skills is given none, and an ``activation`` sensor on one that names no skill tool (a stand-in
aside) is refused at validate unless the sensor names the tool itself. As a
:class:`~ix.extension.StandIn` it puts the session on ``mock`` for a dry run, setting the
runtime's own options aside.

**Whose failure.** A session the runtime could not run for reasons that are not the
agent's (``unavailable``, ``rate_limited``, ``timeout``, ``auth``, ``incapable``: the port's
infrastructure reasons) is the harness's; one that ran and broke, or that the model refused,
is the subject's. So is one that runs past its probe's ``timeout`` (``overran``), as a
subject not up in time is: the limit is the experiment's, set on the agent, and an agent
that hangs on its hard probes must not have exactly those trials left out. A fixture that
cannot be copied, or a setup command that fails, is the harness's: the apparatus failed,
not the agent.
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
import uuid
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from glob import glob
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal

import matrix
from gnx.config import Config
from gnx.errors import GnxError
from gnx.files import load
from pydantic import AfterValidator, Field, ValidationError, field_validator

from ix.adapters._out.agent_sensors import ActivationConfig, ToolUsageConfig
from ix.adapters._out.processes import startable
from ix.adapters._out.python_checks import code_in, run_cases
from ix.domain.errors import IxError
from ix.domain.placeholders import fill
from ix.extension import (
    AGENT_RUNTIME,
    Asked,
    Choices,
    Command,
    DefaultBy,
    DefaultFrom,
    Duration,
    Feedback,
    Files,
    HarnessError,
    LeftOut,
    Prompt,
    Requirement,
    Response,
    StoodIn,
    SubjectError,
    Target,
    Usage,
    Within,
    placeholders,
    problem,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Iterator, Mapping, Sequence

    from gnx.problems import Problem

    from ix.extension import Facet, Launcher, Respondent, Runtimes, Sessions, Surroundings

#: How long past a session's own limit the run waits for the probe to give up, before it
#: records a harness timeout: a session that does not stop when its time is up.
BACKSTOP_S = 30.0


#: The runtime ports' reasons that say the agent or model never had a fair attempt.
HARNESS_REASONS = frozenset({"unavailable", "rate_limited", "timeout", "auth", "incapable"})

#: The runtime a dry run puts a subject on, at its own point: matrix's ``mock``, canned
#: replies, no model called.
STAND_IN = "mock"

#: The config key under which a stand-in runtime is handed a probe's ``mock_response``: the
#: reply matrix's mocks give an unmatched task or prompt.
CANNED = "default"

#: The config key under which a runtime that mounts plugins takes them.
PLUGINS = "plugins"

#: The facet a subject offers its session or call under: the handle a ``prompt`` probe
#: looks it up by.
RESPONDENT = "respondent"

#: The names a round fills in a loop's prompt.
ROUND = ("prompt", "response", "failures", "until")


class LoopConfig(Config):
    """A session's rounds after the first, and when they stop."""

    strategy: Literal["self-review", "test-feedback"] = Field(
        description="self-review: the agent reviews its answer until it carries until; "
        "test-feedback: the probe's feedback tests run on the answer's code, and the agent is "
        "shown what failed until nothing does"
    )
    rounds: int = Field(
        default=3,
        ge=1,
        description="every round, the first included: 1 is the first answer alone, so a sweep "
        "over the rounds can start from no loop at all",
    )
    until: Annotated[str, Prompt(ROUND)] = Field(
        default="SOLUTION_VERIFIED",
        description="for self-review: the text an answer that should end the loop carries",
    )
    test_timeout: Duration = Field(
        default=30.0,
        description="for test-feedback: how long the tests run on one round's answer may take",
    )
    prompt: Annotated[
        str,
        DefaultBy(
            "strategy",
            {
                "self-review": "Here is a task and your previous answer to it. Review the answer. "
                "If it is correct and complete, repeat it and end with the line {until}. "
                "Otherwise give the corrected answer in full.\n\nTask:\n{prompt}\n\n"
                "Your previous answer:\n{response}",
                "test-feedback": "Here is a task and your previous answer to it. Your answer's "
                "code failed these tests:\n{failures}\n\nGive the corrected answer in full."
                "\n\nTask:\n{prompt}\n\nYour previous answer:\n{response}",
            },
        ),
        Prompt(ROUND),
    ] = Field(description="the next round's task")

    @field_validator("until")
    @classmethod
    def _as_text(cls, value: str) -> str:
        """The loop keeps each doubled name a round fills (``{{response}}``) for the round's
        filling (the prompt's); ``until`` is not filled, so it is its text here."""
        result: str = fill(value, {name: f"{{{name}}}" for name in ROUND})
        return result


class SessionConfig(Config):
    """The ``agent-session`` subject's options."""

    runtime: Annotated[
        str,
        Choices(
            {
                "claude-sdk": "the Claude Agent SDK, with tools; calls a model provider",
                "pydantic-ai": "pydantic-ai's agent loop, every model call on the model runtime "
                "its runtime_options.model_runtime names (one of matrix.model_runtimes); calls a "
                "model provider",
                "mock": "canned replies; calls no model",
            }
        ),
    ] = Field(
        description="the matrix agent runtime that runs the agent: one of the choices, or any "
        "agent runtime installed. There is no default, so a model provider is never called "
        "implicitly"
    )
    definition: Annotated[str | None, Files()] = Field(
        default=None,
        description="a Claude Code agent file: its body is the system prompt; its tools, model "
        "and maxTurns apply unless set here",
    )
    model: Annotated[str | None, DefaultFrom(("runtime",))] = Field(
        default=None,
        description="the model the agent uses; left out, the definition's, or else the "
        "runtime's own",
    )
    system_prompt: Annotated[str | None, Prompt()] = Field(
        default=None, description="the system prompt"
    )
    tools: Annotated[tuple[str, ...] | None, LeftOut("every tool the runtime offers")] = Field(
        default=None,
        description="the tools the agent may call; left out, every tool the runtime offers; [] "
        "is none at all",
    )
    max_turns: Annotated[int | None, DefaultFrom(("runtime",))] = Field(
        default=None,
        ge=1,
        description="turns after which the session is stopped; left out, the definition's, or "
        "else the runtime's own",
    )
    plugins: Annotated[tuple[str | dict[str, Any], ...], Files()] = Field(
        default=(),
        description="plugin folders (relative to the experiment; a * matches several) or {type: "
        "local, path}, handed to the runtime as its plugins with every path absolute; a runtime "
        "whose config takes none refuses them",
    )
    skills: Annotated[tuple[str, ...], Files()] = Field(
        default=(),
        description="skill folders (each holding SKILL.md), copied to where the agent runtime "
        "says a session finds its skills (claude-sdk: the session's .claude/skills, read as its "
        "project settings)",
    )
    fixtures: Annotated[tuple[str, ...], Files()] = Field(
        default=(),
        description="files and folders, relative to the experiment, copied into each trial's "
        "working directory before the session starts",
    )
    setup: Annotated[Command | None, Within()] = Field(
        default=None,
        description="a command run in the working directory after the fixtures are copied, before "
        "the session: [python3, seed.py]; the program, and each file an argument names relative "
        "to the experiment, are digested as what was tested",
    )
    setup_timeout: Duration = Field(
        default=300.0,
        description="how long the setup command may take; one that runs past it fails the trial "
        "as the harness's (setup_failed)",
    )
    loop: LoopConfig | None = Field(
        default=None,
        description="more rounds after the first, each a fresh session in the same working "
        "directory; a prompt is the next round's task, with {prompt}, {response}, {until} and, "
        "for test-feedback, {failures} filled in each round",
    )
    runtime_options: dict[str, Any] = Field(
        default={},
        description="the runtime's own config, passed through as written and checked by the "
        "runtime (claude-sdk: permission_mode, setting_sources, fallback_model, max_budget_usd, "
        "agents); `matrix describe matrix.v1.agent-runtime.<name>` lists a runtime's",
    )


def _within(base: str, path: str) -> Path:
    """``path`` relative to the directory ``base``; an absolute one as it stands."""
    return Path(base, path).expanduser()


def _plugins(config: SessionConfig, base: str) -> list[dict[str, Any]]:
    """The SDK's plugin configs, every path absolute: a session runs in its own directory,
    so a path relative to the experiment would mean nothing there."""
    found: list[dict[str, Any]] = []
    for plugin in config.plugins:
        entry = {"type": "local", "path": plugin} if isinstance(plugin, str) else dict(plugin)
        path = entry.get("path")
        if not isinstance(path, str):
            found.append(entry)
            continue
        matched = sorted(glob(str(_within(base, path)))) if "*" in path else [path]
        found += [{**entry, "path": str(_within(base, item).resolve())} for item in matched]
    return found


def _definition(name: str, config: SessionConfig, base: str) -> matrix.AgentDefinition:
    """The agent the subject is: its ``definition`` file, with the options written beside it
    in place of what the file says."""
    fields: dict[str, Any] = {}
    if config.definition is not None:
        loaded = load(matrix.AgentDefinition, _within(base, config.definition))
        fields = loaded.model_dump(exclude={"name", "metadata"}, exclude_none=True)
    for key in ("model", "system_prompt", "tools", "max_turns"):
        value = getattr(config, key)
        if value is not None:
            fields[key] = value
    return matrix.AgentDefinition(name=name, **fields)


def _runtime_config(
    config: SessionConfig, base: str, *, canned: str | None = None
) -> dict[str, Any]:
    """The runtime's own config: ``runtime_options`` as written, the ``plugins`` beside
    them with every path absolute, and for a stand-in the probe's canned reply. The
    runtime's config schema, and its ``check``, refuse what it cannot take."""
    built = dict(config.runtime_options)
    if config.plugins:
        built[PLUGINS] = [*built.get(PLUGINS, ()), *_plugins(config, base)]
    if canned is not None:
        built[CANNED] = canned
    return built


@dataclass
class Round:
    """One round of a session: the task it was given, what came back, and what the loop
    told the agent next (failed tests), if anything."""

    number: int
    task: str
    response: matrix.AgentResponse
    feedback: list[str] = field(default_factory=list)


def _cost(rounds: Sequence[Round]) -> float | None:
    """What ``rounds`` cost, as their runtime reported it; None when none reported a cost."""
    known = [r.response.cost_usd for r in rounds if r.response.cost_usd is not None]
    return round(sum(known), 6) if known else None


@dataclass
class Session:
    """One trial's agent: what it is, where it runs, and how it is asked. A
    :class:`~ix.extension.Respondent`."""

    name: str
    config: SessionConfig
    definition: matrix.AgentDefinition
    workdir: Path
    base: str
    simulated: bool
    runtimes: Runtimes
    launcher: Launcher
    #: What the runtime declares its sessions do, as configured; None when it declares nothing.
    does: matrix.AgentCapabilities | None = None

    async def _round(self, task: str, canned: str | None) -> matrix.AgentResponse:
        name = self.config.runtime
        given = _runtime_config(self.config, self.base, canned=canned if self.simulated else None)
        with built():
            runtime = self.runtimes.build(AGENT_RUNTIME, name, given, cwd=str(self.workdir))
            url = matrix.agent_runtime_type_url(name)
            drives = tuple(self.runtimes.drives(AGENT_RUNTIME, name))
            bound = matrix.BoundAgent(self.definition, runtime, runtime_url=url, drives=drives)
        try:
            response: matrix.AgentResponse = await bound.run(task)
        finally:
            await released(runtime)
        return response

    async def _failures(self, text: str, feedback: Feedback | None) -> list[str]:
        if feedback is None:
            raise HarnessError(
                "no_feedback",
                "a test-feedback loop needs the probe's feedback: {function_name, test_cases}",
            )
        loop, cases = self.config.loop, feedback.test_cases
        assert loop is not None  # asked only of a test-feedback loop
        run = await run_cases(
            self.launcher, code_in(text), feedback.function_name, cases, timeout_s=loop.test_timeout
        )
        return [
            f"- {case.get('description') or f'case {index}'}: {result.message}"
            for index, (case, result) in enumerate(zip(cases, run.results, strict=True))
            if not result.passed
        ]

    async def ask(
        self,
        prompt: str,
        *,
        canned: str | None = None,
        feedback: Feedback | None = None,
    ) -> list[Round]:
        """Put ``prompt`` to the agent, and again as the loop says. ``canned`` is the reply
        a stand-in runtime gives; ``feedback`` the tests a test-feedback loop runs."""
        loop = self.config.loop
        rounds: list[Round] = []
        task = prompt
        for number in range(1, (loop.rounds if loop else 1) + 1):
            response = await self._round(task, canned)
            rounds.append(Round(number, task, response))
            if loop is None or number == loop.rounds:
                break
            values = {"prompt": prompt, "response": response.content, "until": loop.until}
            if loop.strategy == "self-review":
                if loop.until in response.content:
                    break
                task = fill(loop.prompt, values)
            else:
                failures = await self._failures(response.content, feedback)
                if not failures:
                    break
                rounds[-1].feedback = failures
                task = fill(loop.prompt, {**values, "failures": "\n".join(failures)})
        return rounds

    async def answer(self, asked: Asked) -> dict[str, Facet]:
        """``response`` (the prompt, the final text, every tool call, the transcript of
        every round, how it stopped, the files collected, and the tool through which the
        runtime says a skill fires) and ``usage`` (tokens, turns, tool calls, duration and cost
        added over the rounds, the model and family that answered, and whether a stand-in
        did)."""
        rounds = await self.ask(asked.prompt, canned=asked.canned, feedback=asked.feedback)
        last = rounds[-1].response
        calls = [call for r in rounds for call in r.response.tool_calls]
        files, too_large = _collected(self.workdir, asked.collect, asked.collect_limit)
        # A count a runtime did not report adds nothing, as ix has always summed it.
        tokens_in = sum(r.response.tokens_input or 0 for r in rounds)
        tokens_out = sum(r.response.tokens_output or 0 for r in rounds)
        return {
            "response": Response(
                prompt=asked.prompt,
                text=last.content,
                stop=last.stop,
                tool_calls=tuple(calls),
                transcript=tuple(_trace(rounds)),
                files=files,
                files_too_large=too_large,
                skill_tool=None if self.does is None else self.does.skill_tool,
            ),
            "usage": Usage(
                runtime=matrix.agent_runtime_type_url(self.config.runtime),
                model=last.model,
                family=last.family,
                provider=last.provider,
                tokens_input=tokens_in,
                tokens_output=tokens_out,
                tokens_total=tokens_in + tokens_out,
                cost_usd=_cost(rounds),
                turns=sum(r.response.num_turns or 0 for r in rounds),
                tool_calls=len(calls),
                duration_ms=sum(r.response.duration_ms or 0 for r in rounds),
                rounds=len(rounds),
                stop=last.stop,
                simulated=self.simulated,
            ),
        }


class SessionTable:
    """:class:`~ix.extension.Sessions`, in this process: the agent sessions and model calls
    subjects opened, so that a subject and a probe built over the same table share a live one
    while a target carries only its handle."""

    def __init__(self) -> None:
        self._open: dict[str, Respondent] = {}

    def open(self, respondent: Respondent) -> str:
        handle = uuid.uuid4().hex
        self._open[handle] = respondent
        return handle

    def close(self, handle: str) -> None:
        self._open.pop(handle, None)

    def __getitem__(self, handle: str) -> Respondent:
        try:
            return self._open[handle]
        except KeyError:
            raise HarnessError(
                "no_session", f"no session is open under {handle!r}: the subject was released"
            ) from None


def runtime_requirement(need: str, attempt: Callable[[], object]) -> Requirement:
    """``need``, holding when ``attempt`` (building a runtime, checking it can play what it
    will be given) raises nothing it would raise for a config that does not work here."""
    try:
        attempt()
    except (GnxError, ValidationError, ValueError) as error:
        fix = error.fix if isinstance(error, GnxError) else None
        return Requirement(need=need, holds=False, why=str(error), fix=fix or "")
    return Requirement(need=need, holds=True)


def _files_there(config: SessionConfig, base: str) -> Requirement:
    """That every file the session names is there: its fixtures, skills, plugins and
    definition. A plugin path with a ``*`` must match something, or the session would run
    without the plugins the experiment meant to measure."""
    named = [*config.fixtures, *config.skills, *filter(None, [config.definition])]
    named += [p if isinstance(p, str) else str(p.get("path", "")) for p in config.plugins]
    need = "the files the session names are there (fixtures, skills, plugins, definition)"
    for path in named:
        if "*" in path:
            if not glob(str(_within(base, path))):
                return Requirement(
                    need=need,
                    holds=False,
                    why=f"{path!r} matches nothing in {base}",
                    fix="correct the path; it is relative to the experiment's directory",
                )
        elif not _within(base, path).exists():
            return Requirement(
                need=need,
                holds=False,
                why=f"{path!r} is not at {_within(base, path)}",
                fix="correct the path; it is relative to the experiment's directory",
            )
    return Requirement(need=need, holds=True)


async def _setup(
    launcher: Launcher, command: Sequence[str], workdir: Path, timeout_s: float
) -> None:
    """Run the subject's setup command in the working directory, within ``timeout_s``.
    Raises :class:`HarnessError` when it cannot start, fails or overruns."""
    try:
        process = await launcher.start(
            command,
            cwd=str(workdir),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as error:
        message = f"setup {command[0]!r} could not start: {error}"
        raise HarnessError("setup_failed", message) from error
    try:
        _, said = await asyncio.wait_for(process.communicate(), timeout_s)
    except TimeoutError:
        raise HarnessError("setup_failed", f"setup {command[0]!r} overran {timeout_s:g}s") from None
    finally:
        await launcher.stop(process, grace_s=1.0)
    if process.returncode != 0:
        tail = said.decode("utf-8", errors="replace").strip()[-400:]
        raise HarnessError(
            "setup_failed",
            f"setup {command[0]!r} exited with code {process.returncode}"
            + (f": {tail}" if tail else ""),
        )


def _copy(source: Path, into: Path) -> None:
    target = into / source.name
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True)
    else:
        shutil.copy2(source, target)


def _seed(workdir: Path, config: SessionConfig, base: str, skills_dir: str | None) -> None:
    """Copy the fixtures into the working directory, and the skills into ``skills_dir`` under
    it, where the runtime says a session finds them; nowhere when it names no place. Raises
    :class:`HarnessError` for one that is not there."""
    skills = None if skills_dir is None else workdir / skills_dir
    for listed, into in [(config.fixtures, workdir), (config.skills, skills)]:
        for path in listed:
            source = _within(base, path)
            if not source.exists():
                raise HarnessError("fixture_missing", f"{path} is not at {source}")
            if into is not None:
                into.mkdir(parents=True, exist_ok=True)
                _copy(source, into)


def _undeclared(config: SessionConfig, takes: frozenset[str] | None, path: str) -> list[Problem]:
    """A runtime option the runtime's config does not declare, and plugins for a runtime
    that mounts none: building it would refuse each. ``takes`` is what the runtime's config
    declares; None for a runtime nothing registered, which the preflight reports."""
    if takes is None:
        return []
    declared = ", ".join(sorted(takes)) or "none"
    found = [
        problem(
            f"{path}.runtime_options.{key}",
            kind="option_unknown",
            message=f"agent runtime {config.runtime} takes no option {key!r}; its config "
            f"takes {declared}",
            fix=f"remove {key!r} or correct its spelling; `matrix describe "
            f"{matrix.agent_runtime_type_url(config.runtime)}` shows the runtime's config",
            allowed=tuple(sorted(takes)),
            got=key,
        )
        for key in config.runtime_options
        if key not in takes
    ]
    if config.plugins and PLUGINS not in takes:
        found.append(
            problem(
                f"{path}.{PLUGINS}",
                kind="option_inapplicable",
                message=f"agent runtime {config.runtime} mounts no plugins: its config takes "
                f"no {PLUGINS!r}",
                fix="remove 'plugins', or run the subject on a runtime whose config takes them",
                got=config.runtime,
            )
        )
    return found


def _tools(config: SessionConfig, base: str) -> tuple[tuple[str, ...] | None, str]:
    """The tools the session may call (None: every tool) and the option that says so:
    ``tools``, or else the ``definition`` file's. A definition that cannot be read says
    nothing here; the preflight reports it."""
    if config.tools is not None or config.definition is None:
        return config.tools, "tools"
    try:
        loaded = load(matrix.AgentDefinition, _within(base, config.definition))
    except (GnxError, ValidationError, OSError):
        return None, "tools"
    return (None if loaded.tools is None else tuple(loaded.tools)), "definition"


def _unobservable(
    config: SessionConfig,
    around: Surroundings,
    does: matrix.AgentCapabilities | None,
    *,
    answers: bool = True,
) -> list[Problem]:
    """A session written so that what the sensors read can never happen: a run of it would
    report a confident verdict on a harness that could not see the agent. ``does`` is what
    the runtime declares its sessions do, as configured; an answer it does not give (or no
    declaration) is assumed nothing of. ``answers`` is false for a stand-in, or a runtime
    not registered here: what it leaves unread is not the agent's."""
    path = around.path
    activation = next(
        (s.config for s in around.sensors if isinstance(s.config, ActivationConfig)), None
    )
    used = next(
        (s.config.tool for s in around.sensors if isinstance(s.config, ToolUsageConfig)), ""
    )
    tools, where = _tools(config, around.base)
    declared = does is not None
    does = does or matrix.AgentCapabilities()
    url = matrix.agent_runtime_type_url(config.runtime)
    problems: list[Problem] = []

    def unobservable(key: str, message: str, fix: str) -> None:
        problems.append(problem(f"{path}.{key}", kind="unobservable", message=message, fix=fix))

    def decided_by(answer: str, otherwise: str) -> tuple[str, str]:
        """Where a problem with the runtime's ``answer`` is, and how to change it: the
        option the runtime says decides it, or ``otherwise`` when it names none."""
        key = does.set_by.get(answer)
        if key is None:
            return otherwise, ""
        return f"runtime_options.{key}", (
            f"; or change {key} under runtime_options (`matrix describe {url}` shows what it takes)"
        )

    skill_tool = (activation.tool if activation is not None else None) or does.skill_tool
    if (
        (activation or config.skills)
        and skill_tool is not None
        and tools is not None
        and skill_tool not in tools
    ):
        observed = (
            "the activation sensor would read every must_trigger probe as not fired"
            if activation
            else "the skills it is given can never run"
        )
        unobservable(
            where,
            f"the session may call {', '.join(tools) or 'no tool'}, and a skill fires only "
            f"through the {skill_tool} tool: {observed}",
            f"add {skill_tool} to tools: [{', '.join([*tools, skill_tool])}], or leave "
            "'tools' out for every tool",
        )
    loading = len(problems)  # what follows says whether the session's skills can load
    if activation and not config.skills and not config.plugins and does.settings_skills is False:
        at, change = decided_by("settings_skills", "runtime")
        unobservable(
            at,
            f"agent runtime {config.runtime}, as configured, loads no skills from settings, "
            "and the session is given no skills or plugins, so there is no skill for the "
            "activation sensor to see fire",
            "give the skills under test (skills: [<folder holding SKILL.md>] or plugins: "
            f"[<plugin folder>]){change}",
        )
    if config.skills and does.project_skills is False:
        at, change = decided_by("project_skills", "skills")
        unobservable(
            at,
            f"the skills are given to the session, and agent runtime {config.runtime}, as "
            "configured, loads no skills from its working directory: they can never fire",
            f"run the session on a runtime that loads them{change}",
        )
    elif config.skills and declared and does.skills_dir is None:
        unobservable(
            "skills",
            f"agent runtime {config.runtime} names no place in a session's working directory "
            "for the skills it is given (skills_dir), so they would not be placed and can "
            "never fire",
            "run the session on a runtime that names where its skills go, or give them as plugins",
        )
    if activation and answers and skill_tool is None and len(problems) == loading:
        named = "names no tool" if declared else "declares nothing of its sessions, so no tool"
        unobservable(
            "runtime",
            f"agent runtime {config.runtime} {named} through which a skill fires "
            "(skill_tool), so the activation sensor would read every must_trigger probe as "
            "not fired",
            "name the tool under the activation sensor's 'tool' option, or run the session on "
            "a runtime that names its skill tool",
        )
    if used and tools is not None and used not in tools and "Bash" not in tools:
        unobservable(
            where,
            f"sensor tool-usage looks for {used}, called by name or run through Bash, and the "
            f"session may call {', '.join(tools) or 'no tool'}",
            f"add {used} (or Bash) to tools, or leave 'tools' out for every tool",
        )
    collecting = [
        probe.where
        for probe in around.probes
        if isinstance(probe.config, PromptConfig) and probe.config.collect
    ]
    if collecting and (tools == () or does.writes_files is False):
        if tools == ():
            at, cannot, change = where, "may call no tool", ""
        else:
            at, change = decided_by("writes_files", "runtime")
            cannot = f"runs on agent runtime {config.runtime}, which as configured writes no file"
        unobservable(
            at,
            f"{', '.join(collecting)} collect files the agent writes, and the session "
            f"{cannot}: nothing would be collected",
            f"let the session write: give it tools that write files{change}",
        )
    return problems


class AgentSessionSubject:
    """A fresh agent session per trial, in a working directory of its own: see the module
    docstring. Offers ``respondent`` (the session's handle) and ``workdir``. A
    :class:`~ix.extension.Review`, a :class:`~ix.extension.Preflight`, a
    :class:`~ix.extension.StandIn` and :class:`~ix.extension.ModelCalls`."""

    def __init__(
        self, config: SessionConfig, sessions: Sessions, runtimes: Runtimes, launcher: Launcher
    ) -> None:
        self._config = config
        self._sessions = sessions
        self._runtimes = runtimes
        self._launcher = launcher

    def review(self, around: Surroundings) -> list[Problem]:
        """A runtime option the runtime does not declare, and a session that leaves its
        sensors nothing to observe."""
        config = self._config
        takes = self._runtimes.takes(AGENT_RUNTIME, config.runtime)
        does = self._runtimes.capabilities(AGENT_RUNTIME, config.runtime, config.runtime_options)
        undeclared = _undeclared(config, takes, around.path)
        # A runtime registered here, not a stand-in, whose config is not refused: what it
        # declares (or does not) is what its sessions do.
        answers = (
            takes is not None
            and not undeclared
            and not self._runtimes.stand_in(AGENT_RUNTIME, config.runtime)
        )
        return [*undeclared, *_unobservable(config, around, does, answers=answers)]

    def model_calls(self) -> int:
        """One session a round: the ``loop``'s rounds, or one; none on a stand-in. Raises for a
        runtime nothing registered."""
        if self._runtimes.stand_in(AGENT_RUNTIME, self._config.runtime):
            return 0
        return self._config.loop.rounds if self._config.loop is not None else 1

    def stand_in(self) -> StoodIn:
        """The session on ``mock``: what would be the real runtime's config (its
        ``runtime_options`` and ``plugins``) set aside, the rest kept, so the fixtures,
        skills, setup, loop and sensors run as they would."""
        dropped = [name for name in ("runtime_options", PLUGINS) if getattr(self._config, name)]
        note = f"{', '.join(dropped)} set aside: the {STAND_IN} runtime takes none of them"
        return StoodIn(
            options={"runtime": STAND_IN},
            without=tuple(dropped),
            notes=(note,) if dropped else (),
        )

    def requirements(self, *, base: str) -> list[Requirement]:
        """What a session needs here: the files its options name, its setup program, and its
        runtime, built, able to play the definition. Nothing while an option holds a
        placeholder only the trial fills (an environment's binding)."""
        config = self._config
        if placeholders({name: value for name, value in config if name != "loop"}):
            return []  # told when the trial starts; the loop's own are the rounds'
        found = [_files_there(config, base)]
        if config.setup:
            setup = startable(config.setup[0], base=base)
            if setup is not None:
                found.append(setup)

        def plays() -> None:
            definition = _definition("preflight", config, base)
            runtime = self._runtimes.build(
                AGENT_RUNTIME, config.runtime, _runtime_config(config, base)
            )
            runtime.check(definition)

        found.append(
            runtime_requirement(
                f"agent runtime {config.runtime!r} builds and can play the session", plays
            )
        )
        return found

    @asynccontextmanager
    async def reach(self, name: str, *, base: str) -> AsyncIterator[Target]:
        config = self._config
        try:
            definition = _definition(name, config, base)
            stand_in = self._runtimes.stand_in(AGENT_RUNTIME, config.runtime)
        except (GnxError, IxError, ValidationError) as error:
            raise HarnessError("misconfigured", f"{name}: {error}") from error
        does = self._runtimes.capabilities(AGENT_RUNTIME, config.runtime, config.runtime_options)
        workdir = Path(tempfile.mkdtemp(prefix="ix-trial-"))
        try:
            _seed(workdir, config, base, None if does is None else does.skills_dir)
            if config.setup:
                await _setup(self._launcher, config.setup, workdir, config.setup_timeout)
            session = Session(
                name=name,
                config=config,
                definition=definition,
                workdir=workdir,
                base=base,
                simulated=stand_in,
                runtimes=self._runtimes,
                launcher=self._launcher,
                does=does,
            )
            handle = self._sessions.open(session)
            try:
                yield Target(
                    subject=name,
                    facets={RESPONDENT: handle, "workdir": str(workdir)},
                    simulated=session.simulated,
                )
            finally:
                self._sessions.close(handle)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)


def _collected(
    workdir: Path, names: Sequence[str], limit: int
) -> tuple[dict[str, str], tuple[str, ...]]:
    """The files ``names`` the agent left in its working directory, as text; one that is not
    there, is not a file or lies outside the directory is left out, as not written. And each it
    wrote that is larger than ``limit`` bytes, which is not kept, so that a sensor reading it
    says so rather than reading it as missing."""
    found: dict[str, str] = {}
    large: list[str] = []
    root = workdir.resolve()
    for name in names:
        file = (workdir / name).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            continue
        if file.stat().st_size > limit:
            large.append(name)
            continue
        found[name] = file.read_text(encoding="utf-8", errors="replace")
    return found, tuple(large)


def _trace(rounds: Sequence[Round]) -> list[dict[str, Any]]:
    return [
        {
            "round": r.number,
            "task": r.task,
            "text": r.response.content,
            "tool_calls": list(r.response.tool_calls),
            "stop": r.response.stop,
            "turns": r.response.num_turns,
            "feedback": r.feedback,
        }
        for r in rounds
    ]


def _asks(value: str) -> str:
    if not value.strip():
        raise ValueError("it asks nothing: write the text put to the agent or the model")
    return value


class PromptConfig(Config):
    """The ``prompt`` probe's options."""

    prompt: Annotated[str, Prompt(), AfterValidator(_asks)] = Field(
        description="the text put to the agent or the model; a probe file's body"
    )
    collect: tuple[str, ...] = Field(
        default=(),
        description="files of an agent session's working directory, read back after the session "
        "and kept in the record for sensors to grade; a model call writes none",
    )
    collect_limit: int = Field(
        default=1_000_000,
        description="the largest file collected, in bytes; a larger one is not kept, and a sensor "
        "that reads it gives no reading rather than a failing one",
    )
    feedback: Feedback | None = Field(
        default=None,
        description="for a test-feedback loop: {function_name, test_cases}, the tests whose "
        "failures the agent is shown",
    )
    mock_response: Annotated[str | None, Prompt()] = Field(
        default=None,
        description="what a stand-in runtime (mock) replies to this probe; any other runtime "
        "ignores it",
    )
    timeout: Duration = Field(
        default=600.0,
        description="how long one session (every round of it), or one call, may take before the "
        "trial is the subject's failure (overran)",
    )


class PromptProbe:
    """Puts the probe's prompt to what the subject opened (an agent session, a model call),
    by its ``respondent`` handle, and leaves behind what that left: ``response`` and
    ``usage`` (see :meth:`Session.answer`, and the model call's). The probe's ``timeout``
    bounds the whole of it."""

    def __init__(self, config: PromptConfig, sessions: Sessions) -> None:
        self._config = config
        self._sessions = sessions

    def budget_s(self) -> float:
        return self._config.timeout + BACKSTOP_S

    def stand_in(self) -> StoodIn:
        """The probe as it is: a stand-in replies with its ``mock_response``."""
        note = "no mock_response, so the mock runtime replies with an echo of the prompt"
        return StoodIn(notes=(note,) if self._config.mock_response is None else ())

    async def apply(self, target: Target, *, seed: int) -> Mapping[str, Facet]:
        config = self._config
        respondent = self._sessions[str(target.facets[RESPONDENT])]
        deadline = asyncio.timeout(config.timeout)
        try:
            async with deadline:
                return await respondent.answer(
                    Asked(
                        prompt=config.prompt,
                        canned=config.mock_response,
                        feedback=config.feedback,
                        collect=config.collect,
                        collect_limit=config.collect_limit,
                    )
                )
        except TimeoutError as error:
            if not deadline.expired():
                raise _owned(error) from error
            message = f"it ran past its time limit of {config.timeout:g}s"
            raise SubjectError("overran", message) from error
        except Exception as error:
            raise _owned(error) from error


async def released(runtime: object) -> None:
    """Close what ``runtime`` (or a judge's model over one) opened for its calls, if it says
    how (``matrix.SupportsAclose``). A model runtime may keep a client per event loop and close
    it only in that loop, while it runs (hardline's does), so whoever made the calls closes it
    there, once they are done: a runtime is built per round, per call and per reading, and is
    not used again."""
    if isinstance(runtime, matrix.SupportsAclose):
        await runtime.aclose()


@contextmanager
def built() -> Iterator[None]:
    """Where a session's or a call's runtime is built and bound: what fails here is the
    harness's ``runtime`` failure (an option the runtime refuses, a name nothing
    registered), told apart from what fails while the session or the call runs."""
    try:
        yield
    except (matrix.AgentRuntimeError, matrix.ModelRuntimeError):
        raise
    except (GnxError, ValueError) as error:
        raise HarnessError("runtime", f"the runtime could not be built: {error}") from error


def _owned(error: BaseException) -> Exception:
    """The trial failure ``error`` is: the harness's for an infrastructure reason or an
    apparatus fault, the subject's for a session or call that ran and broke or was
    refused. Anything else is the harness's, named by its type: a runtime that could not be
    built has already said so (:func:`built`)."""
    if isinstance(error, HarnessError | SubjectError):
        failure: HarnessError | SubjectError = error
    elif isinstance(error, matrix.AgentRuntimeError | matrix.ModelRuntimeError):
        whose = HarnessError if error.reason in HARNESS_REASONS else SubjectError
        failure = whose(error.reason, str(error))
    else:
        failure = HarnessError("error", f"{type(error).__name__}: {error}")
    return failure
