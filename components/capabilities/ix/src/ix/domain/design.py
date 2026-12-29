"""Resolution: an experiment, its genre and the types it names become one design.

The experiment says what its author chose; the genre supplies the rest; the types say which
sensor provides each metric, and what each option an entry leaves out is carried out with.
The design holds every value a run would use and, in ``provenance``, where each came from:
the ``experiment``, the ``genre``, ``ix`` (a rule of the core, the same under every genre),
the ``type`` (an option's default), or the ``runtime`` (an option whose value, left
out, is the runtime's own, which ix cannot know). It is what a registration freezes.

**An entry is addressed one way.** The design's ``defaults`` and the plan's provenance name
an entry by its key (:func:`subject_entry`, :func:`probe_entry`, :func:`sensor_entry`,
:data:`ENVIRONMENT`): ``subjects.<name>``, ``probes.<id>``, ``sensors.<type>``, unique where
the place validation names it is not (``sensors`` for every sensor ix chose).

**Metrics are provided, not asserted.** For each metric the experiment names, exactly one
sensor must provide it. A sensor the author lists under ``sensors:`` wins; otherwise ix
selects the one installed sensor that provides the metric and whose needs the subjects and
probes meet. None is ``metric_unprovided``; two are ``metric_ambiguous``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol

from pydantic import Field

from ix.domain import schema
from ix.domain.config import (
    Filled,
    Read,
    defaults,
    fill_options,
    left_out,
    left_to_runtime,
    merged,
    read,
    unfollowed,
)
from ix.domain.experiment import (
    STATISTICS,
    Covers,
    Guardrail,
    Level,
    Margin,
    MetricRef,
    Threshold,
    cells,
    default_estimator,
)
from ix.domain.genre import CONTROL, AnalysisRef, Calibration, Order, VerdictForm
from ix.domain.placeholders import placeholders
from ix.domain.problem import InvalidExperimentError, problem
from ix.domain.run import cell_key
from ix.domain.schema import Record
from ix.domain.types import Confusion, Metric

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from gnx.problems import Problem

    from ix.domain.experiment import (
        Experiment,
        ProbeConfig,
        ProbeSet,
    )
    from ix.domain.genre import Genre
    from ix.domain.run import Trial
    from ix.domain.types import AdapterType, Port, SensorSpec, Types

#: Where a resolved value came from.
Origin = Literal["experiment", "genre", "ix", "type", "runtime"]

#: The key of an experiment's environment.
ENVIRONMENT = "environment"


def subject_entry(name: str) -> str:
    """The key of the subject named ``name``."""
    return f"subjects.{name}"


def probe_entry(probe: str) -> str:
    """The key of the probe whose id is ``probe``."""
    return f"probes.{probe}"


def sensor_entry(type_url: str) -> str:
    """The key of the sensor of ``type_url``: a run uses one entry of each."""
    return f"sensors.{schema.short(type_url)}"


class SourcedValue(Record):
    """One resolved value of the design and where it came from (``origin``)."""

    path: str
    value: Level | None
    origin: Origin
    note: str = ""


class RoleAssignment(Record):
    """A subject and the role the genre gives it."""

    subject: str
    role: str
    type: str


class SelectedSensor(Record):
    """A sensor a run would use, the metrics it is there for, and who chose it (``origin``);
    and the confusion its type declares, which a report tabulates."""

    #: The sensor's type URL.
    type: str
    metrics: tuple[str, ...]
    options: dict[str, Any] = {}
    origin: Origin = "ix"
    confusion: Confusion | None = None

    @property
    def label(self) -> str:
        return schema.short(self.type)


class Design(Record):
    """Everything a run of the experiment would use, with nothing left to convention."""

    schema_: Literal["ix.v1.design"] = Field(default=schema.DESIGN, alias="schema")
    experiment: str
    #: The genre's type URL.
    genre: str
    roles: tuple[RoleAssignment, ...]
    #: The control subject, where the genre has that role.
    control: str | None = None
    #: The hypothesis, rendered from the genre: one sentence per variant.
    hypotheses: tuple[str, ...] = ()
    primary: MetricRef | None = None
    threshold: Threshold | None = None
    comparison: str | None = None
    margin: Margin | None = None
    guardrails: tuple[Guardrail, ...] = ()
    covers: Covers = "these-probes"
    #: The declaration of every metric the experiment names, from the sensor providing it.
    metrics: tuple[Metric, ...] = ()
    sensors: tuple[SelectedSensor, ...] = ()
    repeats: int
    seed: int
    #: How many trials a run carries out at once (the experiment's ``trials_in_flight``).
    trials_in_flight: int = 1
    order: Order
    calibration: Calibration
    analysis: AnalysisRef
    verdict_form: VerdictForm
    report: tuple[str, ...]
    #: The default of each option an entry leaves out, as its type declares it, by the
    #: entry's key (``probes.ask``: ``{timeout: 600s}``), and inside a mapping it writes that
    #: its type declares further (``environment``: ``{services: {api: {startup_timeout:
    #: 30s}}}``): what a run carries the entry out with besides what is written, and what a
    #: registration freezes.
    defaults: dict[str, Filled] = {}
    #: What one trial can leave behind for the next: each subject not started for each trial,
    #: and an environment, brought up once for the run. Trials are independent only without any.
    shared: tuple[str, ...] = ()
    provenance: tuple[SourcedValue, ...] = ()

    def metric(self, name: str) -> Metric | None:
        return next((metric for metric in self.metrics if metric.name == name), None)

    def units(self, probes: int) -> int:
        """The units of evidence a cell of ``probes`` probes gives the claim: a block each, or a
        probe each where the claim covers probes like these."""
        return self.repeats * probes if self.covers == "these-probes" else probes

    def options(self, entry: str, written: Mapping[str, Any]) -> dict[str, Any]:
        """The options of the entry keyed ``entry`` as a run carries it out: ``written``,
        with each default its type declares for what ``written`` leaves out, mapping by
        mapping."""
        return merged(self.defaults.get(entry, {}), written)


# --- roles -------------------------------------------------------------------------------


def _count(low: int, high: int | None) -> str:
    if high == low:
        return f"exactly {low}"
    return f"{low} or more" if high is None else f"{low} to {high}"


def assign_roles(
    experiment: Experiment, genre: Genre
) -> tuple[tuple[RoleAssignment, ...], str | None, list[Problem]]:
    """Give every subject its role. Returns the roles, the control's name, and what is wrong.

    The genre's ``control`` role goes to the subject ``control:`` names, or to the first
    subject. Every other subject takes the genre's other role.
    """
    problems: list[Problem] = []
    names = list(experiment.subjects)
    has_control = genre.role(CONTROL) is not None
    other = next((role.name for role in genre.roles if role.name != CONTROL), None)
    label = schema.short(genre.name)

    control: str | None = None
    if has_control:
        control = experiment.control or names[0]
        if control not in experiment.subjects:
            problems.append(
                problem(
                    "control",
                    kind="name_unknown",
                    message=f"control names {control!r}, which is not a subject",
                    allowed=names,
                    got=control,
                )
            )
            control = None
    elif experiment.control is not None:
        problems.append(
            problem(
                "control",
                kind="control_not_applicable",
                message=f"genre {label} has no control role; its roles are "
                f"{', '.join(role.name for role in genre.roles)}",
                fix="remove 'control', or use a genre that compares against a control",
                got=experiment.control,
            )
        )

    roles = tuple(
        RoleAssignment(
            subject=name,
            role=CONTROL if name == control else (other or CONTROL),
            type=experiment.subjects[name].type,
        )
        for name in names
    )

    for role in genre.roles:
        if role.name == CONTROL and has_control and control is None:
            continue  # already reported: the named control is not a subject
        count = sum(1 for assigned in roles if assigned.role == role.name)
        if count < role.min or (role.max is not None and count > role.max):
            problems.append(
                problem(
                    "subjects",
                    kind="genre_roles",
                    message=f"genre {label} needs {_count(role.min, role.max)} subject(s) in role "
                    f"{role.name!r}; {count} given ({len(names)} subject(s) in all)",
                    fix=f"give {_count(*genre.subject_bounds)} subject(s), or choose a genre "
                    f"that fits {len(names)}",
                    got=len(names),
                )
            )
    return roles, control, problems


# --- sensors and metrics -----------------------------------------------------------------


@dataclass(frozen=True)
class Instruments:
    """Which sensor provides each metric the experiment names, and what stood in the way."""

    sensors: tuple[SelectedSensor, ...]
    metrics: dict[str, Metric]
    problems: tuple[Problem, ...]


def named_metrics(experiment: Experiment) -> list[tuple[str, str]]:
    """(path, metric name) for every metric the experiment names, first mention first."""
    named: list[tuple[str, str]] = []
    if experiment.primary is not None:
        named.append(("primary.metric", experiment.primary.metric))
    named += [
        (f"guardrails.{index}.metric", guardrail.metric)
        for index, guardrail in enumerate(experiment.guardrails)
    ]
    named += [(f"metrics.{index}", metric.name) for index, metric in enumerate(experiment.metrics)]
    return named


type _Sensor = AdapterType[SensorSpec]
type _Choice = tuple[_Sensor, Origin, dict[str, Any]]


def _offered(experiment: Experiment, types: Types, probes: ProbeSet | None) -> set[str] | None:
    """The facets a sensor may need here: those every subject offers, and what any probe
    leaves behind. None while any type in play is unknown (that is reported where it is
    named)."""
    if probes is None:
        return None
    reached = [types.get("subject", subject.type) for subject in experiment.subjects.values()]
    applied = [types.get("probe", probe.type) for probe in probes.probes]
    if not all(reached) or not all(applied):
        return None
    offered = set.intersection(*(set(one.spec.offered) for one in reached if one))
    return offered | {facet for one in applied if one for facet in one.spec.offered}


def _fits(sensor: _Sensor, offered: set[str] | None) -> bool:
    return offered is None or set(sensor.spec.needs) <= offered


def _provides(sensor: _Sensor, metric: str) -> bool:
    return any(declared.name == metric for declared in sensor.spec.metrics)


def _listed(
    experiment: Experiment, types: Types, offered: set[str] | None
) -> tuple[list[tuple[int, _Sensor]], list[Problem]]:
    """The sensors the experiment lists under ``sensors:``, by position, and each that the
    subjects and probes cannot feed."""
    listed: list[tuple[int, _Sensor]] = []
    problems: list[Problem] = []
    for index, selection in enumerate(experiment.sensors):
        sensor = types.get("sensor", selection.type)
        if sensor is None:
            continue  # an unknown type is reported where it is named
        first = next((at for at, other in listed if other.name == sensor.name), None)
        if first is not None:
            # A run keeps one entry of each: a second would replace the first's options.
            problems.append(
                problem(
                    f"sensors.{index}.type",
                    kind="name_taken",
                    message=f"sensor {schema.short(sensor.name)} is listed at sensors.{first} "
                    "already; a run uses one entry of each sensor",
                    fix=f"keep one {schema.short(sensor.name)} entry: merge this one's options "
                    "into it, or remove it",
                    got=selection.type,
                )
            )
            continue
        listed.append((index, sensor))
        if not _fits(sensor, offered):
            lacking = sorted(set(sensor.spec.needs) - (offered or set()))
            problems.append(
                problem(
                    f"sensors.{index}.type",
                    kind="type_unfit",
                    message=f"sensor {schema.short(sensor.name)} needs {', '.join(lacking)}, which "
                    "the subjects and probes of this experiment do not offer "
                    f"(they offer: {', '.join(sorted(offered or ())) or 'nothing'})",
                    fix="remove this sensor, or use subjects and probes that offer "
                    f"{', '.join(lacking)} (`ix types` lists what each offers)",
                    got=selection.type,
                )
            )
    return listed, problems


def _chosen_by_ix(
    path: str, metric: str, types: Types, offered: set[str] | None
) -> tuple[_Choice | None, list[Problem]]:
    """The one installed sensor that provides ``metric`` and can be fed here."""
    installed = [sensor for sensor in types.of("sensor") if _provides(sensor, metric)]
    fitting = [sensor for sensor in installed if _fits(sensor, offered)]
    if len(fitting) == 1:
        return (fitting[0], "ix", {}), []
    if len(fitting) > 1:
        labels = [schema.short(sensor.name) for sensor in fitting]
        return None, [
            problem(
                path,
                kind="metric_ambiguous",
                message=f"metric {metric!r} is provided by {len(fitting)} sensors: "
                + ", ".join(labels),
                fix=f"say which: sensors: [{{type: {labels[0]}}}]",
                allowed=labels,
                got=metric,
            )
        ]
    return None, [_unprovided(path, metric, types, installed, offered)]


def _unprovided(
    path: str, metric: str, types: Types, installed: list[_Sensor], offered: set[str] | None
) -> Problem:
    available = sorted(
        {declared.name for sensor in types.of("sensor") if _fits(sensor, offered)
         for declared in sensor.spec.metrics}
    )  # fmt: skip
    if installed:
        sensor = installed[0]
        lacking = sorted(set(sensor.spec.needs) - (offered or set()))
        message = (
            f"metric {metric!r} comes from sensor {schema.short(sensor.name)}, which needs "
            f"{', '.join(lacking)}; the subjects and probes here do not offer that"
        )
    else:
        message = f"no installed sensor provides a metric named {metric!r}"
    return problem(
        path,
        kind="metric_unprovided",
        message=message,
        fix="name a metric a sensor provides here: "
        f"{', '.join(available) or '(none)'} (`ix types` lists them)",
        allowed=available,
        got=metric,
    )


def _choose(
    path: str,
    metric: str,
    experiment: Experiment,
    types: Types,
    listed: list[tuple[int, _Sensor]],
    offered: set[str] | None,
) -> tuple[_Choice | None, list[Problem]]:
    """The sensor that provides ``metric``: the one listed under ``sensors:`` that does,
    or else the one ix finds."""
    explicit = [(index, sensor) for index, sensor in listed if _provides(sensor, metric)]
    if len(explicit) == 1:
        ((index, sensor),) = explicit
        return (sensor, "experiment", dict(experiment.sensors[index].options)), []
    if len(explicit) > 1:
        return None, [
            problem(
                path,
                kind="metric_ambiguous",
                message=f"metric {metric!r} is provided by more than one sensor listed under "
                "'sensors'",
                fix=f"list only one sensor that provides {metric!r}",
                allowed=[schema.short(sensor.name) for _, sensor in explicit],
                got=metric,
            )
        ]
    return _chosen_by_ix(path, metric, types, offered)


def _declared(sensor: _Sensor, metric: str) -> Metric:
    return next(declared for declared in sensor.spec.metrics if declared.name == metric)


def _mismatches(experiment: Experiment, chosen: dict[str, _Choice]) -> list[Problem]:
    """Each unit, direction or shape the experiment expects of a metric that its sensor
    declares otherwise."""
    problems: list[Problem] = []
    for index, expected in enumerate(experiment.metrics):
        if expected.name not in chosen:
            continue
        sensor = chosen[expected.name][0]
        declared = _declared(sensor, expected.name)
        for field in ("unit", "direction", "shape"):
            stated = getattr(expected, field)
            actual = getattr(declared, field)
            if stated is not None and stated != actual:
                problems.append(
                    problem(
                        f"metrics.{index}.{field}",
                        kind="metric_mismatch",
                        message=f"{expected.name} is expected with {field} {stated!r}; sensor "
                        f"{schema.short(sensor.name)} provides it with {field} {actual!r}",
                        fix=f"{field}: {actual}" if actual else f"remove {field!r}",
                        allowed=[actual] if actual else [],
                        got=stated,
                    )
                )
    return problems


def _selected(
    experiment: Experiment, listed: list[tuple[int, _Sensor]], chosen: dict[str, _Choice]
) -> tuple[SelectedSensor, ...]:
    """Each sensor a run would use: every listed one, even when no decision reads it, and
    every one chosen for a metric; each reading every metric it declares a flag for."""
    used = {sensor.name: sensor for _, sensor in listed}
    used |= {sensor.name: sensor for sensor, _, _ in chosen.values()}
    by_sensor = {
        sensor.name: SelectedSensor(
            type=sensor.name,
            metrics=(),
            options=dict(experiment.sensors[index].options),
            origin="experiment",
            confusion=sensor.spec.confusion,
        )
        for index, sensor in listed
    }
    for metric, (sensor, origin, options) in chosen.items():
        current = by_sensor.get(sensor.name)
        by_sensor[sensor.name] = SelectedSensor(
            type=sensor.name,
            metrics=(*(current.metrics if current else ()), metric),
            options=current.options if current else options,
            origin=current.origin if current else origin,
            confusion=sensor.spec.confusion,
        )
    for name, selected in list(by_sensor.items()):
        declared = used[name].spec.metrics
        flagged = [m.name for m in declared if m.flag and m.name not in selected.metrics]
        if flagged:
            by_sensor[name] = selected.model_copy(update={"metrics": (*selected.metrics, *flagged)})
    return tuple(by_sensor.values())


def select_sensors(experiment: Experiment, types: Types, probes: ProbeSet | None) -> Instruments:
    """Resolve every named metric to the one sensor that provides it."""
    offered = _offered(experiment, types, probes)
    listed, problems = _listed(experiment, types, offered)
    chosen: dict[str, _Choice] = {}
    for path, metric in named_metrics(experiment):
        if metric in chosen:
            continue
        choice, found = _choose(path, metric, experiment, types, listed, offered)
        problems += found
        if choice is not None:
            chosen[metric] = choice
    problems += _mismatches(experiment, chosen)
    sensors = _selected(experiment, listed, chosen)
    declared = {metric: _declared(sensor, metric) for metric, (sensor, _, _) in chosen.items()}
    for _, sensor in listed:
        declared |= {m.name: m for m in sensor.spec.metrics if m.flag and m.name not in declared}
    for sensor, _, _ in chosen.values():
        declared |= {m.name: m for m in sensor.spec.metrics if m.flag and m.name not in declared}
    return Instruments(sensors=sensors, metrics=declared, problems=tuple(problems))


# --- entries ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Configured:
    """An entry's options as some of its trials carry them out, as far as is known before one
    starts, read as its config."""

    read: Read
    #: Those trials, each by its cell's key and its subject.
    trials: frozenset[tuple[str, str]]


@dataclass(frozen=True)
class Entry:
    """One entry a run carries out: its key (see the module docstring), where it is written
    as validation names it (``probes.0`` for a probe written inline, ``sensors`` for one ix
    chose), its type and its options as written."""

    key: str
    where: str
    of: AdapterType[Any]
    options: Mapping[str, Any]
    #: Its options as each of its trials carries them out: each default filled in, and, for a
    #: subject and a probe, the cell's levels and, for a probe, the subject's options.
    configured: tuple[Configured, ...] = ()
    #: What is wrong with its options, each problem once.
    problems: tuple[Problem, ...] = ()
    #: The metrics the experiment reads from it, for a sensor.
    metrics: tuple[str, ...] = ()

    @property
    def configs(self) -> tuple[Any, ...]:
        """Each config its trials have that can be read."""
        return tuple(one.read.config for one in self.configured if one.read.config is not None)

    @property
    def waits(self) -> tuple[str, ...]:
        """Its options that hold a placeholder only a trial fills."""
        return tuple(dict.fromkeys(name for one in self.configured for name in one.read.waits))


type _Written = tuple[str, str, Port, str, Mapping[str, Any]]


def _written(
    experiment: Experiment, probes: ProbeSet | None, sensors: Sequence[SelectedSensor]
) -> list[_Written]:
    """Each entry's key, place, port, type and options as written: the environment, each
    subject, each probe (none while ``probes`` is unknown) and each of ``sensors``."""
    inline = bool(experiment.probes)
    listed = {
        schema.url("sensor", entry.type): index for index, entry in enumerate(experiment.sensors)
    }
    environment = experiment.environment
    return [
        (ENVIRONMENT, ENVIRONMENT, "environment", environment.type, environment.options),
        *(
            (subject_entry(name), f"subjects.{name}", "subject", subject.type, subject.options)
            for name, subject in experiment.subjects.items()
        ),
        *(
            (
                probe_entry(probe.id),
                f"probes.{index if inline else probe.id}",
                "probe",
                probe.type,
                probe.options,
            )
            for index, probe in enumerate(probes.probes if probes is not None else ())
        ),
        *(
            (
                sensor_entry(sensor.type),
                f"sensors.{at}" if at is not None else "sensors",
                "sensor",
                sensor.type,
                sensor.options,
            )
            for sensor in sensors
            for at in [listed.get(schema.url("sensor", sensor.type))]
        ),
    ]


def unknown_types(experiment: Experiment, types: Types, probes: ProbeSet | None) -> list[Problem]:
    """A problem for each type the experiment names that its port does not have, once however
    many entries name it."""
    listed = [SelectedSensor(type=one.type, metrics=()) for one in experiment.sensors]
    found: dict[tuple[str, str], Problem] = {}
    for _, where, port, name, _ in _written(experiment, probes, listed):
        if types.get(port, name) is not None or (port, name) in found:
            continue
        said = types.unusable.get(schema.url(port, name))
        lost = (
            f"; it may be one of an extension that failed to load ({'; '.join(types.quarantined)})"
        )
        found[port, name] = problem(
            f"{where}.type",
            kind="name_unknown",
            message=f"no {port} type named {name!r}"
            + (f" can be used here: {said}" if said else lost if types.quarantined else ""),
            allowed=types.names(port),
            got=name,
        )
    return list(found.values())


def entries(
    experiment: Experiment,
    types: Types,
    probes: ProbeSet | None,
    sensors: Sequence[SelectedSensor],
) -> tuple[Entry, ...]:
    """Every entry of a known type a run of the experiment carries out, with ``sensors`` the
    ones the design uses, each with its options read as every trial of it has them."""
    levels = {cell_key(cell): cell for cell in cells(experiment.factors)}
    everywhere = [(cell, name) for cell in levels for name in experiment.subjects]
    read_from = {sensor_entry(sensor.type): sensor.metrics for sensor in sensors}
    known: dict[tuple[str, str], dict[str, Any]] = {}
    found: list[Entry] = []
    for key, where, port, name, options in _written(experiment, probes, sensors):
        of = types.get(port, name)
        if of is None:
            continue  # an unknown type is reported where it is named
        carried = merged(defaults(of.config, options), options)
        # Each distinct filling once, with the trials that have it.
        filled: dict[str, tuple[dict[str, Any], list[tuple[str, str]]]] = {}
        whole = port in ("environment", "sensor")
        mine = [(c, s) for c, s in everywhere if port != "subject" or key == subject_entry(s)]
        for trial in mine if port == "subject" or (not whole and placeholders(carried)) else ():
            cell, subject = trial
            bound = {**known.get((cell, subject), {}), **levels[cell]}
            as_filled = fill_options(of.config, carried, bound, ahead=True)
            if port == "subject":
                known[trial] = as_filled
            filled.setdefault(repr(as_filled), (as_filled, []))[1].append(trial)
        given = filled.values() or [
            (carried if whole else fill_options(of.config, carried, {}, ahead=True), mine)
        ]
        configured = tuple(
            Configured(
                read(of.config, held, where, f"{port} {of.label}", whole=whole), frozenset(trials)
            )
            for held, trials in given
        )
        once: dict[tuple[str, str], Problem] = {}
        for one in [
            *unfollowed(of.config, options, where),
            *(one for each in configured for one in each.read.problems),
        ]:
            once.setdefault((one.path, one.kind), one)
        metrics = read_from.get(key, ())
        if where == "sensors":  # ix chose it, so there is nowhere yet to write what it lacks
            once = {at: _unlisted(one, of, metrics[0]) for at, one in once.items()}
        found.append(Entry(key, where, of, options, configured, tuple(once.values()), metrics))
    return tuple(found)


def _unlisted(one: Problem, sensor: _Sensor, metric: str) -> Problem:
    """``one``, a problem with the options of a ``sensor`` ix chose for ``metric``, as what to
    write under ``sensors``."""
    option = one.path.removeprefix("sensors.")
    _, end, choices = (one.fix or "").partition("; ")
    return problem(
        "sensors",
        kind=one.kind,
        message=f"metric {metric!r} comes from a sensor ix chose: {one.message}",
        fix=f"sensors: [{{type: {sensor.label}, {option}: <value>}}]{end}{choices}",
    )


def in_use(entries: Sequence[Entry]) -> dict[str, str]:
    """Each type a run of ``entries`` uses (its URL), with where it is first named."""
    found: dict[str, str] = {}
    for entry in entries:
        found.setdefault(entry.of.name, entry.where)
    return found


def trial_entries(trial: Trial, design: Design) -> frozenset[str]:
    """The keys of the entries one trial carries out: its subject, its probe, and every
    sensor the design uses (each reads every trial carried out)."""
    return frozenset(
        {
            subject_entry(trial.subject),
            probe_entry(trial.probe),
            *(sensor_entry(sensor.type) for sensor in design.sensors),
        }
    )


def carried_out(
    experiment: Experiment, design: Design, probes: Sequence[ProbeConfig]
) -> tuple[Experiment, Design, tuple[ProbeConfig, ...]]:
    """The experiment, its design and ``probes`` with every entry's options as a run carries
    them out (:meth:`Design.options`): its environment and subjects, the design's sensors, and
    each probe."""
    subjects = {
        name: subject.model_copy(
            update={"options": design.options(subject_entry(name), subject.options)}
        )
        for name, subject in experiment.subjects.items()
    }
    environment = experiment.environment.model_copy(
        update={"options": design.options(ENVIRONMENT, experiment.environment.options)}
    )
    sensors = tuple(
        sensor.model_copy(
            update={"options": design.options(sensor_entry(sensor.type), sensor.options)}
        )
        for sensor in design.sensors
    )
    return (
        experiment.model_copy(update={"subjects": subjects, "environment": environment}),
        design.model_copy(update={"sensors": sensors}),
        tuple(
            probe.model_copy(
                update={"options": design.options(probe_entry(probe.id), probe.options)}
            )
            for probe in probes
        ),
    )


# --- the hypothesis ----------------------------------------------------------------------


class Measured(Protocol):
    """What names a measure: a metric and the statistic of it (a primary, a guardrail, a
    decision)."""

    @property
    def metric(self) -> str: ...

    @property
    def statistic(self) -> str | None: ...


def metric_text(ref: Measured) -> str:
    """``ttfb p99``; a statistic of ``value`` (a boolean or a scalar) or ``rate`` (a count)
    adds nothing and is left out."""
    plain = ref.statistic in (None, "value", "rate")
    return ref.metric if plain else f"{ref.metric} {ref.statistic}"


def _hypotheses(experiment: Experiment, genre: Genre, design: Design) -> tuple[str, ...]:
    form = (
        genre.comparisons.get(design.comparison or "", "") if genre.comparisons else ""
    ) or genre.hypothesis_form
    if not form:
        return ()
    primary = design.metric(design.primary.metric) if design.primary else None
    shared = {
        "metric": metric_text(design.primary) if design.primary else "(no primary metric)",
        "margin": _margin_text(design.margin, primary) if design.margin else "(no margin)",
        "threshold": design.threshold.text() if design.threshold else "(no threshold)",
        "factors": " x ".join(experiment.factors) or "(no factors)",
    }
    other = next((role.name for role in genre.roles if role.name != CONTROL), None)
    players: list[str | None] = [a.subject for a in design.roles if a.role == other]
    sentences = []
    for player in players or [None]:
        values = dict(shared)
        if design.control is not None:
            values[CONTROL] = design.control
        if other and player:
            values[other] = player
        sentences.append(f"{form.format_map(_Blank(values))}, for {covers_text(design.covers)}")
    return tuple(sentences)


def covers_text(covers: Covers) -> str:
    """``these probes`` or ``probes like these``."""
    return covers.replace("-", " ")


def _margin_text(margin: Margin, metric: Metric | None) -> str:
    """The margin as a sentence says it: ``5%``, ``10pp``, or a bare number in the
    primary's unit (``3 ms``)."""
    if margin.basis == "absolute" and metric is not None and metric.unit:
        return f"{margin.value:g} {metric.unit}"
    return margin.text()


