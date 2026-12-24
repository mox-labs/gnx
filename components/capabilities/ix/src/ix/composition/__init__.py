"""Composition root: the only module that joins the use cases to concrete adapters.

Every adapter (subject, probe, sensor, environment) is resolved through the registry by
the type URL the experiment names, so an installed extension adds one without an edit here;
so is every runtime a session, a model call or a judge runs on, at matrix's
``agent-runtime`` or ``model-runtime`` point. A run's observers are the ones
matrix's config names for ix, resolved through the same registry. A genre is data, a file
registered at ``ix.genre`` or in a lab's own folder, and read, like the experiment and its
probes, through gnx's loader.

ix's settings (:class:`~ix.composition.settings.IxSettings`) are the ``ix:`` section of
matrix's config tiers, read once per root when first needed.

A source is an experiment file (or a directory holding ``experiment.yaml``), whose relative
paths resolve against its directory and whose registration is the file beside it; or an
:class:`~ix.domain.experiment.Experiment` built in memory, given a ``base`` and, to be
registered, a ``registration`` path. A run is kept in matrix's store under
``<experiment directory>/.ix/runs/<run id>/``, or under the settings' ``runs``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
import sys
import time
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import matrix
from gnx.errors import GnxError
from gnx.installed import distribution_of
from gnx.type_urls import check_type_url
from matrix import (
    Config,
    MatrixConfig,
    agent_runtime_type_url,
    default_registry,
    load_config,
    model_runtime_type_url,
    observer_type_url,
    store_type_url,
)

from ix.adapters._in.matrix_components import COMPOSITION, NEED
from ix.adapters._out import detached
from ix.adapters._out.documents import (
    STDIN_SOURCE,
    read_experiment,
    read_genres,
    read_probes,
)
from ix.adapters._out.gnx_errors import carried_over, converted
from ix.adapters._out.matrix_agents import SessionTable
from ix.adapters._out.matrix_process import MatrixLauncher
from ix.adapters._out.matrix_runs import EVENT_LOG, execute
from ix.adapters._out.matrix_runs import Runs as RunRecords
from ix.adapters._out.mutation import reading as mutant_reading
from ix.adapters._out.mutation import sample as mutant_sample
from ix.adapters._out.mutation.runner import SuiteConfig, suite_of
from ix.adapters._out.mutation.selection import MapUnreadableError, read_map
from ix.adapters._out.mutation.suite import SOURCE_INSTALL, TEST_SUITE
from ix.adapters._out.otel_tracing import OtelTracer, keep_spans
from ix.adapters._out.provenance import checkout, contents, installed
from ix.adapters._out.registration_file import RegistrationFile
from ix.application import experiments as use_cases
from ix.application import running
from ix.application import skill as skill_document
from ix.application.experiments import Examined, FolderProbes, Vocabulary
from ix.composition.settings import IxSettings
from ix.domain import schema
from ix.domain.config import NoOptions, read
from ix.domain.errors import ConfigError, IxError, NotFoundError, UsageError
from ix.domain.experiment import Experiment
from ix.domain.genre import Genres, genres
from ix.domain.plan import Work, required, work
from ix.domain.ports import ModelCalls, Preflight, Requirement, SpanReader, Traced
from ix.domain.problem import InvalidExperimentError
from ix.domain.provenance import Provenance, RuntimeOrigin, named_files
from ix.domain.report import Report, Runs, Status
from ix.domain.report import report as build_report
from ix.domain.report import summary as summarize
from ix.domain.run import schedule
from ix.domain.types import PORTS, AdapterType, Port, Types, types
from ix.extension import (
    AGENT_RUNTIME,
    GENRE,
    JUDGE_MODELS,
    LAUNCHER,
    MODEL_RUNTIME,
    MUTANT_SOURCE,
    MUTANT_SOURCES,
    POINTS,
    RUNTIMES,
    SESSIONS,
    MutantSource,
    Point,
)
from ix.extension import PORTS as HELD_TO

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence

    from gnx.problems import Problem
    from gnx.registry import Entry, Registry
    from matrix import ConstructStore
    from pydantic import BaseModel

    from ix.api import PathLike, Source
    from ix.application.running import Kit
    from ix.domain.config import Read
    from ix.domain.design import Design
    from ix.domain.design import Entry as ExperimentEntry
    from ix.domain.plan import Plan, Required
    from ix.domain.problem import Validation
    from ix.domain.registration import Deviations, Registered, Registration
    from ix.domain.report import RunSummary
    from ix.domain.run import Reading, RunManifest, RunRecord

#: The version of the distribution that installs ix (``gnx-sdk``'s, from its wheel);
#: ``0+unknown`` from a source tree that was never installed.
VERSION: str = getattr(distribution_of("ix"), "version", "0+unknown")


#: Where an experiment's runs are kept, relative to the experiment's directory, unless the
#: settings say where every run is kept.
RUNS_DIRECTORY = ".ix/runs"

#: The store each run is kept in, at matrix's ``store`` point: a directory of tables per
#: run, under the directory its config's ``root`` names, which is what ``ix report <run
#: directory>`` and ``ix runs`` read.
RUN_STORE = store_type_url("jsonl")

#: The packages whose distributions' installed versions each run records, by the
#: distribution's name (``gnx-sdk`` when one wheel installs both), besides those each installed
#: runtime declares it drives (its registry entry's ``drives``): ix names no runtime here.
RECORDED_VERSIONS = ("ix", "matrix")


def _distribution(package: str) -> tuple[str, str]:
    """The distribution that installs ``package`` and its version; ``package`` and ``not
    installed`` when no one distribution does."""
    found = distribution_of(package)
    return (found.name, found.version) if found is not None else (package, "not installed")


def driven_version(name: str) -> str:
    """The installed version of what a runtime drives: the distribution named ``name``, else
    the one that installs a package of that name (``hardline`` inside ``gnx-sdk``)."""
    found = installed(name)
    return found if found != "not installed" else _distribution(name)[1]


#: The settings a run reads, whose rungs it records: where runs are kept, the observers of a
#: run, and the named model runtimes an agent runtime that needs them is handed.
READ_SETTINGS = ("ix.runs", "matrix.observers", "matrix.model_runtimes")


def type_url_problem(name: str) -> str | None:
    """Why ``name`` is not a type URL under the registry's grammar; None when it is one.
    The one grammar ix holds a genre's name to."""
    try:
        check_type_url(name)
    except GnxError as error:
        return error.message
    return None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _run_id(experiment: str) -> str:
    """``<experiment>-<UTC time>-<4 hex digits>``: sorts by time, and two runs started in the
    same second do not collide."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{experiment}-{stamp}-{secrets.token_hex(2)}"


def load_settings() -> Config[IxSettings]:
    """The ``matrix:`` and ``ix:`` sections of matrix's config tiers, merged and validated.
    Raises :class:`ConfigError` with every problem, each naming its key and file."""
    try:
        config: Config[IxSettings] = load_config(client_type=IxSettings, client_key="ix")
    except GnxError as error:
        raise carried_over(
            "matrix's config for ix cannot be read",
            error,
            fix="fix each problem listed; `matrix config --tool ix --sources` shows which file "
            "set a value",
        ) from error
    return config


def _rungs(config: Config[IxSettings]) -> dict[str, str]:
    """Where each of :data:`READ_SETTINGS` was set: the file (each file that set part of a
    mapping, comma-separated), ``default`` when no tier set it, or ``given in code`` for
    settings a caller built rather than read from the tiers."""
    if not config.sources:
        return dict.fromkeys(READ_SETTINGS, "given in code")
    found: dict[str, str] = {}
    for key in READ_SETTINGS:
        files = dict.fromkeys(
            file
            for path, file in config.origins.items()
            if path == key or path.startswith(f"{key}.")
        )
        found[key] = ", ".join(files) or "default"
    return found


def _unsaid(record: logging.LogRecord) -> bool:
    """A filter that lets no record through."""
    return False


#: A runtime's name at each point, as its type URL; and what one is called in an error.
_RUNTIME_URLS: dict[str, Callable[[str], str]] = {
    AGENT_RUNTIME: agent_runtime_type_url,
    MODEL_RUNTIME: model_runtime_type_url,
}
_RUNTIME_NOUNS = {AGENT_RUNTIME: "agent runtime", MODEL_RUNTIME: "model runtime"}


class _Runtimes:
    """matrix's runtimes, built from the registry by name at its two points: an agent
    runtime is what a session and an agent judge run on, a model runtime what a model call
    and a model judge make their call on. Each is handed the ``cwd`` it runs in and, when it
    declares it needs them (``pydantic-ai`` does), the model runtimes matrix's config names
    under ``matrix.model_runtimes``, each built the first time one is asked for.

    ix says a runtime's ``warnings`` itself, once, in the plan and the report: while
    :meth:`listening`, those of each runtime built are kept. What a runtime logs on
    ``matrix.RUNTIME_LOGGER`` while ix builds it is therefore not let through, so a run of
    twenty sessions does not log the same warning twenty times, and ``--json`` keeps stderr
    to the error envelope."""

    def __init__(self, registry: Registry, settings: Callable[[], MatrixConfig]) -> None:
        self._registry = registry
        self._heard: list[Problem] | None = None
        self._named = _NamedModelRuntimes(self, settings)

    @contextmanager
    def listening(self) -> Iterator[list[Problem]]:
        """The warnings of the runtimes built inside the block, each once."""
        heard: list[Problem] = []
        self._heard = heard
        try:
            yield heard
        finally:
            self._heard = None

    def _entry(self, point: Point, name: str) -> Entry:
        try:
            return self._registry.entry(point, _RUNTIME_URLS[point](name))
        except GnxError as error:
            raise carried_over(f"no {_RUNTIME_NOUNS[point]} {name!r}", error) from error

    def build(
        self, point: Point, name: str, config: Mapping[str, Any], *, cwd: str | None = None
    ) -> Any:
        url = self._entry(point, name).type_url
        quiet = logging.getLogger(matrix.RUNTIME_LOGGER)
        quiet.addFilter(_unsaid)
        try:
            runtime = self._registry.create(
                point, url, config, needs={"cwd": cwd, "model_runtimes": self._named}
            )
        finally:
            quiet.removeFilter(_unsaid)
        if self._heard is not None and isinstance(runtime, matrix.SupportsWarnings):
            for found in runtime.warnings:
                if found not in self._heard:
                    self._heard.append(found)
        return runtime

    def stand_in(self, point: Point, name: str) -> bool:
        return matrix.stands_in(self._entry(point, name))

    def takes(self, point: Point, name: str) -> frozenset[str] | None:
        try:
            config = self._entry(point, name).config
        except IxError:
            return None
        return frozenset() if config is None else frozenset(config.model_fields)

    def drives(self, point: Point, name: str) -> dict[str, str]:
        return {d: driven_version(d) for d in self._entry(point, name).drives}

    def capabilities(
        self, point: Point, name: str, config: Mapping[str, Any]
    ) -> matrix.AgentCapabilities | None:
        try:
            entry = self._entry(point, name)
        except IxError:
            return None
        return matrix.agent_capabilities(entry, config)


class _NamedModelRuntimes(matrix.ModelRuntimes):
    """The model runtimes matrix's config names (``matrix.model_runtimes``), by name: the
    ``model_runtimes`` need, as composition hands it, each with the type URL and the
    distributions of the registry entry it is built from. Each is built through the registry
    when it is asked for, afresh each time, as every runtime ix builds is built per trial and
    not used again: an agent runtime built for one trial shares no model runtime with
    another's. Reading the names, or what one is built as, builds none."""

    def __init__(self, runtimes: _Runtimes, settings: Callable[[], MatrixConfig]) -> None:
        self._runtimes = runtimes
        self._settings = settings

    def __getitem__(self, name: str) -> Any:
        spec = self._settings().model_runtimes[name]  # KeyError: no such name
        return self._runtimes.build(MODEL_RUNTIME, spec.type, spec.options())

    def __iter__(self) -> Iterator[str]:
        return iter(self._settings().model_runtimes)

    def __len__(self) -> int:
        return len(self._settings().model_runtimes)

    def type_url(self, name: str) -> str:
        return self._entry(name).type_url

    def drives(self, name: str) -> tuple[str, ...]:
        return self._entry(name).drives

    def _entry(self, name: str) -> Entry:
        spec = self._settings().model_runtimes[name]  # KeyError: no such name
        return self._runtimes._entry(MODEL_RUNTIME, spec.type)


