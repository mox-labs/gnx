"""Inspect AI's samples as trials: what is asked of ``inspect eval``, what is read of its log,
what is refused before a sample runs, and which score may decide (record 2026-12-24, §1).

``data/inspect-logs.json`` holds logs Inspect 0.3.298 wrote on its mock model, trimmed to what is
read. The last class runs Inspect where the machine names an environment that has it, always on
``mockllm``: no test calls a model.
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from typing import TYPE_CHECKING, Any
from unittest import mock

import pytest
from ix_fakes import Programs, made

import ix
from ix.adapters._out import inspect_samples
from ix.adapters._out.inspect_samples import InspectConfig, one_sample, read_sample
from ix.adapters._out.inspect_side.read_inspect_task import digest_of
from ix.adapters._out.matrix_process import MatrixLauncher
from ix.adapters._out.processes import run_to_end
from ix.extension import HarnessError, Interaction, Sensed, SubjectError, Target, TrialError

if TYPE_CHECKING:
    from collections.abc import Mapping

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")

Write = Any  # the write_experiment fixture

LOGS: dict[str, Any] = json.loads(
    (Path(__file__).parent / "data" / "inspect-logs.json").read_text()
)
ASKED = digest_of({"input": "2+0=?", "target": "2"})
MOCK = InspectConfig(model="mockllm/model")


def _log(name: str, **sample: Any) -> dict[str, Any]:
    log: dict[str, Any] = copy.deepcopy(LOGS[name])
    log["samples"][0].update(sample)
    return log


def _read(log: dict[str, Any], under: InspectConfig = MOCK, **more: Any) -> dict[str, Any]:
    """The facets of the one sample ``log`` holds, which is the one that was asked for."""
    ran = log["samples"][0]
    held = {"digest": digest_of(_event(log, "sample_init")["sample"])}
    one_sample(log, ran["id"], held)
    left = read_sample(log, ran, under, held["digest"], **{"reducers": (), **more}, simulated=True)
    return {name: facet.document() for name, facet in left.items()}


def _facets(name: str, under: InspectConfig = MOCK, **sample: Any) -> dict[str, dict[str, Any]]:
    return _read(_log(name, **sample), under)


def _event(log: dict[str, Any], kind: str, **having: Any) -> dict[str, Any]:
    """The last event of ``kind`` in a log's sample that has what is given."""
    events: list[dict[str, Any]] = log["samples"][0]["events"]
    return [e for e in events if e["event"] == kind and having.items() <= e.items()][-1]


def _sense(facets: Mapping[str, Any], **options: Any) -> Sensed:
    interaction = Interaction(
        seq=0, subject="s", role="subject", started_ns=0, duration_ns=1, observations=dict(facets)
    )
    sensor = made("sensor", "inspect-score", options)
    sensed: Sensed = asyncio.run(sensor.sense(interaction, truth={}))
    return sensed


