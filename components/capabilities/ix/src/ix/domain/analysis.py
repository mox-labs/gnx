"""Analysis: what a run's readings say about the decision the experiment declared.

A pure function of the design and the three tables a run records (trials, interactions,
readings). It runs outside the run, so it can be repeated over a stored run with no host.
:data:`METHOD` is this docstring in the words a report prints; the judgments behind each
choice, with their sources and the simulations that check them, are in
``docs/design/2026-10-19-record.md``.

**Two reductions, then an interval.** Each trial's reading is reduced to one number by the
decision's ``statistic`` (the p99 of that trial's latencies). The trials' numbers are combined
by its ``estimator`` (their mean). The decision is made on a 95% interval for the estimate,
never on the estimate alone. The method follows the measurement
(:mod:`ix.domain.intervals` holds each):

* a ``mean`` gets Student's t interval; a difference of means is the t interval of the
  per-block differences (a **block** is one repeat of one probe in one cell, where every
  subject ran side by side), and a relative difference is Fieller's interval for the ratio
  of the two means, measured in the same blocks;
* a ``median`` gets the order-statistic interval, of the per-block differences for a
  comparison (so a median compares by the median of the per-block differences);
* a ``boolean`` metric is a rate over trials, with a Wilson score interval; a ``count``
  metric (events out of units, as failed requests out of requests sent) is a rate pooled
  over trials, with the Wilson interval at Korn and Graubard's effective sample size, the
  trial as the cluster. A difference of two booleans' rates is paired, block by block
  (Tango's score interval of the paired table); a difference of two counts combines their
  intervals (Newcombe's method 10). None of these has zero width, whatever was counted;
* ``min`` and ``max`` have no interval ix can stand behind: they are estimated and never
  decide.

**What the claim covers.** The hypothesis is about these probes, or about probes like these
(:data:`~ix.domain.experiment.Covers`), and the unit of evidence follows. About these probes it
is the block. About probes like these it is the probe, since repeating one says nothing of
another: a probe's repeats are combined first (:func:`_units`), and the same methods read one
number a probe. For a rate that number is a share, a count's too, so a rate is then the mean of
the probes' own, each weighing the same however many requests it made. A share varies no more
than one trial does, so reading it as one is cautious: wider than it need be where probes are
alike and their trials vary, and what a probe that was not drawn could do is always left open.
Both ranges are computed; the verdict rests on the claimed one alone, and the A/A check, which
asks about the run, on blocks.

**The comparison.** With the control ``c`` and a variant ``v``, the *gain* is ``v - c`` turned
so that positive is better (the metric's direction decides), on the margin's basis: percent
of the control, percentage points, or the metric's own unit. ``superiority``, which has no
margin, uses percent of the control, and points for a rate. For the interval ``[lo, hi]`` of
the gain:

* ``superiority`` holds when ``lo > 0`` and fails when ``hi < 0``;
* ``non-inferiority`` with margin ``m`` holds when ``lo > -m`` and fails when ``hi < -m``:
  a one-sided test at 2.5%, the convention of FDA's 2016 guidance;
* ``equivalence`` holds when the interval lies inside ``(-m, m)`` and fails when it lies
  wholly outside: two one-sided tests at 2.5% each, stricter than the 5% of a 90% interval;
* a ``threshold`` holds when the subject's own interval lies wholly on the right side of it,
  and fails when wholly on the wrong side.

Anything else is ``inconclusive``. Two identical subjects are therefore inconclusive under
``superiority`` (no difference was shown either way), and hold under ``non-inferiority``
once the interval is narrower than the margin (a loss beyond the margin was ruled out).

**More than one decision.** The verdict holds only if every decision (each variant, in each
cell, on the primary and on each guardrail) holds. That is an intersection-union test
(Berger 1982): each decision is read at the full level, and requiring all of them adds no
chance of a false ``holds``, so the ``holds`` side takes no correction. The verdict fails if
any decision fails, so the ``fails`` side is a union, and Holm's step-down procedure holds
the family to the level there: the decision at step ``i`` of ``m``, in order of level, is
allowed ``alpha / (m - i + 1)``. The family is fixed by the design before any reading is
looked at: a decision that could not be computed stays in it, undecided, so missing data
never loosens the correction for the rest. A model-judged decision is outside it. A
decision's ``decided_at`` is the smallest two-sided level at which it would be made: its
test's p-value where the interval inverts a test, otherwise searched down to 1e-6.

**Calibration is a check.** Under A/A calibration the control runs twice in every block. The
control's second sample is compared with its first, with the same method, at the level
:data:`CHECK_LEVEL` shared out over every such check (Bonferroni), so a stable environment
fails the check in at most one run in a hundred. A control that reads the same in both
samples of every block held still, and passes. A check that finds the control differing
from itself, or that cannot be made, makes the run inconclusive and says why. It never
changes an interval.

**Lost trials.** A trial the harness or a sensor failed is missing data: it is left out and
counted. Too much of it decides nothing. A decision, and an A/A check, is undecided when fewer
than :data:`MIN_READ` of its planned blocks gave a value on every side, or when one side lost
more blocks than the other by more than a fair coin explains (:data:`LOPSIDED`): what remains of a
side that loses its slow trials flatters it. It is said per decision, so a guardrail that was read
still fails.

**Failures.** A trial the subject failed is no loss, and counts against the subject. Where every
deciding metric is a pass rate (a boolean), it reads as the value that fails the decision
(:func:`_failed_reads`), for every subject and the control alike: a crash the variant no longer
has is a gain. A block in which both fail reads as agreement, which helps a claim of no
difference, so a ``non-inferiority`` that would hold is read again without the blocks the control
failed, as planned and not read, and holds only if both readings do (:func:`_against_control`).
No one value fails both ends of an ``equivalence``, and a number or a count has none for a failed
trial. Where one of these decides, a subject that failed any trial of a cell fails that cell, and
under a comparison a control that failed one, in either of its turns, makes the cell inconclusive
instead, whatever the variant did.

**A model-judged metric never decides.** ``validate`` refuses one as a primary or a
guardrail; if a design holds one anyway, its decision is inconclusive.

**A check observes; it does not estimate.** The analysis ``ix.v1.analysis.check``
(:data:`CHECK`) decides on a boolean primary alone, with no interval: for each subject in
each cell it ``holds`` when the primary read true on every trial, ``fails`` when it read
false on any or the subject failed one, and is ``inconclusive`` only when no trial read
false and one could not be read (a harness failure, a sensor that gave nothing), or none was
carried out. It needs no fewer trials than one. Its method, which a report prints, says
what one observation cannot show: how often the predicate holds. The Wilson interval of the
observed share is said beside each finding, for a subject whose result can vary.

**A search falsifies; it never confirms.** The analysis ``ix.v1.analysis.falsify``
(:data:`FALSIFY`) reads trials that are each a campaign (:mod:`ix.domain.campaign`): one search
for an input that breaks the property the boolean primary names. The inputs of one campaign are
not independent, since a tool picks each from what the earlier ones did, so nothing is
estimated over them; the campaigns of one probe are, when each starts from its own seed and
shares no state. So each probe, for each subject in each cell, is decided on its own
(:class:`Searched`), and never pooled with another, whose chance of finding something differs:
``falsified`` when a campaign found a counterexample that failed again when it was run again;
``not falsified`` when every campaign was carried out and none found one, with the upper
confidence limit that leaves on the chance that one such campaign finds one
(:func:`~ix.domain.intervals.clean_limit`), left out when the campaigns share something
(:attr:`~ix.domain.design.Design.shared`); and ``inconclusive`` when a campaign could not be
carried out, or found a counterexample that did not fail again. The word ``holds`` is never
used: a search that found nothing shows nothing about the inputs it did not try.

Limits:

* Fewer than :data:`MIN_BLOCKS` usable blocks (trials, for one subject) decide nothing; a
  median needs :data:`~ix.domain.intervals.MEDIAN_MIN`.
* Every trial reading the same number gives no spread to make a t interval from: such a
  decision is inconclusive, never certain.
* A one-sample t interval under-covers when the per-trial numbers are strongly skewed; a
  ``median`` is the remedy. A paired difference is far less sensitive.
* A relative difference has no bounded interval when the control's mean is not
  distinguishable from zero, and none at all when it is zero.
* The interval of a difference of two counts does not use the blocks' pairing: it is
  wider, not narrower, for that. A difference of two booleans does, and where only one side
  ever gains (a pruned suite kills a subset of what the whole suite kills) its high end
  is liberal: a ``fails`` there is wrong up to about 4% of the time where 2.5% is stated,
  while a ``holds`` stays within 2.5% (design record §32).
* A rate whose rare events arrive in bursts concentrated in a few trials is under-covered:
  too few trials carry them to estimate their spread.
* The A/A check sees a shift between the control's two samples, not every kind of
  instability, and has little power with few blocks.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Final, Literal

from ix.domain import intervals
from ix.domain.campaign import Counterexample
from ix.domain.errors import ConfigError
from ix.domain.experiment import STATISTICS, Level, default_estimator
from ix.domain.genre import CONTROL
from ix.domain.intervals import MEDIAN_MIN, Span
from ix.domain.run import CALIBRATION, cell_key, turns
from ix.domain.schema import Record

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

    from ix.domain.design import Design
    from ix.domain.experiment import Covers, Guardrail, Margin, MetricRef, Threshold
    from ix.domain.genre import AnalysisRef
    from ix.domain.run import Interaction, Reading, Trial
    from ix.domain.types import Metric

#: The outcome of a decision, a finding or a run. A genre that falsifies gives the last three
#: only; every other that decides gives the first three.
Outcome = Literal["holds", "fails", "inconclusive", "falsified", "not falsified"]

#: The confidence each decision is held to, and the level of every reported interval.
CONFIDENCE = 0.95
#: The fewest usable blocks (or trials, for one subject) an interval is computed from.
MIN_BLOCKS = 3
#: The chance that a stable environment fails the A/A check in one run, shared out over
#: every check the run makes.
CHECK_LEVEL = 0.01

#: When too much was lost to decide: the least share of the planned blocks that must be read, and
#: the two-sided level at which one side's extra losses are more than a fair coin gives (five to
#: none, seven to one). Both are conventions: no source sets either number.
MIN_READ = 0.5
LOPSIDED = 0.10

#: The method in the words a report prints.
METHOD: tuple[str, ...] = (
    "Each trial is reduced by the statistic; trials combine by the estimator.",
    "For a claim about these probes the unit of evidence is the block. For one about probes like "
    "these it is the probe: its repeats combine first, for a rate into a share read as one trial, "
    "so every probe weighs the same. The range of the claim not made is shown where it can be "
    "computed, and decides nothing.",
    f"Intervals are {CONFIDENCE:.0%}: Student's t for a mean (of the per-block differences "
    "in a comparison; Fieller's for a relative one), order statistics for a median, a "
    "Wilson score interval for a rate (pooled over trials, the trial as cluster, for a "
    "count), Tango's paired score interval for a difference of two booleans' rates and "
    "Newcombe's for a difference of two counts. min and max never decide.",
    "The verdict holds only if every decision holds, so each is read at the full level "
    "(an intersection-union test); it fails if any fails, so the fails side is corrected "
    "by Holm's procedure.",
    "Under A/A calibration the control is compared with itself as a check: if it differs "
    "from itself, or cannot be checked, the run is inconclusive. It never widens an "
    "interval.",
    "A trial the subject failed is a failure in a pass rate, the control's too; a claim of no "
    "worse holds only if it does without the blocks the control failed as well. "
    "Where a number, a count or an equivalence decides, one fails the subject, and one of the "
    "control's makes the finding inconclusive.",
    f"A decision is inconclusive when fewer than {MIN_READ:.0%} of its blocks gave a value on "
    "every side, or when the harness or a sensor lost more of one side's than the other's by more "
    f"than a fair coin gives one time in {1 / LOPSIDED:.0f}.",
    f"Fewer than {MIN_BLOCKS} usable blocks on a side decide nothing ({MEDIAN_MIN} for a "
    "median); every trial reading the same number decides nothing.",
)

_ALPHA = round(1 - CONFIDENCE, 12)

#: The analysis that observes whether a predicate held on every trial (see the module
#: docstring): a check, not an estimate.
CHECK = "ix.v1.analysis.check"

#: The analysis that reads each trial as a search for an input that breaks the primary (see
#: the module docstring): it falsifies, and never confirms.
FALSIFY = "ix.v1.analysis.falsify"

#: The analyses ix has, by the id a genre names. None of them takes a parameter.
ANALYSES: frozenset[str] = frozenset(
    {
        "ix.v1.analysis.evaluate",
        "ix.v1.analysis.compare",
        "ix.v1.analysis.characterize",
        CHECK,
        FALSIFY,
    }
)


def observes(analysis: AnalysisRef) -> bool:
    """Whether ``analysis`` observes rather than estimates: it decides on a boolean primary
    alone, held on every trial, with no interval over the trials' values, so it needs no
    minimum of trials and reads no threshold, margin or guardrail."""
    return analysis.id in (CHECK, FALSIFY)


def _campaigns(n: int) -> str:
    return f"{n} campaign{'' if n == 1 else 's'}"


def limit_text(campaigns: int) -> str:
    """What ``campaigns`` clean campaigns of one probe show, in words: the upper confidence
    limit on the chance that one such campaign finds a counterexample, rounded up."""
    limit = f"{math.ceil(intervals.clean_limit(campaigns) * 1000) / 10:g}%"
    row = "one clean campaign" if campaigns == 1 else f"{campaigns} clean campaigns in a row"
    return (
        f"an upper limit of {limit} on the chance that one such campaign finds a counterexample "
        f"(one-sided, {1 - intervals.CLEAN_LEVEL:.0%}): at {limit} or more, {row} would happen "
        "less than one time in twenty"
    )


#: The method of a search, in the words a report prints.
FALSIFY_METHOD: tuple[str, ...] = (
    "Each trial is one campaign: a search from a seed of its own for an input that breaks the "
    "property. falsified means a campaign found one that broke it every time it was run again, "
    "each in a process of its own, or that the program under test died in two campaigns or more; "
    "not falsified means every campaign was carried out and none found one; inconclusive means "
    "a campaign could not be carried out, or what it found did not break the property every "
    "time.",
    "not falsified is not evidence that no input breaks the property. Its limit is on what "
    "campaigns like these find: this generator, at this effort. It holds only where campaigns "
    "share nothing, is given for each probe alone, and is not corrected for how many probes "
    "there are.",
)


def check_method(trials: int) -> tuple[str, ...]:
    """The method of a check, in the words a report prints, for ``trials`` trials of each
    subject in each cell: what its verdict says, and what it cannot."""
    count = f"{trials} trial{'' if trials == 1 else 's'}"
    return (
        f"Check, {count} in each cell. holds means the primary was true on every trial run; "
        "fails means it was false on at least one, or the subject failed one; inconclusive "
        "means a trial could not be read (a harness or sensor failure), so nothing was shown.",
        "This is an observation, not an estimate: it does not say how often the predicate holds.",
        "It is a reliable gate only for a subject that gives the same result every time it is "
        "run on the same input. For a subject whose output can vary (an agent session, a "
        "model call, a service under load), a pass shows the result is possible and a fail "
        "shows failure is possible; neither is a rate.",
        "To rely on such a subject, decide on its pass rate held to a threshold, over as many "
        "trials as `ix plan` says can show it.",
    )


class Interval(Record):
    low: float
    high: float


class Estimate(Record):
    """One subject's estimate of one metric in one cell."""

    subject: str
    role: str
    cell: dict[str, Level] = {}
    metric: str
    statistic: str
    estimator: str
    unit: str = ""
    #: Usable trials behind the estimate.
    n: int
    value: float | None = None
    #: At :data:`CONFIDENCE`. None when the method has none (too few trials, no spread, a
    #: ``min`` or ``max``).
    interval: Interval | None = None
    #: The interval for what the hypothesis does not cover: probes like these, or these.
    other: Interval | None = None


