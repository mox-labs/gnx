# Changelog

All notable changes to matrix. Versions follow semver; before 1.0 a minor may break.

## 0.14.0 — 2026-12-24

What matrix shared with every component is gnx's now, and matrix re-exports none of it.

### Changed

- **Import the registry, type URLs, documents and errors from gnx.**

  | was | is |
  |---|---|
  | `matrix.Registry`, `Entry`, `Extension`, `Failure` | `gnx.registry` |
  | `matrix.load_extensions`, `matrix.distribution_of` | `gnx.extensions`, `gnx.installed` |
  | `matrix.type_url`, `check_type_url`, `parse_type_url`, `is_type_url`, `TypeUrl` | `gnx.type_urls` |
  | `matrix.load`, `load_each` | `gnx.files` |
  | `matrix.Loader`, `Document`, `DocumentSource`, `BesideFile`, `Accumulate` | `gnx.config` |
  | `matrix.Problem`, `ConfigError`, `NotFoundError` | `gnx.problems`, `gnx.errors` |
  | `matrix.testing.DocumentSourceConformance` | `gnx.testing` |

- **`except matrix.MatrixError` no longer catches a config problem.** `MatrixError` is the base of
  matrix's own failures (a command, a component, a run, its store, a runtime); a refused config or
  an unknown name is gnx's `ConfigError` or `NotFoundError`. `except gnx.errors.GnxError` catches
  all of them.
- **`matrix.exit_code(error)` and `matrix.error_envelope(error)`** replace the `exit_code` property
  and `payload()` method: an error gnx raises has them too.
- **A runtime declares itself with `declares=RuntimeSpec(stand_in=...)`**, in place of
  `register(..., stand_in=True)`; `matrix.stands_in(entry)` reads it.
- **An agent runtime's config type says what its sessions do**, in a `capabilities()` method
  (`SupportsCapabilities`), in place of `register(..., capabilities=...)`;
  `matrix.agent_capabilities(entry, config)` replaces `Entry.capabilities(config)`.
- **A kind's schema is registered at the `payload-type` point like anything else**:
  `registry.register("payload-type", kind, Model)`, in place of `register_payload`.
- **`Registry()` holds none of matrix's points.** `default_registry()` declares them, before any
  extension loads, so none can take one by loading first.
- **`compose` closes the registry it is given.** Register in it first.
- `Entry.describe()` is gone: nothing used it, and `describe_extension` is what `matrix describe`
  prints.
- matrix no longer depends on PyYAML; it depends on gnx 0.4 and hardline 0.5.

## 0.13.0 — 2026-12-18

### Changed

- **Extensions register at `gnx.extensions`.** The entry-point group `matrix.extensions` is
  renamed, with no alias: an extension written for the old group changes that one line of its
  `pyproject.toml`. Until it does it registers nothing, and `matrix catalog` lists it as
  `FAILED` with that fix, without importing it.
- **An extension depends on `gnx-sdk`.** The guide no longer tells an author to depend on
  `matrix` from its git tag: beside `gnx-sdk` that installs matrix's files twice, and matrix
  then refuses every extension in them. That refusal now says what to do: uninstall each of
  the distributions it names, then install one of them again.
- **The `claude-sdk` runtime's SDK is now the `claude` extra.** `claude-agent-sdk` carries a
  Claude Code binary of some 320 MB, which a run on the `pydantic-ai`, `hardline` or `mock`
  runtime never starts, so it is no longer installed by default. Install `gnx-sdk[claude]`
  to run agents on `claude-sdk`. Without it, a config that names the runtime fails
  `matrix check`, `plan` and `run` as a `dependency_missing` config error (exit 3) whose
  `fix` is the install line. This replaces the 2026-10-22 ruling "no extras" for this one
  dependency; the pydantic-ai runtime, the hardline runtime and telemetry still come with
  matrix.

## 0.12.0 — 2026-12-14

### Security

- **A password written inside a URL of the config is no longer printed.** `matrix config` and
  the `settings` of `matrix plan` (text and `--json`) printed a runtime's options as written,
  so a hardline row's `base_url: https://user:password@host/v1` showed its password. Both now
  show the user and password of every value that is a URL as `***`; the config is loaded and
  used as written. The hardline runtime's `resolved` (public through `SupportsResolved`) is
  each row as hardline lists it (`ModelSpec.shown()`), masked the same way: it enters a
  component's fingerprint, so a run recorded with such a row is not reused by `--from` once.
  A run with such a runtime composed, its step answered by a mock, wrote the password to no
  file of its record before or after; a run that calls the row was not tried.

### Changed

- **`matrix --skill` is ordered for a config-only first use.** What matrix is for with one
  use, when not to use it, a first run, config, the commands and reading a run come before
  the errors and a component in Python. The first run is complete: the config, the input
  file, the three commands and what `matrix run` prints. The text says what a run on the
  mocks shows and what it does not, and what to ask the person before a run that calls a
  model.
- **`matrix --skill -r components` is new**: `ctx` in full, registering a component as an
  extension, the needs, runtimes and conformance suites, and matrix as a library. That text
  was in the main skill, which keeps the protocol's four rules and the example that runs.
- **The install lines name `gnx-sdk`** (`uv tool install gnx-sdk`, `uv add gnx-sdk`), not a
  git tag: the tag stood beside a `matrix --version` it did not match. The README keeps the
  from-a-tag install of matrix alone.

### Added to the skill

- `response` and `output` explained once; that `inputs: {}` with a literal prompt is a step
  that needs nothing, and what leaving `inputs` out requires; how a row fills a placeholder;
  that `--input` reads JSON values a line, with an example; that matrix has no shell or
  fixed-text step, and what to do instead; where a plan's answer is, and that no line says
  "no problems"; `writer.lock` in a run's directory (`-r running`: it is meant to stay).

## 0.11.0 — 2026-12-14

### Changed (breaking)

- **The hardline model runtime is matrix's own, and `matrix-hardline` is gone.** matrix depends
  on `hardline>=0.3.1,<0.4` and registers the runtime with its other built-ins; the separate
  distribution `matrix-hardline` 0.1.0 and its import package `matrix_hardline` no longer exist.
  This reverses the separate distribution of ruling HO1 (2026-11-06); the seam that ruling set
  stays (the neutral `ModelCall`, `provenance` documents keyed by type URL, the widened port,
  the conformance suite). Design record `2026-12-14-record.md`. To migrate:
  - **`type: matrix-hardline.v1.model-runtime` becomes `type: hardline`**, the short name of
    `matrix.v1.model-runtime.hardline`. There is no alias: a config naming the old id is refused
    when it is composed (`name_unknown`, its `allowed` listing `hardline` and `mock`). The
    runtime's options are unchanged.
  - **A failed call's document is `provenance["matrix.v1.model-runtime.hardline.failed-call"]`**,
    where it was `matrix-hardline.v1.failed-call`; its fields are unchanged.
    `provenance["hardline.v1.call"]`, hardline's own record, keeps its name.
  - **Session rows written by 0.10 keep the old ids** (`runtime`, and the failed-call key):
    nothing reads one as the other, so a query over old and new rows names both.
  - **A hardline registry given in the runtime's `models` is labelled `matrix models`** in a
    row's `rungs`, where it was `matrix-hardline models`.
  - **Code that imported `matrix_hardline`** imports nothing in its place: the runtime is built
    by the registry from config, and `matrix.adapters._out.runtime.hardline` is not a published
    surface.
  - **The refusal of an unregistered model runtime no longer says what to install**: its fix
    is the one an agent runtime's has.
- **`import matrix` imports no hardline**, and registering the runtime imports none. hardline's
  types (no HTTP client) are imported where the schemas of the two documents above are
  registered, in a registry that reads the `payload-type` point: the failed call's by matrix's
  built-ins, and `hardline.v1.call` by hardline, from its own `matrix.extensions` entry point
  (origin `hardline`), since the name is in hardline's namespace. Another extension that
  registers `hardline.v1.call` is refused or quarantined by the registry's rules and costs
  matrix none of its built-ins. With hardline not importable, matrix still composes, the
  failed call's schema is left out, and building the runtime is a `dependency_missing` problem.
