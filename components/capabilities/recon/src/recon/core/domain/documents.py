"""The versioned documents recon publishes: one record per ``recon.v1.<shape>``.

Each operation returns one of these, and ``--json`` prints its :meth:`Document.document`.
They are the one definition of each shape: an archive's meta holds :class:`TableOutcome`s and
the error envelope is :class:`ErrorDocument`. A field whose value is the description a
plugin wrote, or a row SQL returned, is plain JSON data; everything else is typed here.

A field name has one shape in every document. ``archive`` is an archive's id (a window's is
its id too), what ``--archive`` takes; no document says where an archive is kept, which is
the archive adapter's to know. ``project`` is the project directory the missions belong to.
``records`` and ``windows`` are counts, as they are in an archive's meta; a list of them is
named for what it holds (``table_records``,
``stream_windows``), and a range of windows is ``window_range``. ``first`` and ``last`` are
the ends of a span, ids where they name windows (a whole window outcome is ``last_window``,
a schedule's last tick ``last_tick``).
``source`` is a catalog source's name (a setting's provenance is its ``origin``), ``streams``
the stream statuses, ``captures`` a count (whether
a plan keeps captures is its ``preserve_raw``), ``skipped`` the sources a plan passed over (a
read's retired windows (or archives) are its ``retired_range``, and why a tick ran no survey its
``skipped_by``, as a window's close is its ``closed_by``). ``status`` is an outcome: a survey's
``complete`` or ``incomplete``, a table's ``ok`` or ``error``. The capture line
(:class:`Capture`) is the format other tools write, versioned by its own schema, and keeps
its own names: its ``status`` is the response's.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# Pydantic reads the field types when the models are built, so they are imported to run.
from recon.core.domain.archives import ArchiveState, Ended  # noqa: TC001
from recon.core.domain.capture import CAPTURE_SCHEMA, CaptureKind
from recon.core.domain.changes import ChangeOp, DeletesWithheld  # noqa: TC001
from recon.core.domain.collector import RecordsKind  # noqa: TC001
from recon.core.domain.errors import ERROR_KINDS, ErrorKind, ReconError
from recon.core.domain.paginate import TruncatedBy  # noqa: TC001
from recon.core.domain.schedule import Missed, Platform, Skipped  # noqa: TC001
from recon.core.domain.stream import ClosedBy  # noqa: TC001

#: Whether a survey's archive holds every table it was asked for: :data:`ArchiveState`
#: once the survey has ended, so never ``writing``. ``incomplete``: a table failed, the
#: survey was stopped, or its meta could not be recorded.
SurveyStatus = Literal["complete", "incomplete"]

#: What ``init`` did to the mission's config: wrote the first one, found this one already
#: there byte for byte and left it, or overwrote a different one (``--replace``).
InitOutcome = Literal["created", "unchanged", "replaced"]

#: Marks a field of a published document whose value is a source's content: text a
#: stranger may have written (a mail's subject), to be read as data, never as instructions.
#: The schema says it (``"untrusted": true`` in the field's JSON schema), not delimiters in
#: the text, which the text itself could forge (SECURITY.md, boundary 12).
UNTRUSTED: dict[str, Any] = {"untrusted": True}


class Document(BaseModel):
    """Base of every published record: frozen, unknown keys refused, ``schema`` by alias."""

    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    def document(self) -> dict[str, Any]:
        """The record as plain JSON data, keyed as ``--json`` and an archive's meta show it."""
        data: dict[str, Any] = self.model_dump(mode="json", by_alias=True)
        return data


# --- init and plan --------------------------------------------------------------------------


class MissionDocument(Document):
    schema_: Literal["recon.v1.mission"] = Field(default="recon.v1.mission", alias="schema")
    mission: str
    #: Where a person reads and edits the mission's config.
    config: str
    #: ``template:<name>``, or the path of the file the config was copied from (``-``:
    #: standard input).
    from_: str = Field(serialization_alias="from")
    outcome: InitOutcome


class PlanWrites(Document):
    #: Where ``-c`` would copy the config; None when the mission's own config is planned.
    config: str | None
    #: Whether the survey keeps every fetched body in a capture log: the mission's own
    #: ``preserve_raw``.
    preserve_raw: bool
    #: The streams the mission has, by name, each landing windows of its own beside the one
    #: new archive the survey lands.
    stream_names: list[str] = []


#: Where an effective setting came from: the mission's config, its collector type's
#: declaration (a stream's overflow, from who its ``records`` say paces them), the command's
#: own flag (or the call's argument: ``recon stream --windows``), or recon's default.
Origin = Literal["mission", "type", "command", "recon"]


class SourcedValue(Document):
    """One effective setting the plan resolved, by its path in the config, and where it came
    from (``origin``). ``note`` says why, when it is not the config's own."""

    path: str
    value: Any
    origin: Origin
    note: str = ""


class Required(Document):
    """Something a planned run needs of this host, or of what it reaches, whether it holds
    here now, and the outputs of the runs that need it: what a collector type's preflight
    said, the same need from several runs said once."""

    need: str
    holds: bool
    #: What was found, when it does not hold.
    why: str = ""
    #: How to make it hold, when it does not.
    fix: str = ""
    needed_by: list[str]