class CalibrationCheck(Record):
    """The control against its own second sample: whether the environment held still enough
    to compare in."""

    cell: dict[str, Level] = {}
    metric: str
    statistic: str
    estimator: str
    #: ``%`` of the control, ``pp`` or the metric's unit.
    unit: str
    #: Blocks in which both samples of the control have a usable trial.
    n: int
    #: The second sample minus the first.
    difference: float | None = None
    #: At ``confidence``, the check's own level.
    interval: Interval | None = None
    confidence: float
    #: False when the interval excludes zero; None when the check could not be made.
    stable: bool | None = None
    reason: str = ""


#: The test a decision makes; ``predicate`` is a check's: true on every trial, observed.
Form = Literal["superiority", "non-inferiority", "equivalence", "threshold", "predicate"]


class Decision(Record):
    """One thing the verdict depends on: the primary, or one guardrail, for one subject in
    one cell."""

    part: Literal["primary", "guardrail"]
    metric: str
    statistic: str
    estimator: str
    form: Form
    #: What must be true, in words: ``at most 5% worse than buffered``.
    claim: str
    #: ``%`` of the control, ``pp`` or the metric's unit.
    unit: str = ""
    #: Which way is better for this metric.
    better: str = ""
    #: The interval method, in words: ``t``, ``fieller``, ``order statistics``, ``wilson``,
    #: ``clustered wilson``, ``tango (paired)``, ``newcombe (clustered wilson)``.
    method: str = ""
    #: The subject minus the control (for a threshold: the subject's own estimate).
    difference: float | None = None
    #: At :data:`CONFIDENCE`, unadjusted: Holm's procedure adjusts the level a ``fails``
    #: is allowed, not the interval printed.
    interval: Interval | None = None
    #: The interval for what the hypothesis does not cover (probes like these, or these). It
    #: decides nothing.
    other: Interval | None = None
    #: Usable blocks (for a threshold: trials); probes, for a claim about probes like these.
    n: int = 0
    #: The smallest two-sided significance level at which this decision would be made. None
    #: when no level makes it.
    decided_at: float | None = None
    #: The level it was allowed: the full level for ``holds``, Holm's for ``fails``.
    allowed: float | None = None
    outcome: Outcome = "inconclusive"
    reason: str = ""


