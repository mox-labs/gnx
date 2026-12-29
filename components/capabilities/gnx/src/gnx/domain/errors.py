"""What goes wrong in a gnx command, said in the workspace's two shared contracts.

A kind the capability CLIs share keeps the code ``components/capabilities/exit-codes.json``
gives it; gnx's own kind takes a code from 10 up. A failure is one :class:`CommandError`,
printed as the ``gnx.v1.error`` envelope of ``error-envelope.json``.
"""

from __future__ import annotations

from typing import Any, Literal

from gnx.errors import GnxError

ErrorKind = Literal[
    "unknown",
    "usage",
    "config",
    "not_found",
    "conflict",
    "run_failed",
    "unloadable",
    "unmet",
    "not_approved",
    "interrupted",
]

EXIT_CODES: dict[str, int] = {
    "ok": 0,
    "unknown": 1,
    "usage": 2,
    "config": 3,
    "not_found": 4,
    "conflict": 7,
    "run_failed": 8,
    "unloadable": 10,
    "unmet": 11,
    "not_approved": 12,
    "interrupted": 130,
}

EXIT_MEANINGS: dict[str, str] = {
    "ok": "done",
    "unknown": "a failure gnx did not classify, or a defect in a command an installed "
    "distribution declares",
    "usage": "a bad command, flag or argument",
    "config": "components/bundles.yaml is missing, or declares what gnx cannot project",
    "not_found": "the catalog has no plugin of that name",
    "conflict": "two or more installed distributions declare one command name",
    "run_failed": "a step of an install failed; the error says which, and what was done before it",
    "unloadable": "an installed distribution declares a command that does not import",
    "unmet": "a plugin, or something it takes, is not here as it should be",
    "not_approved": "an install needs a person's approval of its steps; nothing was changed",
    "interrupted": "Ctrl-C before the command finished",
}

EXIT_NEXT: dict[str, str] = {
    "ok": "go on",
    "unknown": "report it as a bug to the distribution the error names, with the command",
    "usage": "correct the command; `gnx --help` lists the commands",
    "config": "correct each problem the error lists, or run gnx from the root of a repository "
    "that has components/bundles.yaml",
    "not_found": "use one of the names the error lists",
    "run_failed": "do what the message in the error says, then what `fix` does",
    "conflict": "uninstall all but one of the distributions the error names, or run the "
    "command by its own executable",
    "unloadable": "reinstall the distribution the error names, or report it to its "
    "maintainer; every other command still works",
    "unmet": "do what `fix` says",
    "not_approved": "show the person the steps; once they agree, run the command `fix` gives",
    "interrupted": "run the command again",
}


class CommandError(GnxError):
    """A failure of a gnx command, with the kind its exit code follows from."""

    def __init__(self, message: str, *, kind: ErrorKind = "unknown", **rest: Any) -> None:
        super().__init__(message, **rest)
        self.kind = kind

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.kind]

    def document(self) -> dict[str, Any]:
        return self.payload("gnx.v1.error")
