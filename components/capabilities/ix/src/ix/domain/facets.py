"""Facets: what a probe leaves behind for sensors to read, each a closed, versioned record.

A facet is the contract between a probe and a sensor that never met: a probe's registration
names the records it offers, the run holds what the probe returned to them where it receives it,
and a sensor that needs the facet reads the record whatever probe left it. A field is added to a
published one only with a default that reads as before; any other change is a new schema.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, Literal, Self

from pydantic import Field

from ix.domain.schema import Record

if TYPE_CHECKING:
    from ix.domain.run import Interaction


class Facet(Record):
    """The base of a facet: a record that names itself (``facet``) and its schema."""

    #: The name it is offered, needed and kept under.
    facet: ClassVar[str]

    @classmethod
    def of(cls, interaction: Interaction) -> Self:
        """The facet as ``interaction`` keeps it."""
        return cls.model_validate(interaction.observations[cls.facet])


class Distribution(Record):
    """The statistics of one trial's times, in milliseconds."""

    min: float
    mean: float
    p50: float
    p90: float
    p95: float
    p99: float
    p999: float
    max: float


class Load(Facet):
    """What a load tool measured in its window, whatever the tool."""

    facet: ClassVar[str] = "load"
    schema_: Literal["ix.v1.load"] = Field(default="ix.v1.load", alias="schema")

    tool: str
    #: ``open`` held an arrival rate, ``closed`` a number of clients.
    load_model: Literal["open", "closed"]
    duration_s: float
    #: The requests answered successfully inside the window, and those a second.
    requests: int
    throughput: float
    #: Every request sent in the window, and those that failed: refused, broken, timed out or
    #: never answered.
    sent: int
    failed: int
    #: The arrivals an open model could not send.
    dropped: int = 0
    #: ``(failed + dropped) / (sent + dropped)``.
    error_rate: float
    #: From request sent to response complete, and to its first byte, of the requests answered
    #: successfully.
    latency_ms: Distribution
    ttfb_ms: Distribution


class Output(Facet):
    """What a program that ran to its end left."""

    facet: ClassVar[str] = "output"
    schema_: Literal["ix.v1.output"] = Field(default="ix.v1.output", alias="schema")

    exit_code: int
    #: The end of what it wrote to each stream; ``truncated`` when either held more.
    stdout: str = ""
    stderr: str = ""
    truncated: bool = False
    #: From starting it to its exit.
    duration_s: float


class Response(Facet):
    """What an agent or a model said and did. What does not apply is empty."""

    facet: ClassVar[str] = "response"
    schema_: Literal["ix.v1.response"] = Field(default="ix.v1.response", alias="schema")

    prompt: str = ""
    text: str = ""
    #: Why it stopped, in the runtime's word; None when it did not say.
    stop: str | None = None
    #: Each tool call: its ``name``, its ``input`` and what else the runtime said of it.
    tool_calls: tuple[dict[str, Any], ...] = ()
    #: Each round of an agent session: its task, reply, tool calls, and what it was told next.
    transcript: tuple[dict[str, Any], ...] = ()
    #: The files collected from a session's working directory, as text, and those too large.
    files: dict[str, str] = {}
    files_too_large: tuple[str, ...] = ()
    #: The tool through which the session's runtime says a skill fires.
    skill_tool: str | None = None
    #: What a model refused to answer, and a structured reply's value.
    refusal: str | None = None
    value: Any = None


class Usage(Facet):
    """What a session or a call consumed, as its runtime reported it. A fact it did not report
    is None: nothing stands in for one."""

    facet: ClassVar[str] = "usage"
    schema_: Literal["ix.v1.usage"] = Field(default="ix.v1.usage", alias="schema")

    #: What ran it, and the model that answered: its name to the runtime and to its provider.
    runtime: str = ""
    version: str = ""
    name: str | None = None
    model: str | None = None
    family: str | None = None
    provider: str | None = None
    tokens_input: int | None = None
    tokens_output: int | None = None
    tokens_total: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    cost_usd: float | None = None
    duration_ms: float | None = None
    turns: int | None = None
    tool_calls: int | None = None
    rounds: int | None = None
    #: How a session ended: ``completed``, or the limit it reached.
    stop: str | None = None
    #: Why a call's reply ended, and the provider's id of the request that answered.
    finish_reason: str | None = None
    request_id: str | None = None
    #: Whether a stand-in answered.
    simulated: bool = False
