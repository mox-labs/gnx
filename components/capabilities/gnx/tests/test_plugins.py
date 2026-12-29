"""``gnx plugin``: a person's machine, away from any clone. ``claude`` and ``uv`` are recording
stand-ins on a ``PATH`` that holds nothing else, so nothing of this machine's own is reached; the
folder and the projection into it are real."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner, Result

from gnx.adapters._in.cli import main
from gnx.adapters._out import catalog_files
from gnx.commandline import plugins

CLAUDE = """\
#!{python} -I
import json, pathlib, sys
here = pathlib.Path({root!r}) / "claude.json"
state = json.loads(here.read_text())
args = sys.argv[2:]
if args[:2] == ["marketplace", "list"]:
    print(json.dumps(state["markets"]))
elif args[0] == "list":
    print(json.dumps(state["installed"]))
else:
    state["did"].append(" ".join(["claude", *args]))
    if state["refuses"] and args[0] == "install":
        here.write_text(json.dumps(state))
        sys.exit("refused by policy")
    if args[:2] == ["marketplace", "add"]:
        market = json.loads((pathlib.Path(args[2]) / ".claude-plugin/marketplace.json").read_text())
        state["markets"] = [{{"name": market["name"], "path": args[2]}}]
    else:
        state["installed"].append({{"id": args[1], "scope": args[3], "version": "1.0.0"}})
    here.write_text(json.dumps(state))
"""

UV = """\
#!{python} -I
import json, pathlib, sys
root = pathlib.Path({root!r})
here = root / "claude.json"
state = json.loads(here.read_text())
args = sys.argv[1:]
if args == ["cache", "dir"]:
    print(root / "cache")
elif args == ["tool", "dir"]:
    print(root / "tools")
else:
    state["did"].append(" ".join(["uv", *args]))
    here.write_text(json.dumps(state))
    for name in ("tool", "gnx-sdk"):
        (root / "bin" / name).write_text("#!/bin/sh\\n")
        (root / "bin" / name).chmod(0o755)
"""

BUNDLES = """\
marketplace: {name: demo, owner: {name: someone}}
plugins:
  - {name: plain, version: 1.0.0, description: Text alone., skills: [plain]}
  - {name: tooled, version: 1.0.0, description: Calls a command., skills: [plain], needs: [tool]}
  - {name: composed, version: 1.0.0, description: Builds on another., requires: [tooled]}
"""


class Machine:
    def __init__(self, root: Path) -> None:
        self.root, self.bin, self.catalog = root, root / "bin", root / "catalog"
        self.folder = root / "data" / "gnx" / "marketplace"
        self.bin.mkdir()
        self.says(did=[], markets=[], installed=[], refuses=False)
        for name, text in (("claude", CLAUDE), ("uv", UV)):
            self.script(self.bin / name, text.format(python=sys.executable, root=str(root)))
        (self.catalog / "skills" / "plain").mkdir(parents=True)
        (self.catalog / "bundles.yaml").write_text(BUNDLES)
        self.skill = self.catalog / "skills" / "plain" / "SKILL.md"
        self.skill.write_text("---\nname: plain\ndescription: A skill.\n---\n\nFirst.\n")

    @staticmethod
    def script(path: Path, text: str = "#!/bin/sh\n") -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)

    def says(self, **state: Any) -> None:
        here = self.root / "claude.json"
        old = json.loads(here.read_text()) if here.exists() else {}
        here.write_text(json.dumps(old | state))

    @property
    def did(self) -> list[str]:
        """Every command run that changes the machine, in order."""
        found: list[str] = json.loads((self.root / "claude.json").read_text())["did"]
        return found


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Machine:
    made = Machine(tmp_path)
    monkeypatch.setattr(catalog_files, "CARRIED", made.catalog)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("PATH", str(made.bin))
    monkeypatch.delenv("UV", raising=False)
    return made


@pytest.fixture
def uvx(machine: Machine, monkeypatch: pytest.MonkeyPatch) -> Machine:
    """gnx run by ``uvx``: its environment is in uv's cache, and first on ``PATH``."""
    lent = machine.root / "cache" / "env" / "bin"
    for name in ("tool", "gnx-sdk", "python"):
        machine.script(lent / name)
    monkeypatch.setenv("UV", str(machine.bin / "uv"))
    monkeypatch.setenv("PATH", os.pathsep.join([str(lent), str(machine.bin)]))
    monkeypatch.setattr(sys, "prefix", str(lent.parent))
    monkeypatch.setattr(sys, "executable", str(lent / "python"))
    return machine