class TestTheLog:
    def test_what_a_sample_leaves(self) -> None:
        facets = _facets("scored")
        assert facets["response"]["prompt"] == "2+0=?" and facets["response"]["text"] == "2"
        assert facets["usage"]["stop"] == "completed" and facets["usage"]["simulated"] is True
        assert facets["inspect_scores"]["sample_digest"] == ASKED
        scorers = facets["inspect_scores"]["scorers"]
        assert {name: score["value"] for name, score in scorers.items()} == {
            "match": "C",
            "includes": "C",
            "halves": 0.5,
        }

    def test_a_graders_tokens_are_not_the_subjects(self) -> None:
        usage = _facets("graded by a grader")["usage"]
        assert (usage["tokens_input"], usage["tokens_output"], usage["turns"]) == (4, 33, 1)

    def test_tool_calls_are_read_as_an_agent_sessions_are(self) -> None:
        call = {"id": "1", "function": "bash", "arguments": {"command": "ls"}}
        messages = [{"role": "assistant", "content": "", "tool_calls": [call]}]
        found = _facets("scored", messages=messages)["response"]["tool_calls"]
        assert found == [{"name": "bash", "input": {"command": "ls"}}]

    @pytest.mark.parametrize(
        ("name", "whose", "reason"),
        [
            ("solver raised", SubjectError, "solver_failed"),
            ("scorer raised", HarnessError, "scorer_failed"),
            # Inspect does not say whether the provider or the request was at fault.
            ("model call failed", HarnessError, "model_call_failed"),
            ("a failed call raised as another", HarnessError, "model_call_failed"),
            # The solver went on without the call, and broke by itself.
            ("a failed call caught", SubjectError, "solver_failed"),
        ],
    )
    def test_whose_failure_an_errored_sample_is(
        self, name: str, whose: type[TrialError], reason: str
    ) -> None:
        with pytest.raises(whose) as failed:
            _facets(name)
        assert failed.value.reason == reason

    def test_scoring_that_breaks_before_a_scorer_starts_is_not_the_solvers(self) -> None:
        log = _log("scorer raised")
        log["samples"][0]["events"].remove(_event(log, "span_begin", type="scorer"))
        with pytest.raises(HarnessError) as failed:
            _read(log)
        assert failed.value.reason == "scorer_failed"

    def test_a_sample_that_broke_before_it_began_is_the_harnesss(self) -> None:
        """An image that cannot be fetched: the log does not say what the sample asked."""
        log = _log("solver raised", events=[])
        with pytest.raises(HarnessError) as failed:
            one_sample(log, "s2", {"digest": ASKED})
        assert failed.value.reason == "sample_failed"

    def test_a_sample_stopped_at_a_limit_is_scored_and_says_so(self) -> None:
        facets = _facets("stopped at a limit")
        assert facets["usage"]["stop"] == "time_limit"
        assert _sense(facets, scorer="match").values["inspect_passed"] is False
        with pytest.raises(SubjectError) as failed:
            _facets("stopped at a limit", scores={})
        assert failed.value.reason == "limit"

    @pytest.mark.parametrize(
        ("asked", "began", "reason"),
        [
            ("s3", {}, "not_one_sample"),
            ("s2", {"input": "2+1=?"}, "sample_changed"),
            ("s2", {"target": "3"}, "sample_changed"),
            ("s2", {"choices": ["2", "3"]}, "sample_changed"),
        ],
    )
    def test_a_log_of_another_question_is_the_harnesss(
        self, asked: str, began: dict[str, Any], reason: str
    ) -> None:
        log = _log("scored")
        _event(log, "sample_init")["sample"].update(began)
        with pytest.raises(HarnessError) as failed:
            one_sample(log, asked, {"digest": ASKED})
        assert failed.value.reason == reason
        several = _log("scored")
        several["samples"] *= 2
        with pytest.raises(HarnessError) as failed:
            one_sample(several, "s2", {"digest": ASKED})
        assert failed.value.reason == "not_one_sample"


def _said(role: str = "user", **part: Any) -> dict[str, Any]:
    content = [{"type": "text", "text": "what is it?"}, *([part] if part else [])]
    return {"input": [{"role": role, "content": content}], "target": "A", "choices": ["1", "2"]}


