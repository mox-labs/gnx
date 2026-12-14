"""The catalog's components, and the rule that a component's kind names its directory."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from gnx.domain.errors import Problem


@dataclass
class Component:
    type_url: str
    kind: str
    source: str
    provides: list[str] = field(default_factory=list)
    requires: list[str] = field(default_factory=list)
    relations: dict[str, list[str]] = field(default_factory=dict)
    dir: Path = field(default=Path("."))

    @property
    def slug(self) -> str:
        return self.dir.name


def kind_dir(kind: str) -> str:
    """The directory a component of this `kind` belongs in: components/<kind-plural>/<slug>/.

    GEP-0009 §1. The vocabulary is open (D25) — anything pluralises by the same rule, so a
    new kind needs no code change here. Only the -y → -ies irregular is special-cased.
    """
    k = kind.lower()
    return f"{k[:-1]}ies" if k.endswith("y") else f"{k}s"


def check_layout(comps: list[Component]) -> list[Problem]:
    """Every component's declared `kind` must agree with the directory holding it.

    Without this the layout is convention, and convention drifts silently.
    """
    return [
        Problem(
            path=f"{c.dir.parent.name}/{c.slug}",
            kind="invalid_value",
            message=f"{c.dir.parent.name}/{c.slug}: kind '{c.kind}' belongs in "
            f"components/{kind_dir(c.kind)}/",
            fix=f"move it to components/{kind_dir(c.kind)}/, or correct its kind",
            got=c.kind,
        )
        for c in comps
        if c.dir.parent.name != kind_dir(c.kind)
    ]