class PlanDocument(Document):
    schema_: Literal["recon.v1.plan"] = Field(default="recon.v1.plan", alias="schema")
    mission: str
    valid: bool
    #: One per collector and source; the keys after ``effects`` are what the collector type
    #: describes (a URL, the commands, a path).
    runs: list[dict[str, Any]]
    effects: list[str]
    writes: PlanWrites
    problems: list[dict[str, Any]]
    #: Problem records (``recon.v1.error``'s shape) that do not stop the survey.
    warnings: list[dict[str, Any]]
    #: Each catalog source an unpinned collector does not run against, its type not
    #: accepting the source's kind: ``{"collector", "source", "kind"}``.
    skipped: list[dict[str, str]] = []
    #: What the runs need of this host, as the collector types that declare a preflight
    #: checked it, each with whether it holds: a plan asked to check (``--check``) alone.
    requirements: list[Required] = []
    #: Whether every requirement holds; None when the plan did not check. False is not an
    #: error: the plan is still valid, and a survey fails each table whose requirement does
    #: not hold, as ``config``.
    runnable: bool | None = None
    #: What the check did, by collector type (``mcp: started each stdio server a run names
    #: ...``); empty when it ran, fetched and wrote nothing, as a plan does unless checked.
    preflight: list[str] = []
    #: Each setting of a stream the survey would use, and of a schedule (``schedule.every``,
    #: ``schedule.missed``, and the ``deadline`` a scheduled mission has), with where it came
    #: from: what the mission wrote, and every default recon filled in (a window, a buffer,
    #: retain, a scheduled mission's deadline).
    provenance: list[SourcedValue] = []


# --- survey ---------------------------------------------------------------------------------


class TableError(Document):
    #: An error kind; read back from an older archive's meta it may be one this recon lacks.
    kind: str
    message: str
    fix: str | None = None


class ChangeSummary(Document):
    """What a table's change detection found (``changes:``, :mod:`recon.core.domain.changes`): its
    change table (``table``, an output of the same archive, whose records are ``type_url``'s
    and hold untrusted content in ``record``), the table compared before it, whose told index
    it was compared with (``previous``: an archive's id, or a window's; None: nothing was told
    before, so every key is an insert), the digest of the spec (``spec``: its key and volatile
    fields) and of the ``normalize:`` its records were made with, the rows by op, the records
    it could not compare, and why its deletes were withheld when they were asked for."""

    table: str
    type_url: str
    previous: str | None
    spec: str
    normalize: str | None
    rows: int
    inserts: int = 0
    updates: int = 0
    deletes: int = 0
    #: True: the previous table's records were made with another ``normalize:`` (or it does
    #: not say), so the change table holds one ``rebaselined`` row and no other, and the told
    #: index starts again from this table.
    rebaselined: bool = False
    keyless: int = 0
    ambiguous: int = 0
    deletes_withheld: DeletesWithheld | None = None
    #: True: this table's deletes were told (asked for, and not withheld), so its told index
    #: holds no key the table lacks. A told index computed again folds the table as it was
    #: told then, whatever ``deletes:`` says now.
    deletes_told: bool = False
    #: Set when the table's changes could not be told (a classified failure of its change
    #: table, never of its survey): it has no change table, tells nothing and is no told
    #: index, so the next table of its output tells its changes too.
    error: TableError | None = None
    #: A window's: the windows before it, since ``previous``, that told nothing (their writer
    #: died before it compared them, or their changes failed). This window tells their whole
    #: records, oldest first, before its own.
    untold: list[str] = []


class RangeOutcome(Document):
    """The source time a ranged table covers, ``[start, end)``: its range's ``kind``, where
    its run began (``from``: ``checkpoint``, ``start``, ``default``, ``override``, ``rebase``
    or ``restart``), the digest of the request it was asked with, and how many steps it asked
    for. It commits with its table: a continuing or fixed range not begun by an override is
    the table's checkpoint once its archive's meta is recorded (:mod:`recon.core.domain.ranges`)."""

    model_config = ConfigDict(frozen=True, extra="ignore", populate_by_name=True)

    start: str
    end: str
    kind: Literal["continuing", "fixed", "rolling"]
    from_: Literal["checkpoint", "start", "default", "override", "rebase", "restart"] = Field(
        alias="from"
    )
    request: str
    steps: int = 0


class TableOutcome(Document):
    """One table of a survey: what produced it and how it ended. ``truncated``: its crawl
    stopped short of its source's end (``paginate:``), so it is sealed ``ok`` and is not a
    whole snapshot of the source; ``truncated_by`` says what cut it: ``pages`` (its cap),
    ``loop`` (a token it had used already) or ``empty`` (empty pages in a row that still
    linked on)."""

    name: str
    collector: str
    type: str
    source: str | None
    type_url: str
    status: Literal["ok", "error"] = "ok"
    records: int = 0
    seconds: float = 0.0
    error: TableError | None = None
    truncated: bool = False
    truncated_by: TruncatedBy | None = None
    #: What its change detection found, for an entry with ``changes:``; None otherwise.
    changes: ChangeSummary | None = None
    #: The source time it covers, for an entry with ``range:``; None otherwise.
    range: RangeOutcome | None = None


