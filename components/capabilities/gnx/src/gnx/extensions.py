"""Discovery: the extensions installed distributions declare, read from installed metadata.

An extension is found by its entry points in the ``gnx.extensions`` group and imported only
when a registry that reads one of its points loads it. What each may register is the
registry's to hold it to (:mod:`gnx.registry`); that an entry point is its own package's to
declare is checked here, before anything of it is imported.
"""

from __future__ import annotations

from importlib.metadata import distributions, entry_points
from typing import TYPE_CHECKING

from gnx.errors import ConfigError
from gnx.installed import installers
from gnx.registry import Extension, normalized

if TYPE_CHECKING:
    from collections.abc import Callable
    from importlib.metadata import EntryPoint

    from gnx.registry import Registry

#: The entry point group every extension, a host's own built-ins included, registers through.
#: An entry point's name is the extension's top-level package, a dot, and a point it registers
#: at or declares, and its value the extension's ``register(registry)``: an extension at three
#: points has three entry points, one ``register``.
ENTRY_POINT_GROUP = "gnx.extensions"

#: The group's name before gnx-sdk 0.1. Nothing registers through it: an extension that still
#: declares it is reported, unimported, with the line to change.
RENAMED_FROM = "matrix.extensions"


def _registers(point: EntryPoint) -> Callable[[Registry], None]:
    """``point``'s ``register``, imported only when it is called, so that an import that
    fails quarantines that one extension."""

    def register(registry: Registry) -> None:
        found = point.load()
        if not callable(found):
            raise TypeError(f"{point.value} is not callable; expected register(registry)")
        found(registry)

    return register


def _refused(why: str) -> Callable[[Registry], None]:
    """A ``register`` that raises ``why``, for an extension refused unimported."""

    def register(registry: Registry) -> None:
        raise ConfigError(
            why,
            fix="name each entry point <package>.<point>, after the top-level package its "
            "value is in, and install that package from the one distribution that declares it",
        )

    return register


def _refusal(dist: str, points: list[EntryPoint]) -> str | None:
    """Why the extension ``dist`` declares at ``points`` (one ``register``) is refused; None
    when its entry points are named after its ``register``'s top-level package and ``dist``
    alone installs that package (:mod:`gnx.installed`)."""
    value = points[0].value
    package = _package(points[0])
    named = sorted({point.name.split(".", 1)[0] for point in points if "." in point.name})
    if named != [package] or any("." not in point.name for point in points):
        names = ", ".join(sorted(point.name for point in points))
        return (
            f"{dist}'s entry points {names} must be named {package}.<point>, after {value}'s "
            "package"
        )
    if package != package.lower():
        return (
            f"{dist}'s {value} is in the package {package!r}: a package's origin is its name "
            f"in lowercase, which is another package's ({package.lower()!r})"
        )
    found = installers(package)
    if found == {dist}:
        return None
    if not found:
        return (
            f"no installed distribution's record lists the file Python imports as "
            f"{package!r}, which {dist}'s {value} is in"
        )
    return (
        f"{package!r}, which {dist}'s {value} is in, is installed by {', '.join(sorted(found))}"
        + ("" if len(found) == 1 else ": uninstall each of them, then install one of them again")
    )


def _package(point: EntryPoint) -> str:
    """The top-level package ``point``'s value names, read as text: a value that is no module
    path is refused like any other, not raised on."""
    return point.value.partition(":")[0].split(".", 1)[0].strip()


def _readable(group: str, refused: list[Extension]) -> list[EntryPoint]:
    """The ``group`` entry points of each distribution whose entry points can be read, the
    first of a name on the path as ``entry_points`` takes them; each that cannot is added to
    ``refused``, as an extension that raises why."""
    points: list[EntryPoint] = []
    seen: set[str] = set()
    for dist in distributions():
        name = "(no distribution)"
        try:
            name = dist.name or name
            if normalized(name) not in seen:
                points += dist.entry_points.select(group=group)
        except Exception as error:  # noqa: BLE001 - one distribution's metadata stops no other
            why = f"{name}'s entry points cannot be read: {type(error).__name__}: {error}"
            origin = f"distribution:{normalized(name)}"
            refused.append(
                Extension(name=name, origin=origin, register=_refused(why), points=frozenset())
            )
        seen.add(normalized(name))
    return points


def installed_extensions(group: str = ENTRY_POINT_GROUP) -> list[Extension]:
    """Every extension installed at the ``group`` entry point, with the points it declares,
    read from the installed metadata: nothing is imported. The entry points of one
    distribution that name one ``register`` are one extension.

    An entry point's name is its ``register``'s top-level package, a dot, and a point
    (``acme_tools.acme.probe``), and the extension's origin is that package, by its
    normalized name. An extension whose entry points are named otherwise, or whose package is
    not installed by the declaring distribution alone (:mod:`gnx.installed`), is refused
    without being imported, under an origin that names its distribution: its ``register``
    raises why, which quarantines it."""
    declared: dict[tuple[str, str], list[EntryPoint]] = {}
    found: list[Extension] = []
    try:
        points = list(entry_points(group=group))
    except Exception:  # noqa: BLE001 - some distribution's entry points cannot be read
        points = _readable(group, found)
    for point in points:
        dist = (point.dist.name if point.dist is not None else None) or "(no distribution)"
        declared.setdefault((dist, point.value), []).append(point)
    for (dist, value), points in declared.items():
        try:
            why = _refusal(dist, points)
        except Exception as error:  # noqa: BLE001 - one distribution's metadata stops no other
            why = f"{dist}'s {value} could not be checked: {type(error).__name__}: {error}"
        found.append(
            Extension(
                name=value,
                # A refused extension is named for its distribution, apart from any package.
                origin=f"distribution:{normalized(dist)}"
                if why
                else normalized(_package(points[0])),
                register=_refused(why) if why else _registers(points[0]),
                points=frozenset(point.name.split(".", 1)[-1] for point in points),
            )
        )
    return found + (_left_behind() if group == ENTRY_POINT_GROUP else [])


def _left_behind() -> list[Extension]:
    """Each distribution that still declares entry points in the group's old name, as an
    extension refused unimported at the points its entry points name."""
    try:
        old = list(entry_points(group=RENAMED_FROM))
    except Exception:  # noqa: BLE001 - metadata nobody can read shows nothing
        return []
    by_dist: dict[str, set[str]] = {}
    for point in old:
        dist = (point.dist.name if point.dist is not None else None) or "(no distribution)"
        by_dist.setdefault(dist, set()).add(point.name.split(".", 1)[-1])
    return [
        Extension(
            name=dist,
            origin=f"distribution:{normalized(dist)}",
            register=_refused(
                f"{dist} registers at the entry-point group {RENAMED_FROM!r}, which is "
                f"{ENTRY_POINT_GROUP!r} since gnx-sdk 0.1: rename the group in its pyproject.toml"
            ),
            points=frozenset(points),
        )
        for dist, points in sorted(by_dist.items())
    ]


def load_extensions(registry: Registry, group: str = ENTRY_POINT_GROUP) -> Registry:
    """Load into ``registry`` every extension installed at the ``group`` entry point that
    declares a point it serves; one that declares none of them is not imported."""
    return registry.load(installed_extensions(group))
