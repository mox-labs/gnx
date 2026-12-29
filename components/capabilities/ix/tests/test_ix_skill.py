"""``ix --skill``: the text an agent learns ix from, and the references it lists.

An agent acts on this prose, so every claim in it is held to the code: the frontmatter is a
valid skill, the version is the installed one, each command and flag it names exists, the
exit table is the one table, every example validates, each genre and type is taught from its
record, and what an agent needs to act sits within the first 5,000 tokens.
"""

from __future__ import annotations

import asyncio
import inspect
import re
import subprocess
from pathlib import Path
from typing import Any, get_args

import pytest
import yaml
from click.testing import CliRunner, Result
from ix_fakes import fake_registry
from pydantic import TypeAdapter

import ix
from ix.adapters._in.cli import main
from ix.adapters._out.k6_load import K6Load
from ix.adapters._out.sensors import group_rss_bytes
from ix.application.skill import (
    AGENT_EXAMPLES,
    COMMANDS,
    DEFINITION_FILE,
    EXAMPLES,
    FIRST_RESULT,
    GRADERS_FILE,
    PER_PROBE,
    PREREQUISITES,
    PROMPTS_LAYOUT,
    PROMPTS_PROBES,
    QUICK_START,
    REFERENCES,
    SHAPE_MARK,
    SKILL_FILE,
    VALUE_FORMS,
)
from ix.composition import Root
from ix.domain.config import Rate, Seconds, defaults
from ix.domain.errors import ERROR_KINDS, EXIT_CODES, EXIT_MEANINGS, EXIT_NEXT
from ix.domain.experiment import Experiment, Margin
from ix.domain.problem import PROBLEM_KINDS

Write = Any  # the write_experiment fixture

#: Claude Code keeps the first 5,000 tokens of an invoked skill after compaction. Tokens are
#: estimated here at 4 characters each, which is an estimate, not a tokenizer's count.
FIRST_TOKENS_AS_CHARS = 5_000 * 4

#: Every complete experiment the skill and its references show.
EVERY_EXAMPLE = {**EXAMPLES, "quick-start": QUICK_START, "first-result": FIRST_RESULT}


def _lab(folder: Path, experiment: str) -> Path:
    """``folder`` holding ``experiment`` and the files the skill shows beside it: the prompts
    example's probe files, and the graders module of the one that names it."""
    (folder / "probes").mkdir(parents=True)
    (folder / "experiment.yaml").write_text(experiment)
    if "probes" not in yaml.safe_load(experiment):
        for name, text in PROMPTS_PROBES.items():
            (folder / "probes" / f"{name}.md").write_text(text + "\n")
    if "graders.py" in experiment:
        (folder / "graders.py").write_text(GRADERS_FILE + "\n")
    return folder


def _run(*args: str) -> Result:
    return CliRunner(env={"COLUMNS": "80"}).invoke(main, list(args))


def _skill() -> str:
    return ix.skill()


def _reference(name: str) -> str:
    return ix.skill(name)


def _everything() -> str:
    return "\n".join([_skill(), *(_reference(name) for name in REFERENCES)])


def _subcommand(command: Any, words: list[str]) -> tuple[Any, list[str]]:
    """The command a snippet runs, and the words after it: a group's subcommand when the next
    word names one (``ix mutants sample``)."""
    found = getattr(command, "commands", {})
    if words and words[0] in found:
        return found[words[0]], words[1:]
    return command, words


def _frontmatter(text: str) -> tuple[dict[str, Any], str]:
    assert text.startswith("---\n"), text[:40]
    head, body = text[4:].split("\n---\n", 1)
    data = yaml.safe_load(head)
    assert isinstance(data, dict)
    return data, body


def _yaml_blocks(text: str) -> list[str]:
    return re.findall(r"```yaml\n(.*?)```", text, re.S)


