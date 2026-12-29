"""gnx as uv runs it: whether this run is one ``uvx`` made and will discard, and the command
that installs the same release to stay. uv is asked nothing unless it started this process,
which it says by setting ``UV``."""

from __future__ import annotations

import os
import shlex
import shutil
import sys
from pathlib import Path

from gnx.adapters._out.process import run
from gnx.domain.local import Step


def temporary() -> bool:
    """This gnx is in uv's cache: ``uvx`` made its environment for the run."""
    uv = os.environ.get("UV")
    if not uv:
        return False
    return Path(sys.prefix).resolve().is_relative_to(Path(run(uv, "cache", "dir")).resolve())


def kept(distribution: str) -> str | None:
    """Where ``distribution`` is installed to stay, by its command of the same name."""
    tool = Path(run(os.environ["UV"], "tool", "dir")) / distribution / "bin" / distribution
    return find(distribution) or (str(tool) if tool.exists() else None)


def keep(distribution: str, version: str) -> Step:
    command = ("tool", "install", f"{distribution}=={version}")
    return Step(
        f"install {distribution} {version} to stay, since uvx runs it from a temporary "
        "environment and the plugins call its commands",
        lambda: _quietly(command),
        shlex.join(("uv", *command)),
    )


def _quietly(command: tuple[str, ...]) -> None:
    run(os.environ["UV"], *command)


def find(command: str) -> str | None:
    """``command`` on ``PATH``, leaving out the directory uv puts first for its own runs."""
    entries = os.environ.get("PATH", "").split(os.pathsep)
    if os.environ.get("UV"):
        own = Path(sys.executable).parent
        entries = [entry for entry in entries if Path(entry) != own]
    return shutil.which(command, path=os.pathsep.join(entries))