class Searched(Record):
    """What the campaigns of one probe showed, for one subject in one cell."""

    probe: str
    outcome: Outcome
    reason: str = ""
    #: The campaigns planned, those that found nothing, and those whose counterexample failed
    #: again.
    campaigns: int
    clean: int
    found: int
    #: The one-sided upper confidence limit, at ``1 - CLEAN_LEVEL``, on the chance that one
    #: such campaign finds a counterexample. None unless every campaign was clean and they
    #: share nothing; ``reason`` says which.
    limit: float | None = None
    #: The shortest input a campaign found.
    counterexample: Counterexample | None = None


class Finding(Record):
    """The outcome for one subject in one cell: it holds only if every decision does, and is
    not falsified only if no probe's campaigns falsified it."""

    subject: str
    cell: dict[str, Level] = {}
    outcome: Outcome
    reason: str = ""
    decisions: tuple[Decision, ...] = ()
    #: For a genre that falsifies: what each probe's campaigns showed.
    searches: tuple[Searched, ...] = ()


class FailureCount(Record):
    subject: str
    role: str
    owner: str
    reason: str
    count: int


class Analysis(Record):
    """What the readings say. ``outcome`` is None for a genre that gives estimates only."""

    id: str
    confidence: float = CONFIDENCE
    method: tuple[str, ...] = METHOD
    #: How many decisions Holm's procedure corrected together on the ``fails`` side.
    family: int = 0
    #: Holds only if every finding holds; fails if any fails; inconclusive, with ``reason``,
    #: when the calibration check does not pass or no trial was carried out.
    outcome: Outcome | None = None
    reason: str = ""
    findings: tuple[Finding, ...] = ()
    estimates: tuple[Estimate, ...] = ()
    calibration: tuple[CalibrationCheck, ...] = ()
    failures: tuple[FailureCount, ...] = ()
    notes: tuple[str, ...] = ()


# --- the run's data ----------------------------------------------------------------------


def _mean(values: Sequence[float]) -> float:
    return math.fsum(values) / len(values)


_COMBINE: dict[str, Callable[[Sequence[float]], float]] = {
    "mean": _mean,
    "rate": _mean,
    "median": statistics.median,
    "min": min,
    "max": max,
}

type Block = tuple[int, str, str]


@dataclass(frozen=True, kw_only=True)
class _SubjectInCell:
    """Whose trials are read: one subject, in one role, in one cell (by its key)."""

    subject: str
    role: str
    cell: str


def _failed_reads(design: Design) -> dict[str, float]:
    """What a trial its subject failed reads as, by deciding metric: what fails the decision, so
    that no failure helps the subject. Empty where a failure has no such value and fails the
    finding instead: a number or a count decides, one metric is bounded from both sides (by an
    equivalence, or by two decisions), or no rate decides."""
    decides = design.verdict_form != "none" and not observes(design.analysis)
    if not decides or design.comparison == "equivalence":
        return {}
    found: dict[str, float] = {}
    asked = [(design.primary, design.threshold), *((g, g.threshold) for g in design.guardrails)]
    for ref, threshold in asked:
        metric = design.metric(ref.metric) if ref else None
        if metric is None or metric.shape != "boolean":
            return {}
        wanted = {">": "higher", "<": "lower"}[threshold.op[0]] if threshold else metric.direction
        value = {"higher": 0.0, "lower": 1.0}.get(wanted)
        if value is None or found.setdefault(metric.name, value) != value:
            return {}
    return found


class _Data:
    """A run's readings, arranged for the questions the analysis asks."""

    def __init__(
        self,
        design: Design,
        trials: Sequence[Trial],
        interactions: Sequence[Interaction],
        readings: Sequence[Reading],
    ) -> None:
        self.design = design
        self.trials = {trial.seq: trial for trial in trials}
        self.interactions = {interaction.seq: interaction for interaction in interactions}
        self.readings: dict[tuple[int, str], Reading] = {
            (reading.seq, reading.metric): reading for reading in readings
        }
        self.cells: dict[str, dict[str, Level]] = {}
        for trial in trials:
            self.cells.setdefault(cell_key(trial.cell), dict(trial.cell))
        self.failed_reads = _failed_reads(design)
        #: How many blocks were planned that are not among ``trials``.
        self.left_out = 0

    def without(self, blocks: Collection[Block]) -> _Data:
        """The run with ``blocks`` planned and not read."""
        kept = [trial for trial in self.trials.values() if trial.block not in blocks]
        read = _Data(
            self.design, kept, list(self.interactions.values()), list(self.readings.values())
        )
        read.left_out = len(blocks)
        return read

    def failed(self, who: _SubjectInCell) -> set[Block]:
        """The blocks in which ``who`` failed its trial."""
        return {
            trial.block
            for trial in self.trials.values()
            if self._belongs(trial, who) and self.crashed(trial.seq)
        }

    def _belongs(self, trial: Trial, who: _SubjectInCell) -> bool:
        return (trial.subject, trial.role, cell_key(trial.cell)) == (
            who.subject,
            who.role,
            who.cell,
        )

    def _usable(self, who: _SubjectInCell, metric: str) -> dict[Block, Reading]:
        return {
            trial.block: reading
            for trial in self.trials.values()
            if self._belongs(trial, who)
            and (reading := self.readings.get((trial.seq, metric))) is not None
            and reading.failure is None
        }

    def sample(self, who: _SubjectInCell, metric: str, statistic: str) -> dict[Block, float]:
        """The usable trials of one subject in one cell, by block, as numbers; in a deciding pass
        rate, those the subject failed too."""
        found: dict[Block, float] = {}
        if metric in self.failed_reads:
            found = dict.fromkeys(self.failed(who), self.failed_reads[metric])
        for block, reading in self._usable(who, metric).items():
            number = reading.number(statistic)
            if number is not None and math.isfinite(number):
                found[block] = number
        return found

    def counts(self, who: _SubjectInCell, metric: str) -> dict[Block, tuple[int, int]]:
        """The usable trials of one subject in one cell, by block, as (events, units)."""
        return {
            block: counted
            for block, reading in self._usable(who, metric).items()
            if (counted := reading.counted()) is not None
        }

    def unread(self, who: _SubjectInCell, measure: _Measure) -> tuple[set[Block], set[Block]]:
        """The blocks planned for one subject in one cell, and those of them that gave no value."""
        name = measure.metric.name
        read: set[Block] = set(
            self.counts(who, name)
            if measure.metric.shape == "count"
            else self.sample(who, name, measure.statistic)
        )
        planned = {trial.block for trial in self.trials.values() if self._belongs(trial, who)}
        return planned, planned - read

    def crashed(self, seq: int) -> bool:
        """Whether the subject failed this trial."""
        carried = self.interactions.get(seq)
        return (
            carried is not None
            and carried.failure is not None
            and carried.failure.owner == "subject"
        )

    def subject_failures(self, who: _SubjectInCell) -> tuple[int, int]:
        """(trials the subject failed, trials carried out) for one subject in one cell."""
        failed = carried = 0
        for interaction in self.interactions.values():
            trial = self.trials.get(interaction.seq)
            if trial is None or not self._belongs(trial, who):
                continue
            carried += 1
            failed += self.crashed(interaction.seq)
        return failed, carried

    def failure_counts(self) -> tuple[FailureCount, ...]:
        counts: dict[tuple[str, str, str, str], int] = {}
        for interaction in self.interactions.values():
            if interaction.failure is not None:
                key = (
                    interaction.subject,
                    interaction.role,
                    interaction.failure.owner,
                    interaction.failure.reason,
                )
                counts[key] = counts.get(key, 0) + 1
        for reading in self.readings.values():
            if reading.failure is not None:
                key = (reading.subject, reading.role, reading.failure.owner, reading.failure.reason)
                counts[key] = counts.get(key, 0) + 1
        return tuple(
            FailureCount(subject=subject, role=role, owner=owner, reason=reason, count=count)
            for (subject, role, owner, reason), count in sorted(counts.items())
        )


