"""Planning: validate a mission config and resolve every run it would make, with no effects.

``build_plan`` is what ``survey --dry-run`` prints and what ``survey`` checks before it
creates an archive. It reports every problem it can find, each located by a path dotted
from the config's root (``collectors.2.normalize.title``) and carrying a kind and a fix,
rather than stopping at the first. An unknown key does not stop the checks of the entry it
is in: the entry is checked again without it. Only an entry that does not parse even then
is left unchecked, and the plan says so (``complete`` is false).

Pure: no network, no subprocess, no filesystem; whether a ``local`` source's directory
exists is asked of the predicate the caller passes. Collector types contribute through their
settings schema (their registration's ``config``), which validates an entry's keys beyond the
ones recon reads, and their ``check`` and ``describe`` members, which are pure by contract and
see only a run whose settings the schema accepts (``recon.core.domain.collector``). A source's
kind must be one installed at ``recon.source``; its keys beyond the shared ones are validated
against the kind's schema, and its ``check`` judges the rest. What a run needs of the host
beyond this (a server that starts, a tool it lists) is not the plan's to check: a checked dry
run asks the collector types that are ``Preflight``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, get_args

from gnx.problems import Problem
from pydantic import BaseModel, ValidationError

from recon.core.domain.archives import RESERVED_OUTPUTS, SIDECARS, table_name
from recon.core.domain.changes import CHANGES_SUFFIX, changes_output
from recon.core.domain.collector import Run
from recon.core.domain.credentials import env_name
from recon.core.domain.documents import SourcedValue
from recon.core.domain.errors import ReconError
from recon.core.domain.models import (
    DEFAULT_BURST,
    DEFAULT_RPS,
    CollectorEntry,
    ReconConfig,
    SourceEntry,
)
from recon.core.domain.normalize import RESERVED_PREFIX, path_problem, spec_problems
from recon.core.domain.paginate import COUNTED, crawl_floor_s
from recon.core.domain.ranges import BOUNDS, FORMATS, unknown_placeholders, uses_range
from recon.core.domain.schedule import DAY_S, ScheduleSpec, every_fix, pinned_form, unpinned
from recon.core.domain.stream import (
    DEFAULT_WINDOW_S,
    POSITION_FIELD,
    BufferSpec,
    WindowSpec,
    default_overflow,
)
from recon.core.domain.subscriptions import (
    ROW_FIELDS,
    DeliverSpec,
    SubscriptionSpec,
    match_field,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence

    from recon.core.domain.collector import BrokenPlugin, InstalledType, Plugins
    from recon.core.domain.deliverer import InstalledDeliverer, Uses
    from recon.core.domain.documents import Origin
    from recon.core.domain.ranges import RangeSpec
    from recon.core.domain.stream import Overflow, Retain

_TOP_LEVEL_KEYS = tuple(sorted(ReconConfig.model_fields))

#: A top-level key beginning with this is the config author's own: a note, or the holder of
#: a YAML anchor that collectors alias. recon ignores it. Every other unknown key is an error.
IGNORED_KEY_PREFIX = "_"

#: What an output name may not hold: it names one table of the archive, and nothing else.
_NOT_IN_A_NAME = ("/", "\\", "..")

#: The suffixes recon gives what it keeps beside a table, each with what it holds: an output
#: named so would be one of them.
_BESIDE = {"pages": "page log", "keys": "key index", CHANGES_SUFFIX: "change table"}
assert set(SIDECARS) < set(_BESIDE)

#: pydantic's error types, as problem kinds; a type error not listed is ``wrong_shape`` when
#: its name says the value had the wrong type, else ``invalid_value``.
_PYDANTIC_KINDS = {"extra_forbidden": "unknown_key", "missing": "missing_key"}
_QUOTED = re.compile(r"'([^']*)'")


@dataclass(frozen=True)
class PlannedRun:
    """One collector × source pair: the unit that produces one output table."""

    output: str
    collector: str
    type: str
    source: str | None
    type_url: str
    effects: list[str] | None  # None: the type did not declare its effects (unknown)
    detail: dict[str, Any]
    #: The stream the run is, by name, when it is one: its table is written window by window.
    stream: str | None = None

    def document(self) -> dict[str, Any]:
        stream = {} if self.stream is None else {"stream": self.stream}
        return {
            "output": self.output,
            "collector": self.collector,
            "type": self.type,
            "source": self.source,
            "type_url": self.type_url,
            "effects": self.effects if self.effects is not None else "unknown",
            **stream,
            **self.detail,
        }


@dataclass(frozen=True)
class PlannedStream:
    """A stream the plan resolved: its entry's position in ``collectors``, its name (the
    collector's), and its effective window, buffer and overflow, and what it retains."""

    index: int
    name: str
    window: WindowSpec
    buffer: BufferSpec
    overflow: Overflow
    retain: Retain


@dataclass(frozen=True)
class SkippedSource:
    """A catalog source an unpinned collector does not run against: its type does not accept
    the source's kind."""

    collector: str
    source: str
    kind: str

    def document(self) -> dict[str, str]:
        return {"collector": self.collector, "source": self.source, "kind": self.kind}


@dataclass(frozen=True)
class Plan:
    """``complete`` is false when part of the config could not be checked, so more problems
    may follow a fix. ``skipped`` names each catalog source an unpinned collector does not
    run against, since its type does not accept the source's kind. ``streams`` are the
    entries that are streams, with their effective settings, and ``provenance`` says where
    each of those settings came from."""

    config: ReconConfig | None
    runs: list[PlannedRun] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)
    complete: bool = True
    skipped: list[SkippedSource] = field(default_factory=list)
    streams: list[PlannedStream] = field(default_factory=list)
    provenance: list[SourcedValue] = field(default_factory=list)
    #: Each output whose tables are compared (its entry has ``changes:``), with the stream it
    #: is, by name, or None for a snapshot entry's: where its change tables are.
    changes: dict[str, str | None] = field(default_factory=dict)

    @property
    def valid(self) -> bool:
        return not self.problems and self.config is not None

    def effects(self) -> list[str]:
        """The union of declared effects; ``unknown`` when any run's type did not declare."""
        found: set[str] = set()
        for run in self.runs:
            found.update(run.effects if run.effects is not None else ["unknown"])
        return sorted(found)


def fan_out(
    entry: CollectorEntry,
    catalog: Mapping[str, SourceEntry],
    accepts: Collection[str] | None = None,
) -> list[tuple[SourceEntry | None, str]]:
    """The (source, output name) pairs a collector entry runs against.

    Pinned (``source:``) → that source only, output named after the collector. No source
    and a non-empty catalog → every catalog source of a kind in ``accepts``, the kinds its
    type accepts (its collector's ``accepts``; None, every kind), output
    ``<collector>-<source>`` (owner ruling 2026-10-22). No catalog → once, with no source. A
    pinned source missing from the catalog, or a catalog with no source of an accepted kind,
    yields nothing; the planner reports either.
    """
    if entry.source:
        src = catalog.get(entry.source)
        return [(src, entry.name)] if src is not None else []
    if catalog:
        return [
            (src, f"{entry.name}-{src.name}")
            for src in catalog.values()
            if accepts is None or src.type in accepts
        ]
    return [(None, entry.name)]


