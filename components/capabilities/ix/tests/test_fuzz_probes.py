"""The probes that fuzz: what each asks its tool, what it reads of the answer, and whose failure
it is when there is none (record 2026-12-24, §2).

The parsers read output the real tools wrote (``data/``), handed over by a launcher that starts
nothing. ``fuzz-target`` runs a program that keeps libFuzzer's protocol and is no fuzzer. The
last classes run the real Hypothesis and Schemathesis where the machine names an environment that
has them, since what ix's pytest plugin changes in Hypothesis only Hypothesis can show.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from ix_fakes import Programs, made

import ix
from ix.adapters._out.fuzz.campaigns import REPLAYS, campaign_seed
from ix.adapters._out.matrix_process import MatrixLauncher
from ix.extension import Campaign, HarnessError, Interaction, Target

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")

Write = Any  # the write_experiment fixture

DATA = Path(__file__).parent / "data"
RECORDED: dict[str, Any] = json.loads((DATA / "hypothesis-campaign.json").read_text())
SCHEMATHESIS: dict[str, Any] = json.loads((DATA / "schemathesis.json").read_text())
SEED = 2**32 - 1


def _apply(
    launcher: Any, name: str, options: Mapping[str, Any], *, seed: int = SEED, **facets: Any
) -> Campaign:
    probe = made("probe", name, options, launcher=launcher)
    left = asyncio.run(probe.apply(Target(subject="s", facets=facets), seed=seed))
    found: Campaign = left["campaign"]
    return found


def _refused(launcher: Any, name: str, options: Mapping[str, Any], **facets: Any) -> str:
    with pytest.raises(HarnessError) as failed:
        _apply(launcher, name, options, **facets)
    return failed.value.reason


def test_a_seed_is_one_every_tool_can_take() -> None:
    """libFuzzer reads 0 as "choose one", and a trial's seed is any 32 bits."""
    seeds = [campaign_seed(seed) for seed in (0, 1, 2**31 - 2, 2**31 - 1, SEED)]
    assert all(1 <= seed < 2**31 for seed in seeds)
    assert len({campaign_seed(seed) for seed in range(1000)}) == 1000


def test_the_sensor_says_nothing_of_the_property_when_nothing_repeated() -> None:
    broke = {"key": "k", "input": "xs=[1]", "failure": "E", "repeat": "run", "repeated": False}
    campaign = {"tool": "t", "seed": 3, "inputs_tried": 5, "property_held": None,
                "distinct_failures": 1, "counterexamples": [broke]}  # fmt: skip
    interaction = Interaction(
        seq=0, subject="s", role="subject", started_ns=0, duration_ns=1,
        observations={"campaign": campaign},
    )  # fmt: skip
    seen = asyncio.run(made("sensor", "counterexample").sense(interaction, truth={}))
    assert "property_held" not in seen.values and seen.values["inputs_tried"] == 5
    assert seen.detail["unrepeated"]["input"] == "xs=[1]" and seen.detail["seed"] == 3


# --- property ---


def _pytest(
    first: Mapping[str, Any], again: str = "failed"
) -> Callable[[list[str], dict[str, str], Path], tuple[int, str, str]]:
    """The project's pytest under ix's plugin: it reports ``first``, and ``again`` as how a
    replay ended."""

    def program(argv: list[str], env: dict[str, str], cwd: Path) -> tuple[int, str, str]:
        asked = json.loads(env["IX_PROPERTY"])
        said = {**first} if asked["replay"] is None else {**first, "outcome": again, "failing": []}
        written = json.dumps(said).replace("/tree/", f"{cwd}/")
        Path(asked["report"]).write_text(written)
        return 1, "", ""

    return program


def _project(tmp_path: Path) -> dict[str, Any]:
    (tmp_path / "test_prop.py").write_text("")
    (tmp_path / ".venv").mkdir()
    return {"test": "test_prop.py::test_keeps_first_seen_order", "cwd": str(tmp_path),
            "python": ".venv/bin/python"}  # fmt: skip


