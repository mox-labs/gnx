"""recon's extension points, on gnx's registry: declared, registered at by recon's own built-ins,
and read back (rulings R2, R14). The points are owned by the package ``recon``:

- ``recon.collector``: a collector type, named in a config as ``type:``. The entry is
  ``build(**needs)`` giving a :class:`~recon.core.domain.collector.Collector`, with the needs it
  names (``recon.core.domain.collector.NEEDS``); its ``config`` is the schema of the type's own
  keys in a collector entry, handed to every member in ``Run.settings``;
- ``recon.source``: a source kind, named in a catalog as ``type:``: ``build()`` giving a
  :class:`~recon.core.domain.collector.SourceKind`, its ``config`` the kind's own keys;
- ``recon.converter``: a converter, picked by a body's media type: ``build()`` giving a
  :class:`~recon.core.domain.collector.Converter`;
- ``recon.transform``: a transform, named in a normalize spec as ``path|$name``: ``build()``
  giving the callable;
- ``recon.deliverer``: a deliverer, named in a subscription's ``deliver:`` as ``type:``:
  ``build(**needs)`` giving a :class:`~recon.core.domain.deliverer.Deliverer`, with the needs it
  names (``recon.core.domain.deliverer.DELIVERER_NEEDS``); its ``config``, which it must have, is
  the schema of its own keys there.

recon's built-ins register at them from recon's own ``gnx.extensions`` entry point
(:func:`register`), each adapter module through its own ``register(registry)``, as a third
party's do from theirs: a built-in by a short name (``type: api``, ``$html2text``:
``recon.v1.collector.api``, ``recon.v1.transform.html2text``), anyone else's by its full type
URL (``type: acme.v1.collector.sql``), ruling R3. Code using recon registers its own in-process
(``recon.open(extensions=[register])``), at the same points and under the same rules.

The registry's own rules hold: a type URL with no version segment is refused, two registrations of
one type URL are refused naming both, and an extension that fails to load is quarantined whole,
every entry it registered with it (``recon types --json`` and ``recon status`` say which).
Discovery loads only the installed extensions that declare one of recon's points (each entry
point's name is a point), so a recon session imports no other package's registration. The
registry is closed once they have loaded and each in-process one has registered: what a
mission may name does not change under a session.

Reading the entries back (:func:`plugins`), recon builds each collector type and deliverer once
with stand-in needs that refuse to be used, to read what it declares and which optional protocols
it keeps (``Paged``, ``Preflight``); an entry that does not keep its point's contract is reported
broken and left out, and so is a converter that claims a media type another already converts
(recon's own keep theirs).
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any

from gnx.errors import ConfigError
from gnx.extensions import ENTRY_POINT_GROUP, load_extensions
from gnx.registry import DIRECT, Registry

from recon.core.domain.collector import (
    NEEDS,
    BrokenPlugin,
    Collector,
    Converter,
    InstalledConverter,
    InstalledKind,
    InstalledType,
    Plugins,
    SourceKind,
)
from recon.core.domain.converters import claim_problem, claimed
from recon.core.domain.deliverer import DELIVERER_NEEDS, Deliverer, InstalledDeliverer
from recon.core.domain.errors import UsageError
from recon.core.domain.subscriptions import DeliverSpec

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from gnx.registry import Entry
    from pydantic import BaseModel

    from recon.core.domain.collector import Transform

#: recon's extension points.
COLLECTOR = "recon.collector"
SOURCE = "recon.source"
CONVERTER = "recon.converter"
TRANSFORM = "recon.transform"
DELIVERER = "recon.deliverer"
POINTS = (COLLECTOR, SOURCE, CONVERTER, TRANSFORM, DELIVERER)

#: The values a collector's ``records`` may hold, and its ``effects``.
_RECORDS = frozenset({"finite", "unbounded_recon_paced", "unbounded_source_paced"})
_EFFECTS = frozenset({"network", "subprocess", "filesystem"})

#: What recon calls an extension given to ``recon.open``.
IN_PROCESS = "in_process"

#: An in-process extension: called with the session's registry, it registers at recon's points.
type Register = Callable[[Registry], None]


def type_url(point: str, name: str) -> str:
    """A built-in's type URL from its short name (``api`` at ``recon.collector`` is
    ``recon.v1.collector.api``; a type URL's segments are kebab-case, so ``inverted_index``
    is ``recon.v1.transform.inverted-index``); a full type URL passes through."""
    if "." in name:
        return name
    return f"recon.v1.{point.removeprefix('recon.')}.{name.replace('_', '-')}"


def short(point: str, url: str) -> str:
    """The name a config uses for the entry at ``url``: a built-in's short name (its last
    segment, as a config spells it), anyone else's type URL as it stands."""
    prefix = f"recon.v1.{point.removeprefix('recon.')}."
    rest = url.removeprefix(prefix)
    return rest.replace("-", "_") if url.startswith(prefix) and "." not in rest else url