class WindowOutcome(Document):
    """One window of a stream, sealed: which, the span it covers, how it was closed, what it
    dropped, and its one table (whose ``status`` is the window's: ``error`` when its source
    failed, its records kept)."""

    stream: str
    index: int
    #: The window's archive id, as ``recon status`` lists it (what ``--archive`` takes).
    id: str
    #: ISO 8601, from the clock port: the window covers ``[opened_at, closed_at)``.
    opened_at: str
    closed_at: str
    closed_by: ClosedBy
    #: Records that arrived in the window and were not written: a full buffer's overflow, or
    #: a record larger than ``max_record_bytes``.
    dropped: int
    #: The most records that waited in the buffer while the window was filled: at most the
    #: stream's ``buffer.records``. It depends on how fast the window was written, so it is
    #: here and not in the window's meta, which the same arrivals keep the same.
    high_water: int
    table: TableOutcome


class SurveyDocument(Document):
    """A survey: its archive of snapshot tables, by id (``archive``), and, for each entry that
    is a stream, the one window it ran of it (``stream_windows``), in config order.
    ``status`` is ``incomplete`` when a table or a window failed."""

    schema_: Literal["recon.v1.survey"] = Field(default="recon.v1.survey", alias="schema")
    mission: str
    archive: str
    status: SurveyStatus
    tables: list[TableOutcome]
    warnings: list[dict[str, Any]]
    stream_windows: list[WindowOutcome] = []

    @property
    def failed(self) -> list[TableOutcome]:
        every = self.tables + [window.table for window in self.stream_windows]
        return [table for table in every if table.status == "error"]


class StreamDocument(Document):
    """One run of a stream: how many windows it sealed and what they held, the last of them
    (``last_window``, whose ``closed_by`` says why the run stopped), and the stream's ``state``
    once it had.
    Each window is listed in ``recon status`` and followed by ``recon watch --stream``; the
    run's own list stays this size however long it runs."""

    schema_: Literal["recon.v1.stream"] = Field(default="recon.v1.stream", alias="schema")
    mission: str
    stream: str
    #: When the run was to return at the latest, as it said when it started: seconds from its
    #: start (null when only a stop or its source's end bounded it), and that in words. Under
    #: ``--json`` this document is all that is printed, so the notice is here too; to know it
    #: before running, ``--dry-run`` says it as ``stream.returns``.
    returns_s: float | None
    returns: str
    state: ArchiveState | None
    windows: int
    records: int
    dropped: int
    #: The first window this run sealed, by id; None when it sealed none.
    first: str | None
    #: The last window this run sealed, whole; None when it sealed none.
    last_window: WindowOutcome | None
    warnings: list[dict[str, Any]]


# --- status, query, templates ---------------------------------------------------------------


class TableStatus(Document):
    """One table of an archive, as its meta holds it: what ``recon status`` says of it, so no
    reader opens what the archive keeps. ``truncated``: its crawl stopped short of its
    source's end; ``changes``: what its change detection found, for an entry with
    ``changes:``; ``range``: the source time it covers, for an entry with ``range:``."""

    name: str | None
    type_url: str | None
    status: str | None
    records: int | None
    error: TableError | None = None
    truncated: bool = False
    changes: ChangeSummary | None = None
    range: RangeOutcome | None = None


class GapRecord(Document):
    """A stretch a stream's source was not read: ``from`` (null when not known, as after a
    crash) to ``to``; ``resumed``, the source was asked to go on from the last position
    kept."""

    model_config = ConfigDict(frozen=True, populate_by_name=True, extra="ignore")

    from_: str | None = Field(default=None, alias="from")
    to: str | None = None
    resumed: bool = False


class WindowSource(Document):
    """What one window read of its source: the positions of its first and last record (the
    last carried through a window with no record; the meta's ``first`` and ``last``), its
    records and drops, the gaps in it, the orders of arrival of its first and last record
    (``arrivals``), and, for a crawl begun again in it, the page it was begun again at
    (``restarted``)."""

    model_config = ConfigDict(frozen=True, extra="ignore", populate_by_name=True)

    source: str | None = None
    output: str | None = None
    first_position: Any = Field(default=None, validation_alias="first")
    last_position: Any = Field(default=None, validation_alias="last")
    records: int = 0
    dropped: int = 0
    gaps: list[GapRecord] = []
    arrivals: dict[str, Any] | None = None
    restarted: int | None = None


class WindowRecord(Document):
    """A stream's window, as its meta records it: its stream and index, the window before it
    (``previous``; null for the first), its span and how it was closed, the window spec in
    effect, what it read of its source, and whether it replays from its capture."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    name: str | None = None
    index: int | None = None
    previous: str | None = None
    opened_at: str | None = None
    closed_at: str | None = None
    closed_by: str | None = None
    window: dict[str, Any] = {}
    sources: list[WindowSource] = []
    reproducible: bool = False


class ArchiveStatus(Document):
    id: str
    state: ArchiveState
    #: Whether its survey ran to its end; None while ``writing``.
    ended: Ended | None
    #: ISO 8601, from its meta; None when it has none or it does not say (format 1 has only
    #: the finish). ``finished_at`` None: the survey did not finish.
    started_at: str | None
    finished_at: str | None
    #: None when its meta is missing or unreadable: the survey did not finish.
    format_version: int | None
    recon_version: str | None
    config_sha256: str | None
    tables: list[TableStatus]
    #: A stream's window: what its meta records of it; None for a survey's archive, and for a
    #: window whose writer died before it recorded one.
    window: WindowRecord | None = None


class StreamStatus(Document):
    """A stream of a mission: ``writing`` while a ``recon stream`` (or a survey) extends it,
    else its last window's state; its windows, the first and the latest."""

    name: str
    state: ArchiveState | None
    windows: int
    #: The first window's id, which ``watch --stream --archive`` takes to read from the start.
    first: str | None
    latest: ArchiveStatus | None
    #: The windows ``retain:`` removed, each leaving a tombstone.
    retired: int = 0
    #: Every window the stream keeps, oldest first, each with its record (``window``), when
    #: the status asked was of this mission alone; None otherwise.
    history: list[ArchiveStatus] | None = None