class TestTheDigest:
    """What a sample is pinned by, and what tells a log of another one."""

    @pytest.mark.parametrize(
        ("one", "other"),
        [
            (_said(type="image", image="data:image/png;base64,AA=="),
             _said(type="image", image="data:image/png;base64,AQ==")),
            (_said(type="image", image="https://a/1.png"),
             _said(type="image", image="https://a/2.png")),
            (_said("user"), _said("system")),
            (_said(), {**_said(), "choices": ["2", "1"]}),
            (_said(), {**_said(), "target": "B"}),
            (_said(), {**_said(), "files": {"a.csv": ""}}),
            (_said(), {**_said(), "setup": "make data"}),
            (_said(), {**_said(), "metadata": {"level": 5}}),
        ],
        ids=["image", "address", "role", "choices", "target", "files", "setup", "metadata"],
    )  # fmt: skip
    def test_two_samples_that_differ_have_two(
        self, one: dict[str, Any], other: dict[str, Any]
    ) -> None:
        assert digest_of(one) != digest_of(other)

    def test_an_address_stands_for_the_data_read_from_it_and_for_no_other_address(self) -> None:
        """Regression: the address the task gave was put over whatever the log held, so a log of
        a sample with another image had the digest of this one."""
        asked, given = "https://a/1.png", _said(type="image", image="https://a/1.png")
        read = _said(type="image", image="data:image/png;base64,AA==")
        other = _said(type="image", image="https://a/2.png")
        assert digest_of(read, addresses=[asked]) == digest_of(given)
        assert digest_of(other, addresses=[asked]) != digest_of(given)

    def test_what_inspect_makes_for_each_load_is_not_in_it(self) -> None:
        one, other = _said(), _said()
        one["input"][0]["id"], other["input"][0]["id"] = "Vg2CoMkm", "AayTXaRU"
        assert digest_of(one) == digest_of(other)


class TestTheScore:
    def test_one_of_inspects_that_calls_no_model_may_decide(self) -> None:
        seen = _sense(_facets("scored"), scorer="match")
        assert seen.values == {
            "inspect_passed": True,
            "inspect_score": 1.0,
            "inspect_aggregated": False,
        }

    def test_an_unknown_one_is_read_as_judged_unless_it_is_said_not_to_be(self) -> None:
        facets = _facets("scored")
        judged = _sense(facets, scorer="halves").values
        assert judged["judged_inspect_score"] == 0.5 and judged["judged_inspect_passed"] is False
        assert "inspect_score" not in judged
        own = _sense(facets, scorer="halves", judged=False, pass_at=0.5).values
        assert own["inspect_score"] == 0.5 and own["inspect_passed"] is True

    def test_a_scorer_that_called_a_model_is_never_read_as_if_it_had_not(self) -> None:
        under = InspectConfig(model="mockllm/model", model_roles={"grader": "mockllm/other"})
        graded = _log("graded by a grader")["samples"][0]["scores"]
        graded["model_graded_qa"]["value"] = "C"
        facets = _facets("graded by a grader", under, scores=graded)
        seen = _sense(facets, scorer="model_graded_qa")
        assert seen.values["judged_inspect_passed"] is True
        assert seen.detail["graded_by"] == ["mockllm/other"]
        # A scorer of one's own, said to call none: the log says it did.
        with pytest.raises(ValueError, match="called mockllm/other"):
            _sense(facets, scorer="model_graded_qa", judged=False)

    def test_a_model_never_grades_itself_silently(self) -> None:
        graded = _log("graded itself")["samples"][0]["scores"]
        graded["model_graded_qa"]["value"] = "C"
        with pytest.raises(ValueError, match="graded by the model under test"):
            _sense(_facets("graded itself", scores=graded), scorer="model_graded_qa")
        # Whatever name the subject gives the model, the log shows who answered and who graded.
        under = InspectConfig(model="mockllm/model-latest")
        with pytest.raises(ValueError, match="graded by the model under test"):
            _sense(_facets("graded itself", under, scores=graded), scorer="model_graded_qa")

    def test_a_model_called_while_scoring_graded_whatever_the_log_does_not_tell_apart(self) -> None:
        """A call beside the scorers, or in one whose name no score has: not known to be
        another's, it makes each score a model's, and its tokens are never the subject's."""
        renamed, beside = _log("graded by a grader"), _log("graded by a grader")
        _event(renamed, "span_begin", type="scorer")["name"] = "theirs/model_graded_qa"
        scorers = _event(beside, "span_begin", type="scorers")
        _event(beside, "model")["span_id"] = scorers["id"]
        for log in (renamed, beside):
            facets = _read(log)
            assert facets["usage"]["turns"] == 1 and facets["usage"]["tokens_input"] == 4
            with pytest.raises(ValueError, match="called mockllm/other"):
                _sense(facets, scorer="model_graded_qa", judged=False)

    @pytest.mark.parametrize(
        ("value", "why"),
        [
            (float("nan"), "gave no score: its value is nan .timed out"),
            (float("inf"), "gave no score: its value is inf .timed out"),
            (None, "gave no score: its value is None .timed out"),
            ("inf", "no single number"),
            ({"a": 1}, "no single number"),
            ([1, 0], "no single number"),
            ("mostly", "no single number"),
        ],
    )
    def test_a_score_that_is_no_number_is_no_reading_and_never_a_zero(
        self, value: Any, why: str
    ) -> None:
        facets = _facets("scored", scores={"match": {"value": value, "explanation": "timed out"}})
        with pytest.raises(ValueError, match=why):
            _sense(facets)

    def test_an_infinite_score_passes_nothing_whoever_left_it(self) -> None:
        facets = _facets("scored")
        facets["inspect_scores"]["scorers"]["match"]["value"] = float("inf")
        with pytest.raises(ValueError, match="no single number"):
            _sense(facets, scorer="match")

    def test_a_task_that_aggregates_its_own_way_is_flagged(self) -> None:
        log = _log("scored")
        log["eval"]["scorers"][0]["metrics"].append({"name": "inspect_ai/grouped"})
        facets = _read(log, reducers=["mean", "pass_at_3"])
        assert facets["inspect_scores"]["aggregates"] == ["pass_at_3", "grouped"]
        assert _sense(facets, scorer="match").values["inspect_aggregated"] is True


