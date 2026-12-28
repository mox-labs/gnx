"""Telemetry on the standard variables: a library uses the API, an application installs the
SDK, and export asked for without what does it is a warning, never silence."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest
from gnx.errors import ConfigError

import matrix
from matrix import MatrixConfig, ObserverConfig, compose, configure_telemetry
from matrix.adapters._in.cli import main
from matrix.composition import telemetry

pytest.importorskip("opentelemetry.sdk")

_OTEL = (
    "OTEL_SDK_DISABLED",
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
    "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT",
    "OTEL_TRACES_EXPORTER",
    "OTEL_METRICS_EXPORTER",
    "OTEL_EXPORTER_OTLP_PROTOCOL",
    "OTEL_EXPORTER_OTLP_TRACES_PROTOCOL",
    "OTEL_EXPORTER_OTLP_METRICS_PROTOCOL",
)


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """No OTEL_* from the shell, and a record of every global provider installed."""
    from opentelemetry import metrics, trace

    for variable in _OTEL:
        monkeypatch.delenv(variable, raising=False)
    installed: list[str] = []
    monkeypatch.setattr(trace, "set_tracer_provider", lambda p: installed.append("traces"))
    monkeypatch.setattr(metrics, "set_meter_provider", lambda p: installed.append("metrics"))
    return installed


@pytest.mark.parametrize(
    ("environment", "asks"),
    [
        ({}, None),
        ({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector:4318"}, "OTEL_EXPORTER_OTLP_ENDPOINT"),
        ({"OTEL_TRACES_EXPORTER": "console"}, "OTEL_TRACES_EXPORTER"),
        ({"OTEL_TRACES_EXPORTER": "none", "OTEL_METRICS_EXPORTER": "none"}, None),
        ({"OTEL_TRACES_EXPORTER": "console", "OTEL_SDK_DISABLED": "true"}, None),
    ],
)
def test_the_standard_variables_say_whether_to_export(
    environment: dict[str, str], asks: str | None
) -> None:
    assert telemetry.requested(environment) == asks


def test_the_library_installs_no_provider_whatever_the_variables_say(
    monkeypatch: pytest.MonkeyPatch, clean: list[str]
) -> None:
    from matrix.adapters._out.observers.otel import OtelObserver

    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "console")
    container = compose(MatrixConfig())
    assert any(isinstance(o, OtelObserver) for o in container.observers)  # the API, attached
    assert clean == []  # and no SDK installed: that is the application's to do


def test_with_nothing_asked_no_otel_observer_is_attached() -> None:
    from matrix.adapters._out.observers.otel import OtelObserver

    assert not any(isinstance(o, OtelObserver) for o in compose(MatrixConfig()).observers)


def test_an_application_installs_the_sdk_from_the_variables(
    monkeypatch: pytest.MonkeyPatch, clean: list[str]
) -> None:
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "console")
    monkeypatch.setenv("OTEL_METRICS_EXPORTER", "none")
    installed = configure_telemetry()
    try:
        assert installed.enabled and installed.exporters == ("traces:console",)
        assert clean == ["traces"]
    finally:
        installed.shutdown()


def test_console_export_never_writes_on_the_task_whose_span_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: console spans were written by a SimpleSpanProcessor, so ending one wrote
    to stderr on the task that ended it: the otel observer's ``around`` could block the work
    it wraps on a full pipe. Every exporter is batched, written from its own thread."""
    from opentelemetry import trace
    from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SpanExportResult

    providers: list[Any] = []
    monkeypatch.setattr(trace, "set_tracer_provider", providers.append)
    writers: list[threading.Thread] = []

    def export(self: Any, spans: Any) -> SpanExportResult:
        writers.append(threading.current_thread())
        return SpanExportResult.SUCCESS

    monkeypatch.setattr(ConsoleSpanExporter, "export", export)
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "console")
    monkeypatch.setenv("OTEL_METRICS_EXPORTER", "none")
    installed = configure_telemetry()
    try:
        (provider,) = providers
        with provider.get_tracer("test").start_as_current_span("work"):
            pass
        assert writers == []  # ending the span wrote nothing on this thread
    finally:
        installed.shutdown()  # flushes, from the processor's thread
    assert writers and threading.current_thread() not in writers


def test_disabled_means_nothing_even_when_asked(
    monkeypatch: pytest.MonkeyPatch, clean: list[str]
) -> None:
    monkeypatch.setenv("OTEL_SDK_DISABLED", "true")
    assert not configure_telemetry(console=True).enabled and clean == []


def test_export_asked_for_in_an_install_without_the_sdk_is_a_warning_naming_the_repair(
    monkeypatch: pytest.MonkeyPatch, clean: list[str]
) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318")
    monkeypatch.setattr(telemetry, "_installed", lambda module=telemetry._SDK: False)
    (warning,) = telemetry.warnings()
    assert (warning.path, warning.kind) == ("OTEL_EXPORTER_OTLP_ENDPOINT", "dependency_missing")
    assert 'uv add "matrix @ git+' in warning.fix and "pip" not in warning.fix
    installed = configure_telemetry()
    assert not installed.enabled and installed.warnings == (warning,) and clean == []
    assert compose(MatrixConfig()).warnings == (warning,)


