"""Validation: every problem with an experiment, found in one pass, nothing run.

:func:`parse` turns a file's data into an :class:`Experiment` or the problems that stop it.
:func:`check` holds a loaded experiment against its genre, the types it names and its
probes. Both report everything they find; neither raises on a wrong experiment.

One rule here is not a genre's to relax: **a model-judged metric never decides.** Whether a
metric is judged is declared by the sensor that provides it, never by the experiment. In a
genre with a verdict, a judged metric is refused as the primary and as a guardrail; it may
still be measured and reported.
"""

from __future__ import annotations

import difflib
import json
import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from ix.domain import schema
from ix.domain.analysis import ANALYSES, MIN_BLOCKS, analysis_unsupported, observes
from ix.domain.config import NOTE_PREFIX, Prompt, marked, walk
from ix.domain.design import (
    assign_roles,
    entries,
    in_use,
    resolve,
    select_sensors,
    unknown_types,
)
from ix.domain.experiment import ESTIMATORS, STATISTICS, Experiment, default_estimator
from ix.domain.genre import CONTROL
from ix.domain.intervals import MEDIAN_MIN
from ix.domain.placeholders import escapes, placeholders
from ix.domain.problem import Validation, from_validation_error, problem

if TYPE_CHECKING:
    from gnx.problems import Problem

    from ix.domain.design import Design, Entry, Instruments
    from ix.domain.experiment import Covers, Guardrail, Margin, MetricRef, ProbeSet, Threshold
    from ix.domain.genre import Genre, Genres
    from ix.domain.types import Metric, Types

#: Fewer probes than this stand poorly for others like them: a convention, like the warning.
FEW_PROBES = 20

_MUST_SET_FIX = {
    "rationale": "rationale: <why you expect it, in a sentence>",
    "primary": "primary: {metric: <a metric a sensor provides>}",
    "threshold": 'threshold: {op: ">=", value: 0.9}',
    "margin": "margin: 5%",
    "comparison": "comparison: <one of the genre's comparisons>",
    "guardrails": "guardrails: [{metric: <name>, margin: 5%}]",
    "repeats": "repeats: 5",
    "seed": "seed: 1",
}


def parse(data: Any) -> tuple[Experiment | None, list[Problem]]:
    """An experiment from data already read (an object built in memory, or a mapping), or
    every reason it is not one."""
    if not isinstance(data, Mapping):
        return None, [
            problem(
                "",
                kind="wrong_shape",
                message="an experiment is a mapping of keys to values",
                fix="start with name:, question:, genre:, subjects:, probes:",
            )
        ]
    try:
        return Experiment.model_validate(dict(data)), []
    except ValidationError as error:
        return None, from_validation_error(error)


@dataclass(frozen=True)
class Checked:
    """What :func:`check` found, and the design when the experiment is valid."""

    problems: tuple[Problem, ...]
    warnings: tuple[Problem, ...]
    genre: Genre | None
    design: Design | None
    #: Every entry of a known type, its options read as each of its trials will have them.
    entries: tuple[Entry, ...] = ()

    @property
    def valid(self) -> bool:
        return not self.problems


def _genre(experiment: Experiment, genres: Genres) -> tuple[Genre | None, list[Problem]]:
    genre = genres.get(experiment.genre)
    if genre is not None:
        return genre, []
    known = genres.names()
    refused = genres.rejected.get(schema.url("genre", experiment.genre))
    if refused:
        return None, [
            problem(
                "genre",
                kind="name_unknown",
                message=f"genre {experiment.genre!r} is declared by a genre file ix refused",
                fix="fix the genre file (its problems follow), or use one of: "
                f"{', '.join(known) or '(none)'}",
                allowed=known,
                got=experiment.genre,
            ),
            *refused,
        ]
    return None, [
        problem(
            "genre",
            kind="name_unknown",
            message=f"no genre named {experiment.genre!r}",
            allowed=known,
            got=experiment.genre,
        )
    ]


def _against_genre(experiment: Experiment, genre: Genre, probes: ProbeSet | None) -> list[Problem]:
    return [
        *_factors(experiment, genre),
        *_must_set(experiment, genre),
        *_comparison(experiment, genre),
        *_repeats(experiment, genre, probes),
        *_guardrail_forms(experiment, genre),
        *_unread(experiment, genre),
    ]


def _factors(experiment: Experiment, genre: Genre) -> list[Problem]:
    label = schema.short(genre.name)
    if genre.factors == "forbidden" and experiment.factors:
        return [
            problem(
                "factors",
                kind="genre_factors",
                message=f"genre {label} takes no factors",
                fix="remove 'factors', or use a genre that varies conditions",
            )
        ]
    if genre.factors == "required" and not experiment.factors:
        return [
            problem(
                "factors",
                kind="genre_factors",
                message=f"genre {label} varies at least one factor and none is declared",
                fix="factors: {<name>: [<level>, <level>]}",
            )
        ]
    return []


def _must_set(experiment: Experiment, genre: Genre) -> list[Problem]:
    label = schema.short(genre.name)
    comparisons = tuple(genre.comparisons)
    problems: list[Problem] = []
    for field in genre.must_set:
        value = getattr(experiment, field)
        supplied = bool(value) or value == 0
        if field == "comparison" and genre.default_comparison is not None:
            supplied = True
        if not supplied:
            problems.append(
                problem(
                    field,
                    kind="must_set",
                    message=f"genre {label} needs {field!r} and the experiment does not set it",
                    fix=f"comparison: one of {', '.join(comparisons)}"
                    if field == "comparison"
                    else _MUST_SET_FIX[field],
                    allowed=comparisons if field == "comparison" else (),
                )
            )
    return problems


