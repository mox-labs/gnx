"""The text ``gnx --skill`` prints: the package's ``assets/SKILL.md``, then the commands found
installed, which no file can know."""

from __future__ import annotations

from importlib.resources import files
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gnx.domain.commands import Commands


def skill(found: Commands) -> str:
    text = files("gnx").joinpath("assets/SKILL.md").read_text(encoding="utf-8")
    lines = ["", "## Installed here", ""]
    if found.usable:
        lines += ["| command | declared by |", "|---|---|"]
        lines += [f"| `gnx {n}` | {d.distribution} |" for n, d in found.usable.items()]
    else:
        lines.append("No installed distribution declares a gnx command.")
    for name, claimants in found.refused.items():
        lines.append(f"\nRefused: `{name}`, declared by {', '.join(claimants)}.")
    for name, claimants in found.reserved.items():
        lines.append(
            f"\nRefused: `{name}`, name reserved by gnx; declared by {', '.join(claimants)}."
        )
    return text + "\n".join(lines) + "\n"