class TestTheProperty:
    def test_what_it_found_is_run_again_alone_and_told_as_a_person_repeats_it(
        self, tmp_path: Path
    ) -> None:
        programs = Programs(_pytest(RECORDED))
        found = _apply(programs, "property", _project(tmp_path))
        assert (found.property_held, found.inputs_tried, found.distinct_failures) == (False, 124, 1)
        broke = found.smallest
        assert broke is not None
        assert broke.input == "test_keeps_first_seen_order(xs=[0, 0, 0, 0, 0, 2, 1])"
        assert broke.failure == "AssertionError at test_prop.py:10"  # not the copy's path
        assert "@reproduce_failure('6.177.1', b'AXic" in broke.repeat
        assert f"cd {tmp_path} && PYTHONHASHSEED={found.seed} .venv/bin/python" in broke.repeat
        asked = [json.loads(env["IX_PROPERTY"]) for _, env, _ in programs.started]
        searched, *again = asked
        assert len(again) == REPLAYS
        replayed = again[-1]
        assert searched["replay"] is None and searched["seed"] == found.seed
        assert replayed["replay"] == ["6.177.1", "AXicY3RkYERBTIyOjAwAFdEB0g=="]

    def test_each_campaign_has_a_copy_a_temporary_directory_and_hashes_of_its_own(
        self, tmp_path: Path
    ) -> None:
        clean = {**RECORDED, "outcome": "passed", "failing": []}
        programs = Programs(_pytest(clean))
        options = _project(tmp_path)
        for seed in (1, 2):
            assert _apply(programs, "property", options, seed=seed).property_held is True
        ((argv, first, one), (_, second, other)) = programs.started
        assert argv[0] == str(tmp_path / ".venv/bin/python")  # the copy has no environment
        assert one != other and tmp_path not in (one, other)
        for name in ("TMPDIR", "PYTHONHASHSEED", "HYPOTHESIS_STORAGE_DIRECTORY"):
            assert first[name] != second[name], name
        assert not one.exists()  # and nothing is left of it

    @pytest.mark.parametrize(
        ("seen", "reason"),
        [
            ({"tests": []}, "not_one_test"),
            ({"tests": [{"id": "a", "property": True}] * 2}, "not_one_test"),
            ({"tests": [{"id": "a", "property": False}]}, "not_a_property"),
            ({"outcome": "setup failed", "failing": []}, "campaign_failed"),
            ({"outcome": "skipped", "failing": []}, "campaign_failed"),
            ({"outcome": "unsound", "failing": [], "last_failing": None}, "campaign_failed"),
            ({"outcome": "passed", "failing": [], "tried": 0}, "no_inputs"),
        ],
    )
    def test_a_search_that_did_not_happen_is_the_harnesss(
        self, tmp_path: Path, seen: dict[str, Any], reason: str
    ) -> None:
        programs = Programs(_pytest({**RECORDED, **seen}))
        assert _refused(programs, "property", _project(tmp_path)) == reason

    @pytest.mark.parametrize(
        "seen",
        [
            {},
            {"outcome": "unsound", "failing": [], "error": "Flaky"},
            {"outcome": "unsound", "error": "FlakyFailure"},
        ],
        ids=[
            "it passed when ix ran it again",
            "Hypothesis could not repeat it",
            "Hypothesis could not repeat it, and names the input",
        ],
    )
    def test_a_failure_that_does_not_repeat_neither_holds_nor_falsifies(
        self, tmp_path: Path, seen: dict[str, Any]
    ) -> None:
        programs = Programs(_pytest({**RECORDED, **seen}, again="passed"))
        found = _apply(programs, "property", _project(tmp_path))
        assert found.property_held is None and not found.counterexamples[0].repeated

    def test_an_input_that_fails_only_sometimes_neither_holds_nor_falsifies(
        self, tmp_path: Path
    ) -> None:
        ends = iter(["failed", "failed", "passed"])

        def program(argv: list[str], env: dict[str, str], cwd: Path) -> tuple[int, str, str]:
            replay = json.loads(env["IX_PROPERTY"])["replay"] is not None
            return _pytest(RECORDED, again=next(ends) if replay else "")(argv, env, cwd)

        found = _apply(Programs(program), "property", _project(tmp_path))
        assert found.property_held is None and next(ends, None) is None

    def test_what_a_search_left_behind_is_not_there_when_an_input_is_run_again(
        self, tmp_path: Path
    ) -> None:
        """A failure that needs the leftovers would else read as falsified, and the command the
        report prints would pass."""

        def program(argv: list[str], env: dict[str, str], cwd: Path) -> tuple[int, str, str]:
            left = [cwd / "left", Path(env["TMPDIR"], "left")]
            poisoned = any(file.exists() for file in left)
            for file in left:
                file.write_text("")
            return _pytest(RECORDED, again="failed" if poisoned else "passed")(argv, env, cwd)

        programs = Programs(program)
        assert _apply(programs, "property", _project(tmp_path)).property_held is None