def _reductions(ref: MetricRef | Guardrail, metric: Metric) -> tuple[str, str]:
    statistic = ref.statistic or STATISTICS[metric.shape][0]
    estimator = ref.estimator or default_estimator(metric.shape)
    return statistic, estimator


@dataclass(frozen=True)
class _Measure:
    """What a decision is about: the part of the hypothesis it is, the metric, and how the
    metric's trials are reduced."""

    part: Literal["primary", "guardrail"]
    metric: Metric
    statistic: str
    estimator: str

    @property
    def rate(self) -> bool:
        """A boolean or a count: a share of something, decided on a score interval."""
        return self.metric.shape in ("boolean", "count")


def _measure(
    part: Literal["primary", "guardrail"], ref: MetricRef | Guardrail, metric: Metric
) -> _Measure:
    statistic, estimator = _reductions(ref, metric)
    return _Measure(part=part, metric=metric, statistic=statistic, estimator=estimator)


# --- intervals ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Estimated:
    """An estimate, its interval at any level, the method that gave it, and why there is
    no interval when there is none."""

    n: int
    value: float | None = None
    span: Span | None = None
    method: str = ""
    problem: str = ""


_UNDECIDABLE = "min and max have no interval ix decides on; use mean or median"
_FLAT = "every trial read the same number, so there is no spread to make an interval from"


def _too_few(n: int, needed: int, what: str = "usable trials") -> str:
    return f"too few {what} ({n}; {needed} needed)"


def _units(blocks: Iterable[Block], covers: Covers) -> list[list[Block]]:
    """The units of evidence for a claim that ``covers`` these probes, a block each, or probes
    like these, a probe each with all its blocks."""
    if covers == "these-probes":
        return [[block] for block in blocks]
    by_probe: dict[str, list[Block]] = {}
    for block in blocks:
        by_probe.setdefault(block[2], []).append(block)
    return list(by_probe.values())


def _named(covers: Covers, what: str) -> str:
    return what if covers == "these-probes" else "usable probes"


def _shares(
    data: _Data, who: _SubjectInCell, measure: _Measure
) -> Mapping[Block, tuple[float, int]]:
    """(events, tries) of a rate, by block; a boolean's block is one try."""
    name = measure.metric.name
    if measure.metric.shape == "count":
        return data.counts(who, name)
    return {b: (value, 1) for b, value in data.sample(who, name, measure.statistic).items()}


def _share(counts: Mapping[Block, tuple[float, int]], unit: Sequence[Block]) -> float:
    """The rate over the blocks of one unit."""
    return math.fsum(counts[b][0] for b in unit) / sum(counts[b][1] for b in unit)


def _clustered(counts: Mapping[Block, tuple[int, int]], blocks: Iterable[Block]) -> Span:
    """The span of a rate pooled over every unit counted, the block as the cluster."""
    counted = [counts[block] for block in blocks]
    return intervals.clustered_rate([e for e, _ in counted], [t for _, t in counted])


def _own(data: _Data, who: _SubjectInCell, measure: _Measure, covers: Covers) -> _Estimated:
    """One subject's estimate in one cell, and its interval."""
    if not measure.rate:
        sample = data.sample(who, measure.metric.name, measure.statistic)
        if not sample:
            return _Estimated(0)
        return _numbers(_combined(sample, _units(sample, covers), measure), measure, covers)

    counts = _shares(data, who, measure)
    units = _units(counts, covers)
    n = len(units)
    if not units:
        return _Estimated(0)
    pooled = measure.metric.shape == "count" and covers == "these-probes"
    shares = [_share(counts, unit) for unit in ([list(counts)] if pooled else units)]
    value = _mean(shares)
    if n < MIN_BLOCKS:
        problem = _too_few(n, MIN_BLOCKS, _named(covers, "usable trials"))
        return _Estimated(n, value, problem=problem)
    if pooled:
        return _Estimated(
            n, value, _clustered(data.counts(who, measure.metric.name), counts), "clustered wilson"
        )
    return _Estimated(n, value, intervals.wilson(math.fsum(shares), n), "wilson")


def _combined(
    values: Mapping[Block, float], units: Sequence[Sequence[Block]], measure: _Measure
) -> list[float]:
    """One number a unit: its blocks' numbers, combined as the trials are."""
    combine = _COMBINE[measure.estimator]
    return [combine([values[block] for block in unit]) for unit in units]


def _numbers(values: list[float], measure: _Measure, covers: Covers) -> _Estimated:
    """A mean or a median of plain numbers, one a unit, and its interval."""
    n, estimator = len(values), measure.estimator
    value = _COMBINE[estimator](values)
    if estimator in ("min", "max"):
        return _Estimated(n, value, problem=_UNDECIDABLE)
    needed = MEDIAN_MIN if estimator == "median" else MIN_BLOCKS
    if n < needed:
        what = _named(covers, "usable trials")
        return _Estimated(n, value, problem=_too_few(n, needed, what))
    if min(values) == max(values):
        return _Estimated(n, value, problem=_FLAT)
    if estimator == "median":
        return _Estimated(n, value, intervals.median(values), "order statistics")
    return _Estimated(n, value, intervals.mean(values), "t")


_UNITS = {"relative": "%", "points": "pp"}


def _basis(measure: _Measure, margin: Margin | None) -> str:
    """The basis a difference is on: the margin's, else percent of the control, or points
    for a rate."""
    if margin is not None:
        return margin.basis
    return "points" if measure.rate else "relative"


def _rate_gap(
    data: _Data,
    who: _SubjectInCell,
    control: _SubjectInCell,
    measure: _Measure,
    scale: float,
    covers: Covers,
) -> _Estimated:
    """The difference of two rates, in the blocks both sides have, paired: only the units in
    which the two disagree move it. Two counts read by block pool their requests, which do not
    pair, so their difference combines the two sides' own intervals."""
    ours, theirs = _shares(data, who, measure), _shares(data, control, measure)
    blocks = sorted(ours.keys() & theirs.keys())
    units = _units(blocks, covers)
    n = len(units)
    if n < MIN_BLOCKS:
        return _Estimated(n, problem=_too_few(n, MIN_BLOCKS, _named(covers, "usable blocks")))
    if measure.metric.shape == "count" and covers == "these-probes":
        mine, base = _share(ours, blocks), _share(theirs, blocks)
        our, their = (data.counts(side, measure.metric.name) for side in (who, control))
        span = intervals.difference(_clustered(our, blocks), _clustered(their, blocks), mine, base)
        return _Estimated(
            n, (mine - base) * scale, span.scaled(scale), "newcombe (clustered wilson)"
        )
    gains = [_share(ours, unit) - _share(theirs, unit) for unit in units]
    gained = math.fsum(gain for gain in gains if gain > 0)
    lost = -math.fsum(gain for gain in gains if gain < 0)
    span = intervals.paired_difference(gained, lost, n).scaled(scale)
    return _Estimated(n, _mean(gains) * scale, span, "tango (paired)")


