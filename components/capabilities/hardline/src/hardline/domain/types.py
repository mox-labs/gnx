"""hardline types — the port's vocabulary.

Messages and an optional output schema go in; text (or a validated object) comes out,
tagged with the family that answered, what it cost, and enough provenance to ledger.
Stateless: the conversation belongs to the caller.

Two documents carry type URLs, each spelled ``<package>.v<major>.<resource>`` as matrix, ix and
recon spell theirs (and hardline its error envelope, ``hardline.v1.error``): the reply,
``hardline.v2.completion``, and the record of how hardline made the call, ``hardline.v1.call``.
Each major moves on its own. A backend is keyed by its entry-point name alone.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ModelWrapValidatorHandler,
    computed_field,
    field_validator,
    model_validator,
)

from hardline.domain.errors import Reason  # noqa: TC001 -- pydantic reads it at runtime

#: The reply's type URL. Its major moved from ``hardline.v1/completion`` in 0.3, when the record
#: of the call left the reply for :class:`CallRecord`.
COMPLETION_TYPE_URL: Literal["hardline.v2.completion"] = "hardline.v2.completion"
#: The type URL of :class:`CallRecord`, what hardline alone knows of how a call was made.
CALL_TYPE_URL: Literal["hardline.v1.call"] = "hardline.v1.call"

#: What a record says of a temperature that neither the call nor its row set: none was sent, so
#: the provider's own default applied, which hardline cannot know.
PROVIDER_DEFAULT: Literal["provider_default"] = "provider_default"

#: How a part of :class:`CallRecord` reads JSON: it ignores a key it does not know, which a later
#: minor release may have added, so a stored record outlives the hardline that wrote it. The
#: record's ``type_url`` is what a reader refuses on: another major is another document.
_RECORD = ConfigDict(frozen=True, extra="ignore")


#: ``tool`` is a tool's result, sent back to the model: the caller ran the tool, not hardline.
Role = Literal["system", "user", "assistant", "tool"]

#: How structured output is requested from the provider. Validation happens in the
#: runtime regardless — these only decide how hard the provider is asked.
#:   prompt       the schema is stated in an instruction; works with every backend
#:   json_object  the provider is asked for JSON (OpenAI ``response_format`` json_object)
#:   json_schema  the provider is handed the schema (OpenAI ``response_format`` json_schema)
StructuredMode = Literal["prompt", "json_object", "json_schema"]

#: Why a reply ended, in one vocabulary across providers. The provider's own value is kept
#: beside it (``native_finish_reason``).
#:   stop            the model ended its turn
#:   length          cut off at max_tokens (or the context window)
#:   content_filter  the provider withheld or cut the reply
#:   refusal         the model refused; ``refusal`` holds what it said
#:   tool_call       the model asked for a tool, which hardline does not run: a whole answer
#:                   when the caller offered tools, and never otherwise (``Completion.answered``)
#:   other           a reason the provider gave that none of these names
FinishReason = Literal["stop", "length", "content_filter", "refusal", "tool_call", "other"]

_SLUG = r"^[a-z0-9][a-z0-9._-]*$"
_SECRET_SCHEMES = ("env:", "file:")
#: What both protocols accept as a tool's name.
_TOOL_NAME = r"^[A-Za-z0-9_-]{1,64}$"


def shown_url(url: str | None) -> str | None:
    """``url`` as hardline shows or records it: whatever stands before its last ``@`` (a user
    and password) is ``***``. The request is sent to the URL as the row wrote it."""
    if url is None:
        return None
    scheme, sep, rest = url.rpartition("://")
    _, at, after = rest.rpartition("@")
    return f"{scheme}{sep}***@{after}" if at else url


class ToolSpec(BaseModel):
    """A tool a request offers the model. hardline offers it and runs nothing: when the model
    asks for it, the call comes back on the completion (``tool_calls``) for the caller to run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=_TOOL_NAME)
    description: str = ""
    #: A JSON Schema of the arguments, an object.
    parameters: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})


class ToolCall(BaseModel):
    """A call the model asked for. The caller runs it and sends what it returned back as a
    ``tool`` turn naming ``id``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: The provider's id for the call, or ``call-<n>`` (its position) when it gave none.
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    #: The arguments, as the JSON text the model wrote. It may not parse, or not fit the
    #: tool's schema: the caller validates it, and may tell the model what was wrong.
    arguments: str = "{}"


class Message(BaseModel):
    """One turn of a conversation the caller owns.

    An ``assistant`` turn may carry the ``tool_calls`` its model asked for; a ``tool`` turn is
    the result of one of them, naming it by ``tool_call_id``, with ``is_error`` when the tool
    failed or its arguments were refused.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Role
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None
    is_error: bool = False

    @model_validator(mode="after")
    def _tool_parts_fit_the_role(self) -> Message:
        if self.tool_calls and self.role != "assistant":
            raise ValueError("only an assistant turn carries tool_calls")
        if (self.role == "tool") != (self.tool_call_id is not None):
            raise ValueError("a tool turn, and only a tool turn, names the tool_call_id it answers")
        if self.is_error and self.role != "tool":
            raise ValueError("only a tool turn is_error")
        return self