def _experiment(**changes: Any) -> dict[str, Any]:
    return {
        "name": "sums",
        "question": "Does it add?",
        "genre": "evaluate",
        "subjects": {"model": {"type": "inspect", "model": "mockllm/model"}},
        "probes": [
            {"id": "s2", "type": "inspect-sample", "task": "t.py@sums", "sample": "s2"},
            {"id": "s3", "type": "inspect-sample", "task": "t.py@sums", "sample": "s3"},
        ],
        "sensors": [{"type": "inspect-score", "scorer": "match"}],
        "primary": {"metric": "inspect_passed"},
        "threshold": {"op": ">=", "value": 0.5},
        **changes,
    }


class TestValidate:
    def _kinds(self, write_experiment: Write, **changes: Any) -> set[tuple[str, str]]:
        found = ix.validate(write_experiment(_experiment(**changes))).problems
        return {(problem.path, problem.kind) for problem in found}

    def test_an_experiment_on_inspect_is_valid(self, write_experiment: Write) -> None:
        assert self._kinds(write_experiment) == set()

    @pytest.mark.parametrize("sample", ["s*", "s1,s2", "s?", "s[12]"])
    def test_an_id_that_names_several_samples_is_refused(
        self, write_experiment: Write, sample: str
    ) -> None:
        probe = {"id": "p", "type": "inspect-sample", "task": "t.py@sums", "sample": sample}
        assert self._kinds(write_experiment, probes=[probe]) == {
            ("probes.0.sample", "option_invalid")
        }

    @pytest.mark.parametrize(
        "sensor",
        [{}, {"scorer": "their_scorer"}, {"scorer": "model_graded_qa"}],
        ids=["unnamed", "unknown", "model-graded"],
    )
    def test_a_score_not_known_to_be_deterministic_decides_nothing(
        self, write_experiment: Write, sensor: dict[str, Any]
    ) -> None:
        sensors = [{"type": "inspect-score", **sensor}]
        found = self._kinds(write_experiment, sensors=sensors)
        assert {kind for _, kind in found} == {"metric_unprovided"}
        judged = {"metric": "judged_inspect_passed"}
        found = self._kinds(write_experiment, sensors=sensors, primary=judged)
        assert ("primary.metric", "judged_gate") in found

    def test_how_often_a_call_is_tried_again_is_said_in_one_place_and_frozen(
        self, write_experiment: Write
    ) -> None:
        design = ix.resolve(write_experiment(_experiment()))
        assert design.defaults["subjects.model"]["max_retries"] == 5
        subject = {"type": "inspect", "model": "mockllm/model", "generate": {"max_retries": 2}}
        assert self._kinds(write_experiment, subjects={"model": subject}) == {
            ("subjects.model.generate", "option_invalid")
        }

    def test_a_known_judge_cannot_be_said_to_be_none(self, write_experiment: Write) -> None:
        sensors = [{"type": "inspect-score", "scorer": "model_graded_qa", "judged": False}]
        assert ("sensors.0.judged", "judged_gate") in self._kinds(write_experiment, sensors=sensors)

    def test_a_sensor_that_reads_spans_has_none_to_read(self, write_experiment: Write) -> None:
        """Inspect runs in a process of its own, so no span of its session is in ix's."""
        tools = {"type": "evaluator", "evaluator": "ToolCorrectness",
                 "arguments": {"expected_tools": ["bash"]}}  # fmt: skip
        found = self._kinds(write_experiment, sensors=[tools], primary={"metric": "eval_passed"})
        assert ("subjects.model", "type_unfit") in found
        plain = {"type": "evaluator", "evaluator": "Contains", "arguments": {"value": "2"}}
        assert self._kinds(
            write_experiment, sensors=[plain], primary={"metric": "eval_passed"}
        ) == set()  # fmt: skip


