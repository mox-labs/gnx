"""An agent definition is a document type like any other: a Claude Code agent file as it stands."""

from __future__ import annotations

from pathlib import Path

import pytest
from gnx.errors import ConfigError
from gnx.files import load, load_each

from matrix import AgentDefinition


def _write(folder: Path, name: str, text: str) -> Path:
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_a_claude_code_agent_file_is_an_agent_definition_as_it_stands(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "agents/x.md",
        "---\nname: rev\ndescription: d\ntools: Read, Grep\nmodel: opus\n"
        "maxTurns: 4\ncolor: red\n---\nBody here.\n",
    )
    d = load(AgentDefinition, path)
    assert (d.name, d.description, d.system_prompt) == ("rev", "d", "Body here.")
    assert (d.tools, d.model, d.max_turns, d.metadata) == (
        ("Read", "Grep"),
        "opus",
        4,
        {"color": "red"},
    )


def test_agent_tools_as_a_list_and_absent_and_the_name_from_the_file(tmp_path: Path) -> None:
    _write(tmp_path, "agents/a.md", "---\ntools: [Read]\n---\nx")
    _write(tmp_path, "agents/b.md", "---\ndescription: y\n---\nx")
    listed, absent = load_each(AgentDefinition, tmp_path / "agents", name_from_file=True)
    assert listed.tools == ("Read",) and absent.tools is None
    assert (listed.name, absent.name) == ("a", "b")


def test_an_invalid_agent_field_is_a_problem_at_its_key(tmp_path: Path) -> None:
    path = _write(tmp_path, "m.md", "---\nname: m\nmax_turns: 0\n---\nx")
    with pytest.raises(ConfigError) as raised:
        load(AgentDefinition, path)
    assert [(p.path, p.kind) for p in raised.value.problems] == [("max_turns", "invalid_value")]


def _agent_files(root: Path) -> list[Path]:
    """The agent files gnx holds under ``root``. Outside the repository there are none to read,
    and that is a skip; inside it, a glob that matches nothing is a failure."""
    if not (root / ".claude-plugin" / "marketplace.json").is_file():
        pytest.skip(f"not run from the gnx repository: no marketplace at {root}")
    agents = sorted(root.glob("incubator/agents/*/agent.md"))
    if not agents:
        pytest.fail(f"incubator/agents/*/agent.md matches nothing under {root}")
    return agents


def test_reads_every_real_agent_file_in_the_repo() -> None:
    """Every agent file gnx holds loads as a definition: written by hand for Claude Code, in
    the wild (block-scalar descriptions, comma and list tool forms, extra keys like color)."""
    for path in _agent_files(Path(__file__).resolve().parents[4]):
        d = load_each(AgentDefinition, path, name_from_file=True)[0]
        assert d.system_prompt and d.name, path


def test_a_repository_whose_agent_glob_matches_nothing_fails(tmp_path: Path) -> None:
    """Regression: the test above skipped when its glob matched nothing, so
    moving the agent files would have turned it off without a word."""
    _write(tmp_path, ".claude-plugin/marketplace.json", "{}")
    with pytest.raises(pytest.fail.Exception, match="matches nothing"):
        _agent_files(tmp_path)


def test_outside_the_repository_the_agent_files_are_skipped_with_why(tmp_path: Path) -> None:
    with pytest.raises(pytest.skip.Exception, match="not run from the gnx repository"):
        _agent_files(tmp_path)
