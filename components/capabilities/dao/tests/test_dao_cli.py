"""What a first-time reader of dao's output is promised: every term defined, every gap with a
fix, no private identifier, and a guide whose table closes the gaps it describes."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from click.testing import CliRunner

from dao.adapters._in.cli import main
from dao.application.audit import POLICY

if TYPE_CHECKING:
    from pathlib import Path

#: Study codes, run ids and internal names that mean nothing outside the research programme.
_PRIVATE = re.compile(r"\bM[1-6]\b|run-0\d|DMAD|F-05|mudge|dao-init|NAMED-RICH|RICH-PLAIN")


def _run(*args: str) -> tuple[int, str]:
    result = CliRunner().invoke(main, list(args))
    return result.exit_code, " ".join(result.output.split())


def _small(tmp_path: Path) -> Path:
    """The first-time project: a short CLAUDE.md, one agent, one command."""
    (tmp_path / ".claude" / "agents").mkdir(parents=True)
    (tmp_path / ".claude" / "commands").mkdir()
    (tmp_path / "CLAUDE.md").write_text("# Notes app\n\nRun tests with pytest.\n")
    (tmp_path / ".claude" / "agents" / "reviewer.md").write_text(
        "---\nname: reviewer\n---\n\nReview the diff and report problems.\n"
    )
    (tmp_path / ".claude" / "commands" / "test.md").write_text("Run the tests.\n")
    return tmp_path


def _seat_body(method: str, refuses: str) -> str:
    padding = "It works through the change one step at a time and writes down what it finds. "
    body = method + " " + padding * (POLICY["seat_method_min_chars"] // len(padding) + 1)
    return f"---\nname: x\n---\n\n{body}\n\nRefuses: {refuses}\n"


def _organized(tmp_path: Path) -> Path:
    """A project written from the guide's table alone, one row per part."""
    agents = tmp_path / ".claude" / "agents"
    agents.mkdir(parents=True)
    (agents / "builder.md").write_text(_seat_body("Builds the change.", "judging its own work."))
    (agents / "reviewer.md").write_text(_seat_body("Reviews the change.", "writing the change."))
    skill = tmp_path / ".claude" / "skills" / "testing"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("# Testing\n\nA test states a requirement.\n")
    (tmp_path / ".claude" / "ratchet.md").write_text(
        "# Ratchet\n\n- Learning: run the suite before a merge.\n  Trigger: any merge.\n"
    )
    (tmp_path / "CLAUDE.md").write_text(
        "# Notes app\n\n"
        "## Routing\n\n| task | seat |\n|---|---|\n| a change | builder |\n"
        "| a check | reviewer |\n\n"
        "The verification gate is the reviewer: a cold re-read by the same model family.\n\n"
        "Sam is the accountable human. Irreversible actions and novel situations go to Sam.\n\n"
        "Non-negotiable: tests pass before a merge. Sam may amend this file.\n\n"
        "Discipline: verify before claiming, against the external test run.\n\n"
        "Process: build, then review. Convene both seats only for a design question.\n\n"
        "Perimeter: the agents change src/ and tests/. Outside it, flag, then escalate to Sam.\n"
    )
    return tmp_path


def test_skill_prints_the_packaged_guide() -> None:
    code, out = _run("--skill")
    assert code == 0
    assert "dao check ." in out and "council floor" in out and "Exit codes" in out
    assert not _PRIVATE.search(out)


def test_help_says_what_is_audited_and_what_exit_1_means() -> None:
    code, out = _run("--help")
    assert code == 0
    assert ".claude/ and CLAUDE.md" in out
    assert "does not validate Claude Code's own configuration" in out
    assert "1 `check` ran and the council floor is incomplete" in out


def test_spec_lists_all_eleven_parts() -> None:
    code, out = _run("spec")
    assert code == 0
    for n in range(1, 12):
        assert f"#{n} " in out


def test_check_gives_a_fix_with_every_gap(tmp_path: Path) -> None:
    code, out = _run("check", str(_small(tmp_path)))
    assert code == 1
    assert out.count("gap:") == out.count("fix:") > 0
    assert "no routing surface: nothing maps a task to a seat fix: add to CLAUDE.md a table" in out


def test_check_summary_tells_partial_from_absent(tmp_path: Path) -> None:
    _, out = _run("check", str(_small(tmp_path)))
    assert "council floor INCOMPLETE: absent 5, 6, 10; partial 1, 7" in out
    assert "organization delta INCOMPLETE: absent 2, 3, 4, 8, 9" not in out
    assert "organization delta INCOMPLETE: absent 3, 4, 8, 9; partial 2" in out


def test_a_project_written_from_the_guide_is_complete(tmp_path: Path) -> None:
    code, out = _run("check", str(_organized(tmp_path)))
    assert "gap:" not in out, out
    assert "council floor COMPLETE" in out and "organization delta COMPLETE" in out
    assert code == 0


def test_no_private_identifier_reaches_a_reader(tmp_path: Path) -> None:
    project = str(_small(tmp_path))
    for args in (("check", project, "-v"), ("spec", "--findings"), ("policy",), ("--help",)):
        _, out = _run(*args)
        assert not _PRIVATE.search(out), (args, _PRIVATE.search(out))


def test_figures_without_a_corpus_says_what_one_is() -> None:
    code, out = _run("figures")
    assert code == 2
    assert "needs --corpus" in out and "a corpus is a directory" in out


def test_figures_names_the_catalog_it_did_not_find(tmp_path: Path) -> None:
    code, out = _run("figures", "--corpus", str(tmp_path))
    assert code == 1
    assert "corpora/agent-craft/CATALOG.md is missing" in out