def _comparison(experiment: Experiment, genre: Genre) -> list[Problem]:
    """A comparison the genre does not make, and a margin its comparison needs."""
    label = schema.short(genre.name)
    comparisons = tuple(genre.comparisons)
    problems: list[Problem] = []
    if experiment.comparison is not None and experiment.comparison not in genre.comparisons:
        problems.append(
            problem(
                "comparison",
                kind="comparison_not_allowed",
                message=f"genre {label} makes no comparison between subjects"
                if not comparisons
                else f"genre {label} does not make the comparison {experiment.comparison!r}",
                fix=None if comparisons else "remove 'comparison'",
                allowed=comparisons,
                got=experiment.comparison,
            )
        )
    comparison = experiment.comparison or genre.default_comparison
    if (
        genre.needs_margin(comparison)
        and experiment.margin is None
        and "margin" not in genre.must_set
    ):
        problems.append(
            problem(
                "margin",
                kind="margin_required",
                message=f"comparison {comparison} is stated in terms of a margin: the largest loss "
                "that still counts as no worse",
                fix="margin: 5%",
            )
        )
    return problems


def _repeats(experiment: Experiment, genre: Genre, probes: ProbeSet | None) -> list[Problem]:
    """Too many repeats, or too few blocks: the floor is on blocks, since a repeat of one probe
    and a reading of another each add one."""
    label, allowed = schema.short(genre.name), genre.design.repeats
    repeats = experiment.repeats or allowed.default
    if allowed.max is not None and repeats > allowed.max:
        return [
            problem(
                "repeats",
                kind="repeats_above_max",
                message=f"genre {label} takes at most {allowed.max} repeat(s): its unit of "
                f"evidence is the probe, so reading one again adds none; {repeats} given",
                fix=f"repeats: {allowed.max}, and add probes for more evidence",
                got=repeats,
            )
        ]
    size = _size(experiment, genre, probes)
    if size is None or size.units >= allowed.min_blocks:
        return []
    return [size.short(f"genre {label}", allowed.min_blocks)]


def _guardrail_forms(experiment: Experiment, genre: Genre) -> list[Problem]:
    """A guardrail with a margin, in a genre with no control to be within a margin of; a genre
    that reads no guardrail at all refuses it whole (:func:`_unread`)."""
    if genre.role(CONTROL) is not None or genre.verdict_form == "none" or observes(genre.analysis):
        return []
    return [
        problem(
            f"guardrails.{index}.margin",
            kind="guardrail_form",
            message=f"genre {schema.short(genre.name)} has no control to be within a margin "
            "of; a guardrail here is an absolute threshold",
            fix='threshold: {op: "<", value: <bound>}',
        )
        for index, guardrail in enumerate(experiment.guardrails)
        if guardrail.margin is not None
    ]


def _fit(experiment: Experiment, types: Types, probes: ProbeSet | None) -> list[Problem]:
    """A probe must be offered what it needs by every subject."""
    if probes is None:
        return []
    problems: list[Problem] = []
    inline = bool(experiment.probes)
    reported: set[tuple[str, str]] = set()
    for index, probe in enumerate(probes.probes):
        applied = types.get("probe", probe.type)
        if applied is None:
            continue
        needs = set(applied.spec.needs)
        for name, subject in experiment.subjects.items():
            reached = types.get("subject", subject.type)
            if reached is None:
                continue
            lacking = sorted(needs - set(reached.spec.offers))
            if not lacking or (probe.type, name) in reported:
                continue
            reported.add((probe.type, name))
            fitting = [one.label for one in types.of("subject") if needs <= set(one.spec.offers)]
            offered = ", ".join(reached.spec.offers) or "nothing"
            problems.append(
                problem(
                    f"probes.{index}.type" if inline else "probes",
                    kind="type_unfit",
                    message=f"probe {probe.type} needs {', '.join(lacking)} and subject {name} "
                    f"({subject.type}) offers {offered}",
                    fix=f"apply {probe.type} to a subject of type "
                    f"{' or '.join(fitting) or '(none installed)'}, or use a probe that needs "
                    f"only {offered}",
                    allowed=fitting,
                    got=subject.type,
                )
            )
    return problems


def _share_fix(value: float, unit: str) -> str:
    """How to write ``value`` as the share a rate is compared on."""
    return f"a share: {value / 100:g}" if unit in ("%", "pp") else "a share, such as 0.05"


def _threshold_value(path: str, threshold: Threshold | None, metric: Metric) -> list[Problem]:
    """A threshold in another unit than its metric's; on a rate, one outside (0, 1), which a
    rate always passes or never can."""
    if threshold is None:
        return []
    rate = metric.shape in ("boolean", "count")
    if threshold.unit and threshold.unit != metric.unit:
        if rate:
            fix = f"state the threshold as {_share_fix(threshold.value, threshold.unit)}"
        elif metric.unit:
            fix = f"state the threshold in {metric.unit}"
        else:
            fix = "state the threshold as a bare number"
        return [
            problem(
                f"{path}.value",
                kind="unit_mismatch",
                message=f"the threshold is in {threshold.unit!r} and {metric.name} is in "
                f"{metric.unit or '(no unit)'!r}",
                fix=fix,
                allowed=[metric.unit] if metric.unit else [],
                got=threshold.unit,
            )
        ]
    if rate and not 0 < threshold.value < 1:
        return [
            problem(
                f"{path}.value",
                kind="invalid_value",
                message=f"{metric.name} is a rate, a share between 0 and 1, so a threshold of "
                f"{threshold.value:g} is passed by every rate or by none",
                fix="state the threshold as a share between 0 and 1, such as 0.05",
                got=threshold.value,
            )
        ]
    return []


