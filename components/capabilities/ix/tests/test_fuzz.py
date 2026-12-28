"""``fuzz``: what campaigns can show, whatever tool ran them (record 2026-12-24, §2).

A search falsifies and never confirms, so the genre has verdict words of its own, and says of a
clean run only the limit it puts on what one such campaign finds. The limit rests on campaigns
that share nothing, and is given for each probe alone. The facet ``campaign`` is the contract
between any tool and that verdict, so the last test brings a tool ix has never heard of.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import matrix
import pytest
from pydantic import ValidationError

import ix
from ix.application import experiments
from ix.application.experiments import examine
from ix.composition import Root
from ix.composition.entry_point import register
from ix.domain import intervals
from ix.domain.analysis import Analysis, analyze
from ix.domain.run import Failure, Interaction, Reading, Trial, schedule
from ix.extension import POINTS, Campaign, Counterexample, ProbeSpec

if TYPE_CHECKING:
    from collections.abc import Mapping

    from ix.application.experiments import Vocabulary
    from ix.extension import Target

Write = Any  # the write_experiment fixture


def _fuzz(**changes: Any) -> dict[str, Any]:
    return {
        "name": "order",
        "question": "Can an input break the order?",
        "genre": "fuzz",
        "subjects": {"dedupe": {"type": "code", "files": ["experiment.yaml"]}},
        "probes": [
            {"id": "order", "type": "property", "test": "t.py::test_order"},
            {"id": "length", "type": "property", "test": "t.py::test_length"},
        ],
        "primary": {"metric": "property_held"},
        "repeats": 3,
        **changes,
    }


def _broke(text: str, *, repeated: bool = True) -> Counterexample:
    return Counterexample(
        key="E at t.py:1", input=text, failure="E at t.py:1", repeat=f"run {text}",
        repeated=repeated,
    )  # fmt: skip


def _read(trial: Trial, *, held: bool | None, detail: Mapping[str, Any]) -> Reading:
    return Reading(
        seq=trial.seq, subject=trial.subject, role=trial.role, shape="boolean", value=held,
        sensor="ix.v1.sensor.counterexample", metric="property_held", detail=dict(detail),
        failure=None if held is not None else Failure(owner="sensor", reason="missing"),
    )  # fmt: skip


def _analyze(
    vocabulary: Vocabulary, found: Mapping[int, Reading | Failure | str], **changes: Any
) -> Analysis:
    """The analysis of a run whose every campaign was clean, but for those in ``found`` (by
    position): one that failed (whose: a :class:`Failure`), one that found a counterexample
    (its input), and one whose reading is given."""
    examined = examine(_fuzz(**changes), vocabulary)
    assert examined.problems == (), examined.problems
    assert examined.experiment and examined.design and examined.probes
    trials = schedule(examined.experiment, examined.design, examined.probes)
    interactions, readings = [], []
    for trial in trials:
        what = found.get(trial.seq)
        failure = what if isinstance(what, Failure) else None
        interactions.append(
            Interaction(
                seq=trial.seq,
                subject=trial.subject,
                role=trial.role,
                started_ns=0,
                duration_ns=1,
                failure=failure,
            )  # fmt: skip
        )
        if isinstance(what, Reading):
            readings.append(what.model_copy(update={"seq": trial.seq}))
        elif isinstance(what, str):
            detail = {"counterexample": _broke(what).document()}
            readings.append(_read(trial, held=False, detail=detail))
        elif failure is None:
            readings.append(_read(trial, held=True, detail={}))
    return analyze(examined.design, trials, interactions, readings)


class TestTheLimit:
    @pytest.mark.parametrize(
        ("campaigns", "limit"),
        # 59 clean trials for 95% confidence of at least 95% is the textbook sample size, and
        # 3/n (the rule of three) approximates the limit from above.
        [(0, 1.0), (1, 0.95), (10, 0.2589), (20, 0.1391), (59, 0.0495), (100, 0.0295)],
    )
    def test_known_values(self, campaigns: int, limit: float) -> None:
        assert intervals.clean_limit(campaigns) == pytest.approx(limit, abs=5e-5)

    def test_it_is_the_chance_at_which_that_many_clean_is_one_in_twenty(self) -> None:
        for n in (1, 3, 10, 59):
            assert (1 - intervals.clean_limit(n)) ** n == pytest.approx(0.05)
        assert intervals.clean_limit(100) < 3 / 100


class TestTheVerdict:
    def test_one_input_that_failed_twice_falsifies_whatever_else_was_clean(
        self, vocabulary: Vocabulary
    ) -> None:
        found = _analyze(vocabulary, {0: "xs=[1, 0, 0]", 2: "xs=[1, 0]"})
        assert found.outcome == "falsified"
        order, length = found.findings[0].searches
        assert (order.probe, order.outcome, order.found, order.clean) == (
            "order",
            "falsified",
            2,
            1,
        )
        assert order.counterexample is not None and order.counterexample.input == "xs=[1, 0]"
        assert order.limit is None
        # The other probe's clean campaigns are its own.
        assert (length.outcome, length.clean) == ("not falsified", 3)

    def test_a_clean_run_gives_each_probe_its_own_limit_and_never_pools_them(
        self, vocabulary: Vocabulary
    ) -> None:
        found = _analyze(vocabulary, {})
        assert found.outcome == "not falsified"
        for search in found.findings[0].searches:
            assert search.limit == intervals.clean_limit(3)  # its 3 campaigns, never the 6
        # Nor is a rate of the primary given over every probe's campaigns together.
        assert [e.metric for e in found.estimates] == []

    @pytest.mark.parametrize("owner", ["harness", "subject"])
    def test_a_campaign_that_was_not_carried_out_is_never_a_clean_one(
        self, vocabulary: Vocabulary, owner: Any
    ) -> None:
        failure = Failure(owner=owner, reason="timeout", message="ran past 1s")
        found = _analyze(vocabulary, {0: failure})
        assert found.outcome == "inconclusive"
        order = found.findings[0].searches[0]
        assert order.limit is None and f"the {owner} failed" in order.reason
        assert "ran past 1s" in order.reason

    def test_a_program_that_ends_in_two_campaigns_is_broken_by_the_search(
        self, vocabulary: Vocabulary
    ) -> None:
        ended = Failure(owner="subject", reason="died", message="exited with code 139")
        once = _analyze(vocabulary, {0: ended})
        assert once.outcome == "inconclusive"
        # One that never came up was never searched, however often.
        down = ended.model_copy(update={"reason": "exited"})
        assert _analyze(vocabulary, {0: down, 2: down}).outcome == "inconclusive"
        order = _analyze(vocabulary, {0: ended, 2: ended}).findings[0].searches[0]
        assert order.outcome == "falsified" and order.counterexample is None
        assert "ended in 2 of 3 campaigns" in order.reason and "139" in order.reason

    def test_an_input_that_did_not_fail_again_is_inconclusive_and_shown(
        self, vocabulary: Vocabulary
    ) -> None:
        trial = Trial(seq=0, repeat=1, probe="order", subject="dedupe", role="subject", seed=1)
        once = _broke("xs=[9]", repeated=False).document()
        reading = _read(trial, held=None, detail={"unrepeated": once, "seed": 7})
        found = _analyze(vocabulary, {0: reading})
        assert found.outcome == "inconclusive"
        reason = found.findings[0].searches[0].reason
        assert "did not fail again" in reason and "xs=[9]" in reason and "seed 7" in reason
        assert "what earlier inputs left behind" in reason

    def test_a_false_reading_with_no_counterexample_does_not_falsify(
        self, vocabulary: Vocabulary
    ) -> None:
        trial = Trial(seq=0, repeat=1, probe="order", subject="dedupe", role="subject", seed=1)
        found = _analyze(vocabulary, {0: _read(trial, held=False, detail={})})
        assert found.outcome == "inconclusive"

    @pytest.mark.parametrize(
        ("changes", "shared"),
        [
            ({"subjects": {"dedupe": {"type": "http", "url": "http://127.0.0.1:9"}}}, "http"),
            ({"environment": {"type": "process", "services": {"db": {"command": ["db"]}}}},
             "environment"),
        ],
    )  # fmt: skip
    def test_campaigns_that_share_something_get_no_limit_and_are_told_why(
        self, vocabulary: Vocabulary, changes: dict[str, Any], shared: str
    ) -> None:
        found = _analyze(vocabulary, {}, **changes)
        assert found.outcome == "not falsified"
        for search in found.findings[0].searches:
            assert search.limit is None
            assert "not independent" in search.reason and shared in search.reason

    def test_whether_campaigns_share_something_is_frozen(self, vocabulary: Vocabulary) -> None:
        """Regression: it decides whether a clean run gives a limit, and a type that came to
        say otherwise after a registration was no deviation."""
        freeze = experiments.register
        stored = freeze(
            examine(_fuzz(), vocabulary), vocabulary, None, location="r", now="t", version="v"
        )
        code = "ix.v1.subject.code"
        one = vocabulary.types.types[code]
        says = one.spec.model_copy(update={"fresh": not one.spec.fresh})
        later = replace(
            vocabulary.types, types={**vocabulary.types.types, code: replace(one, spec=says)}
        )
        moved = replace(vocabulary, types=later)
        found = experiments.find_deviations(examine(_fuzz(), moved), moved, stored.registration)
        assert [one.field for one in found.deviations] == ["design.shared", "plan_digest"]


class TestThePlan:
    def test_it_says_before_the_run_what_a_clean_one_could_show(
        self, write_experiment: Write
    ) -> None:
        made = ix.plan(write_experiment(_fuzz(repeats=10)))
        assert made.verdict == "falsified / not falsified / inconclusive"
        assert "25.9%" in made.sensitivity.text and "59 would put it under 5%" in (
            made.sensitivity.text
        )
        served = _fuzz(subjects={"dedupe": {"type": "http", "url": "http://127.0.0.1:9"}})
        text = ix.plan(write_experiment(served, "served")).sensitivity.text
        assert "no limit" in text and "http" in text and "%" not in text

    def test_campaigns_may_not_overlap(self, write_experiment: Write) -> None:
        found = ix.validate(write_experiment(_fuzz(trials_in_flight=2)))
        assert "trials_in_flight_refused" in {p.kind for p in found.problems}


class TestTheCampaign:
    """The published facet: what a record of it may not say."""

    def _campaign(self, **changes: Any) -> Campaign:
        clean = {"tool": "t", "seed": 1, "inputs_tried": 9, "property_held": True,
                 "distinct_failures": 0}  # fmt: skip
        return Campaign.model_validate({**clean, **changes})

    def test_a_clean_one_tried_something(self) -> None:
        assert self._campaign().smallest is None
        for none in (0, None):
            with pytest.raises(ValidationError, match="tried no input"):
                self._campaign(inputs_tried=none)

    def test_one_whose_tool_counted_a_failure_did_not_show_that_the_property_held(self) -> None:
        with pytest.raises(ValidationError, match="distinct_failures 1"):
            self._campaign(distinct_failures=1)

    def test_whether_the_property_held_is_what_its_counterexamples_say(self) -> None:
        once, twice = _broke("a", repeated=False), _broke("bb")
        found = self._campaign(
            property_held=False, distinct_failures=2, counterexamples=[once, twice]
        )
        assert found.smallest == twice  # one that did not fail again is never the one shown
        for held, counterexamples in [(True, [twice]), (False, [once]), (None, [twice])]:
            with pytest.raises(ValidationError, match="property_held"):
                self._campaign(
                    property_held=held, distinct_failures=1, counterexamples=counterexamples
                )

    def test_it_is_closed(self) -> None:
        with pytest.raises(ValidationError, match="extra"):
            self._campaign(coverage=3)


class _Dice:
    """A fourth tool: a third party's search, written against ``ix.extension`` alone."""

    returned: dict[str, Any] = {}

    def budget_s(self) -> float | None:
        return 5.0

    async def apply(self, target: Target, *, seed: int) -> Mapping[str, Any]:
        return {"campaign": self.returned}