- **An extension's entry-point name is `<its top-level package>.<point>`** (`"acme.component" =
  "acme.matrix_ext:register"`, `"acme.ix.sensor"` for ix's point), where it was the point alone.
  One wheel cannot hold two entry points of one name, and four points were declared by several
  members. An entry point named otherwise, or after another package than its value's, is refused
  without being imported and listed among the failures. There is no shim for the old names.
- **An extension's origin is its top-level package**, by its normalized name
  (`ix_cosmic_ray.source:register`: `ix-cosmic-ray`), where it was its distribution. It is
  accepted only when the installed metadata shows the distribution declaring the entry point alone
  installs that package: the file Python would import as the package sits directly where the
  distribution is installed and its installed record lists that file, or, installed editable,
  sits directly in a directory its `.pth` file lists (plain absolute directory paths only). The
  check is bound to what an import would run, so a record that lists some other file under the
  package's name claims nothing, and no other distribution's metadata can get a package refused
  short of recording the same file. Otherwise the extension is refused unimported, under the
  origin `distribution:<name>`: an entry point pointed into another distribution's package, a
  package two distributions record the same file of, or one no record accounts for (a namespace
  package, a package shadowed on the path, an installer whose `.pth` runs an import hook). A
  package whose name is not lowercase is refused, since its origin would be another's. A
  malformed entry point, unreadable entry points or an unreadable record refuse that one
  distribution and stop no other. For separate distributions every origin is as
  before; inside one wheel (`gnx-sdk`) each package has its own, so a quarantine drops one
  package's entries and the owner of a namespace is still told from an impostor. Design record
  `2026-11-06-record.md`, §6.

### Added

- `distribution_of(module)`: the one installed distribution that installs a module's top-level
  package, by the rule above, importing nothing.

### Changed

- **`__version__` and the otel observer's scope version are the owning distribution's**
  (`gnx-sdk`'s from its wheel), where they read the distribution named `matrix`.

### Security

- pydantic-ai-slim >= 2.68, past three advisories fixed in 2.66: GHSA-5fj9-5pjw-vpwc,
  GHSA-jp94-mmr3-2pvv and GHSA-7494-925c-rrxv. None reaches matrix: they concern local URL
  downloads, instrumented embedding models and the AG-UI adapter, none of which matrix uses.

### Changed

- **`gnx matrix` runs this command line** (2026-12-11): matrix declares it in the `gnx.commands` entry-point group, with the `matrix` script's value; `matrix` is unchanged.
- **A system message from later in a conversation is sent where it was.** pydantic-ai gives
  it to the port as a `<system>` block in a user turn, and its system prompt says what such a
  block is. Before, it reached the port as a system turn, which hardline's Anthropic backend
  moved to the top of the request. Design record `2026-11-06-record.md`, §5.

## 0.10.0 — 2026-11-07

matrix depends on no model runtime (owner ruling HO1, 2026-11-06), and the model-runtime port
is one call in full. Each entry compares with 0.9.0. The hardline model runtime moves to a
bridge distribution of its own, `matrix-hardline` 0.1.0.

### Security

- floors raised past known advisories: opentelemetry-api >= 1.45.1 (GHSA-xcq7-p3pf-p88h)

### Removed (breaking)

- **hardline is no dependency of matrix**, and no module of matrix imports it
  (`tests/test_architecture.py`). The `hardline` model runtime (`matrix.v1.model-runtime.hardline`,
  `matrix.adapters._out.runtime.model`, `HardlineModelRuntime`) is gone from matrix: install
  `matrix-hardline`, which registers `matrix-hardline.v1.model-runtime` from its own entry
  point. A config that names a model runtime nobody registered is refused when it is composed,
  and with only the `mock` installed the fix says what to install.
- **`matrix.models` is gone**, with the `models` need and its re-rooting of problems. A model
  runtime's registry is its own config's (`model_runtimes.local: {type:
  matrix-hardline.v1.model-runtime, models: {...}}`), or its own tiers. `models` leaves the
  plan's settings, the reuse fingerprint and `NEEDS`.
- **`ModelCall` and the session row keep runtime-neutral facts only.** `backend`, `attempts`,
  `retries`, `fallback_from`, `params`, `attempt_log`, `turns_digest` and `row` are gone, and
  the types `RequestParams`, `CallAttempt` and `RegistryRow` with them. What only one runtime
  knows is in `provenance` (below): hardline's, whole, under `hardline.v1.call`.
- **`pydantic_ai_model` is no member of a model runtime**, and **`usage_counted_by` no member
  of an agent runtime**: nothing of any port is read by its name. The `matrix.agent.end` field
  `usage_counted_by` is gone too (`through_model_runtime`, below).
- **`ModelRequest(prompt=..., system=...)` is gone**: a request is its `turns`
  (`ModelRequest.from_prompt(prompt, system=...)` makes a prompt's), and `prompt` is a derived
  read, the one user turn's text.
- **The `model_runtime_entries` need is gone** (beta since 0.7), and `NEEDS` holds no beta
  need. It handed a component every model runtime's registry `Entry` so that the model step
  could name its runtime on its session rows. `model_runtimes` says that now (below): a
  component that declared both declares `model_runtimes` alone and reads
  `model_runtimes.type_url(name)` and `model_runtimes.drives(name)` where it read the entry's
  `type_url` and `drives`, to pass to `call_model(..., runtime_url=..., drives=...)`. A
  model step's session rows name its runtime's type URL and what it drives, as before.

### Changed (breaking)

- **`ModelRuntime.check(model, *, uses=frozenset())`**: `uses` is a set of `tools` and
  `output`, what a call will ask of the model, so a runtime refuses at binding what it cannot
  do on it. A model step checks `output` when its kind has a registered schema; the pydantic-ai
  runtime checks `tools` when an agent is offered any. A runtime written for 0.9 takes `uses`.
- **`ModelRequest` is one call in full**: `turns` (`Turn`: `role`, `content`, `tool_calls`,
  `tool_call_id`, `is_error`), `model`, `tools` (`ToolSpec`), `output`, `max_tokens`,
  `temperature`. **`ModelCall` gains `tool_calls`** (`ToolCall`) and **`provenance`**. A
  `provenance` key that is not a versioned type URL is refused.
- **The `pydantic-ai` agent runtime makes its calls on a matrix model runtime**: its config
  names one, `model_runtime`, of `matrix.model_runtimes` (unset, the only one composed: see
  Added); its `models` option is
  gone, it needs `model_runtimes`, and it drives `pydantic-ai-slim` alone. Composition builds
  model runtimes before agent runtimes. A pydantic-ai setting a call cannot carry (all but
  `max_tokens` and `temperature`) is a `ConfigError`, never dropped; a part it cannot send
  (an image prompt, a provider's native tool) is refused too. Its tool failures reach the
  model runtime as tool turns with `is_error`.
- **`call_sent` digests the request's turns, tools, model, output schema and overrides**, so
  a `sent` from 0.9 does not match the same request under 0.10. A judge's call made through
  `pydantic_ai_model` digests by the same rule as a step's.
- **The `model_runtimes` need is a `ModelRuntimes`**: a read-only mapping of each model
  runtime by name, as before, which every reader of it keeps reading as one, that also says
  what each was built as, `type_url(name)` and `drives(name)`. A host that hands the need
  itself, building through the registry rather than through `compose`, hands a
  `ModelRuntimes`: subclass it and implement the mapping and both methods (ix does, for the
  runtimes it builds when asked).
- **`limits.deadline_s` defaults to 3600** (ruling M-O7), where it was none: each component
  has an hour from when it starts unless the config says otherwise, so a run left alone ends.
  `deadline_s: null` written is no deadline, for a soak run, and is told apart from unset: on
  the run, and on one component (`limits.components.<name>.deadline_s: null`, which used to
  mean "the run's" and now means none for that component). A component past its deadline is
  stopped through the stop path as before, and its failure names the key to raise or set to
  null. The plan shows the hour as matrix's default. A run that relied on no deadline writes
  `deadline_s: null`; ix does, for its experiment runs.
- **`RELEASE_TAG` is `matrix-v0.10.0`**: the install lines and every repair fix name it.
- **A `matrix.extensions` entry point's name is a point its extension registers at** (ruling
  M-DISC), and its value the extension's `register`: an extension at three points has three
  lines naming one `register`. Discovery reads the names from the installed metadata, without
  importing anything, and loads only the extensions that declare a point the session reads:
  `compose` asks for matrix's six points (`MATRIX_POINTS`), `catalog` and `describe` for every
  one, `list_runs` for `store`. A recon session no longer imports ix's registration. An
  extension that registers at, or declares, a point its entry points do not name is
  quarantined whole, the message naming the line to add; an entry point written for 0.9
  (named after its distribution) is one, at its first registration. `Failure.extension` is the
  extension's `register` (`acme.matrix_ext:register`), where it was the entry point's name.
  matrix's own entry points name its six points.

### Added

- **`provenance`**, on `ModelCall` and the session row: what only the runtime that made a
  call knows, documents keyed by type URL, each validated against the schema its package
  registered when the session row is recorded (`ContractError` when refused).
- **`matrix.pydantic_ai_model(runtime, model=None, *, settings=None, runtime_url=None,
  drives=())`**: pydantic-ai's `Model` over any `ModelRuntime` (ruling M-O6); each call is a
  session row, as a step's is.
- **A model step's `runtime` and the pydantic-ai runtime's `model_runtime` default to the
  only model runtime the config composes** (ruling M-RT), resolved when the step or the
  runtime is built and never at a call. With none composed, or several, a key left unset is a
  `missing_key` problem at its path listing them, so adding a second model runtime never
  changes which one answers. `matrix plan` gives the name each resolved to, origin `matrix`,
  note `the only model runtime composed`. A name given is held to the composed ones as before.
- **`through_model_runtime`**: composition binds an agent whose runtime needs
  `model_runtimes` so, its end event says so, and the `otel` observer counts none of its
  tokens, which its model runtime counts.
- **`matrix.testing.ModelRuntimeConformance`**: the suite for the model-runtime port, run
  against the mock and every stand-in in matrix's tests and the bridge's.
- **A registry serves a session's points**: `default_registry(points=...)` and
  `Registry.scope` keep the entries at those points and ignore a registration at any other,
  so an extension serving two owners' points (an ix sensor and a recon collector) loads in a
  session of either. `Extension.points` is what an extension declares; one given in code
  declares nothing and is trusted.
- New exports: `Turn`, `Role`, `ToolSpec`, `ToolCall`, `Use`, `pydantic_ai_model`,
  `MATRIX_POINTS`, `ModelRuntimes`.

### Fixed

- **pydantic-ai's first-run banner no longer lands in a run's output.** pydantic-ai 2.6x prints
  an advert on a terminal's stderr for an agent run it cannot attribute to an installed
  package, which a session started through the executor's tasks is not, so `matrix run --json`
  carried it. The `pydantic-ai` runtime sets `pydantic_ai.BANNER_ENABLED = False`, the flag
  pydantic-ai gives a library that runs agents on its users' behalf, when a session starts.
- **The fix for a missing model runtime names where to install it.** It said `pip install
  matrix-hardline`, a name on no index this project publishes to; it names the repository.

### Documentation

- The README is the entry: install, terms, a first run, a first config. The rest is
  `docs/guide.md`, now with the whole path from a component you wrote to a config that names
  it, and model calls on the mock, ollama and hardline. `docs/explanation/overview.md` says
  what matrix is for; `what-is-matrix.md` is `how-matrix-works.md`. The promised surface is
  stated once, in `CONTRACT.md`.
- The guide says that a row of a kind with a payload type reaches a component as that
  model's instance (a field is `review.verdict`, never `review["verdict"]`), and its
  walk-through now has a component that reads one. It adds how to publish an extension (a git
  tag, `matrix>=0.10,<0.11` with matrix's source in `[tool.uv.sources]`), says that a model or
  agent step makes one call for all its rows and how a component makes one per row, and that
  a config file is named positionally.

## 0.9.0 — 2026-11-06

### Changed (breaking)

- **One surface is promised: the component-author contract.** `Component`, `Context`,
  `Inputs`, `Attribution`, the kind grammar and the one-provider rule,
  `Registry.register` and `register_payload`, the `matrix.extensions` group, the stable
  needs, the stop protocol and `ContractError` change only by addition; `tests/test_contract.py`
  pins them, and `CONTRACT.md` states them. Everything else exported is public and changes
  with its consumers in this repository, said here. The 0.6 list (the executor, the agent
  types, composition, config keys, the record layout) is no longer promised: it named more
  than could be kept.
- **`ctx.sessions()` is gone.** A row that carries the sessions behind it in itself takes
  them from a scope, `async with ctx.attributed() as behind:`, and hands itself over with
  `sessions=behind.sessions()`. A row handed over without `sessions` still names every
  session the component ran that no row has named yet. Its one reader was a diff around each
  trial, which `attributed()` replaced in 0.8.
- **`matrix describe` gives each need its type.** An entry's `needs` in `matrix.v1.extension`
  is a list of `{name, type, summary, stability}`, from the needs table; a need of the host's
  own has `type` and `stability` null. `Entry.describe()` gives the same. The catalog keeps
  the names.
- **A `compose(context=...)` key that names one of matrix's needs** (`agents`,
  `model_runtimes`, `schemas`, `models`, `model_runtime_entries`, `name`) is a `ConfigError`:
  composition supplies those, and a host's value silently replaced them. `cwd`, and needs of
  the host's own, are handed over as before.
- **Optional members are declared protocols, never found by name.** matrix checks each with
  `isinstance`: `SupportsWarnings`, `SupportsResolved` and `SupportsAclose` on runtimes of
  either kind, `SupportsEvents` on a store's writer, `SupportsLocation` and
  `SupportsDamaged` on a store, `SupportsAround` and `SupportsClose` on an observer. An
  implementation keeps the same member names and shapes, so none has to change; one whose
  member does not match its protocol's shape fails that protocol's conformance test.
  `location_of` and `damaged_of` return what the store gives, no longer coerced to `str`.
  `usage_counted_by` and `pydantic_ai_model` are still read by name: they belong to the seam
  between agent and model runtimes, which this release leaves as it is.
- **What an agent runtime's sessions do is declared when it registers**:
  `registry.register("agent-runtime", ..., config=..., capabilities=...)`, a pure function of
  the validated config giving `AgentCapabilities`. A config class's method named
  `capabilities()` declares nothing unless its registration passes it
  (`capabilities=MyConfig.capabilities`); `capabilities` at another point, or without a
  `config`, is a `ConfigError`. The registry imports no agent type to run.
- **The plan reports every effective value and where it came from.** `matrix.v1.plan`'s
  `limits` (what differed from the defaults) is gone; `settings` lists the effective value of
  every key the run is made from, each `{path, value, origin, file, note}`: the run's limits
  and each component's (its own where it overrides the run's, the run's where it does not),
  the store's, every runtime's, agent's and observer's options, each component's config,
  `definitions` and `models`. `origin` is `config`, with the `file` that set it,
  `definition`, `extension` (an extension's own default) or `matrix` (matrix's). A default is
  listed as one, and a `note` says what it means where the value does not: a config that
  sets no `deadline_s` plans a run with no deadline, and says so. `matrix plan` prints the
  same, a line each. An agent's `model`, `tools` and `max_turns` say whether its config, its
  definition or its runtime decides them; the model a runtime picks when none is named is not
  known to the plan.
- **matrix's test stand-ins keep the ports they stand in for.** Three agent runtimes in the
  OpenTelemetry tests returned a response without a `stop`, which the port forbids; they now
  say how their session ended.

### Added

- **`Context`**, the protocol a component's `run(inputs, ctx)` is written against: the ten
  members of `RunContext` that remain, declared. `RunContext` is the executor's
  implementation, and built by hand the context of a unit test, as before. matrix's own steps
  and `process.spawn` take a `Context`.
- **`NEEDS` and `Need`**: the table of the shared needs composition hands an extension, each
  with its type, what it is and its stability (`models` and `model_runtime_entries` are
  `beta`). Composition supplies exactly these, the skill prints them, and a missing need's fix
  says whether matrix or the host hands it over.
- **`matrix.testing`: a conformance suite per port.** `AgentRuntimeConformance`,
  `ConstructStoreConformance`, `ObserverConformance`, `DocumentSourceConformance`,
  `ContextConformance` and `ComponentConformance` check what each port promises when it is
  called, and that each optional member an implementation has keeps its protocol. Subclass
  one in a test and say how to build yours. matrix runs each against each of its own
  implementations and its tests' stand-ins, and ix against its own. There is none for the
  model-runtime port.

## 0.8.0 — 2026-10-24

### Added

- **Sessions attributed per task.** `RunContext.attributed()` opens a scope, `async with
  ctx.attributed() as trial:`, whose `trial.sessions()` names exactly the rows of
  `matrix.v1.session` recorded in that task, and in the tasks started inside it, while it is
  open: work run side by side in one component (trials in flight) no longer claims its
  neighbours' sessions. Scopes nest, and a scope that has been left names no more.
  `Attribution` is the type it gives.
- **`ctx.provide(kind, row, sessions=...)`** names exactly those sessions in the row's ledger
  entry; the ones it does not name stay the component's (`ctx.sessions()`) for its next row.
  Naming a session the component did not run is a `ContractError`, and the row is not
  recorded. Without `sessions`, a row names every session not yet named, as before.

### Changed

- `RunContext.sessions()` is the component's sessions that no row it handed over has named
  yet. For a component that never names its own, that is the set it was before: those since
  its last hand-over.

## 0.7.0 — 2026-10-22

### Removed (breaking)

- **Effects.** They were labels nothing checked. Removed: `Entry.effects` and the `effects`
  argument of `Registry.register` (passing it is a `TypeError`, so an extension that still
  does is quarantined); `Wiring.effects`, `Wiring.declared_effects()` and the `effects`
  argument of `wire`; and the `effects` of `matrix.v1.catalog`, `matrix.v1.extension` and
  `matrix.v1.plan` (each component's, each runtime's and the run's), with the `effects:`
  column of `matrix plan`. The plan's `agent_calls_max` and `model_calls_max` are null when a
  component that is neither an agent step nor a model step needs `agents` or
  `model_runtimes`; before, when one declared the `model` effect or none at all. The design
  record (section 17) has the reasons.
- **OTLP over gRPC** (owner ruling 2026-10-22). matrix exports over http/protobuf only and
  depends on `opentelemetry-exporter-otlp-proto-http` alone, so `grpcio` is no longer
  installed with it. `OTEL_EXPORTER_OTLP_PROTOCOL` (or its `_TRACES_` or `_METRICS_` form)
  set to `grpc` is a warning naming the variable and what to set (`http/protobuf`, at the
  collector's OTLP/HTTP port), and the signals it governs are not exported over OTLP. ix,
  which installs telemetry through `matrix.configure_telemetry()`, does the same.
- **Extras.** `claude`, `models`, `otel` and `dev` are gone: the Claude Agent SDK, hardline
  (`>=0.2,<0.3`), `pydantic-ai-slim`, the OpenTelemetry SDK and its OTLP/HTTP exporter are
  dependencies, each imported only when what uses it is built, so `import matrix` loads none
  of them. A requirement that names an extra (`matrix[otel] @ ...`) now fails to resolve: drop
  the brackets. An install that lacks one of them (a broken environment) reports it as the
  problem kind `dependency_missing` (was `extra_missing`), with a fix that reinstalls matrix;
  `missing_extra` and `install_extra` in `matrix.domain.errors` are `missing_dependency` and
  `reinstall`. The test tools are in the repository's `dev` dependency group.
- **Spend.** matrix cannot measure what a run costs: it sees only what each runtime reports,
  and a model runtime reports tokens, not dollars. So the spend ceiling and everything built
  on it are gone, and nothing replaces them:
  - `limits.spend_usd`: a config that still sets it is refused at that key, not run uncapped;
  - the `spend` error kind and `SpendError` (`EXITS_AS` and `RunError.kind` no longer name it;
    spend had no exit code of its own);
  - the plan's `spend` record (`cost_usd_max`, `ceiling_usd`, `note`);
  - `spend_usd` on `Run`, in `run.json`, on `RunSummary` and in `matrix runs`;
  - the optional `budget_usd` runtime member, and the `claude-sdk` runtime's property of that
    name.

  What stays: each session's tokens and the cost a runtime reported (`AgentResponse.cost_usd`,
  the `matrix.agent.cost_usd` metric), as facts of that session. The `claude-sdk` runtime's
  `max_budget_usd` stays as the SDK's own option, passed as it stands; its stop is still
  recorded (`stop: max_budget_usd`). The per-call token cap is kept as it is (owner ruling
  2026-10-22): `max_tokens` on the `hardline` model runtime and the `pydantic-ai` agent
  runtime (and on a hardline registry row) bounds each reply, and a reply cut there says so
  (`finish_reason: length`). It bounds a reply, not what a run costs.

### Changed (breaking)

- **Agent runtimes and model runtimes are two ports.** An agent session (a loop, tools,
  turns) and one model call had shared one port, one registry point and one reply, and the
  model runtime filled `num_turns=1` and `stop: completed` with constants. Now:
  - `AgentRuntime` (`check(definition)`, `run`) hosts sessions; `ModelRuntime`
    (`check(model)`, `call(ModelRequest) -> ModelCall`) makes one call.
  - The registry point `runtime` is two: `agent-runtime` and `model-runtime`, with type URLs
    `matrix.v1.agent-runtime.<name>` and `matrix.v1.model-runtime.<name>`.
    `runtime_type_url` and `RUNTIME_PREFIX` are `agent_runtime_type_url` and
    `model_runtime_type_url` (with `AGENT_RUNTIME_PREFIX`, `MODEL_RUNTIME_PREFIX`).
  - The config key `matrix.runtimes` is two: `matrix.agent_runtimes` (`claude-sdk`,
    `pydantic-ai`, `mock`) and `matrix.model_runtimes` (`hardline`, `mock`). A config that
    still writes `runtimes` is refused at that key. `agents.<name>.runtime` names an agent
    runtime; one that names a model runtime is refused, with the fix.
  - The `model` runtime is the `hardline` model runtime (`HardlineModelRuntime`, was
    `ModelAgentRuntime`). It runs no agents: a model call is a `matrix.v1.model-step`.
    `MockRuntime` is `MockAgentRuntime`, and `MockModelRuntime` is its model counterpart.
  - `Container.runtimes` and `Container.runtime(name)` are `agent_runtimes`,
    `agent_runtime(name)`, `model_runtimes` and `model_runtime(name)`.
  - `matrix.v1.check` has `agent_runtimes` and `model_runtimes` in place of `runtimes`;
    `matrix.v1.plan` has `agent_runtimes` and `model_runtimes` (each with `stand_in`) in
    place of `runtimes`, `model_calls_min` and `model_calls_max` beside the agent counts, and
    a component's `model` for a model step. `matrix check` and `matrix plan` print both.
  - A model call emits no `matrix.agent.*` events and no `invoke_agent` span: it is not an
    agent session. Its record is the step's `ModelCall` row.
  - Two steps that provide their reply as one kind are "steps" in the clash's message, agent
    and model steps alike.
- **The agent-call counts are the plan's own**: `agent_calls_min` and `agent_calls_max`, where
  they were in its `spend` record. `matrix plan` prints them as `agent calls: N to M`.
- **One owner per token.** matrix's `gen_ai.client.inference.usage.*` counters count agent
  sessions only. A model call's tokens are counted by the model runtime that made it
  (hardline counts each attempt) and kept on the call's session row; the `matrix.model` span
  carries no usage. A dashboard that summed matrix's counters for model calls reads them
  from hardline's now.
- **What a `claude-sdk` session can be given is declared by its config, and checked.**
  `setting_sources` takes only `user`, `project` and `local`; each of `plugins` is
  `{type: local, path}`; `skills` (names, or `all`) is new, passed as the SDK's own option.
  An option outside the config fails at its key at composition. At binding, the runtime
  refuses a definition whose `tools` leave out `Skill` when it has `skills`, and any option
  the installed SDK's own dataclasses do not have, saying how to fix it.
- **The `claude-sdk` runtime's reply is the session's result.** `content` joined every text
  block of every turn and ignored the SDK's `ResultMessage.result`, so an agent that thought
  aloud and then answered in JSON broke its step's `output`. `content` is the result now
  (empty when the session stopped at a limit, which has none), and every text block is the
  new `transcript`.
- **`tokens_input` counts the prompt cache's tokens.** It was Anthropic's `input_tokens`,
  which leaves out the tokens read from and written to the cache: under Claude Code's caching,
  12 where the session read 90,000. It is their sum now, and `cache_read_tokens` and
  `cache_write_tokens` say how many of each.
- **`AgentResponse.model` is the model that answered**, as the SDK's `model_usage` names it
  (the one that wrote the final reply, when it names several), not the definition's `model`,
  which was the model asked for and `None` when the CLI's default answered.
- **A fact a runtime did not report is `None`, not 0.** `AgentResponse.tokens_input`,
  `tokens_output`, `duration_ms` and `num_turns` default to `None`, where they defaulted to
  0: a constant is not a fact. A `claude-sdk` result without usage was recorded as 0 input
  and 0 output tokens, and absent cache counts as 0; they are `None` now, and input tokens
  are the sum of what was reported.
- **A reply row keeps the reply; its session's facts move to the session table.** The
  `AgentResponse` an agent step provides keeps the reply and what a consumer acts on
  (`content`, `transcript`, `tool_calls`, `stop`, `finish_reason`, `family`, the task as
  sent) and points at its row of `matrix.v1.session` (`session`); every fact that row holds
  is `null` on the reply row (`as_reply()`). A model step's `ModelCall` row is kept the same
  way. What a runtime returns, and so what `BoundAgent.run` and a direct `ModelRuntime.call`
  give a caller, still carries every fact.
- **A component that returns after it was asked to stop ends `stopped`**, not `completed`.
  Another component's failure or the run's cancellation asks the running components to stop,
  and the protocol tells them to return what they have; that may be partial. Its rows are
  still recorded, with the stop's `reason` beside the status. `matrix run --from` (and
  `Container.reuse`) never reuses a `stopped` component, nor a `completed` ending that
  carries a stop's `reason`, which is how earlier records wrote one. A component that had
  already returned when the stop was requested is `completed`, with no reason. A consumer
  that reads component endings must tolerate the new state, as the vocabulary is open.
- **Reuse fingerprints change shape**, so a record written by an earlier release is not
  reused by `--from` (see Fixed: the fingerprint covers every need a component is handed).

### Changed

- **`Wiring.order()` is the plan's stages one after another**, and `Wiring.stages()` is new:
  the components in stages, each those whose dependencies are all in earlier stages, as
  `matrix plan` prints them. Both are views, not the schedule. `order()` is still one valid
  order of work, but may differ from the one before: for `a`, `b` after `a`, and `c`, it was
  `(a, b, c)` and is `(a, c, b)`.
- **Console span export is batched**, as every other span exporter is. With
  `OTEL_TRACES_EXPORTER=console` (or `configure_telemetry(console=True)`), spans went through
  a `SimpleSpanProcessor`, which writes to stderr as each span ends; now that spans end on the
  task doing the work, a full stderr pipe would stall it.

### Added

- **`matrix.v1.model-step`**: one model call as a component. It names a model runtime and a
  model, renders its `prompt` from its `inputs`, and provides a `ModelCall` (the prompt as
  sent, the reply, and the call's record, below) and, with `output`, the reply as a row of
  that kind: asked for as the kind's registered schema when there is one.
  - Its model is checked with its runtime when the step is built, so an unknown model is a
    `config` problem (exit 3) at composition, `matrix check` and `matrix plan`, naming the
    models the registry has.
  - It fails on a reply that is not a whole answer, where it would have provided it: a
    refusal, a reply cut at `max_tokens`, withheld by the provider, ended to ask for a tool or
    for a reason no one named, or empty. It raises `ModelRuntimeError`, reason `refused` (a
    refusal, `content_filter`) or `failed`, kind `component`, naming the `finish_reason` with
    a fix for it. A runtime that does not say why its reply ended (`finish_reason: null`) is
    not taken to have cut it.
  - It defers its runtime's `aclose()` (an optional `ModelRuntime` member, which the
    `hardline` runtime has) to the end of the run that made the calls, in that run's loop, so
    a run leaves no connection open.

  New names: `ModelRuntime`, `ModelRequest`, `ModelCall`, `TokenUsage`, `ModelRuntimeError`,
  `ModelStep`, `ModelStepConfig`, `MODEL_STEP`, `MODEL_CALL`, `PROMPT`; the needs
  `model_runtimes`, `model_runtime_entries` (each composed model runtime's registry entry,
  for its session rows) and `schemas`.
- **A `ModelCall` carries the call's whole record**, as hardline 0.2 reports it: why the reply
  ended (`finish_reason`: `stop`, `length`, `content_filter`, `refusal`, `tool_call`,
  `other`; with `native_finish_reason`, the provider's own value, and `refusal`, what the
  model said when it refused), the model that answered and `fallback_from`, who served it
  (`provider`: the registry row's `provider:`, else the backend's name, such as
  `openai-compat`, as hardline's own `gen_ai.provider.name` does), usage with cache tokens
  summed over every attempt, `request_id`, `attempts`, `retries`, latency, `params` (what was
  sent: `max_tokens`, `temperature`, how a structure was asked for), `attempt_log` (every
  backend call, with why each failed), `turns_digest` and `row` (the registry row that
  answered: its digest and the tier that set each field). A fact the runtime did not report
  is `None`; the `mock` model runtime reports what is true of a canned reply: one attempt, no
  retries, zero tokens, its latency, and `finish_reason: stop`. New names: `FinishReason`,
  `RequestParams`, `CallAttempt`, `RegistryRow`.
- **A model step's call path is public: `call_model(runtime, request, *, name, ...)`**, for a
  caller that calls a model runtime itself (ix's `model-call` trial and its judge). It is the
  step's own path: the `matrix.model.start` and `matrix.model.end` events, the `otel`
  observer's `matrix.model` span, current while the runtime works so the runtime's own spans
  (hardline's `chat` per attempt) nest under it, each observer's `around` entered while the
  runtime works, and the session row whether the call replied, failed or was cancelled.
  `call_sent(request)` gives the `sent` digest of a call's request, as a model step computes
  it.
- **The session table, `matrix.v1.session`**: one row per agent session or model call a
  component runs inside a run, written through the Construct like any row, durably and in
  ledger order. Every run has the table, as it has a ledger: `Construct.kinds()`, the stores'
  `tables` and a run directory list it, with no rows when no session ran.
  - A row holds the runtime's type URL and what it drives, the model that answered, how it
    stopped and why its reply ended, usage, the reported cost, the runtime's ids and the
    OpenTelemetry trace and span the session ended in (`Container.executor()` reads them;
    matrix mints none), fallback and attempts, and `sent`, a digest of what was sent.
  - A session or call that failed or was cancelled is a row too, as it was asked for and may
    have spent tokens: `status` is `completed`, `failed` or `cancelled`, with `reason` (the
    runtime's classified reason, or `cancelled`) and `error` (its message). The row holds what
    the runtime's error carried, through two new, defaulted attributes:
    `ModelRuntimeError.call`, a `ModelCall` with what the runtime knew of the failed call
    (the `hardline` model runtime fills it with hardline's `attempt_log` and `usage`), and
    `AgentRuntimeError.response`, an `AgentResponse` with what the runtime knew of the failed
    session (`claude-sdk` fills it from a result that says the session failed: its id, usage,
    cost, turns and model). `BoundAgent` and the model step record a failed session before
    re-raising; the row is the failed component's, and no ledger entry names it.
  - A failed or cancelled session's row keeps what it was asked, as sent (owner ruling
    2026-10-22): `task` for an agent session, `prompt` for a model call; a completed one's
    reply row keeps it, so its session row does not. It is content, kept in the local record
    only: no event, span or metric carries it. `agent_session` takes `task=` and
    `call_session` `prompt=`.
  - A `BoundAgent` and a model step record their own rows; a component that calls a model
    runtime itself records with `record_session(call_session(...))`. `agent_session` and
    `call_session` take `error=` (an exception, or the `CancelledError`), and their record
    may be `None`.
  - `LedgerEntry.sessions` names the session rows behind each row: those its component ran
    since its previous hand-over. `RunContext.sessions()` gives a component those rows, for
    one that wants a row to name the sessions behind it (ix's interactions and readings).
  - `data-model.md` joins a board row to its sessions in DuckDB, and the tests run that query.

  New names: `Session`, `SESSION`, `digest`, `agent_session`, `call_session`,
  `record_session`; `BoundAgent(runtime_url=, drives=)`, `Executor(trace=)`.
- **A second agent runtime, `pydantic-ai`** (`matrix.v1.agent-runtime.pydantic-ai`): a
  pydantic-ai agent loop whose every model call goes through hardline, so a session runs on
  hardline's registry rows, retries, fallbacks, call limits, record and telemetry, in any
  model family hardline has a row for. Its config is what a session can be given: `models` (a
  hardline registry; else `matrix.models`), `default_model`, `tools` (name to
  `module:function`), `temperature`, `max_tokens`. An agent's `tools` choose from the
  runtime's (unset: all; `[]`: none), and `max_turns` bounds its model calls
  (`stop: max_turns`). `check` refuses, at binding, a tool the runtime does not have, a model
  hardline cannot resolve, and tools on a row whose backend cannot call them. Its session row
  names the model that answered last, its finish reason, the usage summed over every call and
  pydantic-ai's run id; it reports no cost. A hardline failure is an `AgentRuntimeError` with
  its reason, carrying what the session had spent. pydantic-ai's own instrumentation is
  switched off on every agent, so it records no prompt or reply. It drives `pydantic-ai-slim`
  and `hardline`. Naming a tool in its config is a grant to run that code with the process's
  authority, accepted as such (owner ruling 2026-10-22; SECURITY.md).
  - **Composing a config runs no tool's module.** Building the runtime (and so `matrix check`,
    `matrix plan` and `matrix agents`) only finds each tool's module on the import path,
    without running it; a session imports a tool when it first offers it. A module that cannot
    be found is a config problem when the runtime is built, every one listed at once; a
    module whose import raises, whatever it raises, or a function the module does not hold,
    fails the session that offers it as `incapable`.
- **A model runtime may give pydantic-ai a `Model`: `pydantic_ai_model(model)`**, an optional
  member of the port. The `hardline` runtime gives one on a row it resolves, each request a
  hardline call with the runtime's `max_tokens` and `temperature` as defaults, and an
  `aclose()` for its connections. It is how ix's evaluator judge gets its model from the model
  runtime the experiment names, from config and nowhere else, and the `Model` the
  `pydantic-ai` agent runtime uses. Inside a run each call it makes is a row of the session
  table, with the fields a model step's call has, failed and cancelled ones too, under the
  runtime's type URL and `drives` (`HardlineModelRuntime(..., runtime_url=, drives=)`, which
  composition passes); its `sent` digests the call's row, turns and tools.
- **An agent runtime may say who already counts its model calls' tokens**: the optional
  member `usage_counted_by` (`pydantic-ai` declares `hardline`). `BoundAgent` puts it on
  `matrix.agent.end`, and the `otel` observer then adds that session's tokens to no counter;
  its `invoke_agent` span and session row keep them. One agent run on hardline counts each
  token once.
- **What an agent runtime's sessions do is data it declares: `AgentCapabilities`.** Whether a
  session loads skills from settings or from its working directory, which tool fires a skill
  (`skill_tool`) and where a session's skills must be placed (`skills_dir`), whether its tools
  can write files, the config that keeps it from reading the machine it runs on, and the
  config key that decides each. A runtime's config class declares them (`capabilities()`),
  and `Entry.capabilities(config)` asks. `claude-sdk` answers from `setting_sources` and
  `permission_mode`, and names `Skill` and `.claude/skills`; `pydantic-ai` declares that it
  loads no skills; the `mock` declares nothing. A caller (ix) asks the runtime instead of
  reading Claude Code's option names.
- **An observer may have `around(event)`**, an optional member entered synchronously in the
  task doing the work, around each span of work matrix starts: a run, a component, a
  `ctx.span`, an agent session, a model step's call, a timed tool call and a deferred
  release. What entering it gives back, when callable, is handed the span's end event before
  the block exits. It must not block; what it raises is logged and skipped. An observer
  without it works unedited. The `otel` observer uses it to make its spans current, so **a
  span a library opens inside matrix's work nests under it**: before, a library span inside a
  component or an agent session landed in a separate trace with no parent.
- **The `claude` CLI joins the run's trace.** With OpenTelemetry active, the `claude-sdk`
  runtime hands the CLI it starts the trace context current when the session starts
  (`TRACEPARENT`, `TRACESTATE`) through the SDK's `env` option, so the spans the CLI exports
  are children of the session's `invoke_agent` span. `matrix.composition.telemetry` gains
  `trace_environment()`, and `ClaudeSdkRuntime(trace_environment=)` takes it.
- **A tool call's arguments, as content.** `matrix.tool.start` carries the call's input as
  JSON (`arguments`), and the `otel` observer exports it as `gen_ai.tool.call.arguments` on
  the `execute_tool` span only with `capture_content`, as the conventions make it opt-in.
  It is what span-reading evaluators such as pydantic-evals' `ArgumentCorrectness` read.
- `AgentResponse` gains `transcript`, `cache_read_tokens`, `cache_write_tokens`,
  `finish_reason` and `native_finish_reason` (the SDK's `stop_reason`, read in the model
  call's vocabulary) and `session_id`, which the `claude-sdk` runtime fills.
- **`drives`** on a registry entry: the distributions it drives, by their installed names,
  declared at registration (`register(..., drives=("claude-agent-sdk",))`) and shown by
  `matrix catalog --json` and `matrix describe`. `claude-sdk` drives `claude-agent-sdk`, the
  `hardline` model runtime `hardline`. A tool that records the versions behind a run reads it,
  rather than keeping a table of runtime names. Optional: an entry that does not say drives
  nothing it declares.
- **`stand_in`** on a registry entry, declared at registration (`register(..., stand_in=True)`)
  and shown by `matrix catalog`, `matrix describe` and the plan's runtimes. Both mocks
  declare it, so a caller can tell canned answers from a model's without inferring it from a
  runtime's name.
- **The observable behaviours callers rely on are listed** in the design record (section 16):
  the run layout and its file and table names, `run.json`'s keys, every `matrix.*` event and
  the fields it always carries, the span and metric names, and the exit kinds. Each is pinned
  by a test or marked not contract. Telemetry names (span, metric and event names, and their
  attributes and fields) are not contract (owner ruling 2026-10-22): they are pinned by tests
  so a change is deliberate, and may change without notice.

### Fixed

- **A pydantic-ai tool whose import failed is not imported again.** A module whose import
  raises is left out of `sys.modules`, so every later session that offered the tool ran its
  top-level code again before failing. The runtime now remembers the failure: each later
  session that offers the tool fails as `incapable` with the same message, and the module
  runs once.
- **Security: no content leaves through OpenTelemetry by default.** The `otel` observer
  exported every event field as a span attribute, so each agent's task (`matrix.task`), error
  messages (`matrix.error`, and the span's status description) and every field a component
  passed to `ctx.span` went to whatever endpoint `OTEL_*` named. Span attributes now come from
  an allowlist: the GenAI conventions' names, matrix's statuses, reasons, error kinds, counts,
  times and ids, and a component's number and boolean span fields. `error.type` stays.
  Content is exported only with the observer's new `capture_content` option
  (`observers: [{type: otel, capture_content: true}]`), as the conventions ask. A
  component's string span fields are dropped unless it is set.
- **Security: SECURITY.md names the working directory as an ambient route to a capability
  grant.** Every command, and every tool on matrix, reads `./matrix.yaml` and `./<tool>.yaml`
  from where it runs, so an untrusted checkout's config chooses permission modes, plugins, a
  model `base_url` that receives every prompt, the store root and observers. It says how to
  see the files read (`matrix config --sources`) and how to read only the named ones
  (`--only`); a test holds the list to the tiers the code reads.
- **No OpenTelemetry span is left open.** The `otel` observer opened a span on each delivered
  `*.start` event and closed it on the matching `*.end`, so an end event the bounded queue
  dropped, or a queue the run left before it drained, left the span open for the life of the
  process and never exported; and an event a component emitted with `ctx.emit` under a name
  ending `.start` (ix's `ix.trial.start`), which has a span id of its own and no end, opened a
  span nothing ended. Spans are now opened and ended through `around`, with their work;
  `on_event` makes metrics only, and `ctx.emit` opens no span.
- **A cancelled agent session ends `cancelled`.** `matrix.agent.end` carried no `status` when
  the session was cancelled, so its `invoke_agent` span ended without an error and the
  duration metric had no `error.type`. It now says `status: cancelled`, and the `otel`
  observer gives every ending that was cancelled (session, component, run) an `error.type`.
- **A malformed model registry is a config problem, exit 3.** hardline's own `ConfigError`
  escaped the `hardline` model runtime and the `pydantic-ai` agent runtime, so a typo in
  `matrix.models` exited 1 as kind `unknown`, telling the reader to report a bug in matrix.
  Each problem is now reported at the key that was written (`matrix.models.models.m.family`,
  or under the runtime's own `models`), once however many runtimes read it, with the file
  that set it. Every problem a runtime's builder raises (a `tools.<name>` that does not
  import) is placed under the runtime's key the same way.
- **A runtime that does not keep its port is refused, by name.** A third party's runtime that
  built something else made composition raise a bare `AttributeError` (the `unknown` defect,
  exit 1), and one with `check` but no `run` composed and failed only when an agent ran on it.
  The registry now holds whatever is registered at `agent-runtime` or `model-runtime` to that
  point's port: a class when it is registered, and what an entry builds when it is built.
  Either is a `config` error naming each member that is missing or not async. A package may
  give its own point a port: `add_point(point, port=...)`.
- **Stores and observers are held to their ports at registration**, as runtimes are: a
  class registered at `store` or `observer` that lacks a required member is a `ConfigError`
  naming it, and so is whatever an entry builds there. A store without `load` composed and
  failed at `--from`; an observer without `on_event` was logged as failing on every event.
- **Extension points have owners** (`Registry.owners`): matrix owns its own; a point under a
  distribution's name (`ix.subject`) is that distribution's whoever declared it first, as for
  type URLs; any other point is its first declarer's. Another distribution that declares an
  owned point again, or gives it a port, is refused and quarantined whole. Any extension could
  declare another's point before.
- **`check_type_url` refuses the `slick` namespace**, and so the registry does; only
  `type_url` did, though `slick.*` is reserved.
- **A context built by hand refuses what a run refuses**: a bad event, measure or span name,
  a measure kind outside the three, a value that is not a number. A component's unit test
  could not catch a name the run would refuse.
- **An accumulated config list keeps its files**: a problem with an entry of
  `matrix.definitions` names the file that listed it, a tier that wrote it as a string is a
  `wrong_shape` problem instead of being silently overwritten by the other tiers, and an entry
  that is a mapping no longer crashes the merge (`TypeError: unhashable type`).
- **The `jsonl` observer opens its file on the first event and closes it when a run ends.**
  Composing it created the file and its folders, so `matrix check` and `matrix plan`, which
  call nothing, touched the filesystem, and nothing ever closed it.
- **A step's template is checked when the step is built.** A placeholder that names no input,
  an input the template never uses, a positional `{}` and unbalanced braces are each a
  `config` problem at `matrix check`, `matrix plan` and composition, with every other
  problem. Before, a typo composed, wired and planned, and failed only when the run reached
  the step, after its upstream work.
- **The `claude-sdk` runtime's inline subagents work.** `agents` was forwarded as plain
  dicts, which the SDK converts with `dataclasses.asdict` once the CLI has started, so every
  session with a subagent failed. Each is now the SDK's `AgentDefinition`, with typed keys:
  `description`, `prompt`, `tools`, `disallowed_tools`, `model`, `skills`, `max_turns`.
- **The `claude-sdk` runtime closes the SDK's message stream** however reading it ends
  (`aclosing`), where closing it, and so the CLI process, was left to the garbage collector.
  Its error mapping is now tested: a missing CLI is `incapable`, a timeout `timeout`, and an
  SDK error after the result arrived is logged with the result kept.
- **The mock runtime reports no cost.** It reported `cost_usd: 0.0`. A reported cost is
  provenance, what a provider said, and a mock is not a provider, so it is now `None`.
- **The reuse fingerprint covers every need a component is handed.** It held a component's
  type and config, and an agent step's definition and runtime config, so a run from a record
  reused old answers after `matrix.models` (or hardline's own tiers) pointed a name at another
  model or endpoint, after the working directory changed, or after the agents changed under a
  component that needs `agents`. It now digests each need: an agent step's agent and every
  agent for another component that needs them, each by definition, runtime config and needs,
  and what its runtime resolved (a model registry); `models`; `cwd` (the process's when none
  was given). Runtimes gain an optional `resolved` member for this.
- **Reused rows reach downstream components in the type a fresh run gives them.** A row of a
  kind with a registered schema is now recorded as an instance of that schema, whether it was
  handed over as one, as a dict, or read back from a store by `--from`. A consumer written
  against a fresh run (`row.score`) used to fail only on resume, given a dict. The rows of
  such a kind in `Run.rows` and the memory store are models now, where a dict handed over
  used to stay a dict; on disk they are the schema's JSON, defaults included.
- **A reused component whose rows are refused ends `failed` and is not run again.** Under
  `on_failure: isolate`, a component whose stored rows its kind's schema now refused was
  recorded as failed and then run again, and so were the reused components after it. It now
  ends `failed` (reason `from run <id>`, none of its rows recorded), a reused component that
  depends on it is skipped, and the other reused components are still reused.
- **A run's record no longer says `completed` when the executor raised.** A schema validator
  that raised something pydantic does not wrap (a `TypeError`) escaped the executor raw: the
  other components were left running, releases ran under them, and `run.json` said
  `completed`. Any error from checking or recording a component's rows is now a
  `ContractError` that fails that component, and whatever else escapes the run marks it
  `failed` before it reaches the caller.
- **After a store fails, `ctx.provide` raises every time.** A component still running
  after a failed append (under `isolate`, or within its grace) could hand over a row,
  have the call return normally, and end `completed`, though the row was only in memory.
  Every append after a failed write-through now raises `StoreError`.
- **An input row that cannot be copied is refused before the record opens**, as the other
  input checks are. It used to open the run and leave a `completed` record with no
  components.
- **A release that raises a `BaseException` does not skip the releases still owed.**
  `SystemExit` from a synchronous release escaped, so later releases were never called and
  the record never finished. It is recorded as failed, the rest are called, the record is
  finished, and then it is raised. The docs that said every release is bounded by
  `cleanup_s` now say a synchronous one is not.
- **`run.json` says how many events were dropped** (`events_dropped`, also in
  `Run.document()`): the record is finished after the event queue has drained, so it counts
  them all. A reader of `events.jsonl` could not tell the file was incomplete, since the
  `matrix.events.dropped` event can itself be lost. `matrix.run.end` is now sent before the
  record is finished: a store that then cannot finish it makes the run `failed`, which only
  the `Run` and the caller's error say.
- **Nothing points readers at the events for a fact.** The skill told an agent to read a
  failed step's task from `events.jsonl` with `jq`, and `matrix run` described the file as
  "each agent's task as sent": the channel is lossy, so the fact might not be there. Events
  are now called lossy wherever the record is described. What a step that failed was asked
  is on its session row as sent (`task` or `prompt`, above).
- **A killed run reads without matrix.** A cut-short last line broke `jq` (exit 5) and
  DuckDB (`Malformed JSON`), though matrix's own reader skipped it, and `interrupted` was
  only what `describe` computed: `run.json` said `running` for ever. Now the first matrix
  reader that finds a run's writer gone (on this host) finishes its record: each file's
  cut-short last line is moved aside to `<file>.torn`, and `run.json` is replaced with
  `status: interrupted`, the row counts and `torn`. `data-model.md` gives the `jq` and DuckDB
  recipes for a run still going, and the tests run them. Finishing the record is best-effort:
  a reader who cannot write it (a read-only mount, another user's runs) logs that and reads
  the run as `interrupted` from its whole lines, as before, so `describe`, `load` and
  `--from` still work. The reader locks the run's directory, not the writer's lock file, so a
  second reader meanwhile waits for it instead of reading the run as `running`.
- **The JSONL store writes nested values as JSON.** A model inside a dict row, a set, a
  dataclass or a nested datetime was written as its `str()`, so jq, DuckDB, `load()` and reuse
  all read the wrong value. Rows are now written with pydantic's `to_jsonable_python`; a row
  holding anything it cannot write is refused with a `ContractError` naming where in the row
  it is, before its ledger entry or anything else is written, and the record goes on.
- **A write the disk cuts short is taken back** before the `StoreError`, so a live run's
  table never holds half a line.
- **`runs()` skips a damaged record**, logging it on `matrix.store`. One unreadable
  `run.json` made `runs()`, `matrix runs` and `list_runs` fail. A `run.json` that is JSON but
  not an object is damaged too (it raised `AttributeError`).
- **`matrix runs` names the damaged records it skipped** (owner ruling 2026-10-22), each on a
  `damaged:` line with why; `matrix.v1.runs` and `list_runs` carry them as `damaged`
  (`location`, `reason`). A store says what it skipped through a new optional member,
  `damaged()`, which `list_runs` reads; the JSONL store has it.
- **`fsync=True` flushes the run's directory too**, once its files are made and once
  `run.json` is renamed in: a file's own flush does not make its name durable.
- **A store root that is a file is said to be one**, not reported as "run already exists".
- **`Retry` honours `retry_after_s=0`.** An error's own hint of `0` ("retry now") was read as
  no hint, and the policy backed off instead (or took a different value from the error's
  details).
- **`process.start` keeps a pending cancellation.** Cancelled while a child was being started
  whose start then failed (no such program), the caller got the start's error in place of
  the cancellation.

## 0.6.0

### Added

- **`matrix plan [CONFIG]` and `matrix run [CONFIG]`.** The command runs what a config
  declares. `plan` composes and wires, calling nothing, and prints `matrix.v1.plan`: the
  stages of work, each component's kinds, effects and attempts, the agents and runtimes in
  use, what a run could spend (agent calls; cost 0.0 when nothing calls a model, null when
  not knowable), where it would be recorded, every problem at once. `run` takes
  `--input KIND=PATH` (JSON lines, `-` for standard input), `--run-id`, and `--from RUN_ID`,
  which starts from a recorded run: its inputs, and the rows of every component that
  completed there unchanged (`reused`). It prints the run id and where the record is.
  `Container.run`, `Container.reuse`, `Container.location` and `plan_config` are the same
  from Python. Every command that reads config takes `CONFIG`, layered above the tiers, `-`
  for standard input.
- **One loading mechanism.** `matrix.load(model, location)` reads one YAML or markdown file,
  or a stream, as the caller's pydantic model; `matrix.load_each(model, *folders, key=,
  name_from_file=, suffixes=)` one model per file, a name defined twice refused;
  `load_config` merges the tiers through the same `Loader`. A markdown file is its
  frontmatter with its text under `body`; the type says what `body` means. A location may be
  a folder inside an installed package. Every problem is a `matrix.Problem` with its key path
  and its file, all at once. `BesideFile()` and `Accumulate()` mark fields whose relative
  paths read from beside their file and whose lists keep every tier's. A `DocumentSource`
  (`document`, `documents`, `beside`) puts any source behind the `Loader`.
- **The store from config.** `store` is a registry point beside `runtime`, `component`,
  `payload-type` and `observer`; the JSONL and memory stores are registered there
  (`matrix.v1.store.jsonl` with `root` and `fsync`, `matrix.v1.store.memory`), and
  `matrix.store: {type, ...options}` chooses one (default JSONL under `.matrix/runs`). A
  package adds a store by registering it.
- **`matrix.limits` in config**, and **retries**: `Limits.retry` and
  `ComponentLimits.retry` take a `Retry` (`attempts`, `backoff_s`, `multiplier`,
  `max_wait_s`, `errors`: `transient` or a reason). A component that failed transiently is run
  again after a backoff, or after the `Retry-After` the backend reported
  (`AgentRuntimeError.retry_after_s`, which the model runtime now passes on), capped; one that
  already handed rows over is not. `ComponentEnding.attempts` counts them, and each retry is a
  `matrix.component.retry` event.
- **Telemetry from the standard variables.** The OpenTelemetry API is a dependency; the
  `otel` extra is the SDK and both OTLP exporters. When `OTEL_EXPORTER_OTLP_ENDPOINT` (or
  `OTEL_TRACES_EXPORTER` / `OTEL_METRICS_EXPORTER`) asks for export, composition attaches the
  `otel` observer and `matrix run` installs the SDK (`configure_telemetry`, now returning
  `Telemetry` with `shutdown()`), honouring `OTEL_EXPORTER_OTLP_PROTOCOL`,
  `OTEL_SERVICE_NAME`, `OTEL_RESOURCE_ATTRIBUTES` and `OTEL_SDK_DISABLED`. As a library matrix
  never installs a provider. Asked for without the extra, every `--json` document carries an
  `extra_missing` warning. With nothing configured, a JSONL run keeps its events in its record,
  `events.jsonl` (`RunWriter.events()`, optional for a store).
- **The otel observer follows the GenAI semantic conventions** as read on 2026-10-19
  (`open-telemetry/semantic-conventions-genai`, status Development): `invoke_workflow` for a
  run, `invoke_agent {agent}` with `gen_ai.provider.name`, `gen_ai.request.model`,
  `gen_ai.response.model` and usage, `execute_tool {tool}` for each tool call the runtime
  timed (the Claude runtime times them now), spans timed by the events' own times; metrics
  `gen_ai.invoke_workflow.duration`, `gen_ai.invoke_agent.duration`,
  `gen_ai.invoke_agent.tool_calls`, `gen_ai.execute_tool.duration` and
  `gen_ai.client.inference.usage.*_tokens`. `OtelObserver` takes its own providers.
  `AgentResponse.provider` names who served a session.
- **Warnings inside the documents.** `matrix.v1.check`, `matrix.v1.agents`, `matrix.v1.plan`
  and `matrix.v1.run` carry `warnings`, problem records: a `claude-sdk` runtime with
  `bypassPermissions` or `dontAsk` (`permissive`), export asked for without its extra.
- `matrix --skill -r NAME` prints one of the skill's references: `config`, `agents`,
  `running`, `telemetry`, `loading`.
- `ComponentEnding`, `ComponentFailure`, `ReleaseOutcome`, `Retry`, `Reuse`, `StoreConfig`,
  `Plan`, `Telemetry`, `store_type_url` and `EXITS_AS` are exported. The README says which
  names are the stable public API.
- **A spend ceiling.** `matrix.limits.spend_usd` is the most a run's agent sessions may
  spend, as their runtimes report it. The executor keeps each run's spend, and an agent a
  component calls inside the run is held to it before its session starts: a session that
  could pass the ceiling is not started (`SpendError`, kind `spend`, exiting `run_failed`),
  and `Run.spend_usd` (`spend_usd` in `matrix.v1.run`) records what was spent. The
  `claude-sdk` runtime takes `max_budget_usd`, the Claude Agent SDK's own per-session limit,
  which it passes on and which the ceiling holds each session to (`budget_usd`, an optional
  runtime member). `matrix plan` states the bound: `spend.cost_usd_max` is every session's
  budget summed, or the ceiling when lower, and null, with the runtime to bound, while one
  that may call a model bounds no session; `spend.ceiling_usd` is the ceiling.
- **`matrix runs [CONFIG]...`** and `list_runs`: the runs the configured store keeps, oldest
  first, with status, times, location and spend (`Runs`, `matrix.v1.runs`). It builds only the
  store. `matrix run` prints each file of the record when it ends, and its `--json` document
  carries the record's `tables`.
- **`--only`**, on every command that reads config, reads the `CONFIG` files alone, none of
  the tiers; `CONFIG` may be given more than once, each layered above the last. The document
  functions take `config` as one location or several, and `only=`.
- **The task as sent is recorded**: an agent step's `AgentResponse` carries it
  (`AgentResponse.task`), and `matrix.agent.start` events carry it as `task`.
- The `mock` runtime replies by agent name (`by_agent`), after `responses`, which is keyed by
  the whole task as sent, and before `default`.
- `matrix --skill -r agents`: agent steps in full, the mock's replies, the models and budget
  each runtime takes. `matrix describe` shows the same for each runtime and the agent step in
  its config schema's `description`.

### Changed

- **Errors are the envelope the capability tools agree on**:
  `{kind, message, fix, complete, problems, details}`. Problems are records (`path`, `kind`,
  `message`, `fix`, `allowed`, `got`, `source`), not strings in `details["problems"]`, with
  the agreed kinds and matrix's own (`unprovided`, `cycle`, `extra_missing`, `permissive`).
  `fix` is never null. `complete` is false when a check stopped early.
- **Exit codes are the agreed table, one kind per code**: `run_failed` (8) for a run whose
  component raised (`component`) or broke its contract (`contract`), `store` (9), and
  `unknown` (1) only for a bug in matrix. `RunError.kind` is `run_failed`, or the cause's own
  kind when its remedy differs (`store`, `transient`, `auth`, `config`); `RunError.cause_kind`
  keeps the cause. An `AgentRuntimeError` whose reason is `refused`, `failed` or one matrix
  does not know is kind `component`, not `unknown`.
- **Composition reports every problem at once**: a bad runtime type no longer hides an agent
  naming a runtime that is not there. Each problem names its key path (`matrix.runtimes.m.type`)
  and the file that set it.
- `Run`, `ComponentFailure`, `ComponentEnding` and `ReleaseOutcome` are pydantic models;
  `Limits` and `ComponentLimits` too, so an invalid limit built in Python is pydantic's
  `ValidationError`. `ComponentStatus` adds `reused`.
- `AgentDefinition` reads a Claude Code agent file itself: `body` is its `system_prompt`,
  `maxTurns` its `max_turns`, a comma string its `tools`, other keys its `metadata`.
- `compose(..., definitions=...)` takes definitions the caller holds, and `loader=`.
- A missing extra's fix is the `uv` install from the repository at this release's tag
  (`uv add "matrix[EXTRA] @ git+...@matrix-v0.6.0#subdirectory=..."`, and the
  `uv tool install --with` form), never `pip install matrix`, which is another package. The
  README and the skill install the same way.
- `matrix --version` prints `matrix, version X`.
- The package carries its metadata for installing from the repository: readme, license
  file, classifiers, project URLs. The `models` extra is bounded to `hardline>=0.1,<0.2`.
- **Problems say how to fix them, where to fix them.** Two agent steps that both provide the
  default reply kind are one problem at the second's `config.response`, whose fix is to give
  each its own `response`. An agent defined in two tiers' `definitions` directories is one
  problem at `matrix.definitions` that says the directories accumulate and how to keep one
  config to itself (`--only`); the agents that would use it are left unchecked
  (`complete: false`) instead of reported as having no definition. A reply without the JSON
  an agent step's `output` asks for quotes the reply and says how to get JSON.
- `RunError.fix` is the cause's fix, so `matrix run` prints it. Without `--json`, a command's
  error lists each problem with its own `fix:` beneath it.
- **A permissive runtime is logged once per process**, not once per runtime: the
  `claude-sdk` runtime logs `bypassPermissions` or `dontAsk` at WARNING on the logger
  `matrix.runtime` (`RUNTIME_LOGGER`, exported) the first time a process builds one with
  that mode. ix builds a runtime per session, and a 20-trial pilot printed it 20 times. The
  `matrix` command quiets that logger while it runs, since every document's `warnings`
  already carries it (and, without `--json`, a `warning:` line on stderr); under `--json`
  stderr keeps to the error envelope.
- **The mock reports what it spent: nothing.** Each reply carries `cost_usd: 0.0`, so a run
  on it records `spend_usd: 0.0`, as `matrix plan`'s `$0.00` said; before, the record said
  `null`, the mark of a runtime that reports no cost. `null` is now that alone (the `model`
  runtime), and `matrix plan`'s `spend.note` says so for each such runtime.
- **`matrix runs` prints what each run spent** (`$0.0123`, or `-` when no session reported
  a cost), between the start and the location, as the skill said it listed `spend_usd`.
- The skill's `--only` example is a config run on its own
  (`matrix run live.yaml --only --input KIND=PATH`), and says the record still goes to the
  configured store, by default `.matrix/runs` in the working directory. Its Python example
  gives `plan_config`'s signature, `(tool="matrix", config=None, *, only=False)`: the first
  argument is the tool, and a path goes in `config`.

### Removed

- `ConfigSource` and `DefinitionSource`, and the YAML and markdown adapters behind them: one
  `DocumentSource` and the `Loader` replace both. `load_config(sources=...)` takes locations
  (paths, package files, streams); `compose(definition_sources=...)` is
  `compose(definitions=...)`.
- The metrics `matrix.run.duration` and `matrix.agent.tokens`, replaced by the conventions'
  `gen_ai.invoke_workflow.duration` and `gen_ai.client.inference.usage.*_tokens`.

## 0.5.0

### Added

- **`matrix.process.start(argv, **options)`** starts a child in its own process group and
  defers nothing. With `kill_group` it is the pair for a component that starts and stops a
  child for each repetition of its work: nothing accumulates in the run's releases, and the
  component defers one release of its own for whatever is open if it is abandoned. A caller
  cancelled while the child is being started has the child killed before the cancellation
  goes on.

- `matrix.EXIT_MEANINGS`: what each error kind means, and `matrix.EXIT_NEXT`: what to do
  next. `matrix --help` lists every exit code from them, and `matrix -h` is `matrix --help`.
- **`matrix --skill`** and `matrix.skill()`: the skill an agent reads, with frontmatter
  (`name`, `description`, `metadata.version`) so the printed text is a `SKILL.md`. It covers
  what matrix is for, the component protocol, writing and registering a component, the
  config tiers and keys, the commands, and the exit codes with what to do next. `EXIT_CODES` holds
  `ok` (0) too, and the command reads its success code from it.
- **The error kind `interrupted`** (exit 130): Ctrl-C during a `matrix` command prints the
  `matrix.v1.error` envelope with that kind, as every capability CLI does.
- **The documents the `matrix` command prints are library records**: `matrix.catalog`,
  `describe_extension`, `config_sources`, `config_view`, `check_config` and `list_agents`
  return `Catalog`, `Extensions`, `ConfigSources`, `ConfigView`, `CheckReport` and `Agents`,
  whose `document()` is the `--json` document. A catalog failure's fields are named
  (`extension`, `origin`, `error`).
- `Run.failures`, `Run.components` and `Run.releases` hold `ComponentFailure`,
  `ComponentEnding` and `ReleaseOutcome` records; `Run.document()` (`matrix.v1.run`) is
  unchanged.

### Fixed

- `process.kill_group` cancelled while waiting out its grace sends SIGKILL to the group
  before the cancellation goes on, so a child that ignores SIGTERM does not outlive a
  cancelled kill.
- `Registry.register_payload` without a `summary` takes the first line of the model's
  docstring, not the whole of it.
- A run whose writer was killed reads `interrupted` even when its pid has been reused: the
  writer holds an `flock` on `<run>/writer.lock` while it lives, and `describe` tests the lock.
- `matrix catalog --point <unknown>` is a `usage` error listing the points, not an empty
  catalog.
- `configure_telemetry` without `matrix[otel]` raises `ConfigError` with a fix, not
  `ImportError`.

### Changed

- **A failure matrix did not classify is still one envelope**: the `matrix` command prints
  `matrix.v1.error` with kind `unknown` (a traceback too, without `--json`). The envelope's
  `fix` is always present, null when there is none.
- **The `matrix` command is built on rich-click**, as `ix` is. Its commands, `--json`, exit
  codes and error document are unchanged; matrix depends on `rich-click`.
- **`process.spawn` takes anything with `defer`** as its first argument (`process.Deferring`),
  not only a `RunContext`, so code that holds a narrow view of its context can spawn. It is
  now `start` plus one deferred `kill_group`.
- **The domain does no host I/O.** `Registry.load(extensions)` registers the extensions it
  is given, keeping the all-or-nothing and quarantine rules; `matrix.load_extensions(registry)`,
  in the composition layer, finds them at the `matrix.extensions` entry point and hands them
  to it. That pair replaces `Registry.discover`. `default_registry(discover=False)` loads the
  built-ins under the origin `matrix`, never as a direct registration. A quarantined impostor
  is named by its entry point.
- **Signals are the host's.** `Executor(..., interrupts=matrix.cancel_on_signals)` turns
  SIGTERM and SIGINT into the run's cancellation; `Container.executor()` passes it. An
  executor given none leaves signals alone (`signals=` is gone).
- **`matrix.v1.error` nests structured fields under `details`**, as ix and recon do, so a
  detail can never overwrite `kind`, `message` or `fix`. A wrong value carries `path`,
  `value` and, where the legal values are a closed set, `allowed`.
- **What is registered or wired is versioned**: `Registry.register` and `wire` refuse a type
  URL without a `v<N>` segment, as the skill says.
- `config_env_var` is no longer exported.
- **The `usage` error kind** (exit 2, `matrix.UsageError`). `matrix` with no command prints
  its help and exits 0; a usage error under `--json` is the error document. The error
  document carries `"schema": "matrix.v1.error"`.

## 0.4.0

matrix is components wired by kind, a registry and config. The flow grammar is gone, a row is
the record itself, and rows land in the store while a component is still running.

### Removed

- **The flow grammar**: `Flow`, `Member`, `Port`, bindings, topics, `after`, `many`,
  `optional`, `compile_flow`, `CompiledFlow`, levels, and `Container.compile`. Nothing
  replaces them one for one; see "Added".
- **`Artifact`**, and with it `Construct.values`, `Construct.by_type`, `Construct.topics` and
  `Run.outputs`. A table's rows are the records.
- **`episode`**, on `Run`, `RunContext` and rows. Repeating is the caller's.
- `ConstructStore.save`. A run is written as it goes, not afterwards.
- `Run.flow`, `inputs.context`, and the `flow` field of run events.

### Added

- **Components wired by kind.** A component declares `requires` and `provides` as sets of
  kinds (type URLs) and implements `run(inputs, ctx)`. `wire(components, inputs=...)` infers
  the wiring and returns a `Wiring`: a component depends on the provider of each kind it
  requires, each kind has one provider, and the kinds the caller supplies are run inputs. It
  reports every problem at once: a kind nobody provides, two providers, a cycle.
- **`ctx.provide(kind, row)`** hands a row over while the component runs. When it returns the
  row is validated, in the record, and durable in the store. A component may also return rows,
  as before.
- **Readiness scheduling.** A component starts when the providers of what it requires have
  finished; unrelated components run side by side.
- **The ledger.** Provenance is a table of its own, kind `matrix.v1.ledger` (`LedgerEntry`:
  `seq`, `kind`, `row`, `component`, `time`). An entry points at its row by `(kind, row)` and
  is written first, so a kill leaves at worst an entry with no row, which a reader reports in
  `Construct.torn`.
- **A store that is written as the run goes.** `ConstructStore.open(run) -> RunWriter`,
  `RunWriter.append(kind, row)`, `RunWriter.finish(run)`; `Executor.run(..., store=)`. A run
  can be read while it is running and after it was killed: `describe` reports `running`, or
  `interrupted` when the writing process is gone.
- **`StoreError`**, error kind `store` (exit 1). A store that cannot keep a row, or finish a
  run, fails the run.
- **`Container.wire`** builds `{name, type, config}` entries through the registry and wires
  them; `matrix.components` and `matrix.inputs` carry them in config, and `matrix check` wires
  them.
- **`matrix.v1.ref`** (`Ref`): a row that stands for a value too large to be one.
- `Run.rows`, `Run.document`, `Construct.provenance`, `Construct.kinds`, `Construct.restore`,
  `Inputs.one`, `Wiring.order`.

### Changed

- **`Component.run` takes `(inputs, ctx)`**, and `Inputs` maps each required kind to a tuple
  of its rows.
- **Renamed, member to component**: `Run.members` is `Run.components`; `Limits.members` and
  `MemberLimits` are `Limits.components` and `ComponentLimits`; `MemberStatus` is
  `ComponentStatus`; `RunContext.member`, `Event.member` and `RunError.member` are
  `.component`; failure and release records say `component`; the events are
  `matrix.component.start`, `.stopping`, `.end` and `.late`.
- `matrix.artifact.append` is `matrix.row.append`, with fields `kind`, `row`, `seq`.
  `matrix.run.start` carries `components`; `matrix.run.end` carries `rows`.
- `Limits.concurrency` defaults to `None` (no cap); it was 1.
- The record keeps its own copy of each row, taken when the row is handed over.
- `matrix.v1.agent-step`: `inputs` maps placeholders to the kinds it requires; the reply is
  provided under the kind `response` names (two agent steps in one run each name their own);
  `output` is a kind.
- Opening a run id that exists is a `StoreError`; it was a `ConfigError` from `save`.
- On disk, a table file is named for its kind and each line is the row itself; `run.json`
  gains `components` and `releases` and drops `flow` and `episode`. Records written by 0.3 or
  earlier are not readable.
- OTel: `matrix.member.*` instruments and attributes are `matrix.component.*`;
  `matrix.run.duration` no longer has a `matrix.flow` attribute.

## 0.3.0

A run now always ends, and always cleans up; and it can be watched without being slowed.

### Added

- **One stop path.** A member is stopped the same way whatever the cause (its deadline,
  another member's failure, cancellation, SIGTERM, Ctrl-C): stop request, grace, cancel.
  `ctx.stopping` is the request; a member that returns within `grace_s` keeps what it returns.
- **Deferred releases.** `ctx.defer(fn)` registers something to undo. Every release is called
  when the run ends, last registered first, each bounded by `cleanup_s`, whether the run
  completed, failed or was cancelled. One that raises or overruns is in `Run.releases`.
- **Terminal states.** `Run.members` records how each member ended: `completed`, `failed`,
  `cancelled` or `skipped`, with the reason. A member that swallows cancellation is abandoned
  after `cleanup_s` and marked `abandoned`.
- **Cancelled runs.** Cancelling the task that awaits `Executor.run` raises `RunCancelled`
  (a `CancelledError`) carrying the partial `Run`, after the members stopped and the releases
  ran. `Run.status` may be `cancelled`.
- **Signals.** While a run is in flight, a SIGTERM or SIGINT that nothing else handles
  cancels it.
- **`Limits`**: `deadline_s` per member, `Limits.members` (`MemberLimits`) to override it by
  alias, `grace_s`, `cleanup_s`, and `on_failure: "fast" | "isolate"`.
- **`matrix.process.spawn`** starts a child in its own process group and defers killing the
  group.
- **Component telemetry.** `ctx.emit`, `ctx.measure` and `ctx.span`.
- **Observers.** `console` (progress on stderr) and `jsonl` (a file or stderr); `otel` records
  metrics as well as spans. `matrix.observers` accepts `{type, ...options}`.
- `Event.member`, `Event.document()`, `EventPolicy`, `Run.events_dropped`.

### Changed

- **A failure stops the run by default.** With `on_failure="fast"` the first failure asks
  every running member to stop and skips the rest; before, the rest of the level ran to its
  end. `on_failure="isolate"` skips only the members that depend on the failed one.
- **Events are delivered from a bounded queue**, not on the emitting task. An observer can no
  longer stall a run; under load events are dropped and counted.
- **Event names are namespaced**: `run.start` is `matrix.run.start`, and likewise
  `matrix.run.end`, `matrix.member.start`, `matrix.member.end`, `matrix.artifact.append`,
  `matrix.agent.start`, `matrix.agent.end`. `matrix.member.end` reports the member's terminal
  state in `status` (it was `ok` or an error kind), and the error kind in `kind`.
- A member past its deadline gets a stop request and a grace before it is cancelled.
- `RunContext` is no longer a frozen dataclass.
- `RecordingObserver` keeps its last 10 000 events rather than all of them.
- An invalid flow input is refused before the run starts, so no events are emitted for it.
- matrix depends on `rich`. The `otel` extra needs opentelemetry 1.23 or later.

### Removed

- `Limits.member_timeout_s`: use `deadline_s`.
- The `EVENTS` tuple in `matrix.domain.observer`.