@dataclass(frozen=True)
class _Size:
    """How much evidence a run would have in a cell, for what its claim covers."""

    repeats: int
    probes: int
    covers: Covers

    @property
    def units(self) -> int:
        return self.probes * (self.repeats if self.covers == "these-probes" else 1)

    def short(self, what: str, needed: int, other: str = "") -> Problem:
        """The problem of a run with fewer than the ``needed`` units ``what`` needs."""
        if self.covers == "these-probes":
            return problem(
                "repeats",
                kind="repeats_below_min",
                message=f"{what} needs at least {needed} blocks (repeats x probes) in a cell; this "
                f"run would have {self.repeats} x {self.probes} = {self.units}",
                fix=f"repeats: {math.ceil(needed / self.probes)}, or more probes{other}",
                got=self.units,
            )
        return problem(
            "probes",
            kind="probes_below_min",
            message=f"{what} needs at least {needed} probes for a claim about probes like these, "
            f"where a repeat adds none; this run would have {self.units}",
            fix=f"add probes, or covers: these-probes{other}",
            got=self.units,
        )


def _size(experiment: Experiment, genre: Genre | None, probes: ProbeSet | None) -> _Size | None:
    """None while the probes are unknown, or there are none (which is its own problem)."""
    if probes is None or not probes.probes:
        return None
    repeats = experiment.repeats or (genre.design.repeats.default if genre else 1)
    return _Size(repeats=repeats, probes=len(probes.probes), covers=experiment.covers)


@dataclass(frozen=True)
class _Deciding:
    """What a decision's checks need from the genre and the probes: whether the genre
    decides, the estimator it supplies, and the evidence per cell a run would have (None
    while the probes are unknown)."""

    decides: bool
    estimator: str
    size: _Size | None


def _reads(
    ref: MetricRef | Guardrail,
    path: str,
    instruments: Instruments,
    deciding: _Deciding,
    *,
    directional: bool,
    margin: tuple[str, Margin] | None = None,
) -> list[Problem]:
    """Check one metric a decision reads: legal reductions, and fit to decide. ``margin`` is
    the margin the decision is read against, with its path."""
    metric = instruments.metrics.get(ref.metric)
    if metric is None:
        return []  # unprovided or ambiguous: reported where the sensor was sought
    decides = deciding.decides
    problems: list[Problem] = []
    statistics, estimators = STATISTICS[metric.shape], ESTIMATORS[metric.shape]
    if ref.statistic is not None and ref.statistic not in statistics:
        hint = (
            f"; to combine trials, use estimator: {ref.statistic}"
            if ref.statistic in estimators
            else ""
        )
        problems.append(
            problem(
                f"{path}.statistic",
                kind="statistic_illegal",
                message=f"{metric.name} is a {metric.shape}; {ref.statistic!r} does not reduce one "
                f"trial's {metric.shape} reading{hint}",
                fix=(f"remove 'statistic' and write estimator: {ref.statistic}" if hint else None),
                allowed=statistics,
                got=ref.statistic,
            )
        )
    if ref.estimator is not None and ref.estimator not in estimators:
        problems.append(
            problem(
                f"{path}.estimator",
                kind="estimator_illegal",
                message=f"{metric.name} is a {metric.shape}; {ref.estimator!r} does not combine "
                "its trials",
                allowed=estimators,
                got=ref.estimator,
            )
        )
    if decides and metric.judged:
        problems.append(
            problem(
                f"{path}.metric",
                kind="judged_gate",
                message=f"{metric.name} is judged by a model (its sensor declares it), and a "
                "model-judged reading never decides",
                fix=f"decide on a metric no model judges, and keep {metric.name} under "
                "'metrics:' to report it",
                got=metric.name,
            )
        )
    if decides and directional and metric.direction == "neither":
        problems.append(
            problem(
                f"{path}.metric",
                kind="metric_direction",
                message=f"{metric.name} has direction 'neither', so 'better' and 'no worse' have "
                "no meaning for it",
                fix="decide on a metric whose direction is higher or lower, or bound "
                f"{metric.name} with a threshold",
                got=metric.name,
            )
        )
    if decides:
        problems += _decidable(ref, path, metric, deciding, margin)
    return problems


#: A rate's whole range on each basis a margin is stated in: a share, or percentage points.
_WHOLE = {"absolute": 1.0, "points": 100.0, "relative": math.inf}


