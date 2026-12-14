"""Which installed distribution installs a top-level package, bound to what an import of it
runs: nothing is imported.

A distribution installs a package when the file Python would import as that package (its
``__init__``, or the module's own file) sits directly where the distribution is installed and
its installed record lists that file; or, for an editable install, sits directly in a
directory one of its ``.pth`` files lists. Only a ``.pth`` file whose every line is a plain
absolute directory path counts: one with any other line (an ``import`` line, an import hook, a
relative path) shows nothing about what the distribution installs.

So a record that lists some other file under the package's name, in any spelling, claims
nothing, and neither does a package Python finds somewhere no record accounts for. A namespace
package has no one file and no installer. A distribution whose metadata cannot be read
installs nothing, and stops no other from being read. Where one distribution records the file
and another's ``.pth`` lists the directory it is in, the record is the evidence.
"""

from __future__ import annotations

import csv
import importlib.util
import inspect
from importlib.metadata import Distribution, distributions
from pathlib import Path

#: The distributions found to install each top-level package, read once in a process: the
#: file a package was imported from does not change while it runs.
_cache: dict[str, tuple[Distribution, ...]] = {}


def _origin(package: str) -> Path | None:
    """The file Python imports as the top-level ``package``; None when it finds none, or no
    one file (a namespace package, a built-in). A top-level name is found without importing."""
    try:
        spec = importlib.util.find_spec(package)
    except (ImportError, ValueError):
        return None
    if spec is None or not spec.has_location or not spec.origin:
        return None
    return Path(spec.origin).resolve()


def _directly_in(root: Path, origin: Path, package: str) -> str | None:
    """``origin`` relative to ``root`` as a record writes it, when it is ``package`` itself
    directly in ``root`` (``<package>/__init__.py``, ``<package>.py``); else None."""
    if not origin.is_relative_to(root):
        return None
    parts = origin.relative_to(root).parts
    top = parts[0] if len(parts) == 2 else inspect.getmodulename(parts[0]) if parts else None
    return "/".join(parts) if len(parts) <= 2 and top == package else None


def _directories(pth: Path) -> list[Path]:
    """The directories ``pth`` lists; none when a line is not a plain absolute directory path
    (blank lines and ``#`` comments are skipped, as ``site`` skips them)."""
    lines = pth.read_text(encoding="utf-8").splitlines()
    listed = [Path(line.rstrip()) for line in lines if line.strip() and line[0] != "#"]
    plain = all(directory.is_absolute() and directory.is_dir() for directory in listed)
    return [directory.resolve() for directory in listed] if plain else []


def _installs(dist: Distribution, package: str, origin: Path) -> str | None:
    """How ``dist`` installs ``package``: ``"record"``, ``"pth"``, or None when it does not."""
    record = dist.read_text("RECORD")
    if record is None:  # no RECORD: installed-files.txt or SOURCES.txt, as importlib reads them
        listed = {str(path) for path in dist.files or ()}
    else:
        listed = {row[0] for row in csv.reader(record.splitlines()) if row}
    root = Path(str(dist.locate_file("")))
    if _directly_in(root.resolve(), origin, package) in listed:
        return "record"
    by_pth = any(
        _directly_in(directory, origin, package)
        for path in listed
        if "/" not in path and path.endswith(".pth")
        for directory in _directories(root / path)
    )
    return "pth" if by_pth else None


def _installing(module: str) -> tuple[Distribution, ...]:
    # An origin names a package as it is normalized (``matrix-hardline``): the same package.
    package = module.split(".", 1)[0].replace("-", "_")
    if package not in _cache:
        found: dict[str, list[Distribution]] = {"record": [], "pth": []}
        origin = _origin(package)
        for dist in distributions() if origin is not None else ():
            try:
                how = _installs(dist, package, origin) if origin is not None else None
                if how and dist.name:
                    found[how].append(dist)
            except Exception:  # noqa: BLE001, S112 - metadata nobody can read shows nothing
                continue
        # A record of the file outweighs a ``.pth`` that lists the directory it is in.
        _cache[package] = tuple(found["record"] or found["pth"])
    return _cache[package]


def installers(module: str) -> frozenset[str]:
    """The names, as their metadata spells them, of the distributions that install
    ``module``'s top-level package."""
    return frozenset(dist.name for dist in _installing(module))


def distribution_of(module: str) -> Distribution | None:
    """The one installed distribution that installs ``module``'s top-level package, None when
    none does or several do: what reports the version of the code running (``gnx-sdk`` for
    ``matrix`` when one wheel installs both). ``module`` may be an origin (``matrix-hardline``)."""
    found = _installing(module)
    return found[0] if len(installers(module)) == 1 else None
