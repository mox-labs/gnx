"""compose(): config in, runtimes + definitions + bound agents out. Errors name key paths."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from importlib.metadata import version
from typing import TYPE_CHECKING

import pytest
from _testing.installed import Dist, installed_as
from gnx.errors import ConfigError, NotFoundError

import matrix
from matrix import (
    AgentDefinition,
    BoundAgent,
    MatrixConfig,
    compose,
    default_registry,
)
from matrix.adapters._out.runtime.mock import MockAgentRuntime

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from gnx.registry import Registry


def _agents_dir(tmp_path: Path) -> Path:
    d = tmp_path / "agents"
    d.mkdir()
    (d / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: Reviews diffs.\ntools: Read, Grep\n"
        "model: sonnet\ncolor: blue\n---\nYou review carefully.\n"
    )
    return d


def _config(**kw: object) -> MatrixConfig:
    return MatrixConfig.model_validate(kw)


async def test_definition_bound_to_runtime_runs(tmp_path: Path) -> None:
    _agents_dir(tmp_path)
    container = compose(
        _config(
            definitions=["agents"],
            agent_runtimes={"offline": {"type": "mock", "default": "ok"}},
            agents={"reviewer": {"runtime": "offline"}},
        ),
        base_dir=tmp_path,
    )
    agent = container.agent("reviewer")
    assert isinstance(agent, BoundAgent)
    assert agent.definition.system_prompt == "You review carefully."
    assert agent.definition.tools == ("Read", "Grep")
    assert agent.definition.metadata == {"color": "blue"}
    response = await agent.run("look at this")
    assert (response.content, response.family, response.model) == ("ok", "mock", "sonnet")


async def test_one_definition_on_two_runtimes_with_overrides(tmp_path: Path) -> None:
    _agents_dir(tmp_path)
    container = compose(
        _config(
            definitions=["agents"],
            agent_runtimes={"a": {"type": "mock"}, "b": {"type": "mock", "family": "qwen"}},
            agents={
                "reviewer": {"runtime": "a"},
                "reviewer-local": {
                    "runtime": "b",
                    "definition": "reviewer",
                    "model": "q",
                    "tools": [],
                },
            },
        ),
        base_dir=tmp_path,
    )
    local = container.agent("reviewer-local")
    assert local.definition.name == "reviewer-local"
    assert (local.definition.model, local.definition.tools) == ("q", ())
    assert local.definition.system_prompt == "You review carefully."  # inherited
    assert (await local.run("x")).family == "qwen"
    assert container.agent("reviewer").definition.tools == ("Read", "Grep")  # base untouched


def test_inline_agent_needs_no_file() -> None:
    container = compose(
        _config(
            agent_runtimes={"m": {"type": "mock"}},
            agents={"greeter": {"runtime": "m", "system_prompt": "Hi."}},
        )
    )
    assert container.agent("greeter").definition.system_prompt == "Hi."


def test_unknown_runtime_type_lists_registered() -> None:
    with pytest.raises(ConfigError) as e:
        compose(
            _config(agent_runtimes={"x": {"type": "strands"}}),
            registry=default_registry(discover=False),
        )
    (found,) = e.value.problems
    assert (found.path, found.kind, found.got) == (
        "matrix.agent_runtimes.x.type",
        "name_unknown",
        "strands",
    )
    assert set(found.allowed) == {"claude-sdk", "mock", "pydantic-ai"}  # agent runtimes only


@pytest.mark.parametrize("named", ["claude-sdk", "matrix-hardline.v1.model-runtime"])
def test_unknown_model_runtime_type_lists_the_registered_model_runtimes(named: str) -> None:
    """A model runtime's type nothing registered is refused when composed, with the ones that
    are: an agent runtime's name, and the id the hardline runtime had as a distribution of its
    own (matrix 0.10), which is no alias of ``hardline``."""
    with pytest.raises(ConfigError) as e:
        compose(
            _config(model_runtimes={"x": {"type": named}}),
            registry=default_registry(discover=False),
        )
    (found,) = e.value.problems
    assert (found.path, found.kind, found.got) == (
        "matrix.model_runtimes.x.type",
        "name_unknown",
        named,
    )
    assert set(found.allowed) == {"hardline", "mock"}
    assert "pip install" not in (found.fix or "")


def test_runtime_option_typo_names_runtime_and_key() -> None:
    with pytest.raises(ConfigError) as e:
        compose(_config(agent_runtimes={"m": {"type": "mock", "defualt": "x"}}), source="ix.matrix")
    assert [(p.path, p.kind) for p in e.value.problems] == [
        ("ix.matrix.agent_runtimes.m.defualt", "unknown_key")
    ]


def test_agent_naming_an_unconfigured_runtime() -> None:
    with pytest.raises(ConfigError) as e:
        compose(
            _config(
                agent_runtimes={"m": {"type": "mock"}},
                agents={"a": {"runtime": "sdk", "system_prompt": "x"}},
            )
        )
    (found,) = e.value.problems
    assert (found.path, found.kind, found.got, found.allowed) == (
        "matrix.agents.a.runtime",
        "name_unknown",
        "sdk",
        ("m",),
    )


def test_agent_with_no_definition_and_no_inline_prompt() -> None:
    with pytest.raises(ConfigError, match=r"no definition named 'ghost'") as e:
        compose(_config(agent_runtimes={"m": {"type": "mock"}}, agents={"ghost": {"runtime": "m"}}))
    assert [p.path for p in e.value.problems] == ["matrix.agents.ghost.definition"]


def test_every_composition_problem_is_reported_at_once() -> None:
    """Regression (S14): a bad runtime type hid the agent naming a runtime that is not there."""
    with pytest.raises(ConfigError) as e:
        compose(
            _config(
                agent_runtimes={"m": {"type": "nope"}},
                agents={"a": {"runtime": "zz", "system_prompt": "x"}},
            )
        )
    assert [p.path for p in e.value.problems] == [
        "matrix.agent_runtimes.m.type",
        "matrix.agents.a.runtime",
    ]
    assert e.value.complete


def test_an_agent_whose_runtime_could_not_be_built_is_reported_as_unchecked() -> None:
    with pytest.raises(ConfigError) as e:
        compose(
            _config(
                agent_runtimes={"m": {"type": "nope"}},
                agents={"a": {"runtime": "m", "system_prompt": "x"}},
            )
        )
    assert [p.path for p in e.value.problems] == ["matrix.agent_runtimes.m.type"]
    assert e.value.complete is False  # the runtime's check of the agent was never made


def test_named_definition_that_was_not_loaded_is_an_error_even_with_inline_prompt() -> None:
    with pytest.raises(ConfigError, match="no definition named 'reviewer'"):
        compose(
            _config(
                agent_runtimes={"m": {"type": "mock"}},
                agents={"a": {"runtime": "m", "definition": "reviewer", "system_prompt": "x"}},
            )
        )


def test_missing_definitions_directory(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="no folder or file") as e:
        compose(_config(definitions=["nope"]), base_dir=tmp_path)
    assert [p.path for p in e.value.problems] == ["matrix.definitions"]


def test_duplicate_definition_across_sources(tmp_path: Path) -> None:
    _agents_dir(tmp_path)
    other = tmp_path / "more"
    other.mkdir()
    (other / "reviewer.md").write_text("again")
    with pytest.raises(ConfigError) as e:
        compose(_config(definitions=["agents", "more"]), base_dir=tmp_path)
    (found,) = e.value.problems
    assert (found.kind, found.got, found.source) == (
        "name_taken",
        "reviewer",
        str(other / "reviewer.md"),
    )
    assert str(tmp_path / "agents" / "reviewer.md") in found.message


def test_a_definition_in_two_tiers_is_one_problem_at_the_key_that_read_both(
    tmp_path: Path,
) -> None:
    """Regression: a second config's definitions accumulated onto the first's, and the clash
    came back at the path ``name`` with no fix, followed by a misleading "no definition named
    'claimer' was loaded" for the agent that used it."""
    from matrix import load_config

    for tier in ("first", "second"):
        (tmp_path / tier / "agents").mkdir(parents=True)
        (tmp_path / tier / "agents" / "reviewer.md").write_text("---\nname: reviewer\n---\nHi.\n")
        (tmp_path / tier / "matrix.yaml").write_text(
            "matrix:\n  definitions: [agents]\n  agent_runtimes: {m: {type: mock}}\n"
            "  agents: {reviewer: {runtime: m}}\n"
        )
    loaded = load_config(sources=[tmp_path / "first/matrix.yaml", tmp_path / "second/matrix.yaml"])
    with pytest.raises(ConfigError) as e:
        compose(loaded)
    (found,) = e.value.problems
    assert (found.path, found.kind, found.got) == ("matrix.definitions", "name_taken", "reviewer")
    assert "read together" in found.message and "--only" in found.fix
    assert e.value.complete is False  # the agent that uses it was not checked