class _Blank(dict[str, str]):
    def __missing__(self, key: str) -> str:
        return f"({key})"


# --- resolve -----------------------------------------------------------------------------


def _derived_seed(experiment: Experiment) -> int:
    """A seed for an experiment that names none: fixed by its name, so a plan repeats."""
    return int(schema.digest(experiment.name)[:8], 16)


def _reductions(
    path: str, ref: MetricRef | Guardrail, metric: Metric | None, genre: Genre
) -> tuple[str | None, str | None, list[SourcedValue]]:
    """The statistic and estimator a decision on ``ref`` uses, and where each came from."""
    statistic, estimator = ref.statistic, ref.estimator
    sourced: list[SourcedValue] = []
    if statistic is not None:
        sourced.append(_from("experiment", path=f"{path}.statistic", value=statistic))
    elif metric is not None:
        statistic = STATISTICS[metric.shape][0]
        note = f"the first statistic of a {metric.shape}"
        sourced.append(_from("ix", path=f"{path}.statistic", value=statistic, note=note))
    if estimator is not None:
        sourced.append(_from("experiment", path=f"{path}.estimator", value=estimator))
    elif metric is not None and metric.shape in ("boolean", "count"):
        estimator = default_estimator(metric.shape)
        note = "booleans and counts combine as a rate"
        sourced.append(_from("ix", path=f"{path}.estimator", value=estimator, note=note))
    elif metric is not None:
        estimator = genre.design.estimator
        sourced.append(_from("genre", path=f"{path}.estimator", value=estimator))
    return statistic, estimator, sourced