def register(registry: Registry) -> None:
    """Declare recon's points, and register its built-ins at them: recon's ``gnx.extensions``
    entry point at each."""
    from recon.composition import builtins

    for point in POINTS:
        registry.add_point(point)
    registers, transforms = builtins()
    for register_builtin in registers:
        register_builtin(registry)
    for name, transform in transforms.items():
        summary = (transform.__doc__ or "").strip().split("\n", 1)[0]
        registry.register(TRANSFORM, type_url(TRANSFORM, name), _giving(transform),
                          summary=summary)  # fmt: skip


def plugins(extensions: Iterable[Register] = (), *, stand_ins: Mapping[str, Any]) -> Plugins:
    """Everything at recon's points: what every installed ``gnx.extensions`` entry point
    registers, recon's own among them, then what each of ``extensions`` registers in-process;
    each collector type and deliverer built with ``stand_ins`` to read what it declares; with
    each extension and entry that failed, and whose each entry is (its distribution, or
    ``in_process``). An extension given that raises is not quarantined: its error is the
    caller's, and one the registry refuses (a type URL with no version, one registered already,
    a point recon does not have) is a UsageError saying why."""
    registry = load_extensions(Registry(scope=POINTS))  # no other extension is imported
    for extend in extensions:
        try:
            extend(registry)
        except ConfigError as exc:  # the registry's refusal, said as recon's
            raise UsageError(
                f"an extension given could not register: {exc.message}",
                fix=exc.fix
                or f"register at one of {', '.join(POINTS)}, under a type URL of your own "
                "(<namespace>.v<N>.<name>)",
            ) from exc
    registry.close()
    broken = [
        BrokenPlugin(ENTRY_POINT_GROUP, failure.extension, failure.origin, failure.error)
        for failure in registry.failures()
    ]
    types: dict[str, InstalledType] = {}
    for entry in registry.entries(COLLECTOR):
        name = short(COLLECTOR, entry.type_url)
        declared = _declared(entry, name, NEEDS, stand_ins, _collector_problem, broken)
        if declared is None:
            continue
        types[name] = InstalledType(
            name=name, build=entry.build, needs=entry.needs, declared=declared,
            settings=entry.config, summary=entry.summary, package=_package(entry.origin),
        )  # fmt: skip
    kinds: dict[str, InstalledKind] = {}
    for entry in registry.entries(SOURCE):
        name = short(SOURCE, entry.type_url)
        why = _settings_problem(entry.config) or _needless(entry.needs)
        built = None if why else _built(entry.build, entry.type_url, broken)
        if why is None and built is not None and not isinstance(built, SourceKind):
            why = f"expected a recon SourceKind (check, env), got {type(built).__name__}"
        if why is not None:
            broken.append(BrokenPlugin(ENTRY_POINT_GROUP, name, entry.type_url, why))
        if why is not None or built is None:
            continue
        kinds[name] = InstalledKind(name, built, entry.config, entry.summary,
                                    _package(entry.origin))  # fmt: skip
    converters = _converters(registry, broken)
    transforms: dict[str, Transform] = {}
    for entry in registry.entries(TRANSFORM):
        name = short(TRANSFORM, entry.type_url)
        built = _built(entry.build, entry.type_url, broken)
        if built is None:
            continue
        if not callable(built):
            error = f"expected a callable, got {type(built).__name__}"
            broken.append(BrokenPlugin(ENTRY_POINT_GROUP, name, entry.type_url, error))
            continue
        transforms[name] = built
    deliverers: dict[str, InstalledDeliverer] = {}
    for entry in registry.entries(DELIVERER):
        name = short(DELIVERER, entry.type_url)
        declared = _declared(entry, name, DELIVERER_NEEDS, stand_ins, _deliverer_problem, broken)
        if declared is None:
            continue
        own = entry.config.model_fields if entry.config is not None else {}
        taken = sorted(set(own) & set(DeliverSpec.model_fields))
        if entry.config is None or taken:
            why = (
                f"its config takes {', '.join(taken)}, which deliver: holds for every deliverer"
                if taken
                else "it has no config: register it with the type of its own keys in deliver:"
            )
            broken.append(BrokenPlugin(ENTRY_POINT_GROUP, name, entry.type_url, why))
            continue
        deliverers[name] = InstalledDeliverer(
            name=name, build=entry.build, needs=entry.needs, declared=declared,
            settings=entry.config, summary=entry.summary, package=_package(entry.origin),
        )  # fmt: skip
    return Plugins(types, kinds, converters, transforms, deliverers, broken)


