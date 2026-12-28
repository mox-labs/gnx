"""What goes wrong in what components share: a registration, a type URL, a config, a document.
``except GnxError`` catches everything raised on purpose here, and every error a component
derives from it.

Every error carries a **kind**, what the caller can do about it, so nobody parses messages.
The kinds are an open set: a component adds its own, and which exit code a kind has is for the
command that exits to say.

Every error also carries a ``fix`` (one actionable sentence, or None), ``problems`` (each a
:class:`~gnx.problems.Problem` with its key path), ``complete`` and ``details`` (structured
fields), which :meth:`GnxError.payload` renders as the envelope agreed in
``components/capabilities/error-envelope.json``. A lookup miss is also a ``KeyError`` and a
config problem also a ``ValueError``, so stdlib handlers keep working.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from gnx.problems import counted, summary

if TYPE_CHECKING:
    from collections.abc import Sequence

    from gnx.problems import Problem


class GnxError(Exception):
    """Base class for every error a component raises deliberately.

    ``problems`` lists each thing wrong (a :class:`~gnx.problems.Problem` with its path);
    ``complete`` is False when checking stopped before every problem was found, so more may
    follow once these are fixed. ``details`` holds the error's own facts.
    """

    kind: str = "unknown"

    def __init__(
        self,
        message: str,
        *,
        fix: str | None = None,
        problems: Sequence[Problem] = (),
        complete: bool = True,
        **details: Any,
    ) -> None:
        super().__init__(message)
        self.fix = fix
        self.problems: tuple[Problem, ...] = tuple(problems)
        self.complete = complete
        self.details = details

    @property
    def message(self) -> str:
        return str(self.args[0]) if self.args else type(self).__name__

    def payload(self, schema: str, *, fix: str = "") -> dict[str, Any]:
        """The error envelope, the shape ``error-envelope.json`` agrees, under the tool's own
        ``schema`` (``acme.v1.error``): ``{"schema", "error": {"kind", "message", "fix",
        "complete", "problems", "details"}}``. Every key is always present; ``fix`` is what an
        error that names no fix of its own says."""
        details = {k: v for k, v in self.details.items() if v is not None}
        body = {
            "kind": self.kind,
            "message": self.message,
            "fix": self.fix or fix,
            "complete": self.complete,
            "problems": [p.document() for p in self.problems],
            "details": details,
        }
        return {"schema": schema, "error": body}


class ConfigError(GnxError, ValueError):
    """A config, a document, a registration or a type URL is invalid.

    Always names where the bad value came from (a file, a key path, a type URL).
    """

    kind = "config"


class NotFoundError(GnxError, KeyError):
    """A name or type URL that is not registered or configured. Lists the ones that are."""

    kind = "not_found"

    def __str__(self) -> str:  # KeyError repr-quotes its argument; keep the sentence readable
        return self.message


def invalid(
    what: str,
    problems: Sequence[Problem],
    *,
    complete: bool = True,
    fix: str | None = None,
    error: type[ConfigError] | None = None,
    **details: Any,
) -> ConfigError:
    """One :class:`ConfigError` for every problem with ``what``, listed in its message. Its
    ``fix`` is the one problem's own when there is one and no other is given."""
    kind = error or ConfigError
    if fix is None and len(problems) == 1 and problems[0].fix:
        fix = problems[0].fix
    return kind(
        f"{what} ({counted(problems)}):\n{summary(problems)}",
        fix=fix or "fix each problem listed: its path names the key, its fix what to write",
        problems=problems,
        complete=complete,
        **details,
    )