class TestTheSkillIsASkill:
    def test_the_frontmatter_parses_with_the_portable_keys_only(self) -> None:
        """A top-level key outside the portable set fails a skill upload, so the version
        sits under ``metadata``."""
        data, _ = _frontmatter(_skill())
        assert list(data) == ["name", "description", "metadata"]
        assert data["name"] == "ix" and re.fullmatch(r"[a-z0-9-]{1,64}", data["name"])
        assert "version" not in data

    def test_the_description_is_a_trigger_contract(self) -> None:
        description = _frontmatter(_skill())[0]["description"]
        assert 0 < len(description) <= 1024
        assert "<" not in description and ">" not in description
        assert not description.lower().startswith(("you", "i ", "use "))  # third person
        assert "This skill should be used when the user asks to" in description
        assert len(re.findall(r'"[^"]+"', description)) >= 5  # trigger phrases

    def test_the_version_is_the_installed_one_in_the_frontmatter_and_the_first_line(
        self,
    ) -> None:
        data, body = _frontmatter(_skill())
        assert data["metadata"] == {"version": ix.__version__}
        first = body.lstrip("\n").splitlines()[0]
        assert first.startswith(f"# ix {ix.__version__}:")
        for name in REFERENCES:
            assert _reference(name).startswith(f"# ix {ix.__version__} reference: {name}\n")

    def test_skill_prints_the_text_and_exits_0(self) -> None:
        result = _run("--skill")
        assert result.exit_code == 0 and result.stdout == _skill()

    def test_the_skill_installs_the_distribution_and_names_no_tag(self) -> None:
        """Changed requirement (first-time agents, 2026-12-14): the skill said "ix is on no
        package index" and gave a git URL at ``ix-v<version>``, built from the running
        version; inside gnx-sdk that is gnx-sdk's version, so the tag named nothing. ix
        arrives in gnx-sdk, and the skill and its references name that and no tag."""
        text = _everything()
        assert "uv tool install gnx-sdk" in _skill()
        assert "uvx --from gnx-sdk ix --version" in _skill()
        assert f"# ix, version {ix.__version__}" in _skill()
        for gone in ("git+https", "subdirectory=", "no package index"):
            assert gone not in text, gone
        assert "pip install" not in _skill()

    def test_every_install_line_in_the_docs_pins_this_release_s_tag(self) -> None:
        """A page that installs ix alone, from its repository (the README, SECURITY.md, the
        how-to and the repository's README), names the tag of the release it describes, so a
        version bump without the tag fails here."""
        source = (
            f"git+https://github.com/mox-labs/gnx@ix-v{ix.__version__}"
            "#subdirectory=components/capabilities/ix"
        )
        package = Path(__file__).resolve().parents[1]
        texts = {}
        for file in (
            package / "README.md",
            package / "SECURITY.md",
            package / "docs" / "how-to" / "evaluate-an-agent.md",
            package.parents[2] / "README.md",
        ):
            if file.is_file():  # the repository's README, when run from the repository
                texts[str(file)] = file.read_text(encoding="utf-8")
        assert len(texts) in (3, 4), list(texts)
        for name, text in texts.items():
            lines = [
                line
                for line in text.splitlines()
                if "subdirectory=components/capabilities/ix" in line
            ]
            # SECURITY.md has none since 2026-12-20: an extension depends on gnx-sdk.
            assert lines or name.endswith("SECURITY.md"), name
            assert all(source in line for line in lines), (name, lines)
            assert "pip install" not in text, name
        # Every other page of ix's docs that installs ix pins the same tag (the mutation
        # how-to installs ix-cosmic-ray beside it, on the same line).
        for page in sorted((package / "docs").rglob("*.md")):
            lines = [
                line
                for line in page.read_text(encoding="utf-8").splitlines()
                if "subdirectory=components/capabilities/ix" in line
            ]
            assert all(source in line for line in lines), (str(page), lines)

    def test_ix_speaks_http_through_the_stacks_one_client(self) -> None:
        """Regression: ix was the one package on httpx, where the stack is httpx2 (owner
        ruling, 2026-10-22), so every install carried two HTTP clients."""
        from importlib.metadata import requires

        names = {re.split(r"[ <>=!~;\[]", line, maxsplit=1)[0] for line in requires("ix") or ()}
        assert "httpx2" in names and "httpx" not in names

    def test_the_claude_extra_is_named_where_it_is_needed(self) -> None:
        """Changed requirement (ruling 2026-12-18, replacing "no extras" of 2026-10-22): the
        `claude-sdk` runtime's SDK is gnx-sdk's `claude` extra. ix declares no extra of its
        own, and the skill names gnx-sdk's, never PyPI's unrelated `ix`."""
        from importlib.metadata import metadata

        assert not metadata("ix").get_all("Provides-Extra")
        assert 'uv tool install "gnx-sdk[claude]"' in _skill() and "ix[" not in _skill()

    def test_what_an_agent_needs_to_act_is_within_the_first_5000_tokens(self) -> None:
        """Changed requirement (first-time agents, 2026-12-14): the first result comes before
        everything but what ix is for, and installing comes last, since whoever reads this
        text has ix. The genre table and the host's needs follow the references, past the
        part kept; the references are all named within it."""
        skill = _skill()
        for heading in (
            "## When to use ix",
            "## Quick start",
            "## What the person decides",
            "## Commands, in the order they are used",
            "## Errors and exit codes",
            "## References",
        ):
            assert heading in skill, heading
            assert skill.index(heading) < FIRST_TOKENS_AS_CHARS, heading
        last_row = f"| {EXIT_CODES['interrupted']} | `interrupted` |"
        assert skill.index(last_row) < FIRST_TOKENS_AS_CHARS
        last_reference = f"- `{list(REFERENCES)[-1]}`:"
        assert skill.index(last_reference) < FIRST_TOKENS_AS_CHARS
        order = [skill.index(h) for h in ("## When", "## Quick", "## What the person",
                                          "## Commands", "## Errors", "## References",
                                          "## The genres", "## Install")]  # fmt: skip
        assert order == sorted(order)
        # The first example an agent can run is the first example there is.
        assert skill.index("```yaml") == skill.index(f"```yaml\n{FIRST_RESULT}")
        assert skill.index("```yaml") < 4_500