def build_plan(
    raw: Any,
    plugins: Plugins,
    env: Mapping[str, str],
    *,
    base: Path | None = None,
    is_directory: Callable[[Path], bool] | None = None,
) -> Plan:
    """Validate ``raw`` (the parsed config) and resolve its runs.

    Each catalog and collector entry is validated on its own, so one malformed entry does
    not hide the problems in the others. A ``local`` source's relative ``url`` is resolved
    against ``base`` (the project root), so a mission means the same directories wherever
    it is run from. Given ``is_directory``, a ``local`` source a run uses must name a
    directory: a command never runs somewhere its mission did not say. ``env`` is read only
    to warn about a credential variable a used source names and the environment does not
    set.
    """
    warnings = [plugin_warning(b) for b in plugins.broken]
    if not isinstance(raw, dict):
        got = "an empty file" if raw is None else type(raw).__name__
        problem = Problem(
            path="",
            message=f"a config must be a mapping with collectors:, got {got}",
            kind="wrong_shape",
            fix="write a mapping with at least `collectors:`",
        )
        return Plan(config=None, problems=[problem], warnings=warnings, complete=False)

    raw = {k: v for k, v in raw.items() if not _ignored(k)}
    problems = _top_level_problems(raw)
    schedule, scheduling = _schedule(raw)
    problems += scheduling
    sources, sources_whole = _validate_items(raw.get("catalog"), "catalog", SourceEntry, problems)
    entries, entries_whole = _validate_items(
        raw.get("collectors"), "collectors", CollectorEntry, problems
    )
    sources = [(i, _anchored(src, base)) for i, src in sources]
    found, refused = _source_problems(sources, plugins)
    problems += found
    catalog = _catalog(sources, problems)
    unchecked = _unparsed_names(raw.get("catalog"), catalog) if not sources_whole else set()

    runs: list[PlannedRun] = []
    skipped: list[SkippedSource] = []
    produced_by: dict[str, tuple[int, str]] = {}
    used_sources: set[str] = set()
    settings_whole = True
    streams: list[PlannedStream] = []
    provenance: list[SourcedValue] = []
    changing: dict[str, int] = {}
    for i, entry in entries:
        ctype = plugins.collector_types.get(entry.type)
        found, checked = _entry_problems(i, entry, catalog, plugins, unchecked)
        problems.extend(found)
        # Keys a type's schema could not judge (its type unknown, or settings that do not
        # validate) may hide more problems.
        settings_whole = settings_whole and (
            checked is not None or (ctype is None and not entry.settings)
        )
        accepts = ctype.declared.accepts if ctype is not None else None
        if not entry.source and accepts is not None:
            passed = [src for src in catalog.values() if src.type not in accepts]
            skipped += [SkippedSource(entry.name, src.name, src.type) for src in passed]
            problems.extend(_no_accepted_source(i, entry, catalog, accepts, plugins, unchecked))
        is_stream = entry.window is not None or (ctype is not None and ctype.unbounded)
        targets = fan_out(entry, catalog, accepts)
        if is_stream:
            problems.extend(_stream_problems(i, entry, targets))
            if ctype is not None:
                stream, values, unset = _stream(i, entry, ctype)
                streams.append(stream)
                if entry.paginate is not None:
                    values = _crawled(i, entry, targets, values)
                provenance += values
                warnings += unset
        else:
            problems.extend(_not_a_stream(i, entry))
            values, unset = _snapshot_retain(i, entry, schedule)
            provenance += values
            warnings += unset
            if entry.paginate is not None:
                problems.extend(_position_problems(i, entry))
                values, short = _paginate(i, entry, targets, raw.get("deadline"))
                provenance += values
                warnings += short
        if entry.changes is not None:
            problems.extend(_changes_problems(i, entry, is_stream))
            values, shifting = _changes(i, entry)
            provenance += values
            problems += shifting
        values, ranging = _ranged(i, entry, is_stream)
        provenance += values
        problems += ranging
        for source, output in targets:
            problems.extend(_output_problems(i, output, produced_by))
            for key in _table_keys(output):
                produced_by.setdefault(key, (i, output))
            if entry.changes is not None:
                changing[output] = i
                problems.extend(_change_table_problems(i, output, produced_by))
                for key in _table_keys(changes_output(output)):
                    produced_by.setdefault(key, (i, changes_output(output)))
            if source is not None:
                used_sources.add(source.name)
            # A type's describe sees only a source whose own settings were accepted.
            judged = source is None or source.name not in refused
            if ctype is not None and checked is not None and judged:
                run = _run_of(checked, output, source, ctype)
                problems.extend(p for p in _run_problems(i, run, ctype) if p not in problems)
                name = entry.name if is_stream else None
                runs.append(_planned_run(run, entry.name, ctype, stream=name))
        if not targets and ctype is not None and checked is not None:
            # An entry that makes no run (its source is not in the catalog, or none is of a
            # kind it takes, each its own problem) is still checked, as a run with no source:
            # every problem at once, but the source's, which is said already.
            run = _run_of(checked, entry.name, None, ctype)
            at_source = f"collectors.{i}.source"
            problems.extend(p for p in _run_problems(i, run, ctype)
                            if p.path != at_source and p not in problems)  # fmt: skip

    subscriptions, subscriptions_whole = _validate_items(
        raw.get("subscriptions"), "subscriptions", SubscriptionSpec, problems
    )
    problems[:] = [_named_by_type(problem, plugins) for problem in problems]
    found, values, uses = _subscription_problems(
        subscriptions, changing, dict(entries), plugins, warnings
    )
    problems += found
    provenance += values

    provenance += _rate_limits(sources, used_sources)
    if is_directory is not None:
        problems += _directory_problems(sources, used_sources, is_directory, base)
    warnings += _credential_warnings(sources, used_sources - refused, env, plugins)
    warnings += _delivery_env(uses, env, scheduled=schedule is not None)
    if schedule is not None:
        warnings += _unscheduled_env(sources, used_sources - refused, plugins)
        warnings += _unpinned_packages(runs, entries, sources, uses)
    config = None
    if not problems:
        deadline = raw.get("deadline")
        if schedule is not None:
            # A tick's subscriptions deliver in turn: the budget is their deadlines summed.
            delivering = sum(s.deliver.deadline for _, s in subscriptions if s.deliver)
            provenance += _scheduled(schedule, raw, delivering)
            if deadline is None:
                deadline = schedule.deadline_beside(delivering)
            if deadline + delivering > schedule.every:
                warnings.append(_tick_overrun(schedule, deadline, delivering))
        config = ReconConfig(
            catalog=[src for _, src in sources],
            collectors=[entry for _, entry in entries],
            preserve_raw=raw.get("preserve_raw", False),
            deadline=deadline,
            schedule=schedule,
            subscriptions=[subscription for _, subscription in subscriptions],
        )
        provenance += effective(config, set(raw), provenance)
    return Plan(
        config=config,
        runs=runs,
        problems=problems,
        warnings=warnings,
        complete=sources_whole
        and entries_whole
        and settings_whole
        and subscriptions_whole
        and not refused,
        skipped=skipped,
        streams=streams,
        provenance=provenance,
        changes={
            output: next((st.name for st in streams if st.index == i), None)
            for output, i in changing.items()
        },
    )


#: The source kinds whose ``url`` is a path on this host, relative to the project root.
_PATH_KINDS = frozenset({"local", "file"})


def _anchored(source: SourceEntry, base: Path | None) -> SourceEntry:
    if source.type not in _PATH_KINDS or base is None or Path(source.url).is_absolute():
        return source
    return source.model_copy(update={"url": str(base / source.url)})


def _run_of(
    entry: CollectorEntry, output: str, source: SourceEntry | None, ctype: InstalledType
) -> Run:
    """The run of ``entry`` (whose settings its type's schema accepted) for ``output``."""
    target = entry if output == entry.name else entry.model_copy(update={"name": output})
    settings = None if ctype.settings is None else ctype.settings.model_validate(entry.settings)
    return Run(target, source, settings)


def _planned_run(
    run: Run, collector: str, ctype: InstalledType, *, stream: str | None = None
) -> PlannedRun:
    declared = ctype.declared
    entry = run.entry
    return PlannedRun(
        output=entry.name,
        collector=collector,
        type=entry.type,
        source=run.source.name if run.source else None,
        type_url=entry.type_url,
        effects=sorted(declared.effects) if declared.effects is not None else None,
        detail=dict(declared.describe(run)),
        stream=stream,
    )


def _stream(
    i: int, entry: CollectorEntry, ctype: InstalledType
) -> tuple[PlannedStream, list[SourcedValue], list[Problem]]:
    """A stream entry's effective settings, where each came from, and the warning when it
    keeps every window by default."""
    at = f"collectors.{i}"
    values: list[SourcedValue] = []
    if entry.window is None:
        window = WindowSpec(seconds=DEFAULT_WINDOW_S)
        note = f"a {entry.type} collector's records do not end, and the entry sets no window:"
        values.append(SourcedValue(path=f"{at}.window.seconds", value=DEFAULT_WINDOW_S,
                                   origin="recon", note=note))  # fmt: skip
    else:
        window = entry.window
        values += [
            SourcedValue(path=f"{at}.window.{key}", value=value, origin="mission")
            for key, value in window.model_dump(exclude_none=True).items()
        ]
    given = entry.buffer or BufferSpec()
    for key in ("records", "bytes", "max_record_bytes"):
        origin: Origin = "mission" if key in given.model_fields_set else "recon"
        values.append(SourcedValue(path=f"{at}.buffer.{key}", value=getattr(given, key),
                                   origin=origin))  # fmt: skip
    overflow: Overflow
    if given.overflow is not None:
        overflow = given.overflow
        values.append(SourcedValue(path=f"{at}.buffer.overflow", value=overflow,
                                   origin="mission"))  # fmt: skip
    else:
        records = ctype.declared.records
        overflow = default_overflow("source" if records == "unbounded_source_paced" else "recon")
        note = f"the {entry.type} type declares records: {records}"
        values.append(SourcedValue(path=f"{at}.buffer.overflow", value=overflow, origin="type",
                                   note=note))  # fmt: skip
    retain: Retain = entry.retain if entry.retain is not None else "all"
    shown = retain if isinstance(retain, str) else retain.model_dump(exclude_none=True)
    unset = entry.retain is None
    values.append(
        SourcedValue(
            path=f"{at}.retain",
            value=shown,
            origin="recon" if unset else "mission",
            note="no window is removed unless the mission says so" if unset else "",
        )
    )
    stream = PlannedStream(i, entry.name, window, given.model_copy(update={"overflow": overflow}),
                           overflow, retain)  # fmt: skip
    return stream, values, [_retain_unset(at, entry.name, window)] if unset else []


def _retain_unset(at: str, name: str, window: WindowSpec) -> Problem:
    """The warning for a stream that keeps every window because its entry says nothing."""
    if window.seconds is not None:
        per_day = 86400 / window.seconds
        growth = f"up to {per_day:g} windows a day, one each {window.seconds:g}s"
        keep = f"retain: {{archives: {max(1, int(per_day))}}} keeps a day of them"
    else:
        bound = f"{window.records} records" if window.records else f"{window.bytes} bytes"
        growth = f"a window each {bound}"
        keep = "retain: {archives: 100} keeps the last 100"
    size = f", each at most {window.bytes} bytes of records" if window.bytes else ""
    return Problem(
        path=f"{at}.retain",
        message=f"stream {name} keeps every window it seals ({growth}{size}), and nothing removes "
        f"them",
        kind="retain_unset",
        fix=f"{keep}; retain: {{seconds: 2592000}} keeps 30 days of them; or write retain: all "
        "to keep every window and say so",
    )


def _stream_problems(
    i: int, entry: CollectorEntry, targets: list[tuple[SourceEntry | None, str]]
) -> list[Problem]:
    """What a stream's entry may not hold: more than one run, a deadline, a normalize column
    named as a record's position, or a record larger than its buffer."""
    at = f"collectors.{i}"
    problems = []
    if len(targets) > 1:
        names = ", ".join(source.name for source, _ in targets if source is not None)
        problems.append(
            Problem(
                path=f"{at}.source",
                message=f"a stream runs against one source, and collector {entry.name!r} would run "
                f"against {len(targets)}: {names}",
                kind="invalid_value",
                fix="pin one with source:, and add a collector for each other source to stream",
            )
        )
    if entry.deadline is not None:
        problems.append(
            Problem(
                path=f"{at}.deadline",
                message="a stream's window ends by window:, and as a success; deadline: bounds a "
                "snapshot table, and would fail the window",
                kind="invalid_value",
                fix="remove deadline:, and bound each window with window: {seconds: N}",
                got=entry.deadline,
            )
        )
    problems += _position_problems(i, entry)
    if entry.window is not None and entry.window.pages is not None and entry.paginate is None:
        problems.append(
            Problem(
                path=f"{at}.window.pages",
                message=f"window: {{pages}} ends a window after the pages a crawl reads, and "
                f"collector "
                f"{entry.name!r} reads none (it has no paginate:): its windows would never end "
                "by pages",
                kind="invalid_value",
                fix="bound its windows by records, seconds or bytes, or add paginate: to read "
                "its source page by page (recon --skill -r pagination)",
                got=entry.window.pages,
            )
        )
    buffer = entry.buffer
    dropping = buffer is not None and buffer.overflow in ("drop_newest", "drop_oldest")
    if dropping and entry.paginate is not None:
        assert buffer is not None
        problems.append(
            Problem(
                path=f"{at}.buffer.overflow",
                message=f"overflow: {buffer.overflow} drops records a crawl read, and a crawl that "
                "reads its source page by page (paginate:) goes on past a page its page log "
                "names, so a record dropped from it is never read again",
                kind="invalid_value",
                fix="overflow: block (the default for api): the crawl waits for room, and its "
                "source is asked for no page sooner than the windows are written",
                got=buffer.overflow,
            )
        )
    if buffer is not None and buffer.max_record_bytes > buffer.bytes:
        problems.append(
            Problem(
                path=f"{at}.buffer.max_record_bytes",
                message=f"a record of up to {buffer.max_record_bytes} bytes is kept, and the "
                f"buffer "
                f"holds {buffer.bytes}: such a record would fit no buffer",
                kind="invalid_value",
                fix="raise buffer.bytes to max_record_bytes or more, or lower max_record_bytes",
                got=buffer.max_record_bytes,
            )
        )
    return problems


