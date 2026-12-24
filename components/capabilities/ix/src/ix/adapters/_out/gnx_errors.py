"""gnx's errors and matrix's as ix's: one translation, used wherever ix reads a document or
calls matrix.

They share ix's base and its problem record; what differs is the kinds each knows. A problem of
a kind ix does not know becomes ``invalid_value``, with its own word kept in the message; an
error of a kind ix has no class for becomes ``unknown``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ix.domain.errors import ConfigError, IxError, NotFoundError
from ix.domain.problem import CARRIED_KINDS, PROBLEM_KINDS

if TYPE_CHECKING:
    from collections.abc import Iterable

    from gnx.errors import GnxError
    from gnx.problems import Problem

#: Said beside a key ix does not know, in an experiment or a probe file.
_KEYS_HINT = "`ix --skill -r experiment` lists the keys"


def problems_of(error: GnxError) -> tuple[Problem, ...]:
    """The problems ``error`` carries, in ix's kinds."""
    return converted(error.problems)


def converted(problems: Iterable[Problem]) -> tuple[Problem, ...]:
    """``problems`` (an error's, or a document's warnings) in ix's kinds. One of a kind ix does
    not know is ``invalid_value``, with its own word kept in the message."""
    found = []
    for item in problems:
        update = {}
        if item.kind not in PROBLEM_KINDS | CARRIED_KINDS:
            update = {"kind": "invalid_value", "message": f"{item.message} ({item.kind})"}
        elif item.kind == "unknown_key" and item.fix:
            update = {"fix": f"{item.fix}; {_KEYS_HINT}"}
        found.append(item.model_copy(update=update))
    return tuple(found)


def carried_over(message: str, error: GnxError, fix: str | None = None) -> IxError:
    """``error`` as the ix error of its kind (``config``, ``not_found``; any other is
    ``unknown``), its details, problems and completeness kept."""
    kinds: dict[str, type[IxError]] = {"config": ConfigError, "not_found": NotFoundError}
    carried = kinds.get(error.kind, IxError)(
        f"{message}: {error.message}", fix=fix or error.fix, details=error.details
    )
    carried.problems = problems_of(error)
    carried.complete = error.complete
    return carried