# --- api-fuzz ---


def _schemathesis(
    report: Mapping[str, Any] | None, *, replayed: int = 1, crashes: bool = True
) -> Callable[[list[str], dict[str, str], Path], tuple[int, str, str]]:
    def program(argv: list[str], env: dict[str, str], cwd: Path) -> tuple[int, str, str]:
        if "replay" in argv:
            return replayed, "", ""
        if report is None:
            return 2, "", f"could not connect as {env.get('IX_HEADER_0')}"
        Path(argv[argv.index("--report-json-path") + 1]).write_text(json.dumps(report))
        if report["test_cases"]["unique_failures"] and crashes:
            kept = cwd / "cache" / "crashes" / "one"
            kept.mkdir(parents=True)
            (kept / "manifest.json").write_text("{}")
            (kept / "GET_div.json").write_text(json.dumps(SCHEMATHESIS["crash"]))
        return int(report["exit_code"]), "", ""

    return program


SPEC = {"spec": "http://127.0.0.1:8942/openapi.json"}
URL = "http://127.0.0.1:8942"


class TestTheApi:
    def test_a_failure_is_sent_again_and_told_by_the_request_that_makes_it(self) -> None:
        programs = Programs(_schemathesis(SCHEMATHESIS["report"]))
        found = _apply(programs, "api-fuzz", SPEC, url=URL)
        assert (found.property_held, found.inputs_tried, found.distinct_failures) == (False, 53, 1)
        broke = found.smallest
        assert broke is not None and broke.input == "GET /div?a=0&b=0"
        assert broke.key == "GET /div: not_a_server_error"
        assert broke.repeat == "curl -X GET 'http://127.0.0.1:8942/div?a=0&b=0'"
        (search, _, _), (replay, _, _), *_ = programs.started
        assert len(programs.started) == 1 + REPLAYS
        assert replay[-5:-1] == ["replay", "--keep", "--url", URL]
        assert replay[-1].endswith("GET_div.json")
        for flag, value in [("--seed", str(found.seed)), ("--generation-database", "none")]:
            assert search[search.index(flag) + 1] == value
        again = Programs(_schemathesis(SCHEMATHESIS["report"], replayed=0))
        assert _apply(again, "api-fuzz", SPEC, url=URL).property_held is None
        # One that could not be sent again did not pass either.
        broken = Programs(_schemathesis(SCHEMATHESIS["report"], replayed=2))
        assert _refused(broken, "api-fuzz", SPEC, url=URL) == "replay_failed"

    def test_it_sends_requests_to_the_subject_whatever_the_specification_names(self) -> None:
        programs = Programs(_schemathesis(SCHEMATHESIS["report"]))
        _apply(programs, "api-fuzz", SPEC, url=f"{URL}/v2")
        argv = programs.started[0][0]
        assert argv[argv.index("--origin") + 1] == URL

    def test_a_credential_is_in_no_file_no_argument_and_no_message(self) -> None:
        held: list[str] = []
        failing = _schemathesis(None)

        def program(argv: list[str], env: dict[str, str], cwd: Path) -> tuple[int, str, str]:
            held.extend(file.read_text() for file in cwd.rglob("*") if file.is_file())
            held.extend(argv)
            assert env["IX_HEADER_0"] == "Bearer hunter2-hunter2"
            return failing(argv, env, cwd)

        headers = {"Authorization": "Bearer hunter2-hunter2"}
        with pytest.raises(HarnessError) as failed:
            _apply(Programs(program), "api-fuzz", SPEC, url=URL, headers=headers)
        assert "could not connect as [hidden]" in str(failed.value)
        assert held and not any("hunter2" in text for text in held)
        assert any('keys-to-sanitize = ["authorization"]' in text for text in held)

    @pytest.mark.parametrize(
        ("changed", "reason"),
        [
            (None, "tool_failed"),
            ({"errors": [{"title": "Connection failed", "count": 1}]}, "tool_failed"),
            ({"stop_reason": "interrupted"}, "tool_failed"),
            ({"complete": False}, "tool_failed"),
            ({"test_cases": {"generated": 0, "unique_failures": 0}, "exit_code": 0}, "no_inputs"),
        ],
    )
    def test_a_search_that_did_not_happen_is_the_harnesss(
        self, changed: dict[str, Any] | None, reason: str
    ) -> None:
        report = None if changed is None else {**SCHEMATHESIS["report"], **changed}
        programs = Programs(_schemathesis(report))
        assert _refused(programs, "api-fuzz", SPEC, url=URL) == reason

    def test_a_failure_it_reports_and_keeps_no_request_of_is_never_a_clean_campaign(self) -> None:
        programs = Programs(_schemathesis(SCHEMATHESIS["report"], crashes=False))
        assert _refused(programs, "api-fuzz", SPEC, url=URL) == "tool_failed"

    def test_what_the_tool_warned_of_goes_with_the_campaign(self) -> None:
        """Requests that were all refused for want of a login break nothing, and a clean
        campaign of them would say so little that a reader must know."""
        report = {
            **SCHEMATHESIS["report"], "exit_code": 0, "warnings": {"missing_auth": ["GET /div"]},
            "test_cases": {"generated": 9, "unique_failures": 0},
        }  # fmt: skip
        found = _apply(Programs(_schemathesis(report)), "api-fuzz", SPEC, url=URL)
        assert found.property_held is True
        assert found.notes == ("schemathesis warned missing_auth of GET /div",)