def gnx(*args: str) -> Result:
    return CliRunner().invoke(main, ["plugin", *args])


def error(result: Result) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(result.stderr)["error"]
    return found


def installs(machine: Machine, plugin: str) -> list[str]:
    return [
        f"claude marketplace add {machine.folder}",
        f"claude install {plugin}@demo-local --scope user",
    ]


def test_list_says_what_each_plugin_holds_and_calls(machine: Machine) -> None:
    shown = gnx("list").stdout
    assert "skills: plain" in shown and "requires: tooled" in shown and "needs: tool" in shown
    document = json.loads(gnx("list", "--json").stdout)
    assert document["schema"] == "gnx.v1.plugins"
    assert [p["needs"] for p in document["plugins"]] == [[], ["tool"], []]


def test_this_gnx_carries_every_component_its_manifest_names(tmp_path: Path) -> None:
    from gnx.adapters._out.projection import missing_components, render

    carried, bundles = catalog_files.installed(), plugins()
    assert missing_components(carried, bundles) == []
    assert render(carried, bundles, bundles.local, tmp_path).link_problems == []


def test_a_plugin_is_projected_and_installed_from_the_folder(machine: Machine) -> None:
    machine.script(machine.bin / "tool")

    done = gnx("install", "tooled", "--yes")

    assert done.exit_code == 0, done.stderr
    assert machine.did == installs(machine, "tooled"), "and uv is not run"
    held = machine.folder / "plugins" / "tooled" / "skills" / "plain" / "SKILL.md"
    assert held.read_text() == machine.skill.read_text()
    assert "next: in a Claude Code session already open, run /reload-plugins" in done.stdout
    again = json.loads(gnx("install", "tooled", "--json").stdout)
    assert (again["status"], again["steps"], again["next"]) == ("nothing_to_do", [], None)


def test_with_nobody_to_ask_the_steps_are_shown_and_nothing_changes(machine: Machine) -> None:
    shown, told = gnx("install", "plain"), gnx("install", "plain", "--json")

    for result in (shown, told):
        assert result.exit_code == 12
        assert "gnx plugin install plain --scope user --yes" in result.stderr
    assert f"claude plugin marketplace add {machine.folder}" in shown.stdout
    document = json.loads(told.stdout)
    assert document["status"] == "not_approved" and len(document["steps"]) == 3
    assert machine.did == [] and not machine.folder.exists()


@pytest.mark.parametrize(("answer", "code"), [("y\n", 0), ("\n", 12), ("n\n", 12)])
def test_a_person_is_asked_once_and_the_default_is_no(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, answer: str, code: int
) -> None:
    class Terminal:
        def __getattr__(self, name: str) -> Any:
            if name in ("stdin", "stdout"):
                return type("Tty", (), {"isatty": staticmethod(lambda: True)})
            return getattr(sys, name)

    monkeypatch.setattr("gnx.adapters._in.cli.sys", Terminal())

    result = CliRunner().invoke(main, ["plugin", "install", "plain"], input=answer)

    assert result.exit_code == code and result.stdout.count("Go ahead?") == 1
    assert bool(machine.did) == machine.folder.exists() == (code == 0)


def test_after_an_upgrade_check_says_stale_and_one_command_brings_it_up_to_date(
    machine: Machine,
) -> None:
    assert gnx("install", "plain", "--yes").exit_code == 0
    assert gnx("check").exit_code == 0
    machine.skill.write_text("Second.\n")

    stale = gnx("check", "--json")

    assert stale.exit_code == 11
    assert [p["kind"] for p in error(stale)["problems"]] == ["stale"]
    held = machine.folder / "plugins" / "plain" / "skills" / "plain" / "SKILL.md"
    assert "First." in held.read_text(), "a check writes nothing"
    assert error(stale)["fix"] == "gnx plugin install plain"

    before = machine.did
    assert gnx("install", "plain", "--yes").exit_code == 0
    assert held.read_text() == "Second.\n" and machine.did == before
    assert gnx("check").exit_code == 0
    assert [p.name for p in machine.folder.parent.iterdir()] == ["marketplace"]


def _a_directory(folder: Path) -> None:
    folder.mkdir(parents=True)
    (folder / "mine").write_text("kept")


def _a_link(folder: Path) -> None:
    elsewhere = folder.parent.parent / "elsewhere"
    _a_directory(elsewhere)
    (elsewhere / ".made-by-gnx").write_text("gnx 9")
    folder.parent.mkdir(parents=True)
    folder.symlink_to(elsewhere)


