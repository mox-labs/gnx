"""``gnx list`` and ``gnx build`` over a small catalog, run from its root as a contributor does."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from gnx.adapters._in.cli import main
from gnx.commandline import CommandError, project
from gnx.domain.plugins import Bundles
from gnx.errors import ConfigError
from gnx.files import load

BUNDLES = """\
marketplace: {name: demo-market}
defaults: {author: {name: someone}, license: MIT}
plugins:
  - name: demo
    version: 0.1.0
    description: A demo plugin.
    skills: [demo]
"""

#: What the workspace releases, as ``sdk.py`` writes it.
RELEASE = """\
[project]
name = "acme-sdk"
version = "2.4.0"
[project.scripts]
tool = "tool:main"
"""


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    skill = tmp_path / "components" / "skills" / "demo"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: demo\ndescription: A skill.\n---\n\nBody.\n")
    (skill / "manifest.yaml").write_text(
        "type_url: gnx.dev.v1.demo\nkind: Skill\nprovides: [demo.thing]\n"
    )
    (tmp_path / "components" / "bundles.yaml").write_text(BUNDLES)
    release = tmp_path / "components" / "capabilities" / "_sdk"
    release.mkdir(parents=True)
    (release / "pyproject.toml").write_text(RELEASE)
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    return tmp_path


def gnx(*args: str) -> Result:
    return CliRunner().invoke(main, list(args))


def test_build_projects_the_catalog_and_check_then_finds_it_clean(repo: Path) -> None:
    built = gnx("build")
    assert built.exit_code == 0, built.output
    assert "projected 1 plugin(s)" in built.stdout and "demo" in built.stdout
    assert (repo / "plugins" / "demo" / "skills" / "demo" / "SKILL.md").exists()
    market = json.loads((repo / ".claude-plugin" / "marketplace.json").read_text())
    assert [p["name"] for p in market["plugins"]] == ["demo"]

    checked = gnx("build", "--check")
    assert checked.exit_code == 0 and "clean — 1 plugin(s)" in checked.stdout


def test_check_fails_on_a_projection_edited_by_hand(repo: Path) -> None:
    assert gnx("build").exit_code == 0
    (repo / "plugins" / "demo" / "skills" / "demo" / "SKILL.md").write_text("edited\n")

    checked = gnx("build", "--check")

    assert checked.exit_code == 1
    assert "changed: demo/skills/demo/SKILL.md" in checked.stdout


def test_what_a_plugin_requires_reaches_claude_code_and_what_it_needs_does_not(repo: Path) -> None:
    more = "    needs: [tool]\n    requires: [base]\n"
    base = "  - {name: base, version: 0.1.0, description: A base.}\n"
    (repo / "components" / "bundles.yaml").write_text(BUNDLES + more + base)

    assert gnx("build").exit_code == 0

    manifest = json.loads((repo / "plugins/demo/.claude-plugin/plugin.json").read_text())
    assert manifest["dependencies"] == ["base"]
    # `claude plugin validate --strict` refuses a manifest key it does not know.
    assert "needs" not in manifest and "requires" not in manifest


def test_a_skill_a_package_carries_is_found_in_the_clone(repo: Path) -> None:
    more = "    external_skills: [{name: own, package: tool, path: assets/own}]\n"
    (repo / "components" / "bundles.yaml").write_text(BUNDLES + more)
    assert "package installed" in gnx("build").stderr

    own = repo / "components" / "capabilities" / "a-tool" / "src" / "tool" / "assets" / "own"
    own.mkdir(parents=True)
    (own / "SKILL.md").write_text("---\nname: own\n---\n")

    assert gnx("build").exit_code == 0
    assert (repo / "plugins/demo/skills/own/SKILL.md").exists()


@pytest.mark.parametrize(
    ("written", "path", "kind", "fix"),
    [
        ("skils: [demo]", "plugins.0.skils", "unknown_key", "remove 'skils'"),
        ("agents: [ghost]", "plugins.0.agents.0", "name_unknown", "link its kind's directory"),
        ("requires: [ghost]", "plugins.0.requires.0", "name_unknown", ""),
        ("requires: [demo]", "plugins.0.requires.0", "name_unknown", ""),
        ("needs: [ghost]", "plugins.0.needs.0", "name_unknown", "tool"),
        (
            "external_skills: [{name: x, package: tool, path: ../x}]",
            "plugins.0.external_skills.0.path",
            "invalid_value",
            "inside",
        ),
    ],
)
def test_a_plugin_that_cannot_be_right_is_refused_with_a_fix_and_nothing_is_written(
    repo: Path, written: str, path: str, kind: str, fix: str
) -> None:
    (repo / "components" / "bundles.yaml").write_text(f"{BUNDLES}    {written}\n")

    with pytest.raises(CommandError) as refused:
        project(repo, check=False)

    [problem] = refused.value.problems
    assert (problem.path, problem.kind) == (path, kind)
    assert problem.fix and fix in problem.fix
    built = gnx("build")
    assert built.exit_code == 3 and problem.fix in built.stderr
    assert not (repo / "plugins").exists()


@pytest.mark.parametrize(
    ("more", "kind"), [("", "name_taken"), ("    requires: [ghost]\n", "name_unknown")]
)
def test_the_manifests_own_rules_hold_wherever_it_is_read(
    tmp_path: Path, more: str, kind: str
) -> None:
    again = BUNDLES[BUNDLES.index("  - ") :] if kind == "name_taken" else ""
    (tmp_path / "bundles.yaml").write_text(BUNDLES + more + again)
    with pytest.raises(ConfigError) as refused:
        load(Bundles, tmp_path / "bundles.yaml")
    assert [p.kind for p in refused.value.problems] == [kind]


def test_a_skill_is_a_directory_with_its_text_in_it(repo: Path) -> None:
    own = repo / "components" / "capabilities" / "a-tool" / "src" / "tool"
    own.mkdir(parents=True)
    (own / "code.py").touch()
    wrong = "    external_skills: [{name: x, package: tool, path: code.py}]\n"
    (repo / "components" / "bundles.yaml").write_text(BUNDLES + wrong)
    assert gnx("build").exit_code == 3


def test_a_component_the_gnx_package_does_not_carry_fails_the_build(repo: Path) -> None:
    """The manifest is in the package, with a link beside it to each kind's directory. An agent
    whose kind has none would be projected here and missing from an installed gnx."""
    components = repo / "components"
    carried = components / "capabilities" / "gnx" / "src" / "gnx" / "assets" / "catalog"
    carried.mkdir(parents=True)
    (carried / "bundles.yaml").write_text(BUNDLES + "    agents: [helper]\n")
    (components / "bundles.yaml").unlink()
    (components / "bundles.yaml").symlink_to(carried / "bundles.yaml")
    (carried / "skills").symlink_to(components / "skills")
    (components / "agents" / "helper").mkdir(parents=True)
    (components / "agents" / "helper" / "agent.md").write_text("---\nname: helper\n---\n")

    for args in (["build"], ["build", "--check"]):
        refused = gnx(*args)
        assert refused.exit_code == 3 and "agents/helper/agent.md" in refused.stderr

    (carried / "agents").symlink_to(components / "agents")
    assert gnx("build").exit_code == 0
    assert (repo / "plugins" / "demo" / "agents" / "helper.md").exists()


def test_every_problem_is_said_at_once_with_its_own_fix(repo: Path) -> None:
    wrong = "    agents: [ghost]\n    needs: [ghost]\n"
    (repo / "components" / "bundles.yaml").write_text(BUNDLES + wrong)
    said = gnx("build").stderr
    assert "2 problems" in said and said.count("fix: ") == 2


def test_list_shows_each_component_and_a_misplaced_one(repo: Path) -> None:
    stray = repo / "components" / "agents" / "stray"
    stray.mkdir(parents=True)
    (stray / "manifest.yaml").write_text("type_url: gnx.dev.v1.stray\nkind: Skill\n")

    listed = gnx("list")
    assert listed.exit_code == 0
    assert "gnx.dev.v1.demo" in listed.stdout and "demo.thing" in listed.stdout
    assert "layout: agents/stray: kind 'Skill' belongs in components/skills/" in listed.stdout

    document = json.loads(gnx("list", "--json").stdout)
    assert document["schema"] == "gnx.v1.components"
    assert {c["type_url"]: c["path"] for c in document["components"]} == {
        "gnx.dev.v1.stray": "components/agents/stray",
        "gnx.dev.v1.demo": "components/skills/demo",
    }
    assert [(w["path"], w["kind"], w["got"]) for w in document["warnings"]] == [
        ("agents/stray", "invalid_value", "Skill")
    ]

    assert gnx("build").exit_code == 1  # a misplaced component stops the projection


def test_build_outside_a_catalog_is_a_config_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    result = gnx("build", "--check")

    assert result.exit_code == 3
    assert "components/bundles.yaml not found" in result.stderr
