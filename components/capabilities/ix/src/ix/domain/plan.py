"""The plan: what a run of an experiment would do, and the decision it would inform, computed
without running anything.

A plan is a pure function of the experiment, its design, its probe set and the types it
names. It states the decision first (the question, the hypothesis rendered from the genre,
the guardrails, the form of the verdict), then what a run takes: the trials with their
arithmetic and the estimated duration. What the run needs of this host, and whether each
need holds here, is added by the caller that can ask the adapters (``requirements``): it
depends on the host, not the experiment, so it is in no digest.

**The digest.** ``digest`` identifies what a run would do. It is over the experiment's
operative digest, the design in the form a registration freezes
(:func:`~ix.domain.registration.design_form`, ``ix.v2.registered-design``), the probe set,
the trial count and the list of trials in the order a run carries them out
(``schedule_digest``). It is stable against a comment, key order, a value the file's own
schema defaults written out, a reworded question, note or description, a field a later ix
adds to the plan document, and a rename inside the design's records. It changes when a
value a run would use changes, including one the genre supplied or a type defaults.
"""

from __future__ import annotations

import math
from collections import Counter
from typing import TYPE_CHECKING, Literal

from gnx.problems import Problem
from pydantic import Field, computed_field

from ix.domain import intervals, run, schema
from ix.domain.analysis import CONFIDENCE, FALSIFY, Spread, limit_text, observes
from ix.domain.design import (
    ENVIRONMENT,
    RoleAssignment,
    SelectedSensor,
    SourcedValue,
    in_use,
    metric_text,
    trial_entries,
)
from ix.domain.experiment import Covers, Level, cells
from ix.domain.genre import Calibration, Order, VerdictForm
from ix.domain.registration import design_form
from ix.domain.schema import Record
from ix.domain.types import ProbeSpec

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from ix.domain.design import Design, Entry
    from ix.domain.experiment import Experiment, ProbeSet
    from ix.domain.genre import Genre
    from ix.domain.ports import Requirement
    from ix.domain.run import Trial
    from ix.domain.types import Types

#: The share of runs in which a true effect of the detectable size is shown.
POWER = 0.8

_ALPHA = round(1 - CONFIDENCE, 12)

VERDICTS: dict[str, str] = {
    "three-way": "holds / fails / inconclusive",
    "falsify": "falsified / not falsified / inconclusive",
    "none": "none: estimates only",
}


class OrderPlan(Record):
    """How a run orders its trials, and how many it carries out at once. The seed fixes the
    order it produces; trials start in that order, and at a width above one they finish in
    whatever order they finish in."""

    scheme: Order
    seed: int
    description: str
    trials_in_flight: int = 1


class Required(Record):
    """Something a run needs of this host, whether it holds here, and the entries that need
    it: what an adapter's preflight said, the same need from several entries said once."""

    need: str
    holds: bool
    #: What was found, when it does not hold.
    why: str = ""
    #: How to make it hold, when it does not.
    fix: str = ""
    #: The entries that need it: ``subjects.buffered``, ``probes.0``, ``sensors.1``,
    #: ``environment``.
    needed_by: tuple[str, ...]

    def text(self) -> str:
        """The need in one line, with why it does not hold and its fix when it does not."""
        said = f"{', '.join(self.needed_by)}: {self.need}"
        if self.holds:
            return said
        return said + "".join(f"; {part}" for part in (self.why, self.fix) if part)


class PlannedProbes(Record):
    count: int
    digest: str
    ids: tuple[str, ...]


class Trials(Record):
    """The trial count, with the arithmetic that gives it."""

    subjects: int
    cells: int
    probes: int
    repeats: int
    #: Trials of the subjects: subjects x cells x probes x repeats.
    measured: int
    #: Trials of the A/A pass: the control once more, in every cell, probe and repeat.
    calibration: int
    total: int

    def text(self) -> str:
        def n(count: int, noun: str) -> str:
            return f"{count} {noun}{'' if count == 1 else 's'}"

        parts = (
            f"{n(self.subjects, 'subject')} x {n(self.cells, 'cell')} x "
            f"{n(self.probes, 'probe')} x {n(self.repeats, 'repeat')} = {self.measured}"
        )
        if self.calibration:
            parts += f", + {self.calibration} A/A = {self.total}"
        return parts


