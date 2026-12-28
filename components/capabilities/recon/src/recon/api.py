"""The library API: ``open()``, and thin functions over a default session.

``open(root, extensions=, landing=)`` gives a session, :class:`~recon.Recon`, whose
``collection`` and ``observation`` are the two layers' operations. Each function below is one
of them, run over the default session of its ``root``: opened on the first call for that
project and kept, so importing ``recon`` wires nothing, and a call sees the environment of
that moment. Each returns a versioned document (``recon.v1.<shape>``) whose ``document()`` is
what the command line prints under ``--json``, or raises a :class:`~recon.ReconError` whose
``kind`` says what to do next. Missions live under ``<root>/.recon/``: ``root`` is the project,
by default the git root of the working directory (or the working directory outside a
repository), and a ``local`` source's relative ``url`` is relative to it too, so a caller need
not change directory. A config is the mission's own, a file (``-``: standard input), or a value
(a ``ReconConfig`` or a mapping), which is never written as the mission's.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from recon.core.domain.archives import READ_MAX_BYTES, READ_MAX_RECORDS, WATCH_INTERVAL_S

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Iterator
    from datetime import datetime
    from pathlib import Path

    from gnx.problems import Problem

    from recon._registry import Register
    from recon.composition import Recon
    from recon.core.domain.archives import Store
    from recon.core.domain.documents import (
        Capture,
        ChangesSince,
        DeliverDocument,
        MissionDocument,
        PlanDocument,
        QueryRows,
        RecordsSince,
        ScheduleDocument,
        SchedulesDocument,
        SchemaDocument,
        StatusDocument,
        StreamDocument,
        SubscriptionDocument,
        SurveyDocument,
        TemplatesDocument,
        TickDocument,
        TypesDocument,
    )
    from recon.core.domain.missions import ConfigGiven
    from recon.core.domain.schedule import Platform
    from recon.core.domain.stream import Stop


def _root(project: Path | None) -> Recon:
    from recon.composition import default

    return default(project)


def open(  # noqa: A001 (the library's entry point)
    root: Path | None = None,
    *,
    extensions: Iterable[Register] = (),
    landing: Store | None = None,
) -> Recon:
    """recon opened over the project ``root`` (default: the git root of the working directory,
    or the working directory outside a repository): a session whose ``collection`` is the
    collect core's operations and whose ``observation`` is the observe layer's.
    ``extensions`` are in-process extensions, each ``register(registry)`` called with the
    session's registry to register at recon's points (``recon.collector``,
    ``recon.transform``) beside what is installed, under type URLs of their own (UsageError
    for one registered already); ``landing`` is where its acts land
    and are read back (default: the project's archive directory). Each call opens a session of
    its own."""
    from recon.composition import open_session

    return open_session(root, extensions=extensions, landing=landing)


def types(*, root: Path | None = None) -> TypesDocument:
    """Every collector type a mission may name, with its config's JSON Schema, how its records
    end and what it can do; every source kind; every transform. ``recon.v1.types``."""
    return _root(root).collection.types()


def schema() -> SchemaDocument:
    """The JSON Schema of a mission's config. ``recon.v1.mission-config``."""
    return _root(None).collection.schema()


def init(
    name: str,
    *,
    template: str | None = None,
    config: Path | None = None,
    replace: bool = False,
    root: Path | None = None,
) -> MissionDocument:
    """Create the mission ``name`` from a built-in template (default ``code-forensics``) or
    from the config file ``config``. ``recon.v1.mission``.

    Idempotent: a mission that already has this config is left as it is (``outcome:
    unchanged``). Raises ConflictError when it has a different one, unless ``replace``
    (``outcome: replaced``); a new mission's is ``created``."""
    return _root(root).collection.init(name, template=template, config=config, replace=replace)


def plan(
    name: str,
    *,
    config: ConfigGiven = None,
    replace: bool = False,
    stream: str | None = None,
    windows: int | None = None,
    until: datetime | None = None,
    forever: bool = False,
    interval: tuple[datetime, datetime] | None = None,
    rebase: Collection[str] = (),
    restart: Collection[str] = (),
    check: bool = False,
    root: Path | None = None,
) -> PlanDocument:
    """What ``survey`` would do, without doing it. ``recon.v1.plan``.

    Pure: writes nothing, and fetches, runs and connects to nothing. With ``check``, it also
    runs the preflight of each collector type that declares one, which the document's
    ``preflight`` names: an ``mcp`` run's server is started (or connected to) and asked for
    its tools, ``requirements`` says what was found, and ``runnable`` whether it all holds
    (None unchecked). ``config`` is a file to plan instead of the mission's own; ``replace``
    allows it to differ from the mission's config. Raises ConfigError listing every problem; its
    ``complete`` is false when more may follow their fixes. ``provenance`` says where each
    stream setting came from. With ``stream``, what :func:`stream` would do with
    ``windows``, ``until`` and ``forever``: refused as it would be, and ``provenance`` says
    how long the run is (``stream.windows``, one by default). A run of an entry with
    ``range:`` says the span it would ask for (``range``); ``interval``, ``rebase`` and
    ``restart`` are :func:`survey`'s."""
    return _root(root).observation.plan(
        name, config=config, replace=replace, stream=stream, windows=windows, until=until,
        forever=forever, interval=interval, rebase=rebase, restart=restart, check=check,
    )  # fmt: skip


def survey(
    name: str,
    *,
    config: ConfigGiven = None,
    replace: bool = False,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    interval: tuple[datetime, datetime] | None = None,
    rebase: Collection[str] = (),
    restart: Collection[str] = (),
    root: Path | None = None,
) -> SurveyDocument:
    """Plan, then collect every table into a new archive. ``recon.v1.survey``.

    Failed tables do not raise: the document says ``status: incomplete``, and
    :func:`survey_failure` turns it into the error to act on. ``on_event`` receives each
    table's outcome as it lands. An entry with ``range:`` asks for the source time after what
    its table committed; ``interval`` (``(start, end)``, each with its zone) asks every ranged
    entry for that span instead, a backfill that moves no checkpoint; ``rebase`` names outputs
    that go on from their checkpoint under a changed request, ``restart`` outputs that begin
    again from ``range.start`` (``recon --skill -r ranges``)."""
    return _root(root).observation.survey(
        name, config=config, replace=replace, on_event=on_event,
        interval=interval, rebase=rebase, restart=restart,
    )  # fmt: skip


def stream(
    name: str,
    stream: str,
    *,
    windows: int | None = None,
    until: datetime | None = None,
    forever: bool = False,
    config: ConfigGiven = None,
    replace: bool = False,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    stop: Stop | None = None,
    root: Path | None = None,
) -> StreamDocument:
    """Plan, then collect the mission's stream ``stream`` (a collector with ``window:``, or
    of a type whose records do not end, by its name, as ``read_since``, ``watch`` and
    ``query`` take ``stream=``) window after window, each sealed as an archive.
    ``recon.v1.stream``.

    It stops after ``windows`` windows, at ``until`` (a time with its zone), when its source
    ends, or when it is stopped: ``stop.ask()`` (a :class:`StreamStop`, safe from any thread
    or a signal handler) or this thread interrupted (``KeyboardInterrupt``). The window being
    written is then sealed ``stopped`` once what waits is written, a second stop seals it at
    once, and this returns; with none of ``windows``, ``until`` and
    ``forever``, after one window, so it returns unless told otherwise. A later call goes on
    from the last window, its source resumed after the last record kept. ``on_event``
    receives each window as it is sealed. Raises UsageError for a bound it cannot keep,
    NotFoundError for a name that is no stream of the mission, ReconError (``busy``) while
    another writer holds the stream. A window whose source failed is in the document:
    :func:`stream_failure` turns it into the error to act on."""
    return _root(root).observation.stream(
        name, stream, windows=windows, until=until, forever=forever, config=config,
        replace=replace, on_event=on_event, stop=stop,
    )  # fmt: skip


def status(mission: str | None = None, *, root: Path | None = None) -> StatusDocument:
    """Every mission with its latest archive, and the installed plugins. ``recon.v1.status``.

    Given ``mission``, that mission alone, the one entry of ``missions``, with every archive
    it has (id, times, state, tables) as its ``history``: the ids ``query`` takes as
    ``archive``. Raises NotFoundError for a mission that does not exist."""
    return _root(root).observation.status(mission)


def query(
    name: str,
    sql: str,
    *,
    archive: str | None = None,
    stream: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    baseline: str | None = None,
    root: Path | None = None,
) -> QueryRows:
    """Rows from the latest archive of ``name``, or the archive named (an id ``status(name)``
    lists). ``recon.v1.query-rows``, naming the archive by its id, ``archive``. Each table is
    also ``json.<table>`` (each record's JSON text, ``json``) and ``lines.<table>`` (each
    record with its ``line``, what a row is cited by). With ``baseline``, an earlier
    archive's id, its tables are ``baseline.<table>``: what is new since it is
    ``... EXCEPT SELECT ... FROM baseline.<table>``.

    With ``stream``, rows from that stream's windows, each table the union of its windows':
    every window, the one ``archive`` names, or those meeting ``[since, until)`` (times with
    their zones), which ``window_range`` says. Windows collected under different configs are
    refused (QueryError), with the ranges to narrow to."""
    return _root(root).collection.query(name, sql, archive=archive, stream=stream, since=since,
                             until=until, baseline=baseline)  # fmt: skip


def read_since(
    name: str,
    cursor: str | None = None,
    *,
    archive: str | None = None,
    stream: str | None = None,
    max_records: int = READ_MAX_RECORDS,
    max_bytes: int = READ_MAX_BYTES,
    root: Path | None = None,
) -> RecordsSince:
    """The records of the latest archive of ``name``, or the archive named, written since
    ``cursor``: every record from the first when there is none. ``recon.v1.records-since``.

    Each read returns whole records only, at most ``max_records`` of them and ``max_bytes`` of
    their lines (1 MiB), at least one, from the tables sealed and the one being written
    alike, ``more`` when a bound cut it, and a ``cursor`` to pass to the next read of the
    same archive (name it with ``archive``: the read's ``archive``). The cursor is opaque.
    ``state`` says whether a survey is still writing the archive; ``exhausted`` names the
    tables read to their end since (sealed, every record read: what was read of them
    stands) and ``retracted`` those that failed, their records void. Reads
    write nothing, so a reader changes no byte of the archive. Raises UsageError for a
    cursor recon did not give for that archive, or a ``max_records`` or ``max_bytes`` below 1.

    With ``stream``, a read of that stream's latest window (or the window ``archive`` names,
    or where ``cursor`` left off): ``archive`` is the window read, and a read that ends a
    sealed window with a later one there returns that one's cursor and ``more``."""
    return _root(root).observation.read_since(name, cursor, archive=archive, stream=stream,
                                  max_records=max_records, max_bytes=max_bytes)  # fmt: skip


def watch(
    name: str,
    cursor: str | None = None,
    *,
    archive: str | None = None,
    stream: str | None = None,
    interval_s: float = WATCH_INTERVAL_S,
    max_records: int = READ_MAX_RECORDS,
    max_bytes: int = READ_MAX_BYTES,
    root: Path | None = None,
) -> Iterator[RecordsSince]:
    """Follow the latest archive of ``name``, or the archive named, from ``cursor``: each
    :func:`read_since` in turn, waiting ``interval_s`` seconds whenever a read has caught up
    with a survey still writing it. Ends after the read that finds the archive no longer
    ``writing`` with nothing left to read, so it returns: at once, after reading it whole,
    for a finished archive. Raises UsageError for an ``interval_s`` not above 0, and as
    :func:`read_since` does.

    With ``stream``, follow that stream from its latest window (or the one ``archive``
    names) into every window after it; ends once nothing extends the stream and its last
    window is read to its end."""
    return _root(root).observation.watch(
        name, cursor, archive=archive, stream=stream, interval_s=interval_s,
        max_records=max_records, max_bytes=max_bytes,
    )  # fmt: skip


def changes_since(
    name: str,
    output: str,
    cursor: str | None = None,
    *,
    max_records: int = READ_MAX_RECORDS,
    max_bytes: int = READ_MAX_BYTES,
    root: Path | None = None,
) -> ChangesSince:
    """The change rows of ``output`` (an output whose entry has ``changes:``) told since
    ``cursor`` (None: from the mission's first archive), across its archives, or its stream's
    windows. ``recon.v1.changes-since``.

    Each row of a change table sealed since, in archive order, once, with an ``id`` that names
    it: read again from the same cursor, the same rows come with the same ``id``s, so a reader
    that keeps its cursor only once it has acted on a read gets every row at least once, and
    drops one it has seen by its ``id``. ``key`` and ``record`` are the source's content,
    untrusted. ``retired_range`` names the archives ``retain:`` removed before the cursor
    reached them. Raises NotFoundError for an output no entry with ``changes:`` makes, and
    UsageError for a cursor recon did not give for this output, or a bound below 1."""
    return _root(root).observation.changes_since(
        name, output, cursor, max_records=max_records, max_bytes=max_bytes
    )


def subscribe(
    name: str,
    subscription: str,
    cursor: str | None = None,
    *,
    max_records: int = READ_MAX_RECORDS,
    max_bytes: int = READ_MAX_BYTES,
    root: Path | None = None,
) -> ChangesSince:
    """One read of the subscription the mission ``name`` declares (``subscriptions:``): the
    change rows of its output that its ``match:`` keeps, from the cursor it acked last (from the
    first archive when it acked none), or from ``cursor``, for a subscriber that keeps its own.
    ``recon.v1.changes-since``, its ``subscription`` named.

    It acks nothing, so the same read again gives the same rows: :func:`ack` the read's
    ``cursor`` once they are acted on. Raises NotFoundError for a subscription the config does
    not declare, ReconError ``busy`` while another consumer holds it (one at a time), and
    UsageError for a cursor of another output."""
    return _root(root).observation.subscribe(
        name, subscription, cursor, max_records=max_records, max_bytes=max_bytes
    )


def ack(
    name: str, subscription: str, cursor: str, *, root: Path | None = None
) -> SubscriptionDocument:
    """Keep ``cursor``, a read's, as what the subscription has acked: its next read goes on
    from it. ``recon.v1.subscription``, ``outcome`` ``acked``, or ``unchanged`` for the cursor
    acked already. Monotone: a cursor before the one acked is refused (UsageError), so a
    consumer that acks late never moves it back."""
    return _root(root).observation.ack(name, subscription, cursor)


def unsubscribe(name: str, subscription: str, *, root: Path | None = None) -> SubscriptionDocument:
    """Remove what is kept of the subscription: its acked cursor and its dead letters.
    ``recon.v1.subscription``, ``outcome`` ``removed``, or ``absent`` when nothing was kept.
    While the config declares it, its next read starts from the first archive."""
    return _root(root).observation.unsubscribe(name, subscription)


def deliver(
    name: str, *, subscription: str | None = None, root: Path | None = None
) -> DeliverDocument:
    """Give each of the mission's subscriptions with ``deliver:`` (or the one named) the rows
    it has not acked, to the deliverer its ``type:`` names: ``command``, a program run by no
    shell, or ``webhook``, an HTTP POST. It gets each as one ``recon.v1.delivery`` JSON
    document. ``recon.v1.deliver``.

    At most ``deliver.max_per_tick`` rows (10) one at a time, each acked once it is
    delivered; the rest as one row counting them; all within ``deliver.deadline`` (30 s), each
    within ``deliver.timeout`` (10 s). A row that fails is given again next time, and
    after ``deliver.attempts`` (3) set aside as a dead letter; each said as a warning
    (``delivery_failed``, ``delivery_dead_lettered``), never raised. A scheduled tick runs this
    after its survey. Raises NotFoundError for a subscription the config does not declare,
    UsageError for one with no ``deliver:``."""
    return _root(root).observation.deliver(name, subscription=subscription)


def configure_telemetry() -> list[Problem]:
    """For an application, never a library: install OpenTelemetry's SDK so that recon's
    spans and metrics export as the ``OTEL_*`` variables say, for each signal they ask for
    whose provider is not installed yet. Returns warnings (``otel_unavailable``) for what
    they ask and cannot get, such as the SDK in an install without it. The command line
    calls this; the other operations never do, so a program that imports recon configures
    OpenTelemetry itself, or calls this."""
    from recon.composition import configure_telemetry as configure

    return configure()


def templates() -> TemplatesDocument:
    """The built-in templates. ``recon.v1.templates``."""
    return _root(None).collection.templates()


def capture(name: str, payload: Any, *, root: Path | None = None) -> Capture:
    """Append a Claude Code ``PostToolUse`` hook payload to the mission's capture log.
    ``recon.v1.capture``: the line as written."""
    return _root(root).collection.capture(name, payload)


def schedule_install(
    name: str, *, platform: Platform | None = None, root: Path | None = None
) -> ScheduleDocument:
    """Run the mission ``name`` by the operating system's scheduler: project its
    ``schedule:`` onto the host's (launchd, systemd's user timers, or cron), or onto
    ``platform``'s, and have it load the files. ``recon.v1.schedule``.

    Idempotent: again with the same config it changes nothing (``outcome: unchanged``); with
    another it replaces the schedule (``replaced``), and each tick holds the config to the
    digest installed. Raises ConfigError for a mission with no ``schedule:``, NotFoundError for
    no mission, ReconError (``run_failed``) when the scheduler refuses."""
    return _root(root).observation.schedule_install(name, platform=platform)


def schedule_remove(
    name: str, *, platform: Platform | None = None, root: Path | None = None
) -> ScheduleDocument:
    """Unload and remove the mission's schedule: ``removed``, or ``absent`` when there was
    none. ``recon.v1.schedule``."""
    return _root(root).observation.schedule_remove(name, platform=platform)


def schedule_list(
    *, platform: Platform | None = None, root: Path | None = None
) -> SchedulesDocument:
    """The schedules installed for the project's missions. ``recon.v1.schedules``."""
    return _root(root).observation.schedule_list(platform=platform)


def schedule_status(
    mission: str | None = None, *, platform: Platform | None = None, root: Path | None = None
) -> SchedulesDocument:
    """Each schedule of the project, or the mission's: whether it is installed, whether its
    config changed since (a ``config_changed`` warning: its ticks are refused until it is
    installed again), when its next tick is due, its last tick, how late it is, and the ticks
    skipped in a row (a ``schedule_overrun`` warning from the second). ``recon.v1.schedules``."""
    return _root(root).observation.schedule_status(mission, platform=platform)


def schedule_tick(name: str, *, config_sha256: str, root: Path | None = None) -> TickDocument:
    """One tick of the mission's schedule: what an installed schedule runs. A survey under the
    mission lock, logged as a line of ``<mission>/schedule.log``; its archive's ``meta.yaml``
    says when the tick was due (``scheduled_at``) and how late it started (``late_s``).
    ``recon.v1.tick``.

    Raises ReconError (``stale``, exit 12) when the config's sha256 is not
    ``config_sha256``, the digest the schedule was installed with, until it is installed
    again; ReconError (``busy``) when another survey holds the mission, ``details.skips``
    counting the ticks skipped so in a row. A tick run late under ``missed: skip`` runs no
    survey (``skipped_by: missed``)."""
    return _root(root).observation.schedule_tick(name, config_sha256=config_sha256)
