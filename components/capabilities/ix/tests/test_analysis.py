"""The analysis: what readings say about the decision a design declares.

Pure, and deterministic. Every table here is built by hand, so each test says exactly what
was measured and what must follow from it. ``test_calibration.py`` holds the methods to
their stated error rates by simulation.
"""

from __future__ import annotations

import math
import statistics
import time
from typing import TYPE_CHECKING, Any, ClassVar

import pytest

from ix.application.experiments import examine
from ix.domain import analysis as stats
from ix.domain import intervals
from ix.domain.analysis import Analysis, Decision, analyze
from ix.domain.errors import ConfigError
from ix.domain.genre import AnalysisRef
from ix.domain.run import Failure, Interaction, Reading, Trial, schedule

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from ix.application.experiments import Vocabulary
    from ix.domain.design import Design

#: Per-trial wobble, in order of use: a fixed pattern, so tables are the same every time.
_WOBBLE = (0.0, 0.4, -0.3, 0.2, -0.4, 0.1, -0.1, 0.3, -0.2, 0.05)


class Tables:
    """A design, its schedule, and readings written by a rule."""

    def __init__(self, data: dict[str, Any], vocabulary: Vocabulary) -> None:
        examined = examine(data, vocabulary)
        assert examined.problems == (), examined.problems
        assert examined.experiment and examined.design and examined.probes
        self.design: Design = examined.design
        self.trials: tuple[Trial, ...] = schedule(
            examined.experiment, examined.design, examined.probes
        )
        self.interactions: list[Interaction] = []
        self.readings: list[Reading] = []

    def measure(
        self,
        values: Mapping[str, float | bool | tuple[int, int]],
        *,
        metric: str = "ttfb",
        wobble: float = 1.0,
        fail: dict[int, str] | None = None,
    ) -> Tables:
        """Give every trial of each subject its value (role ``calibration`` reads the
        control's), plus the fixed wobble scaled by ``wobble``. ``fail`` maps a trial's
        position to the owner of the failure it ends in."""
        declared = self.design.metric(metric)
        assert declared is not None
        for trial in self.trials:
            owner = (fail or {}).get(trial.seq)
            self.interactions.append(
                Interaction(
                    seq=trial.seq,
                    subject=trial.subject,
                    role=trial.role,
                    started_ns=0,
                    duration_ns=1,
                    failure=None if owner is None else Failure(owner=owner, reason="test"),  # type: ignore[arg-type]
                )
            )
            if owner is not None:
                continue
            value = values[trial.subject]
            reading = Reading(
                seq=trial.seq,
                subject=trial.subject,
                role=trial.role,
                sensor="ix.v1.sensor.test",
                metric=metric,
                shape=declared.shape,
                unit=declared.unit,
            )
            if isinstance(value, tuple):
                events, units = value
                counted = {"events": float(events), "units": float(units)}
                reading = reading.model_copy(update={"statistics": counted})
            elif isinstance(value, bool):
                reading = reading.model_copy(update={"value": value})
            else:
                number = value + _WOBBLE[trial.seq % len(_WOBBLE)] * wobble
                if declared.shape == "scalar":
                    reading = reading.model_copy(update={"value": number})
                else:
                    reading = reading.model_copy(update={"statistics": {"p99": number}})
            self.readings.append(reading)
        return self

    def analyze(self) -> Analysis:
        return analyze(self.design, self.trials, self.interactions, self.readings)


def _compare(compare_data: dict[str, Any], vocabulary: Vocabulary, **changes: Any) -> Tables:
    data = {**compare_data, **changes}
    if data.get("margin") is None:
        data.pop("margin", None)
    return Tables(data, vocabulary)