class Duration(Record):
    """How long the probes alone would take, when every probe declares its duration."""

    seconds: float | None
    basis: str

    def text(self) -> str:
        if self.seconds is None:
            return f"not estimated ({self.basis})"
        minutes = round(self.seconds / 60)
        human = (
            f"{self.seconds:g}s"
            if self.seconds < 90
            else f"{minutes}m"
            if minutes < 90
            else f"{minutes // 60}h {minutes % 60:02d}m"
        )
        return f"about {human} ({self.basis})"


class ModelCallCount(Record):
    """The model calls one entry starts over a run, as its adapter counts them."""

    #: Where the entry is written: ``subjects.agent``, ``sensors.1``, ``environment``.
    entry: str
    #: The most it starts in one trial; for the environment, in bringing it up.
    per_trial: int
    #: The trials it takes part in; 1 for the environment, brought up once.
    trials: int
    #: What it starts over the run: its count in each trial's cell, over its trials.
    total: int


class Work(Record):
    """What a run asks of model providers, as work and never as a price: at most
    ``model_calls`` agent sessions, model calls and judges' agent runs, each counted once
    however many model requests it makes, as each entry's adapter says
    (:class:`~ix.domain.ports.ModelCalls`). Every trial in the plan is counted, a trial a run
    leaves unread too, so the count is a bound. ``uncounted`` names each entry whose adapter
    may call a model and does not say how many, or could not count: the bound leaves it out.
    Not part of the digest: it is what the adapters installed here say."""

    model_calls: int = 0
    entries: tuple[ModelCallCount, ...] = ()
    #: Each entry left out of the count, where it is written and why: ``sensors.1 (it does
    #: not say how many)``.
    uncounted: tuple[str, ...] = ()

    @property
    def stood_in(self) -> tuple[str, ...]:
        """The entries that may call a model and start none: each is on a stand-in (a mock
        runtime), so a run held to a registration would measure the harness and exit
        ``simulated``, never with a verdict."""
        return tuple(count.entry for count in self.entries if count.total == 0)

    def text(self) -> str:
        """The work in one line."""
        if not self.entries and not self.uncounted:
            return "none: no entry here calls a model"
        parts = []
        if self.model_calls:
            calling = ", ".join(f"{c.entry} {c.total}" for c in self.entries if c.total)
            parts.append(
                f"at most {self.model_calls} ({calling}): a session, a call or a judge's run "
                "each counts once, however many requests it makes"
            )
        elif self.entries:
            parts.append("none: each entry that calls one is on a stand-in")
        if self.uncounted:
            parts.append(f"not counted, though each may call a model: {', '.join(self.uncounted)}")
        return "; ".join(parts)


def work(
    trials: Sequence[Trial],
    design: Design,
    counted: Mapping[str, tuple[str, Mapping[str, int]]],
    uncounted: Sequence[str] = (),
) -> Work:
    """The work of a run of ``trials`` under ``design``. ``counted`` gives, by each entry's
    key (:mod:`ix.domain.design`), where it is written and the model calls one trial of it
    starts in each cell, by the cell's key; ``uncounted``, where each entry it cannot count
    is written."""
    found: list[ModelCallCount] = []
    for key, (where, by_cell) in counted.items():
        if key == ENVIRONMENT:
            once = max(by_cell.values(), default=0)
            found.append(ModelCallCount(entry=where, per_trial=once, trials=1, total=once))
            continue
        mine = [trial for trial in trials if key in trial_entries(trial, design)]
        total = sum(by_cell.get(run.cell_key(trial.cell), 0) for trial in mine)
        most = max(by_cell.values(), default=0)
        found.append(ModelCallCount(entry=where, per_trial=most, trials=len(mine), total=total))
    return Work(
        model_calls=sum(count.total for count in found),
        entries=tuple(found),
        uncounted=tuple(uncounted),
    )


