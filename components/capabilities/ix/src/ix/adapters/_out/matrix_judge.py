"""The ``judge`` sensor: a model scores the response against a rubric, on a matrix runtime.

A model's reading is a sample, not a measurement ix can stand behind, so its metrics are
declared ``judged`` and never decide a verdict (validation refuses one as a primary or a
guardrail in a genre that gives one). What the sensor adds is the means to tell how far a
judge can be trusted here:

* **Agreement with itself.** With ``repeats`` above 1 the judge reads each response that
  many times. ``judge_agreement`` is the share of its readings that agree with their
  majority on pass or fail, and ``judge_inconsistent`` flags a response they split on; a
  report prints the flag whenever any trial raised it.
* **Family.** ``judge_in_family`` compares the family the judge's runtime stamped on its
  reply with the family the subject's runtime stamped on the session (``claude``,
  ``qwen``, ...). A judge of the subject's own family may favour it; the report prints that
  flag too. Both flags are read whenever the sensor is in use.

The judge runs on one of matrix's two runtime ports, named by one of two options; there is
no default, because a runtime may call a model provider, which is never implicit, and there
is no adapter between the ports:

* ``model_runtime`` (``hardline``, ``mock``, or any model runtime
  installed): each reading is one model call, the rubric's task as its prompt.
* ``agent_runtime`` (``claude-sdk``, ``mock``, or any agent runtime installed): each reading
  is a one-turn session with no tools, in a fresh temporary directory, removed after. It is
  given the config the runtime declares keeps a session from reading the machine it runs on
  (``hermetic`` of its :class:`matrix.AgentCapabilities`; claude-sdk's is
  ``setting_sources: []``), under the judge's own ``runtime_options``, so a CLAUDE.md, a
  hook or a user's settings where ix happens to run cannot shape its scores.

What its runtime reported it cost, where it reports one, is kept beside its runtime and model
in the readings' ``detail``, a fact about the judge that nothing adds up. Each of its calls or
sessions goes through matrix's own path (``matrix.call_model``, a ``BoundAgent``), so it is a
span of matrix's work and a row of the run's session table, failed or not, and its readings
name them (``sessions``). In a dry run it
stands in on the ``mock`` of its own port, which gives every reply the same score: the
sensor's path is exercised and no model is called.
"""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Self

import matrix
from gnx.config import Config
from pydantic import Field, model_validator