class TestTheNumbers:
    def test_wilson_does_not_call_nine_of_nine_certain(self) -> None:
        low, high = intervals.wilson(9, 9)(0.05)
        assert low == pytest.approx(0.7008, abs=1e-3) and high == 1.0
        low, high = intervals.wilson(5, 10)(0.05)
        assert (low, high) == pytest.approx((0.2366, 0.7634), abs=1e-3)

    @pytest.mark.parametrize(
        ("df", "quantile"), [(1, 12.7062), (2, 4.3027), (4, 2.7764), (9, 2.2622), (29, 2.0452)]
    )
    def test_the_t_quantile_is_the_printed_tables(self, df: int, quantile: float) -> None:
        assert intervals.t_quantile(0.975, df) == pytest.approx(quantile, abs=1e-4)
        assert intervals.t_cdf(quantile, df) == pytest.approx(0.975, abs=1e-5)

    def test_a_level_in_closed_form_is_the_level_a_search_finds(self) -> None:
        """Each method that inverts a test gives its level as the test's p-value; it must be
        the level at which its own interval first excludes the bound."""
        spans = [
            intervals.mean([1.0, 2.0, 4.0, 3.5, 2.2]),
            intervals.median([5.0, 1.0, 3.0, 2.0, 4.0, 7.0, 6.0, 9.0]),
            intervals.wilson(9, 9),
            intervals.clustered_rate([3, 10, 0, 5, 2], [1000] * 5),
            intervals.ratio([11, 12, 10.5, 11.4, 12.2], [10, 10.2, 9.8, 10.1, 10.4]),
            intervals.paired_difference(7, 1, 60),
        ]
        bounds = [1.0, 1.5, 0.5, 0.001, 1.0, 0.0]
        for span, bound in zip(spans, bounds, strict=True):

            def excludes(alpha: float, span: intervals.Span = span, bound: float = bound) -> bool:
                return span(alpha)[0] > bound

            searched = intervals.Span(span.at).above(bound)  # no closed form: searched
            assert span.above(bound) == pytest.approx(searched, rel=1e-6)

    @pytest.mark.parametrize("units", [100, 10_000])
    def test_a_pooled_rate_level_is_the_search_level_at_any_number_of_units(
        self, units: int
    ) -> None:
        """Regression: with thousands of units per trial the score test over every unit
        gives a level of exactly 0, and the clustered level stopped there, skipping the t
        test at the effective sample size. A count then held ``< 0.2`` while its own 95%
        interval contained 0.2."""
        span = intervals.clustered_rate([0, 0, 0, 0, units * 4 // 10], [units] * 5)
        searched = intervals.Span(span.at).below(0.2)  # no closed form: searched
        assert span.below(0.2) == pytest.approx(searched, rel=1e-6)
        assert span.below(0.2) > 0.05 and span(0.05)[1] > 0.2

    def test_the_search_stops_at_its_floor(self) -> None:
        """A span with no closed form is searched for its level, down to the floor."""
        span = intervals.Span(lambda alpha: (1.0, 2.0) if alpha >= 0.2 else (-1.0, 2.0))
        assert intervals.Span(lambda alpha: (-1.0, 2.0)).above(0.0) == math.inf
        assert intervals.Span(lambda alpha: (1.0, 2.0)).above(0.0) == intervals.LEVEL_FLOOR
        assert span.above(0.0) == pytest.approx(0.2, rel=1e-6)

    def test_a_ratio_is_unbounded_when_its_denominator_is_not_shown_to_be_away_from_zero(
        self,
    ) -> None:
        assert intervals.ratio([1.0, 2.0, 3.0], [0.1, -0.1, 0.05])(0.05) == (-math.inf, math.inf)

    def test_a_median_needs_six_values_at_95_percent(self) -> None:
        assert intervals.median([1.0, 2.0, 3.0, 4.0, 5.0])(0.05) == (-math.inf, math.inf)
        assert intervals.median([1.0, 2.0, 3.0, 4.0, 5.0, 6.0])(0.05) == (1.0, 6.0)

    def test_a_median_interval_over_thousands_of_values_takes_linear_time(self) -> None:
        """Regression: the sign test's tail was summed again for every ``k``, in big
        integers, so one interval over 3000 values took 50 s. The interval and its level are
        the same; only the cost changed."""
        values = [float((i * 7919) % 3001) for i in range(3000)]
        started = time.perf_counter()
        span = intervals.median(values)
        low, high = span(0.05)
        level = span.above(1400.0)
        assert time.perf_counter() - started < 2.0
        ordered = sorted(values)
        assert (low, high) == (ordered[1445], ordered[3000 - 1446])
        beyond = sum(1 for value in values if value <= 1400.0)
        assert level == pytest.approx(2 * intervals.sign_cdf(beyond, 3000), rel=1e-12)

    @pytest.mark.parametrize(
        ("estimator", "combine"),
        [("mean", statistics.fmean), ("median", statistics.median), ("min", min), ("max", max)],
    )
    def test_each_estimator_combines_a_subjects_trials(
        self,
        compare_data: dict[str, Any],
        vocabulary: Vocabulary,
        estimator: str,
        combine: Callable[[list[float]], float],
    ) -> None:
        """Characterized, where a min or a max may be estimated since nothing is decided."""
        data = {**compare_data, "genre": "characterize", "factors": {"rate": ["80/s"]}}
        del data["subjects"]["buffered"], data["comparison"], data["margin"]
        data["primary"]["estimator"] = estimator
        tables = Tables(data, vocabulary).measure({"streaming": 110.0}, wobble=10.0)
        (estimate,) = tables.analyze().estimates
        numbers = [r.statistics["p99"] for r in tables.readings]
        assert estimate.estimator == estimator and len(set(numbers)) > 1
        assert estimate.value == pytest.approx(combine(numbers))


class TestCompare:
    """ttfb, lower is better; the control is ``buffered`` at 100 ms."""

    def test_identical_subjects_are_inconclusive_under_superiority(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        found = (
            _compare(compare_data, vocabulary, comparison="superiority", margin=None)
            .measure({"buffered": 100.0, "streaming": 100.0})
            .analyze()
        )
        assert found.outcome == "inconclusive"
        (finding,) = found.findings
        (decision,) = finding.decisions
        assert decision.form == "superiority" and decision.outcome == "inconclusive"
        assert decision.interval is not None and decision.interval.low < 0 < decision.interval.high
        assert decision.method == "fieller"
        assert [check.stable for check in found.calibration] == [True]

    def test_a_decision_not_reached_keeps_its_level_and_still_counts_in_the_family(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        found = (
            _compare(compare_data, vocabulary, comparison="superiority", margin=None)
            .measure({"buffered": 100.0, "streaming": 100.0})
            .analyze()
        )
        (decision,) = found.findings[0].decisions
        assert decision.decided_at is not None and decision.allowed is not None
        assert decision.decided_at > decision.allowed
        assert decision.reason == "the interval crosses the boundary"
        assert found.family == 1

    def test_identical_subjects_hold_under_non_inferiority_with_a_margin_above_the_noise(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        found = _compare(compare_data, vocabulary).measure(
            {"buffered": 100.0, "streaming": 100.0}
        ).analyze()  # fmt: skip
        assert found.outcome == "holds"
        assert found.findings[0].decisions[0].claim == "at most 5% worse than buffered"

    @pytest.mark.parametrize(
        ("comparison", "margin"), [("superiority", None), ("non-inferiority", "5%")]
    )
    def test_a_variant_ten_percent_slower_fails(
        self,
        comparison: str,
        margin: str | None,
        compare_data: dict[str, Any],
        vocabulary: Vocabulary,
    ) -> None:
        found = (
            _compare(compare_data, vocabulary, comparison=comparison, margin=margin)
            .measure({"buffered": 100.0, "streaming": 110.0})
            .analyze()
        )
        assert found.outcome == "fails"
        decision = found.findings[0].decisions[0]
        assert decision.unit == "%" and decision.better == "lower"
        assert decision.difference == pytest.approx(10.0, abs=0.5)  # the variant minus the control
        assert (
            decision.decided_at is not None
            and decision.allowed is not None
            and decision.decided_at <= decision.allowed
        )

    def test_a_variant_ten_percent_faster_holds_under_superiority(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        found = (
            _compare(compare_data, vocabulary, comparison="superiority", margin=None)
            .measure({"buffered": 100.0, "streaming": 90.0})
            .analyze()
        )
        assert found.outcome == "holds"

    def test_a_loss_between_nothing_and_the_margin_holds_and_one_at_the_margin_does_not_decide(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        inside = _compare(compare_data, vocabulary).measure({"buffered": 100.0, "streaming": 102.0})
        assert inside.analyze().outcome == "holds"
        at = _compare(compare_data, vocabulary).measure({"buffered": 100.0, "streaming": 105.0})
        assert at.analyze().outcome == "inconclusive"

    def test_a_difference_inside_the_noise_of_the_trials_decides_nothing(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """The variant is 1% faster on every trial. With quiet trials that is a finding;
        when the trials vary by more than that, it is not. Changed requirement: the noise
        widens the interval itself, through the spread of the per-block differences; no
        noise floor is added to it."""
        quiet = (
            _compare(compare_data, vocabulary, comparison="superiority", margin=None)
            .measure({"buffered": 100.0, "streaming": 99.0}, wobble=0.1)
            .analyze()
        )
        assert quiet.outcome == "holds"
        noisy = (
            _compare(compare_data, vocabulary, comparison="superiority", margin=None)
            .measure({"buffered": 100.0, "streaming": 99.0}, wobble=4.0)
            .analyze()
        )
        assert noisy.outcome == "inconclusive"
        (decision,) = noisy.findings[0].decisions
        assert decision.interval is not None and decision.unit == "%"
        assert decision.interval.low < 0 < decision.interval.high

    def test_equivalence(self, compare_data: dict[str, Any], vocabulary: Vocabulary) -> None:
        def outcome(variant: float) -> str | None:
            return (
                _compare(compare_data, vocabulary, comparison="equivalence")
                .measure({"buffered": 100.0, "streaming": variant})
                .analyze()
                .outcome
            )

        assert outcome(100.5) == "holds" and outcome(112.0) == "fails" and outcome(88.0) == "fails"

    def test_the_same_tables_give_the_same_analysis(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(compare_data, vocabulary).measure({"buffered": 100.0, "streaming": 103.0})
        assert tables.analyze() == tables.analyze()

    def test_estimates_cover_every_subject_and_the_calibration_sample(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        found = _compare(compare_data, vocabulary).measure(
            {"buffered": 100.0, "streaming": 110.0}
        ).analyze()  # fmt: skip
        by_role = {estimate.role: estimate for estimate in found.estimates}
        assert set(by_role) == {"control", "variant", "calibration"}
        variant = by_role["variant"]
        assert variant.n == 10 and variant.statistic == "p99" and variant.estimator == "mean"
        assert variant.value == pytest.approx(110.0, abs=0.5) and variant.unit == "ms"
        assert variant.interval is not None and variant.value is not None
        assert variant.interval.low <= variant.value <= variant.interval.high


class TestFailuresAndThinData:
    def test_a_trial_the_harness_failed_is_left_out_and_counted(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(compare_data, vocabulary)
        lost = next(trial.seq for trial in tables.trials if trial.role == "variant")
        found = tables.measure(
            {"buffered": 100.0, "streaming": 110.0}, fail={lost: "harness"}
        ).analyze()
        assert found.outcome == "fails"  # nine blocks still say so
        assert found.findings[0].decisions[0].n == 9
        assert [(count.owner, count.count) for count in found.failures] == [("harness", 1)]

    def test_a_trial_the_variant_failed_fails_it_whatever_the_rest_measured(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(compare_data, vocabulary)
        lost = next(trial.seq for trial in tables.trials if trial.role == "variant")
        found = tables.measure(
            {"buffered": 100.0, "streaming": 90.0}, fail={lost: "subject"}
        ).analyze()
        assert found.outcome == "fails"
        assert found.findings[0].reason == "the subject failed 1 of 10 trial(s)"

    def test_a_trial_the_control_failed_leaves_nothing_sound_to_compare_with(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(compare_data, vocabulary)
        lost = next(trial.seq for trial in tables.trials if trial.role == "control")
        found = tables.measure(
            {"buffered": 100.0, "streaming": 110.0}, fail={lost: "subject"}
        ).analyze()
        assert found.outcome == "inconclusive"
        assert found.findings[0].reason == "the control failed 1 of 20 trial(s)"

    def test_a_calibration_turn_the_control_failed_leaves_nothing_sound_to_compare_with(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(compare_data, vocabulary)
        assert tables.design.calibration == "aa"
        lost = [trial.seq for trial in tables.trials if trial.role == "calibration"][:2]
        found = tables.measure(
            {"buffered": 100.0, "streaming": 100.0}, fail=dict.fromkeys(lost, "subject")
        ).analyze()
        assert found.outcome == "inconclusive"
        assert found.findings[0].reason == "the control failed 2 of 20 trial(s)"

    def test_too_few_usable_trials_decide_nothing(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(compare_data, vocabulary, repeats=5)
        lost = [trial.seq for trial in tables.trials if trial.role == "variant"][:3]
        found = tables.measure(
            {"buffered": 100.0, "streaming": 150.0}, fail=dict.fromkeys(lost, "harness")
        ).analyze()
        decision = found.findings[0].decisions[0]
        assert found.outcome == "inconclusive" and decision.decided_at is None
        assert decision.reason == "too few usable blocks (2; 3 needed)"

    def test_a_run_of_no_trials_says_why_it_is_inconclusive(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Regression: with no trials there were no findings, and the analysis was
        inconclusive with an empty reason."""
        tables = _compare(compare_data, vocabulary)
        found = analyze(tables.design, [], [], [])
        assert found.outcome == "inconclusive" and found.findings == ()
        assert found.reason == "no trial was carried out, so nothing was measured"

    def test_no_readings_at_all_is_inconclusive_not_an_error(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(compare_data, vocabulary)
        found = analyze(tables.design, tables.trials, [], [])
        assert found.outcome == "inconclusive" and found.family == 1


class TestTooMuchLost:
    """Regression: a run whose variant lost 47 of 50 trials to the harness held on the 3 it
    kept."""

    @staticmethod
    def _read(
        data: dict[str, Any],
        vocabulary: Vocabulary,
        n: int,
        lost: Mapping[str, range],
        *,
        slower: float = 0.0,
    ) -> Analysis:
        """``n`` blocks, with the repeats each role lost to the harness."""
        tables = _compare(data, vocabulary, repeats=n)
        gone = {t.seq: "harness" for t in tables.trials if t.block[0] in lost.get(t.role, ())}
        return tables.measure({"buffered": 100.0, "streaming": 100.0 + slower}, fail=gone).analyze()

    @pytest.mark.parametrize(
        ("lost", "outcome"),
        [
            ({}, "holds"),
            ({"variant": range(1, 48)}, "inconclusive"),
            ({"variant": range(1, 27), "control": range(1, 27), "calibration": range(1, 27)},
             "inconclusive"),
            ({"variant": range(1, 26), "control": range(1, 26), "calibration": range(1, 26)},
             "holds"),  # half was read, and no side lost more
            ({"variant": range(1, 5)}, "holds"),  # four to none: a coin does it 1 time in 8
            ({"variant": range(1, 6)}, "inconclusive"),
            ({"variant": range(1, 8), "control": range(8, 9)}, "inconclusive"),  # seven to one
            ({"variant": range(1, 7), "control": range(8, 9)}, "holds"),
        ],
    )  # fmt: skip
    def test_a_decision_needs_half_its_blocks_lost_evenly(
        self,
        lost: dict[str, range],
        outcome: str,
        compare_data: dict[str, Any],
        vocabulary: Vocabulary,
    ) -> None:
        (decision,) = self._read(compare_data, vocabulary, 50, lost).findings[0].decisions
        assert decision.outcome == outcome
        assert (decision.interval is None) == (outcome == "inconclusive")

    def test_it_says_who_lost_what_and_leaves_the_correction_alone(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        found = self._read(compare_data, vocabulary, 50, {"variant": range(1, 26)}, slower=20.0)
        (decision,) = found.findings[0].decisions
        assert found.outcome == "inconclusive" and decision.decided_at is None
        assert decision.reason == (
            "one side lost more than chance: read 25 of 50 blocks (lost by the harness or a "
            "sensor: streaming 25, buffered 0)"
        )
        assert found.family == 1 and decision.n == 25 and decision.difference is not None

    def test_a_check_that_lost_its_second_turn_cannot_be_made(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        found = self._read(compare_data, vocabulary, 50, {"calibration": range(1, 31)})
        (check,) = found.calibration
        assert check.stable is None and "read: 20 of 50 blocks" in check.reason
        assert found.outcome == "inconclusive" and "buffered (A/A turn) 30" in found.reason

    def test_a_threshold_needs_half_its_trials(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        for lost, outcome in ((21, "inconclusive"), (20, "holds")):
            evaluate_data.update(repeats=40, threshold={"op": ">=", "value": 0.8})
            tables = Tables(evaluate_data, vocabulary)
            gone = dict.fromkeys(range(lost), "harness")
            tables.measure({"catalog": True}, metric="activated_correctly", fail=gone)
            assert tables.analyze().outcome == outcome

    def test_a_guardrail_that_was_read_still_fails(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(
            compare_data, vocabulary, guardrails=[{"metric": "throughput", "margin": "5%"}]
        )
        tables.measure({"buffered": 100.0, "streaming": 100.0})
        gone = {t.seq for t in tables.trials if t.role == "variant" and t.block[0] <= 6}
        tables.readings = [r for r in tables.readings if r.seq not in gone]
        tables.interactions.clear()  # the second metric of the same trials
        tables.measure({"buffered": 80.0, "streaming": 60.0}, metric="throughput")
        found = tables.analyze()
        primary, guardrail = found.findings[0].decisions
        assert (primary.outcome, guardrail.outcome) == ("inconclusive", "fails")
        assert found.outcome == "fails"
        # The primary stays in the family, and passes no level on.
        assert found.family == 2 and guardrail.allowed == 0.025 and primary.decided_at is None


def _passes(
    evaluate_data: dict[str, Any], vocabulary: Vocabulary, rows: dict[str, str], **changes: Any
) -> Analysis:
    """A pass rate, a letter a trial for each role, probe by probe: ``p`` passed, ``f`` failed,
    ``c`` the subject crashed, ``x`` the harness lost it. The A/A turn repeats the control's."""
    data = {**evaluate_data, "repeats": 1, **changes}
    repeats = data["repeats"]
    probe, n = data["probes"][0], len(next(iter(rows.values()))) // repeats
    data["probes"] = [{**probe, "id": f"p{i:03}"} for i in range(n)]
    if "control" in rows:
        agent = data["subjects"]["catalog"]
        data["subjects"] = {"old": agent, "new": agent}
        del data["threshold"]
    tables = Tables(data, vocabulary)
    for trial in tables.trials:
        row = rows.get(trial.role, rows.get("control", ""))
        said = row[int(trial.probe[1:]) * repeats + trial.repeat - 1]
        of = {"seq": trial.seq, "subject": trial.subject, "role": trial.role}
        owner = {"c": "subject", "x": "harness"}.get(said)
        failure = Failure.model_validate({"owner": owner, "reason": "test"}) if owner else None
        tables.interactions.append(
            Interaction.model_validate(
                {**of, "started_ns": 0, "duration_ns": 1, "failure": failure}
            )
        )
        if owner is None:
            read = {**of, "sensor": "ix.v1.sensor.test", "metric": "activated_correctly"}
            tables.readings.append(
                Reading.model_validate({**read, "shape": "boolean", "value": said == "p"})
            )
    return tables.analyze()


class TestACrashInAPassRate:
    """Changed requirement: one crash of a subject failed its finding whatever its rate, and one
    of the control left a comparison inconclusive, so an agent that times out now and then could
    not be measured. In a pass rate a crash is one failure, for every subject."""

    @pytest.mark.parametrize(
        ("passed", "outcome", "value"),
        [("p" * 39 + "c", "holds", 0.975), ("p" * 20 + "c" * 20, "fails", 0.5)],
    )
    def test_counts_once_against_a_threshold(
        self,
        passed: str,
        outcome: str,
        value: float,
        evaluate_data: dict[str, Any],
        vocabulary: Vocabulary,
    ) -> None:
        bar = {"op": ">=", "value": 0.8}
        found = _passes(evaluate_data, vocabulary, {"subject": passed}, threshold=bar)
        (finding,) = found.findings
        assert (finding.outcome, finding.decisions[0].n) == (outcome, 40)
        assert finding.decisions[0].difference == value == found.estimates[0].value
        assert finding.reason.endswith("of 40 trial(s), each counted as a failure")

    def test_one_the_variant_no_longer_has_is_a_gain(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        fixed = {"control": "c" * 20 + "p" * 30, "variant": "p" * 50}
        shared = {"control": "c" * 20 + "p" * 30, "variant": "c" * 20 + "p" * 30}
        better = {"genre": "compare", "comparison": "superiority"}
        found = _passes(evaluate_data, vocabulary, fixed, **better)
        assert found.outcome == "holds"
        assert found.findings[0].reason.startswith("the control failed 40 of 100 trial(s), each")
        assert _passes(evaluate_data, vocabulary, shared, **better).outcome == "inconclusive"

    @pytest.mark.parametrize(
        ("control", "variant", "margin", "outcome"),
        [
            ("c" + "p" * 99, "p" * 100, "5pp", "holds"),
            ("c" * 20 + "p" * 80, "c" * 20 + "p" * 80, "5pp", "holds"),
            # Counted, the 20 shared crashes rule a 4-point loss out; 80 pairs do not.
            ("c" * 20 + "p" * 80, "c" * 20 + "p" * 80, "4pp", "inconclusive"),
            # The variant crashes on 15 the control passes, the control on 15 others.
            ("c" * 15 + "p" * 85, "p" * 15 + "c" * 15 + "p" * 70, "5pp", "inconclusive"),
        ],
    )
    def test_of_the_control_is_read_both_ways_for_no_worse(
        self,
        control: str,
        variant: str,
        margin: str,
        outcome: str,
        evaluate_data: dict[str, Any],
        vocabulary: Vocabulary,
    ) -> None:
        rows = {"control": control, "variant": variant}
        found = _passes(evaluate_data, vocabulary, rows, genre="regress", margin=margin)
        assert found.outcome == outcome
        if outcome == "inconclusive":
            assert found.findings[0].decisions[0].reason

    def test_that_changes_the_answer_decides_nothing_and_says_so(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Counted, the variant gains 45 and loses 30; left out, it lost 30 of 55."""
        rows = {"control": "c" * 45 + "p" * 55, "variant": "p" * 45 + "f" * 30 + "p" * 25}
        found = _passes(evaluate_data, vocabulary, rows, genre="regress", margin="5pp")
        (decision,) = found.findings[0].decisions
        assert decision.outcome == "inconclusive" and decision.decided_at is None
        assert "only by counting the 45 block(s)" in decision.reason

    def test_beside_a_number_that_decides_still_fails_the_finding(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        cost = [{"metric": "tokens_total", "threshold": {"op": "<", "value": 9000}}]
        found = _passes(
            evaluate_data, vocabulary, {"subject": "p" * 39 + "c"}, guardrails=cost,
            threshold={"op": ">=", "value": 0.8},
        )  # fmt: skip
        assert found.outcome == "fails"
        assert found.findings[0].reason == "the subject failed 1 of 40 trial(s)"
        assert found.estimates[0].n == 39


class TestACrashNeverHelps:
    @pytest.mark.parametrize("op", ["<=", ">="])
    def test_it_reads_as_what_fails_the_threshold(
        self, op: str, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Regression: it read as the worse value by the metric's direction, so 40 crashes of 40
        held ``<= 0.1`` on a metric where higher is better."""
        bar = {"op": op, "value": 0.1}
        found = _passes(evaluate_data, vocabulary, {"subject": "c" * 40}, threshold=bar)
        assert found.outcome == "fails"

    def test_where_two_decisions_want_opposite_values_one_crash_fails_the_finding(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        capped = [{**evaluate_data["primary"], "threshold": {"op": "<=", "value": 0.99}}]
        rows = {"subject": "p" * 30 + "f" * 9 + "c"}
        bar = {"op": ">=", "value": 0.5}
        found = _passes(evaluate_data, vocabulary, rows, threshold=bar, guardrails=capped)
        assert found.outcome == "fails"
        assert found.findings[0].reason == "the subject failed 1 of 40 trial(s)"

    @pytest.mark.parametrize(
        ("control", "variant"),
        [
            # 19 blocks of 29 read are losses; without the 10 crashes, 19 of 40 are read.
            ("c" * 10 + "x" * 21 + "p" * 19, "c" * 10 + "x" * 21 + "f" * 19),
            # The sides lost 5 and 6; without the control's crashes, 5 and none.
            ("c" * 6 + "x" * 5 + "p" * 39, "x" * 6 + "f" * 44),
        ],
    )
    def test_of_the_control_hides_no_failure(
        self,
        control: str,
        variant: str,
        evaluate_data: dict[str, Any],
        vocabulary: Vocabulary,
    ) -> None:
        """Regression: reading without the control's crashes undid a difference beyond the
        margin, and judged what was lost against fewer blocks than were planned."""
        rows = {"control": control, "variant": variant}
        found = _passes(evaluate_data, vocabulary, rows, genre="regress", margin="5pp")
        assert found.findings[0].outcome == "fails"

    @pytest.mark.parametrize(
        ("control", "variant", "outcome"),
        [
            ("f" * 100, "c" * 100, "fails"),
            ("p" * 60 + "f" * 40, "p" * 60 + "c" * 40, "fails"),
            ("p" * 60 + "c" * 40, "p" * 60 + "f" * 40, "inconclusive"),
        ],
    )
    def test_it_has_no_value_that_fails_both_ends_of_the_same(
        self,
        control: str,
        variant: str,
        outcome: str,
        evaluate_data: dict[str, Any],
        vocabulary: Vocabulary,
    ) -> None:
        """Regression: it read as a failure, so a variant that crashed on every trial was the
        same as a control that failed every one."""
        rows = {"control": control, "variant": variant}
        shape = {"genre": "compare", "comparison": "equivalence", "margin": "5pp"}
        assert _passes(evaluate_data, vocabulary, rows, **shape).outcome == outcome

    @pytest.mark.parametrize(
        ("control", "variant", "margin", "why"),
        [
            # Counted, 51 blocks were read; the control ran in 16 of them.
            ("c" * 35 + "x" * 49 + "p" * 16, None, "20pp", "16 of 100 blocks"),
            # The sides lost ten each; where the control ran, only it lost any.
            ("c" * 10 + "x" * 10 + "p" * 80, "x" * 10 + "f" * 10 + "p" * 80, "10pp", "one side"),
            ("c" * 47 + "p" * 3, None, "60pp", "3 of 50 blocks"),
            ("c" * 51 + "p" * 49, None, "10pp", "49 of 100 blocks"),
        ],
    )
    def test_the_reading_without_the_controls_must_stand_by_itself(
        self,
        control: str,
        variant: str | None,
        margin: str,
        why: str,
        evaluate_data: dict[str, Any],
        vocabulary: Vocabulary,
    ) -> None:
        """Regression: what was lost was judged with the blocks the control failed among those
        read, so each of these held."""
        rows = {"control": control, "variant": variant or control}
        found = _passes(evaluate_data, vocabulary, rows, genre="regress", margin=margin)
        (decision,) = found.findings[0].decisions
        assert decision.outcome == "inconclusive"
        assert why in decision.reason and "in which the control failed" in decision.reason

    def test_a_claim_that_does_not_hold_is_not_read_again(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Regression: it was said to hold only by counting the control's crashes."""
        rows = {"control": "c" * 5 + "p" * 15, "variant": "p" * 5 + "f" * 4 + "p" * 11}
        found = _passes(evaluate_data, vocabulary, rows, genre="regress", margin="10pp")
        (decision,) = found.findings[0].decisions
        assert decision.n == 20 and decision.decided_at == pytest.approx(0.3213, abs=1e-4)
        assert decision.reason == "the interval crosses the boundary"

    def test_a_reading_exactly_on_the_margin_says_so(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        rows = {"control": "c" * 10 + "p" * 20, "variant": "p" * 10 + "f" * 2 + "p" * 18}
        found = _passes(evaluate_data, vocabulary, rows, genre="regress", margin="10pp")
        (decision,) = found.findings[0].decisions
        assert (decision.outcome, decision.n) == ("inconclusive", 20)
        assert decision.reason.endswith("; the interval crosses the boundary")

    def test_of_the_control_left_out_of_the_reading_shown_is_said(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        rows = {"control": "c" * 10 + "p" * 90, "variant": "p" * 100}
        for margin, outcome in (("5pp", "holds"), ("4pp", "inconclusive")):
            found = _passes(evaluate_data, vocabulary, rows, genre="regress", margin=margin)
            (decision,) = found.findings[0].decisions
            assert (decision.outcome, decision.n) == (outcome, 90)
            assert "without the 10 block(s) in which the control failed" in decision.reason
            assert ("crosses" in decision.reason) == (outcome == "inconclusive")

    def test_where_it_has_no_value_its_block_is_not_read(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Regression: a check made on 6 blocks of 100 called the control stable."""
        rows = {"control": "p" * 100, "calibration": "c" * 94 + "p" * 6, "variant": "p" * 100}
        shape = {"genre": "compare", "comparison": "equivalence", "margin": "5pp"}
        (check,) = _passes(evaluate_data, vocabulary, rows, **shape).calibration
        assert check.stable is None
        assert "6 of 100 blocks" in check.reason and "94 it failed" in check.reason

    def test_a_cell_the_control_made_inconclusive_unlocks_nothing_for_another(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Regression: its decision took Holm's first step, and let the other cell's fail at a
        level it could not have reached among two."""
        compare_data["factors"] = {"size": ["1MiB", "1GiB"]}
        compare_data["probes"][0]["target"] = "{url}/{size}"
        tables = _compare(compare_data, vocabulary, margin="5")
        crash = next(t.seq for t in tables.trials if t.role == "control")
        voided = next(t.cell for t in tables.trials if t.seq == crash)
        tables.measure({"buffered": 100.0, "streaming": 100.0}, fail={crash: "subject"})
        by_seq = {trial.seq: trial for trial in tables.trials}
        for at, reading in enumerate(tables.readings):
            trial = by_seq[reading.seq]
            slower = (150 if trial.cell == voided else 105.82) + (-1) ** trial.repeat
            value = slower if trial.role == "variant" else 100.0
            tables.readings[at] = reading.model_copy(update={"statistics": {"p99": value}})
        found = {f.cell["size"]: f for f in tables.analyze().findings}
        cell = found.pop(voided["size"])
        assert cell.outcome == cell.decisions[0].outcome == "inconclusive"
        assert cell.decisions[0].reason == "the control failed 1 of 20 trial(s)"
        ((other,),) = [f.decisions for f in found.values()]
        assert other.decided_at is not None and 0.025 < other.decided_at < 0.05
        assert (other.outcome, other.allowed) == ("inconclusive", 0.025)

    @pytest.mark.parametrize("genre", ["mutation-score", "check"])
    def test_where_no_rate_decides_every_rate_leaves_it_out(
        self, genre: str, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """The primary counted it and the other rates of the same report did not."""
        del evaluate_data["threshold"]
        rows = {"subject": "c" + "p" * 9}
        found = _passes(evaluate_data, vocabulary, rows, genre=genre)
        assert (found.estimates[0].value, found.estimates[0].n) == (1.0, 9)
        assert found.failures[0].count == 1


class TestWhatOneTrialTurns:
    """Where one more trial that the subject or the harness failed can make a claim hold, which
    ``test_promises.py`` shows happens nowhere else."""

    def test_a_crash_the_harness_loses_instead_was_the_only_evidence(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        shape = {"genre": "compare", "comparison": "equivalence", "margin": "5pp"}
        for last, outcome in (("c", "fails"), ("x", "holds")):
            rows = {"control": "p" * 100, "variant": "p" * 99 + last}
            assert _passes(evaluate_data, vocabulary, rows, **shape).outcome == outcome

    def test_a_crash_where_the_harness_lost_the_trial_is_evidence_that_was_missing(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        bar = {"op": ">=", "value": 0.5}
        for last, outcome in (("x", "inconclusive"), ("c", "holds")):
            rows = {"subject": "p" * 29 + "x" * 30 + last}
            assert _passes(evaluate_data, vocabulary, rows, threshold=bar).outcome == outcome

    @pytest.mark.parametrize(
        ("control", "variant", "asked"),
        [
            # The one block the variant lost.
            ("{}" + "p" * 39, "f" + "p" * 39, {"margin": "10pp"}),
            # Its probe's other repeat was a gain, and is all that is left of the probe.
            ("{}f" + "p" * 18, "p" * 20, {"margin": "22pp", "repeats": 2}),
        ],
    )
    def test_a_crash_of_the_control_leaves_no_loss_to_see(
        self,
        control: str,
        variant: str,
        asked: dict[str, Any],
        evaluate_data: dict[str, Any],
        vocabulary: Vocabulary,
    ) -> None:
        asked = {"genre": "regress", "covers": "probes-like-these", **asked}
        for first, outcome in (("p", "inconclusive"), ("c", "holds")):
            rows = {"control": control.format(first), "variant": variant}
            assert _passes(evaluate_data, vocabulary, rows, **asked).outcome == outcome

    def test_a_worse_reading_can_narrow_a_mean_or_a_pooled_count(self) -> None:
        """An outlier brought nearer the rest: less spread, and a claim it held back holds."""
        near = [21.0, 21.2, 20.8, 21.1, 20.9]
        far, brought = intervals.mean([*near, 30.0]), intervals.mean([*near, 21.0])
        assert far.above(20) > 0.05 > brought.above(20)
        most, less = [7, 2, 10, 10, 3, 6], [7, 2, 9, 10, 3, 6]
        burst, calmer = (intervals.clustered_rate(e, [10] * 6) for e in (most, less))
        assert burst.above(0.3) > 0.05 > calmer.above(0.3)


class TestWhatTheClaimCovers:
    """A claim about probes like these counts a probe once, however often it is repeated."""

    _LIKE_THESE: ClassVar[dict[str, Any]] = {"covers": "probes-like-these", "repeats": 5}

    def test_decides_on_its_own_range_and_shows_the_other(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Eight probes always pass and two never do: 40 of 50, and 8 of 10."""
        rows = {"subject": "p" * 40 + "f" * 10}
        bar = {"op": ">=", "value": 0.6}
        these = _passes(evaluate_data, vocabulary, rows, repeats=5, threshold=bar)
        like = _passes(evaluate_data, vocabulary, rows, threshold=bar, **self._LIKE_THESE)
        assert (these.outcome, like.outcome) == ("holds", "inconclusive")
        ((narrow,), (wide,)) = these.findings[0].decisions, like.findings[0].decisions
        assert narrow.difference == wide.difference == 0.8
        assert (narrow.n, wide.n) == (50, 10)
        assert (narrow.interval, narrow.other) == (wide.other, wide.interval)
        assert wide.interval is not None and wide.interval.low < 0.5
        assert like.estimates[0].interval == wide.interval

    def test_read_once_each_the_two_ranges_are_one(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        found = _passes(evaluate_data, vocabulary, {"subject": "p" * 30 + "f" * 10})
        (decision,) = found.findings[0].decisions
        assert decision.interval == decision.other

    def test_a_perfect_score_says_what_so_many_probes_can(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """40 of 40 over eight probes is evidence of eight."""
        found = _passes(evaluate_data, vocabulary, {"subject": "p" * 40}, **self._LIKE_THESE)
        interval = found.findings[0].decisions[0].interval
        assert interval is not None
        assert interval.low == pytest.approx(intervals.wilson(8, 8)(0.05)[0])

    def test_no_difference_on_ten_probes_still_leaves_a_range(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        rows = {"control": "ppppf" * 10, "variant": "ppppf" * 10}
        asked = {"genre": "regress", "margin": "10pp"}
        these = _passes(evaluate_data, vocabulary, rows, repeats=5, **asked)
        like = _passes(evaluate_data, vocabulary, rows, **asked, **self._LIKE_THESE)
        assert (these.outcome, like.outcome) == ("holds", "inconclusive")
        interval = like.findings[0].decisions[0].interval
        assert interval is not None
        assert (interval.low, interval.high) == pytest.approx((-27.75, 27.75), abs=0.01)

    def test_a_number_is_combined_by_probe_first(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """The variant is 30 slower on one probe of five and the same on the rest: a loss on
        these, and no evidence of one on others."""
        probe = compare_data["probes"][0]
        compare_data["probes"] = [{**probe, "id": f"p{i}"} for i in range(5)]
        compare_data |= {"margin": 1, "repeats": 10}

        def found(covers: str) -> Decision:
            tables = Tables({**compare_data, "covers": covers}, vocabulary)
            tables.measure({"buffered": 100.0, "streaming": 100.0})
            slow = {t.seq for t in tables.trials if t.probe == "p0" and t.role == "variant"}
            tables.readings = [
                r.model_copy(update={"statistics": {k: v + 30 for k, v in r.statistics.items()}})
                if r.seq in slow
                else r
                for r in tables.readings
            ]
            return tables.analyze().findings[0].decisions[0]

        these, like = found("these-probes"), found("probes-like-these")
        assert (these.outcome, like.outcome) == ("fails", "inconclusive")
        assert (these.n, like.n) == (50, 5)
        assert like.difference == pytest.approx(these.difference) and like.other == these.interval

    @pytest.mark.parametrize("genre", ["evaluate", "regress"])
    def test_repeating_a_probe_that_never_varies_changes_nothing(
        self, genre: str, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Regression: read twice, ten probes of which one always fails gave a low end of -35.0
        points where read once they gave -40.4, and held a margin of 35."""

        def low(repeats: int) -> float:
            row = "f" * repeats + "p" * 9 * repeats
            rows = {"control": "p" * 10 * repeats, "variant": row}
            asked = {"genre": genre, "margin": "35pp"}
            if genre == "evaluate":
                rows, asked = {"subject": row}, {}
            claimed = {"covers": "probes-like-these", "repeats": repeats}
            found = _passes(evaluate_data, vocabulary, rows, **claimed, **asked)
            (decision,) = found.findings[0].decisions
            assert decision.interval is not None and decision.outcome == "inconclusive"
            return decision.interval.low

        assert low(2) == low(5) == pytest.approx(low(1))

    def test_two_counts_are_paired_by_probe(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Regression: ten probes that read half on both sides leave as much unseen as ten that
        pass on both, 27.8 points; combining the sides' own ranges gave 19.6, and held 20."""
        probe = compare_data["probes"][0]
        compare_data |= {
            "probes": [{**probe, "id": f"p{i}"} for i in range(10)],
            "primary": {"metric": "error_rate"},
            "margin": "20pp",
            "repeats": 2,
            "covers": "probes-like-these",
        }
        tables = Tables(compare_data, vocabulary)
        half = (50, 100)
        found = tables.measure({"buffered": half, "streaming": half}, metric="error_rate").analyze()
        (decision,) = found.findings[0].decisions
        assert decision.outcome == "inconclusive" and decision.interval is not None
        assert decision.interval.low == pytest.approx(-27.75, abs=0.01)

        # Ten points worse on every probe: shares alike, and still read as single trials.
        worse = Tables(compare_data, vocabulary)
        worse.measure({"buffered": half, "streaming": (60, 100)}, metric="error_rate")
        spread = stats.spread(worse.design, worse.trials, worse.interactions, worse.readings)
        assert spread is not None and spread.n == 10
        assert spread.sd == pytest.approx(30.0)


class TestGuardrailsAndCorrection:
    def test_a_guardrail_that_fails_fails_the_finding(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(
            compare_data, vocabulary, guardrails=[{"metric": "throughput", "margin": "5%"}]
        )
        tables.measure({"buffered": 100.0, "streaming": 100.0})
        tables.interactions.clear()  # the second metric of the same trials
        tables.measure({"buffered": 80.0, "streaming": 60.0}, metric="throughput")
        found = tables.analyze()
        primary, guardrail = found.findings[0].decisions
        assert (primary.part, primary.outcome) == ("primary", "holds")
        assert (guardrail.part, guardrail.outcome) == ("guardrail", "fails")
        assert guardrail.better == "higher" and guardrail.difference == pytest.approx(-25.0, abs=1)
        assert found.outcome == "fails" and found.family == 2

    def test_holds_is_read_at_the_full_level_and_fails_is_corrected(self) -> None:
        """Changed requirement: Holm's procedure applied to both sides, so a decision that
        held at 0.03 alone did not hold beside another. The verdict holds only if every
        decision holds (an intersection-union test), so ``holds`` takes no correction; it
        fails if any fails, so ``fails`` is corrected across the family."""
        decision = stats.Decision(
            part="primary", metric="m", statistic="value", estimator="mean",
            form="superiority", claim="better",
        )  # fmt: skip
        pair = [stats.Pending(decision, "holds", 0.03), stats.Pending(decision, "holds", 0.04)]
        settled = stats.settle_family(pair)
        assert [settled[item].outcome for item in pair] == ["holds", "holds"]
        assert {settled[item].allowed for item in pair} == {0.05}

        failing = [stats.Pending(decision, "fails", 0.03), stats.Pending(decision, "fails", 0.04)]
        settled = stats.settle_family(failing)
        assert [settled[item].outcome for item in failing] == ["inconclusive", "inconclusive"]
        assert "corrected with 1 other" in settled[failing[0]].reason

        alone = [stats.Pending(decision, "fails", 0.03)]
        (single,) = stats.settle_family(alone).values()
        assert single.outcome == "fails" and single.allowed == 0.05

        mixed = [stats.Pending(decision, "fails", 0.02), stats.Pending(decision, "holds", 0.04)]
        settled = stats.settle_family(mixed)
        assert [settled[item].outcome for item in mixed] == ["fails", "holds"]
        assert settled[mixed[0]].allowed == 0.025  # the first of two steps

        # Regression: two that nearly tied across a step were both held to the stricter one, and
        # the second stopped every decision after it.
        near = [stats.Pending(decision, "fails", p) for p in (0.016666666, 0.016666667, 0.0202)]
        assert {settled.outcome for settled in stats.settle_family(near).values()} == {"fails"}

    def test_every_variant_in_every_cell_is_one_of_the_family(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        compare_data["factors"] = {"size": ["1MiB", "1GiB"]}
        compare_data["probes"][0]["target"] = "{url}/{size}"
        compare_data["subjects"]["chunked"] = dict(compare_data["subjects"]["streaming"])
        found = (
            _compare(compare_data, vocabulary)
            .measure({"buffered": 100.0, "streaming": 100.0, "chunked": 120.0})
            .analyze()
        )
        assert found.family == 4 and len(found.findings) == 4
        assert {(f.subject, f.outcome) for f in found.findings} == {
            ("streaming", "holds"),
            ("chunked", "fails"),
        }
        assert found.outcome == "fails"  # it holds only if every finding does

    def test_a_sibling_the_harness_lost_stays_in_the_family(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Missing data never loosens the correction for the subjects that were measured."""
        compare_data["subjects"]["chunked"] = dict(compare_data["subjects"]["streaming"])
        values = {"buffered": 100.0, "streaming": 100.0, "chunked": 100.0}
        measured = _compare(compare_data, vocabulary).measure(values).analyze()
        tables = _compare(compare_data, vocabulary)
        lost = {trial.seq: "harness" for trial in tables.trials if trial.subject == "chunked"}
        missing = tables.measure(values, fail=lost).analyze()

        def decision(found: Analysis, subject: str) -> stats.Decision:
            (finding,) = [f for f in found.findings if f.subject == subject]
            return finding.decisions[0]

        assert missing.family == measured.family == 2
        assert decision(missing, "streaming") == decision(measured, "streaming")
        assert decision(missing, "chunked").allowed is not None
        assert decision(missing, "chunked").reason.startswith("too few usable blocks")

    def test_a_decision_far_beyond_the_boundary_reports_its_tests_level(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Changed requirement: a percentile bootstrap could not resolve a level below
        2 / (resamples - 1), so such a decision reported that bound. Fieller's interval
        inverts the paired t test, so its level is that test's p-value, however small."""
        found = (
            _compare(compare_data, vocabulary, comparison="superiority", margin=None)
            .measure({"buffered": 100.0, "streaming": 300.0})
            .analyze()
        )
        (decision,) = found.findings[0].decisions
        assert decision.outcome == "fails"
        assert decision.decided_at is not None and decision.decided_at < 1e-10


class TestEvaluate:
    def _tables(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary, repeats: int
    ) -> Tables:
        return Tables({**evaluate_data, "repeats": repeats}, vocabulary)

    def test_nine_passes_out_of_nine_do_not_show_ninety_percent(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        found = (
            self._tables(evaluate_data, vocabulary, 9)
            .measure({"catalog": True}, metric="activated_correctly")
            .analyze()
        )
        decision = found.findings[0].decisions[0]
        assert found.outcome == "inconclusive" and decision.form == "threshold"
        assert decision.difference == 1.0 and decision.interval is not None
        assert decision.interval.low == pytest.approx(0.7008, abs=1e-3)

    def test_sixty_out_of_sixty_do_and_none_out_of_nine_fail(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        holds = (
            self._tables(evaluate_data, vocabulary, 60)
            .measure({"catalog": True}, metric="activated_correctly")
            .analyze()
        )
        assert holds.outcome == "holds"
        fails = (
            self._tables(evaluate_data, vocabulary, 9)
            .measure({"catalog": False}, metric="activated_correctly")
            .analyze()
        )
        assert fails.outcome == "fails" and fails.calibration == ()


class TestWhatNeverDecides:
    def test_a_judged_metric_is_inconclusive_even_if_a_design_holds_one(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(compare_data, vocabulary).measure({"buffered": 100.0, "streaming": 150.0})
        judged = tuple(m.model_copy(update={"judged": True}) for m in tables.design.metrics)
        tables.design = tables.design.model_copy(update={"metrics": judged})
        found = tables.analyze()
        assert found.outcome == "inconclusive"
        assert found.findings[0].decisions[0].reason == "judged by a model: it never decides"

    def test_a_genre_that_gives_estimates_only_has_no_outcome(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(compare_data, vocabulary).measure({"buffered": 100.0, "streaming": 150.0})
        tables.design = tables.design.model_copy(update={"verdict_form": "none"})
        found = tables.analyze()
        assert found.outcome is None and found.findings == () and len(found.estimates) == 3

    def test_an_analysis_this_ix_does_not_have_is_refused(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(compare_data, vocabulary)
        tables.design = tables.design.model_copy(
            update={"analysis": AnalysisRef(id="acme.v1.analysis.sequential")}
        )
        with pytest.raises(ConfigError, match="no analysis"):
            tables.analyze()

    def test_a_control_of_zero_has_no_relative_difference(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        found = (
            _compare(compare_data, vocabulary)
            .measure({"buffered": 0.0, "streaming": 1.0}, wobble=0.0)
            .analyze()
        )
        assert found.outcome == "inconclusive"
        assert "no relative difference" in found.findings[0].decisions[0].reason
        assert not any(math.isnan(e.value or 0.0) for e in found.estimates)


class TestCountsMediansAndTheCheck:
    def _guarded(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary, guardrail: dict[str, Any]
    ) -> Tables:
        tables = _compare(compare_data, vocabulary, guardrails=[guardrail])
        tables.measure({"buffered": 100.0, "streaming": 100.0})
        tables.interactions.clear()  # the second metric of the same trials
        return tables

    def test_zero_errors_bound_the_error_rate_above_zero_and_still_hold(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """The defect behind this: an error rate was one number per trial, bootstrapped, so
        clean trials gave [0, 0] and held a threshold as if certain. As counts, ten clean
        trials of 1000 requests bound it near 3.8 / 10000, above zero, and hold a bound of
        1%."""
        tables = self._guarded(
            compare_data,
            vocabulary,
            {"metric": "error_rate", "threshold": {"op": "<=", "value": 0.01}},
        )
        found = tables.measure(
            {"buffered": (0, 1000), "streaming": (0, 1000)}, metric="error_rate"
        ).analyze()
        guardrail = found.findings[0].decisions[1]
        assert guardrail.method == "clustered wilson" and guardrail.outcome == "holds"
        assert guardrail.estimator == "rate"  # pooled as a rate, and labelled one
        assert guardrail.interval is not None and guardrail.interval.low == 0.0
        assert guardrail.interval.high == pytest.approx(3.84 / 10_003.84, rel=1e-2)

    def test_an_error_rate_above_its_bound_fails(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = self._guarded(
            compare_data,
            vocabulary,
            {"metric": "error_rate", "threshold": {"op": "<=", "value": 0.01}},
        )
        found = tables.measure(
            {"buffered": (0, 1000), "streaming": (50, 1000)}, metric="error_rate"
        ).analyze()
        assert found.findings[0].decisions[1].outcome == "fails" and found.outcome == "fails"

    def test_an_error_rate_bursting_in_one_trial_of_many_requests_does_not_hold(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Regression: nine clean trials and one with 4000 errors in 10000 requests held a
        bound of 20%, decided at 0, while the printed interval reached above 20%. The
        trials, not the requests, are what vary here, and they do not rule 20% out."""
        tables = self._guarded(
            compare_data,
            vocabulary,
            {"metric": "error_rate", "threshold": {"op": "<", "value": 0.2}},
        )
        tables.measure({"buffered": (0, 10_000), "streaming": (0, 10_000)}, metric="error_rate")
        burst = max(trial.seq for trial in tables.trials if trial.subject == "streaming")
        tables.readings = [
            reading.model_copy(update={"statistics": {"events": 4000.0, "units": 10_000.0}})
            if reading.seq == burst and reading.metric == "error_rate"
            else reading
            for reading in tables.readings
        ]
        guardrail = tables.analyze().findings[0].decisions[1]
        assert guardrail.interval is not None and guardrail.interval.high > 0.2
        assert guardrail.outcome == "inconclusive"
        assert guardrail.decided_at is not None and guardrail.decided_at > 0.05

    def test_a_rate_compared_in_points(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = self._guarded(compare_data, vocabulary, {"metric": "error_rate", "margin": "1pp"})
        found = tables.measure(
            {"buffered": (10, 1000), "streaming": (12, 1000)}, metric="error_rate"
        ).analyze()
        guardrail = found.findings[0].decisions[1]
        assert guardrail.unit == "pp" and guardrail.method == "newcombe (clustered wilson)"
        assert guardrail.difference == pytest.approx(0.2) and guardrail.outcome == "holds"

    def test_a_median_compares_the_per_block_differences(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        compare_data["primary"]["estimator"] = "median"
        found = (
            _compare(compare_data, vocabulary, comparison="superiority", margin=None)
            .measure({"buffered": 100.0, "streaming": 110.0})
            .analyze()
        )
        (decision,) = found.findings[0].decisions
        assert decision.method == "order statistics" and decision.outcome == "fails"

    def test_a_maximum_never_decides(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(compare_data, vocabulary).measure({"buffered": 100.0, "streaming": 150.0})
        primary = tables.design.primary
        assert primary is not None
        tables.design = tables.design.model_copy(
            update={"primary": primary.model_copy(update={"estimator": "max"})}
        )
        (decision,) = tables.analyze().findings[0].decisions
        assert decision.outcome == "inconclusive" and decision.reason.startswith("min and max")

    def test_every_trial_reading_the_same_number_decides_nothing(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        evaluate_data["primary"] = {"metric": "tokens_total"}
        evaluate_data["threshold"] = {"op": "<", "value": 1000}
        evaluate_data["probes"][0].pop("truth")
        tables = Tables({**evaluate_data, "repeats": 5}, vocabulary)
        found = tables.measure({"catalog": 500.0}, metric="tokens_total", wobble=0.0).analyze()
        (decision,) = found.findings[0].decisions
        assert decision.outcome == "inconclusive" and "no spread" in decision.reason

    def test_a_control_that_differs_from_itself_makes_the_run_inconclusive(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Changed requirement: the A/A pass widened every interval by its far end. It is a
        check now: the verdict would be ``fails``, but the control's second sample reads 20%
        above its first, so nothing compared in that environment is relied on."""
        tables = _compare(compare_data, vocabulary)
        tables.measure({"buffered": 100.0, "streaming": 120.0})
        calibration = {trial.seq for trial in tables.trials if trial.role == "calibration"}
        tables.readings = [
            reading.model_copy(update={"statistics": {"p99": reading.statistics["p99"] * 1.2}})
            if reading.seq in calibration
            else reading
            for reading in tables.readings
        ]
        found = tables.analyze()
        assert found.findings[0].outcome == "fails"
        assert found.outcome == "inconclusive" and found.reason.startswith("calibration:")
        (check,) = found.calibration
        assert check.stable is False and check.confidence == pytest.approx(0.99)

    def test_a_check_that_cannot_be_made_leaves_the_run_inconclusive(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(compare_data, vocabulary)
        lost = {trial.seq: "harness" for trial in tables.trials if trial.role == "calibration"}
        found = tables.measure({"buffered": 100.0, "streaming": 100.0}, fail=lost).analyze()
        assert found.findings[0].outcome == "holds"
        (check,) = found.calibration
        assert check.stable is None and "could not be made" in check.reason
        assert found.outcome == "inconclusive" and "could not be made" in found.reason
        assert "did not hold still" not in found.reason  # nothing showed that it did not

    @staticmethod
    def _steady_control(tables: Tables, control: float, calibration: float) -> Tables:
        """Every trial of the control reads ``control``, and of its second sample
        ``calibration``, with no wobble; the variant keeps what it measured."""
        steady = {"control": control, "calibration": calibration}
        tables.readings = [
            reading.model_copy(update={"statistics": {"p99": steady[reading.role]}})
            if reading.role in steady
            else reading
            for reading in tables.readings
        ]
        return tables

    def test_a_control_that_reads_the_same_in_both_samples_is_stable(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Regression: a deterministic control (a size, a count, a fixed suite's score) read
        the same number in both samples, the check found "no spread", could not be made,
        and made the run inconclusive, saying the environment did not hold still."""
        tables = _compare(compare_data, vocabulary, comparison="superiority", margin=None)
        tables.measure({"buffered": 100.0, "streaming": 90.0})
        found = self._steady_control(tables, 100.0, 100.0).analyze()
        (check,) = found.calibration
        assert check.stable is True and check.difference == 0.0 and check.reason == ""
        assert found.outcome == "holds" and found.reason == ""

    def test_a_control_whose_second_sample_reads_steadily_higher_differs_from_itself(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        tables = _compare(compare_data, vocabulary, comparison="superiority", margin=None)
        tables.measure({"buffered": 100.0, "streaming": 90.0})
        found = self._steady_control(tables, 100.0, 110.0).analyze()
        (check,) = found.calibration
        assert check.stable is False and check.difference == pytest.approx(10.0)
        assert found.outcome == "inconclusive" and "differs from its own" in found.reason

    @pytest.mark.parametrize(("control", "variant"), [(0.3, 0.7), (1.0, 3.0), (0.7, 0.3)])
    def test_constant_readings_decide_nothing_whatever_their_ratio(
        self, control: float, variant: float, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        """Regression: "no spread" was tested as exact proportionality, ``a == ratio * b``,
        which 0.7 and 0.3 miss in binary; Fieller's interval then had zero width and the
        decision was made at a level of 0."""
        found = (
            _compare(compare_data, vocabulary, comparison="superiority", margin=None)
            .measure({"buffered": control, "streaming": variant}, wobble=0.0)
            .analyze()
        )
        (decision,) = found.findings[0].decisions
        assert decision.outcome == "inconclusive" and "no spread" in decision.reason
        assert decision.decided_at is None and decision.interval is None


def test_a_run_whose_every_block_read_the_same_gives_no_spread(
    compare_data: dict[str, Any], vocabulary: Vocabulary
) -> None:
    """Regression: a spread of 0 made the plan say a run could detect a difference of 0."""
    flat = _compare(compare_data, vocabulary).measure(
        {"buffered": 100.0, "streaming": 100.0}, wobble=0.0
    )
    assert stats.spread(flat.design, flat.trials, flat.interactions, flat.readings) is None
    varied = _compare(compare_data, vocabulary).measure({"buffered": 100.0, "streaming": 100.0})
    found = stats.spread(varied.design, varied.trials, varied.interactions, varied.readings)
    assert found is not None and found.sd > 0