def _from(origin: Origin, *, path: str, value: Level | None, note: str = "") -> SourcedValue:
    return SourcedValue(path=path, value=value, origin=origin, note=note)


def _leaves(filled: Filled, prefix: str) -> list[tuple[str, Level]]:
    """Each default of ``filled`` with its dotted path under ``prefix``."""
    found: list[tuple[str, Level]] = []
    for name, value in filled.items():
        if isinstance(value, dict):
            found += _leaves(value, f"{prefix}.{name}")
        else:
            found.append((f"{prefix}.{name}", value))
    return found


def _type_defaults(
    experiment: Experiment, entries: Sequence[Entry]
) -> tuple[dict[str, Filled], list[SourcedValue]]:
    """What each entry's type supplies for what it leaves out: the defaults, by the entry's
    key, and where each value came from, its type (at its dotted path, inside a mapping too) or
    its runtime (a subject's, for a probe or a sensor); and each option whose absence its type
    gives a meaning, from the type, with no value and the meaning as its note."""
    supplied: dict[str, Filled] = {}
    sourced: list[SourcedValue] = []
    subjects = [subject.options for subject in experiment.subjects.values()]
    for entry in entries:
        model = entry.of.config
        filled = defaults(model, entry.options)
        if filled:
            supplied[entry.key] = filled
        sourced += [
            _from("type", path=path, value=value, note=entry.of.name)
            for path, value in _leaves(filled, entry.key)
        ]
        sourced += [
            _from(
                "runtime",
                path=f"{entry.key}.{name}",
                value=None,
                note=f"left out, so {runtime or 'its runtime'} decides; ix does not know the value",
            )
            for name, runtime in left_to_runtime(model, entry.options, subjects).items()
        ]
        sourced += [
            _from("type", path=f"{entry.key}.{name}", value=None, note=f"{meaning} (default)")
            for name, meaning in left_out(model, entry.options).items()
        ]
    return supplied, sourced