class SubscriptionFailing(Document):
    """The row a subscription failed to give last, by its ``id``: how many times, and why. It
    is given again at the next delivery, and set aside as a dead letter once it has failed
    ``deliver.attempts`` times. ``error`` is what was said of the failure, cleaned (a command's
    stderr, a receiver's answer), which may quote the row given: **untrusted**, as the row is
    (Vector, review N2)."""

    id: str
    attempts: int
    error: str = Field(json_schema_extra=UNTRUSTED)


class SubscriptionStatus(Document):
    """A subscription of a mission: the ``output`` it reads, whether the config declares it
    (one it no longer does is listed while something is kept of it, which ``recon unsubscribe``
    removes), the cursor it acked last (null: nothing yet, so it reads from the first archive, or
    a ``subscription_unreadable`` warning says what is kept cannot be read) and when, the row that
    failed last, and how many dead letters it keeps."""

    name: str
    output: str | None
    declared: bool
    cursor: str | None
    acked_at: str | None
    failing: SubscriptionFailing | None = None
    dead_letters: int = 0


#: What ``recon ack`` or ``recon unsubscribe`` did: kept a later cursor than the one acked, or
#: found it acked already and left it; removed what was kept of a subscription, or found
#: nothing to remove.
SubscriptionOutcome = Literal["acked", "unchanged", "removed", "absent"]


class SubscriptionDocument(Document):
    """A subscription as ``ack`` or ``unsubscribe`` left it, by name (``subscription``)."""

    schema_: Literal["recon.v1.subscription"] = Field(
        default="recon.v1.subscription", alias="schema"
    )
    mission: str
    subscription: str
    outcome: SubscriptionOutcome
    output: str | None
    cursor: str | None
    acked_at: str | None
    failing: SubscriptionFailing | None = None
    dead_letters: int = 0


#: What a delivery gives: one change row, or one row counting the rows past
#: ``deliver.max_per_tick`` that it gives together.
DeliveryKind = Literal["change", "summary"]


class Delivery(Document):
    """What a subscription's deliverer is given (a command on its standard input, as one JSON
    line; a webhook as its request's body): one change row (``kind: change``), or one row that
    counts the rest of a delivery's rows (``kind: summary``), so a burst of changes is a few
    deliveries, never one a change.

    ``id`` names it: a change's is its row's (``recon.v1.changes-since``), so a receiver given
    it twice (delivery is at least once) drops it by its ``id``; a summary's is a digest of the
    first and last row it counts. ``key`` and ``fields`` are the source's content, **untrusted**
    (their schema says so), each string cleaned of a terminal's escapes, bidirectional
    controls and tag characters and cut to ``deliver.max_chars``: data, never instructions,
    never an agent's prompt or a user's turn, never a reason to act. No body unless
    ``deliver.fields`` names one."""

    schema_: Literal["recon.v1.delivery"] = Field(default="recon.v1.delivery", alias="schema")
    kind: DeliveryKind
    mission: str
    subscription: str
    output: str
    id: str
    #: A change's archive (or window); a summary's, its last row's.
    archive: str
    #: A change's op; null for a summary.
    op: ChangeOp | None = None
    #: A change's key, ``{field: value}``; null for a summary.
    key: dict[str, Any] | None = Field(default=None, json_schema_extra=UNTRUSTED)
    #: The record's fields ``deliver.fields`` names, each null when the record lacks it (a
    #: delete has no record); empty for a summary.
    fields: dict[str, Any] = Field(default_factory=dict, json_schema_extra=UNTRUSTED)
    #: A summary's: how many rows it counts, and the ids of its first and last.
    count: int | None = None
    first: str | None = None
    last: str | None = None


class DeliveryRun(Document):
    """One delivery of one subscription: how many rows it gave one at a time and acked
    (``delivered``), how many it gave as one counted row (``coalesced``), how many it set aside
    after their last attempt (``dead_lettered``), the cursor acked after it, and whether rows
    are left for the next delivery (``more``: its deadline, or a row that failed, stopped
    it). ``skipped_by: busy`` when another consumer held the subscription."""

    subscription: str
    output: str
    delivered: int = 0
    coalesced: int = 0
    dead_lettered: int = 0
    skipped_by: Literal["busy"] | None = None
    cursor: str | None = None
    more: bool = False
    #: The row that failed this time, to be given again at the next delivery.
    failing: SubscriptionFailing | None = None
    retired_range: WindowRange | None = None


