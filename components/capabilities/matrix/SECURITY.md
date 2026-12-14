# Security — matrix

matrix composes agents and runs components. It holds no secrets of its own and opens no
listening socket, but it is the package that **decides how much authority an agent session
gets**. That makes its defaults and its config validation, not its code paths, the
interesting surface.

Audience: anyone embedding matrix, and anyone reviewing a config that reaches it.

## Blast radius

A `claude-sdk` runtime launches a Claude Agent SDK session as a subprocess. Inside that
session the agent may read and write files, run commands, and reach the network — bounded by
the runtime's `permission_mode` and `cwd` and by the definition's `tools`.

A `pydantic-ai` runtime runs an agent session in this process. Its tools are Python functions
the runtime's config names (`tools: {name: module:function}`). Building the runtime (and so
`compose`, `matrix check`, `plan` and `agents`) only locates each module on the import path,
without running it or its packages; a module is imported, and so run, when a session first
offers its tool, and the function is called when the model asks. Each runs with the whole
authority of the process, and
no permission mode stands between the model's request and the call. **So naming a tool in
config is a code-execution grant**, accepted as such (owner ruling 2026-10-22): review a
config that names tools as you would the code it names. The model chooses the
arguments; a function sees them validated against its own typed parameters, and nothing more.
A definition's `tools` narrow the set (`[]` is none), never widen it. Every model call is made
on the model runtime its `model_runtime` names, so where the conversation goes, tool results
included, is decided by that runtime's config, as for a model call.

A model runtime makes one model call and carries no local authority: it runs no tools and no
agent can be bound to it. Where its data goes is decided by its config. For `hardline`:

- **`models` decides where prompts go.** It is a hardline registry: each row's `base_url`
  receives every prompt a model step, a `pydantic-ai` session or a judge sends on it, tool
  results included. A config that reaches matrix from a directory you did not write (the
  config tiers, below) can name one. Review it like one.
- **Unset, hardline reads its own tiers** (`~/.hardline/config.yaml`, `./hardline.yaml`,
  `$HARDLINE_CONFIG`): the working directory's `hardline.yaml` is read unasked, as
  `./matrix.yaml` is.
- **Keys are references, never values.** A row's `api_key` is `env:` or `file:`, resolved by
  hardline at the call. The runtime's `resolved` (in the reuse fingerprint) leaves it out; the
  plan shows the reference as the config wrote it, never what it resolves to.
- **What is recorded.** hardline's record of a call (`hardline.v1.call`) and what a failed call
  carried (`matrix.v1.model-runtime.hardline.failed-call`) go into the session table:
  attempts, the row's digest and where each of its values came from, the turns' digest. No
  prompt or reply text is in either document.

The adapter adds no network client and reads no credential: every call is a hardline call, and
[hardline's security notes](../hardline/SECURITY.md) cover where a prompt goes and how a key
is read.

## Trust boundaries

### 1. Config → agent authority

`compose` builds agent runtimes from `matrix.agent_runtimes.<name>` and model runtimes from
`matrix.model_runtimes.<name>`, and binds agents from `matrix.agents.<name>`. Every authority-bearing value — `permission_mode`, `cwd`,
`setting_sources`, `plugins`, `skills`, inline subagents (`agents`, each with its own prompt
and tools), a `pydantic-ai` runtime's `tools` (each a module imported, and so run, when a
session first offers it; located, not run, when the runtime is built), a definition's
`tools` — arrives from config: a `matrix:`
section, an ix `experiment.yaml`, a markdown agent file.

**A matrix config file, and every agent file in a `definitions` directory, is a capability
grant. Review them like one.**

What constrains it: each runtime's options are validated through the config model it registered
with, with unknown keys rejected. `permission_mode` is a `Literal`, so an
unrecognised mode fails at composition naming the legal set. Selecting `bypassPermissions`
or `dontAsk` is a `permissive` warning in every document the `matrix` command prints, and is
logged at WARNING on `matrix.runtime` once per process, so a permissive run is visible in the
output, not only in the config. Relative plugin paths are resolved against the runtime's `cwd`, never the process's.

What does not constrain it: nothing restricts `cwd`. A config naming `cwd: /` gets `/`.

**The working directory is an ambient route to that grant.** Every `matrix` command, and every
tool built on matrix, reads `./matrix.yaml` and `./<tool>.yaml` from the directory it runs in
(tiers 3 and 4), unasked, and merges them over the user's own tiers; `$MATRIX_CONFIG` and
`$<TOOL>_CONFIG` add files from the environment (tiers 5 and 6). So running in a checkout you
did not write gives that checkout's config its authority: a `permission_mode`, `plugins` and
`skills` for a session, a model runtime's registry row whose `base_url` receives every prompt
a model step sends, a store `root` where the record is written, observers, and `definitions` directories
whose agent files carry prompts and tools. In an untrusted directory, read
`matrix config --sources` first: it lists every file consulted. `matrix run CONFIG --only`
reads the named files alone, without the tiers.

### 2. Ambient environment → session behaviour

The `claude-sdk` runtime does not touch `os.environ`. It used to pop `CLAUDECODE` for the
duration of a call (M-3); the installed SDK (`claude-agent-sdk >= 0.1.51`) now strips
`CLAUDECODE` from the child's own environment itself, so the runtime has nothing left to do
there — see M-3, fixed.

When OpenTelemetry is active, the runtime hands the CLI the trace context current when a
session starts (`TRACEPARENT`, `TRACESTATE`) through the SDK's `env` option, for that child
only: trace and span ids and the propagators' state, no content. With no span current it hands
nothing, and the child inherits whatever the process's own environment holds.