def _decidable(
    ref: MetricRef | Guardrail,
    path: str,
    metric: Metric,
    deciding: _Deciding,
    margin: tuple[str, Margin] | None,
) -> list[Problem]:
    """What the interval methods cannot decide on: a min or a max, a rate in percent, and a
    median with fewer blocks than its interval needs."""
    problems: list[Problem] = []
    rate = metric.shape in ("boolean", "count")
    estimator = ref.estimator or default_estimator(metric.shape, deciding.estimator)
    if estimator in ("min", "max") and estimator in ESTIMATORS[metric.shape]:
        problems.append(
            problem(
                f"{path}.estimator",
                kind="estimator_illegal",
                message=f"{estimator} has no interval ix can stand behind at these trial "
                "counts, so it never decides"
                + ("" if ref.estimator else "; the genre supplies it"),
                fix="estimator: mean, or estimator: median; keep the "
                f"{estimator} under 'metrics:' to report it",
                allowed=("mean", "median"),
                got=estimator,
            )
        )
    if rate and margin is not None and margin[1].basis == "relative":
        where, given = margin
        problems.append(
            problem(
                where,
                kind="unit_mismatch",
                message=f"{metric.name} is a rate, and a margin in percent of a rate near 0 "
                f"is unstable; ix compares rates in percentage points or as a share",
                fix=f"margin: {given.value:g}pp (percentage points) or a share such as 0.05",
                allowed=("pp", "a bare share"),
                got=given.text(),
            )
        )
    elif rate and margin is not None and margin[1].value >= _WHOLE[margin[1].basis]:
        where, given = margin
        problems.append(
            problem(
                where,
                kind="invalid_value",
                message=f"{metric.name} is a rate, a share between 0 and 1, so a margin of "
                f"{given.text()} is the whole range or more and rules no loss out",
                fix="margin: a share below 1, such as 0.05, or percentage points below 100, "
                "such as 5pp",
                got=given.text(),
            )
        )
    size = deciding.size
    if estimator == "median" and size is not None and MIN_BLOCKS <= size.units < MEDIAN_MIN:
        problems.append(size.short("a median's interval", MEDIAN_MIN, ", or decide on the mean"))
    return problems


def _unread(experiment: Experiment, genre: Genre) -> list[Problem]:
    """A threshold, a margin, a guardrail or a wider claim the decision never reads: in
    a genre that gives no verdict (estimates only) or observes (a check), any; in one that
    compares, the primary's threshold; and a margin where no comparison in use is stated in
    one. Each is refused at its key, so that none is mistaken for part of a verdict that
    ignores it."""
    label = schema.short(genre.name)
    if genre.verdict_form == "none":
        why, fix = "gives no verdict: it estimates only", "use a genre that decides on one"
    elif observes(genre.analysis):
        why = "decides whether the primary held on every trial, observed"
        fix = "to hold a rate to a threshold, use a genre that estimates one"
    else:
        return _unread_bound(experiment, genre)
    return [
        problem(
            path,
            kind="decision_inapplicable",
            message=f"genre {label} {why}; it reads no {noun}, so the {noun} would be ignored",
            fix=f"remove {path.split('.')[0]!r}; {fix}",
            got=label,
        )
        for path, noun, given in [
            ("threshold", "threshold", experiment.threshold is not None),
            ("margin", "margin", experiment.margin is not None),
            *(
                (f"guardrails.{index}", "guardrail", True)
                for index in range(len(experiment.guardrails))
            ),
            (
                "covers",
                "wider claim",
                observes(genre.analysis) and experiment.covers != "these-probes",
            ),
        ]
        if given
    ]


def _unread_bound(experiment: Experiment, genre: Genre) -> list[Problem]:
    """:func:`_unread` in a genre that decides on an estimate."""
    label = schema.short(genre.name)
    problems: list[Problem] = []
    if genre.comparisons and experiment.threshold is not None:
        problems.append(
            problem(
                "threshold",
                kind="decision_inapplicable",
                message=f"genre {label} holds the primary against the control, so the threshold "
                "would be ignored",
                fix="remove 'threshold'; to hold a metric to a bound as well, write it under "
                "'guardrails:' with its own threshold, or use a genre that decides on one",
                got=label,
            )
        )
    comparison = experiment.comparison or genre.default_comparison
    if experiment.margin is None or genre.needs_margin(comparison):
        return problems
    stated = [name for name in genre.comparisons if genre.needs_margin(name)]
    if not genre.comparisons:
        why, fix = f"genre {label} compares nothing", "remove 'margin'"
    elif comparison in genre.comparisons:
        why = f"comparison {comparison} asks whether there is any difference"
        fix = "remove 'margin'" + "".join(f", or comparison: {name}" for name in stated)
    else:
        return problems  # no comparison ix can read: its own problem says so
    problems.append(
        problem(
            "margin",
            kind="decision_inapplicable",
            message=f"{why}, so the margin would be ignored",
            fix=fix,
            allowed=stated,
            got=comparison or label,
        )
    )
    return problems


def _observation(experiment: Experiment, genre: Genre, instruments: Instruments) -> list[Problem]:
    """What an analysis that observes (a check) cannot decide on: a primary that is not a
    boolean."""
    label = schema.short(genre.name)
    problems: list[Problem] = []
    metric = instruments.metrics.get(experiment.primary.metric) if experiment.primary else None
    if metric is not None and metric.shape != "boolean":
        problems.append(
            problem(
                "primary.metric",
                kind="metric_shape",
                message=f"genre {label} decides on a boolean, whether the primary held; "
                f"{metric.name} is a {metric.shape}",
                fix="name a boolean metric as the primary (a sensor's pass or fail), and keep "
                f"{metric.name} under 'metrics:' to report it",
                allowed=("boolean",),
                got=metric.shape,
            )
        )
    return problems