class TestAFourthTool:
    """The record's claim (§6): a new tool is one registration and no edit to ix."""

    def _run(self, write_experiment: Write, returned: dict[str, Any]) -> ix.Report:
        _Dice.returned = returned
        registry = matrix.default_registry(discover=False)
        register(registry)
        registry.register(
            POINTS["probe"], "acme.v1.probe.dice", _Dice, declares=ProbeSpec(offers=(Campaign,))
        )
        file: Path = write_experiment(
            _fuzz(probes=[{"id": "roll", "type": "acme.v1.probe.dice"}], repeats=2)
        )
        return Root(registry=registry).run(file, exploratory=True)

    def test_the_sensor_the_genre_and_the_report_read_it(self, write_experiment: Write) -> None:
        campaign = Campaign(
            tool="dice", seed=4, inputs_tried=6, property_held=False, distinct_failures=1,
            counterexamples=(_broke("a six"),),
        )  # fmt: skip
        report = self._run(write_experiment, campaign.document())
        assert report.indication == "falsified", report.analysis
        assert report.shows == ("roll: E at t.py:1, on a six",)

    def test_a_clean_run_says_its_limit_and_what_it_means(self, write_experiment: Write) -> None:
        campaign = Campaign(
            tool="dice", seed=4, inputs_tried=6, property_held=True, distinct_failures=0
        )
        report = self._run(write_experiment, campaign.document())
        assert report.indication == "not falsified"
        assert report.shows == (
            "roll: 2 campaigns found no counterexample: an upper limit of 77.7% on the chance that "
            "one such campaign finds a counterexample (one-sided, 95%): at 77.7% or more, 2 clean "
            "campaigns in a row would happen less than one time in twenty",
        )

    def test_what_is_not_a_campaign_is_the_probes_failure_and_no_sensor_reads_it(
        self, write_experiment: Write
    ) -> None:
        report = self._run(write_experiment, {"tool": "dice", "property_held": True})
        assert report.indication == "inconclusive"
        (failure,) = report.analysis.failures
        assert (failure.owner, failure.reason, failure.count) == ("harness", "facet", 2)


@pytest.mark.parametrize("example", ["fuzz-function", "fuzz-api", "inspect-solvers"])
def test_the_examples_validate(example: str) -> None:
    found = ix.validate(Path(__file__).parents[1] / "examples" / example)
    assert found.valid and found.warnings == ()


def test_a_falsified_run_exits_with_a_code_of_its_own_and_a_clean_one_passes(
    write_experiment: Write,
) -> None:
    assert ix.EXIT_CODES["falsified"] == 17
    made = ix.plan(write_experiment(_fuzz()))
    report = {
        "run": "r", "location": "l", "status": "completed", "experiment": "e", "genre": "fuzz",
        "genre_url": "ix.v1.genre.fuzz", "verdict_form": made.verdict_form, "gated": True,
        "trials": {"planned": 1, "carried_out": 1}, "analysis": {"id": "x"},
    }  # fmt: skip
    codes = {
        verdict: ix.Report.model_validate({**report, "verdict": verdict}).exit_code
        for verdict in ("falsified", "not falsified", "inconclusive")
    }
    assert codes == {"falsified": 17, "not falsified": 0, "inconclusive": 11}