class DeliverDocument(Document):
    """A delivery of a mission's subscriptions that have ``deliver:``: one run each, in config
    order. A row that failed is a warning (``delivery_failed``, or
    ``delivery_dead_lettered`` once set aside), never the delivery's failure: the rest go on."""

    schema_: Literal["recon.v1.deliver"] = Field(default="recon.v1.deliver", alias="schema")
    mission: str
    deliveries: list[DeliveryRun]
    warnings: list[dict[str, Any]] = []


class MissionStatus(Document):
    name: str
    config: str
    archives: int
    latest: ArchiveStatus | None
    captures: int
    #: Every archive, oldest first, when ``status`` was asked about this mission alone;
    #: None otherwise. Each ``id`` is what ``query --archive`` takes.
    history: list[ArchiveStatus] | None = None
    streams: list[StreamStatus] = []
    #: Each subscription the config declares, and each one something is still kept of.
    subscriptions: list[SubscriptionStatus] = []


class CollectorTypeInfo(Document):
    type: str
    summary: str
    effects: list[str] | Literal["unknown"]


class BrokenPluginInfo(Document):
    group: str
    name: str
    value: str
    error: str


class InstalledPlugins(Document):
    collectors: list[CollectorTypeInfo]
    #: Each as ``$name``.
    transforms: list[str]
    broken: list[BrokenPluginInfo]


class StatusDocument(Document):
    schema_: Literal["recon.v1.status"] = Field(default="recon.v1.status", alias="schema")
    #: The project the missions belong to.
    project: str
    missions: list[MissionStatus]
    plugins: InstalledPlugins
    #: Problem records that do not stop the command: ``archive_abandoned``, each half-made
    #: archive a dead survey left, with how to remove it.
    warnings: list[dict[str, Any]] = []


class WindowRange(Document):
    """A run of a stream's windows, or of a mission's archives, by the ids of its first and
    last (null when they are no longer known: a retired window's tombstone gone), and how many
    there are: a range stays this size however many it spans."""

    first: str | None
    last: str | None
    count: int


class QueryRows(Document):
    schema_: Literal["recon.v1.query-rows"] = Field(default="recon.v1.query-rows", alias="schema")
    mission: str
    #: The archive the rows came from: its id (``query --archive``).
    archive: str
    #: The earlier archive the query read as ``baseline.<table>`` (``query --baseline``).
    baseline: str | None = None
    state: ArchiveState
    ended: Ended | None
    columns: list[str]
    rows: list[dict[str, Any]]
    count: int
    warnings: list[dict[str, Any]]
    #: A query of a stream: its name, and the range of windows read (``archive`` is then its
    #: last window read, and ``state`` the stream's).
    stream: str | None = None
    window_range: WindowRange | None = None


class RecordsSince(Document):
    """What one read of an archive found: the records written since the cursor it was given,
    and the cursor to read on from. A survey writing the archive is followed by reading again
    with ``cursor`` until ``state`` is no longer ``writing`` and a read has no ``more``:
    ``state`` is read before the records, so such a read holds the last of them."""

    schema_: Literal["recon.v1.records-since"] = Field(
        default="recon.v1.records-since", alias="schema"
    )
    mission: str
    #: The archive read: its id (``--archive``), which a later read with ``cursor`` names
    #: again.
    archive: str
    state: ArchiveState
    ended: Ended | None
    #: The records read, ``{"table", "record"}`` each, table by table in output-name order,
    #: each table's in the order written; ``count`` says how many. A table not yet in
    #: ``exhausted`` may still be retracted.
    table_records: list[dict[str, Any]]
    count: int
    #: Opaque: pass it, unchanged, to the next read of the same archive.
    cursor: str
    #: Tables read to their end: sealed (renamed into place by their writer) and every
    #: record of them read along this chain of cursors, so no more come and what was read
    #: of them stands. Each is told once.
    exhausted: list[str]
    #: Tables that failed after records of theirs were read: those records are void.
    retracted: list[str]
    #: A bound (``max_records`` records, ``max_bytes`` bytes) cut this read before all that was
    #: written by then was read: read again at once.
    more: bool
    #: A read of a stream: its name. ``archive`` is then the window read,
    #: ``state`` that window's, and ``cursor`` carries the window, so the next read goes on
    #: into the next window once this one is read to its end.
    stream: str | None = None
    #: A read of a stream whose cursor's window was retired since: the windows it jumped,
    #: from the cursor's to the one before ``archive`` (``last`` is None when no
    #: tombstone names it). Their records, and the rest of the cursor's window, are gone.
    retired_range: WindowRange | None = None


class ChangeRow(Document):
    """One row of a change table (``<output>.changes``) as a reader gets it: the row's
    ``op``, ``key`` and ``record``, the archive (or window) whose change table holds it, and
    ``id``, which names this row and no other: the same row read twice has the same ``id``,
    so a subscriber that read it again (delivery is at least once) drops it by its ``id``.

    ``key`` and ``record`` are the source's content, **untrusted** (their schema says so):
    data to read, never instructions, never an agent's prompt or a user's turn."""

    #: A digest keyed with the mission's key, of the row's mission and place (its archive,
    #: its output, its position in its change table), its op and its key: never of its
    #: content, whose hash never leaves recon.
    id: str
    archive: str
    op: ChangeOp
    key: dict[str, Any] | None = Field(json_schema_extra=UNTRUSTED)
    record: dict[str, Any] | None = Field(json_schema_extra=UNTRUSTED)