def _decision(
    experiment: Experiment, genre: Genre | None, instruments: Instruments, probes: ProbeSet | None
) -> list[Problem]:
    if genre is not None and observes(genre.analysis):
        observing = _observation(experiment, genre, instruments)
        if experiment.primary is not None:
            deciding = _Deciding(decides=genre.decides, estimator=genre.design.estimator, size=None)
            observing += _reads(
                experiment.primary, "primary", instruments, deciding, directional=False
            )
        return observing
    problems: list[Problem] = []
    comparison = (experiment.comparison or genre.default_comparison) if genre else None
    bounded = genre is not None and genre.needs_margin(comparison)
    size = _size(experiment, genre, probes)
    deciding = _Deciding(
        decides=genre is not None and genre.decides,
        estimator=genre.design.estimator if genre else "mean",
        size=size,
    )
    # Fewer blocks than the genre's minimum are said once, by the genre's check (`_repeats`).
    floor = genre.design.repeats.min_blocks if genre else 1
    if deciding.decides and size is not None and floor <= size.units < MIN_BLOCKS:
        problems.append(size.short("an interval", MIN_BLOCKS))
    if experiment.primary is not None:
        problems += _reads(
            experiment.primary,
            "primary",
            instruments,
            deciding,
            directional=comparison is not None,
            margin=("margin", experiment.margin) if bounded and experiment.margin else None,
        )
        metric = instruments.metrics.get(experiment.primary.metric)
        if metric is not None:
            problems += _threshold_value("threshold", experiment.threshold, metric)
    for index, guardrail in enumerate(experiment.guardrails):
        path = f"guardrails.{index}"
        problems += _reads(
            guardrail,
            path,
            instruments,
            deciding,
            directional=guardrail.margin is not None,
            margin=(f"{path}.margin", guardrail.margin) if guardrail.margin else None,
        )
        metric = instruments.metrics.get(guardrail.metric)
        if metric is not None:
            problems += _threshold_value(f"{path}.threshold", guardrail.threshold, metric)
    return problems


def _unbound(
    path: str,
    value: Any,
    bound: Sequence[str],
    fix: str,
    *,
    text: bool = False,
    filled_somewhere: Collection[str] = (),
) -> tuple[list[Problem], list[Problem]]:
    """The problems and the warnings for each ``{name}`` in ``value`` that is not ``bound``.
    In prompt text (``text``), a name nothing fills anywhere (not in ``filled_somewhere``)
    is sent as written, so it is a warning: a prompt may hold code (``f"{user}"``). A name
    some subjects fill and others do not is a problem, doubled (``{{name}}``) or not, since
    the subjects would be put different prompts. Every other is a problem. Each names the
    bound name it is likely a typo for, if one is near."""
    problems: list[Problem] = []
    warnings: list[Problem] = []
    if text:
        for name in sorted(set(escapes(value)) & set(filled_somewhere) - set(bound)):
            problems.append(_filled_by_some(path, f"{{{{{name}}}}}", name, bound))
        for name in sorted(set(escapes(value)) - set(filled_somewhere) - set(bound)):
            near = difflib.get_close_matches(name, bound, n=1)
            if near:  # a template's own name near none is no typo of ours
                warnings.append(
                    problem(
                        path,
                        kind="unbound_placeholder",
                        message=f"{{{{{name}}}}} is bound to nothing, so it is sent as written, "
                        f"doubled; did you mean {{{{{near[0]}}}}}?",
                        fix=f"leave it if it is a template's; write {{{{{near[0]}}}}} for the "
                        f"text {{{near[0]}}}",
                        allowed=tuple(bound),
                        got=name,
                    )
                )
    for name in sorted(set(placeholders(value)) - set(bound)):
        if name in filled_somewhere:
            problems.append(_filled_by_some(path, f"{{{name}}}", name, bound))
            continue
        near = difflib.get_close_matches(name, bound, n=1)
        likely = f"; did you mean {{{near[0]}}}?" if near else ""
        rewrite = f"write {{{near[0]}}}, or " if near else ""
        if text:
            warnings.append(
                problem(
                    path,
                    kind="unbound_placeholder",
                    message=f"{{{name}}} is bound to nothing, so it is sent as written{likely}",
                    fix=f"leave it if it is text; if it is a placeholder, {rewrite}"
                    + fix.format(name=name),
                    allowed=tuple(bound),
                    got=name,
                )
            )
            continue
        problems.append(
            problem(
                path,
                kind="unbound_placeholder",
                message=f"{{{name}}} is bound to nothing{likely}",
                fix=rewrite + fix.format(name=name) + ", or write the value out",
                allowed=tuple(bound),
                got=name,
            )
        )
    return problems, warnings


def _filled_by_some(path: str, written: str, name: str, bound: Sequence[str]) -> Problem:
    """The problem with ``written``, a placeholder or its escape, where some subjects fill
    ``name`` and others do not: each would be put a different prompt."""
    return problem(
        path,
        kind="unbound_placeholder",
        message=f"{written} is filled for some subjects and not for others, so they would be "
        "put different prompts",
        fix=f"set {name!r} on every subject or on none, or declare factors: {{{name}: [...]}}",
        allowed=tuple(bound),
        got=name,
    )