@dataclass(frozen=True)
class _Settings:
    """The run's settings the experiment may leave to the genre or to ix."""

    repeats: int
    seed: int
    comparison: str | None
    sourced: tuple[SourcedValue, ...]


def _settings(experiment: Experiment, genre: Genre, control: str | None) -> _Settings:
    sourced: list[SourcedValue] = []
    if control is not None and experiment.control is not None:
        sourced.append(_from("experiment", path="control", value=control))
    elif control is not None:
        sourced.append(
            _from("ix", path="control", value=control, note="the first subject is the control")
        )

    repeats = experiment.repeats if experiment.repeats is not None else genre.design.repeats.default
    sourced.append(
        _from(
            "experiment" if experiment.repeats is not None else "genre",
            path="repeats",
            value=repeats,
        )
    )

    if experiment.seed is not None:
        seed = experiment.seed
        sourced.append(_from("experiment", path="seed", value=seed))
    else:
        seed = _derived_seed(experiment)
        note = "derived from the experiment's name; state seed: to pin it"
        sourced.append(_from("ix", path="seed", value=seed, note=note))

    if "trials_in_flight" in experiment.model_fields_set:
        sourced.append(
            _from("experiment", path="trials_in_flight", value=experiment.trials_in_flight)
        )
    else:
        note = "one trial at a time; state trials_in_flight: to carry more out at once"
        sourced.append(_from("ix", path="trials_in_flight", value=1, note=note))

    sourced.append(_from("genre", path="order", value=genre.design.order))
    sourced.append(_from("genre", path="calibration", value=genre.design.calibration))

    if "covers" in experiment.model_fields_set:
        fair = experiment.covers == "probes-like-these"
        note = "it rests on the probes being a fair sample, which ix cannot check" if fair else ""
        sourced.append(_from("experiment", path="covers", value=experiment.covers, note=note))
    else:
        note = "covers: probes-like-these claims more, and counts each probe once"
        sourced.append(_from("ix", path="covers", value=experiment.covers, note=note))

    comparison = experiment.comparison
    if comparison is not None:
        sourced.append(_from("experiment", path="comparison", value=comparison))
    elif genre.default_comparison is not None:
        comparison = genre.default_comparison
        sourced.append(_from("genre", path="comparison", value=comparison))
    return _Settings(repeats=repeats, seed=seed, comparison=comparison, sourced=tuple(sourced))


