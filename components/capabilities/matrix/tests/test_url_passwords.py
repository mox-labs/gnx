"""A password written inside a URL of a runtime's config (a hardline row's ``base_url`` or
``proxy``) is in nothing matrix prints or records.

Regression: ``matrix config`` and ``matrix plan`` printed the row as written, password
included, and the hardline runtime's ``resolved`` carried it. The config is used as written;
what is shown has ``***`` for the user and password.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
import yaml

import matrix
from matrix.adapters._in.cli import main
from matrix.adapters._out.runtime.hardline import HardlineModelRuntime
from matrix.composition.effective import shown

if TYPE_CHECKING:
    from pathlib import Path

ROW: dict[str, object] = {
    "backend": "openai-compat",
    "model": "m",
    "family": "x",
    "api_key": "env:NO_SUCH_KEY",
}
BASE_URL: dict[str, object] = {**ROW, "base_url": "https://user:PASSWORD@h.example/v1"}
PROXY: dict[str, object] = {
    **ROW,
    "base_url": "https://h.example/v1",
    "proxy": "http://user:PASSWORD@p.example:8080",
}

COMMANDS = [
    ["config"],
    ["config", "--json"],
    ["config", "--sources", "--json"],
    ["check"],
    ["check", "--json"],
    ["plan"],
    ["plan", "--json"],
    ["agents", "--json"],
    ["run", "--input", "acme.v1.diff=diff.jsonl"],
    ["run", "--input", "acme.v1.diff=diff.jsonl", "--json"],
    ["runs", "--json"],
]


def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, row: dict[str, object]) -> None:
    """A project whose config composes a hardline runtime holding ``row``, and runs a model
    step on a mock, so a run completes with nothing called."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path / "home")
    monkeypatch.delenv("MATRIX_CONFIG", raising=False)
    config = {
        "matrix": {
            "model_runtimes": {
                "offline": {"type": "mock", "default": "ok"},
                "live": {"type": "hardline", "models": {"default": "a", "models": {"a": row}}},
            },
            "inputs": ["acme.v1.diff"],
            "components": [
                {
                    "name": "rate",
                    "type": "matrix.v1.model-step",
                    "config": {
                        "runtime": "offline",
                        "inputs": {"diff": "acme.v1.diff"},
                        "prompt": "Rate:\n{diff}",
                    },
                }
            ],
        }
    }
    (tmp_path / "matrix.yaml").write_text(yaml.safe_dump(config))
    (tmp_path / "diff.jsonl").write_text('"+ b"\n')


def _printed(capsys: pytest.CaptureFixture[str]) -> dict[str, tuple[int, str]]:
    """Each command's exit code and everything it printed, stdout and stderr."""
    printed = {}
    for command in COMMANDS:
        code = main(command)
        captured = capsys.readouterr()
        printed[" ".join(command)] = (code, captured.out + captured.err)
    return printed


def test_a_password_in_a_base_url_is_in_no_output_and_no_file_of_a_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _project(tmp_path, monkeypatch, BASE_URL)
    printed = _printed(capsys)
    assert {code for code, _ in printed.values()} == {0}, printed
    assert [name for name, (_, text) in printed.items() if "PASSWORD" in text] == []
    for command in ("config --json", "plan --json"):
        assert "https://***@h.example/v1" in printed[command][1], command
    written = [p for p in (tmp_path / ".matrix").rglob("*") if p.is_file()]
    assert len(written) > 10, "two runs were recorded"
    assert [str(p) for p in written if b"PASSWORD" in p.read_bytes()] == []


def test_a_password_in_a_proxy_is_refused_and_in_no_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """hardline refuses a proxy that carries credentials when the runtime is built; the
    refusal, and the config and plan beside it, show none of them."""
    _project(tmp_path, monkeypatch, PROXY)
    printed = _printed(capsys)
    assert printed["check"][0] == 3 and "proxy" in printed["check"][1]
    assert [name for name, (_, text) in printed.items() if "PASSWORD" in text] == []
    assert "http://***@p.example:8080" in printed["config --json"][1]


def test_what_the_hardline_runtime_resolved_holds_no_password() -> None:
    """``resolved`` is public (``SupportsResolved``): a host may record it. It is each row as
    hardline lists it, so its keys are the row's without ``api_key``."""
    models = {"default": "a", "models": {"a": BASE_URL}}
    runtime = HardlineModelRuntime.from_config(models=models)
    row = runtime.resolved["models"]["a"]
    assert row["base_url"] == "https://***@h.example/v1" and "api_key" not in row
    spec = runtime.hardline.registry.get("a")
    assert set(row) == set(spec.model_dump(mode="json", exclude={"api_key"}))
    assert "PASSWORD" not in json.dumps(runtime.resolved)


@pytest.mark.parametrize(
    ("written", "as_shown"),
    [
        ("https://user:pw@h.example/v1?a=b@c", "https://***@h.example/v1?a=b@c"),
        ("https://h.example/v1", "https://h.example/v1"),
        ("https://h.example/path@not-userinfo", "https://h.example/path@not-userinfo"),
        ("mail me at a@b.example", "mail me at a@b.example"),
    ],
)
def test_only_the_user_and_password_of_a_url_are_masked(written: str, as_shown: str) -> None:
    assert shown({"k": [written]}) == {"k": [as_shown]}
    assert matrix.MatrixConfig().model_dump(mode="json") == shown(
        matrix.MatrixConfig().model_dump(mode="json")
    )
