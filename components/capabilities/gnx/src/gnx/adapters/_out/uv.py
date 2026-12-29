"""gnx as uv runs it: whether this run is one ``uvx`` made and will discard, and the command
that installs the same release to stay. uv is asked nothing unless it started this process,
which it says by setting ``UV``."""

from __future__ import annotations

import os
import shlex
import shutil
import sys
from functools import cache
from pathlib import Path

from gnx.adapters._out.process import run, step
from gnx.domain.local import Step


@cache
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
    does = (
        f"install {distribution} {version} to stay, since uvx runs it from a temporary "
        "environment and the plugins call its commands"
    )
    uv = os.environ["UV"]
    undo = (shlex.join((uv, "tool", "uninstall", distribution)),)
    return step(does, uv, "tool", "install", f"{distribution}=={version}", undo=undo)


def find(command: str) -> str | None:
    """``command`` on ``PATH``, leaving out the directory uv puts first for its own runs."""
    entries = [entry for entry in os.environ.get("PATH", "").split(os.pathsep) if entry]
    if os.environ.get("UV"):
        own = Path(sys.executable).parent.resolve()
        entries = [entry for entry in entries if Path(entry).resolve() != own]
    return shutil.which(command, path=os.pathsep.join(entries))