def _crawled(
    i: int,
    entry: CollectorEntry,
    targets: list[tuple[SourceEntry | None, str]],
    values: list[SourcedValue],
) -> list[SourcedValue]:
    """A stream that crawls (ruling P4): its crawl's cap, ``paginate.pages`` (the most pages
    one crawl reads, across its windows and runs, which ends the stream as its last page
    does), and on its window's ``pages``, the least seconds a window of them takes at its
    source's rate limit (``(pages - burst) / rps``), as a snapshot's crawl says it against
    its deadline."""
    spec = entry.paginate
    assert spec is not None
    origin: Origin = "mission" if "pages" in spec.model_fields_set else "recon"
    note = (
        "the most pages one crawl reads, across its windows and runs; its end, or this cap "
        "(truncated, paginate_pages), ends the stream, and a run after it crawls again"
    )
    cap = SourcedValue(path=f"collectors.{i}.paginate.pages", value=spec.pages, origin=origin,
                       note=note)  # fmt: skip
    [(source, _)] = targets or [(None, entry.name)]
    window = entry.window.pages if entry.window is not None else None
    if source is None or window is None:
        return [*values, cap]
    rate = source.rate_limit
    floor = crawl_floor_s(window, burst=rate.burst, rps=rate.rps)
    said = (
        f"each window of {window} page(s) takes at least {floor:g}s at source "
        f"{source.name!r}'s rate_limit ({rate.rps:g} rps, burst {rate.burst})"
    )
    path = f"collectors.{i}.window.pages"
    noted = [v.model_copy(update={"note": said}) if v.path == path else v for v in values]
    return [*noted, cap]


def _position_problems(i: int, entry: CollectorEntry) -> list[Problem]:
    """A ``normalize:`` column named as the field recon keeps a record's position in, in an
    entry whose records carry one (a stream's, a paginated table's)."""
    if POSITION_FIELD not in (entry.normalize or {}):
        return []
    return [
        Problem(
            path=f"collectors.{i}.normalize.{POSITION_FIELD}",
            message=f"{POSITION_FIELD} is the field recon keeps a record's position in its source "
            f"in "
            "(a stream's, or a paginated table's), and writes beside the columns normalize: makes",
            kind="name_taken",
            fix=f"name the column something else; {POSITION_FIELD} is in every row already",
            got=POSITION_FIELD,
        )
    ]


def _paginate(
    i: int,
    entry: CollectorEntry,
    targets: list[tuple[SourceEntry | None, str]],
    deadline: Any,
) -> tuple[list[SourcedValue], list[Problem]]:
    """A paginated entry's cap and where it came from, its note saying, for each run, the
    least seconds its crawl takes at its source's rate limit (``(pages - burst) / rps``)
    against the deadline that bounds its table: the floor is no key a mission writes, so it has
    no path of its own (Knuth, round-4 review S2); and a warning for each run whose deadline is
    shorter than that."""
    spec = entry.paginate
    assert spec is not None
    at = f"collectors.{i}.paginate"
    origin: Origin = "mission" if "pages" in spec.model_fields_set else "recon"
    notes: list[str] = []
    warnings: list[Problem] = []
    # The mission's deadline as written: one that is not a number is its own problem.
    numeric = isinstance(deadline, int | float) and not isinstance(deadline, bool)
    written = [
        (entry.deadline, f"collectors.{i}.deadline"),
        (deadline if numeric else None, "deadline"),
    ]
    bounds = [(seconds, path) for seconds, path in written if seconds is not None]
    for source, output in targets:
        if source is None:
            continue
        rate = source.rate_limit
        floor = crawl_floor_s(spec.pages, burst=rate.burst, rps=rate.rps)
        bound = min(bounds, key=lambda bounded: bounded[0], default=None)
        against = f"the deadline ({bound[1]}: {bound[0]:g}s)" if bound else "no deadline: bounds it"
        notes.append(
            f"{output}: {spec.pages} page(s) at source {source.name!r}'s rate_limit "
            f"({rate.rps:g} rps, burst {rate.burst}) take at least {floor:g}s; {against}"
        )
        if bound is not None and floor > bound[0]:
            warnings.append(
                Problem(
                    path=bound[1],
                    message=f"{output} may read {spec.pages} page(s), which take at least "
                    f"{floor:g}s at "
                    f"source {source.name!r}'s rate_limit, past the deadline of {bound[0]:g}s: "
                    "a crawl that long fails its table as transient",
                    kind="deadline_short",
                    fix=f"raise {bound[1]} to {floor:g} or more, lower paginate.pages on "
                    f"collector {entry.name!r}, or raise the source's rate_limit if the API "
                    "allows it",
                    got=bound[0],
                )
            )
    note = "; ".join(notes)
    return [SourcedValue(path=f"{at}.pages", value=spec.pages, origin=origin, note=note)], warnings


def _not_a_stream(i: int, entry: CollectorEntry) -> list[Problem]:
    """``buffer:`` on an entry that is no stream: it would do nothing."""
    if entry.buffer is None:
        return []
    return [
        Problem(
            path=f"collectors.{i}.buffer",
            message=f"buffer: is a stream's, and collector {entry.name!r} is not one: its type's "
            "records end, and it sets no window:",
            kind="invalid_value",
            fix="add window: to collect it as a stream, or remove buffer:",
        )
    ]