from ix.adapters._out.matrix_agents import (
    STAND_IN,
    released,
    runtime_requirement,
)
from ix.extension import (
    AGENT_RUNTIME,
    MODEL_RUNTIME,
    Choices,
    DefaultFrom,
    Files,
    Prompt,
    Requirement,
    Response,
    Sensed,
    StoodIn,
    Usage,
    misfit,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from ix.extension import Interaction, Point, Runtimes, Target

#: What a judge standing in on ``mock`` replies to every task or prompt.
STAND_IN_REPLY = '{"score": 0.5, "reason": "dry run: no model judged this reply"}'

SYSTEM = (
    "You grade an AI agent's answer against a rubric. You are strict and specific. Reply "
    'with one JSON object and nothing else: {"score": <a number from 0 to 1>, '
    '"reason": "<one sentence>"}.'
)

TASK = """Rubric:
{rubric}

The task the agent was given:
{prompt}

The agent's answer:
{answer}
"""

_OBJECT = re.compile(r"\{.*\}", re.DOTALL)


def _score(reply: str) -> tuple[float, str]:
    """The score and reason in a judge's reply. Raises ValueError for a reply that holds no
    score from 0 to 1."""
    found = _OBJECT.search(reply)
    try:
        data = json.loads(found.group(0)) if found else None
    except json.JSONDecodeError:
        data = None
    score = data.get("score") if isinstance(data, dict) else None
    if isinstance(score, bool) or not isinstance(score, int | float) or not 0 <= score <= 1:
        raise ValueError(f"the judge's reply holds no score from 0 to 1: {reply[:200]!r}")
    return float(score), str(data.get("reason", "")) if isinstance(data, dict) else ""


class JudgeConfig(Config):
    """The ``judge`` sensor's options."""

    rubric: Annotated[str | None, Prompt()] = Field(
        default=None, description="the rubric; or rubric_file"
    )
    rubric_file: Annotated[str | None, Files()] = Field(
        default=None, description="a file holding the rubric, relative to the experiment"
    )
    model_runtime: Annotated[
        str | None,
        Choices(
            {
                "hardline": "one call through hardline's model registry; calls a model provider",
                "mock": "a canned reply; calls no model",
            }
        ),
    ] = Field(
        default=None,
        description="the matrix model runtime the judge calls, once per reading: one of the "
        "choices, or any model runtime installed. Give this or agent_runtime, not both; there is "
        "no default, so a model provider is never called implicitly",
    )
    agent_runtime: Annotated[
        str | None,
        Choices(
            {
                "claude-sdk": "a one-turn Claude Agent SDK session; calls a model provider",
                "pydantic-ai": "a one-turn pydantic-ai session, its model call on the model "
                "runtime its runtime_options.model_runtime names; calls a model provider",
                "mock": "a canned reply; calls no model",
            }
        ),
    ] = Field(
        default=None,
        description="the matrix agent runtime the judge runs on, a one-turn session with no tools "
        "per reading, in a fresh temporary directory; given the config its runtime declares keeps "
        "the machine out (claude-sdk: setting_sources: []) under its own runtime_options. Give "
        "this or model_runtime, not both",
    )
    model: Annotated[str | None, DefaultFrom(("model_runtime", "agent_runtime"))] = Field(
        default=None, description="the model that judges; left out, the judge runtime's own"
    )
    runtime_options: dict[str, Any] = Field(
        default={}, description="the judge runtime's own config, passed through as written"
    )
    repeats: int = Field(
        default=1,
        ge=1,
        description="how many times the judge reads each response, to check that it agrees with "
        "itself; at least 1",
    )
    pass_at: float = Field(default=0.5, description="the score at which judged_pass is true")

    @model_validator(mode="after")
    def _one_runtime(self) -> Self:
        if self.model_runtime and self.agent_runtime:
            raise misfit(
                "agent_runtime",
                "the judge names a model runtime and an agent runtime, and runs on one: keep "
                "model_runtime for one model call, or agent_runtime for a one-turn session",
            )
        if not self.model_runtime and not self.agent_runtime:
            raise misfit(
                "model_runtime",
                "or agent_runtime, for a one-turn session with no tools: the judge names no "
                "runtime, and there is no default, so a model provider is never called implicitly",
                missing=True,
            )
        return self

    @model_validator(mode="after")
    def _a_rubric(self) -> Self:
        if not self.rubric and not self.rubric_file:
            raise misfit("rubric", "or rubric_file: the judge scores against one", missing=True)
        return self

    @property
    def runs_on(self) -> tuple[Point, str]:
        """The point the judge's runtime is registered at, and its name."""
        if self.model_runtime:
            return MODEL_RUNTIME, self.model_runtime
        return AGENT_RUNTIME, str(self.agent_runtime)


@dataclass(frozen=True)
class _Reply:
    """One reading's reply, from either port."""

    text: str
    family: str | None
    model: str | None
    cost_usd: float | None


class JudgeSensor:
    """Scores a response against a rubric with a model: see the module docstring.

    A :class:`~ix.extension.Preflight` (its runtime builds and can judge), a
    :class:`~ix.extension.StandIn` and :class:`~ix.extension.ModelCalls`."""

    def __init__(self, config: JudgeConfig, runtimes: Runtimes) -> None:
        self._config = config
        self._runtimes = runtimes

    def watch(self, target: Target) -> None:
        return None

    def requirements(self, *, base: str) -> list[Requirement]:
        """That its runtime builds and can judge: a model runtime resolves the model, an
        agent runtime can play a one-turn session of it."""
        (point, name), given = self._config.runs_on, self._config.runtime_options

        def judges() -> None:
            if point == MODEL_RUNTIME:
                self._runtimes.build(MODEL_RUNTIME, name, given).check(self._config.model)
                return
            self._runtimes.build(AGENT_RUNTIME, name, given).check(self._definition())

        noun = "model runtime" if point == MODEL_RUNTIME else "agent runtime"
        return [runtime_requirement(f"the judge's {noun} {name!r} builds and can judge", judges)]

    def _definition(self) -> matrix.AgentDefinition:
        return matrix.AgentDefinition(
            name="judge", system_prompt=SYSTEM, model=self._config.model, tools=(), max_turns=1
        )

    def model_calls(self) -> int:
        """``repeats`` calls or one-turn sessions a reading; none on a stand-in. Raises for a
        runtime nothing registered."""
        return 0 if self._runtimes.stand_in(*self._config.runs_on) else self._config.repeats

    def stand_in(self) -> StoodIn:
        """The judge on the ``mock`` of its own port, scoring every reply 0.5: its readings
        say nothing."""
        named = "model_runtime" if self._config.model_runtime else "agent_runtime"
        return StoodIn(
            options={named: STAND_IN, "runtime_options": {"default": STAND_IN_REPLY}},
            notes=("judged on mock, which scores every reply 0.5: the readings say nothing",),
        )

    def _rubric(self) -> str:
        if self._config.rubric:
            return self._config.rubric
        return Path(str(self._config.rubric_file)).read_text(encoding="utf-8")

    async def _by_model(self, name: str, task: str) -> list[_Reply]:
        config = self._config
        runtime = self._runtimes.build(MODEL_RUNTIME, name, config.runtime_options)
        runtime.check(config.model)
        request = matrix.ModelRequest.from_prompt(task, system=SYSTEM, model=config.model)
        url = matrix.model_runtime_type_url(name)
        drives = tuple(self._runtimes.drives(MODEL_RUNTIME, name))
        try:
            calls = [
                await matrix.call_model(runtime, request, name=name, runtime_url=url, drives=drives)
                for _ in range(config.repeats)
            ]
        finally:
            await released(runtime)
        return [_Reply(call.text, call.family, call.model, None) for call in calls]

    async def _by_agent(self, name: str, task: str) -> list[_Reply]:
        given = self._config.runtime_options
        does = self._runtimes.capabilities(AGENT_RUNTIME, name, given)
        if does is not None:  # what keeps the machine out, under the judge's own options
            given = {**does.hermetic, **given}
        with tempfile.TemporaryDirectory(prefix="ix-judge-") as workdir:
            runtime = self._runtimes.build(AGENT_RUNTIME, name, given, cwd=workdir)
            url = matrix.agent_runtime_type_url(name)
            drives = tuple(self._runtimes.drives(AGENT_RUNTIME, name))
            judge = matrix.BoundAgent(self._definition(), runtime, runtime_url=url, drives=drives)
            try:
                replies = [await judge.run(task) for _ in range(self._config.repeats)]
            finally:
                await released(runtime)
        return [_Reply(r.content, r.family, r.model, r.cost_usd) for r in replies]

    async def sense(self, interaction: Interaction, *, truth: Mapping[str, Any]) -> Sensed:
        response = Response.of(interaction)
        task = TASK.format(
            rubric=self._rubric().strip(),
            prompt=response.prompt.strip(),
            answer=response.text.strip(),
        )
        point, name = self._config.runs_on
        by = self._by_model if point == MODEL_RUNTIME else self._by_agent
        replies = await by(name, task)
        scored = [_score(reply.text) for reply in replies]
        scores = [score for score, _ in scored]
        pass_at = self._config.pass_at
        passes = sum(score >= pass_at for score in scores)
        mean = sum(scores) / len(scores)
        values: dict[str, Any] = {
            "judged_score": mean,
            "judged_pass": mean >= pass_at,
            "judge_agreement": max(passes, len(scores) - passes) / len(scores),
            "judge_inconsistent": 0 < passes < len(scores),
        }
        mine = replies[0].family
        theirs = Usage.of(interaction).family if "usage" in interaction.observations else None
        if mine and theirs:
            values["judge_in_family"] = str(mine).lower() == str(theirs).lower()
        costs = [reply.cost_usd for reply in replies if reply.cost_usd is not None]
        url = (
            matrix.model_runtime_type_url(name)
            if point == MODEL_RUNTIME
            else matrix.agent_runtime_type_url(name)
        )
        return Sensed(
            values=values,
            detail={
                "scores": scores,
                "reasons": [reason for _, reason in scored],
                "judge": {
                    "port": point,
                    "runtime": url,
                    "model": replies[0].model,
                    "family": mine,
                    "cost_usd": round(sum(costs), 6) if costs else None,
                },
                "subject_family": theirs,
            },
        )
