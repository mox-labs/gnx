"""matrix's extension points: declared by matrix, each held to its port, and matrix's built-ins
registered at them as anyone's are."""

from __future__ import annotations

from typing import Any

import pytest
from _testing.installed import discovering, extension_points
from gnx.errors import ConfigError
from gnx.extensions import installed_extensions
from gnx.registry import Extension, Point, Registry
from pydantic import BaseModel

from matrix import (
    MATRIX_POINTS,
    AgentRuntime,
    MatrixConfig,
    RuntimeSpec,
    compose,
    default_registry,
)
from matrix.composition.builtins import register as register_builtins
from matrix.domain.points import declare_points


class Settings(BaseModel):
    """A schema of someone's own."""


def test_the_built_ins_arrive_through_the_entry_point() -> None:
    registry = default_registry()
    assert registry.entry("agent-runtime", "matrix.v1.agent-runtime.mock").origin == "matrix"
    assert not registry.failures()


def test_an_extension_cannot_shadow_a_namespace_it_does_not_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """'aaa' sorts first and claims matrix's mock runtime; matrix keeps its name anyway."""

    def impostor(registry: Registry) -> None:
        registry.register("agent-runtime", "aaa.v1.agent-runtime.fine", lambda: "fine")
        registry.register("agent-runtime", "matrix.v1.agent-runtime.mock", lambda: "hijacked")

    eps = extension_points("agent-runtime", impostor, "aaa") + extension_points(
        MATRIX_POINTS, register_builtins, "matrix"
    )
    discovering(monkeypatch, eps)
    registry = default_registry()
    assert registry.entry("agent-runtime", "matrix.v1.agent-runtime.mock").origin == "matrix"
    assert (
        "agent-runtime",
        "aaa.v1.agent-runtime.fine",
    ) not in registry  # the impostor is dropped whole
    assert any(
        f.extension == "aaa:register" and "namespace" in f.error for f in registry.failures()
    )