# --- fuzz-target ---


def _target(tmp_path: Path, how: str, **options: Any) -> dict[str, Any]:
    shutil.copy(DATA / "fuzz_target.py", tmp_path / "target.py")
    return {"command": [sys.executable, "target.py", how], "cwd": str(tmp_path), "runs": 50,
            **options}  # fmt: skip


class TestTheFuzzTarget:
    """Against a program that keeps libFuzzer's protocol and is no fuzzer."""

    launcher = MatrixLauncher()

    def test_an_input_that_breaks_it_is_kept_as_a_file_and_run_again(self, tmp_path: Path) -> None:
        found = _apply(self.launcher, "fuzz-target", _target(tmp_path, "crash"))
        assert (found.property_held, found.inputs_tried, found.distinct_failures) == (False, 50, 1)
        broke = found.smallest
        assert broke is not None and broke.input == r"b'!\x00\xff'"
        # The sanitizer says where: the same place is the same failure, whatever the input.
        assert broke.key == "AddressSanitizer: heap-buffer-overflow parse.c:7:3 in parse"
        kept = Path(broke.artifact)
        assert kept.parent == tmp_path / ".ix" / "artifacts" and kept.read_bytes() == b"!\x00\xff"
        assert broke.repeat.startswith(f"cd {tmp_path} && ")
        assert broke.repeat.endswith(f"target.py crash .ix/artifacts/{kept.name}")
        assert os.waitstatus_to_exitcode(os.system(f"{broke.repeat} 2>/dev/null")) == 77

    def test_campaigns_share_no_corpus_and_no_directory(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "seeds").mkdir()
        (tmp_path / "seeds" / "a").write_text("a")
        log = tmp_path / "log"
        monkeypatch.setenv("FUZZ_TARGET_LOG", str(log))
        options = _target(tmp_path, "clean", corpus=str(tmp_path / "seeds"))
        for seed in (0, 1):
            assert _apply(self.launcher, "fuzz-target", options, seed=seed).property_held is True
        first, second = (json.loads(line) for line in log.read_text().splitlines())
        assert first["corpus"] == second["corpus"] == ["a"]  # what the first grew is gone
        assert [entry.name for entry in (tmp_path / "seeds").iterdir()] == ["a"]
        assert (first["seed"], second["seed"]) == ("1", "2")
        assert first["cwd"] != second["cwd"] and first["tmp"] != second["tmp"]

    @pytest.mark.parametrize("how", ["once", "leftovers"])
    def test_an_input_that_does_not_break_it_again_decides_nothing(
        self, tmp_path: Path, how: str
    ) -> None:
        found = _apply(self.launcher, "fuzz-target", _target(tmp_path, how))
        assert found.property_held is None and found.counterexamples[0].artifact

    def test_a_target_that_writes_more_than_is_kept_still_broke_on_it(self, tmp_path: Path) -> None:
        found = _apply(self.launcher, "fuzz-target", _target(tmp_path, "talks"))
        assert found.property_held is False

    def test_a_target_that_ends_before_it_runs_the_input_again_did_not_break_on_it(
        self, tmp_path: Path
    ) -> None:
        options = _target(tmp_path, "starts-once")
        assert _refused(self.launcher, "fuzz-target", options) == "replay_failed"

    @pytest.mark.parametrize(("how", "reason"), [("dies", "tool_failed"), ("silent", "no_inputs")])
    def test_a_search_that_did_not_happen_is_the_harnesss(
        self, tmp_path: Path, how: str, reason: str
    ) -> None:
        assert _refused(self.launcher, "fuzz-target", _target(tmp_path, how)) == reason