class TestTheFirstResult:
    """First-time agents, 2026-12-14: the quick start needed k6, and to compare two prompts an
    agent read four texts and found no such example. The skill opens with one that needs
    nothing but ix, and the ``prompts`` reference has it whole."""

    def test_it_runs_as_written_with_nothing_but_ix_and_calls_no_model(
        self, tmp_path: Path
    ) -> None:
        assert f"```yaml\n{FIRST_RESULT.rstrip()}\n```" in _skill()
        lab = _lab(tmp_path / "prompts", FIRST_RESULT)
        assert ix.validate(lab).valid and ix.validate(lab).warnings == ()
        plan = ix.plan(lab)
        assert plan.runnable and plan.work.model_calls == 0 and plan.trials.total == 60
        assert "60 trials on the canned replies" in _skill()
        report = ix.run(lab, dry_run=True)
        assert report.dry_run and report.verdict is None and report.exit_code == 0
        for command in ("ix validate lab/prompts", "ix plan lab/prompts",
                        "ix run lab/prompts --dry-run"):  # fmt: skip
            assert f"\n{command} " in _skill(), command

    def test_its_subjects_differ_in_the_system_prompt_alone(self) -> None:
        """An A/B of two prompts: what differs is the prompt, and the same refusal sentence
        is in both, so the text rule grades them alike."""
        for text in (FIRST_RESULT, AGENT_EXAMPLES["prompts"]):
            control, variant = yaml.safe_load(text)["subjects"].values()
            assert {k for k in control if control[k] != variant[k]} == {"system_prompt"}
            sentence = "I can only help with billing."
            assert sentence in control["system_prompt"] and sentence in variant["system_prompt"]

    def test_each_probes_grades_print_from_the_record_as_it_says(self, tmp_path: Path) -> None:
        """Regression: a dry run's report gives one pooled rate, where a grader wrong on one
        probe hides. No command prints a probe's grades, so the skill gives the lines that
        do, and they run on the record a dry run leaves."""
        assert PER_PROBE in _reference("prompts") and "no command prints" in _reference("prompts")
        report = ix.run(_lab(tmp_path / "prompts", FIRST_RESULT), dry_run=True)
        printed = subprocess.run(
            ["sh", "-c", PER_PROBE], cwd=report.location, capture_output=True, text=True, check=True
        ).stdout.splitlines()
        assert [line.split() for line in printed] == [
            ["20", "invoice", "current", "text_matched", "True"],  # the control and its A/A
            ["10", "invoice", "scoped", "text_matched", "True"],
            ["20", "software", "current", "text_matched", "True"],
            ["10", "software", "scoped", "text_matched", "True"],
        ]

    def test_the_prompts_reference_has_the_same_experiment_whole(self, tmp_path: Path) -> None:
        """Two subjects on a runtime that calls a model, a ``probes/`` folder, a deciding
        metric no model judges and a judged one beside it; its dry run calls no model."""
        text = _reference("prompts")
        assert PROMPTS_LAYOUT in text and f"```yaml\n{AGENT_EXAMPLES['prompts']}```" in text
        for name, probe in PROMPTS_PROBES.items():
            assert f"```markdown\n{probe}\n```" in text and f"probes/{name}.md" in PROMPTS_LAYOUT
        lab = _lab(tmp_path / "refusal", AGENT_EXAMPLES["prompts"])
        assert ix.validate(lab).valid
        plan = ix.plan(lab)
        assert f"`Model calls: at most {plan.work.model_calls}`" in text
        judged = {m.name for one in ix.types().of("sensor") for m in one.spec.metrics if m.judged}
        data = yaml.safe_load(AGENT_EXAMPLES["prompts"])
        assert data["primary"]["metric"] not in judged and judged & set(data["metrics"])
        report = ix.run(lab, dry_run=True)
        assert report.dry_run and report.simulated == "all" and report.exit_code == 0
        assert "`ix --skill -r prompts` opens with this experiment" in _skill()

    def test_the_pilot_it_gives_runs_the_fewest_repeats_compare_takes(self) -> None:
        compare = ix.genres().get("compare")
        assert compare is not None
        pilot = f"`ix run <path> --exploratory --repeats {compare.design.repeats.min_blocks}`"
        assert pilot in _skill() and pilot in _reference("prompts")

    def test_no_example_decides_or_estimates_by_a_reduction_without_an_interval(self) -> None:
        """Regression: the ``characterize`` example taught ``estimator: max``, whose every
        estimate comes with no interval."""
        for text in EXAMPLES.values():
            assert (yaml.safe_load(text).get("primary") or {}).get("estimator") not in {
                "min",
                "max",
            }

    def test_its_grader_module_grades_the_canned_replies_on_the_mock_runtime(
        self, tmp_path: Path
    ) -> None:
        """Regression: the ``outcome`` grader had no example, so the first-time agent did not
        try it. The module and the experiment are shown, and run as shown: each canned
        reply gets its grader's grade."""
        text = _reference("prompts")
        assert f"```python\n{GRADERS_FILE}\n```" in text
        assert f"```yaml\n{AGENT_EXAMPLES['outcome']}```" in text
        module: dict[str, Any] = {}
        exec(GRADERS_FILE, module)  # the module as shown: a mapping of names to functions
        data = yaml.safe_load(AGENT_EXAMPLES["outcome"])
        assert {p["truth"]["grader"] for p in data["probes"]} == set(module["GRADERS"])
        assert [len(inspect.signature(g).parameters) for g in module["GRADERS"].values()] == [1, 2]
        report = ix.run(_lab(tmp_path / "graded", AGENT_EXAMPLES["outcome"]), dry_run=True)
        readings = Path(report.tables["ix.v1.reading"]).read_text().splitlines()
        assert len(readings) == 20 and all('"value": true' in line for line in readings)

    def test_a_judged_quality_is_decided_on_a_rule_with_the_judge_beside(self) -> None:
        """The rule that a judged metric never decides stays; what to do instead is said
        where the rule is, and the reference has it in order."""
        when = _skill().split("Do not use ix:", 1)[1].split("## Quick start", 1)[0]
        for said in ("`judged_gate`", "`text_matched`", "`outcome_passed`", "`metrics:`"):
            assert said in when, said
        text = " ".join(_reference("prompts").split())
        for said in ("**A text rule** (`text_matched`)", "**A grader of your own**",
                     "**The judge beside it.**", "`judge_in_family`"):  # fmt: skip
            assert said in text, said

    def test_a_dry_run_is_said_to_show_no_difference_between_subjects(self) -> None:
        for text in (_skill(), _reference("prompts"), _reference("agents")):
            assert "never shows a difference between" in " ".join(text.split())