# --- the reuse fingerprint covers every need a component is handed ------------------------


def _agent_step_print(runtime: object, **context: object) -> str:
    container = compose(
        _config(
            agent_runtimes={"m": runtime},
            agents={"a": {"runtime": "m", "system_prompt": "x"}},
            components=[{"name": "s", "type": "matrix.v1.agent-step", "config": {"agent": "a"}}],
            inputs=["matrix.v1.task"],
        ),
        registry=default_registry(discover=False),
        context=context or None,
    )
    return container.wire().fingerprints["s"]


class _Resolving:
    """A model runtime that settles, when it is built, what decides how it answers: here
    whatever ``SETTLED`` holds then, as a registry read from a file would be."""

    SETTLED: dict[str, object] = {}

    def __init__(self) -> None:
        self._resolved = dict(self.SETTLED)

    @property
    def resolved(self) -> dict[str, object]:
        return self._resolved

    def check(self, model: str | None, *, uses: frozenset[str] = frozenset()) -> None:
        pass

    async def call(self, request: object) -> object:
        raise AssertionError("never called")


def test_a_model_step_s_fingerprint_follows_what_its_model_runtime_resolved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A model runtime that settles more than its config when it is built (a model registry
    it reads from its own tiers) says so (``SupportsResolved``), and that decides the
    fingerprint of a step that calls it, so a run from a record does not reuse a call made
    on another model."""
    registry = default_registry(discover=False)
    registry.register("model-runtime", "acme.v1.model-runtime.resolving", _Resolving)

    def printed() -> str:
        return (
            compose(
                _config(
                    model_runtimes={"m": {"type": "acme.v1.model-runtime.resolving"}},
                    components=[
                        {"name": "s", "type": "matrix.v1.model-step", "config": {"runtime": "m"}}
                    ],
                    inputs=["matrix.v1.prompt"],
                ),
                registry=registry,
            )
            .wire()
            .fingerprints["s"]
        )

    monkeypatch.setattr(_Resolving, "SETTLED", {"x": "m1"})
    one = printed()
    assert printed() == one
    monkeypatch.setattr(_Resolving, "SETTLED", {"x": "m2"})
    assert printed() != one


def test_an_agent_step_s_fingerprint_follows_the_working_directory_it_is_handed() -> None:
    sdk = {"type": "claude-sdk"}
    assert _agent_step_print(sdk, cwd="/srv/a") != _agent_step_print(sdk, cwd="/srv/b")


def test_a_component_handed_the_agents_is_fingerprinted_by_them() -> None:
    class UsesAgents:
        requires = ("acme.v1.in",)
        provides = ("acme.v1.out",)

        def __init__(self, *, agents: object) -> None:
            self.agents = agents

        async def run(self, inputs: object, ctx: object) -> None:
            return None

    def fingerprint(prompt: str) -> str:
        registry = default_registry(discover=False)
        registry.register("component", "acme.v1.uses", UsesAgents, needs={"agents"})
        container = compose(
            _config(
                agent_runtimes={"m": {"type": "mock"}},
                agents={"a": {"runtime": "m", "system_prompt": prompt}},
                components=[{"name": "u", "type": "acme.v1.uses"}],
                inputs=["acme.v1.in"],
            ),
            registry=registry,
        )
        return container.wire().fingerprints["u"]

    assert fingerprint("judge strictly") != fingerprint("judge kindly")


class _Kitted:
    requires = ("acme.v1.in",)
    provides = ("acme.v1.out",)

    def __init__(self, **needs: object) -> None:
        self.needs = needs

    async def run(self, inputs: object, ctx: object) -> None:
        return None


def _kitted(**context: object) -> object:
    registry = default_registry(discover=False)
    registry.register("component", "acme.v1.kitted", _Kitted, needs={"acme_kit", "cwd", "name"})
    container = compose(
        _config(components=[{"name": "k", "type": "acme.v1.kitted"}], inputs=["acme.v1.in"]),
        registry=registry,
        context=context,
    )
    return container.wire().components["k"]


def test_a_host_hands_over_needs_of_its_own_and_the_working_directory() -> None:
    built = _kitted(acme_kit="the kit", cwd="/srv")
    assert isinstance(built, _Kitted)
    assert built.needs == {"acme_kit": "the kit", "cwd": "/srv", "name": "k"}


def test_a_need_the_host_does_not_hand_over_is_refused_naming_it() -> None:
    with pytest.raises(ConfigError) as raised:
        _kitted()
    (found,) = raised.value.problems
    assert found.path == "matrix.components.k.config"
    assert "acme_kit" in found.message
    assert "hands over acme_kit, with compose(context=...)" in str(found.fix)


@pytest.mark.parametrize("taken", ["agents", "model_runtimes", "schemas"])
def test_a_host_cannot_hand_over_a_need_composition_supplies(taken: str) -> None:
    with pytest.raises(ConfigError, match=f"context names {taken}") as raised:
        compose(_config(), registry=default_registry(discover=False), context={taken: {}})
    assert raised.value.details["allowed"] == ["cwd"]


def test_extension_runtime_registers_by_entry_point(monkeypatch: pytest.MonkeyPatch) -> None:
    """A third party's runtime arrives the way matrix's own do, under its own namespace."""

    installed = Dist("acme-strands", ["acme_strands/__init__.py"])

    class _EP:
        name, value, module = "acme_strands.agent-runtime", "acme_strands:register", "acme_strands"
        dist = installed

        @staticmethod
        def load():  # type: ignore[no-untyped-def]
            def register(registry: Registry) -> None:
                registry.register(
                    "agent-runtime", "acme.v1.agent-runtime.strands", lambda: MockAgentRuntime()
                )

            return register

    monkeypatch.setattr(
        "gnx.extensions.entry_points",
        lambda group: [_EP()] if group == "gnx.extensions" else [],
    )
    installed_as(monkeypatch, [installed])
    container = compose(_config(agent_runtimes={"s": {"type": "acme.v1.agent-runtime.strands"}}))
    assert isinstance(container.agent_runtime("s"), MockAgentRuntime)
    entry = container.registry.entry("agent-runtime", "acme.v1.agent-runtime.strands")
    assert entry.origin == "acme-strands"


def test_bind_puts_a_held_definition_on_a_configured_runtime_with_the_observers(
    tmp_path: Path,
) -> None:
    """Container.bind is public and nothing inside matrix calls it: held here to what the
    API reference says it does."""
    events = tmp_path / "events.jsonl"
    container = compose(
        _config(
            agent_runtimes={"offline": {"type": "mock", "default": "ok"}},
            observers=[{"type": "jsonl", "path": str(events)}],
        )
    )
    agent = container.bind(AgentDefinition(name="held", system_prompt="p"), "offline")
    assert agent.runtime is container.agent_runtime("offline")
    assert asyncio.run(agent.run("t")).content == "ok"
    assert '"matrix.agent.end"' in events.read_text()  # the container's observers saw it
    with pytest.raises(NotFoundError):
        container.bind(AgentDefinition(name="held", system_prompt="p"), "nope")


def test_bound_agent_keeps_definition_immutable() -> None:
    d = AgentDefinition(name="a", system_prompt="p")
    agent = BoundAgent(d, MockAgentRuntime())
    assert agent.definition is d and agent.name == "a"


@pytest.mark.parametrize(
    ("module", "config"),
    [
        ("claude_agent_sdk", {"agent_runtimes": {"r": {"type": "claude-sdk"}}}),
        ("hardline", {"model_runtimes": {"m": {"type": "hardline"}}}),
    ],
)
def test_selecting_what_an_incomplete_install_lacks_is_a_config_error_saying_how_to_repair(
    monkeypatch: pytest.MonkeyPatch, module: str, config: dict[str, object]
) -> None:
    """Regression: a missing dependency raised a bare ImportError, with no kind and no fix.
    matrix depends on hardline, so the fix reinstalls matrix. Changed requirement (ruling
    2026-12-18): the Claude SDK comes with the `claude` extra, so the fix installs that."""
    monkeypatch.setitem(sys.modules, module, None)
    # The hardline adapter imports hardline when it is itself imported, which another test did.
    monkeypatch.delitem(sys.modules, "matrix.adapters._out.runtime.hardline", raising=False)
    with pytest.raises(ConfigError) as raised:
        compose(_config(**config))
    error = matrix.error_envelope(raised.value)["error"]
    assert error["kind"] == "config"
    (found,) = error["problems"]
    assert (found["kind"], found["got"]) == ("dependency_missing", module)
    tag = f"matrix-v{version('matrix')}"  # the release the installed matrix is
    source = f"@ git+https://github.com/mox-labs/gnx@{tag}#subdirectory="
    if module == "claude_agent_sdk":
        assert f'uv add "matrix[claude] {source}' in error["fix"]
        assert f'uv tool install "matrix[claude] {source}' in error["fix"]
    else:
        assert f'uv add "matrix {source}' in error["fix"]  # never `pip install matrix`,
        assert "uv tool install --reinstall" in error["fix"]  # which is another package
    assert "pip install" not in error["fix"] and found["fix"] == error["fix"]


def test_matrix_imports_and_composes_without_importing_a_runtime_s_dependencies() -> None:
    script = (
        "import sys\n"
        "for name in ('claude_agent_sdk', 'hardline', 'opentelemetry'):\n"
        "    sys.modules[name] = None\n"
        "import matrix\n"
        "container = matrix.compose(matrix.MatrixConfig.model_validate(\n"
        "    {'agent_runtimes': {'r': {'type': 'mock'}}}))\n"
        "assert container.agent_runtime('r') is not None\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_an_agent_step_s_fingerprint_follows_its_agent_s_definition_and_runtime() -> None:
    """The reuse fingerprint covers what an agent is and where it runs: its prompt, model and
    tools, and its runtime's options (data-model.md)."""

    def printed(agent: Mapping[str, object], runtime: Mapping[str, object]) -> str:
        container = compose(
            _config(
                agent_runtimes={"m": {"type": "mock", **runtime}},
                agents={"a": {"runtime": "m", **agent}},
                components=[
                    {"name": "s", "type": "matrix.v1.agent-step", "config": {"agent": "a"}}
                ],
                inputs=["matrix.v1.task"],
            ),
            registry=default_registry(discover=False),
        )
        return container.wire().fingerprints["s"]

    base = printed({"system_prompt": "x"}, {})
    assert base == printed({"system_prompt": "x"}, {})
    for agent, runtime in (
        ({"system_prompt": "y"}, {}),
        ({"system_prompt": "x", "model": "big"}, {}),
        ({"system_prompt": "x", "tools": []}, {}),
        ({"system_prompt": "x"}, {"default": "canned"}),
    ):
        assert printed(agent, runtime) != base, (agent, runtime)