class RegistrationStatus(Record):
    """Where the experiment stands against its registration."""

    status: Literal["none", "matches", "deviations"] = "none"
    deviations: int = 0
    location: str = ""

    def text(self) -> str:
        if self.status == "deviations":
            return f"{self.deviations} deviation{'' if self.deviations == 1 else 's'}"
        return self.status


class Sensitivity(Record):
    """How small an effect a run of this size can detect, from the spread an earlier run of
    the experiment showed; or why that is not known.

    ``detectable`` is the true difference (the true value's distance beyond the threshold,
    for a threshold) that the run shows ``power`` of the time: ``(t(0.975) + t(power)) *
    sd / sqrt(n)`` with ``n`` the blocks per cell and ``n - 1`` degrees of freedom. A normal
    approximation for a rate.
    """

    detectable: float | None = None
    #: ``%`` of the control, ``pp`` or the metric's unit.
    unit: str = ""
    power: float = POWER
    #: Blocks per cell a run of this plan has: repeats x probes, or probes where the claim
    #: covers probes like these.
    blocks: int = 0
    #: The run whose spread it rests on; empty when none did.
    source: str = ""
    #: The whole of it in one sentence.
    text: str = ""


class Plan(Record):
    """What a run would do. ``digest`` identifies it; see the module docstring."""

    schema_: Literal["ix.v1.plan"] = Field(default=schema.PLAN, alias="schema")
    digest: str
    experiment: str
    experiment_digest: str
    #: The genre as the author writes it, and its type URL.
    genre: str
    genre_url: str

    question: str
    #: The hypothesis the verdict is about: one sentence per variant, rendered from the genre.
    decides: tuple[str, ...]
    comparison: str | None
    guardrails: tuple[str, ...]
    covers: Covers
    verdict_form: VerdictForm

    subjects: tuple[RoleAssignment, ...]
    control: str | None
    factors: dict[str, tuple[Level, ...]]
    probes: PlannedProbes
    calibration: Calibration
    trials: Trials
    #: The digest of the list of trials, in order. A run of this plan records the same one.
    schedule_digest: str = ""
    duration: Duration
    order: OrderPlan
    sensors: tuple[SelectedSensor, ...]
    #: What a run needs of this host, each with whether it holds here now. Not part of the
    #: digest: it changes with the host, not the plan.
    requirements: tuple[Required, ...] = ()
    registration: RegistrationStatus = RegistrationStatus()
    #: The smallest effect a run of this plan can detect, when an earlier run says how much
    #: the primary varies. Not part of the digest: it changes with the runs, not the plan.
    sensitivity: Sensitivity = Sensitivity()
    #: The model calls a run starts, as work: not part of the digest, since it is what the
    #: adapters installed here say.
    work: Work = Work()
    #: Every design value and where it came from.
    provenance: tuple[SourcedValue, ...]
    #: The types the experiment uses whose adapter cannot be built here, with why: it can be
    #: checked, planned and registered, and ``ix run`` would refuse it.
    unbuildable: tuple[str, ...] = ()
    #: The entries that name what only a trial fills (a service's address), each with the
    #: options that do: those, and what must hold between options, are checked as it starts.
    waits: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    #: What the caller changed from the experiment as written for this plan (``ix plan
    #: --trials-in-flight N``), worded as the run that tries it reports it
    #: (``Report.overridden``). Such a run is exploratory or dry: one that gives a verdict
    #: refuses the change.
    overridden: tuple[str, ...] = ()
    #: What ``validate`` warns of (subjects that differ in more than one thing, an adapter that
    #: cannot be built here, a refused genre file): problems that do not stop the plan.
    warnings: tuple[Problem, ...] = ()

    @computed_field  # type: ignore[prop-decorator]
    @property
    def runnable(self) -> bool:
        """Whether ``ix run`` on this host would start: every adapter builds, and every
        requirement holds. False is not an error; ``ix plan`` still exits
        0."""
        return not self.unbuildable and not self.unmet

    @property
    def unmet(self) -> tuple[Required, ...]:
        """The requirements that do not hold here: they depend on the host, so registration
        is not refused, and ``ix run`` here would refuse them."""
        return tuple(required for required in self.requirements if not required.holds)

    @property
    def verdict(self) -> str:
        """The form of the verdict, in words."""
        return VERDICTS[self.verdict_form]


