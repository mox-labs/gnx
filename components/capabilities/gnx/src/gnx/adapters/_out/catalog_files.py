"""The catalog as the repository holds it: components/<kind-plural>/<slug>/manifest.yaml, and
components/bundles.yaml, which declares the plugin projections.

slick manifests are parsed as YAML directly (slickit's Python binding is broken upstream;
ground-truth §3).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from gnx.domain.catalog import Component
from gnx.domain.errors import CommandError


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


def load_bundles(root: Path) -> dict[str, Any]:
    path = root / "components" / "bundles.yaml"
    fix = "run gnx from the root of a repository whose components/bundles.yaml declares plugins"
    if not path.exists():
        raise CommandError(
            "components/bundles.yaml not found — it declares the plugin projections",
            kind="config",
            fix=fix,
        )
    doc: dict[str, Any] = yaml.safe_load(path.read_text()) or {}
    if not doc.get("plugins"):
        raise CommandError("components/bundles.yaml declares no plugins", kind="config", fix=fix)
    return doc