#: What ix reads of the task the fake Inspect has.
TASK: dict[str, Any] = {
    "samples": {
        "s2": {"sandbox": None, "digest": ASKED},
        "shell": {"sandbox": "local", "digest": ASKED},
    },
    "time_limit": None,
    "reducers": ["pass_at_3"],
}


class _Inspect:
    """An Inspect that writes a recorded log, and a task already read."""

    def __init__(self, tmp_path: Path, **task: Any) -> None:
        self.configs: dict[str, Any] = {}
        self.programs = Programs(self._eval)
        self._task = {**TASK, **task}
        self._cwd = tmp_path

    def _eval(self, argv: list[str], env: dict[str, str], cwd: Path) -> tuple[int, str, str]:
        for flag, value in zip(argv, argv[1:], strict=False):
            if flag.endswith("-config"):
                self.configs[flag] = json.loads(Path(value).read_text())
        logs = Path(argv[argv.index("--log-dir") + 1])
        logs.mkdir()
        log = _log("scored", id=argv[argv.index("--sample-id") + 1])
        (logs / "log.json").write_text(json.dumps(log))
        return 0, "", ""

    def run(self, under: Mapping[str, Any], seed: int = 0, **options: Any) -> list[str]:
        """Apply the probe, and return the command it started."""
        asked = {"task": "t.py@sums", "sample": "s2", "python": "python3",
                 "cwd": str(self._cwd), **options}  # fmt: skip
        target = Target(subject="s", facets={"inspect_model": InspectConfig(**under)})
        probe = made("probe", "inspect-sample", asked, launcher=self.programs)
        with mock.patch.object(inspect_samples, "_task", lambda config: self._task):
            asyncio.run(probe.apply(target, seed=seed))
        return self.programs.started[-1][0]