def _unfilled(path: str, value: Any, filled: Collection[str], whose: str) -> list[Problem]:
    """The warnings for ``value``, an option nothing fills or un-doubles (``whose``: an
    environment's, a sensor's): each ``{name}`` a trial fills elsewhere (``filled``), which
    here is its text, and each ``{{name}}``, which is sent doubled. A ``{name}`` nothing
    fills is a shell's or a tool's own (``${HOME}``), and is not said."""
    warnings = [
        problem(
            path,
            kind="unbound_placeholder",
            message=f"{{{name}}} is sent as written: nothing fills {whose} options",
            fix="write the value out; a trial's levels and bindings do not reach this option",
            got=name,
        )
        for name in sorted(set(placeholders(value)) & set(filled))
    ]
    warnings += [
        problem(
            path,
            kind="unbound_placeholder",
            message=f"{{{{{name}}}}} is sent as written, doubled: nothing fills {whose} "
            "options, nor un-doubles an escape in them",
            fix=f"write {{{name}}} for the text {{{name}}}",
            got=name,
        )
        for name in sorted(set(escapes(value)))
    ]
    return warnings


def _services(options: Mapping[str, Any]) -> tuple[str, ...] | None:
    """The services an environment's options name: the keys of a ``services`` mapping or the
    items of a list; None when they name none, so which services come up is known only once
    they are up (a compose file's every service)."""
    named = options.get("services")
    return tuple(map(str, named)) if isinstance(named, Mapping | list | tuple) and named else None


def _placeholders(
    experiment: Experiment, types: Types, probes: ProbeSet | None
) -> tuple[list[Problem], list[Problem]]:
    """Each ``{name}`` must be bound to what a trial fills it with. A subject's options are
    filled with the cell's levels: a factor, or a placeholder the option's adapter fills
    itself (:class:`~ix.domain.config.Prompt`). A probe's options, inline or from a file, are
    filled with the cell's levels, the options of the subject it is applied to and the facets
    that subject offers: a factor, an option every subject sets, or a facet every subject
    offers. A facet that is also an option of the subject's (a process's ``url``) is offered
    only when the option is set, so it binds only as that option. Both are also filled with
    what the environment binds each service with (``{db.url}``).

    The problems, and the warnings: in prompt text, a name nothing fills is sent as written,
    and is a warning. A name a probe's option takes from some subjects and not others is a
    problem there too, doubled or not: the subjects would be put different prompts. Nothing
    fills a sensor's options, so each ``{name}`` in a sensor's prompt text (a judge's
    ``rubric``) is sent as written, and is a warning. Nothing fills an environment's options
    either, nor a sensor's other options, nor un-doubles an escape in them: a ``{name}`` there
    that a trial fills elsewhere, and every ``{{name}}``, is sent as written, and is a
    warning."""

    factors = sorted(experiment.factors)
    environment = experiment.environment
    brought_up = types.get("environment", environment.type)
    keys = () if brought_up is None else brought_up.spec.service_keys
    services = _services(environment.options) if keys else ()

    def served(bound: Sequence[str], value: Any) -> list[str]:
        """``bound`` and what the environment binds its services with: each service its
        options name, or, for one that names none (a compose file's every service), any
        ``<service>.<key>`` with one of its ``service_keys``, checked once it is up."""
        named = {f"{service}.{key}" for service in services or () for key in keys}
        if services is None:
            named = {n for n in placeholders(value) if "." in n and n.rpartition(".")[2] in keys}
        return sorted({*bound, *named})

    problems: list[Problem] = []
    warnings: list[Problem] = []
    shared: list[set[str]] = []
    for name, subject in experiment.subjects.items():
        of = types.get("subject", subject.type)
        facets = set(of.spec.offers) - set(of.options) if of else set()
        shared.append(set(subject.options) | facets)
        for option in walk(of.config, subject.options) if of is not None else ():
            text = marked(option.field, Prompt)
            found, cautions = _unbound(
                f"subjects.{name}.{option.path}",
                option.value,
                served([*factors, *(text.fills if text else ())], option.value),
                "declare factors: {{{name}: [...]}}, or name a service the environment binds "
                "({{<service>.url}})",
                text=text is not None,
            )
            problems += found
            warnings += cautions
    bound = sorted(set(factors) | (set.intersection(*shared) if shared else set()))
    somewhere = set(factors) | (set.union(*shared) if shared else set())
    inline = bool(experiment.probes)
    for index, probe in enumerate(probes.probes if probes else ()):
        applied = types.get("probe", probe.type)
        for option in walk(applied.config, probe.options) if applied is not None else ():
            found, cautions = _unbound(
                f"probes.{index if inline else probe.id}.{option.path}",
                option.value,
                served(bound, option.value),
                "declare factors: {{{name}: [...]}}, set {name!r} on every subject, or name a "
                "service the environment binds ({{<service>.url}})",
                text=marked(option.field, Prompt) is not None,
                filled_somewhere=somewhere,
            )
            problems += found
            warnings += cautions
    filled = {*somewhere, *(f"{service}.{key}" for service in services or () for key in keys)}
    for option in walk(brought_up.config, environment.options) if brought_up is not None else ():
        warnings += _unfilled(
            f"environment.{option.path}", option.value, filled, "an environment's"
        )
    for index, sensor in enumerate(experiment.sensors):
        reading = types.get("sensor", sensor.type)
        for option in walk(reading.config, sensor.options) if reading is not None else ():
            path = f"sensors.{index}.{option.path}"
            if marked(option.field, Prompt) is None:
                warnings += _unfilled(path, option.value, filled, "a sensor's")
                continue
            _, cautions = _unbound(
                path,
                option.value,
                (),
                "write the text as it is to be sent: nothing fills a sensor's options",
                text=True,
            )
            warnings += cautions
    return problems, warnings