@pytest.mark.parametrize("made", [_a_directory, _a_link])
def test_a_folder_gnx_did_not_make_is_not_touched(
    machine: Machine, made: Callable[[Path], None]
) -> None:
    made(machine.folder)

    result = gnx("install", "plain", "--yes", "--json")

    assert result.exit_code == 11 and "gnx did not make it" in error(result)["message"]
    assert (machine.folder / "mine").read_text() == "kept" and machine.did == []


def test_a_command_not_on_path_is_said_and_nothing_is_done(machine: Machine) -> None:
    result = gnx("install", "composed", "--yes", "--json")

    assert result.exit_code == 11 and "`tool`, which is not on PATH" in error(result)["message"]
    assert machine.did == [] and not machine.folder.exists()

    machine.script(machine.bin / "tool")
    assert gnx("install", "tooled", "--yes").exit_code == 0
    (machine.bin / "tool").unlink()
    assert gnx("check", "--json").exit_code == 11


def test_a_temporary_gnx_is_installed_to_stay_first(uvx: Machine) -> None:
    shown = gnx("install", "tooled")
    assert shown.exit_code == 12 and "`uvx gnx-sdk plugin install tooled" in shown.stderr

    done = gnx("install", "tooled", "--yes")

    assert done.exit_code == 0, done.stderr
    assert uvx.did[0].startswith("uv tool install gnx-sdk==")
    assert uvx.did[1:] == installs(uvx, "tooled")


def test_a_temporary_gnx_gives_way_to_the_one_installed(uvx: Machine) -> None:
    uvx.script(uvx.root / "tools" / "gnx-sdk" / "bin" / "gnx-sdk")
    for args in (["install", "plain", "--yes"], ["check"]):
        result = gnx(*args, "--json")
        assert result.exit_code == 11 and "without uvx" in error(result)["fix"]
    assert uvx.did == []


def test_a_failed_step_stops_the_rest_and_the_same_command_goes_on(machine: Machine) -> None:
    machine.says(refuses=True)

    result = gnx("install", "plain", "--yes", "--json")

    assert result.exit_code == 8 and json.loads(result.stdout)["status"] == "failed"
    assert "refused by policy" in error(result)["message"]
    assert len(error(result)["details"]["done"]) == 2
    machine.says(refuses=False, did=[])
    assert gnx("install", "plain", "--yes").exit_code == 0
    assert machine.did == installs(machine, "plain")[1:]


def test_a_required_plugin_is_checked_and_brought_back(machine: Machine) -> None:
    machine.script(machine.bin / "tool")
    assert gnx("install", "composed", "--yes").exit_code == 11  # this host brings no other
    assert gnx("install", "composed", "--yes").exit_code == 0
    assert machine.did[-1] == "claude install tooled@demo-local --scope user"


def test_a_plugin_had_twice_or_no_longer_carried_is_said(machine: Machine) -> None:
    assert gnx("install", "plain", "--yes").exit_code == 0
    mine = {"id": "plain@demo-local", "scope": "user", "version": "1.0.0"}
    machine.says(installed=[mine, mine | {"id": "plain@demo"}])
    twice = json.loads(gnx("check", "--json").stdout)
    assert [w["fix"] for w in twice["warnings"]] == ["claude plugin uninstall plain@demo"]

    machine.says(installed=[mine | {"id": "gone@demo-local"}])
    gone = gnx("check", "--json")
    assert error(gone)["fix"] == "claude plugin uninstall gone@demo-local"


def test_a_marketplace_read_from_another_folder_is_pointed_back(machine: Machine) -> None:
    assert gnx("install", "plain", "--yes").exit_code == 0
    machine.says(markets=[{"name": "demo-local", "path": "/elsewhere"}], did=[])
    assert gnx("check").exit_code == 11
    assert gnx("install", "plain", "--yes").exit_code == 0
    assert machine.did == installs(machine, "plain")[:1]


def test_without_claude_code_it_is_said(machine: Machine) -> None:
    (machine.bin / "claude").unlink()
    for args in (["install", "plain", "--yes"], ["check"]):
        assert "Claude Code is not here" in error(gnx(*args, "--json"))["message"]
    assert not machine.folder.exists()


def test_a_name_the_catalog_does_not_have_is_refused(machine: Machine) -> None:
    for args in (["install", "ghost", "--yes"], ["check", "ghost"]):
        result = gnx(*args, "--json")
        assert result.exit_code == 4 and "composed" in error(result)["fix"]
