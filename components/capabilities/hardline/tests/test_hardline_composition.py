"""Tier discovery and merging, secret resolution, entry-point discovery, the CLI."""

from __future__ import annotations

import json
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, Any

import pytest
import yaml

from hardline import BackendError, Completion, ConfigError, SecretError, build_runtime
from hardline.adapters._in.cli import error_payload, main
from hardline.adapters._out.secrets import EnvFileSecretResolver
from hardline.adapters._out.yaml_source import MappingConfigSource, YamlConfigSource
from hardline.composition import discover_backends, discover_sources, load_registry, merge_tiers
from hardline.domain.structured import extract_json, json_candidates

if TYPE_CHECKING:
    from pathlib import Path


def _write(path: Path, data: dict[str, Any]) -> Path:
    path.write_text(yaml.safe_dump(data))
    return path


def test_later_tier_overrides_field_by_field(tmp_path: Path) -> None:
    user = _write(
        tmp_path / "user.yaml",
        {
            "default": "q",
            "models": {"q": {"backend": "mock", "model": "a", "family": "qwen", "max_tokens": 100}},
        },
    )
    project = _write(tmp_path / "proj.yaml", {"models": {"q": {"model": "b"}}})
    reg = load_registry([YamlConfigSource(user), YamlConfigSource(project)])
    spec = reg.get()
    assert (spec.model, spec.max_tokens) == ("b", 100)


def test_error_names_the_last_tier_that_touched_the_row(tmp_path: Path) -> None:
    user = _write(
        tmp_path / "user.yaml",
        {"models": {"q": {"backend": "mock", "model": "a", "family": "qwen"}}},
    )
    project = _write(tmp_path / "proj.yaml", {"models": {"q": {"max_tokens": -1}}})
    with pytest.raises(ConfigError, match=r"proj\.yaml: models\.q\.max_tokens"):
        load_registry([YamlConfigSource(user), YamlConfigSource(project)])


def test_missing_tiers_read_as_empty(tmp_path: Path) -> None:
    merged, _, consulted = merge_tiers([YamlConfigSource(tmp_path / "nope.yaml")])
    assert merged == {"models": {}} and "absent" in consulted


