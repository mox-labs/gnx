"""The catalog as the repository holds it: components/<kind-plural>/<slug>/manifest.yaml, and
components/bundles.yaml, which declares the plugin projections; and as the gnx package carries it.

slick manifests are parsed as YAML directly (slickit's Python binding is broken upstream;
ground-truth §3).
"""

from __future__ import annotations

import tomllib
from importlib.machinery import PathFinder
from importlib.resources import files
from pathlib import Path

import yaml

from gnx.adapters._out.projection import Catalog
from gnx.domain.catalog import Component
from gnx.domain.errors import CommandError
from gnx.domain.plugins import Bundles
from gnx.errors import ConfigError, NotFoundError
from gnx.files import load

RELEASE = "components/capabilities/_sdk/pyproject.toml"
#: ``bundles.yaml`` and the components it names, linked here and so in this package's wheel.
CARRIED = Path(str(files("gnx"))) / "assets" / "catalog"


def in_clone(root: Path) -> Catalog:
    """The catalog of the repository at ``root``, whatever is installed. Components are looked
    for beside the manifest itself, which is in the gnx package, and not beside the link to it:
    so a build fails on one that the package does not carry."""
    members = root / "components" / "capabilities"
    manifest = (root / "components" / "bundles.yaml").resolve()
    return Catalog(manifest.parent, lambda name: next(members.glob(f"*/src/{name}"), None))


def installed() -> Catalog:
    """The catalog gnx carries, with the packages installed beside it."""

    def package(name: str) -> Path | None:
        spec = PathFinder.find_spec(name)  # finds a package and runs none of it
        places = spec.submodule_search_locations if spec else None
        return Path(next(iter(places))) if places else None

    return Catalog(CARRIED, package)


def load_components(root: Path) -> list[Component]:
    """Load every components/<kind-plural>/<slug>/manifest.yaml."""
    comps: list[Component] = []
    cdir = root / "components"
    if not cdir.exists():
        return comps
    for kd in sorted(p for p in cdir.iterdir() if p.is_dir()):
        for d in sorted(p for p in kd.iterdir() if p.is_dir()):
            mf = d / "manifest.yaml"
            if not mf.exists():
                continue
            m = yaml.safe_load(mf.read_text()) or {}
            comps.append(
                Component(
                    type_url=m.get("type_url", d.name),
                    kind=m.get("kind", "Component"),
                    source=m.get("source", "./SKILL.md"),
                    provides=m.get("provides") or [],
                    requires=m.get("requires") or [],
                    relations=m.get("relations") or {},
                    dir=d,
                )
            )
    return comps


def load_bundles(catalog: Catalog) -> Bundles:
    try:
        return load(Bundles, catalog.root / "bundles.yaml")
    except NotFoundError:
        raise CommandError(
            "components/bundles.yaml not found — it declares the plugin projections",
            kind="config",
            fix="run gnx from the root of a repository whose components/bundles.yaml declares "
            "plugins",
        ) from None
    except ConfigError as e:
        raise CommandError(
            e.message, kind="config", fix=e.fix, problems=e.problems, complete=e.complete
        ) from None


def load_commands(root: Path) -> list[str]:
    """The commands the workspace's members declare, from the generated ``pyproject.toml`` of
    the distribution they are released in: the union of theirs, held to it by ``sdk-check``."""
    try:
        return list(
            tomllib.loads((root / RELEASE).read_text(encoding="utf-8"))["project"]["scripts"]
        )
    except (OSError, ValueError, KeyError) as e:
        raise CommandError(
            f"{RELEASE} cannot be read, and it says which commands a plugin may need: "
            f"{type(e).__name__}: {e}",
            kind="config",
            fix="write it with `just sdk-write`",
        ) from e
