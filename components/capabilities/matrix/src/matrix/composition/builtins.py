"""matrix's own extensions, registered through the same entry point as anyone else's.

``pyproject.toml`` declares one ``[project.entry-points."gnx.extensions"]`` line per point
it registers at, named ``matrix.<point>``, each naming :func:`register`, so
:func:`~matrix.composition.container.load_extensions` finds the built-ins exactly as it finds a
third party's: one discovery path, no special case. A runtime's or an observer's
dependencies are imported only when an entry is built, so registering costs nothing, and an
install that lacks one fails when it is used, saying how to repair it. The one exception is
hardline's types, imported to register the schema of what its runtime records of a failed call
(:func:`_hardline_provenance`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from matrix.adapters._out.observers.jsonl import JsonlObserver, JsonlObserverConfig
from matrix.adapters._out.runtime.claude_sdk import ClaudeSdkRuntimeConfig
from matrix.adapters._out.runtime.mock import (
    MockAgentRuntime,
    MockAgentRuntimeConfig,
    MockModelRuntime,
    MockModelRuntimeConfig,
)
from matrix.adapters._out.runtime.pydantic_ai import PydanticAiRuntimeConfig
from matrix.adapters._out.stores.jsonl import (
    JsonlConstructStore,
    JsonlStoreConfig,
    MemoryConstructStore,
)
from matrix.composition import telemetry
from matrix.domain.agent import AgentResponse
from matrix.domain.agent_step import AGENT_RESPONSE, AGENT_STEP, TASK, AgentStep, AgentStepConfig
from matrix.domain.component import LEDGER
from matrix.domain.construct import LedgerEntry
from matrix.domain.errors import SOURCE, missing_dependency
from matrix.domain.ids import type_url
from matrix.domain.model_call import ModelCall
from matrix.domain.model_step import MODEL_CALL, MODEL_STEP, PROMPT, ModelStep, ModelStepConfig
from matrix.domain.needs import model_runtime_named
from matrix.domain.ref import REF, Ref
from matrix.installed import distribution_of

if TYPE_CHECKING:
    from collections.abc import Mapping

    from matrix.adapters._out.observers.console import ConsoleObserver
    from matrix.adapters._out.observers.otel import OtelObserver
    from matrix.adapters._out.runtime.claude_sdk import ClaudeSdkRuntime
    from matrix.adapters._out.runtime.hardline import HardlineModelRuntime
    from matrix.adapters._out.runtime.pydantic_ai import PydanticAiRuntime
    from matrix.domain.needs import ModelRuntimes
    from matrix.domain.ports._out.agent_runtime import Agent
    from matrix.domain.ports._out.model_runtime import ModelRuntime
    from matrix.domain.registry import Registry

#: The registry point of each kind of runtime.
AGENT_RUNTIME = "agent-runtime"
MODEL_RUNTIME = "model-runtime"

#: Short names in config (``type: claude-sdk``, ``type: mock``) resolve under these.
AGENT_RUNTIME_PREFIX = "matrix.v1.agent-runtime."
MODEL_RUNTIME_PREFIX = "matrix.v1.model-runtime."


def agent_runtime_type_url(name: str) -> str:
    """``claude-sdk`` → ``matrix.v1.agent-runtime.claude-sdk``; a full type URL passes
    through."""
    return name if "." in name else type_url("matrix", 1, f"agent-runtime.{name}")


def model_runtime_type_url(name: str) -> str:
    """``mock`` → ``matrix.v1.model-runtime.mock``; a full type URL passes through."""
    return name if "." in name else type_url("matrix", 1, f"model-runtime.{name}")


def observer_type_url(name: str) -> str:
    """``otel`` → ``matrix.v1.observer.otel``; a full type URL passes through."""
    return name if "." in name else type_url("matrix", 1, f"observer.{name}")


def _claude_sdk(config: ClaudeSdkRuntimeConfig, *, cwd: str | None = None) -> ClaudeSdkRuntime:
    from matrix.adapters._out.runtime.claude_sdk import ClaudeSdkRuntime

    # The `claude` extra of the distribution matrix came from. PyPI's `matrix` is another
    # project, so matrix installed alone names its own source.
    name = getattr(distribution_of("matrix"), "name", "matrix")
    extra = f"matrix[claude] @ {SOURCE}" if name == "matrix" else f"{name}[claude]"

    if config.cwd is None and cwd is not None:
        config = config.model_copy(update={"cwd": cwd})
    return ClaudeSdkRuntime(config, trace_environment=telemetry.trace_environment, extra=extra)


def _pydantic_ai(
    config: PydanticAiRuntimeConfig, *, model_runtimes: Mapping[str, ModelRuntime]
) -> PydanticAiRuntime:
    from matrix.adapters._out.runtime.pydantic_ai import PydanticAiRuntime

    return PydanticAiRuntime.from_config(config, model_runtimes=model_runtimes)


# Here, not beside the runtime, so that registering imports no hardline.
class HardlineModelRuntimeConfig(BaseModel):
    """One model call through hardline. A request's `model` on this runtime is a model name
    in the hardline registry (`models`, else hardline's own tiers: `~/.hardline/config.yaml`,
    `./hardline.yaml`, `$HARDLINE_CONFIG`); unset, `default_model`, then the registry's
    default. `max_tokens` and `temperature` are used where a request gives none, and the row's
    where neither does. Calls report tokens, not cost: bound a reply with `max_tokens`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: A hardline registry section (``{default?, models: {...}}``). ``None``: hardline
    #: discovers its own tiers.
    models: dict[str, Any] | None = None
    #: Used when a request names no model. ``None`` = the registry's own default.
    default_model: str | None = None
    temperature: float | None = Field(default=None, ge=0)
    max_tokens: int | None = Field(default=None, gt=0)


