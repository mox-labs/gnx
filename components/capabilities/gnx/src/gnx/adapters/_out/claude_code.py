"""Claude Code as the host plugins are installed in, driven by its own ``claude plugin``
commands. gnx writes none of its files."""

from __future__ import annotations

import json
import shlex
import shutil
from pathlib import Path
from typing import Any

from gnx.adapters._out.process import run
from gnx.domain.errors import CommandError
from gnx.domain.local import Installed, Step
from gnx.problems import Problem


class ClaudeCode:
    name = "Claude Code"
    takes_effect = "in a Claude Code session already open, run /reload-plugins, or start a new one"

    def absent(self) -> Problem | None:
        if shutil.which("claude"):
            return None
        return Problem(
            path="host",
            kind="missing",
            message="Claude Code is not here: `claude` is not on PATH",
            fix="install Claude Code (https://code.claude.com/docs)",
        )

    def folder(self, marketplace: str) -> Path | None:
        for entry in _listed("marketplace", "list"):
            if entry.get("name") == marketplace and entry.get("path"):
                return Path(entry["path"])
        return None

    def installed(self) -> list[Installed]:
        found = []
        for entry in _listed("list"):
            plugin, _, marketplace = str(entry.get("id", "")).rpartition("@")
            version = str(entry.get("folderVersion") or entry.get("version", ""))
            found.append(Installed(plugin, marketplace, str(entry.get("scope", "")), version))
        return found

    def add(self, folder: Path) -> Step:
        return _step(f"tell Claude Code of {folder}", "marketplace", "add", str(folder))

    def install(self, plugin: str, marketplace: str, scope: str) -> Step:
        does = f"install the plugin {plugin} in Claude Code, {scope} scope"
        return _step(does, "install", f"{plugin}@{marketplace}", "--scope", scope)

    def uninstall_command(self, plugin: str, marketplace: str) -> str:
        return f"claude plugin uninstall {plugin}@{marketplace}"


def _step(does: str, *args: str) -> Step:
    command = ("claude", "plugin", *args)
    return Step(does, lambda: _quietly(command), shlex.join(command))


def _quietly(command: tuple[str, ...]) -> None:
    run(*command)


def _listed(*args: str) -> list[dict[str, Any]]:
    said = run("claude", "plugin", *args, "--json")
    try:
        found = json.loads(said)
        return [entry for entry in found if isinstance(entry, dict)]
    except (ValueError, TypeError):
        raise CommandError(
            f"`claude plugin {' '.join(args)} --json` did not answer with a list: {said[:200]}",
            kind="run_failed",
            fix="update Claude Code, then run this again",
        ) from None