`setting_sources: []` is the hermetic setting — no ambient `~/.claude` or project plugin
config leaks into the subprocess. Any evaluation that claims reproducibility should set it.

### 3. Declared kinds

Each component receives `Inputs` holding only the rows of the kinds it requires, never the
run's Construct, and a row of a kind it does not provide, or one that fails its kind's schema,
raises `ContractError`. This is a correctness boundary, not a trust boundary: a component is
in-process Python and can reach anything the process can.

### 4. Events → an OpenTelemetry endpoint

When the `OTEL_*` variables ask for export, every run gets the `otel` observer, and its spans
go to whatever endpoint the environment names. So what a span carries leaves the machine.

By default a span carries no content: the GenAI conventions' attributes (agent, model,
provider, token counts, tool name and call id), matrix's statuses, reasons, error kinds,
counts, times and ids, and the numbers and booleans a component passes to `ctx.span`. It does
not carry an agent's task, a tool call's arguments, any error message (as an attribute or as
the span's status description), or a component's string fields. `error.type` is always set on a failure.

A `pydantic-ai` session adds no span of pydantic-ai's own. Its instrumentation records prompts,
replies and tool arguments once anything in the process turns it on for every agent
(`Agent.instrument_all()`), so the runtime switches it off on each agent it builds; its model
runtime's own spans (hardline's `chat` spans carry no content) and the session's `invoke_agent`
trace it instead.

Content leaves only when the config asks: `observers: [{type: otel, capture_content: true}]`.
That config is a grant to send prompts to the collector; review it like one. A `ctx.measure`'s
attributes are exported as the component gives them.

The local sinks are not filtered: the `jsonl` observer and a run's `events.jsonl` carry each
task and error message as emitted. The run's record holds content too: a reply row keeps the
task or prompt as sent, and so does the session row of a session or call that failed or was
cancelled (owner ruling 2026-10-22). Nothing exports the record; whoever can read the store's
root can read it.

## Findings

### M-1 — `permission_mode` defaulted to `bypassPermissions` (fixed 2026-08-17)

The Claude adapter took `permission_mode: str = "bypassPermissions"` and no caller overrode
it, so every agent-backed component ran with permissions bypassed — a decision made by a
constant rather than by configuration. Now `"default"`; bypass must be requested explicitly
and is logged at WARNING.

### M-2 — an empty tool list granted the full toolset (fixed 2026-09-24)

The Claude adapter passed `tools=self._allowed_tools or None`. `[]` — the value meaning *no
tools* — is falsy, so it collapsed to `None`, which the SDK reads as *the default toolset*.
An agent configured with no tools was given all of them.

Fixed: `AgentDefinition.tools` distinguishes `None` (runtime default) from `()` (no tools),
and the runtime passes `()` as `[]`, which the installed SDK (0.2.139) documents as "disable
all built-in tools". Regression tests: `test_claude_runtime.py::TestToolsNeverFailOpen`.

### M-3 — `CLAUDECODE` is mutated process-wide (fixed 2026-10-02)

The runtime used to pop `CLAUDECODE` from `os.environ` for the duration of a call, so
concurrent `claude-sdk` runs in one process raced on the variable. Closed: `claude-agent-sdk
>= 0.1.51` (the first release that strips `CLAUDECODE` from the child's own environment
itself, bisected against PyPI wheels) makes the mutation unnecessary, and the runtime no
longer touches `os.environ` at all. Concurrent `claude-sdk` runs in one process are safe
with that SDK version installed.

### M-4 — every event field was a span attribute (fixed 2026-10-22)

The `otel` observer copied every plain event field into span attributes: each agent's task as
`matrix.task`, error messages as `matrix.error` and as the span's status description, and
every field a component passed to `ctx.span`. Attached by the `OTEL_*` variables alone, it
sent prompts to the collector with nothing in the config saying so. Fixed: span attributes
come from an allowlist, and content needs `capture_content`. Regression tests:
`test_otel_observer.py::test_no_content_leaves_on_a_span_by_default` and
`::test_content_leaves_on_a_span_only_when_asked_for`.

## Not covered

- matrix does not sandbox agent sessions. Isolation is the caller's job — a container, a
  scratch `cwd`, or a definition with `tools: []`.
- matrix does not redact agent output. An agent that reads a secret and prints it puts that
  secret in an `AgentResponse`, which is recorded as a row and written to the run's store.
- Entry-point discovery (`matrix.extensions`) imports every installed extension at
  composition. Installing a package is trusting it.
- An extension's origin, which owns its namespace, is its top-level package, accepted only
  when the installed metadata shows the declaring distribution alone installs that package.
  The check is bound to the file an import of the package would run: the declaring
  distribution's record must list that file, directly where the distribution is installed, or
  its plain `.pth` must list the directory holding it. It stops one installed package from
  registering under another's name by pointing its entry point into it, by recording other
  files under its name, or by shadowing it from a nested directory. A package whose name is not lowercase is refused, since its
  origin would be another package's, and the declaring distribution is matched by its name
  as its metadata spells it. It does not make an installed package safe, and three things
  remain. A distribution that records the very file
  another installed (it overwrote it, or says it did) leaves that package with two installers,
  and its extensions refused: a denial, not a takeover. A distribution whose plain `.pth`
  lists a directory holding a copy of an editable package, ahead of the real one on the path,
  is taken for that package's installer, because its copy is what every import in the process
  already runs. And an import hook (`sys.meta_path`) can answer for any name; the check reads
  what the import system reports and does not look behind it.

## Reporting

Report a vulnerability as the repository's [SECURITY.md](../../../SECURITY.md) says. It
covers every package in this repository, this one included.