def _gap(
    data: _Data,
    who: _SubjectInCell,
    control: _SubjectInCell,
    measure: _Measure,
    basis: str,
    covers: Covers,
) -> _Estimated:
    """The difference between ``who`` and ``control`` on ``basis``: ``who`` minus the
    control, in percent of the control, in percentage points or in the metric's unit."""
    scale = 100.0 if basis in ("relative", "points") else 1.0
    if measure.rate:
        if basis == "relative":
            return _Estimated(
                0, problem="a rate is compared in percentage points or as a share, not in percent"
            )
        return _rate_gap(data, who, control, measure, scale, covers)

    name, statistic = measure.metric.name, measure.statistic
    ours, theirs = data.sample(who, name, statistic), data.sample(control, name, statistic)
    blocks = sorted(ours.keys() & theirs.keys())
    units = _units(blocks, covers)
    n = len(units)
    if measure.estimator in ("min", "max"):
        return _Estimated(n, problem=_UNDECIDABLE)
    needed = MEDIAN_MIN if measure.estimator == "median" else MIN_BLOCKS
    if n < needed:
        return _Estimated(n, problem=_too_few(n, needed, _named(covers, "usable blocks")))

    if basis != "relative":
        differences = {block: (ours[block] - theirs[block]) * scale for block in blocks}
        return _numbers(_combined(differences, units, measure), measure, covers)
    if measure.estimator == "median":
        if any(theirs[block] == 0 for block in blocks):
            return _Estimated(n, problem="the control read 0 in a block, so there is no "
                              "relative difference there")  # fmt: skip
        relative = {b: (ours[b] - theirs[b]) / abs(theirs[b]) * 100 for b in blocks}
        return _numbers(_combined(relative, units, measure), measure, covers)

    mine, base = _combined(ours, units, measure), _combined(theirs, units, measure)
    control_mean = _mean(base)
    if control_mean == 0:
        return _Estimated(n, problem="the control's estimate is 0, so there is no relative "
                          "difference")  # fmt: skip
    value = (_mean(mine) - control_mean) / abs(control_mean) * 100
    if min(mine) == max(mine) and min(base) == max(base):
        return _Estimated(n, value, problem=_FLAT)
    # The relative difference is (R - 1), turned when the control's mean is negative.
    span = intervals.ratio(mine, base).scaled(100.0, -100.0)
    return _Estimated(n, value, span if control_mean > 0 else span.negated(), "fieller")


# --- deciding ----------------------------------------------------------------------------


def _ends(found: _Estimated) -> Interval | None:
    """The interval at :data:`CONFIDENCE`, where there is one."""
    if found.span is None:
        return None
    low, high = found.span(_ALPHA)
    return Interval(low=low, high=high)


def _other_claim(covers: Covers) -> Covers:
    """The claim a design that makes ``covers`` does not."""
    return "probes-like-these" if covers == "these-probes" else "these-probes"


def _both(
    data: _Data,
    sides: Sequence[_SubjectInCell],
    measure: _Measure,
    of: Callable[[Covers], _Estimated],
) -> tuple[_Estimated, Interval | None]:
    """What ``of`` finds for the claim the design makes, unless too little of it was read, and the
    interval of the one it does not."""
    claimed = data.design.covers
    found = _unless_lost(data, sides, measure, of(claimed))
    if found.span is None:
        return found, None
    return found, _ends(of(_other_claim(claimed)))


def _unless_lost(
    data: _Data, sides: Sequence[_SubjectInCell], measure: _Measure, found: _Estimated
) -> _Estimated:
    """``found``, without its interval when too much of what it rests on was lost."""
    if found.problem not in ("", _FLAT):
        return found  # it has no interval, and says why
    each = [data.unread(side, measure) for side in sides]
    planned = set.intersection(*(blocks for blocks, _ in each))
    read = len(planned.difference(*(gone for _, gone in each)))
    whole = len(planned) + data.left_out
    lost: list[set[Block]] = []
    told: list[str] = []
    for side, (_, gone) in zip(sides, each, strict=True):
        failed = gone & data.failed(side)
        lost.append((gone & planned) - failed)
        turn = " (A/A turn)" if side.role == CALIBRATION else ""
        crashes = f" and {len(failed)} it failed" if failed else ""
        told.append(f"{side.subject}{turn} {len(lost[-1])}{crashes}")
    said = f"{read} of {whole} blocks (lost by the harness or a sensor: {', '.join(told)})"
    if read < MIN_READ * whole:
        return replace(found, span=None, problem=f"too little was read: {said}")
    if len(lost) == 2:
        one, other = len(lost[0] - lost[1]), len(lost[1] - lost[0])
        if 2 * intervals.sign_cdf(min(one, other), one + other) < LOPSIDED:
            return replace(found, span=None, problem=f"one side lost more than chance: read {said}")
    return found


_JUDGED = "judged by a model: it never decides"


@dataclass(frozen=True, eq=False)
class Pending:
    """A decision before the family is settled: what it would be, and the smallest level at
    which it would be made. ``level`` is None only for a decision outside the family (judged
    by a model), and ``math.inf`` when no level makes it or it could not be computed."""

    decision: Decision
    candidate: Outcome = "inconclusive"
    level: float | None = None


def _void(item: Pending, reason: str) -> Pending:
    """``item`` undecided for ``reason``. It stays in the family, and unlocks nothing there."""
    if item.level is None:
        return item
    decision = item.decision.model_copy(update={"reason": reason})
    return Pending(decision, level=math.inf)


def settle_family(pending: Sequence[Pending]) -> dict[Pending, Decision]:
    """Each decision as the family allows it. ``holds`` is read at the full level (the
    verdict needs every decision to hold); ``fails`` by Holm's step-down procedure over the
    whole family (the verdict needs only one to fail): in order of level, the decision at
    step ``i`` of ``m`` is allowed ``alpha / (m - i + 1)``, and once one is not decided none
    after it is."""
    family = [item for item in pending if item.level is not None]
    size = len(family)
    settled = {item: item.decision for item in pending}

    def fails_level(item: Pending) -> float:
        return item.level if item.candidate == "fails" and item.level is not None else math.inf

    #: For each decision whose candidate is ``fails``: its Holm level, and whether the
    #: step-down reached it before stopping.
    holm: dict[Pending, tuple[float, bool]] = {}
    going = True
    for index, item in enumerate(sorted(family, key=fails_level)):
        step = _ALPHA / (size - index)
        going = going and fails_level(item) <= step
        holm[item] = (step, going)

    for item in family:
        level = item.level if item.level is not None else math.inf
        if item.candidate == "fails":
            permitted, decided = holm[item]
        else:
            permitted, decided = _ALPHA, level <= _ALPHA
        reason = item.decision.reason
        if not decided and item.candidate != "inconclusive":
            why = (
                "the interval crosses the boundary"
                if level > _ALPHA
                else f"not decided once corrected with {size - 1} other decision(s)"
            )
            reason = f"{reason}; {why}" if reason else why
        settled[item] = item.decision.model_copy(
            update={
                "decided_at": level if math.isfinite(level) else None,
                "allowed": permitted,
                "outcome": item.candidate if decided else "inconclusive",
                "reason": reason,
            }
        )
    return settled


def _nearer(holds: float, fails: float) -> tuple[Outcome, float]:
    """Which of holds and fails the interval is nearer deciding, and at what level."""
    return ("holds", holds) if holds <= fails else ("fails", fails)


def _threshold_levels(threshold: Threshold, span: Span) -> tuple[float, float]:
    """(holds, fails): the levels at which an interval lies wholly on the right side of the
    threshold, and wholly on the wrong side."""
    bound = threshold.value
    if threshold.op in (">", ">="):
        return span.above(bound), span.below(bound)
    return span.below(bound), span.above(bound)


def _against_threshold(
    data: _Data, who: _SubjectInCell, measure: _Measure, threshold: Threshold
) -> Pending:
    metric = measure.metric
    own, other = _both(data, [who], measure, lambda covers: _own(data, who, measure, covers))
    decision = Decision(
        part=measure.part,
        metric=metric.name,
        statistic=measure.statistic,
        estimator=measure.estimator,
        form="threshold",
        claim=threshold.text(),
        unit=metric.unit,
        better=metric.direction,
        method=own.method,
        difference=own.value,
        interval=_ends(own),
        other=other,
        n=own.n,
    )
    if metric.judged:
        return Pending(decision.model_copy(update={"reason": _JUDGED}))
    if own.span is None:
        reason = own.problem or _too_few(own.n, MIN_BLOCKS)
        return Pending(decision.model_copy(update={"reason": reason}), level=math.inf)
    return Pending(decision, *_nearer(*_threshold_levels(threshold, own.span)))


def _claim(form: Form, control: str, margin: Margin | None) -> str:
    within = margin.text() if margin else "0"
    match form:
        case "superiority":
            return f"better than {control}"
        case "non-inferiority":
            return f"at most {within} worse than {control}"
        case "equivalence":
            return f"within {within} of {control}"
    return form