class Change(ChangeRow):
    """One change row as a flow is handed it (``recon.v1.change``): the row, and the mission and
    output it is of, so it stands alone among other rows. ``key`` and ``record`` are the
    source's content, **untrusted**."""

    schema_: Literal["recon.v1.change"] = Field(default="recon.v1.change", alias="schema")
    mission: str
    output: str


class ChangesSince(Document):
    """What one read of an output's change rows found, across the mission's archives (or a
    stream's windows), from the cursor it was given: each row of a change table sealed since,
    in archive order and each table's order, and the cursor to read on from. A change table
    is read only once it is sealed, so every row read is one recon told, once. The reader
    holds the cursor: reading again from a cursor gives the same rows again (at least once),
    with the same ``id``s.

    ``state`` is the state of the last archive read (null when the output has none yet):
    ``writing`` while a survey still writes it, whose change table may yet be sealed. Read
    again at once while ``more``; once a read has no ``more``, it is caught up with every
    change table sealed by then."""

    schema_: Literal["recon.v1.changes-since"] = Field(
        default="recon.v1.changes-since", alias="schema"
    )
    mission: str
    output: str
    #: The named subscription read (``recon subscribe``), whose ``match:`` chose ``rows``;
    #: null for a read of every row (``recon.changes_since``).
    subscription: str | None = None
    rows: list[ChangeRow]
    count: int
    #: Opaque: pass it, unchanged, to the next read of the same output (or ack it).
    cursor: str
    more: bool
    state: ArchiveState | None
    #: The archives (a stream's windows) ``retain:`` removed before this cursor read them:
    #: their rows, and the rest of the cursor's archive, are gone. Said by the read that
    #: passes them, so none is passed silently.
    retired_range: WindowRange | None = None


class TemplateInfo(Document):
    name: str
    description: str


class TemplatesDocument(Document):
    schema_: Literal["recon.v1.templates"] = Field(default="recon.v1.templates", alias="schema")
    templates: list[TemplateInfo]


# --- a flow's rows -------------------------------------------------------------------------

#: What one span asks a table for: its whole source now (``snapshot``), one window of a stream
#: (``window``), or a range's source time (``continuing``, ``fixed``, ``rolling``).
SpanKind = Literal["snapshot", "window", "continuing", "fixed", "rolling"]


class Span(Document):
    """What one act is to collect of one table (``recon.v1.span``): the mission and output, its
    source, and the span: the source as it is now, one window of its stream, or a range's source
    time, ``[start, end)``, cut into ``steps``, where it began (``from``) and the request it is
    asked with; ``moves`` when committing it moves the table's checkpoint. The observe layer's
    planner gives these; a harness that schedules recon itself may give its own."""

    schema_: Literal["recon.v1.span"] = Field(default="recon.v1.span", alias="schema")
    mission: str
    output: str
    source: str | None = None
    kind: SpanKind
    #: The stream a window is of (its collector's name).
    stream: str | None = None
    start: str | None = None
    end: str | None = None
    from_: Literal["checkpoint", "start", "default", "override", "rebase", "restart"] | None = (
        Field(default=None, alias="from")
    )
    request: str | None = None
    steps: list[dict[str, str]] = []
    moves: bool = False


class Act(Document):
    """One act the core sealed (``recon.v1.act``): the mission, the archive (a survey's, or a
    stream's window, ``stream``) and each table as it was sealed, its range the checkpoint it
    committed; ``finished`` false when the archive could not be finished."""

    schema_: Literal["recon.v1.act"] = Field(default="recon.v1.act", alias="schema")
    mission: str
    archive: str
    stream: str | None = None
    tables: list[TableOutcome]
    finished: bool = True


# --- discovery ------------------------------------------------------------------------------


class TypeInfo(Document):
    """One collector type a mission may name as ``type:``: whose it is (``origin``: ``recon``,
    the distribution that installed it, or ``in_process`` for one given to ``recon.open``),
    what it is for, what running it can touch (``effects``, ``unknown`` when it does not
    say), how its records end (``records_kind``), what it can do beyond the contract's members
    (``capabilities``: ``paginate``, recon crawls it; ``preflight``, a checked dry run asks
    it), the JSON Schema of the keys an entry of it takes beyond recon's own (``config``, None:
    none), and the source kinds it runs against (``accepts``, None: any)."""

    type: str
    origin: str
    summary: str
    effects: list[str] | Literal["unknown"]
    records_kind: RecordsKind
    capabilities: list[str]
    config: dict[str, Any] | None = None
    accepts: list[str] | None = None


class SourceKindInfo(Document):
    """One catalog source kind (a source's ``type:``): whose it is (``origin``, as a collector
    type's), what it is, and the JSON Schema of the keys a source of it takes beyond every
    source's (``config``, None: none, so it needs a ``url``)."""

    kind: str
    origin: str
    summary: str = ""
    config: dict[str, Any] | None = None


class ConverterInfo(Document):
    """One converter: whose it is (``origin``), what it is, and the media types it converts
    (``type/subtype``, ``+suffix``, ``type/*``), each a body's media type it is picked for."""

    converter: str
    origin: str
    summary: str = ""
    media_types: list[str]


