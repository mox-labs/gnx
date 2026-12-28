"""Recon domain models — pure, frozen Pydantic types.

No infrastructure dependencies. These flow through the hexagon.

Every model forbids unknown keys: a misspelt ``normalise:`` or ``preserve-raw:`` is a config
error with a path, not a silently ignored line. Three exceptions: a top-level key beginning
with ``_`` is dropped by the planner before a config reaches these models; a collector entry
keeps the keys that are its type's own settings, which the planner validates against that
type's schema (its registration's ``config``); and a catalog source keeps the keys that are its
kind's own, which the planner validates against the schema of the type that adds the kind
(registered at ``recon.source``). An unknown one is still a config error.
"""

from __future__ import annotations

from typing import Any

from gnx.type_urls import versioned_problem
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from recon.core.domain.changes import ChangesSpec  # noqa: TC001
from recon.core.domain.clock import LONGEST_WAIT
from recon.core.domain.credentials import NOT_A_REFERENCE, REFERENCE_FIX, reference
from recon.core.domain.paginate import PaginateSpec  # noqa: TC001
from recon.core.domain.ranges import RangeSpec  # noqa: TC001
from recon.core.domain.ratelimit import wait_for_token

# Pydantic reads the field types when the models are built, so they are imported to run.
from recon.core.domain.schedule import ScheduleSpec  # noqa: TC001
from recon.core.domain.stream import BufferSpec, Retain, WindowSpec  # noqa: TC001
from recon.core.domain.subscriptions import SubscriptionSpec  # noqa: TC001

#: What a table's records are, unless its collector's ``type_url`` says.
DEFAULT_RECORDS_TYPE_URL = "recon.v1.records"

#: The largest response body a source may return unless its entry says otherwise. Large
#: enough for a long PDF or a full page of API results; small enough that one bad URL
#: cannot fill memory.
DEFAULT_MAX_BYTES = 50_000_000

# --- Value Objects ---


class AuthConfig(BaseModel):
    """How to authenticate with a source, in the credential grammar every source kind uses
    (:mod:`recon.core.domain.credentials`); the secret itself never appears in the config.

    `token` says where the secret is: `env:NAME`, an environment variable, or `file:PATH`, a
    file that only its owner can read (a relative path is the mission directory's).

    - `header`: send it as a request header (e.g. `x-api-key`, `Authorization`)
    - `param`: send it as a query-string parameter (e.g. OpenAlex `api_key`)

    Both may be set. `prefix` is prepended to the resolved value in either place (e.g.
    "Bearer " for `Authorization: Bearer <token>`).

    Or `headers_helper`, in place of all four: a command, run once a survey, whose standard
    output is a JSON object of the headers to send (a keychain, a cloud CLI's token).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    token: str = ""
    header: str = ""
    param: str = ""
    prefix: str = ""
    headers_helper: str | None = None

    @model_validator(mode="after")
    def _a_reference_or_a_helper(self) -> AuthConfig:
        if self.token and reference(self.token) is None:
            raise ValueError(f"{NOT_A_REFERENCE}: write {REFERENCE_FIX}")
        if self.headers_helper is not None:
            if self.token:
                raise ValueError("a source takes token: or headers_helper:, not both")
            for key in ("header", "param", "prefix"):
                if getattr(self, key):
                    raise ValueError(f"a headers_helper prints its own headers, so {key}: is not "
                                     "the source's")  # fmt: skip
        return self


#: By default, the requests a second a source is sent (ruling R12): recon does not know a
#: source's limits unless the mission says them, so it asks politely, and a mission whose
#: source allows more says so (``rate_limit: {rps, burst}``).
DEFAULT_RPS = 1.0

#: By default, the requests a source may be sent at once, saved up while idle: none beyond
#: the one each second.
DEFAULT_BURST = 1


class RateLimitConfig(BaseModel):
    """Per-source rate limiting via token bucket: ``rps`` tokens a second, at most ``burst``
    held. Each is positive: a bucket that never refills, or holds no token, never lets a
    request go. ``rps`` is finite (no rate is written ``.inf``), and an empty bucket's wait
    for a token, ``1 / rps``, is one the clock can sleep (:data:`LONGEST_WAIT`). The defaults
    are :data:`DEFAULT_RPS` and :data:`DEFAULT_BURST`, for a source whose limits are unknown."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    rps: float = Field(default=DEFAULT_RPS, gt=0, allow_inf_nan=False)
    burst: int = Field(default=DEFAULT_BURST, ge=1)

    @field_validator("rps")
    @classmethod
    def _a_wait_the_clock_can_sleep(cls, value: float) -> float:
        wait = wait_for_token(0.0, value)
        if wait > LONGEST_WAIT:
            raise ValueError(
                f"a wait for a token of 1/rps = {wait:g}s is longer than this platform's "
                f"timers take ({LONGEST_WAIT:g}s): raise rps"
            )
        return value


# --- Source Entry ---


