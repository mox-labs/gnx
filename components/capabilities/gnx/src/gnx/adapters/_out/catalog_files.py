"""The catalog as the repository holds it: components/<kind-plural>/<slug>/manifest.yaml, and
components/bundles.yaml, which declares the plugin projections; and the index of its plugins that
the package carries.

slick manifests are parsed as YAML directly (slickit's Python binding is broken upstream;
ground-truth §3).
"""

from __future__ import annotations

import tomllib
from importlib.resources import files
from pathlib import Path

import yaml

from gnx.domain.catalog import Component
from gnx.domain.errors import CommandError
from gnx.domain.plugins import Bundles, Index, Release
from gnx.errors import ConfigError, NotFoundError
from gnx.files import load

RELEASE = "components/capabilities/_sdk/pyproject.toml"
#: The index ``gnx build`` writes into this package's source, and its wheel carries.
INDEX = files("gnx").joinpath("assets/plugins.json")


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


def load_bundles(root: Path) -> Bundles:
    path = root / "components" / "bundles.yaml"
    try:
        return load(Bundles, path)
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


def load_release(root: Path) -> Release:
    """The distribution the workspace's members are released in, from its generated
    ``pyproject.toml``: the union of theirs, which ``just sdk-check`` holds it to."""
    path = root / RELEASE
    try:
        project = tomllib.loads(path.read_text(encoding="utf-8"))["project"]
        return Release(
            name=project["name"],
            version=project["version"],
            commands=tuple(project.get("scripts", {})),
            extras=tuple(project.get("optional-dependencies", {})),
        )
    except (OSError, ValueError, KeyError) as e:
        raise CommandError(
            f"{RELEASE} cannot be read, and it says which commands a plugin may need: "
            f"{type(e).__name__}: {e}",
            kind="config",
            fix="write it with `just sdk-write`",
        ) from e


def load_index() -> Index:
    """The catalog's plugins as this gnx carries them."""
    return load(Index, INDEX)