def _shared(experiment: Experiment, types: Types) -> tuple[str, ...]:
    """What the trials of a run share (:attr:`Design.shared`), as its types declare
    (``fresh``)."""
    found = [
        f"subject {name} ({subject.type})"
        for name, subject in experiment.subjects.items()
        if (of := types.get("subject", subject.type)) is not None and not of.spec.fresh
    ]
    environment = types.get("environment", experiment.environment.type)
    if environment is not None and not environment.spec.fresh:
        found.append(f"the environment ({experiment.environment.type})")
    return tuple(found)


def resolve(
    experiment: Experiment,
    genre: Genre,
    types: Types,
    instruments: Instruments,
    entries: Sequence[Entry],
) -> Design:
    """The design of ``experiment`` under ``genre``.

    Raises :class:`InvalidExperimentError` when the subjects cannot take the genre's roles.
    Other problems (a missing margin, an unprovided metric) do not stop resolution;
    ``validate`` reports them.
    """
    roles, control, problems = assign_roles(experiment, genre)
    if problems:
        raise InvalidExperimentError(
            f"{experiment.name}: the subjects do not fit genre {schema.short(genre.name)}",
            tuple(problems),
            fix="ix validate reports every problem with its fix",
        )
    settings = _settings(experiment, genre, control)
    provenance = list(settings.sourced)
    supplied, sourced_types = _type_defaults(experiment, entries)

    if experiment.margin is not None:
        # The genres supply no margin: it is always the author's, and the plan says so.
        note = (
            "the largest difference either way still counted as none"
            if settings.comparison == "equivalence"
            else "the largest loss still counted as no worse"
        ) + "; the person's decision, made before the run"
        provenance.append(
            _from("experiment", path="margin", value=experiment.margin.text(), note=note)
        )

    primary = experiment.primary
    if primary is not None:
        metric = instruments.metrics.get(primary.metric)
        statistic, estimator, sourced = _reductions("primary", primary, metric, genre)
        provenance += sourced
        primary = MetricRef(metric=primary.metric, statistic=statistic, estimator=estimator)

    guardrails = []
    for index, guardrail in enumerate(experiment.guardrails):
        metric = instruments.metrics.get(guardrail.metric)
        statistic, estimator, sourced = _reductions(f"guardrails.{index}", guardrail, metric, genre)
        provenance += sourced
        guardrails.append(
            guardrail.model_copy(update={"statistic": statistic, "estimator": estimator})
        )
    provenance += sourced_types

    design = Design(
        experiment=experiment.name,
        genre=genre.name,
        roles=roles,
        control=control,
        primary=primary,
        threshold=experiment.threshold,
        comparison=settings.comparison,
        margin=experiment.margin,
        guardrails=tuple(guardrails),
        covers=experiment.covers,
        metrics=tuple(instruments.metrics.values()),
        sensors=instruments.sensors,
        repeats=settings.repeats,
        seed=settings.seed,
        trials_in_flight=experiment.trials_in_flight,
        order=genre.design.order,
        calibration=genre.design.calibration,
        analysis=genre.analysis,
        verdict_form=genre.verdict_form,
        report=genre.report,
        defaults=supplied,
        shared=_shared(experiment, types),
        provenance=tuple(provenance),
    )
    return design.model_copy(update={"hypotheses": _hypotheses(experiment, genre, design)})