def test_what_matrix_does_not_install_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "zipkin")
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_PROTOCOL", "http/json")
    monkeypatch.setattr(telemetry, "_installed", lambda module=telemetry._SDK: True)
    found = {(w.path, w.kind, w.got) for w in telemetry.warnings()}
    assert found == {
        ("OTEL_TRACES_EXPORTER", "invalid_value", "zipkin"),
        ("OTEL_EXPORTER_OTLP_PROTOCOL", "invalid_value", "http/json"),
    }


@pytest.mark.parametrize(
    ("variable", "refused"),
    [
        ("OTEL_EXPORTER_OTLP_PROTOCOL", ["traces", "metrics"]),
        ("OTEL_EXPORTER_OTLP_TRACES_PROTOCOL", ["traces"]),
        ("OTEL_EXPORTER_OTLP_METRICS_PROTOCOL", ["metrics"]),
    ],
)
def test_grpc_is_refused_and_says_what_to_set(
    monkeypatch: pytest.MonkeyPatch, clean: list[str], variable: str, refused: list[str]
) -> None:
    """Owner ruling 2026-10-22: matrix exports OTLP over http/protobuf only. A signal asked
    for over gRPC is not exported, rather than sent as http/protobuf to an endpoint that
    speaks gRPC; the warning names the variable and what to set instead. The other signal
    exports."""
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:4318")
    monkeypatch.setenv(variable, "grpc")
    installed = configure_telemetry()
    installed.shutdown()
    [warning] = installed.warnings
    assert (warning.path, warning.kind, warning.got) == (variable, "invalid_value", "grpc")
    assert warning.allowed == ("http/protobuf",)
    assert "http/protobuf only" in warning.message
    assert warning.fix is not None and f"{variable}=http/protobuf" in warning.fix
    assert clean == [s for s in ("traces", "metrics") if s not in refused]
    assert telemetry.warnings() == installed.warnings  # what every document carries


def test_otlp_is_http_protobuf_whatever_else_the_variable_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A protocol matrix does not speak, other than gRPC, is a warning and OTLP/HTTP."""
    import sys
    import types

    made: list[str] = []
    module = "opentelemetry.exporter.otlp.proto.http.trace_exporter"
    fake = types.ModuleType(module)

    def exporter(endpoint: str | None = None) -> object:
        made.append("http")
        return object()

    fake.OTLPSpanExporter = exporter  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, module, fake)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_PROTOCOL", "http/json")
    telemetry._otlp("traces", None)
    assert made == ["http"]


def test_matrix_depends_on_no_grpc_exporter() -> None:
    from importlib.metadata import requires

    exporters = [r for r in requires("matrix") or [] if r.startswith("opentelemetry-exporter")]
    assert [r.split(">")[0] for r in exporters] == ["opentelemetry-exporter-otlp-proto-http"]


def test_matrix_run_installs_the_sdk_and_keeps_stdout_for_its_document(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clean: list[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("MATRIX_CONFIG", raising=False)
    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "console")
    monkeypatch.setenv("OTEL_METRICS_EXPORTER", "none")
    (tmp_path / "matrix.yaml").write_text("matrix: {}\n")
    assert main(["run", "--json"]) == 0
    document: dict[str, Any] = json.loads(capsys.readouterr().out)  # stdout is only the run
    assert document["status"] == "completed" and clean == ["traces"]


def test_matrix_run_says_when_export_cannot_happen(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("MATRIX_CONFIG", raising=False)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://collector:4318")
    monkeypatch.setattr(telemetry, "_installed", lambda module=telemetry._SDK: False)
    (tmp_path / "matrix.yaml").write_text("matrix: {}\n")
    assert main(["run", "--json"]) == 0
    (warning,) = json.loads(capsys.readouterr().out)["warnings"]
    assert warning["kind"] == "dependency_missing"
    assert matrix.EXIT_CODES["ok"] == 0


def test_an_otel_observer_exports_content_only_when_its_config_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from matrix.adapters._out.observers.otel import OtelObserver

    def otel(config: MatrixConfig) -> OtelObserver:
        (observer,) = [o for o in compose(config).observers if isinstance(o, OtelObserver)]
        return observer

    monkeypatch.setenv("OTEL_TRACES_EXPORTER", "console")
    assert otel(MatrixConfig()).capture_content is False  # attached by the variables alone
    assert otel(MatrixConfig(observers=("otel",))).capture_content is False
    asked = MatrixConfig(
        observers=(ObserverConfig.model_validate({"type": "otel", "capture_content": True}),)
    )
    assert otel(asked).capture_content is True
    with pytest.raises(ConfigError, match="capture_contents"):
        compose(
            MatrixConfig(
                observers=(
                    ObserverConfig.model_validate({"type": "otel", "capture_contents": True}),
                )
            )
        )
