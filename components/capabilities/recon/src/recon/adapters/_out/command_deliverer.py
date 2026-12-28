"""The ``command`` deliverer (ruling R4): a program, run for each delivery, with the delivery as
one JSON line on its standard input.

The argument list is the config's, run as given, by no shell (``shell=False``), so nothing a row
holds can become a word of a command, a shell's or an AppleScript's: the row is on standard
input alone, ASCII JSON. The child starts in a session of its own, so a timeout stops it with
every process it started, and its stdout goes nowhere. What it writes to stderr is kept, its
last 2 KiB, to say why it failed. Its environment is the ``program_env`` need: never recon's own,
which can hold a source's credentials.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import tempfile
from typing import TYPE_CHECKING, Any

from gnx.config import Config
from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from recon.core.domain.deliverer import Delivered, Uses

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from recon.core.domain.documents import Delivery

#: The bytes of a command's stderr kept to say why it failed: its end.
_STDERR_KEPT = 2048


class CommandConfig(Config):
    """The keys a ``command`` deliverer takes: the shape an ``mcp`` source's stdio server has."""

    command: str = Field(
        description="the program run for each delivery, by its absolute path and by no shell, "
        "the row on its standard input"
    )
    args: list[str] = Field(
        default=[], description="its arguments, as given: the row is never in one of them"
    )

    @field_validator("command", mode="before")
    @classmethod
    def _one_program(cls, value: Any) -> Any:
        if isinstance(value, list):
            raise PydanticCustomError(
                "command_type",
                "a list is not one program",
                {
                    "fix": "write the program as command: and its arguments as args: (command: "
                    "/usr/local/bin/notify, args: [--mail]): it runs by no shell, so a row can "
                    "never become a word of it"
                },
            )
        return value

    @field_validator("command")
    @classmethod
    def _by_its_absolute_path(cls, value: str) -> str:
        if not value.startswith("/"):
            raise PydanticCustomError(
                "command_relative",
                "{command} is not an absolute path: it would be found on PATH, or in the "
                "project, the command's directory, where a pull or a dependency can put another "
                "program of that name",
                {
                    "command": repr(value),
                    "fix": "name the program by its absolute path (command: "
                    "/usr/local/bin/notify-mail; `command -v <name>` finds it)",
                },
            )
        return value

    @field_validator("command", "args")
    @classmethod
    def _no_nul(cls, value: str | list[str]) -> str | list[str]:
        if "\0" in "".join(value):
            raise ValueError("it holds a NUL character, which no program is given")
        return value


class CommandDeliverer:
    def __init__(self, *, program_env: Mapping[str, str], project: Path) -> None:
        self._env = program_env
        self._project = project

    def uses(self, settings: CommandConfig) -> Uses:
        return Uses(programs={"command": [settings.command, *settings.args]})

    def deliver(
        self, delivery: Delivery, settings: CommandConfig, *, timeout_s: float
    ) -> Delivered:
        program = settings.command
        with tempfile.TemporaryFile() as stderr:
            try:
                child = subprocess.Popen(  # noqa: S603 - an argument list, by no shell
                    [program, *settings.args],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=stderr,
                    cwd=self._project,
                    env=self._env,
                    shell=False,
                    close_fds=True,
                    start_new_session=True,
                )
            except OSError as exc:
                return Delivered(False, f"{program} could not be started: {exc.strerror}")
            line = (json.dumps(delivery.document()) + "\n").encode("ascii")
            try:
                child.communicate(line, timeout=timeout_s)
            except subprocess.TimeoutExpired:
                _stop(child)
                return Delivered(False, f"{program} did not exit within {timeout_s:g}s")
            if child.returncode == 0:
                return Delivered(True)
            stderr.seek(max(0, stderr.seek(0, os.SEEK_END) - _STDERR_KEPT))
            said = stderr.read().decode("utf-8", "replace").strip()
            return Delivered(False, f"{program} exited {child.returncode}: {said or '-'}")


def _stop(child: subprocess.Popen[bytes]) -> None:
    """Stop ``child`` and every process of its session, and reap it."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(child.pid, signal.SIGKILL)
    child.kill()
    child.wait()


def register(registry: Any) -> None:
    """The ``command`` deliverer."""
    registry.register(
        "recon.deliverer",
        "recon.v1.deliverer.command",
        CommandDeliverer,
        config=CommandConfig,
        needs={"program_env", "project"},
        summary="a program run by no shell for each delivery, the row on its standard input",
    )