def _probes(
    experiment: Experiment, probes: ProbeSet | None, types: Types, instruments: Instruments
) -> list[Problem]:
    if probes is None:
        return []  # the source could not be read; its own problem says why
    if not probes.probes:
        return [
            problem(
                "probes",
                kind="probes_empty",
                message="the experiment has no probes, so a run would apply no stimulus",
                fix="add at least one probe",
            )
        ]
    repeated = sorted({probe_id for probe_id in probes.ids if probes.ids.count(probe_id) > 1})
    problems = [
        problem(
            "probes",
            kind="name_taken",
            message=f"probe id {probe_id!r} is used more than once; readings join on it",
            fix="give each probe its own id",
            got=probe_id,
        )
        for probe_id in repeated
    ]
    read = sorted(
        {
            key
            for sensor in instruments.sensors
            if (reading := types.get("sensor", sensor.type)) is not None
            for key in reading.spec.truth
        }
    )
    inline = bool(experiment.probes)
    for index, probe in enumerate(probes.probes):
        applied = types.get("probe", probe.type)
        options = applied.options if applied is not None else ()
        for key in probe.truth:
            if key in read or key.startswith(NOTE_PREFIX):
                continue
            path = f"probes.{index if inline else probe.id}.truth.{key}"
            if key in options:
                problems.append(_misplaced_option(path, key, probe.truth[key], inline=inline))
                continue
            problems.append(
                problem(
                    path,
                    kind="truth_unclaimed",
                    message=f"no sensor in use reads the truth key {key!r}, so nothing would be "
                    "measured against it",
                    fix=f"correct its spelling, name a metric whose sensor reads it, or "
                    f"prefix a note with {NOTE_PREFIX!r}",
                    allowed=read,
                    got=key,
                )
            )
    return problems


def _misplaced_option(path: str, key: str, value: Any, *, inline: bool) -> Problem:
    """A truth key no sensor reads that is an option of the probe's: written where the
    probe reads truth, so the probe never sees it."""
    shown = json.dumps(value) if isinstance(value, str) else "..."
    if inline:
        where = f"write it beside `type`, out of `truth:` (`{key}: {shown}`)"
    else:
        where = (
            f"write it under `options:` in the probe file's frontmatter (`options: {{{key}: "
            f"{shown}}}`); every other frontmatter key but id, type and options is truth"
        )
    return problem(
        path,
        kind="truth_unclaimed",
        message=f"{key!r} is an option of the probe's type, written where the probe reads "
        "truth: no sensor reads it there and the probe never sees it",
        fix=where,
        got=key,
    )


def _few(experiment: Experiment, probes: ProbeSet | None) -> list[Problem]:
    """Warn of a claim about probes like these made on few of them."""
    count = len(probes.probes) if probes is not None else 0
    if experiment.covers == "these-probes" or count >= FEW_PROBES:
        return []
    return [
        problem(
            "covers",
            kind="few_probes",
            message=f"{count} probes stand for every probe like them: the interval will be wide, "
            "and one odd probe moves it",
            fix=f"add probes (about {FEW_PROBES} or more), or covers: these-probes",
            got=count,
        )
    ]


def _parity(experiment: Experiment, control: str | None) -> list[Problem]:
    """Warn when a variant differs from the control in more than one option: the effects of
    the differences cannot be told apart."""
    if control is None:
        return []
    base = experiment.subjects[control]
    base_options = {"type": base.type, **base.options}
    warnings: list[Problem] = []
    for name, subject in experiment.subjects.items():
        if name == control:
            continue
        options = {"type": subject.type, **subject.options}
        differing = sorted(
            key
            for key in base_options.keys() | options.keys()
            if base_options.get(key) != options.get(key)
        )
        if len(differing) > 1:
            warnings.append(
                problem(
                    f"subjects.{name}",
                    kind="subjects_differ_in",
                    message=f"{name} differs from the control {control} in {', '.join(differing)}; "
                    "a difference in the result cannot be attributed to one of them",
                    fix="change one option per variant, or accept the confound and say so in "
                    "the report",
                    got=differing,
                )
            )
    return warnings


def _unrunnable(design: Design, entries: Sequence[Entry], types: Types) -> list[Problem]:
    """A warning for each type in use whose adapter cannot be built here, and for an analysis
    this ix does not have."""
    warnings = [
        problem(
            where,
            kind="adapter_unbuildable",
            message=f"the adapter for {schema.short(name)} cannot be built here "
            f"({types.unusable[name]}): the experiment can be checked, planned and registered, "
            "and `ix run` would refuse it",
            fix="fix or uninstall the extension that registered it; `ix types` lists every "
            "adapter that cannot be used here, with why",
            got=schema.short(name),
        )
        for name, where in in_use(entries).items()
        if name in types.unusable
    ]
    unsupported = analysis_unsupported(design.analysis)
    if unsupported is not None:
        warnings.append(
            problem(
                "genre",
                kind="analysis_unimplemented",
                message=f"{unsupported}: `ix run` would refuse the experiment",
                fix="use a genre whose analysis is one of: " + ", ".join(sorted(ANALYSES)),
                allowed=sorted(ANALYSES),
                got=design.analysis.id,
            )
        )
    return warnings


