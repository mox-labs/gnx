"""Model calls over matrix's model runtimes: the ``model-call`` subject.

**A trial is one model call.** A model call is not an agent session: it has no loop, no
tools, no turns and no working directory. Reaching a ``model-call`` subject opens a
:class:`Call` under a handle (``respondent``) in the
:class:`~ix.extension.Sessions` the ``prompt`` probe shares; the probe puts
its prompt, and the call makes one request through :meth:`matrix.ModelRuntime.call`.
Leaving the subject closes the handle.

**What makes the call is matrix's.** The call builds its runtime from the registry's
``model-runtime`` point by name (``hardline``, ``mock``, or any model
runtime installed). The subject must name it: there is no default, because a runtime may call a
model provider, which is never implicit. The runtime takes the subject's ``runtime_options`` as its
config, as written, and its ``check`` resolves the subject's ``model`` before anything starts. A
runtime registered as a stand-in (``stand_in``: matrix's ``mock``) gives canned replies: its trials
are marked ``simulated``.

**What is recorded.** Each call goes through matrix's own call path
(:func:`matrix.call_model`), as a model step's does: a ``matrix.model`` span of work, under
which the runtime's own spans nest, and a row of the run's session table
(``matrix.v1.session``), failed or not. The trial's interaction names the row.

**What is kept.** ``response`` holds the prompt, the reply's text, the validated ``value``
when there is one, and the model's ``refusal``. ``usage`` holds what the runtime reported of
the call (:class:`matrix.ModelCall`): the runtime, the model that answered and its family and
provider, tokens with the cache's, the request id, the finish reason and the latency as
``duration_ms``. A fact the runtime did not report is None; nothing stands in for one, so a call
has no ``turns``, no ``tool_calls`` and no ``rounds``.

**What applies.** The ``prompt`` probe applies, without ``collect`` (a call writes no files).
Sensors that read tool calls (``activation``, ``tool-usage``) never can, nor does
``function-test`` read a ``file``; the subject's review refuses each, so ``validate`` says
so before any trial runs. Every other built-in sensor reads the reply or its usage.

**Whose failure.** As for an agent session: a call the runtime could not make for an
infrastructure reason is the harness's, one the model refused or that failed is the
subject's.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any

import matrix
from gnx.config import Config
from pydantic import Field

from ix.adapters._out.agent_sensors import (
    ActivationConfig,
    FunctionTestConfig,
    ToolUsageConfig,
)
from ix.adapters._out.matrix_agents import (
    CANNED,
    RESPONDENT,
    STAND_IN,
    PromptConfig,
    built,
    released,
    runtime_requirement,
)
from ix.domain.errors import IxError
from ix.extension import (
    MODEL_RUNTIME,
    Asked,
    Choices,
    DefaultFrom,
    HarnessError,
    Prompt,
    Requirement,
    Response,
    StoodIn,
    Target,
    Usage,
    placeholders,
    problem,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from gnx.problems import Problem

    from ix.extension import Facet, Runtimes, Sessions, Surroundings

#: The sensors a model call leaves nothing to read for, and what each would read.
NO_TOOLS = {
    ActivationConfig: "whether a skill fires",
    ToolUsageConfig: "whether a tool is called",
}


class CallConfig(Config):
    """The ``model-call`` subject's options."""

    runtime: Annotated[
        str,
        Choices(
            {
                "hardline": "one call through hardline's model registry; calls a model provider",
                "mock": "canned replies; calls no model",
            }
        ),
    ] = Field(
        description="the matrix model runtime that makes the call: one of the choices, or any "
        "model runtime installed. There is no default, so a model provider is never called "
        "implicitly"
    )
    model: Annotated[str | None, DefaultFrom(("runtime",))] = Field(
        default=None,
        description="the model the runtime resolves (on hardline's, a registry name); left out, "
        "the runtime's own",
    )
    system_prompt: Annotated[str | None, Prompt()] = Field(
        default=None, description="the system prompt"
    )
    runtime_options: dict[str, Any] = Field(
        default={},
        description="the runtime's own config, passed through as written and checked by the "
        "runtime (hardline's: models, default_model, temperature, max_tokens); `matrix describe "
        "<its type URL>` lists a runtime's",
    )


@dataclass
class Call:
    """One trial's model call: the runtime it is made on, and how it is asked. A
    :class:`~ix.extension.Respondent`."""

    config: CallConfig
    simulated: bool
    runtimes: Runtimes

    async def answer(self, asked: Asked) -> dict[str, Facet]:
        """``response`` and ``usage``: see the module docstring."""
        name, given = self.config.runtime, dict(self.config.runtime_options)
        if self.simulated and asked.canned is not None:
            given[CANNED] = asked.canned
        with built():
            runtime = self.runtimes.build(MODEL_RUNTIME, name, given)
            runtime.check(self.config.model)
        request = matrix.ModelRequest.from_prompt(
            asked.prompt, model=self.config.model, system=self.config.system_prompt
        )
        url = matrix.model_runtime_type_url(name)
        drives = tuple(self.runtimes.drives(MODEL_RUNTIME, name))
        try:
            call = await matrix.call_model(
                runtime, request, name=name, runtime_url=url, drives=drives
            )
        finally:
            await released(runtime)
        # A runtime that reports no usage or latency counts as none, as ix has read it.
        tokens = call.usage or matrix.TokenUsage()
        response = Response(
            prompt=asked.prompt, text=call.text, refusal=call.refusal, value=call.value
        )
        usage = Usage(
            runtime=url,
            name=call.name,
            model=call.model,
            family=call.family,
            provider=call.provider,
            tokens_input=tokens.input_tokens,
            tokens_output=tokens.output_tokens,
            tokens_total=tokens.input_tokens + tokens.output_tokens,
            cache_read_tokens=tokens.cache_read_tokens,
            cache_write_tokens=tokens.cache_write_tokens,
            duration_ms=call.latency_ms or 0,
            finish_reason=call.finish_reason,
            request_id=call.request_id,
            simulated=self.simulated,
        )
        return {"response": response, "usage": usage}