#: The bounds a ``CallLimits`` can set, by key.
Limit = Literal["attempts", "seconds", "tokens"]


class CallLimits(BaseModel):
    """Bounds on one logical call: a ``complete`` or ``extract``, with every retry, fallback and
    schema repair it makes. Each is unset by default (owner ruling 2026-10-22), which leaves the
    call bounded only by its chain, as :class:`CallBound` and ``hardline check`` show it.

    The row asked for sets the bounds of the whole call; a fallback's own ``limits`` apply only
    to a call that asks for the fallback by name.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: Backend calls, at most: every retry, fallback and schema repair counts one.
    attempts: int | None = Field(default=None, ge=1)
    #: Wall time from the call's start, in seconds. An attempt still running when it passes is
    #: cut, and a wait for a retry that would pass it is not started.
    seconds: float | None = Field(default=None, gt=0)
    #: Tokens reported (input and output), summed over the call's backend calls. Checked
    #: between calls, so the call that crosses it completes; a failed call reports none. A
    #: bound on tokens, not on spend, kept as it is (owner ruling 2026-10-22).
    tokens: int | None = Field(default=None, ge=1)


class CallBound(BaseModel):
    """The most one logical call on a row can cost, as ``hardline check`` shows it: what its
    chain allows, lowered by the row's ``limits`` where they are set. ``None`` is no bound:
    with ``limits.seconds`` unset, each backend call is bounded only per phase (``timeout_s``)
    and every wait only by the backoff's caps; with ``limits.tokens`` unset, nothing bounds
    tokens but each call's ``max_tokens``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: Backend calls a ``complete`` can make: the sum over the chain of (retries + 1), or
    #: ``limits.attempts`` when lower.
    complete_calls: int
    #: Backend calls an ``extract`` can make: that sum, plus for each schema repair the
    #: (retries + 1) of the chain's most-retried row, since a repair goes on from the row
    #: that answered; or ``limits.attempts`` when lower.
    extract_calls: int
    #: ``limits.seconds``, or None.
    seconds: float | None = None
    #: ``limits.tokens``, or None.
    tokens: int | None = None