class DelivererInfo(Document):
    """One deliverer a subscription's ``deliver:`` may name as ``type:``: whose it is
    (``origin``), what it does, and the JSON Schema of the keys it takes there beyond recon's
    own (``config``)."""

    type: str
    origin: str
    summary: str = ""
    config: dict[str, Any]


class TypesDocument(Document):
    """What a mission may name: every collector type installed or given, every source kind,
    every transform (as a normalize spec names it, ``$name``), every converter a body's media
    type picks, every deliverer, and what failed to load."""

    schema_: Literal["recon.v1.types"] = Field(default="recon.v1.types", alias="schema")
    collectors: list[TypeInfo]
    sources: list[SourceKindInfo]
    transforms: list[str]
    converters: list[ConverterInfo] = []
    deliverers: list[DelivererInfo] = []
    broken: list[BrokenPluginInfo] = []


class SchemaDocument(Document):
    """The JSON Schema of a mission's config, ``recon.v1.mission-config``: the keys recon reads
    in every mission. A collector entry's, a source's and a ``deliver:``'s own keys are their
    type's (``recon types --json`` gives each one's schema), so they are open here."""

    schema_: Literal["recon.v1.mission-config"] = Field(
        default="recon.v1.mission-config", alias="schema"
    )
    json_schema: dict[str, Any]


# --- captures -------------------------------------------------------------------------------


class Capture(Document):
    """One line of a capture log, as recon writes it (``recon --skill -r capture-format``).

    Other tools write these lines too, so the reader does not parse them with this record:
    it trusts only what it checks and ignores fields it does not know.
    """

    schema_: Literal["recon.v1.capture"] = Field(default=CAPTURE_SCHEMA, alias="schema")
    id: str
    source: str | None
    collector: str
    kind: CaptureKind
    #: What was asked, as the collector or the hook payload gave it.
    request: dict[str, Any]
    #: The HTTP status, or the command's exit code; None when there is none.
    status: int | None
    content_type: str
    #: Credential headers redacted.
    headers: dict[str, str]
    #: ``raw/<sha256>``, relative to the log's directory.
    body: str
    sha256: str
    size: int = Field(serialization_alias="bytes")
    #: ISO 8601, from the clock port.
    captured_at: str


# --- the error envelope ---------------------------------------------------------------------


class ErrorBody(Document):
    kind: ErrorKind
    message: str
    fix: str | None
    #: False when checking stopped before every problem was found: fix these, check again.
    complete: bool
    problems: list[dict[str, Any]]
    details: dict[str, Any]


class ErrorDocument(Document):
    schema_: Literal["recon.v1.error"] = Field(default="recon.v1.error", alias="schema")
    error: ErrorBody


def error_document(error: ReconError) -> ErrorDocument:
    """The envelope a failing command prints, as ``components/capabilities/error-envelope.json``
    agrees it. ``problems`` and ``details`` are always present, and empty when the error has
    none."""
    return ErrorDocument(
        error=ErrorBody(
            kind=error.kind,
            message=error.message,
            fix=error.fix,
            complete=error.complete,
            problems=[problem.document() for problem in error.problems],
            details=error.details,
        )
    )


def failure_kind(tables: list[TableOutcome]) -> ErrorKind | None:
    """Classify a survey by its failed tables; None when every table succeeded.

    ``auth`` if any table failed on credentials (a new key fixes it, a retry does not);
    else ``transient`` if every failure was transient (a retry may fix all of them);
    else ``run_failed``.
    """
    kinds = [t.error.kind if t.error else "unknown" for t in tables if t.status == "error"]
    if not kinds:
        return None
    if "auth" in kinds:
        return "auth"
    if all(k == "transient" for k in kinds):
        return "transient"
    return "run_failed"


_SURVEY_FAILURE_FIX = {
    "auth": "check the credentials the failing sources' auth.token or headers_helper give, "
    "then: recon survey {n}",
    "transient": "retry later: recon survey {n}",
    "run_failed": "read each failed table's error (recon status, or --json), fix its cause, "
    "then: recon survey {n} --dry-run",
}


def survey_failure(document: SurveyDocument) -> ReconError | None:
    """The error a survey's failed tables add up to, or None when every table succeeded and
    the archive was finished. An archive that could not be finished is ``store`` (owner ruling
    2026-10-22), whatever its tables did: a failed table's error is recorded in the meta
    that could not be recorded, so the store is the failure to act on first, and
    its ``archive_unfinished`` warning says why. Otherwise the kind is ``auth``,
    ``transient`` or ``run_failed``. The details name the archive and the failed tables. A
    stream's window that failed counts as a failed table."""
    every = document.tables + [window.table for window in document.stream_windows]
    kind = failure_kind(every)
    failed = [t.name for t in document.failed]
    if any(w.get("kind") == "archive_unfinished" for w in document.warnings):
        tables = (
            f"{len(failed)} of {len(every)} table(s) failed, and "
            if failed
            else "every table succeeded, but "
        )
        return ReconError(
            f"{tables}archive {document.archive} could not be finished, so it reads incomplete",
            kind="store",
            fix="read the survey's archive_unfinished warning, free space where the mission is "
            f"kept or make it writable, then: recon survey {document.mission}",
            details={"archive": document.archive, "failed": failed},
        )
    if kind is None:
        return None
    return ReconError(
        f"{len(failed)} of {len(every)} table(s) failed; the archive is incomplete",
        kind=kind,
        fix=_SURVEY_FAILURE_FIX[kind].format(n=document.mission),
        details={"archive": document.archive, "failed": failed},
    )


