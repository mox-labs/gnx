"""matrix's extension points: what each holds its entries to, and what matrix reads back.

A runtime of either kind declares itself with a :class:`RuntimeSpec`. What an agent runtime's
sessions do depends on its config, so its config type says it
(:class:`~matrix.domain.optional.SupportsCapabilities`), and :func:`agent_capabilities` asks it
without building the runtime.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from gnx.config import Config
from gnx.errors import ConfigError
from pydantic import BaseModel

from matrix.domain.observer import Observer
from matrix.domain.optional import SupportsCapabilities
from matrix.domain.ports._out.agent_runtime import AgentRuntime
from matrix.domain.ports._out.construct_store import ConstructStore
from matrix.domain.ports._out.model_runtime import ModelRuntime

if TYPE_CHECKING:
    from collections.abc import Mapping

    from gnx.registry import Entry, Registry

    from matrix.domain.agent import AgentCapabilities

#: The points matrix declares. Packages declare theirs from their own ``register``.
MATRIX_POINTS = (
    "agent-runtime",
    "model-runtime",
    "component",
    "payload-type",
    "observer",
    "store",
)


class RuntimeSpec(Config):
    """What a runtime, of an agent or a model, declares of itself when it registers."""

    #: Whether it stands in for the real thing: a mock's canned answers, not a model's.
    stand_in: bool = False


def declare_points(registry: Registry) -> None:
    """Declare matrix's points, each with the port what is registered there must keep."""
    registry.add_point("agent-runtime", port=AgentRuntime, declares=RuntimeSpec)
    registry.add_point("model-runtime", port=ModelRuntime, declares=RuntimeSpec)
    registry.add_point("component")
    registry.add_point("payload-type")
    registry.add_point("observer", port=Observer)
    registry.add_point("store", port=ConstructStore)


def stands_in(entry: Entry) -> bool:
    """Whether ``entry`` is a runtime that declared itself a stand-in."""
    return isinstance(entry.declares, RuntimeSpec) and entry.declares.stand_in


def agent_capabilities(entry: Entry, config: Mapping[str, Any]) -> AgentCapabilities | None:
    """What sessions on the agent runtime ``entry`` do when it is built with ``config``, as its
    config type says. None when that says nothing, or when ``config`` is not one it takes:
    building the runtime says why."""
    try:
        given = entry.validated(config)
    except ConfigError:
        return None
    # A config may have a field of that name, which says nothing about its sessions.
    says = isinstance(given, SupportsCapabilities) and callable(given.capabilities)
    return given.capabilities() if says else None


def payload_schemas(registry: Registry) -> dict[str, type[BaseModel]]:
    """The schema each kind's rows validate against, for every kind registered with one."""
    return {
        entry.type_url: entry.build
        for entry in registry.entries("payload-type")
        if isinstance(entry.build, type) and issubclass(entry.build, BaseModel)
    }