def _comparison_levels(form: Form, limit: float, gain: Span) -> tuple[float, float]:
    """(holds, fails) for the interval of the gain, read against zero or the margin."""
    match form:
        case "superiority":
            return gain.above(0.0), gain.below(0.0)
        case "non-inferiority":
            return gain.above(-limit), gain.below(-limit)
    return (
        max(gain.above(-limit), gain.below(limit)),
        min(gain.below(-limit), gain.above(limit)),
    )


def _control(data: _Data, cell: str, role: str = CONTROL) -> _SubjectInCell:
    return _SubjectInCell(subject=data.design.control or "", role=role, cell=cell)


def _against_control(
    data: _Data,
    who: _SubjectInCell,
    measure: _Measure,
    *,
    form: Form,
    margin: Margin | None,
) -> Pending:
    """The decision. A trial the control failed counts against it, so a claim of no worse that
    would hold is read again without those blocks, and holds only if both readings do: the weaker
    is the one reported. One that would not is left alone: what the control failed can hide a loss
    and make none."""
    counted = _compared(data, who, measure, form=form, margin=margin)
    down = data.failed(_control(data, who.cell)) if measure.metric.name in data.failed_reads else ()
    held = counted.candidate == "holds" and counted.level is not None and counted.level <= _ALPHA
    if form == "superiority" or not down or not held:
        return counted
    left_out = _compared(data, who, measure, form=form, margin=margin, without=down)
    if left_out.candidate == "fails":
        reason = f"it holds only by counting the {len(down)} block(s) in which the control failed"
        return Pending(counted.decision.model_copy(update={"reason": reason}), level=math.inf)
    return max(counted, left_out, key=lambda read: math.inf if read.level is None else read.level)


def _compared(
    data: _Data,
    who: _SubjectInCell,
    measure: _Measure,
    *,
    form: Form,
    margin: Margin | None,
    without: Collection[Block] = (),
) -> Pending:
    """The decision, read ``without`` some blocks."""
    metric = measure.metric
    basis = _basis(measure, margin)
    decision = Decision(
        part=measure.part,
        metric=metric.name,
        statistic=measure.statistic,
        estimator=measure.estimator,
        form=form,
        claim=_claim(form, data.design.control or "", margin),
        unit=_UNITS.get(basis, metric.unit),
        better=metric.direction,
        reason=f"read without the {len(without)} block(s) in which the control failed"
        if without
        else "",
    )
    read = data.without(without) if without else data

    def undecided(reason: str, **update: object) -> Pending:
        said = "; ".join(filter(None, (decision.reason, reason)))
        return Pending(decision.model_copy(update={"reason": said, **update}), level=math.inf)

    if metric.judged:
        return Pending(decision.model_copy(update={"reason": _JUDGED}))
    if metric.direction not in ("higher", "lower"):
        return undecided("the metric has no better direction")
    if form != "superiority" and margin is None:
        return undecided(f"{form} needs a margin and the design has none")

    control = _control(data, who.cell)
    gap, other = _both(
        read,
        [who, control],
        measure,
        lambda covers: _gap(read, who, control, measure, basis, covers),
    )
    measured: dict[str, object] = {
        "n": gap.n,
        "difference": gap.value,
        "method": gap.method,
        "interval": _ends(gap),
        "other": other,
    }
    if gap.span is None:
        return undecided(gap.problem, **measured)
    gain = gap.span if metric.direction == "higher" else gap.span.negated()
    limit = margin.value if margin is not None else 0.0
    candidate, level = _nearer(*_comparison_levels(form, limit, gain))
    return Pending(decision.model_copy(update=measured), candidate, level)


def _combine_outcomes(
    outcomes: Sequence[Outcome], *, against: Outcome = "fails", for_: Outcome = "holds"
) -> Outcome:
    """``against`` when any outcome is, ``for_`` when every one is, inconclusive otherwise."""
    if against in outcomes:
        return against
    if outcomes and all(outcome == for_ for outcome in outcomes):
        return for_
    return "inconclusive"


# --- the calibration check ---------------------------------------------------------------


@dataclass(frozen=True)
class _Checked:
    """What the A/A check is asked about: one measure, in one cell, on one basis."""

    cell: str
    measure: _Measure
    basis: str


def _check(data: _Data, asked: _Checked, level: float) -> CalibrationCheck:
    measure = asked.measure
    again, first = _control(data, asked.cell, CALIBRATION), _control(data, asked.cell)
    gap = _unless_lost(
        data,
        [again, first],
        measure,
        _gap(data, again, first, measure, asked.basis, "these-probes"),
    )
    check = CalibrationCheck(
        cell=data.cells[asked.cell],
        metric=measure.metric.name,
        statistic=measure.statistic,
        estimator=measure.estimator,
        unit=_UNITS.get(asked.basis, measure.metric.unit),
        n=gap.n,
        difference=gap.value,
        confidence=1 - level,
    )
    if gap.span is None and gap.problem == _FLAT and gap.value is not None:
        # Both samples read alike in every block: the control held still, or moved by the
        # same amount every time. Either is plain without an interval.
        if gap.value == 0:
            return check.model_copy(update={"stable": True})
        return check.model_copy(
            update={
                "stable": False,
                "reason": "the control differs from its own second sample by the same amount "
                "in every block",
            }
        )
    if gap.span is None:
        return check.model_copy(update={"reason": f"the check could not be made: {gap.problem}"})
    low, high = gap.span(level)
    stable = min(gap.span.above(0.0), gap.span.below(0.0)) > level
    reason = "" if stable else "the control differs from its own second sample"
    return check.model_copy(
        update={"interval": Interval(low=low, high=high), "stable": stable, "reason": reason}
    )


def _calibration(data: _Data, asked: Sequence[_Checked]) -> tuple[CalibrationCheck, ...]:
    """Every check the comparisons ask for, once each, at :data:`CHECK_LEVEL` shared out
    over them."""
    unique: dict[tuple[str, str, str, str, str], _Checked] = {}
    for item in asked:
        key = (
            item.cell,
            item.measure.metric.name,
            item.measure.statistic,
            item.measure.estimator,
            item.basis,
        )
        unique.setdefault(key, item)
    level = CHECK_LEVEL / max(1, len(unique))
    return tuple(_check(data, item, level) for item in unique.values())


def _unsettled(checks: Sequence[CalibrationCheck]) -> str:
    """Why the calibration makes the run inconclusive; empty when every check passed."""
    for check in checks:
        if check.stable is not True:
            where = cell_key(check.cell)
            consequence = (
                "the environment did not hold still enough to read a difference in"
                if check.stable is False
                else "nothing shows the environment held still enough to read a difference in"
            )
            return (
                f"calibration: on {check.metric} {check.statistic} in cell {where}, "
                f"{check.reason}; {consequence}"
            )
    return ""


# --- the analyses ------------------------------------------------------------------------


def analysis_unsupported(analysis: AnalysisRef) -> str | None:
    """Why this ix cannot carry out ``analysis``, in words; None when it can."""
    if analysis.id not in ANALYSES:
        return f"this ix has no analysis {analysis.id}"
    if analysis.params:
        return f"analysis {analysis.id} takes no parameters, and the genre gives " + ", ".join(
            sorted(analysis.params)
        )
    return None


def _estimates(data: _Data) -> tuple[Estimate, ...]:
    """An estimate of every metric the experiment names, for every subject in every cell."""
    design = data.design
    measures: dict[tuple[str, str, str], _Measure] = {}
    decided: list[MetricRef | Guardrail] = [*([design.primary] if design.primary else [])]
    for ref in [*decided, *design.guardrails]:
        metric = design.metric(ref.metric)
        if metric is not None:
            measured = _measure("primary", ref, metric)
            measures.setdefault((metric.name, measured.statistic, measured.estimator), measured)
    for metric in design.metrics:
        if not any(name == metric.name for name, _, _ in measures):
            defaults = (STATISTICS[metric.shape][0], default_estimator(metric.shape))
            measures[(metric.name, *defaults)] = _Measure("primary", metric, *defaults)
    found = []
    for cell in data.cells:
        for subject, role in turns(design):
            who = _SubjectInCell(subject=subject, role=role, cell=cell)
            for measure in measures.values():
                own = _own(data, who, measure, design.covers)
                other = _own(data, who, measure, _other_claim(design.covers))
                found.append(
                    Estimate(
                        subject=subject,
                        role=role,
                        cell=data.cells[cell],
                        metric=measure.metric.name,
                        statistic=measure.statistic,
                        estimator=measure.estimator,
                        unit=measure.metric.unit,
                        n=own.n,
                        value=own.value,
                        interval=_ends(own),
                        other=_ends(other),
                    )
                )
    return tuple(found)