def required(found: Iterable[tuple[str, Requirement]]) -> tuple[Required, ...]:
    """Each requirement an adapter's preflight gave, as (the entry it was given for, it), said
    once with every entry that needs it, in the order first needed."""
    merged: dict[Requirement, list[str]] = {}
    for where, requirement in found:
        entries = merged.setdefault(requirement, [])
        if where not in entries:
            entries.append(where)
    return tuple(
        Required(
            need=requirement.need,
            holds=requirement.holds,
            why=requirement.why,
            fix=requirement.fix,
            needed_by=tuple(entries),
        )
        for requirement, entries in merged.items()
    )


def count_trials(experiment: Experiment, design: Design, probes: int) -> Trials:
    """The trials of one run."""
    n_cells = len(cells(experiment.factors))
    per_subject = n_cells * probes * design.repeats
    measured = per_subject * len(design.roles)
    calibration = per_subject if design.calibration == "aa" and design.control else 0
    return Trials(
        subjects=len(design.roles),
        cells=n_cells,
        probes=probes,
        repeats=design.repeats,
        measured=measured,
        calibration=calibration,
        total=measured + calibration,
    )


def estimate_duration(
    experiment: Experiment, design: Design, entries: Sequence[Entry], probes: ProbeSet
) -> Duration:
    """Probe time over the whole run, from the durations probes declare, as each trial has
    them: a level, or an option of the subject whose turn it is, may set one."""
    turns = Counter(subject for subject, _ in run.turns(design))
    total = 0.0
    for entry in entries:
        if not isinstance(entry.of.spec, ProbeSpec):
            continue
        if not entry.of.spec.duration:
            return Duration(seconds=None, basis=f"probe {entry.of.label} declares no duration")
        for one in entry.configured:
            for name in entry.of.spec.duration:
                if name in one.read.waits:
                    return Duration(seconds=None, basis=f"{entry.key}: a trial fills {name}")
                length = float(getattr(one.read.config, name))
                total += length * sum(turns[subject] for _, subject in one.trials) * design.repeats
    trials = count_trials(experiment, design, len(probes.probes)).total
    return Duration(
        seconds=total, basis=f"{trials} trials, probe time only; setup and teardown add to it"
    )


def _guardrail_text(design: Design) -> tuple[str, ...]:
    lines = []
    for guardrail in design.guardrails:
        if guardrail.threshold is not None:
            lines.append(f"{metric_text(guardrail)} {guardrail.threshold.text()}")
        elif guardrail.margin is not None:
            lines.append(
                f"{metric_text(guardrail)} at most {guardrail.margin.text()} worse than "
                f"{design.control or 'the control'}"
            )
    return tuple(lines)


def _order(design: Design, alternating: int) -> OrderPlan:
    if design.order == "sequential":
        description = "trials run in the order written: repeats, then cells, probes, subjects"
    elif alternating > 1:
        description = (
            "within each repeat, cell and probe, the subjects run in a random order drawn "
            "from the seed"
        )
    else:
        description = "one subject and no A/A pass: there is nothing to interleave"
    width = design.trials_in_flight
    description += (
        "; one at a time"
        if width == 1
        else f"; {width} trials in flight, each started in that order as another finishes"
    )
    return OrderPlan(
        scheme=design.order, seed=design.seed, description=description, trials_in_flight=width
    )