class TestTheCommand:
    def test_one_sample_once_with_what_the_file_says(self, tmp_path: Path) -> None:
        inspect = _Inspect(tmp_path)
        argv = inspect.run(
            {
                "model": "mockllm/model", "solver": "t.py@react", "solver_args": {"n": 2},
                "model_roles": {"grader": "mockllm/other"}, "generate": {"temperature": 0},
                "sandbox": "docker",
            },
            task_args={"shift": 1},
        )  # fmt: skip
        assert argv[:5] == ["python3", "-m", "inspect_ai", "eval", "t.py@sums"]

        def value(flag: str) -> str:
            return argv[argv.index(flag) + 1]

        assert (value("--sample-id"), value("--epochs")) == ("s2", "1")
        assert "--no-epochs-reducer" in argv  # a pass_at(3) refuses a single epoch
        assert value("--ctl-server") == "false" and value("--log-format") == "json"
        assert value("--model-role") == "grader=mockllm/other"
        assert (value("--solver"), value("--sandbox")) == ("t.py@react", "docker")
        assert inspect.configs["--task-config"] == {"shift": 1}
        assert inspect.configs["--solver-config"] == {"n": 2}
        generate = inspect.configs["--generate-config"]
        # Inspect retries without end unless told; and a seed is one a provider can take.
        assert generate == {"max_retries": 5, "seed": 1, "temperature": 0}
        inspect.run({"model": "mockllm/model", "max_retries": 0})
        assert inspect.configs["--generate-config"]["max_retries"] == 0

    def test_the_seed_and_the_time_the_file_gives_stand(self, tmp_path: Path) -> None:
        inspect = _Inspect(tmp_path, time_limit=30)
        argv = inspect.run({"model": "mockllm/model", "generate": {"seed": 5}}, timeout="2m")
        assert inspect.configs["--generate-config"]["seed"] == 5
        assert argv[argv.index("--time-limit") + 1] == "30"  # the task's own, being shorter
        argv = _Inspect(tmp_path).run({"model": "mockllm/model"}, timeout="2m")
        assert argv[argv.index("--time-limit") + 1] == "120"

    def test_no_variable_sets_what_the_file_does_not_say(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """``INSPECT_EVAL_LIMIT`` and the rest set Inspect's options, from the environment and
        from the ``.env`` file Inspect reads by itself, which leaves a variable that is set."""
        monkeypatch.setenv("INSPECT_EVAL_MODEL", "openai/gpt-5")
        monkeypatch.setenv("OPENAI_API_KEY", "sk-hunter2")
        (tmp_path / ".env").write_text("INSPECT_EVAL_TEMPERATURE=1\nOTHER=2\n")
        inspect = _Inspect(tmp_path)
        inspect.run({"model": "mockllm/model"})
        ((argv, env, _),) = inspect.programs.started
        assert "INSPECT_EVAL_MODEL" not in env and env["INSPECT_EVAL_TEMPERATURE"] == ""
        assert env["OPENAI_API_KEY"] == "sk-hunter2" and "sk-hunter2" not in " ".join(argv)

    def test_a_local_sandbox_is_refused_before_the_sample_runs(self, tmp_path: Path) -> None:
        inspect = _Inspect(tmp_path)
        with pytest.raises(HarnessError) as failed:
            inspect.run({"model": "mockllm/model"}, sample="shell")
        assert failed.value.reason == "sandbox_local" and inspect.programs.started == []
        for sandbox in ("local", "docker"):  # allowed by name, or replaced
            inspect.run({"model": "mockllm/model", "sandbox": sandbox}, sample="shell")

    def test_a_sample_that_is_not_the_one_pinned_is_refused(self, tmp_path: Path) -> None:
        inspect = _Inspect(tmp_path)
        inspect.run({"model": "mockllm/model"}, sample_digest=ASKED)
        pinned: list[tuple[dict[str, Any], str]] = [
            ({"sample_digest": "sha256:0"}, "sample_changed"),
            ({"sample": "s9"}, "no_sample"),
        ]
        for change, reason in pinned:
            with pytest.raises(HarnessError) as failed:
                inspect.run({"model": "mockllm/model"}, **change)
            assert failed.value.reason == reason
        assert len(inspect.programs.started) == 1


def test_model_calls_are_counted_and_the_mock_calls_none() -> None:
    def calls(model: str, **roles: str) -> int:
        subject = made("subject", "inspect", {"model": model, "model_roles": roles})
        counted: int = subject.model_calls()
        return counted

    assert calls("mockllm/model") == 0
    assert calls("openai/gpt-5") == 1
    assert calls("openai/gpt-5", grader="openai/gpt-5") == 2


def test_a_program_stopped_early_is_first_interrupted(tmp_path: Path) -> None:
    """Inspect brings its sandbox down on Ctrl-C, and a SIGTERM would leave it up."""
    code = (
        "import signal, sys, time, pathlib\n"
        "def down(*_):\n    pathlib.Path('down').write_text('cleaned up'); sys.exit(0)\n"
        "signal.signal(signal.SIGINT, down)\n"
        "pathlib.Path('up').write_text('')\ntime.sleep(60)\n"
    )
    began = time.monotonic()
    with pytest.raises(HarnessError) as failed:
        asyncio.run(
            run_to_end(
                MatrixLauncher(),
                [sys.executable, "-c", code],
                cwd=str(tmp_path),
                env=dict(os.environ),
                timeout_s=2,
                interrupt_s=20,
            )  # fmt: skip
        )
    assert failed.value.reason == "timeout" and (tmp_path / "up").exists()
    assert (tmp_path / "down").read_text() == "cleaned up"
    assert time.monotonic() - began < 15


INSPECT = os.environ.get("IX_TEST_INSPECT_PYTHON", "")

TASKS = """
import base64, pathlib
from inspect_ai import Epochs, Task, task
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.model import ChatMessageSystem, ChatMessageUser, ContentImage, ContentText
from inspect_ai.scorer import match, model_graded_qa
from inspect_ai.solver import generate, solver

@solver
def adds():
    async def solve(state, generate):
        first, second = state.input_text.rstrip("=?").split("+")
        state.output.completion = str(int(first) + int(second))
        return state
    return solve

@task
def sums(graded=False):
    samples = [Sample(id=f"s{n}", input=f"{n}+0=?", target=str(n)) for n in range(4)]
    return Task(dataset=samples, solver=generate(), scorer=model_graded_qa() if graded else match(),
                epochs=Epochs(5, "pass_at_3"))

@task
def shell():
    return Task(dataset=[Sample(id="a", input="hi", target="hi")], sandbox="local",
                solver=generate(), scorer=match())

@task
def shuffled():
    data = MemoryDataset([Sample(input=f"{n}", target=f"{n}") for n in range(500)])
    data.shuffle()
    return Task(dataset=data, solver=generate(), scorer=match())

@solver
def writes():
    async def solve(state, generate):
        state.metadata["seen"] = True
        return await generate(state)
    return solve

def shown(image):
    return [ChatMessageUser(content=[ContentText(text="what is it?"), ContentImage(image=image)])]

@task
def many(address):
    pathlib.Path("a.png").write_bytes(b"an image")
    data = "data:image/png;base64," + base64.b64encode(b"another").decode()
    return Task(solver=writes(), scorer=match(), dataset=[
        Sample(id="choices", input="2+2=?", choices=["3", "4"], target="B"),
        Sample(id="files", input="hi", target="hi", files={"a.csv": "1,2"}, setup="echo hi",
               metadata={"level": 1, "of": None, "odds": (0.5, float("nan"))}),
        Sample(id="long", input="hi " * 200, target=["hi", "ho"]),
        Sample(id="roles", input=[ChatMessageSystem(content="be brief " * 40),
                                  ChatMessageUser(content="hi")], target="hi"),
        Sample(id="named", input=shown("a.png"), target="a cat"),
        Sample(id="inline", input=shown(data), target="a cat"),
        Sample(id="fetched", input=shown(address), target="a cat"),
    ])
"""


class _Image(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.end_headers()
        self.wfile.write(b"a third image")

    def log_message(self, *args: Any) -> None:
        return None


@pytest.mark.skipif(
    not INSPECT, reason="real Inspect: IX_TEST_INSPECT_PYTHON=<a python that has it>"
)
class TestAgainstInspect:
    def _run(self, write_experiment: Write, name: str, **changes: Any) -> ix.Report:
        data = _experiment(**changes)
        data["probes"] = [{**probe, "python": INSPECT} for probe in data["probes"]]
        file = write_experiment(data, name)
        (file.parent / "t.py").write_text(TASKS)
        self.plan = ix.plan(file)
        return ix.run(file, exploratory=True)

    def test_a_task_is_run_a_sample_at_a_time_and_its_reducer_is_flagged(
        self, write_experiment: Write, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("INSPECT_EVAL_LIMIT", "1")  # would run another sample, or none
        subject = {"type": "inspect", "model": "mockllm/model", "solver": "t.py@adds"}
        report = self._run(write_experiment, "adds", subjects={"model": subject})
        assert self.plan.runnable, self.plan.unmet
        assert report.simulated == "all" and report.analysis.failures == ()
        assert report.analysis.findings[0].outcome == "holds"
        assert len(report.flags) == 1 and "several epochs" in report.flags[0]

    @pytest.mark.parametrize(
        ("changes", "owner", "reason"),
        [
            ({"probes": [{"id": "a", "type": "inspect-sample", "task": "t.py@shell",
                          "sample": "a"}]}, "harness", "sandbox_local"),
            ({"probes": [{"id": "a", "type": "inspect-sample", "task": "t.py@shuffled",
                          "sample": 7}]}, "harness", "sample_changed"),
            ({"probes": [{"id": "a", "type": "inspect-sample", "task": "t.py@sums", "sample": "s2",
                          "task_args": {"graded": True}}],
              "sensors": [{"type": "inspect-score", "scorer": "model_graded_qa"}],
              "genre": "characterize", "threshold": None, "factors": {"n": [1]},
              "primary": {"metric": "judged_inspect_passed"}}, "sensor", "error"),
        ],
        ids=["a local sandbox", "an unseeded shuffle", "a model that grades itself"],
    )  # fmt: skip
    def test_what_would_mislead_is_refused(
        self, write_experiment: Write, changes: dict[str, Any], owner: str, reason: str
    ) -> None:
        changes = {key: value for key, value in changes.items() if value is not None}
        data = {"threshold": None} if changes.get("genre") == "characterize" else {}
        report = self._run(write_experiment, "refused", **data, **changes)
        assert {(f.owner, f.reason) for f in report.analysis.failures} == {(owner, reason)}

    def test_the_sample_a_log_opens_with_is_the_one_the_task_held(
        self, write_experiment: Write
    ) -> None:
        """Whatever is in it, wherever Inspect puts it in its log, and whatever the solver does
        to it: a trial that was not told so would fail (``sample_changed``)."""
        with HTTPServer(("127.0.0.1", 0), _Image) as served:
            Thread(target=served.serve_forever, daemon=True).start()
            address = f"http://127.0.0.1:{served.server_port}/a.png"
            names = ["choices", "files", "long", "roles", "named", "inline", "fetched"]
            probes = [{"id": name, "type": "inspect-sample", "task": "t.py@many", "sample": name,
                       "task_args": {"address": address}} for name in names]  # fmt: skip
            report = self._run(
                write_experiment, "many", probes=probes, genre="check", threshold=None, repeats=1
            )
            served.shutdown()
        assert report.analysis.failures == ()
        assert report.trials.carried_out == len(names)

    def test_a_sample_the_task_does_not_have_is_said_before_the_run(
        self, write_experiment: Write
    ) -> None:
        probe = {"id": "z", "type": "inspect-sample", "task": "t.py@sums", "sample": "z"}
        with pytest.raises(ix.ConfigError, match="no sample z"):
            self._run(write_experiment, "missing", probes=[probe])
        assert not self.plan.runnable