class _MutantSources:
    """The mutant sources installed at ix's ``ix.mutant-source`` point, through the
    registry: what the ``test-suite`` subject and ``ix mutants sample`` are handed."""

    def __init__(self, registry: Registry) -> None:
        self._registry = registry

    def names(self) -> tuple[str, ...]:
        return tuple(entry.type_url for entry in self._registry.entries(MUTANT_SOURCE))

    def source(self, name: str) -> MutantSource:
        if (MUTANT_SOURCE, name) not in self._registry:
            raise NotFoundError(
                f"no mutant source {name!r} is installed; installed: "
                f"{', '.join(self.names()) or 'none'}",
                fix="install the package that provides it, or name an installed one",
                details={"path": "--source", "value": name},
            )
        try:
            built: MutantSource = self._registry.create(MUTANT_SOURCE, name)
        except GnxError as error:
            raise ConfigError(
                f"the mutant source {name} cannot be built: {error.message}",
                fix="fix or uninstall the package that registered it",
                details={"value": name},
            ) from error
        return built

    def drives(self, name: str) -> dict[str, str]:
        entry = self._registry.entry(MUTANT_SOURCE, name)
        return {distribution: installed(distribution) for distribution in entry.drives}


class _JudgeModels:
    """Where a pydantic-evals judge evaluator's model comes from: pydantic-ai's ``Model`` over
    the matrix model runtime the experiment names (``matrix.pydantic_ai_model``), built from
    the experiment's ``runtime_options``, so the judge's calls go where every other model call
    of ix goes, under the same config, and never to pydantic-evals' default model; each is a
    row of the run's session table. Any model runtime serves. A stand-in runtime (``mock``)
    needs none of this: the sensor judges on pydantic-ai's ``TestModel``."""

    def __init__(self, runtimes: _Runtimes) -> None:
        self._runtimes = runtimes

    def model(self, runtime: str, model: str | None, config: Mapping[str, Any]) -> Any:
        built = self._runtimes.build(MODEL_RUNTIME, runtime, config)
        url = model_runtime_type_url(runtime)
        drives = tuple(self._runtimes.drives(MODEL_RUNTIME, runtime))
        try:
            return matrix.pydantic_ai_model(built, model, runtime_url=url, drives=drives)
        except GnxError as error:
            raise carried_over(f"model runtime {runtime!r} cannot judge", error) from error