def plan_digest(
    experiment: Experiment,
    design: Design,
    probes: ProbeSet,
    trials: int,
    schedule_digest: str,
) -> str:
    """The digest of what a run would do; see the module docstring for what it is stable
    against."""
    return schema.digest(
        {
            "experiment": experiment.digest(operative=True),
            "design": design_form(design),
            "probes": probes.digest,
            "trials": trials,
            "schedule": schedule_digest,
        }
    )


def _number(value: float, unit: str) -> str:
    return f"{value:.3g}{unit if unit in ('%', 'pp') else ' ' + unit if unit else ''}"


def best_case(design: Design, blocks: int) -> str:
    """For a rate held to a threshold: what the run shows if every trial goes the right way,
    and the fewest blocks (:meth:`~ix.domain.design.Design.units`) that could show the
    threshold; empty when that suffices."""
    threshold, primary = design.threshold, design.primary
    metric = design.metric(primary.metric) if primary else None
    if threshold is None or metric is None or metric.shape != "boolean" or blocks < 1:
        return ""
    upward = threshold.op in (">", ">=")

    def shown(n: int) -> float:
        low, high = intervals.wilson(n if upward else 0, n)(_ALPHA)
        return low if upward else high

    def holds(n: int) -> bool:
        return shown(n) > threshold.value if upward else shown(n) < threshold.value

    if holds(blocks):
        return ""
    needed = next((n for n in range(blocks + 1, 100_000) if holds(n)), None)
    if needed is None:
        return (
            f"This run cannot hold: no number of trials makes a rate's interval lie "
            f"{threshold.text()}."
        )
    unit, count = (
        ("trials per cell", " (repeats x probes)")
        if design.covers == "these-probes"
        else ("probes", ", however often each is repeated,")
    )
    return (
        f"This run cannot hold: with {blocks} {unit}, even every trial reading "
        f"{'true' if upward else 'false'} shows only "
        f"{'>=' if upward else '<='} {shown(blocks):.3g}; it takes {needed} {unit}"
        f"{count} to show {threshold.text()}."
    )


#: What a design with one repeat cannot show, for a genre whose probes may be repeated.
ONE_REPEAT = (
    "One repeat: each probe is read once a subject, so nothing shows whether a probe's result "
    "would change if it were run again; and without factors the report screens no probe (floor, "
    "ceiling, noisy)."
)


#: The clean campaigns of one probe that put its limit under 5%.
_UNDER_FIVE = next(n for n in range(1, 100) if intervals.clean_limit(n) < 0.05)


def _clean(design: Design) -> str:
    """What a search that finds nothing could show, said before it runs: for one probe in one
    cell, over the design's repeats."""
    count = f"{design.repeats} campaign{'' if design.repeats == 1 else 's'}"
    said = f"if the {count} of a probe in a cell find nothing, the verdict is not falsified, with "
    if design.shared:
        return (
            f"{said}no limit on what more campaigns would find: they share "
            f"{' and '.join(design.shared)}, so they are not independent"
        )
    more = "" if design.repeats >= _UNDER_FIVE else f"; {_UNDER_FIVE} would put it under 5%"
    return f"{said}{limit_text(design.repeats)}{more}"


