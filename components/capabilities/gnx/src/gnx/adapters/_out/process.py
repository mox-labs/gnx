"""Running another program's command: an argument list, never a shell line, with nothing on
stdin to answer a question it asks."""

from __future__ import annotations

import shlex
import subprocess

from gnx.domain.errors import CommandError
from gnx.domain.local import Step


def run(*command: str) -> str:
    """What ``command`` printed; raises with what it said when it fails."""
    try:
        done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    except OSError as error:
        raise _failed(command, str(error)) from error
    if done.returncode:
        raise _failed(command, done.stderr.strip() or done.stdout.strip() or "it said nothing")
    return done.stdout.strip()


def step(does: str, *command: str, undo: tuple[str, ...] = ()) -> Step:
    """A step that runs ``command``, and shows the one it runs."""
    return Step(does, lambda: run(*command), shlex.join(command), undo)


def _failed(command: tuple[str, ...], said: str) -> CommandError:
    shown = shlex.join(command)
    fix = f"run `{shown}` to see it fail"
    return CommandError(f"`{shown}` failed: {said}", kind="run_failed", fix=fix)
