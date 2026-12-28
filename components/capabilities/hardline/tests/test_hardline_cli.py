"""The CLI's contracts with its siblings: the agreed exit codes and the agreed error envelope.

``components/capabilities/exit-codes.json`` and ``error-envelope.json`` are the workspace's,
shared by matrix, ix, recon and hardline; these are the two tests each of them has.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, get_args

import pytest
from gnx.problems import Problem

from hardline import ConfigError
from hardline.adapters._in import cli
from hardline.adapters._in.cli import (
    EXIT_CODES,
    EXIT_MEANINGS,
    EXIT_NEXT,
    PROBLEM_KINDS,
    ErrorKind,
    error_payload,
    main,
)

CONTRACTS = Path(__file__).resolve().parents[2]


def _contract(name: str) -> dict[str, Any]:
    """One of the workspace's shared contracts, beside the packages in the repository."""
    path = CONTRACTS / name
    if not path.is_file():
        pytest.skip(f"not run from the repository: no {path}")
    loaded: dict[str, Any] = json.loads(path.read_text())
    return loaded


def test_the_agreed_kinds_keep_their_agreed_codes() -> None:
    """A kind the tools share exits with the agreed code; a kind of hardline's own takes a code
    from 10 up; one kind to a code. Before: rate_limit, timeout and unavailable all on
    5, and bad_request on 3, beside config."""
    agreed = _contract("exit-codes.json")["kinds"]
    shared = set(agreed) & set(EXIT_CODES)
    assert {kind: EXIT_CODES[kind] for kind in shared} == {kind: agreed[kind] for kind in shared}
    own = {kind: code for kind, code in EXIT_CODES.items() if kind not in agreed}
    assert all(10 <= code < 128 for code in own.values()), own
    assert len(set(EXIT_CODES.values())) == len(EXIT_CODES)  # one kind to a code
    assert set(EXIT_CODES) - {"ok"} == set(get_args(ErrorKind))
    assert set(EXIT_CODES) == set(EXIT_MEANINGS) == set(EXIT_NEXT)


def test_the_envelope_is_the_agreed_shape() -> None:
    contract = _contract("error-envelope.json")
    assert "hardline" in contract["description"], "the contract names the tools it binds"
    problem = Problem(path="models.q.famly", kind="unknown_key", message="m", source="cwd x")
    payload, code = error_payload(ConfigError("bad", problems=[problem]))
    assert code == 3 and list(payload) == list(contract["envelope"]) == ["schema", "error"]
    assert payload["schema"] == "hardline.v1.error"
    body = payload["error"]
    assert list(body) == list(contract["envelope"]["error"])
    assert set(body["problems"][0]) == set(contract["problem"])
    assert body["complete"] is True and body["details"] == {} and body["fix"]
    # hardline names a shared problem kind by its agreed name, and adds its own beside them
    own = PROBLEM_KINDS - set(contract["problem_kinds"])
    assert own == {"shared_fate", "secret_unresolved"}