class TestReferences:
    @pytest.mark.parametrize("name", list(REFERENCES))
    def test_each_reference_prints_and_exits_0(self, name: str) -> None:
        result = _run("--skill", "-r", name)
        assert result.exit_code == 0 and result.stdout == _reference(name)

    def test_the_skill_lists_every_reference(self) -> None:
        skill = _skill()
        for name, what in REFERENCES.items():
            assert f"- `{name}`: {what}" in skill

    def test_an_unknown_reference_is_a_usage_error_naming_the_ones_there_are(self) -> None:
        result = _run("--skill", "-r", "nope")
        assert result.exit_code == EXIT_CODES["usage"] == 2 and result.stdout == ""
        said = " ".join(result.stderr.split())
        assert said.startswith("error (usage): no skill reference named 'nope'")
        assert all(name in said for name in REFERENCES) and "fix:" in said
        with pytest.raises(ix.UsageError) as raised:
            ix.skill("nope")
        assert raised.value.details == {"path": "--reference", "value": "nope"}

    def test_a_reference_without_skill_is_a_usage_error(self) -> None:
        result = _run("-r", "types")
        assert result.exit_code == 2 and "--skill" in result.stderr


class TestEveryClaimHolds:
    def _named_commands(self, text: str) -> set[str]:
        """Every ``ix <word>`` in a code span or a code block."""
        spans = re.findall(r"`([^`\n]+)`", text)
        blocks = [line for block in re.findall(r"```\w*\n(.*?)```", text, re.S)
                  for line in block.splitlines()]  # fmt: skip
        return {
            match.group(1)
            for snippet in [*spans, *blocks]
            if (match := re.match(r"ix ([a-z-][a-z-]*)", snippet.strip()))
        }

    def test_every_command_and_flag_it_names_exists(self) -> None:
        named = self._named_commands(_everything())
        commands = {name for name in named if not name.startswith("-")}
        flags = {name for name in named if name.startswith("-")}
        assert {"validate", "plan", "register", "run", "report"} <= commands
        assert commands <= set(main.commands), commands - set(main.commands)
        top = {option for param in main.params for option in param.opts}
        assert flags and flags <= top, flags - top
        assert {"--skill", "-r", "--version"} <= top
        assert {command.split()[1] for command, _ in COMMANDS} == set(main.commands)

    def test_every_flag_it_writes_after_a_command_is_one_that_command_takes(self) -> None:
        """Review D8: a flag the skill tells an agent to pass (``ix run <path> --detach``,
        ``ix events <run> --follow``) is one the command has, so following the skill never
        meets a usage error. Each code span or block line ``ix <command> ...`` is read."""
        spans = re.findall(r"`(ix [a-z][a-z-]* [^`\n]*)`", _everything())
        blocks = [line.strip() for block in re.findall(r"```\w*\n(.*?)```", _everything(), re.S)
                  for line in block.splitlines() if line.strip().startswith("ix ")]  # fmt: skip
        checked = 0
        for snippet in [*spans, *blocks]:
            command, *words = snippet.split("#", 1)[0].split()[1:]
            if command not in main.commands:
                continue  # a command that does not exist is the test above's
            # Changed requirement: a command may be a group (`ix mutants sample`), whose flags
            # are its subcommand's.
            found, words = _subcommand(main.commands[command], words)
            takes = {option for param in found.params for option in param.opts}
            for word in words:
                flag = word.split("=", 1)[0].strip("`,;:.()")
                if flag.startswith("-") and flag != "-":
                    assert flag in takes, (snippet, flag)
                    checked += 1
        assert checked > 10

    def test_the_exit_table_is_the_one_table(self) -> None:
        rows = re.findall(r"^\| (\d+) \| `([a-z_]+)` \| (.*?) \| (.*?) \|$", _skill(), re.M)
        assert [(kind, int(code)) for code, kind, _, _ in rows] == list(EXIT_CODES.items())
        for _, kind, meaning, next_step in rows:
            assert (meaning, next_step) == (EXIT_MEANINGS[kind], EXIT_NEXT[kind])
        assert set(EXIT_NEXT) == set(EXIT_CODES) == set(EXIT_MEANINGS)
        assert "`error.kind` is one of " + ", ".join(f"`{k}`" for k in ERROR_KINDS) in _skill()

    def test_every_exit_code_named_in_the_prose_is_the_tables(self) -> None:
        quick = _skill().split("## Quick start", 1)[1].split("## Commands", 1)[0]
        assert f"{EXIT_CODES['config']}: fix every problem" in quick
        for kind in ("fails", "inconclusive"):
            assert f"{EXIT_CODES[kind]} {kind}" in quick
        assert f"an unknown name exits {EXIT_CODES['usage']} (`usage`)" in _skill()

    def test_every_yaml_example_validates_and_the_shape_says_it_is_one(
        self, tmp_path: Path
    ) -> None:
        blocks = _yaml_blocks(_everything())
        shapes = [block for block in blocks if block.startswith(SHAPE_MARK)]
        assert len(shapes) == 1
        examples = [block for block in blocks if not block.startswith(SHAPE_MARK)]
        # The fuzzing reference repeats the genre's example beside one of its own, and the
        # inspect reference has one.
        assert len(examples) == 2 + len(EXAMPLES) + len(AGENT_EXAMPLES) + 3
        for index, block in enumerate(examples):
            file = _lab(tmp_path / f"example-{index}", block) / "experiment.yaml"
            result = ix.validate(file)
            assert result.valid, (block, result.problems)
            # An agent copies the examples, so each names only types this ix can run.
            assert result.warnings == (), block
            plan = ix.plan(file)
            assert plan.trials.total > 0 and plan.unbuildable == (), block

    def test_the_quick_start_can_run_here_as_written(self, tmp_path: Path) -> None:
        """It names programs that exist (``python3``) and types with adapters. Whether k6 is
        installed is the host's business; the skill says how to check."""
        assert f"```yaml\n{QUICK_START.rstrip()}\n```" in _skill()
        directory = tmp_path / "static"
        directory.mkdir()
        (directory / "experiment.yaml").write_text(QUICK_START)
        plan = ix.plan(directory)
        assert plan.genre == "evaluate" and plan.unbuildable == ()
        assert {r.need for r in plan.requirements} == {"'python3' on PATH", "'k6' on PATH"}
        assert set(yaml.safe_load(QUICK_START)) == {"name", "question", "genre", "subjects",
                                                    "probes", "primary", "threshold"}  # fmt: skip

    def test_the_registration_file_it_names_is_the_one_register_writes(
        self, tmp_path: Path
    ) -> None:
        directory = tmp_path / "static"
        directory.mkdir()
        (directory / "experiment.yaml").write_text(QUICK_START)
        ix.register(directory)
        assert (directory / "experiment.registration.json").is_file()
        assert "lab/static/experiment.registration.json" in _skill()

    def test_the_always_required_keys_are_the_models(self) -> None:
        required = [f.alias or n for n, f in Experiment.model_fields.items() if f.is_required()]
        assert required == ["name", "question", "genre", "subjects"]  # probes may be files
        assert "Always set " + ", ".join(f"`{k}`" for k in required) + "." in _skill()

    def test_the_shape_names_every_key_the_model_accepts(self) -> None:
        (shape,) = [b for b in _yaml_blocks(_reference("experiment")) if b.startswith(SHAPE_MARK)]
        for name, field in Experiment.model_fields.items():
            assert f"\n{field.alias or name}:" in shape, name

    def test_every_value_form_it_shows_parses(self) -> None:
        for example in VALUE_FORMS["duration"][1]:
            written = float(example) if example.isdigit() else example
            assert TypeAdapter(Seconds).validate_python(written) >= 0, example
        for example in VALUE_FORMS["rate"][1]:
            assert TypeAdapter(Rate).validate_python(example).number >= 1, example
        for example in VALUE_FORMS["margin"][1]:
            Margin.model_validate(float(example) if "%" not in example and "pp" not in example
                                  else example)  # fmt: skip

    def test_the_prerequisites_are_of_types_that_run_and_name_what_the_adapters_run(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        found = ix.types()
        runnable = {one.label for name, one in found.types.items() if name not in found.unusable}
        assert set(PREREQUISITES) <= runnable
        assert inspect.signature(K6Load).parameters["binary"].default == "k6"
        # The memory sensor reads `ps` from PATH: with none it reads nothing, with one it
        # reads what that one prints.
        monkeypatch.setenv("PATH", str(tmp_path))
        assert asyncio.run(group_rss_bytes(42)) is None
        ps = tmp_path / "ps"
        ps.write_text("#!/bin/sh\necho '   42   10'\necho '    7  999'\n")
        ps.chmod(0o755)
        assert asyncio.run(group_rss_bytes(42)) == 10 * 1024
        install = _skill().split("## Install and check", 1)[1]
        assert "`k6 version`" in install and "`ps`" in install


class TestTheReferencesTeachFromTheRecords:
    def test_running_and_what_cannot_be_run(self) -> None:
        running, types = _reference("running"), _reference("types")
        for said in (
            "An unregistered experiment is refused (exit\n  15)",
            "`--exploratory`",
            "**The exit code is the verdict**: 0 holds",
            ".ix/runs/<run id>/",
            "an intersection-union test",
            "two subjects that do not differ are **inconclusive**",
            "--amend --reason",
        ):
            assert said in running, said
        assert "*(cannot be built here" not in types  # every one ix ships can be
        lost = Root(registry=fake_registry(probe=None)).skill("types")
        (marked,) = [line for line in lost.splitlines() if "*(cannot be built here" in line]
        assert marked.startswith("- **`http-load`**") and "what nothing supplies" in marked

    def test_every_genre_from_its_record(self) -> None:
        genres, skill = _reference("genres"), _skill()
        for genre in ix.genres().genres.values():
            assert f"### {genre.label}" in genres
            assert genre.guidance.strip() in genres and genre.question in genres
            assert f"- Must set: {', '.join(genre.author_must_set)}." in genres
            assert f"| `{genre.label}` | {genre.question} |" in skill
            for name, form in genre.comparisons.items():
                assert f"  - `{name}`: {form}" in genres

    def test_what_it_says_must_be_set_is_what_validate_enforces(self, tmp_path: Path) -> None:
        """Reviewed defect: the skill said regress needs ``rule`` while its example left it
        out, and never said compare needs a margin. For every genre: with all the fields it
        lists, the example is valid; with any one of them removed, it is not."""
        for label, text in EXAMPLES.items():
            genre = ix.genres().get(label)
            assert genre is not None
            data = yaml.safe_load(text)
            comparison = data.get("comparison") or genre.default_comparison
            listed = [field.split(" ")[0] for field in genre.author_must_set]
            for field in listed:
                if field == "margin" and not genre.needs_margin(comparison):
                    continue
                assert field in data, (label, field)
                without = {key: value for key, value in data.items() if key != field}
                file = tmp_path / f"{label}-{field}.yaml"
                file.write_text(yaml.safe_dump(without, sort_keys=False))
                found = {p.kind for p in ix.validate(file).problems}
                assert found & {"must_set", "margin_required"}, (label, field, found)
        assert "- Must set: primary, margin." in _reference("genres")  # regress: no comparison
        assert "| `regress` | May this change ship against the baseline? | primary, margin |" in (
            _skill()
        )

    def test_every_type_from_its_registration(self) -> None:
        text = _reference("types")
        found = ix.types()
        for one in found.types.values():
            assert f"**`{one.label}`**: {one.summary}" in text
            for name in one.options:
                assert f"`{name}`{'*' if name in one.required else ''}" in text, (one.label, name)
        for sensor in found.of("sensor"):
            for metric in sensor.spec.metrics:
                assert f"metric `{metric.name}`" in text
        for environment in found.of("environment"):
            if environment.spec.service_keys:
                keys = ", ".join(f"`{{<service>.{key}}}`" for key in environment.spec.service_keys)
                assert f"**`{environment.label}`**" in text
                assert f"binds each service as {keys}" in text
        judged = [m for one in found.of("sensor") for m in one.spec.metrics if m.judged]
        # judge 4, evaluator 2, inspect-score 2
        assert text.count("JUDGED by a model") == len(judged) == 8

    def test_what_an_option_takes_is_said_as_an_author_writes_it(self) -> None:
        """One option of each form: a closed set, an open one, prompt text, a default, a default
        that follows another option or is a runtime's, what leaving it out means, and a mapping
        with keys of its own."""
        text = _reference("types")
        for said in (
            "`load_model`* (open|closed)",
            "`rate` (rate)",
            "`timeout` (duration; 60s when left out)",
            "`concurrency` (integer; left out, as its load_model says)",
            "`runtime`* (string: hardline, mock or another)",
            "`model` (string; left out, its runtime's own)",
            "`tools` (list; left out, every tool the runtime offers)",
            "`system_prompt` (string, prompt text)",
            "`skills` (paths)",
            "`command`* (command)",
            "`verify_body` (sha256)",
            "keys strategy*, rounds=3, until=SOLUTION_VERIFIED, test_timeout=30s, prompt",
            "each with keys command*, url, ready, cwd=., env, startup_timeout=30s",
        ):
            assert said in text, said

    def test_the_types_it_says_forbid_overlap_are_the_ones_declared(self) -> None:
        """Review (Ace 7): the list was written by hand, and when a probe
        came to forbid overlap the list did not say so. It is made from the declarations,
        and it names each type that forbids overlap and no other."""
        text = " ".join(_reference("experiment").split())
        said = text.split("where any type in use is `overlap: forbidden` (", 1)[1]
        said = said.split(")", 1)[0]
        named = {
            (port, name)
            for part in said.split("; ")
            for port, _, names in [part.partition(" ")]
            for name in re.findall(r"`([^`]+)`", names)
        }
        declared = {
            (one.port, one.label)
            for one in ix.types().types.values()
            if one.spec.overlap == "forbidden"
        }
        assert ("probe", "inspect-sample") in declared
        assert named == declared

    def test_the_metrics_it_says_are_contended_are_the_ones_declared(self) -> None:
        """Review (coordinator, after Ace 7): the contended metrics in the same rule were a
        hand-written sample. They are made from the metric declarations, sensor by sensor,
        so ``eval_duration_passed`` and a third party's contended metric are named too."""
        text = " ".join(_reference("experiment").split())
        said = text.split("a throughput or a memory peak is (", 1)[1].split(")", 1)[0]
        named = {
            (sensor.strip("`"), name)
            for part in said.split("; ")
            for sensor, _, names in [part.partition(": ")]
            for name in re.findall(r"`([^`]+)`", names)
        }
        declared = {
            (one.label, metric.name)
            for one in ix.types().of("sensor")
            for metric in one.spec.metrics
            if metric.contended
        }
        assert ("evaluator", "eval_duration_passed") in declared
        assert named == declared

    def test_the_genres_it_says_forbid_overlap_are_the_ones_declared(self) -> None:
        text = " ".join(_reference("experiment").split())
        said = text.split("where the genre forbids overlap (", 1)[1].split(")", 1)[0]
        declared = {
            genre.label
            for genre in ix.genres().genres.values()
            if genre.design.overlap == "forbidden"
        }
        assert declared == {"regress", "fuzz"}
        assert set(re.findall(r"`([^`]+)`", said)) == declared

    def test_what_it_says_about_unknown_keys_is_true(
        self, compare_data: dict[str, Any], write_experiment: Write
    ) -> None:
        """Reviewed defect: the skill said "an unknown key is refused" while a typo beside
        ``kind`` passed. The sentence stays; the behaviour was made to match it."""
        assert "An unknown key is refused, at the top of the file and beside" in _reference(
            "experiment"
        )
        assert "an unknown key is refused, at the top of the file and beside every" in _skill()
        compare_data["tyop"] = 1
        compare_data["subjects"]["buffered"]["comand"] = ["x"]
        compare_data["probes"][0]["durration"] = "1s"
        compare_data["environment"] = {"type": "none", "servces": {}}
        top = ix.validate(write_experiment(compare_data, "top"))
        assert [(p.path, p.kind) for p in top.problems] == [("tyop", "unknown_key")]
        del compare_data["tyop"]
        beside = ix.validate(write_experiment(compare_data, "beside"))
        assert {(p.path, p.kind) for p in beside.problems} == {
            ("subjects.buffered.comand", "option_unknown"),
            ("probes.0.durration", "option_unknown"),
            ("environment.servces", "option_unknown"),
        }

    def test_the_documents_the_problem_shape_and_the_problem_kinds(self) -> None:
        skill = _skill()
        for schema in ("ix.v1.validation", "ix.v1.plan", "ix.v1.registered", "ix.v1.deviations",
                       "ix.v1.report", "ix.v1.runs", "ix.v1.genres", "ix.v1.types",
                       "ix.v1.error"):  # fmt: skip
            assert schema in skill
        for word in ('"complete": false', "allowed", "got", "--amend --reason"):
            assert word in skill
        problems = _reference("problems")
        for kind in PROBLEM_KINDS:
            assert f"`{kind}`" in problems
        assert "ix.v2" not in _everything() and "--format" not in _everything()

    @pytest.mark.parametrize("example", sorted(EVERY_EXAMPLE))
    def test_no_example_restates_a_default(self, example: str, tmp_path: Path) -> None:
        """An example shows the minimum: every value it sets differs from what it would get
        by leaving the key out."""
        text = EVERY_EXAMPLE[example]
        data = yaml.safe_load(text)
        file = tmp_path / "experiment.yaml"
        file.write_text(text)
        full = ix.resolve(file)
        for key in ("repeats", "seed", "control", "comparison", "environment", "rationale"):
            if key not in data:
                continue
            file.write_text(yaml.safe_dump({k: v for k, v in data.items() if k != key}))
            without = ix.validate(file)
            assert not without.valid or getattr(ix.resolve(file), key, None) != getattr(
                full, key, None
            ), (example, key)
        for ref in [data.get("primary", {}), *data.get("guardrails", [])]:
            for reduction in ("statistic", "estimator"):
                if reduction in ref:
                    trimmed = yaml.safe_load(text)
                    target = (
                        trimmed["primary"]
                        if ref is data.get("primary")
                        else trimmed["guardrails"][data["guardrails"].index(ref)]
                    )
                    del target[reduction]
                    file.write_text(yaml.safe_dump(trimmed))
                    assert ix.resolve(file) != full, (example, reduction)

    def test_the_question_guide_names_genres_and_comparisons_that_exist(self) -> None:
        from ix.application.skill import QUESTION_TO_GENRE

        genres = {g.label: g for g in ix.genres().genres.values()}
        text = _skill()
        for question, answer in QUESTION_TO_GENRE:
            assert f"- {question}: {answer}." in text
            genre = genres[re.findall(r"`([a-z-]+)`", answer)[0]]
            for comparison in re.findall(r"`comparison: ([a-z-]+)`", answer):
                assert comparison in genre.comparisons, (genre.label, comparison)
        regress = genres["regress"]
        assert "non-inferiority" in regress.comparisons and "margin" in regress.author_must_set

    def test_there_is_an_example_for_each_built_in_genre(self) -> None:
        assert set(EXAMPLES) == {g.label for g in ix.genres().genres.values() if "." not in g.label}
        genres = _reference("genres")
        for example in EXAMPLES.values():
            assert f"```yaml\n{example.rstrip()}\n```" in genres


class TestTheAgentsReference:
    """What the agents reference teaches is what the configs declare and the adapters do."""

    def test_it_names_every_option_and_metric_of_the_agent_types(self) -> None:
        text = " ".join(_reference("agents").split())
        found = ix.types()
        for name in ("subject.agent-session", "subject.model-call", "probe.prompt"):
            for option in found.types[f"ix.v1.{name}"].options:
                assert f"`{option}`" in text, (name, option)
        for name in (
            "activation", "tool-usage", "function-test", "outcome", "text-match", "usage", "judge",
            "evaluator",
        ):  # fmt: skip
            sensor = found.get("sensor", name)
            assert sensor is not None and f"(`{name}`" in text, name
            for metric in sensor.spec.metrics:
                if not metric.name.startswith("judge_"):
                    assert f"`{metric.name}`" in text, (name, metric.name)
            for key in sensor.spec.truth:
                assert f"`{key}`" in text, (name, key)

    def test_its_numbers_and_words_are_the_codes(self) -> None:
        from ix.adapters._out.matrix_agents import LoopConfig, PromptConfig
        from ix.domain.summaries import NOISY

        text = " ".join(_reference("agents").split())
        # No session runtime is the default: each calls a model or not, and the reference
        # says which.
        assert "It is required, with no default" in text and "`option_missing`" in text
        for runtime, calls in [("claude-sdk", "calls a model provider)"),
                               ("mock", "calls no model")]:  # fmt: skip
            assert re.search(rf"`{runtime}` \([^)]*{re.escape(calls)}", text), runtime
        assert "one call on the matrix model runtime its `runtime` names" in text
        assert "`model_runtime` (one model call per reading" in text
        assert "`agent_runtime` (a one-turn session with no tools per reading" in text
        assert "and has no default" in text
        timeout = defaults(PromptConfig, {})["timeout"]
        until = LoopConfig.model_fields["until"].default
        assert (
            f"`timeout` ({timeout} when left out)" in text and f"(`{until}` when left out)" in text
        )
        for strategy in get_args(LoopConfig.model_fields["strategy"].annotation):
            assert f"strategy: {strategy}" in text, strategy
        assert f"more than {NOISY:g} of the range" in text

    @pytest.mark.parametrize("example", ["skill", "routing", "control"])
    def test_its_dry_run_runs_here_as_written_and_calls_no_model(
        self, example: str, tmp_path: Path
    ) -> None:
        """The order of work's second step, done to the reference's own examples with no
        edit: the dry run sets aside what only the real runtime takes. The skill folders
        are files the session is given, as the layout shows them, so they are there."""
        lab = tmp_path / example
        (lab / "skills" / "review").mkdir(parents=True)
        (lab / "skills" / "review" / "SKILL.md").write_text(SKILL_FILE + "\n")
        (lab / "experiment.yaml").write_text(AGENT_EXAMPLES[example])
        report = ix.run(lab, dry_run=True)
        assert report.dry_run and report.simulated == "all" and report.stood_in
        assert report.verdict is None and report.indication is None
        assert report.exit_code == 0

    def test_its_probe_file_puts_options_under_options_and_runs(self, tmp_path: Path) -> None:
        """Regression: the reference showed no probe file, and an agent wrote
        ``mock_response`` beside the truth, where the probe never sees it."""
        from ix.application.skill import PROBE_FILE

        assert f"```markdown\n{PROBE_FILE}\n```" in _reference("agents")
        front, body = _frontmatter(PROBE_FILE + "\n")
        assert set(front["options"]) == {"mock_response"} and body.strip()
        data = yaml.safe_load(AGENT_EXAMPLES["skill"])
        data.pop("probes")
        lab = tmp_path / "review-skill"
        (lab / "probes").mkdir(parents=True)
        (lab / "skills" / "review").mkdir(parents=True)
        (lab / "experiment.yaml").write_text(yaml.safe_dump(data))
        (lab / "probes" / f"{front['id']}.md").write_text(PROBE_FILE + "\n")
        assert ix.validate(lab).valid
        report = ix.run(lab, dry_run=True)
        interactions = Path(report.tables["ix.v1.interaction"]).read_text()
        assert front["options"]["mock_response"] in interactions

    def test_its_agent_file_is_one_a_session_plays(self, tmp_path: Path) -> None:
        """Regression: ``definition`` had no example. The file and the subject that names it
        are shown, and a dry run of them plays."""
        text = _reference("agents")
        subject = "{type: agent-session, runtime: claude-sdk, definition: agents/billing.md}"
        assert f"```markdown\n{DEFINITION_FILE}\n```" in text and f"`agent: {subject}`" in text
        data = yaml.safe_load(AGENT_EXAMPLES["evaluator"])
        data["subjects"] = {"agent": yaml.safe_load(subject)}
        lab = tmp_path / "agent-file"
        (lab / "agents").mkdir(parents=True)
        (lab / "agents" / "billing.md").write_text(DEFINITION_FILE + "\n")
        (lab / "experiment.yaml").write_text(yaml.safe_dump(data))
        assert ix.validate(lab).valid
        report = ix.run(lab, dry_run=True)
        assert report.dry_run and report.exit_code == 0
        assert [entry.label for entry in report.contents] == ["definition billing.md"]

    def test_every_flag_it_gives_a_command_is_one_of_that_command(self) -> None:
        """``ix run <path> --exploratory --repeats N``: each flag after a command is the
        command's own."""
        text = _everything()
        snippets = [*re.findall(r"`([^`\n]+)`", text), *re.findall(r"^(ix .*)$", text, re.M)]
        checked = set()
        for snippet in snippets:
            words = snippet.split()
            if len(words) < 2 or words[0] != "ix" or words[1] not in main.commands:
                continue
            command, rest = _subcommand(main.commands[words[1]], words[2:])
            own = {option for param in command.params for option in param.opts}
            for flag in (word for word in rest if word.startswith("--")):
                assert flag in own, (snippet, flag)
                checked.add((words[1], flag))
        assert ("run", "--repeats") in checked and ("run", "--exploratory") in checked

    def test_its_skill_example_is_a_skill_and_the_one_the_experiment_names(
        self, tmp_path: Path
    ) -> None:
        """The SKILL.md it shows has the two keys a skill needs, its name is its folder's and
        the one the experiment expects, and the experiment beside it validates."""
        from ix.application.skill import SKILL_FILE, SKILL_LAYOUT

        text = _reference("agents")
        assert f"```markdown\n{SKILL_FILE}\n```" in text and SKILL_LAYOUT in text
        front, _ = _frontmatter(SKILL_FILE + "\n")
        assert set(front) == {"name", "description"} and front["description"]
        assert re.fullmatch(r"[a-z0-9-]+", front["name"])
        data = yaml.safe_load(AGENT_EXAMPLES["skill"])
        (folder,) = data["subjects"]["agent"]["skills"]
        assert folder.rsplit("/", 1)[-1] == front["name"]
        assert f"skills/{front['name']}/SKILL.md" in SKILL_LAYOUT
        assert {p["truth"]["expected_skill"] for p in data["probes"]} == {front["name"]}
        assert "Skill" in data["subjects"]["agent"]["tools"]
        lab = tmp_path / "review-skill"
        (lab / "skills" / front["name"]).mkdir(parents=True)
        (lab / "skills" / front["name"] / "SKILL.md").write_text(SKILL_FILE + "\n")
        (lab / "experiment.yaml").write_text(AGENT_EXAMPLES["skill"])
        assert ix.validate(lab).valid
