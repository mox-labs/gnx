"""Which command names gnx answers to, decided from what installed distributions declare.

A distribution adds a subcommand by declaring it in the ``gnx.commands`` entry-point group:
the entry's name is the subcommand, its value the callable its own console script runs. gnx
names no distribution and prefers none. The names of gnx's own commands are reserved, declared
up front: a declaration of one is refused, that declaration alone, and gnx's own command keeps
working. A name two or more distributions declare is refused for all of them, so which command
runs never depends on install order. A declaration that cannot be read, or whose name is not
a plain one, is refused under :data:`UNREADABLE`. Every refusal is shown, never dropped.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from gnx.domain.errors import CommandError
from gnx.problems import Problem

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable


#: The name a declaration that cannot be read is refused under; no command can be named it.
UNREADABLE = "(unreadable)"


@dataclass(frozen=True)
class Declaration:
    """One entry of ``gnx.commands``: ``name = value``, declared by ``distribution``."""

    name: str
    distribution: str
    value: str


@dataclass(frozen=True)
class Commands:
    """The declared commands gnx runs; each name two or more distributions declare, with
    them; and each reserved name a distribution declares, with the distributions refused."""

    usable: dict[str, Declaration]
    refused: dict[str, tuple[str, ...]]
    reserved: dict[str, tuple[str, ...]]


def resolve(declared: Iterable[Declaration], reserved: Collection[str]) -> Commands:
    """Sort declarations by name; ``reserved`` are the names of gnx's own commands."""
    claims: dict[str, list[Declaration]] = defaultdict(list)
    for declaration in declared:
        claims[declaration.name].append(declaration)
    usable: dict[str, Declaration] = {}
    refused: dict[str, tuple[str, ...]] = {}
    shadowing: dict[str, tuple[str, ...]] = {}
    for name, found in sorted(claims.items()):
        claimants = tuple(sorted({d.distribution for d in found}))
        if name in reserved:
            shadowing[name] = claimants
        elif len(claimants) > 1 or name == UNREADABLE:
            refused[name] = claimants
        else:
            usable[name] = found[0]
    return Commands(usable, refused, shadowing)


def refusal(name: str, claimants: tuple[str, ...]) -> CommandError:
    """The error a refused name answers with."""
    message = f"the command {name!r} is declared by {', '.join(claimants)}; gnx runs none of them"
    fix = "uninstall all but one of them, or run the command by its own executable"
    return CommandError(
        message,
        kind="conflict",
        fix=fix,
        problems=[Problem(path=name, kind="name_taken", message=message, fix=fix)],
        name=name,
        claimants=list(claimants),
    )