def test_bad_yaml_names_the_file(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text("models: [unclosed")
    with pytest.raises(ConfigError, match="bad.yaml: not valid YAML"):
        YamlConfigSource(bad).read()


def test_explicit_env_tier_must_exist(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HARDLINE_CONFIG", str(tmp_path / "missing.yaml"))
    with pytest.raises(ConfigError, match="HARDLINE_CONFIG"):
        discover_sources(tmp_path)


def test_explicit_env_tier_is_highest(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    explicit = _write(tmp_path / "x.yaml", {"models": {}})
    monkeypatch.setenv("HARDLINE_CONFIG", str(explicit))
    assert discover_sources(tmp_path)[-1].describe().endswith(str(explicit))


def test_mapping_source_is_how_another_root_hands_its_section() -> None:
    rt = build_runtime(
        {"models": {"q": {"backend": "mock", "model": "m", "family": "qwen"}}},
        label="ix.yaml#models",
    )
    assert rt.registry.names() == ("q",)
    assert MappingConfigSource({}, "ix.yaml#models").describe() == "ix.yaml#models"


# --- secrets -------------------------------------------------------------------------


def test_env_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("K", "v")
    assert EnvFileSecretResolver().resolve("env:K") == "v"


def test_missing_env_secret_names_variable_not_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOPE", raising=False)
    with pytest.raises(SecretError, match="NOPE is not set"):
        EnvFileSecretResolver().resolve("env:NOPE")


def test_file_secret_is_stripped(tmp_path: Path) -> None:
    f = tmp_path / "key"
    f.write_text("abc\n")
    assert EnvFileSecretResolver().resolve(f"file:{f}") == "abc"


def test_missing_file_secret(tmp_path: Path) -> None:
    with pytest.raises(SecretError, match="cannot read"):
        EnvFileSecretResolver().resolve(f"file:{tmp_path / 'none'}")


def test_a_file_secret_that_is_not_text_is_a_secret_error(tmp_path: Path) -> None:
    # A key file that is not UTF-8 raised UnicodeDecodeError, which is not a HardlineError.
    f = tmp_path / "key"
    f.write_bytes(b"\xff\xfe\x00binary")
    with pytest.raises(SecretError, match="not UTF-8 text") as e:
        EnvFileSecretResolver().resolve(f"file:{f}")
    assert "binary" not in str(e.value)


def test_unknown_secret_scheme() -> None:
    with pytest.raises(SecretError, match="unknown scheme"):
        EnvFileSecretResolver().resolve("vault:x")


# --- entry points ---------------------------------------------------------------------

#: hardline's own entry points, read before any test replaces the lookup.
_INSTALLED = list(entry_points(group="hardline.backends"))

_ROW = {"model": "m", "family": "x"}


class _EP:
    def __init__(self, name: str, obj: Any = None, error: Exception | None = None) -> None:
        self.name, self.value, self._obj, self._error = name, f"pkg:{name}", obj, error

    def load(self) -> Any:
        if self._error is not None:
            raise self._error
        return self._obj


def _with_entry_points(monkeypatch: pytest.MonkeyPatch, *extra: _EP) -> None:
    monkeypatch.setattr("hardline.composition.entry_points", lambda group: [*_INSTALLED, *extra])


def test_the_built_in_backends_are_hardlines_own_entry_points() -> None:
    # No hard-coded table. The built-ins are found the way a third party's are.
    assert {ep.name for ep in _INSTALLED} >= {"openai-compat", "anthropic", "mock"}


def test_no_entry_points_means_no_backends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hardline.composition.entry_points", lambda group: [])
    assert discover_backends() == {}


def test_entry_point_backend_is_discovered(monkeypatch: pytest.MonkeyPatch) -> None:
    from hardline.adapters._out.mock import MockBackend

    _with_entry_points(monkeypatch, _EP("thirdparty", MockBackend))
    rt = build_runtime({"models": {"t": {**_ROW, "backend": "thirdparty"}}})
    assert rt.registry.names() == ("t",)


@pytest.mark.parametrize(
    ("plugin", "problem"),
    [
        (_EP("broken", error=ImportError("No module named 'acme'")), "could not be loaded"),
        (_EP("broken", object), "did not produce a ModelBackend"),
    ],
)
def test_a_broken_backend_plugin_fails_only_the_rows_naming_it(
    plugin: _EP, problem: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An ImportError in any installed plugin aborted composition for every row.
    _with_entry_points(monkeypatch, plugin)
    rt = build_runtime({"models": {"q": {**_ROW, "backend": "mock"}}})
    assert rt.registry.names() == ("q",)
    with pytest.raises(ConfigError, match=rf"models\.b\.backend: .*{problem}"):
        build_runtime({"models": {"b": {**_ROW, "backend": "broken"}}})


def test_an_entry_point_may_not_shadow_another(monkeypatch: pytest.MonkeyPatch) -> None:
    from hardline.adapters._out.mock import MockBackend

    _with_entry_points(monkeypatch, _EP("mock", MockBackend))
    with pytest.raises(ConfigError, match=r"models\.q\.backend: .*more than one entry point"):
        build_runtime({"models": {"q": {**_ROW, "backend": "mock"}}})
    rt = build_runtime({"models": {"o": {**_ROW, "backend": "openai-compat"}}})
    assert rt.registry.names() == ("o",)


# --- options and keys are checked when the runtime is composed -------------


@pytest.mark.parametrize(
    ("row", "problem"),
    [
        ({"backend": "openai-compat", "options": {"token_param": "tokens"}}, "options.token_param"),
        (
            {"backend": "openai-compat", "options": {"token_parm": "max_tokens"}},
            "options.token_parm",
        ),
        ({"backend": "anthropic", "api_key": "env:K", "options": {"x": 1}}, "options.x"),
        ({"backend": "anthropic"}, "api_key"),
        ({"backend": "mock", "options": {"script": [{"error": "flaky"}]}}, "options.script"),
    ],
)
def test_a_row_its_backend_cannot_serve_fails_composition(
    row: dict[str, Any], problem: str
) -> None:
    # Before: options were read at call time, so `hardline check` passed a row whose first call
    # would fail; and a keyless anthropic row failed its call as "the key was rejected".
    with pytest.raises(ConfigError, match=rf"models\.q\.{problem}"):
        build_runtime({"models": {"q": {**_ROW, **row}}})


def test_cli_check_fails_a_keyless_anthropic_row_as_config(
    cli_config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path / "hardline.yaml", {"models": {"h": {**_ROW, "backend": "anthropic"}}})
    assert main(["check", "--json"]) == 3
    error = _error_line(capsys.readouterr().err)
    assert error["kind"] == "config" and "models.h.api_key" in error["message"]
    assert main(["complete", "h", "hi", "--json"]) == 3  # not 6: no provider was asked


# --- tiers: where each was found is part of its name -----------------------------


def test_explicit_env_tier_must_be_a_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # A directory passed the exists() check and raised IsADirectoryError when read.
    monkeypatch.setenv("HARDLINE_CONFIG", str(tmp_path))
    with pytest.raises(ConfigError, match="HARDLINE_CONFIG.*not a file"):
        discover_sources(tmp_path)


def test_each_discovered_tier_names_how_it_was_found(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    explicit = _write(tmp_path / "x.yaml", {"models": {}})
    monkeypatch.setenv("HARDLINE_CONFIG", str(explicit))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    user, project, env = (source.describe() for source in discover_sources(tmp_path / "proj"))
    assert user == f"user {tmp_path / 'home' / '.hardline' / 'config.yaml'}"
    assert project == f"cwd {tmp_path / 'proj' / 'hardline.yaml'}"
    assert env == f"$HARDLINE_CONFIG {explicit}"


@pytest.mark.parametrize("content", [b"models: \xff\xfe", None])
def test_an_unreadable_tier_is_a_config_error(content: bytes | None, tmp_path: Path) -> None:
    # A non-UTF-8 file raised UnicodeDecodeError, a directory IsADirectoryError.
    path = tmp_path / "hardline.yaml"
    if content is None:
        path.mkdir()
    else:
        path.write_bytes(content)
    with pytest.raises(ConfigError, match="hardline.yaml"):
        YamlConfigSource(path).read()


# --- structured extraction -----------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"a": 1}', '{"a": 1}'),
        ('Here you go:\n```json\n{"a": "}"}\n```\nDone.', '{"a": "}"}'),
        ('prefix [{"a": 1}] suffix', '[{"a": 1}]'),
        ('{"a": {"b": [1, 2]}} trailing {', '{"a": {"b": [1, 2]}}'),
    ],
)
def test_extract_json(text: str, expected: str) -> None:
    assert extract_json(text) == expected


def test_extract_json_none() -> None:
    with pytest.raises(ValueError, match="no JSON"):
        extract_json("no structure here")


def test_extract_json_skips_bracketed_prose_that_is_not_json() -> None:
    # The first balanced pair was taken whether or not it parsed, so '{name}' won.
    assert extract_json('Use the {name} field: {"ok": true}') == '{"ok": true}'


def test_json_candidates_are_every_balanced_value_in_order() -> None:
    # '[1]' is JSON, so only the schema can tell it from the answer: the runtime tries each.
    assert json_candidates('Answer [1] below: {"ok": true}') == ["[1]", '{"ok": true}']
    assert json_candidates('{"a": {"b": 1}} then {x}') == ['{"a": {"b": 1}}']


# --- CLI -----------------------------------------------------------------------------


@pytest.fixture
def cli_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    cfg = _write(
        tmp_path / "hardline.yaml",
        {
            "default": "q",
            "models": {"q": {"backend": "mock", "model": "m", "family": "qwen", "local": True}},
        },
    )
    return cfg


def test_cli_models(cli_config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["models"]) == 0
    out = capsys.readouterr().out
    assert "q *" in out and "qwen" in out and "yes" in out


def test_cli_check(cli_config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check"]) == 0
    assert "1 model(s) valid" in capsys.readouterr().out


def test_cli_complete_json(cli_config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # HL-5: `complete --json` is the Completion in 0.3's shape, as the guide's "Output contract"
    # says: the reply, whether it is a whole answer, and hardline's record under its own type URL.
    assert main(["complete", "", "hello", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out) == set(Completion.model_fields) | {"answered"}
    assert (out["type_url"], out["record"]["type_url"]) == (
        "hardline.v2.completion",
        "hardline.v1.call",
    )
    assert (out["family"], out["provider"], out["answered"]) == ("qwen", "mock", True)
    assert Completion.model_validate(out).text == out["text"]  # it reads back as a Completion


def test_cli_error_exit_code(cli_config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # An unknown model name is input the caller must change: config, exit 3.
    assert main(["complete", "missing", "x"]) == 3
    assert "unknown model 'missing'" in capsys.readouterr().err


# --- CLI: exit codes, JSON errors, check ----------------
#
# Changed requirement: a failure is the workspace's shared envelope,
# {"schema": "hardline.v1.error", "error": {kind, message, fix, complete, problems, details}},
# with the agreed kinds: a transient failure is `transient` (exit 5) with its reason in
# `details`, a malformed request `config`, and `fix` is always a next step.

_ERROR_KEYS = ["kind", "message", "fix", "complete", "problems", "details"]


def _scripted_config(tmp_path: Path, reason: str) -> None:
    _write(
        tmp_path / "hardline.yaml",
        {
            "models": {
                "s": {
                    "backend": "mock",
                    "model": "m",
                    "family": "mocka",
                    "retries": 0,  # no backoff sleep: the first failure is final
                    "options": {"script": [{"error": reason}]},
                }
            }
        },
    )


def _error_line(err: str) -> dict[str, Any]:
    lines = err.strip().splitlines()
    assert len(lines) == 1, f"expected one JSON line on stderr, got: {err!r}"
    payload: dict[str, Any] = json.loads(lines[0])
    assert list(payload) == ["schema", "error"] and payload["schema"] == "hardline.v1.error"
    error: dict[str, Any] = payload["error"]
    assert list(error) == _ERROR_KEYS and error["message"] and error["fix"]
    return error


@pytest.mark.parametrize(
    ("reason", "code", "kind"),
    [
        ("rate_limit", 5, "transient"),
        ("timeout", 5, "transient"),
        ("unavailable", 5, "transient"),
        ("auth", 6, "auth"),
        ("bad_request", 3, "config"),
        ("unknown", 1, "unknown"),
    ],
)
def test_cli_backend_reason_sets_exit_code_and_json_error(
    reason: str,
    code: int,
    kind: str,
    cli_config: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _scripted_config(tmp_path, reason)
    assert main(["complete", "s", "x", "--json"]) == code
    out, err = capsys.readouterr()
    assert out == ""
    error = _error_line(err)
    assert error["kind"] == kind and error["details"]["reason"] == reason
    assert "retry_after" not in error["details"]


def test_cli_backend_error_without_json_is_prose_with_same_code(
    cli_config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _scripted_config(tmp_path, "auth")
    assert main(["complete", "s", "x"]) == 6
    # Changed requirement: the prose names the kind, as the envelope does.
    assert capsys.readouterr().err.startswith("hardline: error (auth): model 's' (mock): scripted")


def test_error_payload_carries_retry_after() -> None:
    payload, code = error_payload(BackendError("slow down", reason="rate_limit", retry_after=7.0))
    assert code == 5 and payload["error"]["kind"] == "transient"
    assert payload["error"]["details"] == {"reason": "rate_limit", "retry_after": 7.0}


def test_cli_unknown_model_json_error(cli_config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["complete", "missing", "x", "--json"]) == 3
    error = _error_line(capsys.readouterr().err)
    assert error["kind"] == "config" and "unknown model 'missing'" in error["message"]
    assert error["fix"] is not None and "hardline models" in error["fix"]


def test_cli_invalid_config_is_exit_3(
    cli_config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(tmp_path / "hardline.yaml", {"models": {"q": {"backend": "mock", "model": "m"}}})
    assert main(["models", "--json"]) == 3
    error = _error_line(capsys.readouterr().err)
    assert error["kind"] == "config" and "family" in error["message"]
    # Each registry problem is a record, with the tier it came from.
    (problem,) = error["problems"]
    assert (problem["path"], problem["kind"]) == ("models.q.family", "missing_key")
    assert problem["source"] == f"cwd {tmp_path / 'hardline.yaml'}"


def test_cli_lists_every_registry_problem_as_a_record(
    cli_config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(
        tmp_path / "hardline.yaml",
        {
            "default": "nope",
            "models": {
                "q": {"backend": "mock", "model": "m", "family": "x", "famly": "y"},
                "r": {"backend": "mock", "model": "m", "family": "x", "max_tokens": 0},
            },
        },
    )
    assert main(["check", "--json"]) == 3
    error = _error_line(capsys.readouterr().err)
    found = {(p["path"], p["kind"]) for p in error["problems"]}
    assert found == {("models.q.famly", "unknown_key"), ("models.r.max_tokens", "invalid_value")}
    bad = next(p for p in error["problems"] if p["path"] == "models.r.max_tokens")
    assert bad["got"] == 0


def _secret_config(tmp_path: Path) -> None:
    _write(
        tmp_path / "hardline.yaml",
        {
            "models": {
                "q": {"backend": "mock", "model": "m", "family": "qwen"},
                "g": {
                    "backend": "mock",
                    "model": "m",
                    "family": "gemini",
                    "api_key": "env:HL_TEST_MISSING_KEY",
                },
            }
        },
    )


def test_cli_check_fails_on_unset_env_secret(
    cli_config: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("HL_TEST_MISSING_KEY", raising=False)
    _secret_config(tmp_path)
    assert main(["check"]) == 3
    out, err = capsys.readouterr()
    assert "ok:" not in out
    assert "models.g.api_key" in err and "HL_TEST_MISSING_KEY is not set" in err


def test_cli_check_json_reports_per_row_and_never_the_value(
    cli_config: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("HL_TEST_MISSING_KEY", raising=False)
    _secret_config(tmp_path)
    assert main(["check", "--json"]) == 3
    out, err = capsys.readouterr()
    report = json.loads(out)
    # Changed requirement: the report also carries the registry's warnings.
    assert set(report) == {"ok", "tiers", "models", "warnings"} and report["ok"] is False
    rows = {row["name"]: row for row in report["models"]}
    assert rows["q"]["ok"] is True and rows["q"]["problem"] is None
    assert rows["g"]["ok"] is False and "HL_TEST_MISSING_KEY" in rows["g"]["problem"]
    assert _error_line(err)["kind"] == "config"

    monkeypatch.setenv("HL_TEST_MISSING_KEY", "sk-very-secret-value")
    assert main(["check", "--json"]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out)["ok"] is True and err == ""
    assert "sk-very-secret-value" not in out


def test_cli_check_json_ok(cli_config: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True
    assert set(report["tiers"][0]) == {"source", "present"}
    # `rungs` is new in 0.3 (HO5, G2): each row's effective values are in `models --json`, and
    # where each came from is shown here before any call, `default` for a field no tier set.
    row = report["models"][0]
    assert set(row) == {"name", "backend", "family", "ok", "problem", "worst_case", "rungs"}
    assert row["rungs"]["family"] == f"cwd {cli_config}"
    assert row["rungs"]["schema_retries"] == "default"


def test_cli_check_shows_each_rows_worst_case(
    cli_config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Owner ruling 2026-10-22: limits stay unset by default, and ``check`` shows what one call
    on each row can cost at worst, so the default's cost is seen rather than assumed."""
    row = {"backend": "mock", "model": "m", "family": "x"}
    _write(
        tmp_path / "hardline.yaml",
        {
            "models": {
                "a": {**row, "retries": 2, "fallbacks": ["b"]},
                "b": {**row, "retries": 0, "limits": {"seconds": 30}},
            }
        },
    )
    assert main(["check", "--json"]) == 0
    rows = {row["name"]: row for row in json.loads(capsys.readouterr().out)["models"]}
    assert rows["a"]["worst_case"] == {
        "complete_calls": 4,
        "extract_calls": 7,
        "seconds": None,
        "tokens": None,
    }
    assert rows["b"]["worst_case"]["seconds"] == 30
    assert main(["check"]) == 0
    out = capsys.readouterr().out
    assert "a: at most 4 backend calls a complete, 7 an extract; no limit in seconds" in out
    assert "b: at most 1 backend call a complete, 2 an extract; 30 s" in out


@pytest.mark.parametrize(
    "argv",
    [
        ["complete", "", "x", "--temperature", "-1"],
        ["complete", "", "x", "--temperature", "nan"],
        ["complete", "", "x", "--max-tokens", "0"],
        ["complete", "--json"],  # missing arguments
        ["nonsense", "--json"],
    ],
)
def test_cli_usage_errors_exit_2_with_the_envelope(
    argv: list[str], cli_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Changed requirement: a usage error is an exit code, not argparse's SystemExit,
    # and under --json it is the envelope too, as every other error is.
    assert main([*argv, "--json"] if "--json" not in argv else argv) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert _error_line(err)["kind"] == "usage"


def test_cli_temperature_zero_is_accepted(cli_config: Path) -> None:
    assert main(["complete", "", "x", "--temperature", "0"]) == 0


def test_cli_help_lists_every_exit_code(capsys: pytest.CaptureFixture[str]) -> None:
    from hardline.adapters._in.cli import EXIT_CODES

    assert main(["-h"]) == 0
    text = capsys.readouterr().out
    for kind, code in EXIT_CODES.items():
        assert f"{code}  {kind}:" in text, kind


def test_cli_skill(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--skill"]) == 0
    assert "name: hardline" in capsys.readouterr().out


def test_schema_instruction_leads_with_a_fill_in_template() -> None:
    from pydantic import BaseModel

    from hardline.domain.structured import schema_instruction

    class Verdict(BaseModel):
        supported: bool
        reason: str

    text = schema_instruction(Verdict.model_json_schema())
    assert '{"supported": <boolean>, "reason": <string>}' in text
    assert "do not repeat it" in text


@pytest.mark.parametrize(
    ("options", "note"),
    [
        ({"default": "half", "finish_reason": "length"}, "max_tokens"),
        ({"default": "", "refusal": "I won't."}, "refused"),
        ({"default": ""}, "empty"),
    ],
)
def test_cli_complete_says_when_the_reply_is_not_a_whole_answer(
    options: dict[str, Any],
    note: str,
    cli_config: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Printed alone, a truncated or refused reply reads as the model's answer.
    _write(
        tmp_path / "hardline.yaml",
        {"models": {"q": {"backend": "mock", "model": "m", "family": "x", "options": options}}},
    )
    assert main(["complete", "q", "hi"]) == 0
    out, err = capsys.readouterr()
    assert out == options["default"] + "\n"
    assert err.startswith("hardline: ") and note in err


def test_cli_complete_json_carries_why_the_reply_ended(
    cli_config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["complete", "", "hello", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["finish_reason"], out["native_finish_reason"], out["refusal"]) == (
        "stop",
        "stop",
        None,
    )


def test_cli_check_reports_a_fallback_that_shares_its_primarys_fate(
    cli_config: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # A warning travels inside the --json document, and on stderr without it; the row is
    # legal, so check still exits 0.
    local = {"backend": "openai-compat", "family": "x", "base_url": "http://127.0.0.1:8080/v1"}
    _write(
        tmp_path / "hardline.yaml",
        {
            "models": {
                "a": {**local, "model": "m", "fallbacks": ["b"]},
                "b": {**local, "model": "n"},
            }
        },
    )
    assert main(["check", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [(w["path"], w["kind"]) for w in report["warnings"]] == [
        ("models.a.fallbacks", "shared_fate")
    ]
    assert main(["check"]) == 0
    err = capsys.readouterr().err
    assert err.count("fallback 'b'") == 1  # said once, not again by the log
    assert "warning: models.a.fallbacks: fallback 'b'" in err


_MOCK_ROW = {"backend": "mock", "model": "m", "family": "qwen"}
_URL_ROW = {"backend": "openai-compat", "model": "m", "family": "qwen"}
_CALLS = (["check"], ["complete", "q", "hi"])
#: A config holding a secret hardline refuses, and the commands that refuse it. `models` lists
#: rows without composing a runtime, so it refuses only what no registry can hold.
_REFUSED: dict[str, tuple[Any, tuple[list[str], ...]]] = {
    "a literal key": ({**_MOCK_ROW, "api_key": "sk-literal-0123456789"}, (*_CALLS, ["models"])),
    "a key YAML reads as a number": ({**_MOCK_ROW, "api_key": 99123456789}, (*_CALLS, ["models"])),
    "options of the wrong shape": (
        {**_MOCK_ROW, "options": "sk-0123456789"},
        (*_CALLS, ["models"]),
    ),
    "a proxy of the wrong shape": ({**_MOCK_ROW, "proxy": 99123456789}, (*_CALLS, ["models"])),
    "a location with a password": ({**_URL_ROW, "base_url": "ftp://u:0123456789@h/v1"}, _CALLS),
    "a proxy with a password": ({**_URL_ROW, "proxy": "http://u:0123456789@h"}, _CALLS),
    # not YAML, so the parser's error is the one printed: beside the line, or of a token
    "a line that is not YAML": ("api_key: sk-0123456789: oops", (*_CALLS, ["models"])),
    "a key YAML reads as an alias": ("api_key: *sk-0123456789", (*_CALLS, ["models"])),
    "a key YAML reads as a tag": ("api_key: !sk-0123456789", (*_CALLS, ["models"])),
}


@pytest.mark.parametrize(
    ("row", "command"),
    [
        pytest.param(row, [*command, *flags], id=f"{name}, {' '.join([command[0], *flags])}")
        for name, (row, commands) in _REFUSED.items()
        for command in commands
        for flags in ([], ["--json"])
    ],
)
def test_a_refused_secret_is_never_printed(
    row: Any,
    command: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A value hardline refuses in a field that can hold a secret is in no output. Before: the
    error envelope's ``problems[].got`` carried a literal ``api_key``, a refused ``base_url``
    was quoted in its message, and a YAML syntax error quoted the line it was on."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    text = yaml.safe_dump({"models": {"q": row}}) if isinstance(row, dict) else f"models:\n  {row}"
    (tmp_path / "hardline.yaml").write_text(text)
    assert main(command) == 3
    out, err = capsys.readouterr()
    assert "models.q" in err or "line 2" in err  # the error still says where to look
    assert "0123456789" not in out and "99123456789" not in out
    assert "0123456789" not in err and "99123456789" not in err


_PASSWORD = "made-up-password"
#: Rows hardline accepts whose location holds a password; ``far`` falls back to a row on the
#: same server, so ``check`` warns with the location in the message.
_WITH_PASSWORD = {
    "q": {**_MOCK_ROW, "base_url": f"https://u:{_PASSWORD}@h.example/v1"},
    "far": {**_URL_ROW, "base_url": f"https://u:{_PASSWORD}@h.example/v1", "fallbacks": ["near"]},
    "near": {**_URL_ROW, "base_url": f"https://u:{_PASSWORD}@h.example/v1"},
}


@pytest.mark.parametrize(
    "command",
    [["models"], ["models", "--json"], ["check"], ["check", "--json"], ["complete", "q", "hi"]]
    + [["complete", "q", "hi", "--json"]],
    ids=" ".join,
)
def test_a_password_in_an_accepted_location_is_never_printed(
    command: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A row may hold ``user:password@`` in its ``base_url``; what hardline shows of the row
    has ``***@`` there. Before: ``models --json`` and the shared-fate warning showed it whole.
    The mock row's reply and record carry no location at all."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _write(tmp_path / "hardline.yaml", {"models": _WITH_PASSWORD})
    assert main(command) == 0
    out, err = capsys.readouterr()
    assert _PASSWORD not in out and _PASSWORD not in err
    if command[0] == "check" or command == ["models", "--json"]:
        assert "https://***@h.example/v1" in out + err  # the location is still shown


def test_a_password_in_a_proxy_is_never_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``check`` refuses a proxy with a password; ``models`` lists rows unchecked, and showed
    it whole."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    row = {**_URL_ROW, "proxy": f"http://u:{_PASSWORD}@proxy.example:3128"}
    _write(tmp_path / "hardline.yaml", {"models": {"q": row}})
    for flags in ([], ["--json"]):
        assert main(["models", *flags]) == 0
        out, err = capsys.readouterr()
        assert _PASSWORD not in out and _PASSWORD not in err
    assert json.loads(out)["models"][0]["proxy"] == "http://***@proxy.example:3128"