def _declared(
    entry: Entry,
    name: str,
    supplied: Mapping[str, str],
    stand_ins: Mapping[str, Any],
    problem: Callable[[Any], str | None],
    broken: list[BrokenPlugin],
) -> Any:
    """What ``entry`` builds with stand-in needs, of those ``supplied`` at its point, for what
    it declares to be read; None, said as broken, when it cannot be built so, or what it built
    has a ``problem``."""
    unknown = sorted(entry.needs - set(supplied))
    why = _settings_problem(entry.config) or (
        f"it needs {', '.join(unknown)}, which recon does not supply; recon supplies "
        f"{', '.join(sorted(supplied))}"
        if unknown
        else None
    )
    if why is None:
        given = {need: stand_ins[need] for need in entry.needs}
        built = _built(partial(entry.build, **given), entry.type_url, broken)
        if built is None:
            return None
        why = problem(built)
        if why is None:
            return built
    broken.append(BrokenPlugin(ENTRY_POINT_GROUP, name, entry.type_url, why))
    return None


def _package(origin: str) -> str:
    return IN_PROCESS if origin == DIRECT else origin


def _needless(needs: frozenset[str]) -> str | None:
    if needs:
        return f"it needs {', '.join(sorted(needs))}; an entry at this point is built with none"
    return None


def _settings_problem(config: type[BaseModel] | None) -> str | None:
    """Why an entry's ``config`` cannot be the schema of a mission's keys: it must refuse a key
    it does not know, so a misspelt one is a plan problem."""
    if config is not None and config.model_config.get("extra") != "forbid":
        return (
            f"its config {config.__name__} lets unknown keys through: give it "
            "model_config = ConfigDict(extra='forbid'), so a misspelt key is a plan problem"
        )
    return None


def _collector_problem(declared: Any) -> str | None:
    """Why what a ``recon.collector`` entry built is not a Collector, or None."""
    if not isinstance(declared, Collector):
        lacking = [m for m in ("effects", "records", "accepts", "describe", "check", "collect",
                               "close") if not hasattr(declared, m)]  # fmt: skip
        return f"its build gave a {type(declared).__name__}, which lacks {', '.join(lacking)}"
    if declared.records not in _RECORDS:
        return f"its records is {declared.records!r}; one of {', '.join(sorted(_RECORDS))}"
    effects = declared.effects
    if effects is not None and not (isinstance(effects, frozenset) and effects <= _EFFECTS):
        return f"its effects is {effects!r}; None, or a frozenset of {', '.join(sorted(_EFFECTS))}"
    accepts = declared.accepts
    if accepts is not None and not (
        isinstance(accepts, frozenset) and all(isinstance(k, str) for k in accepts)
    ):
        return f"its accepts is {accepts!r}; None, or a frozenset of source kinds"
    return None


def _deliverer_problem(declared: Any) -> str | None:
    """Why what a ``recon.deliverer`` entry built is not a Deliverer, or None."""
    if isinstance(declared, Deliverer):
        return None
    lacking = [m for m in ("uses", "deliver") if not hasattr(declared, m)]
    return f"its build gave a {type(declared).__name__}, which lacks {', '.join(lacking)}"


def _converters(registry: Registry, broken: list[BrokenPlugin]) -> dict[str, InstalledConverter]:
    """Each converter at ``recon.converter``, recon's own first; one that claims a media type
    another already converts is left out, said why."""
    found: list[InstalledConverter] = []
    ordered = sorted(registry.entries(CONVERTER),
                     key=lambda e: (not e.type_url.startswith("recon."), e.type_url))  # fmt: skip
    for entry in ordered:
        name = short(CONVERTER, entry.type_url)
        why = _needless(entry.needs)
        built = None if why else _built(entry.build, entry.type_url, broken)
        if why is None and built is not None:
            if not isinstance(built, Converter) or not isinstance(built.media_types, frozenset):
                why = (
                    f"expected a recon Converter (media_types, convert), got {type(built).__name__}"
                )
            else:
                bad = [c for c in sorted(built.media_types) if claim_problem(c)]
                why = f"it claims {', '.join(bad)}: {claim_problem(bad[0])}" if bad else None
        if why is None and built is not None:
            _, refused = claimed([*((c.name, c.converter) for c in found), (name, built)])
            why = refused[0] if refused else None
        if why is not None:
            broken.append(BrokenPlugin(ENTRY_POINT_GROUP, name, entry.type_url, why))
        if why is not None or built is None:
            continue
        found.append(InstalledConverter(name, built, entry.summary, _package(entry.origin)))
    return {converter.name: converter for converter in found}


def _built(build: Callable[[], Any], url: str, broken: list[BrokenPlugin]) -> Any:
    """What an entry builds; None, said as broken, when building it raises."""
    try:
        return build()
    except Exception as exc:  # one extension's failure must not stop the others
        broken.append(BrokenPlugin(ENTRY_POINT_GROUP, url, url, f"{type(exc).__name__}: {exc}"))
        return None


def _giving(value: object) -> Callable[[], Any]:
    """An entry's build that gives ``value``: a built-in, made when recon registers it."""

    def build() -> Any:
        return value

    return build
