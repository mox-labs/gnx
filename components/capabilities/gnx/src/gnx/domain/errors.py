"""What goes wrong in a gnx command, said in the workspace's two shared contracts.

A kind the capability CLIs share keeps the code ``components/capabilities/exit-codes.json``
gives it; gnx's own kind takes a code from 10 up. A failure is one :class:`CommandError`,
printed as the ``gnx.v1.error`` envelope of ``error-envelope.json``.
"""

from __future__ import annotations

from typing import Any, Literal

from gnx.errors import GnxError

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
    "config": "components/bundles.yaml is missing, or declares what gnx cannot project",
    "conflict": "two or more installed distributions declare one command name",
    "unloadable": "an installed distribution declares a command that does not import",
    "interrupted": "Ctrl-C before the command finished",
}

EXIT_NEXT: dict[str, str] = {
    "ok": "go on",
    "unknown": "report it as a bug to the distribution the error names, with the command",
    "usage": "correct the command; `gnx --help` lists the commands",
    "config": "correct each problem the error lists, or run gnx from the root of a repository "
    "that has components/bundles.yaml",
    "conflict": "uninstall all but one of the distributions the error names, or run the "
    "command by its own executable",
    "unloadable": "reinstall the distribution the error names, or report it to its "
    "maintainer; every other command still works",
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
