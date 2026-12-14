"""The ``gnx.commands`` entry-point group: what installed distributions declare, and running
one declaration as its own console script would run.

Reading the group reads metadata only; nothing a distribution ships is imported until its
command is the one invoked.
"""

from __future__ import annotations

import re
import sys
import traceback
from importlib.metadata import EntryPoint, distributions
from typing import TYPE_CHECKING

from gnx.domain.commands import UNREADABLE, Declaration
from gnx.domain.errors import GnxError

if TYPE_CHECKING:
    from collections.abc import Sequence

GROUP = "gnx.commands"
_PLAIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
#: An entry point's value: ``module.path:attribute``, with or without extras.
_VALUE = re.compile(r"[\w.]+(\s*:\s*[\w.]+)?(\s*\[[\w\s,.-]*\])?")


def _key(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def declared() -> list[Declaration]:
    """Every installed declaration in the group, from distribution metadata alone. A
    distribution whose entry points cannot be read, and a declaration whose name is not a
    plain one or whose value is no object reference, are declared :data:`UNREADABLE`: their
    text is never shown, since it reaches a terminal and an agent's context before any code
    of theirs is trusted to run."""
    found: list[Declaration] = []
    seen: set[str] = set()
    for dist in distributions():
        name = ""
        try:
            name = dist.name or ""
            points = [] if _key(name) in seen else list(dist.entry_points.select(group=GROUP))
        except Exception:  # noqa: BLE001 - one distribution's metadata stops no other's
            points = [EntryPoint(UNREADABLE, "", GROUP)]
        if name:
            seen.add(_key(name))  # the first of a name on the path, as importlib takes them
        by = name if _PLAIN.fullmatch(name) else "a distribution with no plain name"
        for ep in points:
            plain = _PLAIN.fullmatch(ep.name) and _VALUE.fullmatch(ep.value)
            found.append(Declaration(ep.name if plain else UNREADABLE, by, ep.value))
    return found


def run(declaration: Declaration, prog: str, args: Sequence[str], *, quiet: bool) -> int:
    """Load the declared callable and call it as a console script does: with no arguments,
    ``sys.argv`` set to ``[prog, *args]``. Returns its exit code (1, with what it returned on
    stderr, when that is neither None nor a number); a ``SystemExit`` it raises
    passes through. ``quiet`` leaves a defect's traceback off stderr."""
    try:
        target = EntryPoint(declaration.name, declaration.value, GROUP).load()
    except Exception as error:
        raise GnxError(
            f"{declaration.distribution} declares the command {declaration.name!r} as "
            f"{declaration.value}, which does not load: {type(error).__name__}: {error}",
            kind="unloadable",
            fix=f"reinstall {declaration.distribution}, or report it to its maintainer; "
            "every other gnx command still works",
            details={"distribution": declaration.distribution, "value": declaration.value},
        ) from error
    saved = sys.argv
    sys.argv = [prog, *args]
    try:
        code = target()
    except Exception as error:  # a defect in the command: said as one envelope, attributed
        if not quiet:
            traceback.print_exc()
        raise GnxError(
            f"{declaration.distribution}'s command {declaration.name!r} raised "
            f"{type(error).__name__}: {error}",
            fix=f"report this as a bug in {declaration.distribution}, with the command",
            details={"distribution": declaration.distribution},
        ) from error
    finally:
        sys.argv = saved
    if code is None or isinstance(code, int):
        return code or 0
    print(code, file=sys.stderr)  # as ``sys.exit`` treats what a console script returns
    return 1