def _compares(design: Design) -> bool:
    return design.analysis.id == "ix.v1.analysis.compare" and design.control is not None


def _form(comparison: str | None) -> Literal["superiority", "non-inferiority", "equivalence"]:
    match comparison or "superiority":
        case "superiority" | "non-inferiority" | "equivalence" as form:
            return form
    raise ConfigError(
        f"this analysis makes no comparison named {comparison!r}",
        fix="it makes: superiority, non-inferiority, equivalence",
    )


def _decided(data: _Data) -> list[_SubjectInCell]:
    """Each subject a finding is about, in each cell: every subject but the control when the
    analysis compares."""
    design = data.design
    return [
        _SubjectInCell(subject=assigned.subject, role=assigned.role, cell=cell)
        for cell in data.cells
        for assigned in design.roles
        if not (_compares(design) and assigned.role == CONTROL)
    ]


@dataclass
class _Asked:
    """What the decisions ask beyond themselves: the calibration checks."""

    checks: list[_Checked] = field(default_factory=list)


def _decisions(
    data: _Data, who: _SubjectInCell, primary: _Measure, asked: _Asked
) -> tuple[Pending, ...]:
    """Every decision a subject's finding in one cell depends on, before the family is
    settled."""
    design = data.design
    found: list[Pending] = []

    def compare(measure: _Measure, form: Form, margin: Margin | None) -> None:
        if design.calibration == "aa":
            asked.checks.append(_Checked(who.cell, measure, _basis(measure, margin)))
        found.append(_against_control(data, who, measure, form=form, margin=margin))

    if _compares(design):
        compare(primary, _form(design.comparison), design.margin)
    elif design.threshold is not None:
        found.append(_against_threshold(data, who, primary, design.threshold))
    for guardrail in design.guardrails:
        metric = design.metric(guardrail.metric)
        if metric is None:
            continue
        measure = _measure("guardrail", guardrail, metric)
        if guardrail.threshold is not None:
            found.append(_against_threshold(data, who, measure, guardrail.threshold))
        elif _compares(design):
            compare(measure, "non-inferiority", guardrail.margin)
    return tuple(found)


def _forced(data: _Data, who: _SubjectInCell) -> tuple[Outcome | None, str]:
    """The outcome failures force whatever the decisions say, None where they are counted in the
    rates instead, and how many there were."""
    design = data.design
    said: list[str] = []
    if _compares(design) and design.control is not None:
        roles = (CONTROL, CALIBRATION) if design.calibration == "aa" else (CONTROL,)
        failed = carried = 0
        for role in roles:
            failed_here, carried_here = data.subject_failures(_control(data, who.cell, role))
            failed, carried = failed + failed_here, carried + carried_here
        if failed:
            said.append(f"the control failed {failed} of {carried} trial(s)")
            if not data.failed_reads:
                return "inconclusive", said[0]
    failed, carried = data.subject_failures(who)
    if failed:
        said.append(f"the subject failed {failed} of {carried} trial(s)")
        if not data.failed_reads:
            return "fails", said[0]
    return None, " and ".join(said) + ", each counted as a failure" if said else ""


@dataclass(frozen=True)
class _Observed:
    """One subject's trials in one cell, as a check reads them: how many read true, how
    many read false, how many the subject failed, and why each other one could not be
    read."""

    held: int
    false: int
    failed: int
    unread: tuple[str, ...]

    @property
    def read(self) -> int:
        """The trials that showed something: true, false, or a subject that failed."""
        return self.held + self.false + self.failed

    @property
    def planned(self) -> int:
        return self.read + len(self.unread)


def _observed(data: _Data, who: _SubjectInCell, metric: str) -> _Observed:
    """What ``who``'s planned trials showed of the boolean ``metric``."""
    held = false = failed = 0
    unread: list[str] = []
    for trial in data.trials.values():
        if not data._belongs(trial, who):
            continue
        interaction = data.interactions.get(trial.seq)
        reading = data.readings.get((trial.seq, metric))
        if interaction is None:
            unread.append("a trial was not carried out")
        elif interaction.failure is not None and interaction.failure.owner == "subject":
            failed += 1
        elif interaction.failure is not None:
            unread.append(f"the harness failed a trial ({interaction.failure.reason})")
        elif reading is None or reading.failure is not None or reading.value is None:
            why = reading.failure.reason if reading and reading.failure else "no reading"
            unread.append(f"{metric} could not be read ({why})")
        elif reading.value:
            held += 1
        else:
            false += 1
    return _Observed(held=held, false=false, failed=failed, unread=tuple(unread))


def _verdict(seen: _Observed) -> tuple[Outcome, str]:
    """A check's outcome for one subject in one cell, and why."""
    if seen.false or seen.failed:
        said = [f"false on {seen.false} of {seen.read} read"] if seen.false else []
        said += [f"the subject failed {seen.failed} of {seen.read}"] if seen.failed else []
        return "fails", "; ".join(said)
    if seen.unread or not seen.read:
        return "inconclusive", "; ".join(dict.fromkeys(seen.unread)) or "no trial was planned"
    return "holds", f"true on every one of {seen.held} read"


def _observations(data: _Data, base: Analysis, primary: _Measure) -> Analysis:
    """The analysis of a check: see the module docstring."""
    findings: list[Finding] = []
    notes: list[str] = []
    planned = 0
    for who in _decided(data):
        seen = _observed(data, who, primary.metric.name)
        planned = max(planned, seen.planned)
        outcome, reason = _verdict(seen)
        decision = Decision(
            part="primary",
            metric=primary.metric.name,
            statistic=primary.statistic,
            estimator=primary.estimator,
            form="predicate",
            claim="true on every trial",
            better=primary.metric.direction,
            method="observation",
            n=seen.read,
            outcome=outcome,
        )
        findings.append(
            Finding(
                subject=who.subject,
                cell=data.cells[who.cell],
                outcome=outcome,
                reason=reason,
                decisions=(decision,),
            )
        )
        if seen.read:
            low, high = intervals.wilson(seen.held, seen.read)(_ALPHA)
            where = f" in {who.cell}" if data.cells[who.cell] else ""
            notes.append(
                f"{who.subject}{where}: true on {seen.held} of {seen.read}. Were its result to "
                "vary from run to run, that would leave the share of runs it holds in anywhere "
                f"in [{low:.2f}, {high:.2f}] ({CONFIDENCE:.0%} Wilson)."
            )
    if not findings:
        return base.model_copy(
            update={
                "method": check_method(0),
                "outcome": "inconclusive",
                "reason": "no trial was carried out, so nothing was observed",
            }
        )
    return base.model_copy(
        update={
            "method": check_method(planned),
            "outcome": _combine_outcomes([finding.outcome for finding in findings]),
            "findings": tuple(findings),
            "notes": tuple(notes),
        }
    )


#: What is said of an input that broke the property while searching, and not when run again.
_ONCE: Final = "a counterexample did not fail again when run alone"


def _unread(reading: Reading) -> str:
    """Why a campaign's reading decides nothing: what it found did not fail again (its detail's
    ``unrepeated``), or it could not be read."""
    once, failure = reading.detail.get("unrepeated"), reading.failure
    if once is not None:
        found = Counterexample.model_validate(once)
        return f"{_ONCE} ({found.failure} on {found.input}; seed {reading.detail.get('seed')})"
    why = "no reading" if failure is None else failure.message or failure.reason
    return f"{reading.metric} could not be read ({why})"


#: The reason of a subject whose program was up, and ended while a probe was applied to it. One
#: that ended before it was up was never searched, and has another.
DIED: Final = "died"