class Endpoint(BaseModel):
    """A registry row as a backend sees it: where one attempt is sent, and how.

    It is what the ``ModelBackend`` port hands a backend, where the whole ``ModelSpec`` would
    show it the runtime's policy (``retries``, ``fallbacks``, ``limits``), the row's ``family``
    and where its key lives, none of which one attempt needs and any of which a backend could
    come to depend on. The key itself is resolved by the runtime and handed to each call.
    ``ModelSpec.endpoint()`` makes one.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: The registry row's name, for messages and errors.
    name: str = Field(pattern=_SLUG)
    #: The backend's entry-point name, for messages and errors.
    backend: str = Field(pattern=_SLUG)
    model: str = Field(min_length=1)
    provider: str | None = Field(default=None, pattern=_SLUG)
    base_url: str | None = None
    proxy: str | None = None
    timeout_s: float = Field(default=120.0, gt=0.0)
    structured: StructuredMode = "prompt"
    options: dict[str, Any] = {}
    #: Whether the row names a key reference. A backend that cannot run without a key says so
    #: at composition; the reference itself stays with the runtime.
    has_key: bool = False

    @property
    def shown_base_url(self) -> str | None:
        """``base_url`` for a message: a password in it masked (:func:`shown_url`)."""
        return shown_url(self.base_url)

    @property
    def provider_name(self) -> str:
        """Who serves this row: its ``provider``, else the backend's entry-point name, which for
        an OpenAI-compatible backend says the protocol, not the server. What telemetry calls
        ``gen_ai.provider.name`` and what ``Completion.provider`` says."""
        return self.provider or self.backend


class ModelSpec(BaseModel):
    """One registry row: a model is configuration, not a class.

    ``family`` is required and never inferred from the model id. It is the field an
    evaluation harness reads to decide whether a verifier is out of family, and a guessed
    family is worse than none.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(pattern=_SLUG)
    backend: str = Field(pattern=_SLUG)
    model: str = Field(min_length=1)
    family: str = Field(pattern=_SLUG)
    #: Who serves this row, as the GenAI conventions name providers (``openai``, ``ollama``,
    #: ``gcp.gemini``): what telemetry calls it. ``None``: the backend's name stands in, which
    #: for an OpenAI-compatible backend says the protocol, not which server answered.
    provider: str | None = Field(default=None, pattern=_SLUG)
    base_url: str | None = None
    #: An http:// or https:// proxy every request of this row goes through. Nothing in the
    #: environment (``HTTPS_PROXY``) is read: a row with no ``proxy`` connects directly.
    proxy: str | None = None
    api_key: str | None = None
    local: bool = False
    structured: StructuredMode = "prompt"
    max_tokens: int = Field(default=1024, gt=0)
    temperature: float | None = Field(default=None, ge=0.0)
    timeout_s: float = Field(default=120.0, gt=0.0)
    #: Retries of a *transient* failure (rate limit, timeout, unavailable) on this model,
    #: with exponential backoff and jitter, honouring a provider's Retry-After.
    retries: int = Field(default=2, ge=0, le=10)
    #: How many times ``extract`` on this row shows the model its invalid reply and asks again,
    #: each repair a logical call of its own, retries and fallbacks included. Like ``limits``,
    #: the row asked for sets it, whichever row of its chain answers.
    schema_retries: int = Field(default=1, ge=0, le=10)
    #: Registry names tried in order once this model's retries are exhausted on a transient
    #: failure. Never on a bad key or a malformed request — those are faults to fix, and
    #: another model would hide them. The Completion names the model that answered.
    fallbacks: tuple[str, ...] = ()
    #: Bounds on a call that asks for this row, across its retries, fallbacks and repairs.
    limits: CallLimits = CallLimits()
    options: dict[str, Any] = {}

    def shown(self) -> dict[str, Any]:
        """The row as hardline lists it: its JSON values without ``api_key``, a password in
        ``base_url`` or ``proxy`` masked (:func:`shown_url`)."""
        row = self.model_dump(mode="json", exclude={"api_key"})
        return {**row, "base_url": shown_url(self.base_url), "proxy": shown_url(self.proxy)}

    def endpoint(self) -> Endpoint:
        """This row as a backend sees it: what one attempt needs, and nothing of the runtime's
        policy or where the key lives."""
        return Endpoint(
            name=self.name,
            backend=self.backend,
            model=self.model,
            provider=self.provider,
            base_url=self.base_url,
            proxy=self.proxy,
            timeout_s=self.timeout_s,
            structured=self.structured,
            options=self.options,
            has_key=self.api_key is not None,
        )

    @field_validator("api_key")
    @classmethod
    def _secret_is_a_reference(cls, value: str | None) -> str | None:
        # A key written inline in a config file ends up in version control. Only a
        # reference to where the key lives is accepted.
        if value is not None and not value.startswith(_SECRET_SCHEMES):
            raise ValueError(
                "api_key must be a reference, not a key: use 'env:VAR_NAME' or 'file:~/path/to/key'"
            )
        return value

    @field_validator("fallbacks")
    @classmethod
    def _fallbacks_are_distinct(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        # A repeated fallback would be asked again in full after it had just failed.
        repeated = sorted({name for name in value if value.count(name) > 1})
        if repeated:
            raise ValueError(f"names {', '.join(map(repr, repeated))} more than once")
        return value


class Request(BaseModel):
    """What the runtime hands a backend for one attempt."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    messages: tuple[Message, ...] = Field(min_length=1)
    json_schema: dict[str, Any] | None = None
    max_tokens: int = Field(gt=0)
    temperature: float | None = Field(default=None, ge=0.0)
    #: The tools the model may ask to call; none by default.
    tools: tuple[ToolSpec, ...] = ()


class Usage(BaseModel):
    """Tokens one call (or a sum of calls) cost. Cache fields are 0 where unreported.

    ``input_tokens`` is every input token, the ones read from and written to the provider's
    cache included, on every backend: the GenAI semantic conventions' meaning for
    ``gen_ai.usage.input_tokens``, whose cache counts "SHOULD be included" in it. The two cache
    fields say how many of ``input_tokens`` the cache served or took, and are never added to it
    again. A backend whose provider reports them apart (Anthropic's Messages API) adds them in.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: Every input token, the cache's included.
    input_tokens: int = 0
    output_tokens: int = 0
    #: Of ``input_tokens``, those served from the provider's prompt cache.
    cache_read_tokens: int = 0
    #: Of ``input_tokens``, those written to the provider's prompt cache.
    cache_write_tokens: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_tokens=self.cache_read_tokens + other.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens + other.cache_write_tokens,
        )


class RawCompletion(BaseModel):
    """What a backend returns for one attempt. The port's declared output shape."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    model: str
    usage: Usage = Usage()
    request_id: str | None = None
    #: None when the provider did not say.
    finish_reason: FinishReason | None = None
    #: The provider's own value (``finish_reason``, ``stop_reason``), verbatim.
    native_finish_reason: str | None = None
    #: What the model said when it refused, when the provider marks a refusal; else None.
    refusal: str | None = None
    #: The calls the model asked for, in order; none when no tools were offered.
    tool_calls: tuple[ToolCall, ...] = ()


class RequestParams(BaseModel):
    """What was sent to the model that answered, after its row's defaults were applied."""

    model_config = _RECORD

    max_tokens: int
    #: The temperature sent; ``provider_default`` when neither the call nor the row set one, so
    #: none was sent and the provider's own default applied.
    temperature: float | Literal["provider_default"]
    #: How structured output was asked for; None for a plain completion.
    structured: StructuredMode | None
    #: The names of the tools offered; none for a call that offered none.
    tools: tuple[str, ...] = ()


class Attempt(BaseModel):
    """One backend call made for a logical call: a retry, a fallback or a schema attempt."""

    model_config = _RECORD

    #: The registry row asked.
    name: str
    #: Why the call failed; None for a call that answered.
    reason: Reason | None = None
    #: What the provider reported. A failed call reports none, so it costs nothing here.
    usage: Usage | None = None
    latency_ms: int


class RowRecord(BaseModel):
    """The registry row that answered, as it was configured.

    ``digest`` is that of the row's whole spec (``ModelSpec.model_dump(mode="json")``); see
    ``domain/digests.py``. ``rungs`` names, for every field of the row but its name, where its
    value came from: the tier that set it, a file with how it was found (``cwd
    ./hardline.yaml``) or a host's section, by the label the host gave it (matrix's
    ``matrix models``); ``default of backend <name>``
    for a location the backend supplied; or ``default`` when no tier set it.
    """

    model_config = _RECORD

    digest: str
    rungs: dict[str, str] = {}


class CallRecord(BaseModel):
    """How hardline made a call: what only hardline knows, ``hardline.v1.call``.

    Every backend call made, the retries and fallbacks they cost, what the answering row was
    sent, and the row as it was configured. A caller that ledgers a call stores this document
    whole, under its type URL, beside the reply's own facts; it never needs to ask hardline
    again.

    **How it grows.** What hardline records of a call changes more often than what a reply says,
    so it grows here, not in the reply. A minor release may add a key, each with a default, to
    this record or a part of it (``params``, ``attempt_log``, ``row``), and none is removed or
    renamed while ``type_url`` is ``hardline.v1.call``. A reader ignores a key it does not know,
    and refuses another major's ``type_url``: a record written by a newer 0.x reads in an older
    one, without its new keys.
    """

    model_config = _RECORD

    type_url: Literal["hardline.v1.call"] = CALL_TYPE_URL
    #: The entry-point name of the backend that answered.
    backend: str
    #: Schema attempts: 1 for a plain completion; up to 1 + the row's ``schema_retries`` for
    #: ``extract``.
    attempts: int
    #: Transient-failure retries spent across all attempts and rows.
    retries: int
    #: The row asked for, when a fallback answered; None when the row asked for answered.
    fallback_from: str | None
    #: What was sent to the row that answered.
    params: RequestParams
    #: Every backend call made, in order, with why each failed.
    attempt_log: tuple[Attempt, ...]
    #: The digest of the turns the answering call was sent: for ``extract``, the schema
    #: instruction and any repair turns included. See ``domain/digests.py``.
    turns_digest: str
    #: The registry row that answered, its digest and where each of its values came from.
    row: RowRecord


class Completion(BaseModel):
    """What a caller gets back: the reply, in terms any model runtime can state, and the record
    of how hardline made the call.

    ``name``, ``family``, ``model`` and ``provider`` describe the model that **answered**. When
    a fallback answered, ``record.fallback_from`` names the model that was asked for: the family
    may differ, and an out-of-family judgement must use the one that answered.

    A reply that is not a whole answer never looks like one. ``finish_reason`` is ``stop``
    only when the provider said the model ended its turn; a reply cut at ``max_tokens`` is
    ``length``, a refusal is ``refusal`` with ``refusal`` set, a withheld one
    ``content_filter``. ``answered`` is true only for a whole answer, and is what to check
    before taking ``text`` as one; it is in the JSON, derived, and JSON whose ``answered``
    contradicts its other fields is refused. A reply that asks for tools (``tool_call``, with
    ``tool_calls``) is a whole answer when the call offered tools, and only then.

    **Who upgrades first.** A Completion's JSON validates back into a Completion, and refuses a
    key it does not know (``extra="forbid"``). A minor release of hardline may add keys, each with
    a default; none is removed or renamed while ``type_url`` is ``hardline.v2.completion``. So a
    reader of stored Completion JSON upgrades first: it installs the newer hardline before any
    writer does, or it reads the JSON as a mapping rather than through this model. A key added
    to ``record`` is not one of these: :class:`CallRecord` ignores what it does not know.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    type_url: Literal["hardline.v2.completion"] = COMPLETION_TYPE_URL
    #: The registry row that answered.
    name: str
    family: str
    #: The model id the provider said answered, else the row's.
    model: str
    #: Who served the row: its ``provider``, else its backend's entry-point name.
    provider: str
    #: Whether the row that answered runs on the operator's machine.
    local: bool
    text: str
    #: The calls the model asked for, in order: the caller runs them. None asked for, none here.
    tool_calls: tuple[ToolCall, ...]
    #: Why the answering reply ended; see the class docstring. None when the provider did not say.
    finish_reason: FinishReason | None
    #: The provider's own value, verbatim.
    native_finish_reason: str | None
    #: What the model said when it refused; None when it did not refuse.
    refusal: str | None
    #: Summed over every backend call that reported usage: each of ``record.attempt_log``. A
    #: failed call reports none (the provider sends usage with an answer), so it adds nothing.
    usage: Usage
    #: The provider's id for the answer.
    request_id: str | None
    #: Wall time of the whole logical call, retries, fallbacks and repairs included.
    latency_ms: int
    record: CallRecord

    @computed_field  # type: ignore[prop-decorator]  # pydantic's documented form
    @property
    def answered(self) -> bool:
        """A whole answer: the model ended its turn, did not refuse, and said something; or,
        when the call offered tools, it asked for one or more of them.

        False for a reply cut at ``max_tokens``, refused, withheld, empty, one whose provider
        did not say why it ended, and one that ended on a tool call no tool was offered for.
        """
        if self.refusal is not None:
            return False
        asked = bool(self.record.params.tools) and bool(self.tool_calls)
        if self.finish_reason == "stop":
            return bool(self.text) or asked
        return self.finish_reason == "tool_call" and asked

    @model_validator(mode="wrap")
    @classmethod
    def _answered_is_derived(
        cls, data: Any, handler: ModelWrapValidatorHandler[Completion]
    ) -> Completion:
        # ``answered`` is written to JSON but derived, never stored: read back, it is set aside,
        # and a document claiming otherwise than its own fields is refused rather than believed.
        claimed = None
        if isinstance(data, dict) and "answered" in data:
            data = dict(data)
            claimed = data.pop("answered")
        completion = handler(data)
        if claimed is not None and claimed != completion.answered:
            raise ValueError(
                f"answered is {claimed!r}, but the reply's own fields make it "
                f"{completion.answered!r}; it is derived from them, not set"
            )
        return completion


class Problem(BaseModel):
    """One thing wrong with a configuration, or worth a warning about it.

    The problem record the capability CLIs share (``components/capabilities/error-envelope.json``
    in the workspace): ``path`` is the offending key, dotted from the document root
    (``models.a.fallbacks``); ``kind`` is a kind the tools share (``unknown_key``,
    ``invalid_value``, ...) or one of hardline's own (``shared_fate``); ``source`` is the tier
    the key came from, when known.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str
    kind: str
    message: str
    fix: str | None = None
    allowed: tuple[str, ...] = ()
    got: str | int | float | bool | None = None
    source: str | None = None


class AttemptFailed(BaseModel):
    """A backend call of a logical call failed. ``retry_in_s`` is the wait before the same row
    is asked again; None when it will not be: the call falls back, or fails."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    #: The row the logical call asked for.
    requested: str
    attempt: Attempt
    retry_in_s: float | None = None


class FellBack(BaseModel):
    """Row ``name`` spent its retries on a transient failure, and the call asks ``to`` next."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    requested: str
    name: str
    to: str
    reason: Reason


class Answered(BaseModel):
    """A logical call answered: ``completion`` is what its caller gets, record and all."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    requested: str
    completion: Completion


#: What a ``CallObserver`` is told about a logical call. An observer ignores a kind it does not
#: know, so a new kind of event breaks none.
CallEvent = AttemptFailed | FellBack | Answered


@dataclass(frozen=True)
class Structured[T: BaseModel]:
    """A validated object plus the completion that produced it."""

    value: T
    completion: Completion
