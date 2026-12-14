"""What goes wrong in gnx, said in the workspace's two shared contracts.

A kind the capability CLIs share keeps the code ``components/capabilities/exit-codes.json``
gives it; gnx's own kind takes a code from 10 up. A failure is one :class:`GnxError`, printed
as the ``gnx.v1.error`` envelope of ``error-envelope.json``, with :class:`Problem` its record.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

ErrorKind = Literal["unknown", "usage", "config", "conflict", "unloadable", "interrupted"]

EXIT_CODES: dict[str, int] = {
    "ok": 0,
    "unknown": 1,
    "usage": 2,
    "config": 3,
    "conflict": 7,
    "unloadable": 10,
    "interrupted": 130,
}

EXIT_MEANINGS: dict[str, str] = {
    "ok": "done",
    "unknown": "a failure gnx did not classify, or a defect in a command an installed "
    "distribution declares",
    "usage": "a bad command, flag or argument",
    "config": "components/bundles.yaml is missing or declares no plugins",
    "conflict": "two or more installed distributions declare one command name",
    "unloadable": "an installed distribution declares a command that does not import",
    "interrupted": "Ctrl-C before the command finished",
}

EXIT_NEXT: dict[str, str] = {
    "ok": "go on",
    "unknown": "report it as a bug to the distribution the error names, with the command",
    "usage": "correct the command; `gnx --help` lists the commands",
    "config": "run gnx from the root of a repository whose components/bundles.yaml "
    "declares its plugins",
    "conflict": "uninstall all but one of the distributions the error names, or run the "
    "command by its own executable",
    "unloadable": "reinstall the distribution the error names, or report it to its "
    "maintainer; every other command still works",
    "interrupted": "run the command again",
}


@dataclass(frozen=True)
class Problem:
    """One thing wrong, as the envelope's problem record has it."""

    path: str
    kind: str
    message: str
    fix: str = ""
    allowed: tuple[str, ...] = ()
    got: Any = None
    source: str | None = None

    def document(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "kind": self.kind,
            "message": self.message,
            "fix": self.fix,
            "allowed": list(self.allowed),
            "got": self.got,
            "source": self.source,
        }


@dataclass
class GnxError(Exception):
    """A failure of a gnx command, with the kind its exit code follows from."""

    message: str
    kind: ErrorKind = "unknown"
    fix: str = ""
    problems: list[Problem] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        return self.message

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.kind]

    def document(self) -> dict[str, Any]:
        return {
            "schema": "gnx.v1.error",
            "error": {
                "kind": self.kind,
                "message": self.message,
                "fix": self.fix,
                "complete": True,
                "problems": [p.document() for p in self.problems],
                "details": self.details,
            },
        }