def _hardline(config: HardlineModelRuntimeConfig) -> HardlineModelRuntime:
    try:
        from matrix.adapters._out.runtime.hardline import HardlineModelRuntime
    except ImportError as e:
        raise missing_dependency(needed_by="the hardline model runtime", module="hardline") from e
    return HardlineModelRuntime.from_config(**config.model_dump())


def _hardline_provenance(registry: Registry) -> None:
    """Register the schema of what the hardline runtime puts in a failed call's
    ``provenance``; hardline registers its own record of a call (``hardline.v1.call``) from its
    own entry point. The schema holds hardline's types, so this is where hardline is imported
    before a runtime is built: only for a registry that reads payload types, and not at all
    where it cannot be imported, which building the runtime then reports."""
    if registry.scope is not None and "payload-type" not in registry.scope:
        return
    try:
        from matrix.adapters._out.runtime.hardline import FAILED_CALL_TYPE_URL, FailedCall
    except ImportError:
        return
    registry.register_payload(FAILED_CALL_TYPE_URL, FailedCall)


def store_type_url(name: str) -> str:
    """``jsonl`` → ``matrix.v1.store.jsonl``; a full type URL passes through."""
    return name if "." in name else type_url("matrix", 1, f"store.{name}")


# Here, not beside the observer, so that registering imports no OpenTelemetry.
class OtelObserverConfig(BaseModel):
    """The ``otel`` observer's options. Without any, spans carry no content."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    capture_content: bool = Field(
        default=False,
        description="Export content too: each agent's task (matrix.task), error messages "
        "(matrix.error and the span's status) and a component's string ctx.span fields. Off "
        "by default, as the GenAI semantic conventions ask; turning it on sends prompts to "
        "the collector.",
    )


def _otel(config: OtelObserverConfig) -> OtelObserver:
    try:
        from matrix.adapters._out.observers.otel import OtelObserver
    except ImportError as e:  # the API is a dependency; a broken install still says what to do
        raise missing_dependency(needed_by="the otel observer", module="opentelemetry") from e
    return OtelObserver(capture_content=config.capture_content)


def _console() -> ConsoleObserver:
    from matrix.adapters._out.observers.console import ConsoleObserver

    return ConsoleObserver()


def _jsonl(config: JsonlObserverConfig) -> JsonlObserver:
    return JsonlObserver(config.path)


def _agent_step(config: AgentStepConfig, *, agents: Mapping[str, Agent]) -> AgentStep:
    return AgentStep(config, agents=agents)


def _model_step(
    config: ModelStepConfig,
    *,
    model_runtimes: ModelRuntimes,
    schemas: Mapping[str, type[BaseModel]],
) -> ModelStep:
    # Its rows name what its runtime was built as. A name nothing built is ModelStep's to
    # refuse, with the names that were.
    name = model_runtime_named(config.runtime, model_runtimes, key="runtime")
    built = name in model_runtimes
    return ModelStep(
        config.model_copy(update={"runtime": name}),
        model_runtimes=model_runtimes,
        schemas=schemas,
        runtime_url=model_runtimes.type_url(name) if built else None,
        drives=model_runtimes.drives(name) if built else (),
    )


def register(registry: Registry) -> None:
    """Register matrix's runtimes, components, payload types, observers and stores."""
    registry.register(
        AGENT_RUNTIME,
        agent_runtime_type_url("claude-sdk"),
        _claude_sdk,
        config=ClaudeSdkRuntimeConfig,
        capabilities=ClaudeSdkRuntimeConfig.capabilities,
        needs={"cwd"},
        summary="Claude Agent SDK sessions: tools, multiple turns, plugins, skills, subagents",
        drives=("claude-agent-sdk",),
    )
    registry.register(
        AGENT_RUNTIME,
        agent_runtime_type_url("pydantic-ai"),
        _pydantic_ai,
        config=PydanticAiRuntimeConfig,
        capabilities=PydanticAiRuntimeConfig.capabilities,
        needs={"model_runtimes"},
        summary="pydantic-ai agent sessions whose model calls are made on a matrix model "
        "runtime: tools, multiple turns, any model that runtime resolves",
        drives=("pydantic-ai-slim",),
    )
    registry.register(
        AGENT_RUNTIME,
        agent_runtime_type_url("mock"),
        MockAgentRuntime,
        config=MockAgentRuntimeConfig,
        summary="A stand-in for any agent: deterministic replies from config; offline",
        stability="stable",
        stand_in=True,
    )
    registry.register(
        MODEL_RUNTIME,
        model_runtime_type_url("mock"),
        MockModelRuntime,
        config=MockModelRuntimeConfig,
        summary="A stand-in for any model: deterministic replies from config; offline",
        stand_in=True,
    )
    registry.register(
        MODEL_RUNTIME,
        model_runtime_type_url("hardline"),
        _hardline,
        config=HardlineModelRuntimeConfig,
        summary="One model call through hardline, in any model family it has a registry row for",
        drives=("hardline",),
    )
    _hardline_provenance(registry)
    registry.register(
        "component",
        AGENT_STEP,
        _agent_step,
        config=AgentStepConfig,
        needs={"agents"},
        summary="An agent as a component: the rows it requires rendered into its task",
    )
    registry.register(
        "component",
        MODEL_STEP,
        _model_step,
        config=ModelStepConfig,
        needs={"model_runtimes", "schemas"},
        summary="One model call as a component: the rows it requires rendered into its prompt",
    )
    registry.register_payload(AGENT_RESPONSE, AgentResponse)
    registry.register_payload(MODEL_CALL, ModelCall)
    registry.register_payload(LEDGER, LedgerEntry)
    registry.register_payload(REF, Ref)
    registry.register(
        "payload-type", TASK, str, summary="A task for an agent: plain text", stability="stable"
    )
    registry.register("payload-type", PROMPT, str, summary="A prompt for a model: plain text")
    registry.register(
        "observer",
        observer_type_url("otel"),
        _otel,
        config=OtelObserverConfig,
        summary="OpenTelemetry spans and metrics on the GenAI conventions, without content "
        "unless capture_content; exported when the OTEL_* variables say where",
    )
    registry.register(
        "observer",
        observer_type_url("console"),
        _console,
        summary="Progress on stderr: component states and elapsed time, live on a terminal",
    )
    registry.register(
        "observer",
        observer_type_url("jsonl"),
        _jsonl,
        config=JsonlObserverConfig,
        summary="One JSON line per event, to a file or stderr: the stream an agent tails",
    )
    registry.register(
        "store",
        store_type_url("jsonl"),
        JsonlConstructStore.from_config,
        config=JsonlStoreConfig,
        summary="Each run a directory of JSONL tables, written as it goes, with its events",
        stability="stable",
    )
    registry.register(
        "store",
        store_type_url("memory"),
        MemoryConstructStore,
        summary="Runs kept in memory for the life of the process: tests and embedding",
    )
