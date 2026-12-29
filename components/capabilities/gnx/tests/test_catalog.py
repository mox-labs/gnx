"""``gnx list`` and ``gnx build`` over a small catalog, run from its root as a contributor does."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from gnx.adapters._in.cli import main
from gnx.commandline import CommandError, project

BUNDLES = """\
marketplace: {name: demo-market, source: acme/demo}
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
[project.optional-dependencies]
docs = ["heavy"]
"""
INDEX = Path("components/capabilities/gnx/src/gnx/assets/plugins.json")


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


def test_a_plugin_s_requirement_and_need_reach_claude_code_and_the_index(repo: Path) -> None:
    needs = "    needs: [{command: tool, version: '>=2', extra: docs}]\n    requires: [base]\n"
    base = "  - {name: base, version: 0.1.0, description: A base.}\n"
    (repo / "components" / "bundles.yaml").write_text(BUNDLES + needs + base)

    assert gnx("build").exit_code == 0

    manifest = json.loads((repo / "plugins/demo/.claude-plugin/plugin.json").read_text())
    assert manifest["dependencies"] == ["base"]
    # `claude plugin validate --strict` refuses a manifest key it does not know.
    assert "needs" not in manifest and "requires" not in manifest
    index = json.loads((repo / INDEX).read_text())
    assert (index["source"], index["distribution"]) == ("acme/demo", "acme-sdk")
    assert index["plugins"][0]["needs"] == [{"command": "tool", "version": ">=2", "extra": "docs"}]


def test_check_fails_when_the_index_gnx_carries_is_not_the_catalog_s(repo: Path) -> None:
    assert gnx("build").exit_code == 0
    (repo / INDEX).write_text((repo / INDEX).read_text().replace("A demo", "Another"))

    checked = gnx("build", "--check")

    assert checked.exit_code == 1 and f"changed: {INDEX}" in " ".join(checked.stdout.split())


@pytest.mark.parametrize(
    ("written", "path", "kind", "fix"),
    [
        ("skils: [demo]", "plugins.0.skils", "unknown_key", "remove 'skils'"),
        ("agents: [ghost]", "plugins.0.agents.0", "name_unknown", "add the component"),
        ("requires: [ghost]", "plugins.0.requires.0", "name_unknown", ""),
        ("requires: [demo]", "plugins.0.requires.0", "name_unknown", ""),
        (
            "needs: [{command: ghost, version: '>=2'}]",
            "plugins.0.needs.0.command",
            "name_unknown",
            "tool",
        ),
        (
            "needs: [{command: tool, version: '>=2', extra: ghost}]",
            "plugins.0.needs.0.extra",
            "name_unknown",
            "docs",
        ),
        (
            "needs: [{command: tool, version: '>=3'}]",
            "plugins.0.needs.0.version",
            "invalid_value",
            "2.4.0",
        ),
        (
            "needs: [{command: tool, version: latest}]",
            "plugins.0.needs.0.version",
            "invalid_value",
            "latest",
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
    assert not (repo / "plugins").exists() and not (repo / INDEX).exists()


def test_every_problem_is_said_at_once_with_its_own_fix(repo: Path) -> None:
    wrong = "    agents: [ghost]\n    needs: [{command: tool, version: '>=3'}]\n"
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