def sensitivity(design: Design, blocks: int, spread: Spread | None) -> Sensitivity:
    """How small an effect a run of ``blocks`` blocks per cell can detect, from ``spread``; for
    a search, what a clean run could show."""
    if design.verdict_form == "none":
        return Sensitivity(blocks=blocks, text="not applicable: the genre gives estimates only")
    if design.analysis.id == FALSIFY:
        return Sensitivity(blocks=blocks, text=_clean(design))
    if observes(design.analysis):
        return Sensitivity(
            blocks=blocks,
            text="not applicable: a check observes whether the predicate held on every trial; "
            "it estimates nothing, and detects no effect",
        )
    best = best_case(design, blocks)
    if spread is None or blocks < 2:
        unknown = (
            "unknown: no earlier run of this experiment shows how much the primary varies; "
            "run it once with `ix run --exploratory` and plan again"
        )
        return Sensitivity(blocks=blocks, text=" ".join(filter(None, (best, unknown))))
    df = blocks - 1
    detectable = (
        (intervals.t_quantile(1 - _ALPHA / 2, df) + intervals.t_quantile(POWER, df))
        * spread.sd
        / math.sqrt(blocks)
    )
    metric = design.metric(design.primary.metric) if design.primary else None
    if design.covers != "these-probes" and metric and metric.shape in ("boolean", "count"):
        # The interval of a rate is never narrower than what so few probes leave unseen.
        least = 1 - intervals.wilson(blocks, blocks)(_ALPHA)[0]
        detectable = max(detectable, least * (100 if spread.unit == "pp" else 1))
    size, chance = _number(detectable, spread.unit), f"{POWER:.0%} of the time"
    margin = design.margin.value if design.margin else 0.0
    match design.comparison if design.control else None:
        case "superiority":
            found = f"shows a true difference of {size} {chance}"
        case "non-inferiority":
            found = (
                f"holds {chance} when the true difference is at least {size} better than "
                f"-{_number(margin, spread.unit)}"
            )
        case "equivalence" if margin > detectable:
            found = (
                f"holds {chance} when the true difference is within "
                f"{_number(margin - detectable, spread.unit)} of zero"
            )
        case "equivalence":
            found = f"rarely holds: the margin is inside the {size} it can detect"
        case _:
            found = f"holds {chance} when the true value is at least {size} past the threshold"
    source = f"from the spread in run {spread.run}" if spread.run else "from an earlier run"
    unit, per = ("blocks", " per cell") if design.covers == "these-probes" else ("probes", "")
    text = f"with {blocks} {unit}{per} it {found} ({source}, {spread.n} {unit})."
    return Sensitivity(
        detectable=detectable,
        unit=spread.unit,
        blocks=blocks,
        source=spread.run,
        text=" ".join(filter(None, (best, text[0].upper() + text[1:]))),
    )


def plan(
    experiment: Experiment,
    genre: Genre,
    design: Design,
    probes: ProbeSet,
    entries: Sequence[Entry],
    types: Types,
    *,
    registration: RegistrationStatus | None = None,
    spread: Spread | None = None,
) -> Plan:
    """The plan of a valid experiment. Runs nothing and reads nothing."""
    trials = count_trials(experiment, design, len(probes.probes))
    alternating = len(design.roles) + (1 if trials.calibration else 0)
    schedule_digest = run.schedule_digest(run.schedule(experiment, design, probes))
    return Plan(
        digest=plan_digest(experiment, design, probes, trials.total, schedule_digest),
        experiment=experiment.name,
        experiment_digest=experiment.digest(),
        genre=schema.short(genre.name),
        genre_url=genre.name,
        question=experiment.question,
        decides=design.hypotheses,
        comparison=design.comparison,
        guardrails=_guardrail_text(design),
        covers=design.covers,
        verdict_form=design.verdict_form,
        subjects=design.roles,
        control=design.control,
        factors=experiment.factors,
        probes=PlannedProbes(count=len(probes.probes), digest=probes.digest, ids=probes.ids),
        calibration=design.calibration if trials.calibration else "none",
        trials=trials,
        schedule_digest=schedule_digest,
        duration=estimate_duration(experiment, design, entries, probes),
        order=_order(design, alternating),
        sensors=design.sensors,
        registration=registration or RegistrationStatus(),
        provenance=design.provenance,
        unbuildable=tuple(
            f"{schema.short(name)} ({where}): {types.unusable[name]}"
            for name, where in in_use(entries).items()
            if name in types.unusable
        ),
        waits=tuple(f"{one.where}: {', '.join(one.waits)}" for one in entries if one.waits),
        notes=(
            f"The genre's design is {genre.design.note}.",
            *(
                [ONE_REPEAT]
                if design.repeats == 1
                and genre.design.repeats.max != 1
                and not observes(design.analysis)
                else []
            ),
        ),
        sensitivity=sensitivity(design, design.units(len(probes.probes)), spread),
    )
