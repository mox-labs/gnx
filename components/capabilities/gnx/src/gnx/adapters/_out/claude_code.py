"""Claude Code as the host plugins are installed in, driven by its own ``claude plugin``
commands. gnx writes none of its files."""

from __future__ import annotations

import json
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from gnx.adapters._out.process import run, step
from gnx.domain.errors import CommandError
from gnx.domain.local import Installed, Step
from gnx.problems import Problem


class ClaudeCode:
    name = "Claude Code"
    scopes: Mapping[str, str] = {
        "user": "every project of yours",
        "project": "this project, in the settings it shares",
        "local": "this project, for you alone",
    }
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

    def source(self, marketplace: str) -> str | None:
        for entry in _listed("marketplace", "list"):
            if entry.pop("name", None) == marketplace:
                if entry.get("source") == "directory":
                    return str(entry.get("path"))
                entry.pop("installLocation", None)  # Claude Code's own copy of it
                return " ".join(map(str, entry.values()))
        return None

    def installed(self) -> list[Installed]:
        found = []
        for entry in _listed("list"):
            # Every project's are listed. Claude Code reads one where it was installed, exactly.
            if entry.get("projectPath") and Path(entry["projectPath"]).resolve() != Path.cwd():
                continue
            plugin, _, marketplace = str(entry.get("id", "")).rpartition("@")
            version = str(entry.get("folderVersion") or entry.get("version", ""))
            scope, enabled = str(entry.get("scope", "")), entry.get("enabled") is not False
            found.append(Installed(plugin, marketplace, scope, version, enabled))
        return found

    def add(self, folder: Path) -> Step:
        return step(
            f"tell Claude Code of {folder}", "claude", "plugin", "marketplace", "add", str(folder)
        )

    def install(self, plugin: str, requires: Sequence[str], marketplace: str, scope: str) -> Step:
        """One command: Claude Code installs a plugin's ``dependencies`` with it, in its scope,
        and does so again for one installed already that lacks some."""
        also = f", and what it requires ({', '.join(requires)})," if requires else ""
        does = f"install the plugin {plugin}{also} in Claude Code, {scope} scope"
        named = f"{plugin}@{marketplace}"
        return step(does, "claude", "plugin", "install", named, "--scope", scope)

    def enable(self, installed: Installed) -> Step:
        """No scope: one installed for the person can be disabled in a project, and Claude Code
        finds where when it is not told, and refuses when it is told the scope of the install."""
        named = f"{installed.plugin}@{installed.marketplace}"
        does, undo = f"enable the plugin {installed.plugin}", f"claude plugin disable {named}"
        return step(does, "claude", "plugin", "enable", named, undo=(undo,))

    def forget_command(self, marketplace: str) -> str:
        return f"claude plugin marketplace remove {marketplace}"

    def uninstall_command(self, installed: Installed) -> str:
        named = f"{installed.plugin}@{installed.marketplace}"
        return f"claude plugin uninstall {named} --scope {installed.scope}"


def _listed(*args: str) -> list[dict[str, Any]]:
    said = run("claude", "plugin", *args, "--json")
    try:
        found = json.loads(said)
    except ValueError:
        found = None
    if isinstance(found, list) and all(isinstance(entry, dict) for entry in found):
        return found
    raise CommandError(
        f"`claude plugin {' '.join(args)} --json` did not answer with a list: {said[:200]}",
        kind="run_failed",
        fix="update Claude Code, then run this again",
    )
