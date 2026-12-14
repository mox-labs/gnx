"""The text ``gnx --skill`` prints: the package's ``assets/SKILL.md``, with the family's
commands and the commands found installed, which no file can know."""

from __future__ import annotations

from importlib.resources import files
from typing import TYPE_CHECKING

from gnx.domain.routes import ROUTES

if TYPE_CHECKING:
    from gnx.domain.commands import Commands

#: Where ``assets/SKILL.md`` takes the table of commands.
TABLE = "<!-- commands -->\n"


def _commands(found: Commands) -> str:
    lines = ["| To | Use | Not for | Here |", "|---|---|---|---|"]
    for route in ROUTES:
        declared = found.usable.get(route.name)
        here = f"from {declared.distribution}" if declared else "not installed"
        lines.append(f"| {route.purpose} | `gnx {route.name}` | {route.not_for} | {here} |")
    known = {route.name for route in ROUTES}
    for name, declared in found.usable.items():
        if name not in known:
            lines.append(
                f"| what its own guide says: `gnx {name} --skill` | `gnx {name}` | "
                f"| from {declared.distribution} |"
            )
    for name, claimants in found.refused.items():
        lines.append(f"\nRefused: `{name}`, declared by {', '.join(claimants)}.")
    for name, claimants in found.reserved.items():
        lines.append(
            f"\nRefused: `{name}`, name reserved by gnx; declared by {', '.join(claimants)}."
        )
    return "\n".join(lines) + "\n"


def skill(found: Commands) -> str:
    text = files("gnx").joinpath("assets/SKILL.md").read_text(encoding="utf-8")
    return text.replace(TABLE, _commands(found))
