"""``gnx list`` and ``gnx build`` over a small catalog, run from its root as a contributor does."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner, Result

from gnx.adapters._in.cli import main

BUNDLES = """\
marketplace: {name: demo-market}
defaults: {author: {name: someone}, license: MIT}
plugins:
  - name: demo
    version: 0.1.0
    description: A demo plugin.
    skills: [demo]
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
