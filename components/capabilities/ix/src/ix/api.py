"""The library API: thin functions over the composition root.

Each function takes a **source**: the path of an experiment file (or of a directory holding
``experiment.yaml``), or an :class:`~ix.Experiment` built in memory. They return versioned
document records; the command line prints the same records.

The root is built on first use, so importing ``ix`` wires nothing.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping
    from typing import Any

    from ix.composition import Root, Telemetry
    from ix.domain.design import Design
    from ix.domain.experiment import Experiment
    from ix.domain.genre import Genres
    from ix.domain.kind import Kinds
    from ix.domain.plan import Plan
    from ix.domain.problem import Validation
    from ix.domain.registration import Deviations, Registered
    from ix.domain.report import Report, Runs, Status

type PathLike = str | os.PathLike[str]
type Source = PathLike | Experiment


def _root() -> Root:
    from ix.composition import root

    return root()


def load(path: PathLike) -> Experiment:
    """The experiment at ``path`` as its file declares it.

    Raises :class:`InvalidExperimentError` (with every problem) when the file is not an
    experiment, and :class:`NotFoundError` when there is no file.
    """
    return _root().load(path)


def validate(source: Source, *, base: PathLike | None = None) -> Validation:
    """Every problem with the experiment. Runs nothing; never raises on a wrong experiment,
    only on a missing file.

    ``base`` is the directory relative paths resolve against when ``source`` is an
    experiment object (default: the current directory).
    """
    return _root().validate(source, base=base)


def resolve(source: Source, *, base: PathLike | None = None) -> Design:
    """The design: the experiment plus everything its genre and its kinds supply, each value
    with its source. Raises :class:`InvalidExperimentError` when the experiment is invalid."""
    return _root().design(source, base=base)


def plan(
    source: Source,
    *,
    base: PathLike | None = None,
    registration: PathLike | None = None,
    trials_in_flight: int | None = None,
) -> Plan:
    """What a run would do. Runs nothing and writes nothing.

    ``Plan.digest`` is stable against a comment, key order, a default written out, a
    reworded question, note or description, and a field a later ix adds with a default. It
    changes when a value a run would use changes, including one the genre supplied.

    ``registration`` names the registration file to compare with; for a path source it
    defaults to the file beside the experiment. Raises :class:`InvalidExperimentError` when
    the experiment is invalid.

    ``trials_in_flight`` plans the run :func:`run` would carry out given the same width in
    place of the file's: the plan's ``order`` and digest are at that width, and
    ``Plan.overridden`` notes the change. It is refused as that run would refuse it: below 1
    (:class:`UsageError`), and where the experiment's kinds, deciding metrics or genre
    forbid overlap (:class:`InvalidExperimentError`, problem ``trials_in_flight_refused``).
    A run that gives a verdict refuses the width as an override, so the run to try it is
    ``exploratory`` or ``dry_run``.
    """
    return _root().plan(
        source, base=base, registration=registration, trials_in_flight=trials_in_flight
    )


def register(
    source: Source,
    *,
    base: PathLike | None = None,
    registration: PathLike | None = None,
    amend: str | None = None,
) -> Registered:
    """Freeze the experiment's design in its registration file.

    Does nothing when the experiment is registered and unchanged. Raises
    :class:`RegistrationConflictError` when it has changed, unless ``amend`` gives the
    reason: then the new record replaces the old one and keeps it, with the reason, inside.
    An experiment object needs ``registration``: it has no file to register beside.
    """
    return _root().register(source, base=base, registration=registration, amend=amend)


def deviations(
    source: Source, *, base: PathLike | None = None, registration: PathLike | None = None
) -> Deviations:
    """How the experiment differs from its registration. Raises :class:`NotFoundError` when
    there is none."""
    return _root().deviations(source, base=base, registration=registration)


def run(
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
    """Run the experiment and return its report.

    A run starts the subjects, applies the probes and takes the measurements the experiment
    declares, one trial at a time unless the experiment writes ``trials_in_flight``, and
    records everything under ``<experiment directory>/.ix/runs/<run id>/``.

    Raises before anything starts: :class:`InvalidExperimentError`; :class:`ConfigError`
    when a kind the experiment names has no adapter, or something it requires of this host
    does not hold (:attr:`Plan.requirements` lists each beforehand, with whether it holds);
    :class:`UnregisteredError` when the experiment has no registration and neither
    ``exploratory`` nor ``dry_run`` is set. An exploratory run gives no verdict.

    ``dry_run`` runs the experiment as written with every subject on a stand-in (an agent
    session on matrix's ``mock`` runtime, replying with each probe's ``mock_response``) and
    the options only the real runtime takes set aside, each noted in ``Report.stood_in``. It
    is exploratory, calls no model, and checks the harness, never the subject: its report
    gives no verdict, and its findings are of the canned replies. A subject with no stand-in
    (a ``process``) is refused with :class:`ConfigError`. The environment has no stand-in: it
    is brought up for real (a ``compose`` stack's containers, a ``process`` environment's services).

    ``repeats`` runs a pilot with that many repeats in place of the file's, noted in
    ``Report.overridden``; only with ``exploratory`` or ``dry_run`` (else
    :class:`UsageError`: a run that gives a verdict is held to its registered design), and
    never below the genre's minimum (:class:`InvalidExperimentError`).
    ``trials_in_flight`` carries that many trials out at once in place of the file's width,
    noted in ``Report.overridden``; only with ``exploratory`` or ``dry_run`` (else
    :class:`UsageError`, as ``repeats`` is), at least 1 (else :class:`UsageError`), and
    refused where the experiment's kinds, deciding metrics or genre forbid overlap
    (:class:`InvalidExperimentError`, problem ``trials_in_flight_refused``).
    ``Report.best_case`` says when the run is too small for even every trial passing to
    show a pass rate's threshold. ``run_id`` names the run (letters, digits, ``.``, ``_``
    and ``-``); left out it is ``<experiment>-<UTC time>-<4 hex digits>``. An id a run is
    kept under already is refused (:class:`UsageError`): a run's record is never reopened.

    Once started, a run that is stopped (Ctrl-C, SIGTERM) or that fails still returns its
    report: ``Report.status`` says how it ended and ``Report.exit_code`` what a command
    should exit with.

    ``on_event(name, fields)`` is called with the run's progress events (``ix.trial.start``,
    ``ix.trial.end``, ...). They are telemetry and may be dropped; read results from the
    report. Blocking: it runs its own event loop, so call it from synchronous code.
    """
    return _root().run(
        source,
        exploratory=exploratory,
        dry_run=dry_run,
        repeats=repeats,
        trials_in_flight=trials_in_flight,
        base=base,
        registration=registration,
        run_id=run_id,
        on_event=on_event,
    )


def start(
    path: PathLike,
    *,
    exploratory: bool = False,
    dry_run: bool = False,
    repeats: int | None = None,
    trials_in_flight: int | None = None,
    run_id: str | None = None,
) -> Status:
    """Start the run of the experiment at ``path`` in a process of its own and return its
    :class:`Status` as soon as it has opened its record, without waiting for it to end: a
    long run outlasts the call that started it.

    It is refused before anything starts as :func:`run` refuses it, with the same errors,
    and ``path`` must be a file or a directory (not ``-``). The process is an ``ix run`` of
    the same experiment under ``Status.run``, in a session of its own: it records, stops and
    reports as a run in the foreground does, and what it writes to standard error is kept in
    ``Status.log``. One that has not opened its record within two minutes is stopped and
    :class:`ConfigError` raised. Follow it with :func:`status` or :func:`events`, stop it
    with :func:`stop`, and read its verdict with :func:`report` once it has ended.
    """
    return _root().start(
        path,
        exploratory=exploratory,
        dry_run=dry_run,
        repeats=repeats,
        trials_in_flight=trials_in_flight,
        run_id=run_id,
    )


def status(run: PathLike) -> Status:
    """Where a run stands: running, or completed, interrupted or failed; how many of its
    trials were carried out of those planned; the process writing it while it runs here.
    ``run`` is a run's directory, or an experiment, meaning its latest run. Read from the
    record alone, so it gives no verdict (:func:`report` does). A run whose process died is
    read as interrupted. Raises :class:`NotFoundError` when there is none."""
    return _root().status(run)


def events(run: PathLike, *, follow: bool = False) -> Iterator[dict[str, Any]]:
    """A run's events, oldest first, each a ``matrix.v1.event`` document (``name``, ``time``,
    ``component``, ``fields``, ...). They are telemetry and may be dropped: read results
    from the report. With ``follow`` it yields each event as it is written, and ends once
    the run has ended, however it ended (its process killed included); ``follow`` on a
    run still written on another host raises :class:`UsageError` at once, since its end
    cannot be seen from here. ``run`` is as :func:`status` takes it."""
    return _root().events(run, follow=follow)


def stop(run: PathLike) -> Status:
    """Ask a running run to stop, as Ctrl-C does: the trial in flight is stopped and kept as
    the harness's, everything the run started is released, and the record says
    ``interrupted``. Returns the run's status once it has ended, or after 30 seconds while
    it is still releasing what it started (``status`` still ``running``: ask again). A run
    that has ended is left as it is. Raises :class:`UsageError` for a run written on another
    host. ``run`` is as :func:`status` takes it."""
    return _root().stop(run)


def report(run: PathLike) -> Report:
    """The report of a run, computed again from its record. ``run`` is a run's directory, or
    an experiment (its file or directory), meaning its latest run. Works for a run in any
    state, one that was killed included. Raises :class:`NotFoundError` when there is none."""
    return _root().report(run)


def runs(source: PathLike | None = None) -> Runs:
    """The runs kept beside an experiment, oldest first; with no ``source``, those under the
    current directory."""
    return _root().runs(source)


def genres(lab: PathLike | None = None) -> Genres:
    """The installed genres, plus those in ``<lab>/genres``. Refused genre files are in
    ``Genres.rejected``."""
    return _root().genres(lab)


def kinds(lab: PathLike | None = None) -> Kinds:
    """The installed subject kinds, probe kinds, sensors and environment kinds, plus those
    in ``<lab>/kinds``. Refused kind files are in ``Kinds.rejected``."""
    return _root().kinds(lab)


def configure_telemetry() -> Telemetry:
    """Install the OpenTelemetry SDK so ix's spans (``ix.plan``, ``ix.run``, ``ix.trial``,
    ``ix.sensor``) and matrix's are exported, as the standard ``OTEL_*`` variables say; when
    they ask for nothing this does nothing. For a program's entry point (the ``ix`` command
    calls it), never for a library: the providers it installs are the process's own.

    Returns its ``warnings`` (export asked for in an install that cannot do it), which a
    command's documents carry, and ``shutdown()``, to call once the work is done.
    """
    return _root().configure_telemetry()


def skill(reference: str | None = None) -> str:
    """The skill an agent reads (what ix is for, a working example, the commands, the exit
    codes), or one of the references it lists; both generated from the installed genres and
    kinds. Raises :class:`~ix.UsageError` for a reference that does not exist."""
    return _root().skill(reference)
