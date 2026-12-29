"""``gnx plugin``: a person's machine, away from any clone. ``claude`` and ``uv`` are recording
stand-ins on a ``PATH`` that holds nothing else, so nothing of this machine's own is reached; the
folder and the projection into it are real."""

from __future__ import annotations

import importlib.metadata
import json
import os
import re
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner, Result

from gnx.adapters._in.cli import main
from gnx.adapters._out import catalog_files, uv
from gnx.adapters._out.local_folder import LocalFolder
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
        state["markets"] = [{{"name": market["name"], "source": "directory", "path": args[2]}}]
    elif args[0] == "enable":
        for entry in state["installed"]:
            entry["enabled"] = entry.get("enabled", True) or entry["id"] == args[1]
    elif not state["forgets"]:
        wanted, (_, market) = [args[1]], args[1].split("@")
        plugins = pathlib.Path(state["markets"][0]["path"]) / "plugins"
        for each in wanted:
            manifest = plugins / each.split("@")[0] / ".claude-plugin/plugin.json"
            needed = json.loads(manifest.read_text()).get("dependencies", [])
            wanted += [f"{{other}}@{{market}}" for other in needed]
            entry = {{"id": each, "scope": args[3], "version": "1.0.0"}}
            if args[3] != "user":
                entry["projectPath"] = str(pathlib.Path.cwd())
            if entry not in state["installed"]:
                state["installed"].append(entry)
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
    state["asked"] = state.get("asked", 0) + 1
    here.write_text(json.dumps(state))
    print(root / "cache")
elif args == ["tool", "dir"]:
    print(root / "tools")
else:
    state["did"].append(" ".join([sys.argv[0], *args]))
    here.write_text(json.dumps(state))
    for name in ("tool", "gnx-sdk"):
        (root / "bin" / name).write_text("#!/bin/sh\\n")
        (root / "bin" / name).chmod(0o755)
