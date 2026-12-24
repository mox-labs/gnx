"""What a verdict rests on beyond the experiment's document: the digest rule for a file
or a folder, and which options name files. The run path that freezes, records and compares
the digests is held in ``test_agent_runs.py::TestAVerdictIsTiedToWhatItJudged``."""

from __future__ import annotations

import hashlib
import os
import subprocess
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from ix_fakes import shipped_types

import ix
from ix.adapters._out.provenance import checkout, contents, digest
from ix.application.experiments import examine
from ix.domain.config import read
from ix.domain.provenance import Content, Named, named_files
from ix.domain.registration import Registration, deviations

if TYPE_CHECKING:
    from pathlib import Path

    from gnx.problems import Problem

    from ix.application.experiments import Vocabulary
    from ix.domain.types import Port


def _folder(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


class TestTheDigestRule:
    def test_a_folder_is_its_files_and_their_relative_paths(self, tmp_path: Path) -> None:
        files = {"SKILL.md": "Review the diff.\n", "notes/tone.md": "Be brief.\n"}
        one, two = _folder(tmp_path / "one", files), _folder(tmp_path / "two", files)
        os.utime(two / "SKILL.md", (0, 0))
        (two / "empty").mkdir()
        for skipped in (".git/index", "__pycache__/x.pyc", ".DS_Store"):
            _folder(two, {skipped: "changes on its own"})
        assert digest(one) == digest(two) != ""
        (two / "notes" / "tone.md").rename(two / "tone.md")
        assert digest(one) != digest(two)

    def test_a_file_is_its_bytes_and_nothing_there_is_empty(self, tmp_path: Path) -> None:
        file = _folder(tmp_path, {"rubric.md": "Helpful.\n"}) / "rubric.md"
        assert digest(file) == hashlib.sha256(b"Helpful.\n").hexdigest()
        assert digest(tmp_path / "absent") == ""

    def test_a_link_back_up_the_tree_is_followed_once(self, tmp_path: Path) -> None:
        folder = _folder(tmp_path / "skill", {"SKILL.md": "Review.\n"})
        (folder / "loop").symlink_to(folder, target_is_directory=True)
        assert len(digest(folder)) == 64


def _named(experiment: dict[str, Any], vocabulary: Vocabulary) -> tuple[Named, ...]:
    return named_files(examine(experiment, vocabulary).entries)


def _problems(port: Port, name: str, options: dict[str, Any]) -> list[Problem]:
    one = shipped_types().get(port, name)
    assert one is not None
    return list(read(one.config, options, "s", f"{port} {name}", whole=False).problems)


class TestTheFilesAnExperimentNames:
    def test_each_option_of_a_path_type_names_its_files_in_every_cell(
        self, vocabulary: Vocabulary
    ) -> None:
        experiment: dict[str, Any] = {
            "name": "variants",
            "question": "Which skill fires?",
            "genre": "evaluate",
            "factors": {"variant": ["terse", "verbose"]},
            "subjects": {
                "agent": {
                    "type": "agent-session",
                    "runtime": "mock",
                    "skills": ["skills/{variant}"],
                    "plugins": [{"type": "local", "path": "plugins/lint"}],
                    "model": "not-a-path",
                }
            },
            "sensors": [{"type": "judge", "rubric_file": "rubric.md", "model_runtime": "mock"}],
        }
        assert _named(experiment, vocabulary) == (
            Named("subjects.agent", "plugins", "plugins/lint", "plugin"),
            Named("subjects.agent", "skills", "skills/terse", "skill"),
            Named("subjects.agent", "skills", "skills/verbose", "skill"),
            Named("sensors.judge", "rubric_file", "rubric.md", "rubric file"),
        )

    def test_a_paths_option_holds_paths_or_mappings_that_hold_one(
        self, vocabulary: Vocabulary
    ) -> None:
        plugin = {"type": "local", "path": "plugins/lint"}
        options: dict[str, Any] = {"runtime": "mock", "plugins": [plugin]}
        assert _problems("subject", "agent-session", options) == []
        (problem,) = _problems("subject", "agent-session", {"runtime": "mock", "skills": [{}]})
        assert (problem.path, problem.kind) == ("s.skills.0", "option_invalid")

    def test_what_is_wrong_in_one_entry_hides_no_file_of_another(
        self, vocabulary: Vocabulary
    ) -> None:
        experiment = {
            "name": "x", "question": "?", "genre": "evaluate",
            "subjects": {"a": {"type": "agent-session", "runtime": "mock", "skills": ["s"]},
                         "b": {"type": "agent-session", "skils": ["t"]}},
        }  # fmt: skip
        assert [n.path for n in _named(experiment, vocabulary)] == ["s"]


class TestTheFilesACommandNames:
    def test_each_item_is_an_argument_relative_to_what_within_names(
        self, vocabulary: Vocabulary, tmp_path: Path
    ) -> None:
        """The program and each argument are candidates, relative to ``cwd`` for a process
        and to the experiment for a session's ``setup``; only those that name a file are
        digested, never expanded."""
        experiment: dict[str, Any] = (
            {
                "name": "commands",
                "question": "Which is faster?",
                "genre": "characterize",
                "factors": {"mode": ["slow", "fast"]},
                "subjects": {
                    "server": {
                        "type": "process",
                        "command": ["./serve", "conf/*.yaml", "--mode={mode}"],
                        "cwd": "app",
                    },
                    "agent": {"type": "agent-session", "runtime": "mock",
                              "setup": ["python3", "seed.py"]},
                },
            }
        )  # fmt: skip
        named = _named(experiment, vocabulary)
        assert [(n.entry, n.option, n.path, n.noun, n.argument) for n in named] == [
            ("subjects.server", "command", "app/serve", "program", True),
            ("subjects.server", "command", "app/conf/*.yaml", "file", True),
            ("subjects.server", "command", "app/--mode=slow", "file", True),
            ("subjects.server", "command", "app/--mode=fast", "file", True),
            ("subjects.agent", "setup", "python3", "program", True),
            ("subjects.agent", "setup", "seed.py", "file", True),
        ]
        _folder(tmp_path, {"app/serve": "#!/bin/sh\n", "app/conf/a.yaml": "x: 1\n",
                           "seed.py": "print()\n"})  # fmt: skip
        found = contents(named, str(tmp_path))
        assert [(c.path, c.label) for c in found] == [
            ("app/serve", "program serve"),
            ("seed.py", "file seed.py"),
        ]

    def test_a_command_is_a_non_empty_list_of_text(self) -> None:
        for wrong in ([], "python3 server.py", [["nested"]], [True]):
            found = _problems("subject", "process", {"command": wrong})
            assert {p.kind for p in found} == {"option_invalid"}, wrong
        assert _problems("subject", "process", {"command": ["./p", 80, 1.5, "{x}"]}) == []


class TestAFileEditedAfterRegistration:
    """What a run reads and an entry names is frozen, wherever in the entry it is named."""

    def _edited(self, lab: Path, data: dict[str, Any], file: str) -> set[str]:
        """What the deviations of ``data`` are at once ``file``, there when it was registered,
        says something else."""
        lab.mkdir()
        (lab / file).parent.mkdir(parents=True, exist_ok=True)
        (lab / file).write_text("before\n")
        (lab / "experiment.yaml").write_text(yaml.safe_dump(data))
        ix.register(lab)
        assert ix.deviations(lab).deviations == ()
        (lab / file).write_text("after\n")
        return {found.field for found in ix.deviations(lab).deviations}

    def test_a_service_s_script(self, tmp_path: Path) -> None:
        services = {"api": {"command": ["python3", "stub.py"], "cwd": "app"}}
        data = {
            "name": "x", "question": "?", "genre": "characterize", "factors": {"n": [1, 2]},
            "environment": {"type": "process", "services": services},
            "subjects": {"a": {"type": "http", "url": "http://127.0.0.1:1"}},
            "probes": [{"type": "http-load", "target": "{url}/", "load_model": "closed",
                        "duration": "1s", "concurrency": "{n}"}],
            "primary": {"metric": "error_rate"},
        }  # fmt: skip
        assert self._edited(tmp_path / "lab", data, "app/stub.py") == {
            "environment.services.api.command[app/stub.py]"
        }

    def test_an_api_s_specification_that_is_a_file(self, tmp_path: Path) -> None:
        data = {
            "name": "x", "question": "?", "genre": "fuzz",
            "subjects": {"a": {"type": "http", "url": "http://127.0.0.1:1"}},
            "probes": [{"id": "p", "type": "api-fuzz", "spec": "openapi.json", "cwd": "api"}],
            "primary": {"metric": "property_held"},
        }  # fmt: skip
        assert self._edited(tmp_path / "lab", data, "api/openapi.json") == {
            "probes.p.spec[api/openapi.json]"
        }
        data["probes"] = [{"id": "p", "type": "api-fuzz", "spec": "{url}/openapi.json"}]
        assert self._edited(tmp_path / "served", data, "openapi.json") == set()

    def test_the_test_a_campaign_runs(self, tmp_path: Path) -> None:
        data = {
            "name": "x", "question": "?", "genre": "fuzz",
            "subjects": {"a": {"type": "code", "files": ["src"]}},
            "probes": [{"id": "p", "type": "property", "test": "tests/test_x.py::test_y"}],
            "primary": {"metric": "property_held"},
        }  # fmt: skip
        assert self._edited(tmp_path / "lab", data, "tests/test_x.py") == {
            "probes.p.test[tests/test_x.py]"
        }

    @pytest.mark.parametrize("cwd", [".", "tasks"])
    def test_an_inspect_task_and_a_solver(self, tmp_path: Path, cwd: str) -> None:
        """Regression: each was digested only when ``files`` named it too."""
        data: dict[str, Any] = {
            "name": "x", "question": "?", "genre": "evaluate",
            "subjects": {"m": {"type": "inspect", "model": "mockllm/model",
                               "solver": "solve.py@react"}},
            "probes": [{"id": "s", "type": "inspect-sample", "task": "sums.py@sums",
                        "sample": "1", "cwd": cwd},
                       {"id": "t", "type": "inspect-sample", "task": "inspect_evals/gsm8k",
                        "sample": "1", "cwd": cwd}],
            "sensors": [{"type": "inspect-score", "scorer": "match"}],
            "primary": {"metric": "inspect_passed"}, "threshold": {"op": ">=", "value": 0.5},
        }  # fmt: skip
        at = "" if cwd == "." else f"{cwd}/"
        for file, where in (("sums.py", "probes.s.task"), ("solve.py", "subjects.m.solver")):
            assert self._edited(tmp_path / file, data, f"{at}{file}") == {f"{where}[{at}{file}]"}

    def test_the_first_file_a_glob_finds(self, tmp_path: Path) -> None:
        """Regression: a registration that named files and found none was compared on none."""
        skill = Content(entry="subjects.a", option="skills", path="s", label="skill s", digest="1")
        (found,) = deviations(
            Registration(experiment="e"), Registration(experiment="e", contents=(skill,))
        )
        assert found.message == "skill s was added to the experiment after registration"


class TestTheCommit:
    def test_a_repository_with_no_commit_says_so(self, tmp_path: Path) -> None:
        subprocess.run(["git", "-C", str(tmp_path), "init", "--quiet"], check=True)
        assert checkout(str(tmp_path)).no_commit == "no commit yet"

    def test_a_machine_without_git_says_so(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PATH", str(tmp_path / "nothing-here"))
        found = checkout(str(tmp_path))
        assert (found.commit, found.no_commit) == ("", "git is not installed")
