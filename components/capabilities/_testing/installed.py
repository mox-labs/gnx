"""Installed metadata faked in the two shapes the members ship in: each package its own
distribution (``matrix``, ``ix``, ...), or every one in a single wheel, ``gnx-sdk``.

A :class:`Dist` is what gnx's ownership lookup (:mod:`gnx.installed`) reads of a
distribution: its name and version, and the files its RECORD lists; :func:`extension_points`
are the entry points one declares, and :func:`discovering` makes them all that is installed.
:func:`versions_as` fakes, from the same list, the two reads a package's own version lookup
makes. A test that reads a
version at import reloads the module under :func:`installed_as`, and :func:`reloaded`
reloads it again once the real metadata is back.
"""

from __future__ import annotations

import importlib
from contextlib import contextmanager
from importlib.metadata import Distribution, PackageNotFoundError
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterator
    from os import PathLike
    from types import ModuleType

    import pytest

#: The version every faked distribution reports.
VERSION = "9.9.9"


class Dist(Distribution):
    """An installed distribution: its name and version (its METADATA), and the files its
    RECORD lists, relative to ``root`` (where a ``.pth`` among them is read)."""

    def __init__(
        self, name: str, files: list[str], root: Path | None = None, version: str = VERSION
    ) -> None:
        self._metadata = f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
        self._files, self._root = files, root or Path("/nowhere")

    def read_text(self, filename: str) -> str | None:
        if filename == "METADATA":
            return self._metadata
        return "".join(f"{file},,\n" for file in self._files) if filename == "RECORD" else None

    def locate_file(self, path: str | PathLike[str]) -> Path:
        return self._root / path


def separate(*packages: str) -> list[Dist]:
    """Each top-level package installed by a distribution of its own name (``ix_cosmic_ray``
    by ``ix-cosmic-ray``)."""
    return [Dist(package.replace("_", "-"), [f"{package}/__init__.py"]) for package in packages]


def one_wheel(*packages: str) -> list[Dist]:
    """Every top-level package installed by one wheel, ``gnx-sdk``."""
    return [Dist("gnx-sdk", [f"{package}/__init__.py" for package in packages])]


def fakes(dists: list[Dist]) -> dict[str, object]:
    """What to set on ``gnx.installed`` for its lookup to read ``dists`` as all that is
    installed, and to find each package where the first of them to hold it puts it: under its
    root when its record lists the package, else in the source directory its ``.pth`` names
    (:func:`editable`)."""

    def origin(package: str) -> Path | None:
        for dist in dists:
            files = set(dist._files)
            for name in (f"{package}/__init__.py", f"{package}.py"):
                if name in files:
                    return dist._root / name
            if f"{package}.pth" in files:
                return dist._root / package / "src" / package / "__init__.py"
        return None

    return {"_origin": origin, "distributions": lambda: dists, "_cache": {}}


def installed_as(monkeypatch: pytest.MonkeyPatch, dists: list[Dist]) -> None:
    """gnx's ownership lookup, for every caller in this process, reads ``dists``
    (:func:`fakes`)."""
    import gnx.installed

    for name, value in fakes(dists).items():
        monkeypatch.setattr(gnx.installed, name, value)


def extension_points(
    points: Any, register: Any, dist: str | Dist = "pkg", module: str | None = None
) -> list[Any]:
    """The entry points of ``dist``'s extension, whose ``register`` is in ``module`` (named
    as ``dist`` by default): one per point it declares, each named ``<package>.<point>`` and
    naming ``<module>:register``, as its pyproject.toml would. A distribution given by name
    installs that package, as a wheel would."""
    module = module or (dist if isinstance(dist, str) else dist.name).replace("-", "_")
    d = dist if isinstance(dist, Dist) else Dist(dist, [f"{module}/__init__.py"])

    class _EP:
        value = f"{module}:register"

        def load(self) -> Any:
            if isinstance(register, Exception):
                raise register
            return register

    found = []
    for point in [points] if isinstance(points, str) else points:
        ep = _EP()
        ep.name = f"{module.split('.')[0]}.{point}"  # type: ignore[attr-defined]
        ep.module = module  # type: ignore[attr-defined]
        ep.dist = d  # type: ignore[attr-defined]
        found.append(ep)
    return found


def discovering(monkeypatch: pytest.MonkeyPatch, eps: list[Any], *more: Dist) -> None:
    """Discovery reads ``eps`` as the installed entry points, and their distributions (and
    ``more``) as everything installed."""
    installed = {ep.dist.name: ep.dist for ep in eps} | {d.name: d for d in more}
    monkeypatch.setattr(
        "gnx.extensions.entry_points",
        lambda group: [ep for ep in eps if getattr(ep, "group", "gnx.extensions") == group],
    )
    installed_as(monkeypatch, list(installed.values()))


@contextmanager
def reloaded(monkeypatch: pytest.MonkeyPatch, module: ModuleType) -> Iterator[ModuleType]:
    """``module`` executed again under what ``monkeypatch`` fakes, and once more against the
    real metadata after the test: for a version a module reads when it is imported."""
    try:
        yield importlib.reload(module)
    finally:
        monkeypatch.undo()
        importlib.reload(module)


def editable(root: Path, *packages: str) -> list[Dist]:
    """Each package installed editable by a distribution of its own name: a ``.pth`` file
    naming a source directory under ``root``, and no file of the package in its record."""
    found = []
    for package in packages:
        source = root / package / "src"
        (source / package).mkdir(parents=True)
        (root / f"{package}.pth").write_text(f"{source}\n")
        found.append(Dist(package.replace("_", "-"), [f"{package}.pth"], root))
    return found


def versions_as(monkeypatch: pytest.MonkeyPatch, module: ModuleType, dists: list[Dist]) -> None:
    """``module``'s ``packages_distributions`` and ``version`` read ``dists`` as all that is
    installed: the package names each record lists files under, and each version by name."""
    named: dict[str, list[str]] = {}
    for dist in dists:
        for line in (dist.read_text("RECORD") or "").splitlines():
            path = line.split(",", 1)[0]
            if "/" in path:
                named.setdefault(path.split("/", 1)[0], []).append(dist.name)
    by_name = {dist.name: dist.version for dist in dists}

    def version(name: str) -> str:
        if name not in by_name:
            raise PackageNotFoundError(name)
        return by_name[name]

    monkeypatch.setattr(module, "packages_distributions", lambda: named)
    monkeypatch.setattr(module, "version", version)