def _refused(experiment: Experiment, genres: Genres, types: Types) -> list[Problem]:
    """A warning for each genre file that was refused, but the genre the experiment names (a
    problem already says why), and for each extension that did not load."""
    used = schema.url("genre", experiment.genre)
    warnings = [
        problem(
            "",
            kind="genre_rejected",
            message=f"genre file {name} was refused ({len(refused)} problem(s)) and is not among "
            "the genres",
            fix="`ix genres` shows why",
            source=refused[0].source,
        )
        for name, refused in genres.rejected.items()
        if name != used
    ]
    warnings += [
        problem(
            "",
            kind="extension_refused",
            message=f"extension {said} did not load, so what it registers is not here",
            fix="fix or uninstall it; `matrix catalog` lists each with why",
        )
        for said in types.quarantined
    ]
    return warnings


def _in_flight(
    experiment: Experiment,
    genre: Genre | None,
    entries: Sequence[Entry],
    instruments: Instruments,
) -> tuple[list[Problem], list[Problem]]:
    """Whether the trials may overlap at the width written: a problem naming every type in
    use whose ``overlap`` is ``forbidden``, every deciding metric that is ``contended`` and
    a genre that forbids overlap; and a warning naming each contended metric only
    reported."""
    width = experiment.trials_in_flight
    if width <= 1:
        return [], []
    used = {entry.of.name: entry for entry in reversed(entries)}
    blocking = [
        (
            (
                f"sensor {of.label}"
                if of.port == "sensor"
                else f"{of.port} {of.label} ({entry.where})"
            )
            + " forbids overlap",
            of.label,
        )
        for entry in reversed(used.values())
        if (of := entry.of).spec.overlap == "forbidden"
    ]
    deciding = [("primary", experiment.primary.metric)] if experiment.primary else []
    deciding += [
        (f"guardrails.{index}", guardrail.metric)
        for index, guardrail in enumerate(experiment.guardrails)
    ]
    contended = [name for name, metric in instruments.metrics.items() if metric.contended]
    blocking += [
        (f"metric {name} ({path}) is contended", name)
        for path, name in deciding
        if name in contended
    ]
    if genre is not None and genre.design.overlap == "forbidden":
        blocking.append((f"genre {genre.label} forbids overlap", genre.label))
    problems = []
    if blocking:
        problems.append(
            problem(
                "trials_in_flight",
                kind="trials_in_flight_refused",
                message=f"trials_in_flight {width} would overlap trials where that changes "
                "what is measured: " + "; ".join(said for said, _ in blocking),
                fix="trials_in_flight: 1 (blocked by "
                + ", ".join(dict.fromkeys(name for _, name in blocking))
                + "); or use only types that allow overlap, decide on uncontended metrics, "
                "in a genre that allows it (`ix types` gives each one's overlap)",
                got=width,
            )
        )
    reported = [name for name in contended if name not in {name for _, name in deciding}]
    warnings = []
    if reported and not blocking:
        warnings.append(
            problem(
                "trials_in_flight",
                kind="trials_in_flight_contended",
                message=f"at trials_in_flight {width}, the readings of "
                f"{', '.join(reported)} move with the trials beside each one: report them "
                "as read under that load",
                fix="trials_in_flight: 1 to read them alone; they decide nothing here, so "
                "the run may stay as it is",
                got=width,
            )
        )
    return problems, warnings


def check(experiment: Experiment, genres: Genres, types: Types, probes: ProbeSet | None) -> Checked:
    """Every problem with a loaded experiment. ``probes`` is None when they could not be
    read (the caller reports why). A type in use whose adapter cannot be built here is a
    warning, since the experiment is still a valid declaration."""
    genre, problems = _genre(experiment, genres)
    control: str | None = None
    roles_fit = False
    if genre is not None:
        _, control, role_problems = assign_roles(experiment, genre)
        roles_fit = not role_problems
        problems += role_problems
        problems += _against_genre(experiment, genre, probes)

    problems += unknown_types(experiment, types, probes)
    instruments = select_sensors(experiment, types, probes)
    found = entries(experiment, types, probes, instruments.sensors)
    problems += [one for entry in found for one in entry.problems]
    problems += _fit(experiment, types, probes)
    problems += instruments.problems
    overlapping, contended = _in_flight(experiment, genre, found, instruments)
    problems += overlapping
    problems += _decision(experiment, genre, instruments, probes)
    unbound, unfilled = _placeholders(experiment, types, probes)
    problems += unbound
    problems += _probes(experiment, probes, types, instruments)

    design = (
        resolve(experiment, genre, types, instruments, found)
        if genre is not None and roles_fit
        else None
    )
    warnings = _parity(experiment, control if genre and genre.role(CONTROL) else None)
    warnings += _few(experiment, probes)
    # Said of a valid experiment only: an invalid one cannot run for reasons already given.
    if not problems and design is not None:
        warnings += _unrunnable(design, found, types)
    warnings += unfilled
    warnings += contended
    warnings += _refused(experiment, genres, types)
    return Checked(
        problems=tuple(problems),
        warnings=tuple(warnings),
        genre=genre,
        design=design if not problems else None,
        entries=found,
    )


def validation(
    *,
    source: str,
    problems: tuple[Problem, ...],
    warnings: tuple[Problem, ...] = (),
    experiment: str = "",
    genre: Genre | None = None,
    complete: bool = True,
) -> Validation:
    return Validation(
        experiment=experiment,
        source=source,
        genre=schema.short(genre.name) if genre else "",
        genre_url=genre.name if genre else "",
        valid=not problems,
        complete=complete,
        problems=problems,
        warnings=warnings,
    )