def _searched(data: _Data, who: _SubjectInCell, metric: str, probe: str) -> Searched:
    """What the campaigns of ``probe`` on ``who`` showed. A campaign its sensor read false
    counts only with the counterexample that failed again (its reading's detail). A program that
    ended in two campaigns or more is broken by the search, whichever input did it: each campaign
    started it afresh. Once is not enough, as for any failure that did not repeat."""
    clean = planned = 0
    exits: list[str] = []
    found: list[Counterexample] = []
    unread: list[str] = []
    for trial in data.trials.values():
        if trial.probe != probe or not data._belongs(trial, who):
            continue
        planned += 1
        interaction = data.interactions.get(trial.seq)
        reading = data.readings.get((trial.seq, metric))
        if interaction is None:
            unread.append("a campaign was not carried out")
        elif (failure := interaction.failure) is not None:
            if (failure.owner, failure.reason) == ("subject", DIED):
                exits.append(failure.message)
            unread.append(
                f"the {failure.owner} failed a campaign ({failure.message or failure.reason})"
            )
        elif reading is None or reading.value is None:
            unread.append(_unread(reading) if reading else f"{metric} has no reading")
        elif reading.value:
            clean += 1
        elif (shown := reading.detail.get("counterexample")) is not None:
            found.append(Counterexample.model_validate(shown))
        else:
            unread.append(f"{metric} read false, and nothing shows it fails again when run again")
    seen = Searched(
        probe=probe, outcome="inconclusive", campaigns=planned, clean=clean, found=len(found)
    )
    if found:
        return seen.model_copy(
            update={
                "outcome": "falsified",
                "reason": f"{len(found)} of {_campaigns(planned)} found a counterexample that "
                "failed again",
                "counterexample": min(found, key=lambda one: len(one.input)),
            }
        )
    if len(exits) > 1:
        return seen.model_copy(
            update={
                "outcome": "falsified",
                "reason": f"the program under test ended in {len(exits)} of "
                f"{_campaigns(planned)}: {exits[0]}",
            }
        )
    if unread:
        why = "; ".join(dict.fromkeys(unread))
        if _ONCE in why:
            why += ". It may fail only sometimes, or need what earlier inputs left behind"
        return seen.model_copy(
            update={"reason": f"{len(unread)} of {_campaigns(planned)} showed nothing: {why}"}
        )
    shared = data.design.shared
    return seen.model_copy(
        update={
            "outcome": "not falsified",
            "reason": f"{_campaigns(clean)} found no counterexample"
            + (
                f"; no limit is given, since campaigns that share {' and '.join(shared)} are not "
                "independent"
                if shared
                else ""
            ),
            "limit": None if shared else intervals.clean_limit(clean),
        }
    )


def _falsification(data: _Data, base: Analysis, primary: _Measure) -> Analysis:
    """The analysis of searches: see the module docstring."""
    metric = primary.metric.name
    findings: list[Finding] = []
    for who in _decided(data):
        probes = dict.fromkeys(t.probe for t in data.trials.values() if data._belongs(t, who))
        searches = tuple(_searched(data, who, metric, probe) for probe in probes)
        outcome = _combine_outcomes(
            [one.outcome for one in searches], against="falsified", for_="not falsified"
        )
        findings.append(
            Finding(
                subject=who.subject,
                cell=data.cells[who.cell],
                outcome=outcome,
                searches=searches,
            )
        )
    said = [note for r in data.readings.values() for note in r.detail.get("notes") or ()]
    return base.model_copy(
        update={
            "method": FALSIFY_METHOD,
            "outcome": _combine_outcomes(
                [finding.outcome for finding in findings],
                against="falsified",
                for_="not falsified",
            ),
            "reason": "" if findings else "no campaign was carried out, so nothing was searched",
            "findings": tuple(findings),
            # A rate of the primary over every probe's campaigns would pool them.
            "estimates": tuple(e for e in base.estimates if e.metric != metric),
            "notes": tuple(dict.fromkeys(str(note) for note in said)),
        }
    )


def analyze(
    design: Design,
    trials: Sequence[Trial],
    interactions: Sequence[Interaction],
    readings: Sequence[Reading],
) -> Analysis:
    """What the readings say about the decision ``design`` declares.

    Pure and repeatable: the same design and tables give the same analysis. Raises
    :class:`ConfigError` when the design names an analysis this ix cannot carry out.
    """
    unsupported = analysis_unsupported(design.analysis)
    if unsupported is not None:
        raise ConfigError(
            unsupported,
            fix="read the run with an ix that has it; this one has " + ", ".join(sorted(ANALYSES)),
        )
    data = _Data(design, trials, interactions, readings)
    base = Analysis(
        id=design.analysis.id, estimates=_estimates(data), failures=data.failure_counts()
    )
    if design.verdict_form == "none" or design.primary is None:
        return base
    metric = design.metric(design.primary.metric)
    if metric is None:
        return base.model_copy(
            update={"notes": (f"no sensor provides the primary {design.primary.metric}",)}
        )

    primary = _measure("primary", design.primary, metric)
    if design.analysis.id == FALSIFY:
        return _falsification(data, base, primary)
    if observes(design.analysis):
        return _observations(data, base, primary)
    asked = _Asked()
    drafts = []
    for who in _decided(data):
        pending, forced = _decisions(data, who, primary, asked), _forced(data, who)
        if forced[0] == "inconclusive":
            pending = tuple(_void(item, forced[1]) for item in pending)
        drafts.append((who, pending, forced))
    settled = settle_family([item for _, pending, _ in drafts for item in pending])
    findings: list[Finding] = []
    for who, pending, forced in drafts:
        decisions = tuple(settled[item] for item in pending)
        outcome, reason = forced
        findings.append(
            Finding(
                subject=who.subject,
                cell=data.cells[who.cell],
                outcome=outcome or _combine_outcomes([d.outcome for d in decisions]),
                reason=reason,
                decisions=decisions,
            )
        )
    checks = _calibration(data, asked.checks)
    unsettled = _unsettled(checks)
    if not findings:
        unsettled = "no trial was carried out, so nothing was measured"
    return base.model_copy(
        update={
            "family": sum(1 for item in settled if item.level is not None),
            "outcome": "inconclusive"
            if unsettled
            else _combine_outcomes([finding.outcome for finding in findings]),
            "reason": unsettled,
            "findings": tuple(findings),
            "calibration": checks,
        }
    )


# --- the spread an earlier run shows -----------------------------------------------------


class Spread(Record):
    """How much the primary's per-block numbers varied in a run: what a plan needs to say
    how small an effect a run of a given size can detect."""

    run: str = ""
    metric: str
    statistic: str
    #: ``%`` of the control, ``pp`` or the metric's unit.
    unit: str
    #: The standard deviation of the per-block differences from the control (of the
    #: per-trial numbers, for one subject); the largest over variants and cells.
    sd: float
    #: The blocks it was measured over (probes, for a claim about probes like these).
    n: int


def spread(
    design: Design,
    trials: Sequence[Trial],
    interactions: Sequence[Interaction],
    readings: Sequence[Reading],
    *,
    run: str = "",
) -> Spread | None:
    """The spread of the primary in a run under ``design``; None when the run has too few
    usable trials of it, or every one read the same number (a spread of 0 says nothing of
    how much the primary varies). A count's per-trial number is its rate."""
    if design.primary is None:
        return None
    metric = design.metric(design.primary.metric)
    if metric is None:
        return None
    measure = _measure("primary", design.primary, metric)
    statistic = "rate" if metric.shape == "count" else measure.statistic
    data = _Data(design, trials, interactions, readings)
    basis = _basis(measure, design.margin)
    found: list[tuple[float, int]] = []
    for who in _decided(data):
        mine = data.sample(who, metric.name, statistic)
        if _compares(design):
            theirs = data.sample(_control(data, who.cell), metric.name, statistic)
            blocks = sorted(mine.keys() & theirs.keys())
            if not blocks:
                continue
            control_mean = _mean([theirs[block] for block in blocks])
            if basis == "relative" and control_mean == 0:
                continue
            divisor = abs(control_mean) / 100 if basis == "relative" else 1.0
            scale = 100.0 if basis == "points" else 1.0
            mine = {b: (mine[b] - theirs[b]) * scale / divisor for b in blocks}
        values = [_mean([mine[b] for b in unit]) for unit in _units(mine, design.covers)]
        if len(values) < 2:
            continue
        sd = intervals.sd(values)
        if measure.rate and design.covers != "these-probes":
            # A probe's share is read as if it were one trial, which spreads this much.
            whole = 100.0 if _compares(design) and basis == "points" else 1.0
            sd = math.sqrt(max(0.0, _mean([abs(v) for v in values]) * whole - _mean(values) ** 2))
        found.append((sd, len(values)))
    if not found:
        return None
    sd, n = max(found)
    if sd == 0:
        return None
    unit = _UNITS.get(basis, metric.unit) if _compares(design) else metric.unit
    return Spread(run=run, metric=metric.name, statistic=statistic, unit=unit, sd=sd, n=n)
