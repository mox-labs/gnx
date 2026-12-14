"""recon: config-driven collection. One YAML file names the sources and what to ask them;
recon plans it, fetches or runs what it names, and writes the answers as JSONL tables that
SQL can query. A source that does not end is collected as a stream, into windows that are
archives too.

The names below are the library API: the operations (each returns a versioned document),
the skill text, the errors and the tables of error kinds and exit codes, and
:class:`StreamStop`, which stops a running stream. The command line calls these and nothing
else. Collector types and transforms are extensions: their contract is
``recon.core.domain.collector``. Telemetry goes through OpenTelemetry's API only; an
application installs the SDK (:func:`configure_telemetry`, or its own setup).
"""

from typing import TYPE_CHECKING, Any

from recon.api import (
    ack,
    capture,
    changes_since,
    configure_telemetry,
    deliver,
    init,
    open,
    plan,
    query,
    read_since,
    schedule_install,
    schedule_list,
    schedule_remove,
    schedule_status,
    schedule_tick,
    schema,
    status,
    stream,
    subscribe,
    survey,
    templates,
    types,
    unsubscribe,
    watch,
)
from recon.core.domain.documents import (
    Capture,
    ChangesSince,
    DeliverDocument,
    ErrorDocument,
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
    TableOutcome,
    TemplatesDocument,
    TickDocument,
    TypesDocument,
    WindowOutcome,
    error_document,
    stream_failure,
    survey_failure,
)
from recon.core.domain.errors import (
    ERROR_KINDS,
    EXIT_CODES,
    EXIT_MEANINGS,
    EXIT_NEXT,
    PROBLEM_KINDS,
    CollectionError,
    ConfigError,
    ConflictError,
    NotFoundError,
    Problem,
    QueryError,
    ReconError,
    UsageError,
)
from recon.skill_files import skill, skill_references

if TYPE_CHECKING:
    from recon.composition import Recon, StreamStop

    #: The version of the distribution that installs recon (``gnx-sdk``'s, from its wheel).
    __version__: str


def __getattr__(name: str) -> Any:
    """``StreamStop`` and the session type ``Recon`` are the composition root's, which the
    facade reaches as each operation does: on first use, so ``import recon`` wires
    nothing. ``__version__`` is read from the installed metadata on first use, through it."""
    if name == "__version__":
        from recon.composition import recon_version

        return recon_version()
    if name in ("StreamStop", "Recon"):
        from recon.composition import Recon, StreamStop

        return {"StreamStop": StreamStop, "Recon": Recon}[name]
    raise AttributeError(f"module 'recon' has no attribute {name!r}")


__all__ = [
    "ERROR_KINDS",
    "EXIT_CODES",
    "EXIT_MEANINGS",
    "EXIT_NEXT",
    "PROBLEM_KINDS",
    "Capture",
    "ChangesSince",
    "CollectionError",
    "ConfigError",
    "ConflictError",
    "DeliverDocument",
    "ErrorDocument",
    "MissionDocument",
    "NotFoundError",
    "PlanDocument",
    "Problem",
    "QueryError",
    "QueryRows",
    "Recon",
    "ReconError",
    "RecordsSince",
    "ScheduleDocument",
    "SchedulesDocument",
    "SchemaDocument",
    "StatusDocument",
    "StreamDocument",
    "StreamStop",
    "SubscriptionDocument",
    "SurveyDocument",
    "TableOutcome",
    "TemplatesDocument",
    "TickDocument",
    "TypesDocument",
    "UsageError",
    "WindowOutcome",
    "__version__",
    "ack",
    "capture",
    "changes_since",
    "configure_telemetry",
    "deliver",
    "error_document",
    "init",
    "open",
    "plan",
    "query",
    "read_since",
    "schedule_install",
    "schedule_list",
    "schedule_remove",
    "schedule_status",
    "schedule_tick",
    "schema",
    "skill",
    "skill_references",
    "status",
    "stream",
    "stream_failure",
    "subscribe",
    "survey",
    "survey_failure",
    "templates",
    "types",
    "unsubscribe",
    "watch",
]