"""

GNX = importlib.metadata.version("gnx")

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
        self.says(did=[], markets=[], installed=[], refuses=False, forgets=False)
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
    def state(self) -> dict[str, Any]:
        found: dict[str, Any] = json.loads((self.root / "claude.json").read_text())
        return found

    @property
    def did(self) -> list[str]:
        """Every command run that changes the machine, in order."""
        found: list[str] = self.state["did"]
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
    uv.temporary.cache_clear()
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


def approved(*args: str) -> Result:
    """An install run twice, as an agent runs it: to be shown the steps, then with what the
    ``fix`` says once a person has agreed. The first alone when there is nothing to approve."""
    shown = gnx("install", *args)
    if shown.exit_code != 12:
        return shown
    [approval] = re.findall(r"--approve (\w+)", shown.stderr)
    return gnx("install", *args, "--approve", approval)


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
    from gnx.adapters._out.projection import check_links, missing_components, render

    carried, bundles = catalog_files.installed(), plugins()
    assert missing_components(carried, bundles) == []
    render(carried, bundles, bundles.local, tmp_path)
    assert [p for plugin in (tmp_path / "plugins").iterdir() for p in check_links(plugin)] == []


def test_a_plugin_is_projected_and_installed_from_the_folder(machine: Machine) -> None:
    machine.script(machine.bin / "tool")

    done = approved("tooled")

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
        assert "`gnx plugin install plain --scope user --approve " in result.stderr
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
    assert approved("plain").exit_code == 0
    assert gnx("check").exit_code == 0
    machine.skill.write_text("Second.\n")

    stale = gnx("check", "--json")

    assert stale.exit_code == 11
    assert [p["kind"] for p in error(stale)["problems"]] == ["stale"]
    held = machine.folder / "plugins" / "plain" / "skills" / "plain" / "SKILL.md"
    assert "First." in held.read_text(), "a check writes nothing"
    assert error(stale)["fix"] == "gnx plugin install plain --scope user"

    before = machine.did
    assert approved("plain").exit_code == 0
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

    result = approved("plain", "--json")

    assert result.exit_code == 11 and "gnx did not make it" in error(result)["message"]
    assert (machine.folder / "mine").read_text() == "kept" and machine.did == []


def test_a_command_not_on_path_is_said_and_nothing_is_done(machine: Machine) -> None:
    result = approved("composed", "--json")

    assert result.exit_code == 11 and "`tool`, which is not on PATH" in error(result)["message"]
    assert machine.did == [] and not machine.folder.exists()

    machine.script(machine.bin / "tool")
    assert approved("tooled").exit_code == 0
    (machine.bin / "tool").unlink()
    assert gnx("check", "--json").exit_code == 11


def test_a_temporary_gnx_is_installed_to_stay_first(uvx: Machine) -> None:
    shown = gnx("install", "tooled")
    assert shown.exit_code == 12 and f"`uvx gnx-sdk@{GNX} plugin install tooled" in shown.stderr

    done = approved("tooled")

    assert done.exit_code == 0, done.stderr
    keep = f"{uvx.bin / 'uv'} tool install gnx-sdk=={GNX}"
    assert uvx.did[0] == keep and keep in shown.stdout, "what runs is what was shown"
    assert uvx.did[1:] == installs(uvx, "tooled")


def test_a_temporary_gnx_gives_way_to_the_one_installed(uvx: Machine) -> None:
    uvx.script(uvx.root / "tools" / "gnx-sdk" / "bin" / "gnx-sdk")
    for args in (["install", "plain"], ["check"]):
        result = gnx(*args, "--json")
        assert result.exit_code == 11 and "without uvx" in error(result)["fix"]
    assert uvx.did == []


def test_a_failed_step_stops_the_rest_and_the_same_command_goes_on(machine: Machine) -> None:
    machine.says(refuses=True)

    result = approved("plain", "--json")

    assert result.exit_code == 8 and json.loads(result.stdout)["status"] == "failed"
    assert "refused by policy" in error(result)["message"]
    assert len(error(result)["details"]["done"]) == 2
    machine.says(refuses=False, did=[])
    assert approved("plain").exit_code == 0
    assert machine.did == installs(machine, "plain")[1:]


def test_a_required_plugin_is_in_the_plan_and_comes_with_it(machine: Machine) -> None:
    machine.script(machine.bin / "tool")
    assert "composed, and what it requires (tooled)," in gnx("install", "composed").stdout
    assert approved("composed").exit_code == 0
    assert machine.did == installs(machine, "composed"), "the host brings it, in one command"

    composed, _ = (i["id"] for i in machine.state["installed"])
    machine.says(installed=[{"id": composed, "scope": "user", "version": "1.0.0"}], did=[])
    assert "requires tooled" in error(gnx("check", "--json"))["message"]
    assert approved("composed").exit_code == 0
    assert machine.did == installs(machine, "composed")[1:]


def test_a_required_plugin_counts_only_where_it_covers_the_scope(machine: Machine) -> None:
    machine.script(machine.bin / "tool")
    assert approved("composed").exit_code == 0
    mine = {"id": "composed@demo-local", "scope": "user", "version": "1.0.0"}
    here = {"projectPath": str(machine.root)}
    narrow = {"id": "tooled@demo-local", "scope": "local", "version": "1.0.0", **here}
    machine.says(installed=[mine, narrow])

    refused = error(gnx("check", "--json"))

    assert refused["fix"] == "gnx plugin install composed --scope user"
    assert gnx("install", "composed").exit_code == 12, "there is something to do"
    machine.says(installed=[mine | {"scope": "project"} | here, narrow | {"scope": "user"}])
    assert gnx("check").exit_code == 0


def test_an_install_of_another_project_is_not_here(machine: Machine) -> None:
    assert approved("plain", "--scope", "project").exit_code == 0
    assert "plain: installed" in gnx("check").stdout
    [mine] = machine.state["installed"]
    machine.says(installed=[mine | {"projectPath": "/elsewhere", "enabled": False}])
    assert "no plugin is installed" in gnx("check").stdout
    assert gnx("install", "plain", "--scope", "project").exit_code == 12


def test_a_fix_names_the_scope_of_what_it_mends(machine: Machine) -> None:
    assert approved("plain", "--scope", "project").exit_code == 0
    machine.skill.write_text("Second.\n")
    assert error(gnx("check", "--json"))["fix"] == "gnx plugin install plain --scope project"


def test_a_plugin_had_twice_or_no_longer_carried_is_said(machine: Machine) -> None:
    assert approved("plain").exit_code == 0
    mine = {"id": "plain@demo-local", "scope": "user", "version": "1.0.0"}
    machine.says(installed=[mine, mine | {"id": "plain@demo"}])
    twice = json.loads(gnx("check", "--json").stdout)
    assert [w["fix"] for w in twice["warnings"]] == [
        "claude plugin uninstall plain@demo --scope user"
    ]

    machine.says(installed=[mine | {"id": "gone@demo-local"}])
    gone = gnx("check", "--json")
    assert error(gone)["fix"] == "claude plugin uninstall gone@demo-local --scope user"


@pytest.mark.parametrize(
    ("other", "said"),
    [
        ({"source": "directory", "path": "/elsewhere"}, "/elsewhere"),
        ({"source": "github", "repo": "some/one"}, "github some/one"),
    ],
)
def test_a_marketplace_of_that_name_from_elsewhere_is_not_replaced(
    machine: Machine, other: dict[str, str], said: str
) -> None:
    assert approved("plain").exit_code == 0
    machine.says(markets=[{"name": "demo-local", **other}], did=[])
    machine.skill.write_text("Second.\n")
    for result in (gnx("check", "--json"), gnx("install", "plain", "--json")):
        assert result.exit_code == 11 and said in error(result)["message"]
        assert "claude plugin marketplace remove demo-local" in str(error(result)["problems"])
    assert machine.did == []


def test_without_claude_code_it_is_said(machine: Machine) -> None:
    (machine.bin / "claude").unlink()
    for args in (["install", "plain"], ["check"]):
        assert "Claude Code is not here" in error(gnx(*args, "--json"))["message"]
    assert not machine.folder.exists()


def test_a_name_the_catalog_does_not_have_is_refused(machine: Machine) -> None:
    for args in (["install", "ghost"], ["check", "ghost"]):
        result = gnx(*args, "--json")
        assert result.exit_code == 4 and "composed" in error(result)["fix"]


def test_a_plan_opens_with_what_the_plugin_is_for_and_ends_with_how_to_undo_it(
    uvx: Machine,
) -> None:
    undo = [
        "claude plugin uninstall composed@demo-local --scope user",
        "claude plugin uninstall tooled@demo-local --scope user",
        "claude plugin marketplace remove demo-local",
        f"delete {uvx.folder}",
        f"{uvx.bin / 'uv'} tool uninstall gnx-sdk",
    ]

    shown = gnx("install", "composed").stdout.splitlines()

    assert shown[0] == "composed 1.0.0: Builds on another."
    assert [line.strip(" -") for line in shown[-5:]] == undo
    told = json.loads(gnx("install", "composed", "--json").stdout)
    assert (told["purpose"], told["undo"]) == ("Builds on another.", undo)


def test_an_approval_is_of_all_that_is_shown(machine: Machine) -> None:
    before = gnx("install", "plain").stderr
    manifest = machine.catalog / "bundles.yaml"
    manifest.write_text(manifest.read_text().replace("Text alone.", "Something else."))
    assert gnx("install", "plain").stderr != before


def test_a_folder_changed_by_hand_is_said_to_be_changed(machine: Machine) -> None:
    assert approved("plain").exit_code == 0
    (machine.folder / "plugins" / "plain" / "skills" / "plain" / "SKILL.md").write_text("Mine.")
    said = error(gnx("check", "--json"))["message"]
    assert "was changed since gnx" in said and "and this is" not in said
    planned = gnx("install", "plain").stdout
    assert "replacing the changes made there since" in planned
    assert "copy" in planned.splitlines()[-1], "those changes cannot be had back"

    (machine.folder / ".made-by-gnx").write_text("gnx 0.0.1\n")
    assert "are those of gnx 0.0.1, and this is gnx" in error(gnx("check", "--json"))["message"]


def test_a_disabled_plugin_is_said_and_meets_no_requirement(machine: Machine) -> None:
    machine.script(machine.bin / "tool")
    assert approved("composed").exit_code == 0
    composed, tooled = machine.state["installed"]
    machine.says(installed=[composed, tooled | {"enabled": False}], did=[])

    refused = gnx("check", "composed", "--json")

    assert refused.exit_code == 11 and "requires tooled, which is disabled" in refused.stderr
    enable = "claude plugin enable tooled@demo-local"
    assert {p["fix"] for p in error(refused)["problems"]} == {enable}
    assert "tooled: installed 1.0.0 (user, disabled)" in gnx("check").stdout
    assert enable in gnx("install", "composed").stdout
    assert approved("composed").exit_code == 0
    assert machine.did == ["claude enable tooled@demo-local"]


def test_the_check_after_an_install_looks_at_the_scope_asked_for(machine: Machine) -> None:
    assert approved("plain", "--scope", "local").exit_code == 0
    machine.says(forgets=True)
    result = approved("plain", "--json")
    assert result.exit_code == 11 and json.loads(result.stdout)["status"] == "unmet"
    assert error(result)["fix"] == "gnx plugin install plain --scope user"


def test_a_link_or_a_file_that_was_added_makes_the_folder_stale(machine: Machine) -> None:
    assert approved("plain").exit_code == 0
    added = machine.folder / "plugins" / "plain" / "skills"
    (added / ".DS_Store").touch()
    assert gnx("check").exit_code == 0, "macOS writes that one"
    (added / "extra").symlink_to(machine.catalog)
    assert gnx("check").exit_code == 11
    (added / "extra").unlink()
    (added / "x.DS_Store.md").touch()
    assert gnx("check").exit_code == 11
    (added / "x.DS_Store.md").unlink()
    text = added / "plain" / "SKILL.md"
    text.unlink()
    text.symlink_to(machine.skill)
    assert gnx("check").exit_code == 11, "the same text, by a link"


def test_only_the_steps_that_were_shown_are_carried_out(machine: Machine) -> None:
    shown = gnx("install", "plain").stderr
    [approval] = re.findall(r"--approve (\w+)", shown)
    machine.says(
        markets=[{"name": "demo-local", "source": "directory", "path": str(machine.folder)}]
    )

    for given in (approval, "made-up"):
        other = gnx("install", "plain", "--approve", given)
        assert other.exit_code == 12 and "not the ones approved" in other.stderr
        assert "marketplace add" not in other.stdout and "2. install" in other.stdout
    assert machine.did == [] and not machine.folder.exists()


def test_steps_that_changed_while_the_question_waited_are_shown_and_not_run(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slowly() -> bool:
        market = {"name": "demo-local", "source": "directory", "path": str(machine.folder)}
        machine.says(markets=[market])
        return True

    monkeypatch.setattr("gnx.adapters._in.cli._agreed", slowly)
    result = gnx("install", "plain")
    assert result.exit_code == 12 and result.stdout.count("To install it") == 2
    assert machine.did == [] and not machine.folder.exists()


def test_the_domain_names_no_program_of_a_persons_and_no_command_line() -> None:
    domain = Path(uv.__file__).parents[2] / "domain" / "local.py"
    for word in ("gnx-sdk", "uv", "claude", "--scope", "plugin install"):
        assert not re.search(rf"(?<![\w-]){word}\b", domain.read_text(), re.I), word


def test_a_folder_that_appears_after_the_plan_is_not_touched(machine: Machine) -> None:
    folder = LocalFolder("gnx 1", lambda out: out.mkdir())
    assert folder.state() == "missing"
    _a_directory(machine.folder)
    with pytest.raises(OSError, match="gnx did not make"):
        folder.write()
    assert (machine.folder / "mine").read_text() == "kept"
    assert [p.name for p in machine.folder.parent.iterdir()] == ["marketplace"]


@pytest.mark.parametrize("stopped", [KeyboardInterrupt, OSError])
def test_a_swap_that_is_stopped_leaves_the_folder_as_it_was(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, stopped: type[BaseException]
) -> None:
    assert approved("plain").exit_code == 0
    rename = Path.rename

    def stop(self: Path, target: Path) -> Path:
        if self.name == "new":
            raise stopped
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", stop)
    folder = LocalFolder("gnx 1", lambda out: out.mkdir())
    with pytest.raises(stopped):
        folder.write()
    assert (machine.folder / "plugins" / "plain").is_dir()
    assert [p.name for p in machine.folder.parent.iterdir()] == ["marketplace"]


def test_a_second_run_that_got_there_first_is_left_alone(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert approved("plain").exit_code == 0
    rename = Path.rename

    def overtaken(self: Path, target: Path) -> Path:
        moved = rename(self, target)
        if target.name == "old":
            shutil.copytree(target, machine.folder)
            (machine.folder / "theirs").touch()
        return moved

    monkeypatch.setattr(Path, "rename", overtaken)
    with pytest.raises(OSError, match="another run"):
        LocalFolder("gnx 1", lambda out: out.mkdir()).write()
    assert (machine.folder / "theirs").exists()


def test_a_mark_is_one_file_at_the_top_and_no_link(machine: Machine) -> None:
    assert approved("plain").exit_code == 0
    stray = machine.folder / "plugins" / "plain" / "x.made-by-gnx"
    stray.touch()
    assert gnx("check").exit_code == 11
    stray.unlink()
    mark = machine.folder / ".made-by-gnx"
    mark.rename(machine.root / "mark")
    mark.symlink_to(machine.root / "mark")
    assert "gnx did not make it" in error(gnx("check", "--json"))["message"]


@pytest.mark.parametrize("given", ["data", "~/data", ""])
def test_a_data_directory_that_is_not_absolute_does_not_count(
    machine: Machine, monkeypatch: pytest.MonkeyPatch, given: str
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", given)
    assert f"{machine.root}/.local/share/gnx/marketplace" in gnx("install", "plain").stdout


@pytest.mark.parametrize("said", ['{"plugins": []}', '"none"', '["plain"]', "oops"])
def test_an_answer_that_is_no_list_is_not_read_as_an_empty_one(machine: Machine, said: str) -> None:
    machine.script(machine.bin / "claude", f"#!/bin/sh\necho '{said}'\n")
    assert gnx("check").exit_code == 8


def test_the_temporary_directory_does_not_count_however_path_writes_it(
    uvx: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    lent = uvx.root / "lent"
    lent.symlink_to(uvx.root / "cache" / "env" / "bin")
    monkeypatch.setenv("PATH", os.pathsep.join(["", str(lent), str(uvx.bin)]))
    uvx.script(uvx.root / "gnx-sdk")  # an empty entry is this directory
    assert gnx("install", "tooled").exit_code == 12


def test_uv_is_asked_for_its_cache_once(uvx: Machine) -> None:
    assert gnx("install", "tooled").exit_code == 12
    assert uvx.state["asked"] == 1


def test_once_gnx_is_installed_to_stay_a_fix_names_that_one(uvx: Machine) -> None:
    uvx.says(refuses=True)
    failed = approved("tooled", "--json")
    assert failed.exit_code == 8 and len(error(failed)["details"]["done"]) == 3
    assert "`gnx plugin install tooled --scope user`" in error(failed)["fix"]


def test_an_interruption_says_what_was_done(
    machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted(self: LocalFolder) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(LocalFolder, "write", interrupted)
    stopped = approved("plain", "--json")
    assert stopped.exit_code == 130 and error(stopped)["details"]["done"] == []
    assert "write the plugins" in error(stopped)["message"]


def test_an_install_whose_check_finds_a_problem_is_not_done(machine: Machine) -> None:
    machine.says(forgets=True)
    result = approved("plain", "--json")
    assert result.exit_code == 11 and json.loads(result.stdout)["status"] == "unmet"