def _unobservable(around: Surroundings) -> list[Problem]:
    """What a model call leaves its sensors and probes nothing to read: tool calls, and
    files."""
    found: list[Problem] = []
    for sensor in around.sensors:
        read = next((why for of, why in NO_TOOLS.items() if isinstance(sensor.config, of)), None)
        if read is not None:
            name = sensor.type.rsplit(".", 1)[-1]
            found.append(
                problem(
                    f"{around.path}.type",
                    kind="unobservable",
                    message=f"a model call has no tools, and sensor {name} reads {read}: it never "
                    "can",
                    fix=f"measure {name} on an agent-session subject, or leave the sensor out",
                    got=name,
                )
            )
        if isinstance(sensor.config, FunctionTestConfig) and sensor.config.file:
            found.append(
                problem(
                    f"{around.path}.type",
                    kind="unobservable",
                    message="a model call writes no files, and sensor function-test is told "
                    f"to test the file {sensor.config.file!r}: it is never there",
                    fix="leave 'file' out to test the reply's code, or measure an "
                    "agent-session subject",
                )
            )
    found += [
        problem(
            f"{probe.where}.collect",
            kind="unobservable",
            message="a model call writes no files, so there is nothing to collect",
            fix="leave 'collect' out, or measure an agent-session subject",
        )
        for probe in around.probes
        if isinstance(probe.config, PromptConfig) and probe.config.collect
    ]
    return found


class ModelCallSubject:
    """One model call per trial: see the module docstring. Offers ``respondent`` (the call's
    handle). A :class:`~ix.extension.Review`, a :class:`~ix.extension.Preflight`, a
    :class:`~ix.extension.StandIn` and :class:`~ix.extension.ModelCalls`."""

    def __init__(self, config: CallConfig, sessions: Sessions, runtimes: Runtimes) -> None:
        self._config = config
        self._sessions = sessions
        self._runtimes = runtimes

    def review(self, around: Surroundings) -> list[Problem]:
        """A sensor or probe that would read what a call never leaves, and a runtime option the
        runtime does not declare."""
        found, name = _unobservable(around), self._config.runtime
        takes = self._runtimes.takes(MODEL_RUNTIME, name)
        if takes is None:
            return found
        declared = ", ".join(sorted(takes)) or "none"
        return [
            *found,
            *(
                problem(
                    f"{around.path}.runtime_options.{key}",
                    kind="option_unknown",
                    message=f"model runtime {name} takes no option {key!r}; its config takes "
                    f"{declared}",
                    fix=f"remove {key!r} or correct its spelling; `matrix describe "
                    f"{matrix.model_runtime_type_url(name)}` shows the runtime's config",
                    allowed=tuple(sorted(takes)),
                    got=key,
                )
                for key in self._config.runtime_options
                if key not in takes
            ),
        ]

    def model_calls(self) -> int:
        """One call a trial; none on a stand-in. Raises for a runtime nothing registered."""
        return 0 if self._runtimes.stand_in(MODEL_RUNTIME, self._config.runtime) else 1

    def stand_in(self) -> StoodIn:
        """The call on ``mock``: the real runtime's ``runtime_options`` set aside, the
        rest kept."""
        note = f"runtime_options set aside: the {STAND_IN} runtime takes none of them"
        return StoodIn(
            options={"runtime": STAND_IN},
            without=("runtime_options",),
            notes=(note,) if self._config.runtime_options else (),
        )

    def requirements(self, *, base: str) -> list[Requirement]:
        """Its runtime, built, resolving the model. Nothing while an option holds a placeholder
        only the trial fills (an environment's binding)."""
        config = self._config
        if placeholders(dict(config)):
            return []  # told when the trial starts

        def resolves() -> None:
            runtime = self._runtimes.build(MODEL_RUNTIME, config.runtime, config.runtime_options)
            runtime.check(config.model)

        model = config.model or "its default model"
        return [
            runtime_requirement(
                f"model runtime {config.runtime!r} builds and resolves {model}", resolves
            )
        ]

    @asynccontextmanager
    async def reach(self, name: str, *, base: str) -> AsyncIterator[Target]:
        try:
            simulated = self._runtimes.stand_in(MODEL_RUNTIME, self._config.runtime)
        except IxError as error:
            raise HarnessError("misconfigured", f"{name}: {error}") from error
        handle = self._sessions.open(Call(self._config, simulated, self._runtimes))
        try:
            yield Target(subject=name, facets={RESPONDENT: handle}, simulated=simulated)
        finally:
            self._sessions.close(handle)