def _snapshot_retain(
    i: int, entry: CollectorEntry, schedule: ScheduleSpec | None
) -> tuple[list[SourcedValue], list[Problem]]:
    """A snapshot entry's ``retain:`` (Knuth, round-4 review S1), with where it came from, and
    the warning for a scheduled mission whose entry keeps every archive by default: each tick
    adds a whole table, and its told index, for ever."""
    at = f"collectors.{i}"
    unset = entry.retain is None
    retain: Retain = entry.retain if entry.retain is not None else "all"
    shown = retain if isinstance(retain, str) else retain.model_dump(exclude_none=True)
    value = SourcedValue(
        path=f"{at}.retain",
        value=shown,
        origin="recon" if unset else "mission",
        note="no archive is removed unless the mission says so" if unset else "",
    )
    if not unset or schedule is None:
        return [value], []
    per_day = max(1, DAY_S // schedule.every)
    warning = Problem(
        path=f"{at}.retain",
        message=f"collector {entry.name!r} keeps every archive a tick makes ({per_day} a day, one "
        f"each "
        f"{schedule.every}s, each its whole table), and nothing removes them",
        kind="retain_unset",
        fix=f"retain: {{archives: {per_day}}} keeps a day of them; retain: {{seconds: 2592000}} "
        "keeps 30 days; or write retain: all to keep every archive and say so",
    )
    return [value], [warning]


def _schedule(raw: dict[Any, Any]) -> tuple[ScheduleSpec | None, list[Problem]]:
    """The mission's ``schedule:``, None when it has none or it does not validate; and the
    problems with it, an ``every`` no scheduler keeps fixed by the nearest one that does."""
    if raw.get("schedule") is None:
        return None, []
    try:
        return ScheduleSpec.model_validate(raw["schedule"]), []
    except ValidationError as exc:
        problems = _from_pydantic("schedule", ScheduleSpec, exc)
    return None, [
        p.model_copy(update={"fix": every_fix(p.got)})
        if p.path == "schedule.every" and p.kind == "invalid_value" and isinstance(p.got, int)
        else p
        for p in problems
    ]


def _tick_overrun(schedule: ScheduleSpec, deadline: float, delivering: float) -> Problem:
    """The warning for a scheduled mission whose survey's ``deadline`` and deliveries (in turn,
    so summed) together outlast ``every``: the next tick would find the last one still running.
    The kind is ``status``'s for a schedule that did (``schedule_overrun``): one thing, one
    word, one next step."""
    return Problem(
        path="deadline",
        message=f"a tick's survey may take {deadline:g}s (deadline:) and its delivery "
        f"{delivering:g}s "
        f"(each deliver.deadline summed: subscriptions deliver in turn), "
        f"{deadline + delivering:g}s in all, longer than "
        f"schedule.every ({schedule.every}s): the next tick would come while this one runs",
        kind="schedule_overrun",
        fix="raise schedule.every, or lower deadline: or deliver.deadline so the two fit in it",
        got=deadline + delivering,
    )


def _scheduled(
    schedule: ScheduleSpec, raw: dict[Any, Any], delivering: float = 0.0
) -> list[SourcedValue]:
    """Where a scheduled mission's settings came from: its ``schedule:`` and its ``deadline``,
    which defaults to a share of ``every`` less what its deliveries may take."""
    given = raw["schedule"]
    values = [
        SourcedValue(path="schedule.every", value=schedule.every, origin="mission"),
        SourcedValue(
            path="schedule.missed",
            value=schedule.missed,
            origin="mission" if "missed" in given else "recon",
            note=""
            if "missed" in given
            else "ticks missed while the host was away run once, coalesced, when it is back",
        ),
    ]
    if raw.get("deadline") is None:
        note = (f"a scheduled mission's: 0.8 × schedule.every ({schedule.every} s), so a tick "
                "ends before the next is due")  # fmt: skip
        if delivering:
            note += (f", less each deliver.deadline summed ({delivering:g} s: subscriptions "
                     "deliver in turn), at least 0.2 × schedule.every")  # fmt: skip
        value = schedule.deadline_beside(delivering)
        values.append(SourcedValue(path="deadline", value=value, origin="recon", note=note))
    else:
        values.append(SourcedValue(path="deadline", value=raw["deadline"], origin="mission"))
    return values


def _ignored(key: Any) -> bool:
    return isinstance(key, str) and key.startswith(IGNORED_KEY_PREFIX)


def _top_level_problems(raw: dict[Any, Any]) -> list[Problem]:
    problems = []
    for key in raw:
        if key not in _TOP_LEVEL_KEYS:
            problems.append(
                Problem(
                    path=str(key),
                    message=f"unknown key; a config has: {', '.join(_TOP_LEVEL_KEYS)} "
                    f"(a top-level key beginning with {IGNORED_KEY_PREFIX} is ignored)",
                    kind="unknown_key",
                    fix=f"remove {key!r}, correct its spelling, or prefix it with "
                    f"{IGNORED_KEY_PREFIX} to keep it as a note",
                    got=str(key),
                    allowed=_TOP_LEVEL_KEYS,
                )
            )
    if "collectors" not in raw:
        problems.append(
            Problem(
                path="collectors",
                message="required: list at least one collector",
                kind="missing_key",
                fix="add `collectors:` with at least one entry",
            )
        )
    elif isinstance(raw["collectors"], list) and not raw["collectors"]:
        problems.append(
            Problem(
                path="collectors",
                message="empty: list at least one collector",
                kind="missing_key",
                fix="add at least one entry under `collectors:`",
            )
        )
    deadline = raw.get("deadline")
    if deadline is not None and (
        isinstance(deadline, bool)
        or not isinstance(deadline, int | float)
        or not 0 < deadline < float("inf")  # NaN compares false either way
    ):
        problems.append(
            Problem(
                path="deadline",
                message="must be a finite number of seconds above 0",
                kind="invalid_value",
                fix="deadline: 600 (the seconds the whole survey may take), or remove it",
                got=_scalar(deadline),
            )
        )
    if not isinstance(raw.get("preserve_raw", False), bool):
        problems.append(
            Problem(
                path="preserve_raw",
                message="must be true or false",
                kind="wrong_shape",
                fix="preserve_raw: true",
                got=_scalar(raw["preserve_raw"]),
                allowed=("true", "false"),
            )
        )
    return problems


def _validate_items[M: BaseModel](
    raw: Any, key: str, model: type[M], problems: list[Problem]
) -> tuple[list[tuple[int, M]], bool]:
    """The entries under ``key`` that parse, and whether every entry did. An entry whose
    only fault is unknown keys is parsed again without them, so its other checks still run."""
    if raw is None:
        return [], True
    if not isinstance(raw, list):
        problems.append(
            Problem(
                path=key,
                message=f"must be a list, got {type(raw).__name__}",
                kind="wrong_shape",
                fix=f"make {key}: a list",
            )
        )
        return [], False
    parsed: list[tuple[int, M]] = []
    whole = True
    for i, item in enumerate(raw):
        try:
            parsed.append((i, model.model_validate(item)))
            continue
        except ValidationError as exc:
            problems.extend(_from_pydantic(f"{key}.{i}", model, exc))
            known = _without_unknown_keys(item, exc)
        try:
            parsed.append((i, model.model_validate(known)))
        except ValidationError:
            whole = False
    return parsed, whole


def _without_unknown_keys(item: Any, exc: ValidationError) -> Any:
    """``item`` with every key pydantic refused as unknown taken out."""
    if not isinstance(item, dict):
        return item
    pruned = {**item}
    for err in exc.errors():
        if err["type"] != "extra_forbidden":
            continue
        *parents, last = (part for part in err["loc"] if not _member_label(part))
        holder: Any = pruned
        for part in parents:
            child = holder.get(part) if isinstance(holder, dict) else None
            if isinstance(child, dict):
                child = holder[part] = {**child}
            holder = child
        if isinstance(holder, dict):
            holder.pop(last, None)
    return pruned


def _member_label(part: int | str) -> bool:
    """Whether a part of pydantic's error location names a member of a union, not a key:
    ``literal['all']``, ``function-after[_one_rule(), RetainSpec]``, ``RetainSpec``. A config
    key is lower case and holds no bracket."""
    return isinstance(part, str) and ("[" in part or part[:1].isupper())


def _other_member(err: Mapping[str, Any]) -> bool:
    """Whether an error under a union is the member the value was not written for: ``all``
    refused for a mapping, or a mapping's model refused for a word. Each value gets the
    errors of the shape it has."""
    value = err.get("input")
    if err["type"] == "literal_error":
        return isinstance(value, dict)
    return err["type"] in ("model_type", "dict_type") and isinstance(value, str)


def _from_pydantic(prefix: str, model: type[BaseModel], exc: ValidationError) -> list[Problem]:
    problems = []
    for err in exc.errors():
        if any(_member_label(part) for part in err["loc"]):
            if _other_member(err):
                continue
            err = {**err, "loc": tuple(p for p in err["loc"] if not _member_label(p))}
        path = ".".join([prefix, *(str(part) for part in err["loc"])])
        kind = _problem_kind(err)
        # A schema that knows the way out says it, as ``fix`` in its error's context.
        fix = (err.get("ctx") or {}).get("fix") or {
            "unknown_key": f"remove {path} or correct its spelling",
            "missing_key": f"set {path}",
        }.get(kind, f"correct {path}")
        problems.append(
            Problem(
                path=path,
                message=err["msg"],
                kind=kind,
                fix=fix,
                got=None if kind == "missing_key" else _scalar(err.get("input")),
                allowed=_allowed(model, err),
            )
        )
    return problems


def _problem_kind(err: Mapping[str, Any]) -> str:
    error_type = str(err["type"])
    if error_type in _PYDANTIC_KINDS:
        return _PYDANTIC_KINDS[error_type]
    return "wrong_shape" if error_type.endswith(("_type", "_parsing")) else "invalid_value"


def _allowed(model: type[BaseModel], err: Mapping[str, Any]) -> tuple[str, ...]:
    """The legal values where pydantic's error implies a closed set: the keys a mapping takes,
    or a literal's values."""
    if err["type"] == "extra_forbidden":
        return _keys_at(model, err["loc"][:-1])
    if err["type"] == "literal_error":
        return tuple(_QUOTED.findall(str((err.get("ctx") or {}).get("expected", ""))))
    return ()


def _keys_at(model: type[BaseModel], loc: tuple[int | str, ...]) -> tuple[str, ...]:
    current = model
    for part in loc:
        info = current.model_fields.get(part) if isinstance(part, str) else None
        nested = _model_in(info.annotation) if info is not None else None
        if nested is None:
            return ()
        current = nested
    return tuple(sorted(current.model_fields))


def _model_in(annotation: Any) -> type[BaseModel] | None:
    """The model an annotation names, alone or in an optional."""
    for candidate in (annotation, *get_args(annotation)):
        if isinstance(candidate, type) and issubclass(candidate, BaseModel):
            return candidate
    return None


def _scalar(value: Any) -> str | int | float | bool | None:
    return value if isinstance(value, str | int | float | bool) else None


def _catalog(
    sources: list[tuple[int, SourceEntry]], problems: list[Problem]
) -> dict[str, SourceEntry]:
    catalog: dict[str, SourceEntry] = {}
    for i, src in sources:
        if src.name in catalog:
            problems.append(
                Problem(
                    path=f"catalog.{i}.name",
                    message=f"duplicate source name {src.name!r}",
                    kind="name_taken",
                    fix="give each catalog source its own name",
                    got=src.name,
                )
            )
        catalog[src.name] = src
    return catalog


def _unparsed_names(raw: Any, catalog: Mapping[str, SourceEntry]) -> set[str]:
    """The names of the catalog sources that did not parse: a collector that names one is
    not told it is missing, since the source's own problems are already reported."""
    items = raw if isinstance(raw, list) else []
    names = {item.get("name") for item in items if isinstance(item, dict)}
    return {name for name in names if isinstance(name, str) and name not in catalog}


def _entry_problems(
    i: int,
    entry: CollectorEntry,
    catalog: Mapping[str, SourceEntry],
    plugins: Plugins,
    unchecked: set[str],
) -> tuple[list[Problem], CollectorEntry | None]:
    """The entry's problems, and the entry its type's hooks were run on: without the keys
    found unknown, so the rest is still checked; None when its settings could not be
    checked (an unknown type, or settings its schema refuses for more than unknown keys)."""
    at = f"collectors.{i}"
    problems = []
    ctype = plugins.collector_types.get(entry.type)
    checked: CollectorEntry | None = None
    if ctype is None:
        problems.append(_unknown_type(at, entry.type, plugins))
    else:
        found, checked = _settings_problems(at, entry, ctype)
        problems += found
    if ctype is not None and (mismatch := _kind_problem(at, entry, catalog, ctype, plugins)):
        problems.append(mismatch)
    if entry.source and entry.source not in catalog and entry.source not in unchecked:
        known = ", ".join(sorted(catalog)) or "(empty catalog)"
        problems.append(
            Problem(
                path=f"{at}.source",
                message=f"source {entry.source!r} not in catalog; have: {known}",
                kind="name_unknown",
                fix="name a catalog source, add this one under catalog:, or omit source: "
                "to fan out over the catalog's sources it can use",
                got=entry.source,
                allowed=tuple(sorted(catalog)),
            )
        )
    if entry.extract and (problem := path_problem(entry.extract)) is not None:
        problems.append(
            Problem(
                path=f"{at}.extract",
                message=problem,
                kind="invalid_value",
                fix="use at most one * in the path",
                got=entry.extract,
            )
        )
    paginate = entry.paginate
    if paginate is not None and ctype is not None and not ctype.paged:
        problems.append(
            Problem(
                path=f"{at}.paginate",
                message=f"a {entry.type} collector does not read its source page by page as recon "
                "crawls it, so it takes no paginate:",
                kind="unknown_key",
                fix="remove paginate: (an api collector reads pages)",
                allowed=_entry_keys(ctype),
            )
        )
    elif paginate is not None and paginate.next and (problem := path_problem(paginate.next)):
        problems.append(
            Problem(
                path=f"{at}.paginate.next",
                message=problem,
                kind="invalid_value",
                fix="use at most one * in the path",
                got=paginate.next,
            )
        )
    transforms = tuple(sorted(f"${name}" for name in plugins.transforms))
    for column, message in spec_problems(entry.normalize or {}, plugins.transforms).items():
        unknown = message.startswith("unknown transform")
        reserved = column.startswith(RESERVED_PREFIX)
        problems.append(
            Problem(
                path=f"{at}.normalize.{column}",
                message=message,
                kind="name_unknown" if unknown else "invalid_value",
                fix=f"name the column without the leading {RESERVED_PREFIX!r}"
                if reserved
                else "use an installed transform (recon types --json lists them) and at most "
                "one * per path",
                got=_scalar((entry.normalize or {}).get(column)),
                allowed=transforms if unknown else (),
            )
        )
    return problems, checked


def _run_problems(i: int, run: Run, ctype: InstalledType) -> list[Problem]:
    """The problems the entry's type finds in one of its runs, at paths under the entry."""
    at = f"collectors.{i}"
    return [
        Problem(
            path=f"{at}.{p.path}" if p.path else at,
            message=p.message,
            kind=p.kind,
            fix=p.fix,
            got=p.got,
            allowed=p.allowed,
            source=p.source,
        )  # fmt: skip
        for p in ctype.declared.check(run)
    ]


def _kind_problem(
    at: str,
    entry: CollectorEntry,
    catalog: Mapping[str, SourceEntry],
    ctype: InstalledType,
    plugins: Plugins,
) -> Problem | None:
    """A problem when the entry is pinned to a source of a kind its type cannot use. A
    source of a kind nothing installed adds has its own problem, and gets no second one."""
    source = catalog.get(entry.source) if entry.source else None
    kinds = ctype.declared.accepts
    if source is None or kinds is None or source.type in kinds:
        return None
    if source.type not in source_kinds(plugins):
        return None
    usable = tuple(name for name, src in catalog.items() if src.type in kinds)
    named = f"one of: {', '.join(usable)}" if usable else "one you add under catalog:"
    return Problem(
        path=f"{at}.source",
        message=f"a {entry.type} collector uses a source of kind {', '.join(sorted(kinds))}, and "
        f"{source.name!r} is a {source.type} source",
        kind="invalid_value",
        fix=f"pin a source of a kind it uses ({named}), or use a collector type for a "
        f"{source.type} source",
        got=source.name,
        allowed=usable,
    )


def _settings_problems(
    at: str, entry: CollectorEntry, ctype: InstalledType
) -> tuple[list[Problem], CollectorEntry | None]:
    """The problems in the keys that are the type's own, validated by its schema, and the
    entry to run its hooks on: without the keys found unknown, or None when its settings do
    not validate even without them."""
    settings = entry.settings
    schema = ctype.settings
    if schema is None:  # the type takes no key of its own: each is unknown
        problems = [_unknown_key(at, key, value, ctype) for key, value in settings.items()]
        return problems, _with_settings(entry, {})
    try:
        schema.model_validate(settings)
        return [], entry
    except ValidationError as exc:
        problems = [
            problem.model_copy(update={"allowed": _entry_keys(ctype)})
            if problem.kind == "unknown_key" and problem.path.count(".") == at.count(".") + 1
            else problem
            for problem in _from_pydantic(at, schema, exc)
        ]
        known = _without_unknown_keys(settings, exc)
    try:
        schema.model_validate(known)
    except ValidationError:
        return problems, None
    return problems, _with_settings(entry, known)


def _unknown_key(at: str, key: str, value: Any, ctype: InstalledType) -> Problem:
    return Problem(
        path=f"{at}.{key}",
        message="unknown key: this collector type takes no such setting",
        kind="unknown_key",
        fix=f"remove {at}.{key} or correct its spelling",
        got=_scalar(value),
        allowed=_entry_keys(ctype),
    )


def _entry_keys(ctype: InstalledType) -> tuple[str, ...]:
    """Every key an entry of this type may hold: recon's own and the type's settings."""
    own = set(ctype.settings.model_fields) if ctype.settings is not None else set()
    shared = set(CollectorEntry.model_fields) - (set() if ctype.paged else {"paginate"})
    return tuple(sorted(shared | own))


def _with_settings(entry: CollectorEntry, settings: dict[str, Any]) -> CollectorEntry:
    """``entry`` with ``settings`` as its type's own keys."""
    shared = entry.model_dump(include=set(CollectorEntry.model_fields), exclude_unset=True)
    return CollectorEntry.model_validate({**shared, **settings})


def source_kinds(plugins: Plugins) -> tuple[str, ...]:
    """The source kinds installed at ``recon.source``."""
    return tuple(sorted(plugins.source_kinds))


#: Built-ins recon has removed, by the name a config wrote, and what to write instead: a
#: config naming one is a plan problem that says so, never a type that is quietly another.
REMOVED_TYPES = {
    "web": "type: api with response_format: document (the page fetched and converted to "
    "markdown by its content type, one record: url, title, content, content_type)",
}
REMOVED_KINDS = {"web": "type: api (an HTTP endpoint, which api and sse collectors run against)"}


def _source_problems(
    sources: list[tuple[int, SourceEntry]], plugins: Plugins
) -> tuple[list[Problem], set[str]]:
    """The problems in each source's kind and in the keys that are its kind's own, and the
    sources that could not be judged whole: one of a kind nothing installed adds that has
    keys of its own, or whose own keys its kind's schema refuses, may hide more problems,
    and no type's hook is shown it."""
    installed = source_kinds(plugins)
    problems: list[Problem] = []
    refused: set[str] = set()
    for i, src in sources:
        at = f"catalog.{i}"
        kind = plugins.source_kinds.get(src.type)
        if kind is None:
            removed = REMOVED_KINDS.get(src.type)
            message = (
                f"source kind {src.type!r} was removed from recon in 0.19"
                if removed is not None
                else f"unknown source kind {src.type!r}; installed: "
                f"{', '.join(installed) or '(none)'}"
            )
            problems.append(
                Problem(
                    path=f"{at}.type",
                    message=message,
                    kind="name_unknown",
                    fix=f"write {removed}"
                    if removed is not None
                    else f"use one of: {', '.join(installed)}, or install the package that "
                    f"registers {src.type!r} sources",
                    got=src.type,
                    allowed=installed,
                )
            )
            if src.settings:
                refused.add(src.name)
            continue
        schema = kind.settings
        if schema is None:
            allowed = _source_keys(None)
            for key, value in src.settings.items():
                problems.append(
                    Problem(
                        path=f"{at}.{key}",
                        message=f"unknown key: a {src.type} source takes no such setting",
                        kind="unknown_key",
                        fix=f"remove {at}.{key} or correct its spelling",
                        got=_scalar(value),
                        allowed=allowed,
                    )
                )
            if not src.url:
                problems.append(
                    Problem(
                        path=f"{at}.url",
                        message=f"a {src.type} source needs url:",
                        kind="missing_key",
                        fix=f"set {at}.url",
                    )
                )
            continue
        try:
            schema.model_validate(src.settings)
        except ValidationError as exc:
            problems += [
                problem.model_copy(update={"allowed": _source_keys(schema)})
                if problem.kind == "unknown_key" and problem.path.count(".") == at.count(".") + 1
                else problem
                for problem in _from_pydantic(at, schema, exc)
            ]
            refused.add(src.name)
            continue
        for p in kind.kind.check(src):
            path = f"{at}.{p.path}" if p.path else at
            problems.append(
                Problem(
                    path=path,
                    message=p.message,
                    kind=p.kind,
                    fix=p.fix,
                    got=p.got,
                    allowed=p.allowed,
                    source=p.source,
                )
            )
    return problems, refused


def _source_keys(schema: type[BaseModel] | None) -> tuple[str, ...]:
    """Every key a source may hold: the ones every source has and its kind's own."""
    own = set(schema.model_fields) if schema is not None else set()
    return tuple(sorted(set(SourceEntry.model_fields) | own))


def _unknown_type(at: str, name: str, plugins: Plugins) -> Problem:
    broken = {b.name: b for b in plugins.broken}
    installed = tuple(sorted(plugins.collector_types))
    if name in broken:
        message = f"collector type {name!r} is installed but failed to load: {broken[name].error}"
        fix = "fix or reinstall the package that registers it (recon status --json shows why)"
    elif name in REMOVED_TYPES:
        message = f"collector type {name!r} was removed from recon in 0.19"
        fix = f"write {REMOVED_TYPES[name]}"
    else:
        message = f"unknown collector type {name!r}; installed: {', '.join(installed) or '(none)'}"
        fix = f"use one of: {', '.join(installed) or '(none)'}"
    return Problem(
        path=f"{at}.type",
        message=message,
        kind="name_unknown",
        fix=fix,
        got=name,
        allowed=installed,
    )


def _table_keys(output: str) -> tuple[str, str]:
    """What two outputs may not share: the name SQL knows the table by, which ignores case,
    and the table's file name as a filesystem that ignores case sees it (macOS's default)."""
    return f"view:{table_name(output).lower()}", f"file:{output.casefold()}"


def _output_problems(
    i: int, output: str, produced_by: Mapping[str, tuple[int, str]]
) -> list[Problem]:
    at = f"collectors.{i}.name"
    problems = []
    if any(part in output for part in _NOT_IN_A_NAME):
        problems.append(
            Problem(
                path=at,
                message=f"output {output!r} is not one name: it names one table of the archive, so "
                f"it holds no {', no '.join(_NOT_IN_A_NAME)}",
                kind="invalid_value",
                fix="rename the collector (or, for an output <collector>-<source>, the source)",
                got=output,
            )
        )
    elif not output[:1].isalnum() and not output.startswith("_"):
        problems.append(
            Problem(
                path=at,
                message=f"output {output!r} must start with a letter, a digit or _: it names the "
                "table in the archive, and a name that does not is refused",
                kind="invalid_value",
                fix="rename the collector",
                got=output,
            )
        )
    if output.casefold() in RESERVED_OUTPUTS:
        problems.append(
            Problem(
                path=at,
                message=f"output {output!r} is reserved for a log recon keeps in every archive "
                f"(its "
                "events, its captures)",
                kind="name_taken",
                fix="rename the collector",
                got=output,
            )
        )
    elif suffix := next((s for s in _BESIDE if output.casefold().endswith(f".{s}")), None):
        problems.append(
            Problem(
                path=at,
                message=f"output {output!r} is named as recon names what it keeps beside a table "
                f"(<table>.{suffix}: its {_BESIDE[suffix]})",
                kind="name_taken",
                fix="rename the collector",
                got=output,
            )
        )
    taken = next((produced_by[key] for key in _table_keys(output) if key in produced_by), None)
    if taken is not None and taken[1] == output:
        problems.append(
            Problem(
                path=at,
                message=f"output {output} is also produced by collectors.{taken[0]}",
                kind="name_taken",
                fix="rename one of the two collectors so each output is unique",
                got=output,
            )
        )
    elif taken is not None:
        problems.append(
            Problem(
                path=at,
                message=f"output {output!r} would be one table with the output of "
                f"collectors.{taken[0]} "
                f"({taken[1]!r}): SQL knows both as {table_name(output)}, ignoring case, and a "
                "filesystem that ignores case (macOS's) would keep one file of the two",
                kind="name_taken",
                fix="rename one of the two collectors so the names differ in more than case and "
                "in more than the characters that are not a letter, a digit or _",
                got=output,
            )
        )
    return problems


def _change_table_problems(
    i: int, output: str, produced_by: Mapping[str, tuple[int, str]]
) -> list[Problem]:
    """A problem when ``output``'s change table would be one table with an output already
    named: SQL knows it as ``<output>_changes``."""
    changes = changes_output(output)
    taken = next((produced_by[key] for key in _table_keys(changes) if key in produced_by), None)
    if taken is None:
        return []
    return [
        Problem(
            path=f"collectors.{i}.changes",
            message=f"{output}'s change table, {changes} (SQL: {table_name(changes)}), would be "
            f"one "
            f"table with the output of collectors.{taken[0]} ({taken[1]!r})",
            kind="name_taken",
            fix="rename one of the two collectors",
            got=taken[1],
        )
    ]


def _changes_problems(i: int, entry: CollectorEntry, is_stream: bool) -> list[Problem]:
    """What ``changes:`` may not say: a key or volatile field ``normalize:`` does not make,
    and deletes of a stream, whose windows never yield one."""
    spec = entry.changes
    assert spec is not None
    at = f"collectors.{i}.changes"
    problems = []
    columns = tuple(entry.normalize or ())
    if columns:
        for name in ("key", "volatile"):
            for position, column in enumerate(getattr(spec, name)):
                if column not in columns:
                    problems.append(
                        Problem(
                            path=f"{at}.{name}.{position}",
                            message=f"{column} is not a column normalize: makes, so no record has "
                            f"it",
                            kind="name_unknown",
                            fix=f"name a column of normalize: in changes.{name}",
                            got=column,
                            allowed=columns,
                        )
                    )
    if is_stream and spec.deletes:
        problems.append(
            Problem(
                path=f"{at}.deletes",
                message="a stream's window never yields a delete: a window holds what arrived in "
                "it, "
                "not all its source holds",
                kind="invalid_value",
                fix="remove deletes: (a stream's change tables tell inserts and updates)",
                got=True,
            )
        )
    return problems


#: What a key left unset (None, or an empty string) means, by its path, ``*`` for a list
#: position.
_NONE_MEANS = {
    "deadline": "none: no bound on the survey as a whole; each table keeps its own deadline: "
    "and each request its source's timeout",
    "collectors.*.deadline": "none: no bound of its own beyond the survey's deadline:",
    "collectors.*.extract": "none: each record is the body as parsed",
    "collectors.*.normalize": "none: each record is kept as collected",
    "collectors.*.source": "none: run against every catalog source of a kind its type accepts",
    "catalog.*.user_agent": "none: recon's own User-Agent",
    "catalog.*.auth.headers_helper": "none: no helper prints this source's headers",
    "catalog.*.auth.token": "none: the source is sent no credential",
}


def effective(
    config: ReconConfig, written: set[str], said: Sequence[SourcedValue]
) -> list[SourcedValue]:
    """Every effective value of the config's own keys that ``said`` does not already give, by
    its path, as the mission wrote it (``mission``) or as recon filled it in (``recon``), with
    why when unset means something (``note``): the top level (``written`` names the keys the
    mission wrote there), each catalog source, each collector entry and each subscription. A
    section an entry leaves out that turns a feature on (``window:``, ``paginate:``,
    ``changes:``, ``range:``) is off, and is no default; a type's own settings are the
    mission's, shown in each run; and a section ``said`` reports a key of (a stream's window,
    a crawl, a range) is that report's to say, a bound left unset there being no bound. A
    value is JSON data, as ``model_dump(mode="json")`` gives it."""
    covered = {value.path for value in said}
    found: list[SourcedValue] = []

    def taken(path: str) -> bool:
        return path in covered or any(path.startswith(f"{c}.") for c in covered)

    def walk(model: BaseModel, at: str, given: set[str]) -> None:
        dumped = model.model_dump(mode="json")
        for name, info in type(model).model_fields.items():
            path = f"{at}.{name}" if at else name
            if taken(path) or (at == "" and name in ("catalog", "collectors", "subscriptions")):
                continue
            value = getattr(model, name)
            if isinstance(value, BaseModel):
                if any(c.startswith(f"{path}.") for c in covered):
                    continue  # a section its own reporter said: what it says of it stands
                walk(value, path, set(value.model_fields_set) if name in given else set())
                continue
            if value is None and name not in given and _model_in(info.annotation) is not None:
                continue  # a section left out: its feature is off
            key = ".".join("*" if part.isdigit() else part for part in path.split("."))
            note = _NONE_MEANS.get(key, "") if value in (None, "") else ""
            found.append(SourcedValue(path=path, value=dumped[name],
                                      origin="mission" if name in given else "recon",
                                      note=note))  # fmt: skip

    walk(config, "", written)
    for section, items in (("catalog", config.catalog), ("collectors", config.collectors),
                           ("subscriptions", config.subscriptions)):  # fmt: skip
        for i, item in enumerate(items):
            walk(item, f"{section}.{i}", set(item.model_fields_set))
    return found


def _rate_limits(sources: list[tuple[int, SourceEntry]], used: set[str]) -> list[SourcedValue]:
    """The ``rate_limit`` in effect for each source a run uses, but a ``local`` one, which is
    sent nothing: as written, or recon's default for a source whose limits it does not know
    (ruling R12), each key left out a default."""
    values = []
    for i, source in sources:
        if source.name not in used or source.type == "local":
            continue
        rate = source.rate_limit
        written = rate.model_fields_set if "rate_limit" in source.model_fields_set else set()
        defaulted = [key for key in ("rps", "burst") if key not in written]
        note = (
            "" if not defaulted else
            f"recon's default for a source whose limits it does not know ({DEFAULT_RPS:g} "
            f"request a second, {DEFAULT_BURST} at once): set rate_limit: to what the source "
            "allows" if len(defaulted) == 2 else
            f"{defaulted[0]}: recon's default"
        )  # fmt: skip
        values.append(SourcedValue(
            path=f"catalog.{i}.rate_limit",
            value={"rps": rate.rps, "burst": rate.burst},
            origin="mission" if written else "recon",
            note=note,
        ))  # fmt: skip
    return values


def _ranged(
    i: int, entry: CollectorEntry, is_stream: bool
) -> tuple[list[SourcedValue], list[Problem]]:
    """``range:``'s effective keys, each with where it came from, and what it may not say:
    a stream's (windows are its time), one whose settings never name a ``{range.*}`` (each
    step would ask the same question), ``end`` beside ``last``, a fixed range with no
    ``start``, a step that is no multiple of ``align``, deletes of a table that holds new data
    only, and a placeholder nothing fills; and a ``{range.*}`` in an entry with no ``range:``."""
    at = f"collectors.{i}.range"
    spec = entry.range
    if spec is None:
        if not uses_range(entry.settings):
            return [], []
        return [], [Problem(
            path=f"collectors.{i}",
            message=f"collector {entry.name!r} names a {{range.*}} placeholder and has no range:, "
            f"so "
            "nothing fills it",
            kind="unresolved",
            fix="give it range: (recon --skill -r ranges), or remove the placeholder",
        )]  # fmt: skip
    problems: list[Problem] = []
    if is_stream:
        problems.append(Problem(
            path=at,
            message=f"collector {entry.name!r} is a stream, whose windows are its time: range: is "
            f"a "
            "snapshot entry's", kind="invalid_value",
            fix="remove range:, or window: (and use a type whose records end)",
        ))  # fmt: skip
    if not uses_range(entry.settings):
        problems.append(Problem(
            path=at,
            message=f"collector {entry.name!r} has range: and names no {{range.start}}, "
            "{range.end} or {range.last} in its settings, so every step would ask the same",
            kind="range_unused",
            fix="name the step's bounds where the source takes them (an endpoint's query, a "
            "tool's arguments, a command), or remove range:",
        ))  # fmt: skip
    if spec.end is not None and spec.last is not None:
        problems.append(Problem(
            path=at,
            message="range: takes end (a fixed range) or last (a rolling one), not both",
            kind="range_ambiguous",
            fix="keep start and end for a fixed span, or last for the latest span",
        ))  # fmt: skip
    if spec.end is not None and spec.start is None:
        problems.append(Problem(
            path=f"{at}.start",
            message="a fixed range (range.end) needs range.start",
            kind="missing_key",
            fix="give range.start, the first instant to collect",
        ))  # fmt: skip
    if spec.start is not None and spec.end is not None and spec.end <= spec.start:
        problems.append(Problem(
            path=f"{at}.end",
            message="range.end is not after range.start", kind="invalid_value",
            fix="give a range.end later than range.start",
        ))  # fmt: skip
    if spec.align is not None and spec.step_s % spec.align:
        problems.append(Problem(
            path=f"{at}.step",
            message=f"range.step ({spec.step_s:g}s) is not a multiple of range.align "
            f"({spec.align:g}s), "
            "so the steps would not stay aligned", kind="invalid_value",
            fix="make range.step a multiple of range.align",
            got=spec.step_s,
        ))  # fmt: skip
    if spec.kind != "rolling" and entry.changes is not None and entry.changes.deletes:
        problems.append(Problem(
            path=f"collectors.{i}.changes.deletes",
            message="each table of a continuing or fixed range holds the new source time alone, so "
            "a "
            "key it lacks did not go",
            kind="range_deletes",
            fix="remove changes.deletes (or use range.last, which reads the whole span each run)",
        ))  # fmt: skip
    for written in dict.fromkeys(unknown_placeholders(entry.settings)):
        problems.append(Problem(
            path=f"collectors.{i}",
            message=f"{written} is no placeholder recon fills, so the source would be asked it as "
            f"text", kind="invalid_value",
            fix=f"write {{range.<bound>}} or {{range.<bound>:<format>}}, the bound one of "
            f"{', '.join(BOUNDS)} and the format one of {', '.join(FORMATS)}",
            got=written,
        ))  # fmt: skip
    return _range_values(at, spec), problems


def _range_values(at: str, spec: RangeSpec) -> list[SourcedValue]:
    """Each key of ``range:`` in effect, by where it came from."""
    written = spec.model_fields_set

    def said(key: str, value: Any, note: str = "") -> SourcedValue:
        origin: Origin = "mission" if key in written else "recon"
        return SourcedValue(path=f"{at}.{key}", value=value, origin=origin, note=note)

    kind_note = {"continuing": "neither end nor last: each run goes on from the last one's end",
                 "fixed": "start and end: runs go on until end is collected",
                 "rolling": "last: each run reads the latest span again"}[spec.kind]  # fmt: skip
    values = [SourcedValue(path=f"{at}.kind", value=spec.kind, origin="mission", note=kind_note)]
    if spec.kind != "rolling":
        start = spec.start.isoformat() if spec.start is not None else None
        values.append(said("start", start, "" if start else
                           "none: the first run asks for one step back from the horizon, and "
                           "each after it goes on from the checkpoint"))  # fmt: skip
    if spec.end is not None:
        values.append(said("end", spec.end.isoformat()))
    if spec.last is not None:
        values.append(said("last", spec.last))
    step_note = ("" if "step" in written else
                 "the whole span, one request" if spec.kind == "rolling" else
                 "one request asks for at most this long")  # fmt: skip
    values += [
        said("step", spec.step_s, step_note),
        said("settle", spec.settle, "" if "settle" in written else
             "a range ends this far behind now, for what its source has not settled"),
        said("max_steps", spec.max_steps, "" if "max_steps" in written else
             "a run asks for at most this many steps; a backlog drains over the next runs"),
        said("align", spec.align, "" if "align" in written else "none: steps start where the "
             "last ended"),
    ]  # fmt: skip
    return values


def _changes(i: int, entry: CollectorEntry) -> tuple[list[SourcedValue], list[Problem]]:
    """``changes:``'s effective key, volatile fields and deletes, with where each came from;
    and a problem when deletes are asked of a table an ``offset`` or ``page`` crawl reads,
    whose records shift under it when the source loses one during the crawl."""
    spec = entry.changes
    assert spec is not None
    at = f"collectors.{i}.changes"
    values = [
        SourcedValue(path=f"{at}.{key}", value=getattr(spec, key),
                     origin="mission" if key in spec.model_fields_set else "recon")
        for key in ("key", "volatile", "deletes")
    ]  # fmt: skip
    problems = []
    if spec.deletes and entry.paginate is not None and entry.paginate.type in COUNTED:
        problems.append(
            Problem(
                path=f"{at}.deletes",
                message=f"a {entry.paginate.type} crawl of a source that loses a record while it "
                f"is read "
                "shifts the next record onto a page already read, so it is skipped, and would "
                "be told as deleted",
                kind="invalid_value",
                fix="use link, cursor or header pagination if the API offers one, or set "
                "deletes: false",
                got=True,
            )
        )
    return values, problems


def _named_by_type(problem: Problem, plugins: Plugins) -> Problem:
    """The problem of a ``deliver:`` with no ``type:`` (how one was written before 0.24, when it
    ran a command and nothing else), its fix the form to write."""
    if not (problem.path.endswith(".deliver.type") and problem.kind == "missing_key"):
        return problem
    fix = (
        "name what each row is given to, beside its own keys: deliver: {type: command, command: "
        "/usr/local/bin/notify-mail}, or deliver: {type: webhook, url: https://...}"
    )
    return problem.model_copy(update={"fix": fix, "allowed": tuple(sorted(plugins.deliverers))})


def _deliver_settings(
    at: str, deliver: DeliverSpec, plugins: Plugins
) -> tuple[list[Problem], BaseModel | None]:
    """The problems in a ``deliver:``'s deliverer and in the keys that are its own, and those
    keys as its config type holds them, or None when it does not take them. No problem quotes
    what was written (``got``): a credential may stand where a reference to it belongs."""
    installed = plugins.deliverers.get(deliver.type)
    if installed is None:
        return [_unknown_deliverer(at, deliver.type, plugins)], None
    try:
        return [], installed.settings.model_validate(deliver.settings)
    except ValidationError as exc:
        keys = tuple(sorted({*DeliverSpec.model_fields, *installed.settings.model_fields}))
        own = at.count(".") + 1
        return [
            problem.model_copy(
                update={"got": None, "allowed": keys}
                if problem.kind == "unknown_key" and problem.path.count(".") == own
                else {"got": None}
            )
            for problem in _from_pydantic(at, installed.settings, exc)
        ], None


def _unknown_deliverer(at: str, name: str, plugins: Plugins) -> Problem:
    broken = next((b for b in plugins.broken if b.name == name), None)
    installed = tuple(sorted(plugins.deliverers))
    known = ", ".join(installed) or "(none)"
    return Problem(
        path=f"{at}.type",
        message=f"unknown deliverer {name!r}; installed: {known}"
        if broken is None
        else f"deliverer {name!r} is installed but failed to load: {broken.error}",
        kind="name_unknown",
        fix=f"use one of: {known}, or install the package that registers {name!r}"
        if broken is None
        else "fix or reinstall the package that registers it (recon status --json shows why)",
        got=name,
        allowed=installed,
    )


def _delivery_env(
    uses: Mapping[str, Uses], env: Mapping[str, str], *, scheduled: bool
) -> list[Problem]:
    """A warning for each environment variable a delivery reads that ``env`` does not set
    (``env_unset``), and for each a scheduled mission's reads: a tick runs in the scheduler's
    environment, where it is not set however it is set where the plan runs
    (``env_unscheduled``, as :func:`_unscheduled_env` says of a source's)."""
    warnings = []
    for at, used in uses.items():
        for name, where in used.env.items():
            if not env.get(name):
                warnings.append(
                    Problem(
                        path=f"{at}.{where}",
                        message=f"{name} is not set, and a delivery reads it",
                        kind="env_unset",
                        fix=f"set {name}",
                        got=name,
                    )
                )
            if scheduled:
                warnings.append(
                    Problem(
                        path=f"{at}.{where}",
                        message=f"{name} is read from the environment, and a scheduled tick runs "
                        "in the scheduler's, not your shell's: a tick's delivery will not have it",
                        kind="env_unscheduled",
                        fix=f"name it as {where}: file:PATH (a file only you can read, mode "
                        "0600), then `recon schedule install` again",
                        got=name,
                    )
                )
    return warnings


def _subscription_problems(
    subscriptions: list[tuple[int, SubscriptionSpec]],
    changing: Mapping[str, int],
    entries: Mapping[int, CollectorEntry],
    plugins: Plugins,
    warnings: list[Problem],
) -> tuple[list[Problem], list[SourcedValue], dict[str, Uses]]:
    """What is wrong in ``subscriptions:``; each one's settings, with where they came from; and
    what each ``deliver:`` uses of this host, by its path. Wrong are a name given twice, a
    ``deliver:`` its deliverer does not take, an output no entry with ``changes:`` makes, and a
    ``match:`` field no change row has (ruling R2: checked against the change row's schema here,
    at plan time): ``op``, ``key.<field>`` of the entry's ``changes.key``, or
    ``record.<field>``, one of its ``normalize:`` columns when it has some. A deliverer that
    cannot say what it uses is one of ``warnings``: its own rows wait, and nothing else."""
    problems: list[Problem] = []
    values: list[SourcedValue] = []
    uses: dict[str, Uses] = {}
    named: set[str] = set()
    for i, subscription in subscriptions:
        at = f"subscriptions.{i}"
        if subscription.name in named:
            problems.append(
                Problem(
                    path=f"{at}.name",
                    message=f"subscription {subscription.name!r} is named twice",
                    kind="name_taken",
                    fix="give each subscription its own name",
                    got=subscription.name,
                )
            )
        named.add(subscription.name)
        origin: Origin = "mission" if "match" in subscription.model_fields_set else "recon"
        values.append(
            SourcedValue(
                path=f"{at}.match",
                value=subscription.match,
                origin=origin,
                note="" if origin == "mission" else "no match: every change row of the output",
            )
        )
        lagging = "max_lag" in subscription.model_fields_set
        values.append(
            SourcedValue(
                path=f"{at}.max_lag",
                value=subscription.max_lag,
                origin="mission" if lagging else "recon",
                note="" if lagging else "30 days: retain: keeps what it has not acked that long",
            )
        )
        deliver = subscription.deliver
        if deliver is not None:
            found, settings = _deliver_settings(f"{at}.deliver", deliver, plugins)
            problems += found
            if settings is not None:
                installed = plugins.deliverers[deliver.type]
                values += _delivered(f"{at}.deliver", deliver, installed, settings)
                try:
                    uses[f"{at}.deliver"] = installed.uses(settings)
                except ReconError as exc:
                    warnings.append(
                        Problem(path=f"{at}.deliver.type", message=exc.message,
                                kind="plugin_broken", fix=exc.fix or "", got=deliver.type)
                    )  # fmt: skip
        if subscription.output not in changing:
            problems.append(
                Problem(
                    path=f"{at}.output",
                    message=f"{subscription.output!r} is no output of a collector with changes:, "
                    f"so it "
                    "has no change rows to read",
                    kind="name_unknown",
                    fix="name an output whose collector has changes: {key: [<field>]}",
                    got=subscription.output,
                    allowed=tuple(sorted(changing)),
                )
            )
            continue
        entry = entries[changing[subscription.output]]
        assert entry.changes is not None
        columns = tuple(entry.normalize or ())
        if deliver is not None:
            for position, wanted in enumerate(deliver.fields):
                if columns and wanted not in columns:
                    problems.append(
                        Problem(
                            path=f"{at}.deliver.fields.{position}",
                            message=f"{wanted} is not a column normalize: makes, so no record has "
                            f"it",
                            kind="name_unknown",
                            fix="name a column of normalize: in deliver.fields",
                            got=wanted,
                            allowed=columns,
                        )
                    )
        allowed = (
            *ROW_FIELDS,
            *(f"key.{field}" for field in entry.changes.key),
            *(f"record.{column}" for column in columns),
        )
        for wanted in subscription.match:
            part, name = match_field(wanted)
            known = (
                part in ROW_FIELDS
                or (part == "key" and name in entry.changes.key)
                or (part == "record" and (not columns or name in columns))
            )
            if not known:
                problems.append(
                    Problem(
                        path=f"{at}.match.{wanted}",
                        message=f"{wanted} is no field of a change row of {subscription.output}: a "
                        f"row is "
                        "{op, key, record}, its key the fields of changes.key"
                        + (", its record the columns of normalize:" if columns else ""),
                        kind="name_unknown",
                        fix="match op, key.<field> or record.<field>, as the change row holds them",
                        got=wanted,
                        allowed=allowed,
                    )
                )
    return problems, values, uses


def _delivered(
    at: str, deliver: DeliverSpec, installed: InstalledDeliverer, settings: BaseModel
) -> list[SourcedValue]:
    """``deliver:``'s effective settings, each with where it came from: what the rows are given
    to, its own keys as its config type describes them, then recon's: the fields a delivery
    carries, how many rows one gives one at a time, the attempts before a row is set aside, the
    seconds a delivery and each row may take, and the characters a string keeps."""
    notes = {
        "fields": "no record field: a delivery carries the row's op, output and key, no body",
        "max_per_tick": "rows given one at a time a delivery; the rest as one row counting them",
        "attempts": "times a row that fails is given before it is set aside",
        "deadline": "seconds one delivery of the subscription may take, every row included",
        "timeout": "seconds giving one row may take",
        "max_chars": "characters each string of a row keeps",
    }
    own = settings.model_dump(mode="json")
    values = [SourcedValue(path=f"{at}.type", value=deliver.type, origin="mission",
                           note=installed.summary)]  # fmt: skip
    values += [
        SourcedValue(
            path=f"{at}.{key}",
            value=own[key],
            origin="mission" if key in settings.model_fields_set else "recon",
            note=info.description or "",
        )
        for key, info in type(settings).model_fields.items()
    ]
    for key, note in notes.items():
        given = key in deliver.model_fields_set
        values.append(
            SourcedValue(
                path=f"{at}.{key}",
                value=getattr(deliver, key),
                origin="mission" if given else "recon",
                note="" if given else note,
            )
        )
    return values


def plugin_warning(broken: BrokenPlugin) -> Problem:
    """The warning for a plugin that failed to load or to build."""
    return Problem(
        path="",
        message=f"plugin {broken.describe()}",
        kind="plugin_broken",
        fix="fix or reinstall the package that registers it (recon status --json shows why)",
        got=f"{broken.group}:{broken.name}",
    )


def _no_accepted_source(
    i: int,
    entry: CollectorEntry,
    catalog: Mapping[str, SourceEntry],
    accepts: frozenset[str],
    plugins: Plugins,
    unchecked: set[str],
) -> list[Problem]:
    """A problem when an unpinned collector's non-empty catalog holds no source of a kind its
    type accepts, so it would run against nothing (owner ruling 2026-10-22). A catalog that
    may hold one the plan could not judge (a source that did not parse, or of a kind nothing
    installed adds, each its own problem) gets no second one."""
    if not catalog or any(src.type in accepts for src in catalog.values()):
        return []
    if unchecked or any(src.type not in source_kinds(plugins) for src in catalog.values()):
        return []
    kinds = ", ".join(sorted(accepts))
    there = ", ".join(f"{src.name} ({src.type})" for src in catalog.values())
    root = " (a local source's url: . is the project root)" if "local" in accepts else ""
    return [
        Problem(
            path=f"collectors.{i}.source",
            message=f"a {entry.type} collector runs against sources of kind {kinds}, and the "
            f"catalog "
            f"has none: {there}",
            kind="missing_key",
            fix=f"add a source of kind {kinds} under catalog:{root}, or remove the collector",
        )
    ]


def _directory_problems(
    sources: list[tuple[int, SourceEntry]],
    used: set[str],
    is_directory: Callable[[Path], bool],
    base: Path | None,
) -> list[Problem]:
    relative = f"; a relative url is relative to the project root, {base}" if base else ""
    return [
        Problem(
            path=f"catalog.{i}.url",
            message=f"{src.url} is not a directory; a local source names the directory its "
            f"commands run in",
            kind="invalid_value",
            fix=f"create the directory, or correct url:{relative}",
            got=src.url,
        )
        for i, src in sources
        if src.type == "local" and src.name in used and not is_directory(Path(src.url))
    ]


def _credential_warnings(
    sources: list[tuple[int, SourceEntry]],
    used: set[str],
    env: Mapping[str, str],
    plugins: Plugins,
) -> list[Problem]:
    """A warning for each variable a used source names, as ``auth.token: env:NAME`` or
    through its kind's own keys (``SourceKind.env``), that ``env`` does not set."""
    warnings = []
    for i, src in sources:
        if src.name not in used:
            continue
        named = env_name(src.auth.token)
        if named is not None and not env.get(named):
            warnings.append(
                Problem(
                    path=f"catalog.{i}.auth.token",
                    message=f"{named} is not set; requests to {src.name!r} will be sent without "
                    "credentials",
                    kind="env_unset",
                    fix=f"set {named}, or leave it unset to send the requests without it",
                    got=named,
                )
            )
        kind = plugins.source_kinds.get(src.type)
        if kind is None:
            continue
        for name, where in kind.kind.env(src).items():
            if not env.get(name):
                warnings.append(
                    Problem(
                        path=f"catalog.{i}.{where}",
                        message=f"{name} is not set; {src.name!r} will be reached without it",
                        kind="env_unset",
                        fix=f"set {name}, or leave it unset to reach {src.name!r} without it",
                        got=name,
                    )
                )
    return warnings


def _unscheduled_env(
    sources: list[tuple[int, SourceEntry]], used: set[str], plugins: Plugins
) -> list[Problem]:
    """A scheduled mission's warning for each ``env:NAME`` reference a used source makes, as
    ``auth.token`` or through its kind's own keys (``SourceKind.env``): a tick
    runs in the scheduler's environment, never the user's shell's, so the variable is unset
    on every tick, however it is set where the plan runs. The fix names the forms a tick
    resolves itself, at the key the reference is written: a ``file:`` only its owner can read
    or, for a token, a ``headers_helper``."""
    warnings = []
    for i, src in sources:
        if src.name not in used:
            continue
        named: dict[str, str] = {}
        if (variable := env_name(src.auth.token)) is not None:
            named[variable] = "auth.token"
        kind = plugins.source_kinds.get(src.type)
        if kind is not None:
            for variable, where in kind.kind.env(src).items():
                named.setdefault(variable, where)
        for variable, where in named.items():
            helper = where.removesuffix("token") + "headers_helper"
            instead = (
                f"{where}: file:PATH (a file only you can read, mode 0600) or {helper} (a "
                "command that prints the headers, from a keychain say)"
                if where.endswith("token")
                else f"{where}: file:PATH (a file only you can read, mode 0600)"
            )
            warnings.append(
                Problem(
                    path=f"catalog.{i}.{where}",
                    message=f"{variable} is read from the environment, and a scheduled tick runs "
                    f"in "
                    f"the scheduler's, not your shell's: {src.name!r} will be reached without "
                    "it on every tick",
                    kind="env_unscheduled",
                    fix=f"name the credential as {instead}, then `recon schedule install` again",
                    got=variable,
                )
            )
    return warnings


def _unpinned_packages(
    runs: list[PlannedRun],
    entries: list[tuple[int, CollectorEntry]],
    sources: list[tuple[int, SourceEntry]],
    uses: Mapping[str, Uses],
) -> list[Problem]:
    """A scheduled mission's warning for each package a command it runs has a fetcher
    (``npx``, ``uvx``, ``pnpm dlx``...: ``recon.core.domain.schedule.FETCHERS``) fetch without an
    exact version (``recon.core.domain.schedule.unpinned``), once a path: every tick would run
    whatever was published last. The commands are what each run's type describes
    (``Collector.describe``): a server's command line as ``server`` (an ``mcp``
    source's, at ``catalog.<i>``), shell lines as ``commands`` (a ``cli`` entry's, at
    ``collectors.<i>``), a ``headers_helper`` (an ``mcp`` source's, at
    ``catalog.<i>.headers_helper``), so a type of a third party's that describes its commands
    so is held to it too; each source's own ``auth.headers_helper``; and each program a delivery
    starts (``Uses.programs``), at ``subscriptions.<i>.deliver.<key>`` (Vector, review S2)."""
    entry_at = {entry.name: i for i, entry in entries}
    source_at = {source.name: i for i, source in sources}
    by_name = {source.name: source for _, source in sources}
    found: dict[tuple[str, str], tuple[str, str]] = {}

    def judge(path: str, line: str | list[str]) -> None:
        shown = line if isinstance(line, str) else " ".join(line)
        for fetcher, package in unpinned(line):
            found.setdefault((path, package), (fetcher, shown))

    for run in runs:
        at = f"catalog.{source_at[run.source]}" if run.source in source_at else None
        server = run.detail.get("server")
        if isinstance(server, str) and at is not None:
            # Joined from an argument list: split back on spaces, never as a shell would.
            judge(at, server.split())
        source = by_name.get(run.source) if run.source is not None else None
        own = source.auth.headers_helper if source is not None else None
        if own and at is not None:
            judge(f"{at}.auth.headers_helper", own)
        helper = run.detail.get("headers_helper")
        if isinstance(helper, str) and helper != own and at is not None:
            judge(f"{at}.headers_helper", helper)  # a kind's own key (an mcp source's)
        commands = run.detail.get("commands")
        for line in commands if isinstance(commands, list) else []:
            if isinstance(line, str) and run.collector in entry_at:
                judge(f"collectors.{entry_at[run.collector]}", line)
    for at_deliver, used in uses.items():
        for key, argv in used.programs.items():
            judge(f"{at_deliver}.{key}", list(argv))
    return [
        Problem(
            path=path,
            message=f"{fetcher} fetches {package!r} without an exact version every time {line!r} "
            "starts, so every tick of the schedule runs whatever was published last",
            kind="package_unpinned",
            fix=f"pin it to an exact version, {pinned_form(fetcher, package)}, so each tick "
            "runs the code you reviewed; then `recon schedule install` again",
            got=package,
        )
        for (path, package), (fetcher, line) in found.items()
    ]