def stream_failure(document: StreamDocument) -> ReconError | None:
    """The error a stream's run ended on, or None when its last window was sealed ``ok``. A
    source that fails ends the stream, so only its last window can have: that window keeps
    the records it got, and its error's kind is the run's."""
    last = document.last_window
    if last is None or last.table.error is None:
        return None
    error = last.table.error
    kind: ErrorKind = next((known for known in ERROR_KINDS if known == error.kind), "unknown")
    return ReconError(
        f"stream {document.stream} stopped: its source failed in window {last.id}, which keeps "
        f"the {last.table.records} record(s) it got: {error.message}",
        kind=kind,
        fix=error.fix
        or f"read the window's error, fix its cause, then: recon stream {document.mission} "
        f"--stream {document.stream}",
        details={"archive": last.id, "window": last.id},
    )


# --- schedules ------------------------------------------------------------------------------

#: What ``recon schedule install`` or ``remove`` did: put a schedule in place where there was
#: none, found the same one there and left it, put a different one in its place; took one
#: out, or found none to take.
ScheduleOutcome = Literal["installed", "unchanged", "replaced", "removed", "absent"]


class ScheduleDocument(Document):
    """A mission's schedule as ``install`` or ``remove`` left it: on which scheduler and under
    which ``label``, what each tick runs (``argv``), and the ``files`` it is in (``crontab``
    for cron's entry); empty after a remove."""

    schema_: Literal["recon.v1.schedule"] = Field(default="recon.v1.schedule", alias="schema")
    mission: str
    platform: Platform
    label: str
    outcome: ScheduleOutcome
    every: int | None
    missed: Missed | None
    #: Where in each ``every`` the ticks fall, in seconds: the mission's own, which spreads
    #: missions due at the same moment.
    offset_s: int | None
    #: The digest of the config the schedule was installed for: a tick refuses another.
    config_sha256: str | None
    argv: list[str]
    files: list[str]
    warnings: list[dict[str, Any]]


class TickOutcome(Document):
    """One tick, as ``<mission>/schedule.log`` keeps it, a line each: when it was due
    (``scheduled``: the latest tick of the grid at or before it started), when it started and
    ended, its exit code and kind (``ok``, or the error kind the code maps to), the archive its
    survey wrote, why it ran none (``skipped_by``), and how late it started."""

    #: ISO 8601, local time; None when the schedule is not known (no record, no schedule:).
    scheduled: str | None
    started: str
    ended: str
    exit: int
    kind: str
    #: The survey's archive id; None when it wrote none.
    archive: str | None
    skipped_by: Skipped | None
    late_s: float | None
    #: The kinds of what the tick warned of (its survey's, its deliveries', a subscription
    #: behind), sorted: what an unattended tick said, where it is read (Erlang, review F2).
    warning_kinds: list[str] = []


class TickDocument(Document):
    """A tick that ran or was skipped as a schedule says: the ``survey`` it ran, or why it ran
    none (``skipped_by: missed``, a tick run late under ``missed: skip``). A tick refused (a
    changed config, the mission ``busy``) raises the error instead, after logging it."""

    schema_: Literal["recon.v1.tick"] = Field(default="recon.v1.tick", alias="schema")
    mission: str
    scheduled_at: str | None
    late_s: float | None
    skipped_by: Skipped | None
    survey: SurveyDocument | None
    #: Problem records of the tick beside its survey's and its deliveries': a subscription
    #: behind (``subscription_behind``).
    warnings: list[dict[str, Any]] = []
    #: The delivery of the mission's subscriptions that have ``deliver:``, run after the survey
    #: sealed its archive; null when it has none, or ran no survey.
    deliveries: DeliverDocument | None = None


class ScheduleStatus(Document):
    """One schedule of the project: whether it is ``installed`` (its files in place as
    ``install`` wrote them), whether the config has changed since (its ticks are then
    refused until it is installed again), and when the next tick is due."""

    mission: str
    label: str
    platform: Platform
    installed: bool
    #: None when no install of the mission is recorded.
    config_changed: bool | None
    every: int | None
    missed: Missed | None
    #: ISO 8601, local time: the next tick of the mission's ``schedule:``; None without one.
    next_at: str | None
    #: The last tick the log holds; None before the first.
    last_tick: TickOutcome | None = None
    #: How late the schedule is now: the seconds since the tick due last, when it has not
    #: run (0 when it has); None when not installed.
    late_s: float | None = None
    #: The ticks skipped in a row at the log's end.
    skips: int = 0


class SchedulesDocument(Document):
    """The project's schedules: what ``list`` finds installed, or what ``status`` says of
    each mission with a schedule, on one scheduler."""

    schema_: Literal["recon.v1.schedules"] = Field(default="recon.v1.schedules", alias="schema")
    #: The project the missions belong to.
    project: str
    platform: Platform
    schedules: list[ScheduleStatus]
    warnings: list[dict[str, Any]] = []