class SourceEntry(BaseModel):
    """A source in the catalog — where to look.

    API sources provide URL + auth + rate limits.
    Local sources provide a filesystem path (used as cwd by CLI collectors).

    ``type`` is a source kind: ``api``, ``local``, ``file``, ``mcp``, or one an installed
    package registers at ``recon.source``. It is an open string here; whether it is installed
    is checked at plan time.

    ``url`` is where the source is. A source of a kind with no settings of its own needs one,
    which the plan checks; a kind with settings of its own (``mcp``: a stdio server's
    ``command``, or a remote's ``url``) says through its type what it needs. Every other key
    is the kind's own setting, kept in :attr:`settings`.

    ``max_bytes`` bounds one HTTP response body from this source, counted after any
    content-encoding is undone. A larger body fails the table instead of being buffered.
    ``timeout`` bounds, in seconds of wall time, one send of a request (from connecting to
    its body's last byte, every redirect it follows included) and a ``cli`` command; it is
    finite, as no send is unbounded, and no longer than the platform's timers take
    (:data:`LONGEST_WAIT`).
    """

    model_config = ConfigDict(frozen=True, extra="allow")

    name: str
    type: str = "api"
    url: str = ""
    auth: AuthConfig = AuthConfig()
    rate_limit: RateLimitConfig = RateLimitConfig()
    user_agent: str | None = None
    timeout: float = Field(default=60.0, gt=0, allow_inf_nan=False)
    max_bytes: int = Field(default=DEFAULT_MAX_BYTES, gt=0)

    @property
    def settings(self) -> dict[str, Any]:
        """The keys that are the source kind's own settings, as written."""
        return dict(self.model_extra or {})

    @field_validator("timeout")
    @classmethod
    def _a_timeout_the_platform_can_time(cls, value: float) -> float:
        if value > LONGEST_WAIT:
            raise ValueError(
                f"{value:g}s is longer than this platform's timers take ({LONGEST_WAIT:g}s)"
            )
        return value


# --- Collector Entry ---


class CollectorEntry(BaseModel):
    """A collection step — what to do.

    `type` names a collector type registered at `recon.collector` (a built-in by its short name,
    any other by its type URL). It is
    an open string here; whether it is installed is checked at plan time against what is
    actually registered.

    The fields here are the ones recon itself reads, for every type: `name`, `type`,
    `source`, `type_url` (what the output table's records are; recorded in the archive's
    meta.yaml, never injected into the records), `normalize` (output column to
    ``path.to.field|$transform``), `extract` (where the records are in each body's converted
    values and each record's data, for every type) and `deadline` (the seconds each of its
    tables may take).
    `window` makes the entry a stream, collected into windows that each end at the first of
    its bounds; `buffer` and `retain` are a stream's too (:mod:`recon.core.domain.stream`); left
    out, the plan fills in their defaults and says so. `paginate` reads the source page by
    page, for a type recon crawls (``Paged``, :mod:`recon.core.domain.paginate`). `changes`
    compares each of its tables with the same table of an earlier archive and writes what
    changed beside it (:mod:`recon.core.domain.changes`). `range` asks a snapshot entry's source
    for its time step by step, run after run, each step's bounds filled into the type's
    settings (:mod:`recon.core.domain.ranges`).
    Every other key is the type's own setting (`run:` for `cli`, `endpoint:` for `api`),
    kept in :attr:`settings` and validated by the type's own schema at plan time.
    """

    model_config = ConfigDict(frozen=True, extra="allow")

    name: str
    type: str
    source: str | None = None
    type_url: str = DEFAULT_RECORDS_TYPE_URL
    extract: str | None = None
    normalize: dict[str, str] | None = None
    deadline: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    window: WindowSpec | None = None
    buffer: BufferSpec | None = None
    retain: Retain | None = None
    paginate: PaginateSpec | None = None
    changes: ChangesSpec | None = None
    range: RangeSpec | None = None

    @property
    def settings(self) -> dict[str, Any]:
        """The keys that are the type's own settings, as written."""
        return dict(self.model_extra or {})

    @field_validator("type_url")
    @classmethod
    def _type_url_grammar(cls, value: str) -> str:
        problem = versioned_problem(value)
        if problem:
            raise ValueError(f"{value!r} is not a type_url: {problem}")
        return value


# --- Top-level Config ---


class ReconConfig(BaseModel):
    """One YAML file per mission. Catalog + collectors.

    `preserve_raw: true` appends every fetched response (HTTP body, CLI stdout) to the
    archive's capture log, `archive/<ts>/captures.jsonl`, with the bodies content-addressed
    under `archive/<ts>/raw/<sha256>`. See `recon --skill -r capture-format`. It enables:
      - Re-normalization without re-fetching (a `capture` collector reads the log)
      - Audit: prove what the server actually said
      - Experimentation: try a different normalize spec on the same snapshot
    Default is off because raw captures roughly double disk usage per mission.

    `deadline` is the seconds the whole survey may take; a table it cuts, and every table
    not started by then, fails as ``transient``.

    `schedule` runs the mission by the operating system's scheduler (:mod:`recon.core.domain.
    schedule`); a scheduled mission's `deadline`, unless it sets one, is the plan's
    0.8 × `every`. None, the default: the mission runs when it is told to.

    `subscriptions` are who is told what changed in its outputs (:mod:`recon.core.domain.
    subscriptions`); none by default.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    catalog: list[SourceEntry] = []
    collectors: list[CollectorEntry]
    preserve_raw: bool = False
    deadline: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    schedule: ScheduleSpec | None = None
    subscriptions: list[SubscriptionSpec] = []
