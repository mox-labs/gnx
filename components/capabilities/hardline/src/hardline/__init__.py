"""hardline — one port for every model family.

Messages in; text or a validated object out; tagged with the family that answered, the
usage it cost, and the latency, so a caller can ledger the call and an evaluation harness
can tell whether a verifier was out of family.

Not an agent runtime: no tool loop, no permissions, no trajectory. Those live one layer up
(matrix's agent runtimes), which reach models through this port.

    from hardline import build_runtime
    rt = build_runtime()                       # discovers ~/.hardline/config.yaml, ./hardline.yaml
    c = await rt.complete("qwen3-8b", "Summarise this in one line: ...")
    s = await rt.extract("haiku", "...", output=MyModel)   # s.value is a validated MyModel
"""

from typing import TYPE_CHECKING

from hardline.adapters._out._installed import installed_version
from hardline.composition import (
    build_runtime,
    configure_telemetry,
    discover_backends,
    discover_sources,
    load_registry,
)
from hardline.conformance import answer_problems, backend_problems
from hardline.domain.errors import (
    RETRYABLE,
    BackendError,
    ConfigError,
    ContractError,
    HardlineError,
    Reason,
    SchemaError,
    SecretError,
    UnknownModelError,
)
from hardline.domain.ports._out.backend import (
    CheckedBackend,
    ClosableBackend,
    LocatedBackend,
    ModelBackend,
    ToolCallingBackend,
)
from hardline.domain.ports._out.config_source import ConfigSource
from hardline.domain.ports._out.observer import CallObserver
from hardline.domain.ports._out.secrets import SecretResolver
from hardline.domain.registry import ModelRegistry
from hardline.domain.runtime import ModelRuntime
from hardline.domain.types import (
    CALL_TYPE_URL,
    COMPLETION_TYPE_URL,
    Answered,
    Attempt,
    AttemptFailed,
    CallBound,
    CallEvent,
    CallLimits,
    CallRecord,
    Completion,
    Endpoint,
    FellBack,
    FinishReason,
    Message,
    ModelSpec,
    Problem,
    RawCompletion,
    Request,
    RequestParams,
    RowRecord,
    Structured,
    ToolCall,
    ToolSpec,
    Usage,
)
from hardline.skill import get_skill

if TYPE_CHECKING:
    #: The version of the distribution that installs hardline (``gnx-sdk``'s, from its wheel).
    __version__: str
else:

    def __getattr__(name: str) -> str:
        """``__version__``, read from the installed metadata on first use, not on import."""
        if name == "__version__":
            return installed_version()
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "CALL_TYPE_URL",
    "COMPLETION_TYPE_URL",
    "RETRYABLE",
    "Answered",
    "Attempt",
    "AttemptFailed",
    "BackendError",
    "CallBound",
    "CallEvent",
    "CallLimits",
    "CallObserver",
    "CallRecord",
    "CheckedBackend",
    "ClosableBackend",
    "Completion",
    "ConfigError",
    "ConfigSource",
    "ContractError",
    "Endpoint",
    "FellBack",
    "FinishReason",
    "LocatedBackend",
    "Message",
    "ModelBackend",
    "ModelRegistry",
    "ModelRuntime",
    "HardlineError",
    "Reason",
    "ModelSpec",
    "Problem",
    "RawCompletion",
    "Request",
    "RequestParams",
    "RowRecord",
    "SchemaError",
    "SecretError",
    "SecretResolver",
    "Structured",
    "ToolCall",
    "ToolCallingBackend",
    "ToolSpec",
    "UnknownModelError",
    "Usage",
    "__version__",
    "answer_problems",
    "backend_problems",
    "build_runtime",
    "configure_telemetry",
    "discover_backends",
    "discover_sources",
    "get_skill",
    "load_registry",
]