@dataclass(frozen=True)
class Telemetry:
    """What :meth:`Root.configure_telemetry` installed: the warnings a command's documents
    carry, and how to flush and stop it."""

    warnings: tuple[Problem, ...]
    _handle: matrix.Telemetry | None = None

    def shutdown(self) -> None:
        if self._handle is not None:
            self._handle.shutdown()


def _require_width(trials_in_flight: int | None) -> None:
    """Refuse a width given in place of the experiment's that is below one trial at a time."""
    if trials_in_flight is not None and trials_in_flight < 1:
        raise UsageError(
            f"--trials-in-flight {trials_in_flight}: a run carries out at least one trial "
            "at a time",
            fix="--trials-in-flight 1, or leave it out for the experiment's own",
            details={"path": "--trials-in-flight", "value": trials_in_flight},
        )


@dataclass(frozen=True)
class _Opened:
    """A source, examined, with the vocabulary it was judged against and its registration
    file (None for an experiment object given no ``registration``)."""

    examined: Examined
    vocabulary: Vocabulary
    registration: RegistrationFile | None
    #: The directory the experiment's relative paths resolve against, and its runs live in.
    base: str


@dataclass(frozen=True)
class _Ready:
    """A run as it is about to start: where it is recorded, its prepared design and trials,
    the adapters that carry it out, and its manifest."""

    records: RunRecords
    prepared: running.Prepared
    kit: Kit
    manifest: RunManifest


#: How long ``ix stop`` waits for the run to end before it says the run is still stopping:
#: a trial in flight has ``GRACE_S`` to end, and most runs release what they started at once.
STOP_WAIT_S = 30.0


