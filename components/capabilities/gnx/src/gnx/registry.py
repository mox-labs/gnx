"""The registry: extension points, and the implementations registered at each.

An **entry** is one implementation at one point, under a type URL, with what it needs built
in.

Everything, a host's own built-ins included, arrives as an :class:`Extension`. One that fails
to load or register is **quarantined**: recorded in :meth:`Registry.failures`, and the rest
load.

**A registry is open while it is composed, and closed from then on** (:meth:`Registry.close`).
The host that builds from it closes it first, so what a config builds never depends on when it
was built. Code that composes in process registers before it hands the registry over.

**Every point is declared by whoever owns it** (:meth:`Registry.add_point`): a registry starts
with none, and knows of a point only what its owner said of it.

**An extension declares its points.** One discovered from an entry point names, in its entry
points, every point it registers at or declares (:attr:`Extension.points`), read without
importing it, so a session loads only the extensions its points need. Registering at a point it
did not name, or declaring one, quarantines it whole, so the declaration cannot drift from what
it does. An extension given in code names none, and is trusted.

**A registry may serve some points only** (``Registry(scope=...)``): it keeps those points and
the entries at them, and a declaration of or a registration at any other is ignored, so an
extension that serves two owners' points loads in a session of either without the other.

**A point may have a port** (``port=``), a Protocol what is registered there must keep: a class
is held to its methods when it is registered, and whatever an entry builds to its methods and
attributes when it is built, so an implementation that lacks a member is a ``ConfigError``
naming it, not an ``AttributeError`` the first time a caller reaches for it. Only the members a
port requires are held; an optional one is a protocol of its own, checked where it is read.

**An entry's config type refuses a key it does not have**, whatever its base, so a misspelt
option fails where it is written, in every host.

**Facts about a type are declared when it registers**, as data: a pydantic model of the type
its point names (``add_point(..., declares=AcmeSpec)``, ``register(...,
declares=AcmeSpec(...))``). The registry holds the declaration to that type and hands it back on
the entry, knowing nothing of what it means; a point says whether its entries must declare one
or may. What depends on the config is the config's to say: :meth:`Entry.validated` gives the
config as its own type, built from nothing, and a caller asks that. Facts about a built
instance come from the instance.

**An extension's origin is its top-level package**, the one its ``register`` is in, by its
normalized name (``acme_tools.source:register``: ``acme-tools``), once discovery has checked
that the distribution declaring the entry point alone installs that package
(:mod:`gnx.installed`). A wheel holding several packages so gives each its own origin, and a
failure quarantines one package's entries, not the wheel's.

**Points have owners.** A point is owned by the origin that declared it. Another origin that
declares a point already owned, or gives it a port, is refused and quarantined whole; the owner
may declare it again. An origin whose own name the point carries takes it from any other, as it
does a type URL. A point declared directly (not through discovery) is the host's, whoever's name
it carries: an extension that declares it is refused, so a host leaves a component's points to
that component's ``register``.

**Namespaces have owners.** An origin owns the type URLs whose root segment is its own name
(``acme`` owns ``acme.*``). When two extensions register one type URL, the owner keeps it
whichever loads first, and the other is quarantined whole. Between two non-owners the first
in name order keeps it and the second is refused, naming both.

**What an owner takes back is as if the other had not been installed**: the extensions given
with it load again without it, so each entry is held to the points as their owners declare them.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ValidationError

from gnx.errors import ConfigError, NotFoundError, invalid
from gnx.problems import from_validation_error, problem, summary
from gnx.type_urls import parse_type_url

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

Stability = Literal["stable", "beta", "experimental"]

#: Who a point or a type URL registered directly belongs to: whoever composes the registry.
DIRECT = "(direct)"


def _breaks(found: Any, port: type) -> list[str]:
    """What ``found`` (a class, or what one built) lacks of ``port``: each method that is
    missing or not callable, each the port awaits that is not a coroutine function, and each
    attribute that is missing from what was built (a class may set it when it is built)."""
    lacking = []
    for name in sorted(getattr(port, "__protocol_attrs__", ())):
        asked = getattr(port, name, None)
        if not callable(asked):  # a property, or an annotated attribute
            if not isinstance(found, type) and not hasattr(found, name):
                lacking.append(f"no {name}")
            continue
        member = getattr(found, name, None)
        if not callable(member):
            lacking.append(f"no {name}")
        elif inspect.iscoroutinefunction(asked) and not inspect.iscoroutinefunction(member):
            lacking.append(f"{name} is not async")
    return lacking


def _placed(where: str, build: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """``build(*args, **kwargs)``, with the problems of a ConfigError it raises placed under
    ``where``: a builder states them relative to its own config. One with a ``source`` is in
    that source, and kept as it is."""
    try:
        return build(*args, **kwargs)
    except ConfigError as e:
        if not (where and e.problems):
            raise
        placed = [p if p.source else p.at(where) for p in e.problems]
        head = e.message.splitlines()[0]
        raise type(e)(
            f"{where}: {head}\n{summary(placed)}",
            fix=e.fix,
            problems=placed,
            complete=e.complete,
            **e.details,
        ) from e


def _port_fix(port: type) -> str:
    members = ", ".join(sorted(getattr(port, "__protocol_attrs__", ())))
    return f"implement {members} as the {port.__name__} port declares them"


@dataclass(frozen=True)
class Point:
    """One extension point, as its owner declared it."""

    #: The origin that declared it; ``(direct)`` for one declared by the code composing the
    #: registry.
    owner: str
    #: The port it holds its entries to, when it has one.
    port: type | None = None
    #: The type of what an entry there declares of itself, when it has one, and whether every
    #: entry must.
    declares: type[BaseModel] | None = None
    must_declare: bool = False


@dataclass(frozen=True)
class Entry:
    point: str
    type_url: str
    build: Callable[..., Any]
    config: type[BaseModel] | None = None
    needs: frozenset[str] = frozenset()
    summary: str = ""
    stability: Stability = "beta"
    origin: str = DIRECT
    #: The distributions it drives, by their installed names (``acme-agent-sdk``): what a
    #: record of the versions behind a run reads, rather than a table of names.
    drives: tuple[str, ...] = ()
    #: What it declared of itself, of the type its point names; None when it said nothing.
    declares: BaseModel | None = None

    def validated(
        self,
        config: Mapping[str, Any] | None = None,
        *,
        where: str = "",
        fix: str | None = None,
    ) -> Any:
        """``config`` as the entry's own config type, validated, with nothing built; None for an
        entry that takes no config. A caller asks it what the entry would do under that config.

        Raises ConfigError listing every problem, each path under ``where``: a config the type
        refuses (``fix`` is what to do about it, in the host's words), or any key for an entry
        that takes none."""
        if self.config is None:
            if config:
                raise invalid(
                    f"{self.type_url} takes no config",
                    [
                        problem(
                            f"{where}.{key}" if where else str(key),
                            "unknown_key",
                            f"{self.type_url} takes no config, but got {key!r}",
                            fix=f"remove {key!r}",
                        )
                        for key in sorted(config)
                    ],
                )
            return None
        try:
            return self.config.model_validate(dict(config or {}))
        except ValidationError as e:
            raise invalid(
                f"invalid config for {self.type_url}",
                from_validation_error(e, prefix=where),
                fix=fix,
            ) from None


class _UnknownPointError(ConfigError):
    """A registration at a point nobody has declared (yet)."""


class _TakenError(ConfigError):
    """What the extension loading owns, ``by`` took before it loaded."""

    def __init__(self, by: str, took: str) -> None:
        super().__init__(f"{took}; all of its entries and points were dropped")
        self.by = by


def normalized(name: str) -> str:
    """A package's or a distribution's name as origins and namespaces compare it: lowercase,
    ``_`` and ``.`` as ``-`` (``acme_tools``: ``acme-tools``)."""
    return name.lower().replace("_", "-").replace(".", "-")


def _owns(origin: str, type_url: str) -> bool:
    """Whether ``origin`` owns ``type_url``'s namespace: its root is the origin's name.

    Code registering directly (not through discovery) is trusted as the owner.
    """
    if origin == DIRECT:
        return True
    return type_url.split(".", 1)[0] == normalized(origin)


@dataclass(frozen=True, kw_only=True)
class Failure:
    """An extension that could not be loaded, or a registration that was refused.
    ``extension`` is its entry point's value; ``origin`` the top-level package it came from,
    or, for one refused before it was loaded, the distribution that declared it."""

    extension: str
    origin: str
    error: str


@dataclass(frozen=True, kw_only=True)
class Extension:
    """One extension to load: its entry point's value, the top-level package it comes from
    (its origin), and its ``register(registry)``. Anything ``register`` raises, importing included,
    quarantines the extension."""

    name: str
    origin: str
    register: Callable[[Registry], None]
    #: The points it registers at or declares, as its entry points name them. None when nothing
    #: says: one given in code, which is trusted, or one refused before it was loaded, which
    #: every session loads, and so records.
    points: frozenset[str] | None = None


class Registry:
    """The points declared, and the entries registered at each. ``scope`` is the points the
    session it serves reads (None: every point); any other is ignored.
    ``schema_help`` is where the host shows an entry's config schema, in its own words, with
    ``{type_url}`` for the entry's: the fix of a config its type refuses."""

    def __init__(
        self, *, scope: Iterable[str] | None = None, schema_help: str | None = None
    ) -> None:
        self._scope = None if scope is None else frozenset(scope)
        self._schema_help = schema_help
        self._points: dict[str, Point] = {}
        self._entries: dict[tuple[str, str], Entry] = {}
        self._failures: list[Failure] = []
        self._closed = False
        self._origin = DIRECT
        #: The points the extension loading now declared; None when nothing declared any.
        self._declared: frozenset[str] | None = None
        #: The extension (its entry point's value) of each origin loaded so far.
        self._extensions: dict[str, str] = {}

    def points(self) -> dict[str, Point]:
        """Every point declared, by name."""
        return dict(self._points)

    def failures(self) -> tuple[Failure, ...]:
        """Every extension quarantined, and why."""
        return tuple(self._failures)

    def serves(self, point: str) -> bool:
        """Whether the session this registry serves reads ``point``."""
        return self._scope is None or point in self._scope

    def close(self) -> Registry:
        """Take no more registrations: what is registered now is what every config is built
        from. Closing a closed registry changes nothing."""
        self._closed = True
        return self

    def add_point(
        self,
        point: str,
        *,
        port: type | None = None,
        declares: type[BaseModel] | None = None,
        must_declare: bool = False,
    ) -> Registry:
        """Declare an extension point owned by the caller; with ``port``, a Protocol that
        whatever is registered there must keep; with ``declares``, the type of what a
        registration there may say of its entry, or must with ``must_declare``. A point the
        session does not read is not declared. Raises ConfigError when another origin, or the
        host, owns the point already, when the extension loading did not declare it, or when
        the registry is closed."""
        self._held_open(f"declares the point {point!r}")
        self._held_to_declaration(point, "declares")
        if not self.serves(point):
            return self
        known = self._points.get(point, Point(self._origin))
        if self._origin not in (DIRECT, known.owner):
            if _owns(self._origin, point) and not _owns(known.owner, point):
                raise _TakenError(
                    known.owner, f"declared extension point {point!r}, which is {self._origin}'s"
                )
            raise ConfigError(
                f"extension point {point!r} is declared by {known.owner}; {self._origin} "
                "cannot declare it again",
                fix="register at the point as it is declared, or declare a point of your own, "
                "under your own name",
            )
        self._points[point] = Point(
            owner=known.owner,
            port=port or known.port,
            declares=declares or known.declares,
            must_declare=must_declare or known.must_declare,
        )
        return self

    def register(
        self,
        point: str,
        type_url: str,
        build: Callable[..., Any],
        *,
        config: type[BaseModel] | None = None,
        needs: frozenset[str] | set[str] | tuple[str, ...] = (),
        summary: str = "",
        stability: Stability = "beta",
        drives: tuple[str, ...] | list[str] = (),
        declares: BaseModel | None = None,
    ) -> Registry:
        """Register ``build(config, **needs)`` (or ``build(**needs)`` when untyped).

        Without a ``summary``, a class's is the first line of its docstring. ``declares`` is
        what the entry says of itself in its point's own terms: a value of the type the point
        names.

        Raises ConfigError for an unknown point, a type URL without a version segment, a
        duplicate, a ``config`` that lets an unknown key through, a class that does not keep its
        point's port, a ``declares`` that is not what the point asks for, a point the extension
        loading did not declare, or a closed registry. At a point the session does not read, it
        registers nothing.
        """
        self._held_open(f"registers {type_url!r} at {point!r}")
        self._held_to_declaration(point, "registers at")
        if not self.serves(point):
            return self
        held = self._known(point)
        parse_type_url(type_url, where=f"{point} registration")
        if config is not None and config.model_config.get("extra") != "forbid":
            raise ConfigError(
                f"{point} {type_url!r}: its config {config.__name__} lets unknown keys through",
                fix=f"derive {config.__name__} from gnx.config.Config, or give it "
                "model_config = ConfigDict(extra='forbid')",
            )
        self._held_to_spec(held, point, type_url, declares)
        if held.port is not None and isinstance(build, type):
            lacking = _breaks(build, held.port)
            if lacking:
                raise ConfigError(
                    f"{point} {type_url!r}: {build.__name__} does not keep the "
                    f"{held.port.__name__} port: {', '.join(lacking)}",
                    fix=_port_fix(held.port),
                )
        key = (point, type_url)
        existing = self._entries.get(key)
        if existing is not None:
            if _owns(self._origin, type_url) and not _owns(existing.origin, type_url):
                taken = _TakenError(
                    existing.origin,
                    f"registered {point} {type_url!r} in {self._origin}'s namespace",
                )
                if self._origin != DIRECT:
                    raise taken
                self._quarantine(taken)
                self._known(point)  # which may have been the other's, and gone with it
            else:
                raise ConfigError(
                    f"{point} {type_url!r} is registered by both {existing.origin} and "
                    f"{self._origin}",
                    fix="uninstall one of the two, or have one register under its own namespace",
                )
        if not summary and isinstance(build, type):
            summary = (build.__doc__ or "").strip().split("\n", 1)[0]
        self._entries[key] = Entry(
            point=point,
            type_url=type_url,
            build=build,
            config=config,
            needs=frozenset(needs),
            summary=summary,
            stability=stability,
            origin=self._origin,
            drives=tuple(drives),
            declares=declares,
        )
        return self

    def _known(self, point: str) -> Point:
        """The point as it is declared; an error when nobody has declared it."""
        if point not in self._points:
            raise _UnknownPointError(
                f"no extension point {point!r}. Points: {', '.join(sorted(self._points))}",
                fix="register at an existing point, or have its owner declare it",
            )
        return self._points[point]

    def _held_open(self, does: str) -> None:
        """Raise ConfigError when the registry is closed, naming who ``does`` what."""
        if not self._closed:
            return
        frame = inspect.currentframe()
        while frame is not None and frame.f_globals.get("__name__") == __name__:
            frame = frame.f_back
        caller = "(unknown)" if frame is None else frame.f_globals.get("__name__", "(unknown)")
        raise ConfigError(
            f"{caller} {does} after the registry was closed",
            fix="register before the registry is handed to the host that builds from it, or "
            "from the package's own gnx.extensions entry point",
        )

    def _held_to_spec(
        self, held: Point, point: str, type_url: str, declares: BaseModel | None
    ) -> None:
        """Raise ConfigError when what an entry declares is not what its point asks for."""
        if held.declares is None:
            if declares is None:
                return
            asked, fix = "takes no declaration", "leave declares= out"
        else:
            if isinstance(declares, held.declares) or (declares is None and not held.must_declare):
                return
            asked = f"{'needs' if held.must_declare else 'takes'} a {held.declares.__name__}"
            fix = f"register it with declares={held.declares.__name__}(...)"
        said = "nothing" if declares is None else f"a {type(declares).__name__}"
        raise ConfigError(f"{point} {type_url!r} declares {said}, and {point} {asked}", fix=fix)

    def _held_to_declaration(self, point: str, does: str) -> None:
        """Raise ConfigError when the extension loading did not declare ``point``."""
        if self._declared is None or point in self._declared:
            return
        name = self._extensions.get(self._origin, self._origin)
        package = name.split(":", 1)[0].split(".", 1)[0]
        line = f'"{package}.{point}" = "{name}"'
        raise ConfigError(
            f"{self._origin} {does} {point!r}, which its entry points do not declare "
            f"(they declare {', '.join(sorted(self._declared)) or 'none'}): add {line} to its "
            '[project.entry-points."gnx.extensions"]',
            fix=f'add {line} to [project.entry-points."gnx.extensions"] in the '
            f"pyproject.toml that installs {package}: an entry point's name is its extension's "
            "package, a dot, and a point the extension registers at",
        )

    def _quarantine(self, taken: _TakenError) -> None:
        """Drop everything that ``taken.by`` registered or declared, and what any other
        registered at a point that goes with it, and record why of each."""
        gone = {name for name, point in self._points.items() if point.owner == taken.by}
        whys = {taken.by: taken.message}
        for entry in self.entries():
            if entry.origin == taken.by or entry.point in gone:
                del self._entries[entry.point, entry.type_url]
                whys.setdefault(
                    entry.origin,
                    f"registered {entry.type_url!r} at {entry.point!r}, a point of {taken.by}'s, "
                    "which was dropped with the rest of it",
                )
        self._points = {name: p for name, p in self._points.items() if name not in gone}
        self._failures += [
            Failure(extension=self._extensions.get(origin, origin), origin=origin, error=why)
            for origin, why in whys.items()
        ]

    def entry(self, point: str, type_url: str) -> Entry:
        found = self._entries.get((point, type_url))
        if found is None:
            known = ", ".join(sorted(u for p, u in self._entries if p == point)) or "(none)"
            raise NotFoundError(
                f"no {point} {type_url!r} is registered. Registered: {known}",
                fix="install the extension that provides it, or fix the type URL",
                point=point,
                type_url=type_url,
            )
        return found

    def entries(self, point: str | None = None) -> list[Entry]:
        return sorted(
            (e for e in self._entries.values() if point is None or e.point == point),
            key=lambda e: (e.point, e.type_url),
        )

    def __contains__(self, key: tuple[str, str]) -> bool:
        return key in self._entries

    def create(
        self,
        point: str,
        type_url: str,
        config: Mapping[str, Any] | None = None,
        *,
        needs: Mapping[str, Any] | None = None,
        where: str = "",
    ) -> Any:
        """Validate ``config`` and build the entry, handing it the needs it declared.

        ``where`` is the key path of the config in its document (``acme.runtimes.fast``):
        every problem's path starts with it. A builder that raises ConfigError states each
        problem relative to its config, and ``where`` is put before it; a problem with a
        ``source`` is in that source (a file the entry read) and is kept as it is. Raises
        NotFoundError for a type URL nothing registered, and ConfigError listing every problem
        with the config, for a need ``needs`` does not hold (``details["needs"]`` names each),
        or when what was built does not keep its point's port.
        """
        entry = self.entry(point, type_url)
        available = dict(needs or {})
        missing = sorted(entry.needs - set(available))
        if missing:
            raise ConfigError(
                f"{where or type_url}: {type_url} needs {missing}, which its host did not hand "
                "over",
                fix=f"have the host that builds it hand over {', '.join(missing)}",
                needs=missing,
            )
        given = {n: available[n] for n in entry.needs}
        fix = self._schema_help and self._schema_help.format(type_url=type_url)
        validated = entry.validated(config, where=where, fix=fix)
        taken = () if entry.config is None else (validated,)
        return self._kept(entry, _placed(where, entry.build, *taken, **given), where)

    def _kept(self, entry: Entry, built: Any, where: str) -> Any:
        """``built``, when it keeps the port of ``entry``'s point; ConfigError when not."""
        port = self._points[entry.point].port
        lacking = [] if port is None else _breaks(built, port)
        if port is not None and lacking:
            raise ConfigError(
                f"{where or entry.type_url}: {entry.type_url} built a {type(built).__name__}, "
                f"which is not a {port.__name__}: {', '.join(lacking)}",
                fix=f"{_port_fix(port)}; {entry.type_url} is registered by {entry.origin}",
            )
        return built

    def load(self, extensions: Iterable[Extension]) -> Registry:
        """Load ``extensions`` in name order; quarantine any that fail. One that declares its
        points, none of them a point the session reads, is left out and not imported.

        Each extension registers all-or-nothing: if its ``register`` raises part way, none of
        its entries stay. An extension that registers at a point not yet declared (a plugin
        loading before the package that owns the point) is retried once the others have loaded,
        for as long as a pass loads any: the owner may itself be waiting for another's point.

        When one finds what it owns taken, whoever took it is quarantined and the rest load
        again from the start. What one loaded by an earlier call registered at a point that
        goes with it is dropped, and recorded.
        """
        given = sorted(filter(self._reads, extensions), key=lambda extension: extension.name)
        self._held_open(f"loads {', '.join(e.name for e in given) or 'no extension'}")
        before = dict(self._entries), dict(self._points), list(self._failures)
        pending = given
        while pending:
            waiting: list[tuple[Extension, Exception | SystemExit]] = []
            for extension in pending:
                error = self._load(extension)
                if isinstance(error, _TakenError):
                    self._entries, self._points, self._failures = before
                    self._quarantine(error)
                    return self.load([e for e in given if e.origin != error.by])
                if isinstance(error, _UnknownPointError):
                    waiting.append((extension, error))
                elif error is not None:
                    self._failed(extension, error)
            if len(waiting) == len(pending):  # nothing loaded, so no point is still to come
                for extension, error in waiting:
                    self._failed(extension, error)
                break
            pending = [extension for extension, _ in waiting]
        return self

    def _reads(self, extension: Extension) -> bool:
        """Whether the session reads a point ``extension`` declares. A session of every point
        reads them all, and one that declares none is trusted."""
        points = extension.points
        return self._scope is None or points is None or not self._scope.isdisjoint(points)

    def _failed(self, extension: Extension, error: Exception | SystemExit) -> None:
        self._failures.append(
            Failure(
                extension=extension.name,
                origin=extension.origin,
                error=f"{type(error).__name__}: {error}",
            )
        )

    def _load(self, extension: Extension) -> Exception | SystemExit | None:
        before = dict(self._entries)
        points = dict(self._points)
        self._origin = extension.origin
        self._extensions[extension.origin] = extension.name
        self._declared = extension.points
        try:
            extension.register(self)
        except (Exception, SystemExit) as e:  # a package may exit when it is imported
            self._entries = before  # all-or-nothing
            self._points = points
            return e
        finally:
            self._origin = DIRECT
            self._declared = None
        return None
