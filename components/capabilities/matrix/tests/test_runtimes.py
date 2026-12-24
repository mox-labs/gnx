"""The mock runtimes, and what an agent runtime declares: what each port's runtimes honour,
refuse and record. The model runtime that calls a model is ``hardline``, and its tests are
``test_hardline_model_runtime.py``."""

from __future__ import annotations

import pytest
from gnx.config import Config
from pydantic import BaseModel

from matrix import (
    AgentCapabilities,
    AgentDefinition,
    AgentRuntime,
    ModelCall,
    ModelRequest,
    ModelRuntime,
    ModelRuntimeError,
    agent_capabilities,
    default_registry,
)
from matrix.adapters._out.runtime.mock import (
    MockAgentRuntime,
    MockAgentRuntimeConfig,
    MockModelRuntime,
    MockModelRuntimeConfig,
)


class Review(BaseModel):
    verdict: str


# --- the mocks: stand-ins for each port ---------------------------------------------------


async def test_the_mock_agent_is_the_agent_port_not_a_lookalike() -> None:
    runtime = MockAgentRuntime(MockAgentRuntimeConfig(responses={"ping": "pong"}))
    assert isinstance(runtime, AgentRuntime)
    d = AgentDefinition(name="a", model="m")
    assert (await runtime.run(d, "ping")).content == "pong"
    assert (await runtime.run(d, "other")).content == "mock:a:other"
    assert runtime.calls == [("a", "ping"), ("a", "other")]


async def test_the_mock_agent_reports_no_cost_because_no_provider_reported_one() -> None:
    """A reported cost is provenance: what a provider said. A mock is not a provider."""
    response = await MockAgentRuntime().run(AgentDefinition(name="a"), "hello")
    assert response.cost_usd is None


async def test_the_mock_model_replies_by_prompt_then_by_model_then_by_default() -> None:
    mock = MockModelRuntime(
        MockModelRuntimeConfig(
            responses={"exact": "by prompt"}, by_model={"m": "by model"}, default="default"
        )
    )
    assert isinstance(mock, ModelRuntime)
    assert (await mock.call(ModelRequest.from_prompt("exact", model="m"))).text == "by prompt"
    assert (await mock.call(ModelRequest.from_prompt("other", model="m"))).text == "by model"
    assert (await mock.call(ModelRequest.from_prompt("other", model="n"))).text == "default"
    echoed = await MockModelRuntime().call(ModelRequest.from_prompt("p", model="m"))
    assert (echoed.text, echoed.name, echoed.family) == ("mock:m:p", "m", "mock")
    assert mock.calls == [("m", "exact"), ("m", "other"), ("n", "other")]


async def test_the_mock_model_holds_a_structured_reply_to_its_type() -> None:
    mock = MockModelRuntime(MockModelRuntimeConfig(default='```json\n{"verdict": "hold"}\n```'))
    call = await mock.call(ModelRequest.from_prompt("x", output=Review))
    assert isinstance(call, ModelCall) and call.value == {"verdict": "hold"}
    with pytest.raises(ModelRuntimeError, match="not a Review") as e:
        await MockModelRuntime().call(ModelRequest.from_prompt("x", output=Review))
    assert "one JSON document" in (e.value.fix or "")


def test_an_agent_runtime_declares_what_its_sessions_do_as_data() -> None:
    """Whether a session loads skills from settings or from its working directory,
    which tool fires a skill and where in its working directory its skills must be placed,
    whether its tools can write files, and the config that keeps it from reading the machine
    it runs on, are the runtime's config's to say (``matrix.agent_capabilities`` asks it), so a
    caller asks the runtime instead of reading option names it would have to know."""
    registry = default_registry(discover=False)
    claude = registry.entry("agent-runtime", "matrix.v1.agent-runtime.claude-sdk")
    unset = agent_capabilities(claude, {})
    assert unset is not None
    # Unset, the CLI's own default decides, which the runtime does not claim to know.
    assert (unset.settings_skills, unset.project_skills, unset.writes_files) == (None,) * 3
    assert unset.hermetic == {"setting_sources": []}
    # Claude Code's answers, whatever the config: a skill fires through its Skill tool, and a
    # session finds the skills it is given in its working directory's .claude/skills.
    assert (unset.skill_tool, unset.skills_dir) == ("Skill", ".claude/skills")
    assert unset.set_by == {
        "settings_skills": "setting_sources",
        "project_skills": "setting_sources",
        "writes_files": "permission_mode",
    }
    hermetic = agent_capabilities(claude, {"setting_sources": []})
    assert hermetic is not None
    assert (hermetic.settings_skills, hermetic.project_skills) == (False, False)
    user = agent_capabilities(claude, {"setting_sources": ["user"]})
    assert user is not None and (user.settings_skills, user.project_skills) == (True, False)
    planning = agent_capabilities(claude, {"permission_mode": "plan"})
    assert planning is not None and planning.writes_files is False
    editing = agent_capabilities(claude, {"permission_mode": "acceptEdits"})
    assert editing is not None and editing.writes_files is None
    # A config the runtime refuses has no answers: building it says why.
    assert agent_capabilities(claude, {"permission_mode": "sometimes"}) is None
    pydantic_ai = registry.entry("agent-runtime", "matrix.v1.agent-runtime.pydantic-ai")
    # pydantic-ai loads no skills: no tool fires one, and nowhere is one placed.
    assert agent_capabilities(pydantic_ai, {"model_runtime": "m"}) == AgentCapabilities(
        settings_skills=False, project_skills=False, skill_tool=None, skills_dir=None
    )
    # The stand-in declares nothing: a dry run is reviewed as the session it stands in for.
    mock = registry.entry("agent-runtime", "matrix.v1.agent-runtime.mock")
    assert agent_capabilities(mock, {}) is None


def test_capabilities_are_the_config_type_s_to_say_and_ask_nothing_of_the_registry() -> None:
    """Changed requirement (gnx's record, 2026-12-24): they were a function given at
    registration, legal at one point by a test on its name inside the registry. They depend on
    the config, so the config type says them; one that has no such method, or a field of that
    name, says nothing."""

    class Silent(Config):
        pass

    class Named(Config):
        capabilities: tuple[str, ...] = ("video",)

    class Says(Config):
        writes: bool = False

        def capabilities(self) -> AgentCapabilities:
            return AgentCapabilities(writes_files=self.writes)

    def build(config: BaseModel) -> MockAgentRuntime:
        return MockAgentRuntime()

    registry = default_registry(discover=False)
    for name, config in (("silent", Silent), ("named", Named), ("says", Says)):
        url = f"acme.v1.agent-runtime.{name}"
        registry.register("agent-runtime", url, build, config=config)
    registry.register("agent-runtime", "acme.v1.agent-runtime.bare", MockAgentRuntime)

    def asked(name: str, config: dict[str, object]) -> AgentCapabilities | None:
        entry = registry.entry("agent-runtime", f"acme.v1.agent-runtime.{name}")
        return agent_capabilities(entry, config)

    assert (asked("silent", {}), asked("named", {}), asked("bare", {})) == (None, None, None)
    assert asked("says", {"writes": True}) == AgentCapabilities(writes_files=True)