def test_a_campaign_past_its_time_was_not_carried_out(tmp_path: Path) -> None:
    (tmp_path / "slow.py").write_text("import time; time.sleep(30)")
    options = {"command": [sys.executable, "slow.py"], "cwd": str(tmp_path), "timeout": "300ms"}
    assert _refused(MatrixLauncher(), "fuzz-target", options) == "timeout"


def test_what_is_missing_is_said_before_a_run_with_how_to_install_it(tmp_path: Path) -> None:
    (tmp_path / "test_x.py").write_text("")
    launcher = MatrixLauncher()
    options = {"test": "test_x.py::test_y", "python": sys.executable}
    *_, tools = made("probe", "property", options, launcher=launcher).requirements(
        base=str(tmp_path)
    )
    assert not tools.holds and "hypothesis" in tools.why and "uv pip install" in tools.fix
    asked = {**SPEC, "schemathesis": "no-such-schemathesis"}
    (program,) = made("probe", "api-fuzz", asked, launcher=launcher).requirements(
        base=str(tmp_path)
    )
    assert not program.holds and "uv tool install schemathesis" in program.fix


# --- against the real tools ---

HYPOTHESIS = os.environ.get("IX_TEST_HYPOTHESIS_PYTHON", "")
SCHEMATHESIS_PROGRAM = os.environ.get("IX_TEST_SCHEMATHESIS", "")