class Root:
    """The wired experiment model. Build one over another registry to bind other adapters,
    each registered first: a root closes the registry it is given. :func:`root` is the
    default, over every installed ``gnx.extensions`` extension that declares one of matrix's
    points or ix's.
    ``settings`` replaces what matrix's config tiers hold. ``run_store`` is the type URL of
    the store runs are kept in, built at matrix's ``store`` point: one whose config takes
    ``root``, the directory a run's directory is made in. ``tracer`` makes the spans of ix's
    own work; by default they go through the OpenTelemetry provider installed."""

    def __init__(
        self,
        *,
        registry: Registry | None = None,
        settings: Config[IxSettings] | None = None,
        version: str = VERSION,
        clock: Callable[[], str] = _now,
        run_id: Callable[[str], str] = _run_id,
        run_store: str = RUN_STORE,
        tracer: Traced | None = None,
    ) -> None:
        if registry is None:
            registry = default_registry(
                points={*matrix.MATRIX_POINTS, *POINTS.values(), GENRE, MUTANT_SOURCE}
            )
        self._registry = registry.close()
        self._config = settings
        self._version = version
        self._clock = clock
        self._run_id = run_id
        self._run_store = run_store
        self._tracer: Traced = OtelTracer(version) if tracer is None else tracer
        self._runtimes = _Runtimes(self._registry, lambda: self._settings().matrix)
        self._launcher = MatrixLauncher()
        self._supplies: dict[str, object] = {
            LAUNCHER: self._launcher,
            SESSIONS: SessionTable(),
            RUNTIMES: self._runtimes,
            JUDGE_MODELS: _JudgeModels(self._runtimes),
        }
        self._mutant_sources = _MutantSources(self._registry)
        self._supplies[MUTANT_SOURCES] = self._mutant_sources

    def _settings(self) -> Config[IxSettings]:
        if self._config is None:
            self._config = load_settings()
        return self._config

    # --- the adapters ---

    def _registered(self, name: str) -> Entry:
        """The registration of the adapter type ``name`` (a type URL)."""
        return self._registry.entry(POINTS[_port_of(name)], name)

    def _adapter(self, name: str, config: BaseModel) -> Any:
        """The adapter registered as ``name``, built with ``config`` and what it needs. Raises
        :class:`ConfigError` when its own code raises, building it, and when what it builds is not
        of its port's shape."""
        entry = self._registered(name)
        given = {need: self._supplies[need] for need in entry.needs}
        fix = f"fix or uninstall the extension that registered it ({entry.origin})"
        try:
            built = entry.build(*([config] if entry.config is not None else []), **given)
        except Exception as error:
            raise ConfigError(
                f"the adapter for {name} cannot be built here: {type(error).__name__}: {error}",
                fix=fix,
                details={"value": name},
            ) from error
        port = HELD_TO[_port_of(name)]
        if not isinstance(built, port):
            raise ConfigError(
                f"the adapter for {name} built a {type(built).__name__}, which is not a "
                f"{port.__name__}",
                fix=fix,
                details={"value": name},
            )
        return built

    def _build(self, name: str, config: BaseModel) -> Any:
        """:meth:`_adapter`, or None for one that needs what nothing here supplies: running the
        experiment says why."""
        return (
            self._adapter(name, config)
            if self._registered(name).needs <= self._supplies.keys()
            else None
        )

    # --- what an experiment may name ---

    def genres(self, lab: PathLike | None = None) -> Genres:
        """The installed genres, plus those in ``<lab>/genres``."""
        registered = {entry.type_url: entry.build for entry in self._registry.entries(GENRE)}
        files = read_genres(registered, None if lab is None else os.fspath(lab))
        return genres(files, grammar=type_url_problem)

    def types(self) -> Types:
        """The types installed: every adapter registered at one of ix's ports."""
        registered = [
            AdapterType[Any](
                name=entry.type_url,
                summary=entry.summary,
                config=entry.config or NoOptions,
                spec=entry.declares,
            )
            for port in PORTS
            for entry in self._registry.entries(POINTS[port])
        ]
        supplied = ", ".join(sorted(self._supplies))
        return types(
            registered,
            unsupplied={
                entry.type_url: f"{entry.origin} registers it as needing {', '.join(lacking)}, "
                f"and ix supplies {supplied}"
                for port in PORTS
                for entry in self._registry.entries(POINTS[port])
                if (lacking := sorted(entry.needs - self._supplies.keys()))
            },
            quarantined=tuple(
                f"{failure.extension} ({failure.origin}): {failure.error}"
                for failure in self._registry.failures()
            ),
        )

    def vocabulary(self, lab: PathLike | None = None) -> Vocabulary:
        return Vocabulary(genres=self.genres(lab), types=self.types())

    def skill(self, reference: str | None = None) -> str:
        return skill_document.render(
            self.genres(), self.types(), version=self._version, reference=reference
        )

    def configure_telemetry(self) -> Telemetry:
        """Install the OpenTelemetry SDK from the standard ``OTEL_*`` variables, through
        matrix, for an application's entry point (the ``ix`` command): a library never
        installs one. Its warnings (export asked for in an install that cannot do it) are
        what every document the command prints carries."""
        handle = matrix.configure_telemetry()
        return Telemetry(warnings=converted(handle.warnings), _handle=handle)

    # --- opening a source ---

    def _folder(self, experiment: Experiment, base: str) -> FolderProbes | None:
        """What the probes folder beside an experiment holds, when it writes no probes
        inline."""
        if experiment.probes:
            return None
        read = read_probes(base)
        probes = None if read.probes is None else tuple(probe.config() for probe in read.probes)
        return FolderProbes(location=read.location, probes=probes, problems=read.problems)

    def _open(
        self,
        source: Source,
        *,
        base: PathLike | None = None,
        registration: PathLike | None = None,
    ) -> _Opened:
        record = None if registration is None else RegistrationFile(os.fspath(registration))
        if isinstance(source, Experiment):
            vocabulary = self.vocabulary(base)
            directory = os.fspath(base) if base is not None else os.getcwd()
            examined = self._examine(source, vocabulary, base=directory)
            return _Opened(examined, vocabulary, record, directory)
        read = read_experiment(os.fspath(source))
        vocabulary = self.vocabulary(read.base)
        if read.experiment is None:
            examined = use_cases.unreadable(read.source, list(read.problems))
        else:
            examined = self._examine(
                read.experiment, vocabulary, base=read.base, source=read.source
            )
        beside = None if read.source == STDIN_SOURCE else RegistrationFile.beside(read.source)
        return _Opened(examined, vocabulary, record or beside, read.base)

    def _examine(
        self, experiment: Experiment, vocabulary: Vocabulary, *, base: str, source: str = ""
    ) -> Examined:
        """The experiment judged against the vocabulary, and by the adapters it would run
        on: what only an adapter can tell is wrong is a problem too."""
        examined = use_cases.examine(
            experiment, vocabulary, source=source, folder=self._folder(experiment, base)
        )
        absolute = str(Path(base).resolve())
        return use_cases.reviewed(examined, self._build, base=absolute)

    def _widened(self, opened: _Opened, trials_in_flight: int) -> tuple[Examined, str]:
        """The experiment as written at ``trials_in_flight`` in place of its own width, judged
        again, so a width that overlap would confound is refused as it would be written in
        the file; and the change, worded as the run's ``overridden`` notes it."""
        checked = use_cases.valid(opened.examined, "planned")
        widened = self._examine(
            checked.experiment.model_copy(update={"trials_in_flight": trials_in_flight}),
            opened.vocabulary,
            base=opened.base,
            source=opened.examined.source,
        )
        use_cases.require_valid(widened, f"planned with --trials-in-flight {trials_in_flight}")
        return widened, _width_change(trials_in_flight, checked.design.trials_in_flight)

    def _digested(self, examined: Examined, base: str) -> Examined:
        """``examined`` with what each file and folder its entries name holds: what registration
        freezes and a run is held to."""
        named = named_files(examined.entries)
        return replace(examined, contents=contents(named, str(Path(base).resolve())))

    def _provenance(self, directory: str) -> Provenance:
        """Where a run in ``directory`` runs from: the commit, the installed versions of ix,
        matrix and every distribution an installed runtime drives, every runtime installed at
        matrix's two runtime points with the distribution that registered it and those it
        drives, and the rung of each setting the run read."""
        runtimes = tuple(
            RuntimeOrigin(
                type_url=entry.type_url,
                distribution=distribution,
                version=version,
                drives=self._runtimes.drives(point, entry.type_url),
            )
            for point in (AGENT_RUNTIME, MODEL_RUNTIME)
            for entry in self._registry.entries(point)
            for distribution, version in [
                (entry.origin, "") if entry.origin == "(direct)" else _distribution(entry.origin)
            ]
        )
        versions = dict(_distribution(package) for package in RECORDED_VERSIONS)
        driven = {d for r in runtimes for d in r.drives}
        return checkout(directory).model_copy(
            update={
                "versions": dict(
                    sorted((versions | {d: driven_version(d) for d in driven}).items())
                ),
                "runtimes": runtimes,
                "settings": _rungs(self._settings()),
            }
        )

    def _stored(self, opened: _Opened) -> Registration | None:
        if opened.registration is None:
            return None
        return use_cases.stored_registration(
            opened.registration.read(), opened.registration.location
        )

    # --- the use cases ---

    def load(self, path: PathLike) -> Experiment:
        examined = self._open(path).examined
        if examined.experiment is None:
            raise InvalidExperimentError(
                f"{examined.source} is not an experiment file "
                f"({len(examined.problems)} problem(s))",
                examined.problems,
                fix=f"ix validate {examined.source}",
                complete=examined.complete,
            )
        return examined.experiment

    def validate(self, source: Source, *, base: PathLike | None = None) -> Validation:
        return use_cases.validate(self._open(source, base=base).examined)

    def design(self, source: Source, *, base: PathLike | None = None) -> Design:
        return use_cases.design(self._open(source, base=base).examined)

    def plan(
        self,
        source: Source,
        *,
        base: PathLike | None = None,
        registration: PathLike | None = None,
        trials_in_flight: int | None = None,
    ) -> Plan:
        _require_width(trials_in_flight)
        with self._tracer.trace("ix.plan") as span:
            opened = self._open(source, base=base, registration=registration)
            # Check the experiment before the record: an invalid experiment is the first
            # thing to say, whatever state its registration is in.
            examined, overridden = opened.examined, tuple[str, ...]()
            if trials_in_flight is not None:
                examined, change = self._widened(opened, trials_in_flight)
                overridden = (change,)
            checked = use_cases.valid(examined, "planned")
            requirements, cautions = self._preflight(
                examined.entries, str(Path(opened.base).resolve())
            )
            made = use_cases.make_plan(
                self._digested(examined, opened.base),
                opened.vocabulary,
                self._stored(opened),
                location=opened.registration.location if opened.registration else "",
                requirements=requirements,
                work=self._work(examined.entries, checked),
                earlier=self._earlier(opened.base, checked.experiment.name),
            )
            made = made.model_copy(
                update={"warnings": (*made.warnings, *cautions), "overridden": overridden}
            )
            span.set(
                **{
                    "ix.experiment": made.experiment,
                    "ix.plan.digest": made.digest,
                    "ix.plan.trials": made.trials.total,
                    "ix.plan.runnable": made.runnable,
                }
            )
            return made

    def _earlier(self, base: str, experiment: str) -> Iterator[RunRecord]:
        """The runs of ``experiment`` kept beside it, latest first, each read when asked."""
        records = self._records(str(Path(base).resolve()))
        for record in records.records(latest_first=True):
            if record.manifest.experiment == experiment and record.status == "completed":
                yield record

    def register(
        self,
        source: Source,
        *,
        base: PathLike | None = None,
        registration: PathLike | None = None,
        amend: str | None = None,
    ) -> Registered:
        opened = self._open(source, base=base, registration=registration)
        if opened.registration is None:
            raise ConfigError(
                "an experiment built in memory or read from standard input has no file to "
                "register beside",
                fix="register the experiment's file; from the library, pass "
                "registration=<path of the registration file>",
            )
        if amend is not None and not amend.strip():
            raise ConfigError(
                "amending a registration needs a reason",
                fix='ix register <path> --amend --reason "<why the design changed>"',
                details={"path": "--reason", "value": amend},
            )
        use_cases.require_valid(opened.examined, "registered")
        outcome = use_cases.register(
            self._digested(opened.examined, opened.base),
            opened.vocabulary,
            self._stored(opened),
            location=opened.registration.location,
            now=self._clock(),
            version=self._version,
            amend_reason=amend,
        )
        if outcome.outcome != "unchanged":
            opened.registration.write(outcome.registration.document())
        return outcome.model_copy(update={"warnings": opened.examined.warnings})

    def deviations(
        self,
        source: Source,
        *,
        base: PathLike | None = None,
        registration: PathLike | None = None,
    ) -> Deviations:
        opened = self._open(source, base=base, registration=registration)
        use_cases.require_valid(opened.examined, "compared with its registration")
        return use_cases.find_deviations(
            self._digested(opened.examined, opened.base),
            opened.vocabulary,
            self._stored(opened),
            location=opened.registration.location if opened.registration else "",
        )

    # --- running ---

    def _preflight(
        self, entries: Iterable[ExperimentEntry], base: str
    ) -> tuple[tuple[Required, ...], tuple[Problem, ...]]:
        """What a run needs of this host, from the adapter of every entry that is a
        :class:`~ix.domain.ports.Preflight`, each checked now; and what the runtimes they build
        warn of (a permissive ``permission_mode``), each at
        ``<entry>.runtime_options.<option>``: an entry's runtime options are its runtime's
        config. Each distinct config its trials have is asked, so a factor on one option hides
        nothing."""
        found: list[tuple[str, Requirement]] = []
        cautions: list[Problem] = []
        for entry in entries:
            for one in entry.configured:
                with self._runtimes.listening() as heard:
                    needed = self._required(entry.of.name, one.read, base)
                found += [(entry.where, requirement) for requirement in needed]
                for caution in converted(heard):
                    moved = caution.model_copy(
                        update={"path": f"{entry.where}.runtime_options.{caution.path}"}
                    )
                    if moved not in cautions:
                        cautions.append(moved)
        return required(found), tuple(cautions)

    def _required(self, name: str, read: Read, base: str) -> Sequence[Requirement]:
        """What the adapter registered as ``name`` needs of this host to carry ``read`` out.
        Building one and asking it run an extension's own code, so what either raises is a
        requirement that does not hold, naming the adapter and its error: the plan says not
        runnable, and the run refuses to start, rather than either raising it. On a config that
        waits for its trial it says nothing: the plan lists the entry as one that does."""
        try:
            adapter = self._build(name, read.config)
            return adapter.requirements(base=base) if isinstance(adapter, Preflight) else ()
        except Exception as error:
            if read.waits:
                return ()
            return [
                Requirement(
                    need=f"the adapter for {name} checks what it needs of this host",
                    holds=False,
                    why=f"the adapter for {name} raised {type(error).__name__}: {error}",
                    fix="fix or uninstall the extension that registered it",
                )
            ]

    def _work(self, entries: Iterable[ExperimentEntry], checked: use_cases.Valid) -> Work:
        """The model calls a run would start, from the adapter of every entry that is a
        :class:`~ix.domain.ports.ModelCalls`, asked of each distinct config its trials have. An
        entry whose adapter may call a model (it needs matrix's runtimes or a judge's models)
        and is not one, or that raises counting, is not counted, and the work says so: counting
        runs an extension's own code."""
        counted: dict[str, tuple[str, dict[str, int]]] = {}
        uncounted: list[str] = []
        for entry in entries:
            by_cell: dict[str, int] = {}
            try:
                for one in entry.configured:
                    adapter = self._build(entry.of.name, one.read.config)
                    if not isinstance(adapter, ModelCalls):
                        break  # it calls none, may and does not say, or cannot be built here
                    calls = adapter.model_calls()
                    for cell, _ in one.trials:
                        by_cell[cell] = max(calls, by_cell.get(cell, 0))
            except Exception as error:
                why = f"its adapter raised {type(error).__name__}"
                if one.read.waits:
                    why = "it waits for its trial"
                uncounted.append(f"{entry.where} ({why})")
                continue
            if by_cell:
                counted[entry.key] = (entry.where, by_cell)
            elif adapter is not None and self._needs(entry.of.name) & {RUNTIMES, JUDGE_MODELS}:
                uncounted.append(f"{entry.where} (it does not say how many)")
        trials = schedule(checked.experiment, checked.design, checked.probes)
        return work(trials, checked.design, counted, uncounted)

    def _needs(self, name: str) -> frozenset[str]:
        """What the adapter registered as ``name`` (a type URL) is built with; nothing for a
        name nothing registered."""
        try:
            return self._registered(name).needs
        except (GnxError, KeyError):
            return frozenset()

    def _store(self, directory: str) -> ConstructStore:
        """The run store, built at matrix's ``store`` point to keep runs under
        ``directory``."""
        try:
            store: ConstructStore = self._registry.create(
                "store", self._run_store, {"root": directory}
            )
        except GnxError as error:
            raise carried_over(
                f"the run store {self._run_store} cannot keep runs under {directory}",
                error,
                fix="name a store whose config takes root, the directory runs are kept "
                "under (matrix's jsonl does)",
            ) from error
        return store

    def _records(self, base: str) -> RunRecords:
        """The runs of the experiment in the directory ``base``: under the settings' ``runs``,
        or ``.ix/runs`` beside it."""
        kept = self._settings().client.runs
        directory = kept if kept else str(Path(base).resolve() / RUNS_DIRECTORY)
        return RunRecords(directory, self._store(directory))

    def run(
        self,
        source: Source,
        *,
        exploratory: bool = False,
        dry_run: bool = False,
        repeats: int | None = None,
        trials_in_flight: int | None = None,
        base: PathLike | None = None,
        registration: PathLike | None = None,
        run_id: str | None = None,
        on_event: Callable[[str, Mapping[str, Any]], None] | None = None,
    ) -> Report:
        """Run the experiment and report what it found.

        Refuses before anything starts when the experiment is invalid, names an adapter that
        cannot be built here, or is unregistered and the run is neither ``exploratory`` nor a
        ``dry_run``; and ``repeats`` or ``trials_in_flight`` on a run that is neither
        (:class:`UsageError`, from :func:`~ix.application.running.prepare`, which holds that
        rule), since a gated run is held to the design its registration froze.
        ``trials_in_flight`` is refused too where the experiment's types, metrics or genre
        refuse overlap (its validation problem); ``run_id`` where a run of that id is kept
        already. Once it has started, whatever happens is in the record: a run that was
        stopped or that failed still returns its report, which says so.
        """
        ready = self._ready(
            source,
            exploratory=exploratory,
            dry_run=dry_run,
            repeats=repeats,
            trials_in_flight=trials_in_flight,
            base=base,
            registration=registration,
            run_id=run_id,
        )
        observers = self._settings().matrix.observers
        if _reads_spans(ready.kit):
            observers = _with_otel(observers)
            keep_spans()
        # A stop request (Ctrl-C, SIGTERM) arrives here as the cancellation it is, after
        # matrix stopped the trial in flight, released what was started and finished the
        # record. The report then says how far the run got.
        with suppress(KeyboardInterrupt, asyncio.CancelledError):
            asyncio.run(
                execute(
                    store=ready.records.store,
                    registry=self._registry,
                    config=MatrixConfig.model_validate({**COMPOSITION, "observers": observers}),
                    needs={NEED: ready.kit},
                    manifest=ready.manifest,
                    trials=ready.prepared.trials,
                    on_event=on_event,
                    tracer=self._tracer,
                )
            )
        return self._report(ready.records.record(ready.manifest.run))

    def start(
        self,
        path: PathLike,
        *,
        exploratory: bool = False,
        dry_run: bool = False,
        repeats: int | None = None,
        trials_in_flight: int | None = None,
        run_id: str | None = None,
    ) -> Status:
        """Start the run of the experiment at ``path`` as a process of its own and return
        its status once it has opened its record, without waiting for it to end. It is
        refused before anything starts exactly as :meth:`run` refuses it, and the child is
        an ``ix run`` of the same experiment under the same id, so it records, stops and
        reports as one in the foreground does."""
        if os.fspath(path) == "-":
            raise UsageError(
                "a detached run cannot read its experiment from standard input",
                fix="write the experiment to a file and start that",
                details={"path": "-"},
            )
        ready = self._ready(
            path,
            exploratory=exploratory,
            dry_run=dry_run,
            repeats=repeats,
            trials_in_flight=trials_in_flight,
            run_id=run_id,
        )
        run = ready.manifest.run
        flags = [
            *(["--exploratory"] if exploratory else []),
            *(["--dry-run"] if dry_run else []),
            *(["--repeats", str(repeats)] if repeats is not None else []),
            *(["--trials-in-flight", str(trials_in_flight)] if trials_in_flight else []),
        ]
        argv = [sys.executable, "-m", "ix", "run", str(Path(os.fspath(path)).resolve())]
        detached.start(
            [*argv, *flags, "--run-id", run, "--json"],
            log=ready.records.log(run),
            opened=lambda: ready.records.recorded(run),
        )
        return self._status(ready.records, run)

    def _ready(
        self,
        source: Source,
        *,
        exploratory: bool,
        dry_run: bool,
        repeats: int | None,
        trials_in_flight: int | None,
        base: PathLike | None = None,
        registration: PathLike | None = None,
        run_id: str | None = None,
    ) -> _Ready:
        """Everything a run checks and computes before it starts: every refusal it makes,
        the design it carries out, the adapters it carries it out with, and its manifest."""
        _require_width(trials_in_flight)
        opened = self._open(source, base=base, registration=registration)
        use_cases.require_valid(opened.examined, "run")
        directory = str(Path(opened.base).resolve())
        records = self._records(directory)
        if run_id is not None and records.taken(run_id):
            raise UsageError(
                f"a run {run_id!r} is kept already, in {records.root}; a run's record is never "
                "reopened",
                fix="give another --run-id, or leave it out for a new one",
                details={"path": records.root, "value": run_id},
            )
        stored, notes = self._stored(opened), None
        # The changes are computed here and judged by `prepare`, which holds the rule that a
        # run giving a verdict refuses them.
        written = use_cases.valid(opened.examined, "run")
        changed, overridden = written.experiment, list[running.Override]()
        if repeats is not None:
            changed = changed.model_copy(update={"repeats": repeats})
            note = f"repeats: {repeats} in place of {written.design.repeats} (--repeats: a pilot)"
            overridden.append(running.Override("--repeats", "repeats", repeats, note))
        if trials_in_flight is not None:
            changed = changed.model_copy(update={"trials_in_flight": trials_in_flight})
            note = _width_change(trials_in_flight, written.design.trials_in_flight)
            overridden.append(
                running.Override("--trials-in-flight", "trials_in_flight", trials_in_flight, note)
            )
        examined = opened.examined
        if overridden:
            examined = self._examine(
                changed, opened.vocabulary, base=opened.base, source=examined.source
            )
        if dry_run:
            use_cases.require_valid(examined, "dry run" + running.given(overridden))
            stood, notes = running.stand_in(examined, self._build)
            examined = self._examine(
                stood, opened.vocabulary, base=opened.base, source=examined.source
            )
            use_cases.require_valid(examined, "dry run on its stand-ins")
        prepared = running.prepare(
            self._digested(examined, directory),
            opened.vocabulary,
            stored,
            run=run_id or self._run_id(examined.name),
            base=directory,
            now=self._clock(),
            version=self._version,
            exploratory=exploratory,
            dry_run=notes,
            overridden=tuple(overridden),
        )
        requirements, cautions = self._preflight(examined.entries, directory)
        running.check_startable(requirements)
        warned = (*examined.warnings, *(c for c in cautions if c not in examined.warnings))
        manifest = prepared.manifest.model_copy(
            update={"warnings": warned, "provenance": self._provenance(directory)}
        )
        kit = self._kit(manifest, opened.vocabulary.types)
        return _Ready(records=records, prepared=prepared, kit=kit, manifest=manifest)

    def _kit(self, manifest: RunManifest, types: Types, *, reads_only: bool = False) -> Kit:
        return running.equip(
            running.setup_of(manifest),
            types,
            self._adapter,
            clock_ns=time.time_ns,
            tracer=self._tracer,
            reads_only=reads_only,
        )

    def _report(self, record: RunRecord) -> Report:
        readings, unread = self._derived_readings(record)
        return build_report(record, readings=readings, unread=unread)

    def _acts(self, sensors: Collection[str]) -> str:
        """What the adapters of ``sensors`` (type URLs) are handed that acts outside this
        process, said in words: matrix's runtimes or a judge's models (it may call a model),
        or a launcher (it starts processes: the experiment's graders, the agent's code).
        Empty when none is: those are the sensors a report may run."""
        needs = {sensor: self._needs(sensor) for sensor in sensors}

        def named(given: set[str]) -> str:
            return ", ".join(schema.short(s) for s in sorted(needs) if needs[s] & given)

        said = []
        if calling := named({RUNTIMES, JUDGE_MODELS}):
            said.append(f"{calling} may call a model")
        if starting := named({LAUNCHER}):
            said.append(f"{starting} starts processes")
        return "; ".join(said)

    def _derived_readings(self, record: RunRecord) -> tuple[list[Reading] | None, str]:
        """The readings of a run that ended before its sensors read its interactions, taken
        now from the stored tables and never written back; or None, and why they were not
        taken, when there are some to take. A report is a read: it calls no model and starts
        no process, so a run that used a sensor that may (a judge, ``outcome``,
        ``function-test``) is not read here at all, and neither is one whose sensor has no
        adapter here."""
        if not record.interactions or record.readings or record.status == "running":
            return None, ""
        setup = running.setup_of(record.manifest)
        sensors = {selected.type for selected in setup.design.sensors}
        again = (
            f"run the experiment again for its readings: ix run {record.manifest.base}; a run "
            "reads its interactions as it finishes"
        )
        installed_types = self.types()
        missing = sorted(sensors - (installed_types.types.keys() - installed_types.unusable.keys()))
        if missing:
            return None, f"no adapter here reads {', '.join(map(schema.short, missing))}: {again}"
        acts = self._acts(sensors)
        if acts:
            return None, f"{acts}, and a report does neither: {again}"
        derived = asyncio.run(
            running.sense(
                setup,
                self._kit(record.manifest, installed_types, reads_only=True),
                trials=record.trials,
                interactions=record.interactions,
            )
        )
        return derived or None, ""

    def _locate(self, target: PathLike) -> tuple[RunRecords, str | None, str]:
        """(records, run id or None, experiment name) for a run directory or an experiment."""
        path = Path(os.fspath(target))
        found = RunRecords.at(str(path), self._store) if path.is_dir() else None
        if found is not None:
            records, run = found
            return records, run, ""
        opened = self._open(target)
        return self._records(opened.base), None, opened.examined.name

    def report(self, target: PathLike) -> Report:
        """The report of a run: ``target`` is a run's directory, or an experiment (its file
        or directory), meaning its latest run."""
        records, run, record = self._run_of(target)
        return self._report(record or records.record(run))

    def status(self, target: PathLike) -> Status:
        """Where a run stands, read from its record alone: ``target`` is as :meth:`report`
        takes it."""
        records, run, _ = self._run_of(target)
        return self._status(records, run)

    def events(self, target: PathLike, *, follow: bool = False) -> Iterator[dict[str, Any]]:
        """A run's events, oldest first; with ``follow``, each as it is written, until the
        run ends however it ends. ``target`` is as :meth:`report` takes it."""
        records, run, _ = self._run_of(target)
        return records.events(run, follow=follow)

    def stop(self, target: PathLike) -> Status:
        """Ask a running run to stop, as Ctrl-C does, and return its status once it ended,
        or after :data:`STOP_WAIT_S` while it is still releasing what it started. A run that
        has ended is left as it is."""
        records, run, _ = self._run_of(target)
        records.stop(run, wait_s=STOP_WAIT_S)
        return self._status(records, run)

    def _run_of(self, target: PathLike) -> tuple[RunRecords, str, RunRecord | None]:
        """The runs ``target`` names a run of, that run's id, and its record where finding
        the run read it (an experiment's latest run), so it is read once: ``target`` is a
        run's directory, or an experiment, meaning its latest run."""
        records, run, experiment = self._locate(target)
        if run is not None:
            return records, run, None
        for record in records.records(latest_first=True):
            if not experiment or record.manifest.experiment == experiment:
                return records, record.run, record
        raise NotFoundError(
            f"{os.fspath(target)} has no runs in {records.root}",
            fix=f"ix run {os.fspath(target)}",
            details={"path": os.fspath(target)},
        )

    def _status(self, records: RunRecords, run: str) -> Status:
        # The writer first: reading it finishes the record of a run whose writer is gone, so
        # the record read after it says how that run ended.
        host, pid = records.writer(run)
        record = records.record(run)
        listed = RunRecords.summary(record)
        log = records.log(run)
        return Status(
            run=run,
            location=record.location,
            experiment=listed.experiment,
            status=record.status,
            mode=listed.mode,
            started_at=listed.started_at,
            ended_at=record.ended_at,
            planned=listed.planned,
            carried_out=listed.carried_out,
            pid=pid,
            host=host,
            events=f"{record.location}/{EVENT_LOG}",
            log=str(log) if log.is_file() else "",
        )

    # --- mutation (provisional: ruling R2) ---

    def _test_suites(self, source: PathLike) -> tuple[str, list[mutant_sample.Sampled]]:
        """The experiment's directory, and each of its ``test-suite`` subjects with its options
        as carried out. Raises :class:`InvalidExperimentError` for a subject written wrong;
        no mutants yet is not wrong here."""
        opened = self._open(source)
        experiment = opened.examined.experiment
        if experiment is None:
            raise InvalidExperimentError(
                f"{opened.examined.source} is not an experiment file",
                opened.examined.problems,
                fix=f"ix validate {opened.examined.source}",
                complete=opened.examined.complete,
            )
        subjects = []
        for entry in opened.examined.entries:
            if entry.of.config is not SuiteConfig:
                continue
            where = entry.where
            wrong = [
                problem
                for problem in opened.examined.problems
                if (problem.path == where or problem.path.startswith(where + "."))
                and problem.kind != "probes_empty"
            ]
            if wrong:
                raise InvalidExperimentError(
                    f"{where} is not a suite ix can sample for ({len(wrong)} problem(s))",
                    tuple(wrong),
                    fix=f"ix validate {opened.examined.source}",
                )
            try:
                suite = suite_of(entry.configs[0], opened.base)
            except ValueError as error:
                raise ConfigError(
                    f"{where}: {error}", fix="correct the subject's options",
                    details={"path": where},
                ) from error  # fmt: skip
            name = entry.key.removeprefix("subjects.")
            subjects.append(mutant_sample.Sampled(name=name, suite=suite))
        return opened.base, subjects

    def mutants_sample(
        self,
        source: PathLike,
        *,
        n: int | None = None,
        seed: int | None = None,
        exclude: PathLike | None = None,
        mutant_source: str | None = None,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """Draw ``n`` mutants of the scope of the experiment's ``test-suite`` subjects and make
        each subject's selection map: the ``ix.v1.mutation-sample`` document. Raises
        :class:`ConfigError` when it cannot, before anything is written."""
        base, subjects = self._test_suites(source)
        chosen = self._chosen_source(mutant_source)
        try:
            return asyncio.run(
                mutant_sample.sample(
                    self._launcher,
                    subjects,
                    experiment=Path(base).resolve(),
                    source=self._mutant_sources.source(chosen),
                    source_name=chosen,
                    source_drives=self._mutant_sources.drives(chosen),
                    settings=mutant_sample.Settings.of(n=n, seed=seed, timeout_s=timeout_s),
                    ix_version=VERSION,
                    exclude=None if exclude is None else Path(os.fspath(exclude)).resolve(),
                )
            )
        except mutant_sample.SampleRefusedError as refused:
            raise ConfigError(str(refused), fix=refused.fix) from refused

    def mutants_map(self, source: PathLike, *, timeout_s: float | None = None) -> dict[str, Any]:
        """Make the selection map of each of the experiment's ``test-suite`` subjects and
        nothing else, for mutant probe files another tool wrote: the ``ix.v1.mutation-maps``
        document. Needs no mutant source. Raises :class:`ConfigError` when it cannot."""
        _, subjects = self._test_suites(source)
        settings = mutant_sample.Settings.of(n=None, seed=None, timeout_s=timeout_s)
        try:
            return asyncio.run(
                mutant_sample.map_suites(
                    self._launcher, subjects, settings=settings, ix_version=VERSION
                )
            )
        except mutant_sample.SampleRefusedError as refused:
            raise ConfigError(str(refused), fix=refused.fix) from refused

    def _chosen_source(self, named: str | None) -> str:
        """The mutant source a sample is drawn with: the one named, or the one installed."""
        installed_sources = self._mutant_sources.names()
        if named is not None:
            return named
        if not installed_sources:
            raise ConfigError(
                "no mutant source is installed, so there is nothing to draw mutants from",
                fix=f"{SOURCE_INSTALL}. Or write the probe files of type mutant with another "
                "tool and run `ix mutants map`, which needs no source",
                details={"path": "--source"},
            )
        if len(installed_sources) > 1:
            raise ConfigError(
                f"{len(installed_sources)} mutant sources are installed: "
                f"{', '.join(installed_sources)}",
                fix="name one with --source",
                details={"path": "--source"},
            )
        return installed_sources[0]

    def mutants_read(self, target: PathLike, *, every: bool = False) -> dict[str, Any]:
        """The survivors of a mutation run and its pruning candidates: the
        ``ix.v1.mutants-reading`` document. ``target`` is as :meth:`report` takes it."""
        records, run, found = self._run_of(target)
        record = found or records.record(run)
        manifest = record.manifest
        experiment = Experiment.model_validate(manifest.declared)
        probes = {
            str(probe.get("id", "")): dict(probe.get("options") or {}) for probe in manifest.probes
        }
        of_probe = {trial.seq: trial.probe for trial in record.trials}
        trials = [
            mutant_reading.TrialRead(
                probe=of_probe.get(interaction.seq, interaction.probe),
                subject=interaction.subject,
                role=interaction.role,
                outcome=None if interaction.failure else interaction.observations.get("outcome"),
                reason="" if interaction.failure is None else interaction.failure.reason,
            )
            for interaction in record.interactions
        ]
        maps: dict[str, dict[str, Any] | None] = {}
        deselected: dict[str, tuple[str, ...]] = {}
        pruned = None
        for assigned in manifest.design.get("roles", ()):
            name, role = str(assigned.get("subject")), str(assigned.get("role"))
            subject = experiment.subjects.get(name)
            if subject is None or schema.url("subject", subject.type) != TEST_SUITE:
                continue
            suite = read(SuiteConfig, subject.options, f"subjects.{name}", "subject test-suite")
            if suite.config is None:
                continue  # another ix's, whose options this one does not have
            deselected[name] = suite.config.deselect
            maps[name] = _map_of(Path(manifest.base, suite.config.map))
            if role in ("subject", "control") and pruned is None:
                pruned = name
        return mutant_reading.read(
            trials,
            probes,
            maps,
            deselected,
            run=record.run,
            experiment=manifest.experiment,
            pruned=pruned,
            every=every,
        )

    def runs(self, target: PathLike | None = None) -> Runs:
        """The runs kept beside an experiment, oldest first. ``target`` is the experiment
        (its file or directory); with none, every experiment's runs under the current
        directory (each ``.ix/runs`` of an experiment at most :data:`RUNS_DEPTH`
        directories below it), or under the settings' ``runs``."""
        if target is not None:
            records, _, experiment = self._locate(target)
            return Runs(location=records.root, runs=tuple(self._listed(records, experiment)))
        here = str(Path.cwd().resolve())
        kept = self._settings().client.runs
        places = [kept] if kept else _runs_under(here)
        found = [
            listed
            for place in places
            for listed in self._listed(RunRecords(place, self._store(place)), "")
        ]
        found.sort(key=lambda listed: (listed.started_at, listed.run))
        return Runs(location=kept or here, runs=tuple(found))

    def _listed(self, records: RunRecords, experiment: str) -> Iterator[RunSummary]:
        """Each run in ``records`` of ``experiment`` (of any, when empty), oldest first,
        each read once."""
        for record in records.records():
            if experiment and record.manifest.experiment != experiment:
                continue
            try:
                yield summarize(build_report(record))
            except IxError:
                yield RunRecords.summary(record)  # another ix's: its id, state and counts


def _port_of(name: str) -> Port:
    """The port a type URL names, which ix's own types all do (:meth:`AdapterType.refusal`)."""
    return cast("Port", schema.family_of(name))


def _map_of(path: Path) -> dict[str, Any] | None:
    """A mutation run's selection map, or None when it is no longer there to read."""
    try:
        return read_map(path)
    except MapUnreadableError:
        return None


def _width_change(given: int, written: int) -> str:
    """A width given in place of the experiment's, as a plan or a run notes it."""
    return f"trials_in_flight: {given} in place of {written} (--trials-in-flight)"


def _reads_spans(kit: Kit) -> bool:
    """Whether a sensor of the run reads the spans its trials leave: one that is a
    :class:`~ix.domain.ports.SpanReader` and says so."""
    return any(
        isinstance(sensor, SpanReader) and sensor.reads_spans() for sensor in kit.sensors.values()
    )


def _with_otel(observers: Sequence[Any]) -> tuple[Any, ...]:
    """The run's observers, with matrix's ``otel`` among them: the spans a sensor reads are
    the ones it reports. One the settings name already, with its options, is kept as it is."""
    otel = observer_type_url("otel")
    named = {
        observer_type_url(entry if isinstance(entry, str) else entry.type) for entry in observers
    }
    return tuple(observers) if otel in named else (*observers, "otel")


#: How many directories below the current one ``ix runs`` looks for an experiment's runs.
RUNS_DEPTH = 6


def _runs_under(directory: str) -> list[str]:
    """Every ``.ix/runs`` directory of an experiment directory at or below ``directory``, at
    most :data:`RUNS_DEPTH` directories down, in path order. A hidden directory other than
    ``.ix``, and ``node_modules``, are not entered."""
    found: list[str] = []
    top = Path(directory)
    for at, folders, _ in os.walk(directory):
        if os.path.basename(at) == ".ix":
            if "runs" in folders:
                found.append(os.path.join(at, "runs"))
            folders[:] = []
            continue
        deepest = len(Path(at).relative_to(top).parts) >= RUNS_DEPTH
        folders[:] = sorted(
            name for name in folders
            if name == ".ix"
            or not (deepest or name.startswith(".") or name == "node_modules")
        )  # fmt: skip
    return found


_DEFAULT: Root | None = None


def root() -> Root:
    """The root the library functions and the ``ix`` command run on: the one :func:`using`
    chose, or else the default wiring: the installed genres, every adapter in the registry, and the
    registration file beside the experiment."""
    global _DEFAULT  # noqa: PLW0603
    if _DEFAULT is None:
        _DEFAULT = Root()
    return _DEFAULT


@contextmanager
def using(chosen: Root) -> Iterator[Root]:
    """Run the library functions and the ``ix`` command on ``chosen`` while the block runs
    (a program's own registry, a test's scripted runtimes), and on the root they ran on
    before once it ends."""
    global _DEFAULT  # noqa: PLW0603
    before, _DEFAULT = _DEFAULT, chosen
    try:
        yield chosen
    finally:
        _DEFAULT = before
