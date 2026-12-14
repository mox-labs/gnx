# Using hardline

How to configure models, make calls, read what a call returns, and extend hardline with a
backend. The [README](../README.md) has the install and a first call;
[CONTRACT.md](../CONTRACT.md) says how far each surface is promised.

## Configure

A model is a **registry row**: a name, the backend that speaks to it, the model id, its
family. Rows live in config files, and hardline reads three of them, its **tiers**, lowest
first, merging field by field:

| tier | file | found through |
|---|---|---|
| `user` | `~/.hardline/config.yaml` | your home directory |
| `cwd` | `./hardline.yaml` | the working directory |
| `$HARDLINE_CONFIG` | the file it names; it must exist | the environment |

Each tier is named with how it was found wherever it is named: in errors, in
`hardline check`, and in each row's record. A host can hand hardline a registry of its own
instead (the `models` of matrix's `hardline` runtime, [below](#another-host)).

```yaml
default: qwen3-8b
models:
  offline:                               # no server, no key: replies from config
    backend: mock
    model: echo
    family: mock
    options: {default: "a canned reply"}
  qwen:                                  # ollama, serving qwen3:8b on its default port
    backend: openai-compat
    base_url: http://127.0.0.1:11434/v1
    model: qwen3:8b
    family: qwen
    provider: ollama
    local: true
  qwen3-8b:                              # a local model: mlx_lm.server speaks the OpenAI protocol
    backend: openai-compat
    base_url: http://127.0.0.1:8080/v1
    model: mlx-community/Qwen3-8B-4bit
    family: qwen                          # required; never inferred
    local: true
  gemini-flash:
    backend: openai-compat
    base_url: https://generativelanguage.googleapis.com/v1beta/openai/
    model: gemini-2.5-flash
    family: gemini
    api_key: env:GEMINI_API_KEY          # a reference; a literal key is rejected
    structured: json_object
  haiku:
    backend: anthropic
    model: claude-haiku-4-5-20251001
    family: claude
    api_key: file:~/.secrets/claude-api
```

| field | what it holds |
|---|---|
| `backend`, `model`, `family` | required: the backend's entry-point name, the provider's model id, the family that answers (never inferred) |
| `provider` | who serves the row, as the GenAI conventions name providers (`openai`, `ollama`); unset, the backend's name |
| `base_url` | where the row sends; unset, the backend's default |
| `proxy` | an http(s) proxy, with no credentials in it |
| `api_key` | a reference, `env:NAME` or `file:PATH`; a literal key is rejected |
| `local` | the row is a server on this machine |
| `structured` | how `extract` asks for structure: `prompt`, `json_object` or `json_schema` |
| `max_tokens`, `temperature`, `timeout_s` | the call's defaults; `timeout_s` bounds each phase (connecting, sending, each read) |
| `retries` | transient failures only, default 2, full-jitter backoff, honouring a provider's Retry-After. `retries: 0` on a local row fails at once while you develop |
| `schema_retries` | the repairs `extract` makes on the row, default 1 |
| `fallbacks` | distinct registry names, tried once retries are spent |
| `limits` | bounds on a whole call, below |
| `options` | the backend's own; see [built-in backends](#built-in-backends) |

**A call has its own bound.** One `complete` can make the sum over its chain of (`retries` + 1)
backend calls, and one `extract` that much plus, for each of the row's `schema_retries` repairs,
(`retries` + 1) of the chain's most-retried row, each paid for in tokens; `timeout_s` bounds each phase of one
(connecting, sending, each read), not the call as a whole. `limits` bounds the whole call, every
retry, fallback and repair included, and is unset by default (owner ruling 2026-10-22):
`hardline check` shows each row's worst case, its limits applied:

```yaml
models:
  haiku:
    # ... the row's other fields
    limits:
      attempts: 4      # backend calls, at most
      seconds: 300     # wall time from the call's start; a running attempt is cut when it passes
      tokens: 20000    # input + output tokens reported, checked between calls
```

`tokens` bounds tokens, not spend, and the call that crosses it completes; it is kept as it is
(owner ruling 2026-10-22).

The row asked for sets the bounds; a fallback's own `limits` apply only when it is asked for by
name. A call a limit stops raises what it would have raised anyway, with `limit` set to the bound
that stopped it (`attempts`, `seconds` or `tokens`): a `BackendError` with the last failure's
reason (`timeout` when a running attempt was cut), or, between schema repairs, a `SchemaError`.

**Where a row sends is in the row.** A row with no `base_url` is given its backend's default
when the runtime is composed (`https://api.openai.com/v1`, `https://api.anthropic.com`), so
`hardline models` shows it and a call's record names it. Nothing is read from the environment
to decide it: not `OPENAI_BASE_URL`, `ANTHROPIC_BASE_URL` or `OPENAI_ORG_ID`, nor a proxy
(`HTTPS_PROXY` and the like) or certificate variable (`SSL_CERT_FILE`). A row behind a proxy
names it (`proxy: http://proxy.internal:3128`). TLS is verified against the operating system's
trust store, the hop to an `https://` proxy included. A redirect is never followed, since following it would send the row's key along:
it is a config error (exit 3) whose fix says where to point `base_url`.

A bad row fails at composition, naming the file and the key path:

```
hardline: error (config): invalid model registry:
  cwd …/hardline.yaml: models.qwen3-8b.family: Field required
  cwd …/hardline.yaml: models.qwen3-8b.famly: Extra inputs are not permitted
hardline: fix: correct the file and key the message names (each in `error.problems`), then run `hardline check`
```

So does a row its backend cannot serve: an option the backend does not read or a bad value for
one, a `base_url` that is not an http(s) URL, an `anthropic` row with no `api_key`. `hardline
check` exits 0 only when no row would fail that way, and every key reference resolves.

### Another host

Another composition root wires hardline from a section of its own config, instead of the
tiers:

```python
rt = build_runtime(config=ix_config["models"], label="ix.yaml#models")
```

## Calls

`complete` returns the reply as text; `extract` returns it validated as a pydantic model. The
README's [from Python](../README.md#from-python) runs both offline. On any row:

```python
c = await rt.complete("qwen3-8b", "Summarise in one line: ...")
c.text, c.family, c.usage, c.latency_ms

s = await rt.extract("haiku", "Is this claim supported? ...", output=Verdict)
s.value  # a validated Verdict
s.completion  # the Completion that produced it, attempts included
```

`extract` states the schema in an instruction (and hands it to the provider when the row's
`structured` mode allows), validates the reply, and on failure shows the model its own reply
and the validation error, as many times as the row's `schema_retries` (once by default), before
raising `SchemaError`; the row asked for sets the count, whichever row of its chain answers; an empty reply, which has nothing to
show, is followed by a turn saying it was empty instead. The repair is sent to the row that
answered, never back to a row before it in the fallback chain that has just failed. Each JSON value in the reply is
tried in turn, so bracketed prose before the answer ("see [1]") does not hide it. A provider's
"structured" mode is an optimisation; validation here is the guarantee.

### What a call returns

`complete` returns whatever the provider sent, and says what it is. A reply cut at
`max_tokens`, refused, withheld by the provider or empty is never raised and never looks like a
whole answer:

```python
c = await rt.complete("haiku", "...")
if not c.answered:  # the model ended its turn, did not refuse, and said something
    why = c.finish_reason  # length, content_filter, refusal, tool_call, other, or None
    said = c.refusal  # what the model said when it refused
```

A reply that asks for tools is a whole answer when the call offered them, and only then (see
[Tools](#tools)). `finish_reason` is one vocabulary across providers; `native_finish_reason`
keeps the provider's own value.

A `Completion` is two documents. The reply, `hardline.v2.completion`, says what any model
runtime can say of a call:

| field | what it holds |
|---|---|
| `name`, `family`, `model`, `provider`, `local` | the row that **answered**, and who served it: its `provider`, else its backend's name |
| `text`, `tool_calls` | what the model said, and the calls it asked for, in order: each `id`, `name` and `arguments` (the JSON text the model wrote). Empty when it asked for none |
| `finish_reason`, `native_finish_reason`, `refusal`, `answered` | why the reply ended, in hardline's vocabulary and the provider's; what it said when it refused; whether it is a whole answer, derived from these |
| `usage` | the sum of the usage in `record.attempt_log`; a failed call reports none, so it adds nothing. `input_tokens` is every input token, the cache's included, on every backend; `cache_read_tokens` and `cache_write_tokens` say how many of them the provider's cache served or took |
| `request_id`, `latency_ms` | the provider's id for the answer; the wall time of the whole call |

Its `record`, `hardline.v1.call`, is how hardline made the call, which only hardline knows:

| field | what it holds |
|---|---|
| `backend` | the entry-point name of the backend that answered |
| `fallback_from` | the row asked for, when a fallback answered |
| `attempts`, `retries` | schema attempts; transient retries |
| `params` | what the answering row was sent: `max_tokens`, `temperature` (`provider_default` when none was sent), the structured mode (`None` for `complete`), the names of the `tools` offered |
| `attempt_log` | every backend call, in order: the row asked, why it failed (`None` for the answer), the usage it reported, its latency |
| `turns_digest` | the digest of the turns the answering call was sent, `extract`'s schema instruction and repair turns included |
| `row` | the answering row's digest, and for every field of the row, where its value came from: the tier that set it (`cwd ./hardline.yaml`, or a host's label for its section, as `matrix models`), `default of backend openai-compat`, or `default` |

The two grow apart. The reply refuses a key it does not know, so a reader of stored replies
upgrades hardline before any writer does. The record ignores one, so a record a newer 0.x wrote,
with keys it added, still reads; each refuses a `type_url` of another major.

A digest is `sha256:` and the hex SHA-256 of canonical JSON (UTF-8, no whitespace, keys
sorted): of `[[role, content], ...]` for the turns, of the row's `ModelSpec` for the row. A turn
with tool parts has a third element, an object with those it has: `tool_calls` as
`[[id, name, arguments], ...]`, `tool_call_id`, `is_error`. A
reader can recompute either without hardline. A `BackendError` or `SchemaError` raised by the
runtime carries `attempt_log` and `usage` too: what the failed call cost.

A runtime's connections belong to the event loop that opened them, and are pooled within that
loop. Close them in that loop before it ends, with `async with rt:` or `await rt.aclose()`.
The runtime stays usable afterwards, so one runtime can serve several `asyncio.run` calls:

```python
async def main() -> None:
    async with rt:
        c = await rt.complete("qwen3-8b", "...")


asyncio.run(main())
asyncio.run(main())  # the same runtime: new connections in the new loop
```

A runtime called from a new loop never reuses a connection from another loop. If that other
loop ended without `aclose()`, its connections can no longer be closed. They stay open until
garbage collection, and hardline logs a warning that names the fix.

### Tools

A call may offer the model tools. hardline sends their definitions and returns the calls the
model asked for; the caller runs them, and sends each result back as a `tool` turn:

```python
from hardline import Message, ToolSpec

lookup = ToolSpec(
    name="lookup",
    description="Find a word in the dictionary.",
    parameters={"type": "object", "properties": {"word": {"type": "string"}}},
)
c = await rt.complete("haiku", "What does ossify mean?", tools=[lookup])
if c.tool_calls:  # finish_reason "tool_call": a whole answer, since tools were offered
    call = c.tool_calls[0]  # call.id, call.name, call.arguments (JSON text)
    turns = [
        Message(role="user", content="What does ossify mean?"),
        Message(role="assistant", content=c.text, tool_calls=c.tool_calls),
        Message(role="tool", tool_call_id=call.id, content="to turn into bone"),
    ]
    c = await rt.complete("haiku", turns, tools=[lookup])
```

`arguments` is the JSON text the model wrote: it may not parse, or not fit the schema, and the
caller validates it. A `tool` turn with `is_error=True` tells the model the tool failed or its
arguments were refused. Both protocols carry tools: OpenAI's `tools` and `tool_calls` with the
`tool` role, and the Messages API's `tools`, `tool_use` and `tool_result` blocks, every result
answering one assistant turn sent as one user turn.

A plain `complete` keeps its promise: a reply that ended on a tool call is not `answered` when
the call offered no tools. Every row a call with tools may reach, the fallbacks included, must
be served by a backend that can call tools, or the call is a `ConfigError` before anything is
sent; `runtime.check_tools(name)` asks the same question ahead of a call. The built-in backends
all can. The CLI offers no tools.

### Observing a call

What a call does between being asked and answering (each attempt that failed, each fallback)
is told to an observer, as it happens:

```python
from hardline import CallEvent, FellBack, build_runtime


class Fallbacks:
    def observe(self, event: CallEvent) -> None:
        if isinstance(event, FellBack):
            print(f"{event.requested}: {event.name} failed ({event.reason}); asking {event.to}")


rt = build_runtime(observer=Fallbacks())
```

The events are `AttemptFailed` (the row asked, why it failed, and `retry_in_s`, the wait before
it is asked again, or `None`), `FellBack` (`name` → `to`, and the reason) and `Answered` (the
`Completion`). An observer ignores a kind it does not know, is called on the call's own task
and must not block; one that raises is logged and ignored. With none, nothing is told: the
`Completion`'s record still carries `fallback_from` and the `attempt_log`. `build_runtime` passes one
that counts retries and fallbacks in OpenTelemetry, below, unless it is handed another.

## Telemetry

`build_runtime` records OpenTelemetry on the GenAI semantic conventions (as read at
`open-telemetry/semantic-conventions-genai` `9ffc7e0`, status Development), through the API
only: nothing is recorded until the application installs an SDK, and the library installs none.
A host hands its own providers as `build_runtime(tracer_provider=..., meter_provider=...)`.

The `hardline` command is an application, and installs the SDK from the standard `OTEL_*`
variables, as `matrix` and `ix` do (`hardline.configure_telemetry()`, for another entry point of
one's own): `OTEL_TRACES_EXPORTER` and `OTEL_METRICS_EXPORTER` (`otlp`, the default, or `console`
on stderr), OTLP over http/protobuf alone (`OTEL_EXPORTER_OTLP_PROTOCOL=grpc` is refused with a
warning, and nothing is exported over it) to the endpoint the `OTEL_EXPORTER_OTLP_*` variables
name, and
`service.name` `hardline` unless `OTEL_SERVICE_NAME` says otherwise. With none of them set,
nothing is installed. What it cannot install is a `hardline: warning:` line, and under `--json`
one of `check`'s `warnings`.

| signal | what | attributes |
|---|---|---|
| span `chat {model}`, kind CLIENT | one per backend call, under the caller's current span: a retry or a fallback is a sibling | `gen_ai.operation.name`, `gen_ai.provider.name` (the row's `provider`, else the backend's name), `gen_ai.request.model`, `.max_tokens`, `.temperature`, `gen_ai.output.type` (`json` in a structured mode), `server.address`, `server.port`, `hardline.row`; on an answer `gen_ai.response.model`, `.id`, `.finish_reasons` (the provider's own) and `gen_ai.usage.*`; on a failure `error.type` (the `BackendError` reason) and status `ERROR` |
| `gen_ai.client.inference.duration` (s) | every backend call, failed ones included | operation, provider, request and response model, server, `error.type` |
| `gen_ai.client.inference.usage.input_tokens`, `.output_tokens`, `.cache_read.input_tokens`, `.cache_write.input_tokens` | each strictly positive count a reply reports | the same, with `gen_ai.token.modality: text` |
| `hardline.retries`, `hardline.fallbacks` | each retry, and each move down a fallback chain | `hardline.row`, `hardline.fallback`, `error.type` |

hardline counts the inference tokens of the calls it makes; a host counts its own sessions,
not the model calls inside them. **No content is recorded**: no prompt, system prompt, reply,
refusal or error message, as an attribute, an event or a span status. There is no option to
record it. The names above (spans, metrics, attribute keys) are not contract and may change
without notice; that no content is recorded is.

## The `hardline` command

`hardline models [--json]` · `hardline check [--json]` ·
`hardline complete <model> "<prompt>" [--json]` · `hardline --skill` (the text an agent reads) ·
`hardline --version`. `--max-tokens` must be > 0 and `--temperature` >= 0, the same bounds as a
registry row; anything else is a usage error before a call is spent. The library holds a call's
`max_tokens` and `temperature` to the same bounds, as a `ConfigError`. Without `--json`,
`complete` prints the text, and a note on stderr when it is not a whole answer.

### Output contract

Every command that prints a result takes `--json`. The keys below are stable; new keys may be
added, none removed or renamed without a version bump. A program that validates `complete
--json` output, or stored `Completion` JSON, back into a `Completion` refuses a top-level key it
does not know, so it upgrades hardline before the program that writes the JSON does; a key added
to `record` it ignores.

| command | stdout JSON |
|---|---|
| `models --json` | `{"default": str\|null, "models": [ModelSpec without api_key, options]}`, each row's `base_url` filled |
| `check --json` | `{"ok": bool, "tiers": [{"source": str, "present": bool}], "models": [{"name", "backend", "family", "ok": bool, "problem": str\|null, "worst_case": {"complete_calls": int, "extract_calls": int, "seconds": float\|null, "tokens": int\|null}, "rungs": {field: source}}], "warnings": [problem]}`; `null` is no limit; `rungs` says where each value `models --json` shows came from, `default` where no tier set it |
| `complete --json` | the `Completion`: `type_url` (`hardline.v2.completion`), `name, family, model, provider, local, text, tool_calls, finish_reason, native_finish_reason, refusal, usage, request_id, latency_ms, record, answered`; `record` is `{type_url` (`hardline.v1.call`)`, backend, attempts, retries, fallback_from, params, attempt_log, turns_digest, row}` |

`complete --json` carries no hardline version: it is a `Completion`, and validates back into
one, which a key of the CLI's own would break. A program that ledgers the version reads
`hardline --version` (or `importlib.metadata.version("hardline")` in process).

A `problem` is the record the capability CLIs share: `{"path", "kind", "message", "fix",
"allowed", "got", "source"}`. `check` warns of a fallback that sends where its primary does
(`shared_fate`: the same backend and `base_url`), since the server going down takes both; the
row is legal, so `check` still exits 0. A library caller reads the same list as
`runtime.warnings`, and each is logged once on the `hardline` logger when the runtime is built.

`check` resolves each row's `api_key` reference and reports one that is unset or unreadable as
that row's `problem` (never the value), and exits 3. Its report is printed before the exit, so
`check --json` gives both the per-row report on stdout and the error line on stderr.

### Exit codes and errors

The codes and the error envelope are those the capability CLIs agree, in the workspace's
`exit-codes.json` and `error-envelope.json`. With `--json`, every failure, a usage error and a
defect included, is one line on stderr:

```json
{"schema": "hardline.v1.error",
 "error": {"kind": "transient", "message": "...", "fix": "...", "complete": true,
           "problems": [], "details": {"reason": "rate_limit", "retry_after": 7.0}}}
```

`fix` is always a next step that can succeed. `problems` holds one record per bad key, as
`{"path", "kind", "message", "fix", "allowed", "got", "source"}`, with `source` the tier it came
from. `details.reason` is the `BackendError` reason, with `retry_after` (the provider's hint in
seconds) and `limit` (the one of the row's `limits` that stopped the call) when set. Without
`--json`, stderr carries `hardline: error (<kind>): <message>` and the fix as prose, and what
the library logs while the command runs (a broken backend plugin, say) as `hardline: warning:`
lines; under `--json`, stderr holds the envelope and nothing else.

| exit | `kind` | meaning | raised from |
|---|---|---|---|
| 0 | `ok` | success | — |
| 1 | `unknown` | a failure hardline did not classify | `BackendError(reason="unknown")`, `ContractError`, `SchemaError`, and any exception it did not mean to raise |
| 2 | `usage` | bad flags or arguments | the command line |
| 3 | `config` | change the input | `ConfigError` (a row its backend cannot serve, a broken backend plugin the row names, a bad call argument, a redirect), `UnknownModelError`, `SecretError`, `BackendError(reason="bad_request")` |
| 5 | `transient` | retrying later may succeed | `BackendError` with `retryable` true: `rate_limit`, `timeout`, `unavailable` |
| 6 | `auth` | the provider rejected the key | `BackendError(reason="auth")` |
| 130 | `interrupted` | Ctrl-C before the command finished | — |

`hardline` has no kind of its own, so no code from 10 up. Problem kinds are the shared ones
(`yaml_syntax`, `wrong_shape`, `unknown_key`, `missing_key`, `invalid_value`, `name_unknown`)
and two of hardline's: `shared_fate` (a warning) and `secret_unresolved`.

## Extend

A backend is two members — a `structured_modes` frozenset that holds `prompt`, and an async
`complete(endpoint, request, api_key) -> RawCompletion` — and one entry point. An `Endpoint` is
the registry row as a backend sees it: `name`, `backend`, `model`, `provider`, `base_url`,
`proxy`, `timeout_s`, `structured`, `options`, and `has_key` (whether the row names a key). The
runtime's retries, fallbacks and limits, the row's family and where its key lives are not in
it; the key, resolved, is `api_key`. `ModelSpec.endpoint()` makes one. What a backend can do
beyond that is a declared protocol of its own, each exported and `runtime_checkable`. hardline
reads each with `isinstance`, once, from the backend as it was loaded, before it wraps it for
telemetry, and never reads a member by name:

- `CheckedBackend`, `check(endpoint) -> Sequence[str]`: what is wrong with a row for this
  backend, each problem starting with its key (`options.region: ...`). The runtime calls it for
  every row when it is built, so a row that would fail its first call fails composition and
  `hardline check`.
- `ClosableBackend`, `aclose()`: closes the connections opened in the running loop. A runtime's
  `aclose()` calls it.
- `LocatedBackend`, `default_base_url`: where a row that names none sends, an http(s) URL. The
  composition root writes it into the row.
- `ToolCallingBackend`, `supports_tools = True`: the backend sends a request's `tools` and its
  turns' tool parts on its wire, and returns the calls asked for as `RawCompletion.tool_calls`.
  Without it, a call that offers tools or sends tool turns to its rows is refused before
  anything is sent, so a backend written before tool calling never drops them silently.

A class attribute satisfies each (`supports_tools = True`, `default_base_url = "https://..."`):
the backend need not import hardline's classes.

`RawCompletion`'s `finish_reason`, `native_finish_reason` and `refusal` default to `None`, so a
backend that does not set them still satisfies the port's types; its replies are then never
`answered`.

hardline ships the port's requirements as a check, to run in a backend's own tests against the
installed hardline:

```python
from hardline import ModelSpec, answer_problems, backend_problems


def test_conforms() -> None:
    assert backend_problems(BedrockBackend()) == []


async def test_answers() -> None:
    spec = ModelSpec(
        name="t", backend="bedrock", model="m", family="x", base_url="http://127.0.0.1:9"
    )
    assert await answer_problems(BedrockBackend(transport=...), spec) == []
```

`backend_problems` reads the members: `structured_modes` a frozenset of known modes with
`prompt`, `complete` async, and each optional protocol a backend declares well formed, by the
same `isinstance` the runtime uses (`check` callable, `aclose` async, `supports_tools` a bool,
`default_base_url` an http(s) URL). `answer_problems` makes one call for a row the backend can serve, and requires its
`check` to accept the row and `complete` to return a `RawCompletion` with a `finish_reason`.
Each returns what is wrong, empty when nothing is.

```toml
[project.entry-points."hardline.backends"]
bedrock = "my_pkg.bedrock:BedrockBackend"
```

The entry-point name is what a registry row puts in `backend:`. hardline's own backends are
entry points too. Each is loaded on its own: one that cannot be loaded, is not a backend, or
shares its name with another fails the rows that name it, with a `ConfigError` saying why, and
no other row. hardline's own tests hold every installed backend to `backend_problems`.

## Built-in backends

| backend | protocol | default `base_url` | `options` | covers |
|---|---|---|---|---|
| `openai-compat` | OpenAI chat completions, `POST <base_url>/chat/completions` | `https://api.openai.com/v1` | `token_param`: `max_tokens` (default) or `max_completion_tokens` | mlx_lm.server, ollama, vLLM, llama.cpp, Gemini compat, OpenAI |
| `anthropic` | Anthropic Messages, `POST <base_url>/v1/messages` | `https://api.anthropic.com` | none | Claude (structured: `prompt` only; `api_key` required) |
| `mock` | none | none | `responses`, `script`, `default`, `finish_reason`, `refusal` | offline; `script` plants failures, `finish_reason` and `refusal` plant replies that are not whole answers |

A row's `timeout_s` bounds each phase of a request (connecting, sending, waiting for the reply).
A row's `retries` is the only retry policy: the HTTP transport retries nothing itself. A 429,
a 408, a 5xx and a failure to connect or to get a reply in time are transient: retried, then
fallen back from. A refused connection's fix names the row's `base_url`, since a local server
that is not running is the usual cause and no wait fixes it. Two 5xx are not transient, since no retry changes them: 501 (not implemented) and 505 (HTTP version not
supported) mean the row points somewhere that cannot serve it, and fail as `bad_request`.

## Type URLs

Each spelled `<package>.v<major>.<resource>`, as matrix, ix and recon spell theirs, and each
major moving on its own: `hardline.v2.completion`, the reply (`Completion`); `hardline.v1.call`,
the record of how hardline made the call (`CallRecord`, `Completion.record`); and
`hardline.v1.error`, the CLI's error envelope. A backend has no type URL: a registry row names
it by its entry-point name. [CONTRACT.md](../CONTRACT.md) states how far each is promised.