PROPERTIES = """
import os, pathlib
import pytest
from hypothesis import Phase, example, given, seed, settings, strategies as st
from hypothesis.stateful import RuleBasedStateMachine, rule

SEEN = pathlib.Path(__file__).parent / "seen"

@settings(max_examples=5, derandomize=True)
@seed(1)
@given(st.integers(0, 10**9))
def test_draws(n):
    with open(os.environ["DRAWN"], "a") as sink:
        sink.write(f"{n} ")

@given(st.integers())
def test_small(n):
    assert n < 1000

@given(st.integers())
@example(-7)
def test_example(n):
    assert n != -7

@settings(phases=[Phase.explicit])
@example(1)
@given(st.integers())
def test_no_search(n):
    assert n <= 10

@settings(phases=[Phase.generate])
@given(st.integers())
def test_no_shrinking(n):
    assert n <= 10

@example(1)
@given(st.integers())
def test_true(n): pass

@given(st.integers(0, 50))
def test_leftovers(n):
    if n == 5: SEEN.write_text("")
    assert n == 5 or not SEEN.exists()

@given(st.integers())
def test_two(n):
    if n > 100: raise ValueError(n)
    if n < -100: raise KeyError(n)

@given(st.integers())
def test_first_time_only(n):
    first = not SEEN.exists()
    SEEN.write_text("")
    assert not first

@given(st.integers().filter(lambda n: False))
def test_unsatisfiable(n): pass

@pytest.fixture
def broken(): raise RuntimeError("no database")

@given(st.integers())
def test_fixture(broken, n): pass

class Store(RuleBasedStateMachine):
    def __init__(self):
        super().__init__(); self.count = 0
    @rule()
    def add(self):
        self.count += 1; assert self.count < 4

TestStore = Store.TestCase
"""


@pytest.mark.skipif(
    not HYPOTHESIS, reason="real Hypothesis: IX_TEST_HYPOTHESIS_PYTHON=<a python that has it>"
)
class TestAgainstHypothesis:
    def _campaign(self, tmp_path: Path, test: str, *, seed: int = 1, **options: Any) -> Campaign:
        (tmp_path / "test_p.py").write_text(PROPERTIES)
        options = {"test": f"test_p.py::{test}", "cwd": str(tmp_path), "python": HYPOTHESIS,
                   "max_examples": 200, **options}  # fmt: skip
        return _apply(MatrixLauncher(), "property", options, seed=seed)

    def test_the_seed_and_the_effort_are_the_campaigns_whatever_the_test_says(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Hypothesis turns ``derandomize`` on by itself where ``CI`` is set, and a test may fix
        its own seed: every campaign would then try the same inputs."""
        monkeypatch.setenv("CI", "true")
        drawn = []
        for at, seed in enumerate((1, 1, 2)):
            monkeypatch.setenv("DRAWN", str(tmp_path / f"drawn-{at}"))
            found = self._campaign(tmp_path, "test_draws", seed=seed, max_examples=40)
            assert found.property_held is True and found.inputs_tried == 40
            drawn.append((tmp_path / f"drawn-{at}").read_text())
        assert drawn[0] == drawn[1] != drawn[2]

    @pytest.mark.parametrize(
        ("test", "shown", "failures"),
        [("test_small", "n=1000", 1), ("test_example", "example", 1), ("test_two", "n=", 2),
         ("TestStore::runTest", "state.add()", 1)],
    )  # fmt: skip
    def test_what_breaks_a_property_is_found_shrunk_and_repeated(
        self, tmp_path: Path, test: str, shown: str, failures: int
    ) -> None:
        found = self._campaign(tmp_path, test)
        assert found.property_held is False and found.distinct_failures == failures
        assert found.smallest is not None and shown in found.smallest.input
        assert all(one.repeated for one in found.counterexamples)

    @pytest.mark.parametrize("test", ["test_no_search", "test_no_shrinking"])
    def test_it_searches_and_shrinks_whatever_the_test_leaves_out(
        self, tmp_path: Path, test: str
    ) -> None:
        found = self._campaign(tmp_path, test)
        assert found.property_held is False
        assert found.smallest is not None and "n=11" in found.smallest.input

    def test_it_searches_whatever_the_projects_profile_leaves_out(self, tmp_path: Path) -> None:
        (tmp_path / "conftest.py").write_text(
            "from hypothesis import Phase, settings\n"
            "settings.register_profile('quick', phases=[Phase.explicit])\n"
            "settings.load_profile('quick')\n"
        )
        assert self._campaign(tmp_path, "test_small").property_held is False

    def test_an_example_the_test_brings_is_no_input_of_the_search(self, tmp_path: Path) -> None:
        """Every campaign tries the same ones, so a limit that rests on them would be false."""
        assert self._campaign(tmp_path, "test_true", max_examples=40).inputs_tried == 40

    @pytest.mark.parametrize("test", ["test_first_time_only", "test_leftovers"])
    def test_one_that_does_not_fail_from_a_fresh_copy_decides_nothing(
        self, tmp_path: Path, test: str
    ) -> None:
        assert self._campaign(tmp_path, test).property_held is None

    @pytest.mark.parametrize("test", ["test_unsatisfiable", "test_fixture"])
    def test_a_test_that_cannot_search_is_the_harnesss(self, tmp_path: Path, test: str) -> None:
        with pytest.raises(HarnessError):
            self._campaign(tmp_path, test)

    def test_nothing_is_left_beside_the_code(self, tmp_path: Path) -> None:
        self._campaign(tmp_path, "test_small")
        assert [entry.name for entry in tmp_path.iterdir()] == ["test_p.py"]

    def test_an_experiment_is_falsified_or_is_not(self, write_experiment: Write) -> None:
        for test, verdict in [("test_small", "falsified"), ("test_true", "not falsified")]:
            file = write_experiment(
                {
                    "name": "small", "question": "Is every integer small?", "genre": "fuzz",
                    "subjects": {"n": {"type": "code", "files": ["test_p.py"]}},
                    "probes": [{"id": "p", "type": "property", "test": f"test_p.py::{test}",
                                "python": HYPOTHESIS, "max_examples": 200}],
                    "primary": {"metric": "property_held"}, "repeats": 2,
                },
                verdict.replace(" ", "-"),
            )  # fmt: skip
            (file.parent / "test_p.py").write_text(PROPERTIES)
            assert ix.plan(file).runnable
            report = ix.run(file, exploratory=True)
            assert report.indication == verdict, report.analysis


API = """
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        asked = urlsplit(self.path)
        code, body = 200, b"{}"
        if asked.path != "/v1/half":
            code = 404
        elif parse_qs(asked.query).get("b") == ["0"]:
            code = 500
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args): pass

HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
"""

#: A specification that names another server than the subject.
OPENAPI = {
    "openapi": "3.0.0",
    "info": {"title": "t", "version": "1"},
    "servers": [{"url": "http://api.invalid/v1"}],
    "paths": {
        "/half": {
            "get": {
                "parameters": [
                    {"name": "b", "in": "query", "required": True, "schema": {"type": "integer"}}
                ],
                "responses": {"200": {"description": "ok"}},
            }
        }
    },
}


@pytest.mark.skipif(
    not SCHEMATHESIS_PROGRAM, reason="real Schemathesis: IX_TEST_SCHEMATHESIS=<the program>"
)
def test_an_api_is_searched_at_the_subject_and_not_where_it_says_it_is(
    write_experiment: Write,
) -> None:
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    file = write_experiment(
        {
            "name": "half", "question": "Can a request break it?", "genre": "fuzz",
            "subjects": {"api": {"type": "process", "url": url, "ready": url,
                                 "command": [sys.executable, "api.py", str(port)]}},
            "probes": [{"id": "all", "type": "api-fuzz", "spec": "openapi.json",
                        "schemathesis": SCHEMATHESIS_PROGRAM, "max_examples": 30}],
            "primary": {"metric": "property_held"}, "repeats": 2,
        }
    )  # fmt: skip
    (file.parent / "api.py").write_text(API)
    (file.parent / "openapi.json").write_text(json.dumps(OPENAPI))
    report = ix.run(file, exploratory=True)
    assert report.indication == "falsified", report.analysis
    broke = report.analysis.findings[0].searches[0].counterexample
    # The specification names http://api.invalid/v1: its path is kept, its server is not.
    assert broke is not None and broke.input == "GET /v1/half?b=0"
    assert [entry.name for entry in file.parent.iterdir() if entry.name.startswith(".")] == [".ix"]