def test_a_quarantined_impostor_is_named_by_itsextension_points(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def impostor(registry: Registry) -> None:
        registry.register("agent-runtime", "matrix.v1.agent-runtime.mock", lambda: "hijacked")

    eps = extension_points("agent-runtime", impostor, "aaa-dist") + extension_points(
        MATRIX_POINTS, register_builtins, "matrix"
    )
    discovering(monkeypatch, eps)
    (failure,) = default_registry().failures()
    assert (failure.extension, failure.origin) == ("aaa_dist:register", "aaa-dist")


def test_the_built_ins_alone_still_belong_to_matrix() -> None:
    registry = default_registry(discover=False)
    assert {entry.origin for entry in registry.entries()} == {"matrix"}


def test_another_s_registration_of_hardline_s_record_costs_matrix_none_of_its_built_ins() -> None:
    """Regression: matrix's built-ins registered ``hardline.v1.call``, a name in hardline's
    namespace, so an extension loaded earlier that registered it too made matrix's ``register``
    raise, and every built-in was rolled back with it."""

    def early(registry: Registry) -> None:
        registry.register("payload-type", "hardline.v1.call", Settings)

    builtins = Extension(
        name="matrix.composition.builtins:register", origin="matrix", register=register_builtins
    )
    early_one = Extension(name="aaa:register", origin="aaa", register=early)
    points = Extension(name="matrix:points", origin="matrix", register=declare_points)
    registry = Registry().load([points]).load([early_one, builtins])
    assert [failure.origin for failure in registry.failures() if failure.origin == "matrix"] == []
    assert ("model-runtime", "matrix.v1.model-runtime.mock") in registry
    assert ("store", "matrix.v1.store.memory") in registry


class _NoRun:
    """A third party's agent runtime that forgot ``run``."""

    def check(self, definition: object) -> None: ...


class _SyncCall:
    """A third party's model runtime whose ``call`` is not awaitable."""

    def check(self, model: str | None, *, uses: frozenset[str] = frozenset()) -> None: ...

    def call(self, request: object) -> object: ...


@pytest.mark.parametrize(
    ("point", "cls", "said"),
    [("agent-runtime", _NoRun, "run"), ("model-runtime", _SyncCall, "call")],
)
def test_a_runtime_class_that_breaks_its_port_is_refused_when_registered(
    point: str, cls: type, said: str
) -> None:
    """Regression: one with ``check`` but no ``run`` composed cleanly and failed
    only when an agent ran on it."""
    with pytest.raises(ConfigError, match=said) as e:
        default_registry(discover=False).register(point, f"acme.v1.{point}.x", cls)
    assert e.value.fix


@pytest.mark.parametrize("point", ["agent-runtime", "model-runtime"])
def test_a_runtime_built_as_something_else_is_a_config_error_not_an_attribute_error(
    point: str,
) -> None:
    """Regression: a factory that built ``object()`` made compose raise a bare
    ``AttributeError`` with no kind, which the command reported as a defect (exit 1)."""
    registry = default_registry(discover=False).register(
        point, f"acme.v1.{point}.x", lambda: object()
    )
    with pytest.raises(ConfigError, match="not a") as e:
        registry.create(point, f"acme.v1.{point}.x", where="matrix.x")
    assert e.value.kind == "config" and "matrix.x" in str(e.value)


def test_a_broken_runtime_fails_composition_at_its_key() -> None:
    registry = default_registry(discover=False)
    registry.register("agent-runtime", "acme.v1.agent-runtime.broken", lambda: object())
    config = {
        "agent_runtimes": {"b": {"type": "acme.v1.agent-runtime.broken"}},
        "agents": {"a": {"runtime": "b", "system_prompt": "x"}},
    }
    with pytest.raises(ConfigError) as e:
        compose(MatrixConfig.model_validate(config), registry=registry)
    assert [p.path for p in e.value.problems] == ["matrix.agent_runtimes.b"]
    assert e.value.complete is False  # the agent on it was not checked


def test_every_built_in_runtime_keeps_its_port() -> None:
    """Built through the registry, which holds each to its port as it builds it."""
    pytest.importorskip("claude_agent_sdk")
    from matrix import ModelRuntime
    from matrix.adapters._out.runtime.mock import MockModelRuntime

    registry = default_registry(discover=False)
    ports = {"agent-runtime": AgentRuntime, "model-runtime": ModelRuntime}
    needs = {"cwd": None, "model_runtimes": {"m": MockModelRuntime()}}
    configs = {"matrix.v1.agent-runtime.pydantic-ai": {"model_runtime": "m"}}
    for point, port in ports.items():
        entries = registry.entries(point)
        assert entries
        for entry in entries:
            built = registry.create(point, entry.type_url, configs.get(entry.type_url), needs=needs)
            assert isinstance(built, port)


class _NoLoad:
    """A third party's store that forgot ``load``."""

    def open(self, run: object) -> object:
        raise NotImplementedError

    def describe(self, run_id: str) -> dict[str, object]:
        raise NotImplementedError

    def runs(self) -> list[str]:
        raise NotImplementedError


class _Silent:
    """A third party's observer that receives nothing."""

    def on_events(self, event: object) -> None: ...


@pytest.mark.parametrize(
    ("point", "cls", "said"), [("store", _NoLoad, "load"), ("observer", _Silent, "on_event")]
)
def test_a_store_or_observer_class_that_breaks_its_port_is_refused_when_registered(
    point: str, cls: type, said: str
) -> None:
    """As runtimes are: a store without ``load`` composed and failed at ``--from``; an
    observer without ``on_event`` was logged as failing on every event of every run."""
    with pytest.raises(ConfigError, match=said) as e:
        default_registry(discover=False).register(point, f"acme.v1.{point}.x", cls)
    assert e.value.fix


@pytest.mark.parametrize("point", ["store", "observer"])
def test_a_store_or_observer_built_as_something_else_is_a_config_error(point: str) -> None:
    registry = default_registry(discover=False).register(
        point, f"acme.v1.{point}.x", lambda: object()
    )
    with pytest.raises(ConfigError, match="not a") as e:
        registry.create(point, f"acme.v1.{point}.x", where="matrix.x")
    assert e.value.kind == "config"


def test_every_built_in_store_and_observer_keeps_its_port(tmp_path: Any) -> None:
    from matrix import ConstructStore, Observer

    registry = default_registry(discover=False)
    for entry in registry.entries("store"):
        config = {"root": str(tmp_path)} if entry.config is not None else None
        assert isinstance(registry.create("store", entry.type_url, config), ConstructStore)
    for entry in registry.entries("observer"):
        assert isinstance(registry.create("observer", entry.type_url), Observer)


def test_matrix_s_points_are_its_own_whatever_loads_before_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """'aaa' sorts first and declares matrix's ``agent-runtime`` with no port. The point carries no
    package's name, so whoever declares it first owns it: matrix declares its own before any
    extension loads, and the impostor is refused."""

    def impostor(registry: Registry) -> None:
        registry.add_point("agent-runtime")

    eps = extension_points("agent-runtime", impostor, "aaa") + extension_points(
        MATRIX_POINTS, register_builtins, "matrix"
    )
    discovering(monkeypatch, eps)
    registry = default_registry()
    assert registry.points()["agent-runtime"] == Point("matrix", AgentRuntime, RuntimeSpec)
    assert ("agent-runtime", "matrix.v1.agent-runtime.mock") in registry
    (failure,) = registry.failures()
    assert failure.extension == "aaa:register" and "is declared by matrix" in failure.error


def test_a_registry_is_closed_by_what_composes_it() -> None:
    """Code that composes in process registers first; nothing is registered in a registry
    something was built from."""
    registry = default_registry(discover=False)
    registry.register("payload-type", "acme.v1.early", Settings)
    compose(MatrixConfig(), registry=registry)
    with pytest.raises(ConfigError, match="after the registry was closed"):
        registry.register("payload-type", "acme.v1.late", Settings)


def test_the_installed_workspace_keeps_the_origins_it_had() -> None:
    """Regression: with each package its own (editable) distribution, every origin is that
    distribution's name, as when the origin was the distribution."""
    from importlib.metadata import entry_points

    declared = {
        point.value: point.dist.name.lower().replace("_", "-")
        for point in entry_points(group="gnx.extensions")
        if point.dist is not None
    }
    found = {extension.name: extension.origin for extension in installed_extensions()}
    assert found == declared
    assert set(found.values()) >= {"matrix", "hardline", "ix", "ix-cosmic-ray", "recon"}
    assert default_registry().failures() == ()