def test_a_defect_is_still_one_envelope_of_kind_unknown(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # An exception hardline did not mean to raise escaped as a traceback, exit 1, with no
    # JSON line under --json, though the help promised one for every failure.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))

    def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("a bug")

    monkeypatch.setattr(cli, "load_registry", broken)
    assert main(["models", "--json"]) == 1
    payload = json.loads(capsys.readouterr().err)
    error = payload["error"]
    assert error["kind"] == "unknown" and error["message"] == "RuntimeError: a bug"
    assert "bug in hardline" in error["fix"]
    assert main(["models"]) == 1
    text = capsys.readouterr().err
    assert "Traceback" in text and "hardline: error (unknown): RuntimeError: a bug" in text


def test_the_cli_says_what_each_code_means_in_its_skill() -> None:
    from hardline import get_skill

    skill = get_skill()
    for kind, code in EXIT_CODES.items():
        assert f"| {code} | `{kind}` |" in skill, kind


def test_under_json_stderr_keeps_to_the_envelope(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # A broken backend plugin no row names is logged as a warning when backends are found.
    # Under --json that line would sit on stderr beside, or instead of, the one JSON line a
    # caller parses; without --json it is said.
    from importlib.metadata import entry_points

    installed = list(entry_points(group="hardline.backends"))

    class Broken:
        name, value = "broken", "acme:Broken"

        def load(self) -> Any:
            raise ImportError("No module named 'acme'")

    monkeypatch.setattr("hardline.composition.entry_points", lambda group: [*installed, Broken()])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "hardline.yaml").write_text("models:\n  q: {backend: mock, model: m, family: x}\n")
    assert main(["models", "--json"]) == 0
    assert capsys.readouterr().err == ""
    assert main(["models"]) == 0
    assert "broken" in capsys.readouterr().err


def _complete_in_a_process(tmp_path: Path, **otel: str) -> subprocess.CompletedProcess[str]:
    """``hardline complete`` on a mock row, run as a command is, in a process of its own: the
    SDK it installs is that process's, never the test run's. ``otel`` are the ``OTEL_*``
    variables it is given; none of the caller's reach it."""
    (tmp_path / "hardline.yaml").write_text("models:\n  q: {backend: mock, model: m, family: x}\n")
    env = {key: value for key, value in os.environ.items() if not key.startswith("OTEL_")}
    env.update(HOME=str(tmp_path), **otel)
    return subprocess.run(
        [sys.executable, "-m", "hardline.adapters._in.cli", "complete", "q", "hi"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_the_command_exports_its_spans_as_the_otel_variables_ask(tmp_path: Path) -> None:
    """The command installs the OpenTelemetry SDK from the standard ``OTEL_*``
    variables, as matrix's and ix's do. Before, ``hardline complete`` exported nothing
    whatever they said: the library records through the API alone, and nothing installed an
    SDK."""
    done = _complete_in_a_process(
        tmp_path, OTEL_TRACES_EXPORTER="console", OTEL_METRICS_EXPORTER="none"
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "mock:m:hi"
    assert '"name": "chat m"' in done.stderr  # the console exporter, on stderr
    assert '"service.name": "hardline"' in done.stderr


def test_the_command_installs_nothing_when_no_variable_asks(tmp_path: Path) -> None:
    done = _complete_in_a_process(tmp_path)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "mock:m:hi" and done.stderr == ""


def test_an_exporter_hardline_does_not_install_is_said_and_skipped(tmp_path: Path) -> None:
    done = _complete_in_a_process(tmp_path, OTEL_TRACES_EXPORTER="zipkin")
    assert done.returncode == 0, done.stderr
    assert "hardline: warning: OTEL_TRACES_EXPORTER" in done.stderr and "zipkin" in done.stderr


@pytest.mark.parametrize(
    "variable", ["OTEL_EXPORTER_OTLP_PROTOCOL", "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL"]
)
def test_grpc_is_refused_and_says_what_to_set(variable: str) -> None:
    """Owner ruling 2026-10-22: hardline exports OTLP over http/protobuf only. gRPC is not
    exported, even where its exporter happens to be installed, and the warning names the
    variable and what to set instead."""
    from hardline.adapters._out.otel import _otlp

    warnings: list[Problem] = []
    assert _otlp("traces", {variable: "grpc"}, warnings) is None
    [warning] = warnings
    assert warning.path == variable and warning.got == "grpc"
    assert warning.allowed == ("http/protobuf",)
    assert "http/protobuf only" in warning.message
    assert warning.fix is not None and f"{variable}=http/protobuf" in warning.fix


def test_the_command_says_grpc_is_refused(tmp_path: Path) -> None:
    done = _complete_in_a_process(
        tmp_path,
        OTEL_TRACES_EXPORTER="otlp",
        OTEL_METRICS_EXPORTER="none",
        OTEL_EXPORTER_OTLP_PROTOCOL="grpc",
    )
    assert done.returncode == 0, done.stderr
    assert "hardline: warning: OTEL_EXPORTER_OTLP_PROTOCOL" in done.stderr
    assert "http/protobuf only" in done.stderr


def test_hardline_depends_on_no_grpc_exporter() -> None:
    from importlib.metadata import requires

    exporters = [r for r in requires("hardline") or [] if r.startswith("opentelemetry-exporter")]
    assert [r.split(">")[0] for r in exporters] == ["opentelemetry-exporter-otlp-proto-http"]
