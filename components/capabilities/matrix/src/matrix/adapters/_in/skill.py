"""The text ``matrix --skill`` prints: what matrix is for, a first run of a config on
stand-ins, config, the commands, reading a run, the errors and exit codes, and a component in
Python; and the references ``matrix --skill -r NAME`` prints, for detail the main text points
to.

What a first use needs comes first: a reader who only writes config never needs the component
protocol, which is short here and in full in the ``components`` reference. The frontmatter
makes the printed text
a valid ``SKILL.md`` as it stands. The exit table, the extension points, the forbidden kind
segments, the problem kinds and the retry policy's fields are read from the code; the config
keys, the tiers, the needs, the commands and the references are held to it by the tests,
which also run every example.
"""

from __future__ import annotations

import json

from gnx.problems import PROBLEM_KINDS
from gnx.type_urls import KIND_SEGMENTS

from matrix.domain.agent_step import AGENT_RESPONSE
from matrix.domain.errors import (
    EXIT_CODES,
    EXIT_MEANINGS,
    EXIT_NEXT,
    MATRIX_PROBLEM_KINDS,
    UsageError,
)
from matrix.domain.executor import Retry
from matrix.domain.model_step import MODEL_CALL
from matrix.domain.needs import NEEDS
from matrix.domain.points import MATRIX_POINTS

NAME = "matrix"

DESCRIPTION = (
    "Runs a pipeline of agent sessions and model calls written as one YAML config, each step fed "
    "the rows earlier steps produced and every row kept in the run's record; checks and plans "
    "the config without calling anything, and runs it offline on stand-in runtimes. Also "
    "covers writing matrix components in Python. This skill should be used when the user "
    'asks to "chain agent and model steps", "run a pipeline and keep a record of every step", '
    '"write a matrix.yaml", "configure matrix runtimes or agents", "check that a matrix config '
    'composes", "plan or run a matrix config", "read a matrix run", "write a matrix '
    'component", "register a matrix extension", or "list the installed matrix extensions".'
)

#: The distribution matrix arrives in: every gnx capability is released together in it.
DISTRIBUTION = "gnx-sdk"

LIBRARY = f"""\
uv add {DISTRIBUTION}                           # in a project
uv run --with {DISTRIBUTION} python script.py   # outside one, for that run
"""

#: The commands, in the order they are used; the last two are the reference.
COMMANDS: tuple[tuple[str, str], ...] = (
    ("matrix config --sources", "the files the config is read from, lowest priority first"),
    ("matrix config", "the merged config"),
    ("matrix check", "compose runtimes and agents, wire the components; calls nothing"),
    ("matrix plan", "the order of work, agents, calls; every problem at once"),
    ("matrix run --input KIND=PATH", "run it; prints the run id and its record's files"),
    ("matrix runs", "the recorded runs, oldest first: id, status, start, where"),
    ("matrix agents", "the agents the config defines, with their runtimes"),
    ("matrix catalog [--point P]", "every registered extension, and any that failed to load"),
    ("matrix describe TYPE_URL", "one extension: its config schema and needs"),
)

#: The config tiers, lowest priority first. The tests hold them to ``discover_sources``.
TIERS: tuple[tuple[str, str], ...] = (
    ("~/.matrix/config.yaml", "your runtimes, models and agents, for every tool"),
    ("~/.<tool>/config.yaml", "your defaults for one tool"),
    ("./matrix.yaml", "the project's shared runtimes, agents and components"),
    ("./<tool>.yaml", "the project's settings for one tool"),
    ("$MATRIX_CONFIG", "an explicit shared file, which must exist"),
    ("$<TOOL>_CONFIG", "an explicit file for one tool, which must exist"),
)

#: Each key of the ``matrix:`` section. The tests hold the keys to :class:`MatrixConfig`.
CONFIG_KEYS: dict[str, str] = {
    "definitions": "directories of agent definitions (`*.md`, Claude Code format)",
    "agent_runtimes": "name: `{type, ...options}`: agent sessions, with a loop and tools; "
    "`type` is `claude-sdk`, `pydantic-ai`, `mock`, or a registered agent runtime's type URL",
    "model_runtimes": "name: `{type, ...options}`: one model call each; `type` is `hardline`, "
    "`mock`, or a registered model runtime's type URL; each declares its own models",
    "observers": "a short name or type URL, or `{type, ...options}`",
    "agents": "name: `{runtime, definition?, description?, system_prompt?, model?, tools?, "
    "max_turns?}`; `runtime` names an agent runtime",
    "components": "a list of `{name, type, config}`: the components of a run",
    "inputs": "the kinds the caller supplies when it runs the components",
    "store": "where runs are recorded: `{type, ...options}`; default `jsonl` under `.matrix/runs`",
    "limits": "concurrency, deadlines, grace, cleanup, `on_failure`, `retry`, per-component "
    "overrides",
}

COMPONENT_EXAMPLE = """\
import asyncio

from matrix import Executor, wire

TEXT, SHOUT, COUNT = "demo.v1.text", "demo.v1.shout", "demo.v1.count"


class Upper:
    requires = {TEXT}
    provides = {SHOUT}

    async def run(self, inputs, ctx):
        return {SHOUT: [line.upper() for line in inputs[TEXT]]}


class Count:
    requires = {SHOUT}
    provides = {COUNT}

    async def run(self, inputs, ctx):
        return {COUNT: sum(len(line) for line in inputs[SHOUT])}


wiring = wire({"count": Count(), "upper": Upper()}, inputs=[TEXT])
run = asyncio.run(Executor().run(wiring, {TEXT: ["hello", "world"]}))
assert wiring.order() == ("upper", "count")  # inferred from the kinds
assert run.rows(COUNT) == (10,)
"""

EXTENSION_EXAMPLE = """\
from gnx.config import Config

DIFF, SCORE = "acme.v1.diff", "acme.v1.score"


class ScorerConfig(Config):  # an unknown key is refused, by its path
    weight: float = 1.0


class Scorer:
    requires = {DIFF}
    provides = {SCORE}

    def __init__(self, config: ScorerConfig) -> None:
        self.weight = config.weight

    async def run(self, inputs, ctx):
        return {SCORE: [self.weight * len(diff) for diff in inputs[DIFF]]}


def register(registry):
    registry.register(
        "component",
        "acme.v1.scorer",
        Scorer,  # called as Scorer(validated_config, **needs)
        config=ScorerConfig,
        summary="Scores each diff by its length",
    )
"""

ENTRY_POINT = """\
# One line per point the extension registers at, named <its top-level package>.<point>:
# a session loads only what declares its points.
[project.entry-points."gnx.extensions"]
"acme.component" = "acme.matrix_extension:register"
"""

CONFIG_EXAMPLE = """\
matrix:
  agent_runtimes:
    offline:                      # a stand-in: canned replies, no model is called
      type: mock
      by_agent: {claimer: '{"claims": ["b is added"]}'}   # agent name -> its reply
  model_runtimes:
    offline:                      # a stand-in for a model: one canned reply
      type: mock
      default: '{"score": 4}'
  agents:
    claimer: {runtime: offline, system_prompt: 'List the claims. Reply with JSON only.'}
  inputs: [acme.v1.diff]
  components:
    - name: claim
      type: matrix.v1.agent-step
      config: {agent: claimer, inputs: {diff: acme.v1.diff}, task: "Claims in:\\n{diff}",
               response: acme.v1.claim-reply, output: acme.v1.claims}
    - name: rate
      type: matrix.v1.model-step
      config: {runtime: offline, system: 'Rate the claims 1-5. Reply {"score": N} only.',
               inputs: {claims: acme.v1.claims}, prompt: "Rate:\\n{claims}",
               output: acme.v1.rating}
"""

#: The file the first run's ``--input`` names: one JSON value a line, here one string.
INPUT_FILE = "diff.jsonl"
INPUT_LINE = '"+ b = 2"'

FIRST_RUN = f"""\
echo '{INPUT_LINE}' > {INPUT_FILE}       # the input rows: one JSON value a line
matrix check                        # composes and wires; calls nothing
matrix plan                         # the order of work and the calls; calls nothing
matrix run --input acme.v1.diff={INPUT_FILE}
"""

#: What ``matrix run`` prints for the first run, the run's id written RUN_ID.
RUN_OUTPUT = """\
run RUN_ID completed: .matrix/runs/RUN_ID
  run.json                    the run: status, how each component ended, failures
  acme.v1.diff.jsonl          1 row of acme.v1.diff
  acme.v1.claim-reply.jsonl   1 row of acme.v1.claim-reply
  acme.v1.claims.jsonl        1 row of acme.v1.claims
  acme.v1.rating.jsonl        1 row of acme.v1.rating
  matrix.v1.model-call.jsonl  1 row of matrix.v1.model-call
  matrix.v1.session.jsonl     2 rows of matrix.v1.session
  matrix.v1.ledger.jsonl      7 rows of matrix.v1.ledger
  events.jsonl                the events, one a line: telemetry, lossy, no facts
reading a run: matrix --skill -r running
"""


def _fence(language: str, text: str) -> str:
    return f"```{language}\n{text.rstrip()}\n```"


def _keys(names: list[str] | tuple[str, ...]) -> str:
    return ", ".join(f"`{name}`" for name in names)


def _frontmatter(version: str) -> str:
    # JSON strings are YAML scalars, so the values need no YAML emitter to be quoted right.
    return "\n".join(
        [
            "---",
            f"name: {NAME}",
            f"description: {json.dumps(DESCRIPTION)}",
            "metadata:",
            f"  version: {json.dumps(version)}",
            "---",
        ]
    )


def _when() -> str:
    return """\
## When to use matrix

Use matrix to:

- chain agent sessions and model calls from config, and keep what each was sent and what it
  answered;
- try a pipeline offline on stand-in runtimes before any model is called;
- write a step in Python that declares the kinds it requires and provides
  (`matrix --skill -r components`);
- read YAML and markdown documents as your own pydantic types, every problem reported with
  its key path and file (`matrix --skill -r loading`).

Do not use matrix:

- for one model call with nothing to record: use `hardline`;
- to compare prompts or agents by experiment: use `ix`, which runs its trials on matrix;
- to schedule work over time: a run is one call that ends; a retry policy repeats a failed
  component within a run, nothing repeats a run;
- for two steps that always run in the same order on the same data, when no record of them
  is needed: call them directly."""


def _install(version: str) -> str:
    commands = (
        f"matrix --version                  # {version}\n"
        f"uv tool install {DISTRIBUTION}           # when the command is missing\n"
        f"uvx --from {DISTRIBUTION} matrix --skill # or run it without installing"
    )
    return f"""\
## Install and check

{_fence("bash", commands)}

matrix is part of `{DISTRIBUTION}`, with the `pydantic-ai`, `hardline` and `mock` runtimes and
its OpenTelemetry export. The `claude-sdk` runtime needs one extra, `{DISTRIBUTION}[claude]`
(`uv tool install "{DISTRIBUTION}[claude]"`, or `uvx --from "{DISTRIBUTION}[claude]" matrix ...`):
without it `matrix check` fails a config that names the runtime, and its `fix` is that line."""


def _first_run() -> str:
    return f"""\
## A first run

It needs no key and no network. In an empty directory, save this as `matrix.yaml`: an agent
lists the claims in a diff, then a model rates them.

{_fence("yaml", CONFIG_EXAMPLE)}

{_fence("bash", FIRST_RUN)}

`check` prints `ok: ... (nothing was called)`; `run` prints the run's id and the files of its
record:

{_fence("text", RUN_OUTPUT)}

Both runtimes here are mocks: stand-ins that answer with the reply the config gives them and
call no model. So this run shows that the config composes, the order of the steps, what each
step is sent (`task` in `acme.v1.claim-reply.jsonl`, `prompt` in
`matrix.v1.model-call.jsonl`) and what the record holds. It shows nothing of what a model
would answer.

To run it on a model, give each `type: mock` a real runtime's type and options
(`matrix --skill -r agents`). That calls models, costs money and may use the network: show
the person `matrix plan` and ask before the first such run. Ask the person which agents and
models to use, what each step should be told, and what the input is; the names of kinds and
steps are yours to choose."""


def _component() -> str:
    segments = _keys(sorted(KIND_SEGMENTS))
    return f"""\
## A component in Python

A step that is not an agent session or a model call is a component: any class with
`requires`, `provides` and an async `run(inputs, ctx)`; it need not import matrix. This runs
as written, where matrix is installed (`uv run --with {DISTRIBUTION} python script.py`):

{_fence("python", COMPONENT_EXAMPLE)}

- **Kinds.** `requires` and `provides` are collections of kinds. A kind is a type URL,
  `<namespace>.v<N>.<name>`: lowercase kebab-case segments joined by dots, as in
  `acme.v1.review`. No segment may be {segments}.
  A kind without its `v<N>` does not wire, and a type URL without one does not register.
- **Wiring.** Each kind has exactly one provider; two streams of the same shape are two
  kinds. A required kind nothing provides must be a run input. No cycles. `wire` reports
  every problem at once as one `CompilationError` (kind `config`).
- **`inputs`** holds the rows of each required kind, as a tuple, in the order they were
  recorded, and nothing else. `inputs.one(kind)` is the single row, or `LookupError`.
- **Returning.** `run` returns a mapping of kind to one row or a list of rows, or nothing.
  A row of a kind it does not provide, or one its kind's schema refuses, is a
  `ContractError` (kind `contract`).

Handing rows over during long work, stopping, telemetry (`ctx`), and registering a component
under a type URL so that config can name it: `matrix --skill -r components`."""


def _config() -> str:
    tiers = "\n".join(f"| {tier} | `{path}` | {what} |" for tier, (path, what) in
                      enumerate(TIERS, start=1))  # fmt: skip
    keys = "\n".join(f"- `{key}`: {what}" for key, what in CONFIG_KEYS.items())
    return f"""\
## Config

A component is one step of a run. A kind names one stream of data, written
`<namespace>.v<N>.<name>` (`acme.v1.diff`); a row is one JSON value of a kind. Each step
requires some kinds and provides others, and that alone orders the work: the order of
`components` means nothing.

- **Every step records its call, and may provide its reply.** `response` is the kind of the
  step's record of what it sent and got back: an agent step's `AgentResponse` (the task as
  sent in `task`, the reply in `content`), a model step's `ModelCall` (`prompt`, `text`). A
  kind has one provider and each default serves one step, so each further step of a type
  names its own `response`. `output` is optional: the reply itself as a row of that kind,
  which is what a later step takes as input. Without `output` the reply stays as text in the
  `response` row.
- **With `output`, the reply must be JSON.** A model step asks its runtime for the kind's
  registered schema when there is one; otherwise, and always for an agent step, the reply
  must be one JSON document, alone or in a ```` ```json ```` block: ask for it in the prompt
  or the task.
- **`inputs`** maps each `{{placeholder}}` of `task` or `prompt` to the kind whose rows fill
  it. One row fills it as itself: a string as its text, any other value as indented JSON;
  several rows as one JSON list. A step that needs no data writes `inputs: {{}}` and a
  literal `task` or `prompt`. Left out, `inputs` is not empty: an agent step then requires
  `matrix.v1.task`, a model step `matrix.v1.prompt`, as a run input.
- **Run inputs.** A kind no step provides is listed under `matrix.inputs` and given to `run`
  as `--input KIND=PATH`, a file of JSON values, one a line (text is a quoted string,
  `{INPUT_LINE}`); `-` is standard input.
- **No shell or fixed-text step.** matrix's own component types are `matrix.v1.agent-step`
  and `matrix.v1.model-step`. Give fixed data as a run input, and write anything else as a
  component ("A component in Python", below).
- **Two kinds of runtime.** An agent runtime hosts a session, one conversation with a loop
  and tools: agents bind to it and an `agent-step` runs one. A model runtime makes one call:
  a `model-step` names it. An agent bound to a model runtime is refused, with the fix.
- **The mocks** are stand-ins (`stand_in: true` in `matrix catalog`). The agent one replies by
  `responses` (keyed by the whole task as sent), then `by_agent`, then `default`, else echoes
  `mock:<agent>:<task>`; the model one by `responses`, `by_model`, `default`, else
  `mock:<model>:<prompt>`.
- **`model`** is the runtime's to read: on `claude-sdk` an alias (`haiku`, `sonnet`, `opus`)
  or a full model id; on `pydantic-ai`, and on a model step, a name its model runtime resolves
  (on `hardline`, a hardline registry name), checked when the agent is
  bound or the step is built.

Steps and runtimes in full: `matrix --skill -r agents`; store, limits and retries:
`-r config`.

**Where config is read from.** Every tool that reads matrix config reads the same tiers,
later tiers winning; `matrix` reads them as the tool `matrix` (`--tool T` reads T's), and
each `CONFIG` a command names sits above them, in order (`-` is standard input):

| Tier | File | For |
|---|---|---|
{tiers}

Mappings merge key by key, so every tier's runtimes and agents are present; lists replace;
`definitions` directories accumulate, each relative to the file that names it, so one agent
defined in two tiers' directories is a `name_taken` problem. `--only` reads the `CONFIG`
files alone, no tier: `matrix plan live.yaml --only`, then `matrix run live.yaml --only
--input KIND=PATH`; the record still goes to the store that config names (default
`.matrix/runs` under the working directory). A file holds a `matrix:` section and one
section per tool. The `matrix:` keys, each optional; an unknown key is refused:

{keys}"""


def _commands() -> str:
    width = max(len(command) for command, _ in COMMANDS)
    lines = "\n".join(f"{command:<{width}}   # {what}" for command, what in COMMANDS)
    return f"""\
## Commands, in the order they are used

{_fence("bash", lines)}

Plan before you run: `plan` calls nothing and reports every problem at once, `run` may
call models. A plan with no problem exits 0; there is no line that says so. Its answer is its
first lines: the `inputs` a run must be given, each `stage` (the steps that start together),
each step with its agent or model and runtime, `agent calls: N to M` and `model calls: N to
M` (the fewest and the most sessions and calls a run makes: one per step, more when a retry
policy allows attempts), and `record:`, where a run is written. The `settings` lines after
them are every effective value and who set it: read them before a long run.

An extension is an installed Python package that adds components, runtimes or stores; a
point is the slot it registers at (`component`, `agent-runtime`, `store`, ...). Each
command takes `--json` and then prints one document with a `schema` field on
stdout (`matrix.v1.config`, `matrix.v1.config-sources`, `matrix.v1.check`, `matrix.v1.plan`,
`matrix.v1.run`, `matrix.v1.runs`, `matrix.v1.agents`, `matrix.v1.catalog`,
`matrix.v1.extension`), with its
`warnings` (a permissive runtime, telemetry asked for in an install that lacks it) inside it. `run`
reads each `--input` as JSON lines (`-` is standard input) and prints the run id and
its record's files; `matrix runs` lists the recorded runs; `--from RUN_ID` starts from one
(`matrix --skill -r running`). Nothing prompts."""


def _reading() -> str:
    return """\
## Reading a run

A run's record is a directory, `.matrix/runs/<run id>/` unless `store` says otherwise (the
store is what records runs). Every file but `run.json` is JSON lines, written as the run
goes, so a run that is killed keeps what it had:

- `run.json`: the run's `status`, how each component ended, `failures`;
- `<kind>.jsonl`: the rows of one kind, a line each; a step's `response` file holds what it
  was sent and what it answered;
- `matrix.v1.session.jsonl`: a line per agent session or model call, a failed one included:
  runtime, model, tokens, cost;
- `matrix.v1.ledger.jsonl`: the ledger, which says for every row which component handed it
  over, when, and from which sessions;
- `events.jsonl`: progress events, lossy by design: never read a fact from it;
- `writer.lock`: empty; it tells a run still being written from one that was killed.

Each field, `jq` recipes and `--from`: `matrix --skill -r running`."""


def _errors() -> str:
    rows = "\n".join(
        f"| {code} | `{kind}` | {EXIT_MEANINGS[kind]} | {EXIT_NEXT[kind]} |"
        for kind, code in EXIT_CODES.items()
    )
    kinds = _keys(sorted(PROBLEM_KINDS))
    own = _keys(sorted(MATRIX_PROBLEM_KINDS))
    envelope = (
        '{"schema": "matrix.v1.error",\n'
        ' "error": {"kind": "config", "message": "...", "fix": "...", "complete": true,\n'
        '           "problems": [{"path": "matrix.agent_runtimes.m.type", "kind": "name_unknown",\n'
        '                         "message": "...", "fix": "...", "allowed": ["mock"],\n'
        '                         "got": "nope", "source": "./matrix.yaml"}],\n'
        '           "details": {}}}'
    )
    return f"""\
## Errors and exit codes

A command that fails exits with its kind's code and prints one envelope on stderr, as one
JSON line under `--json`:

{_fence("json", envelope)}

- Act on the exit code and `error.kind`, then on `fix`. Each problem names the key (`path`,
  dotted from the document's root), the file it is in (`source`), what was written (`got`)
  and the legal values (`allowed`). Every problem is reported at once; `complete: false`
  means checking stopped early, so fix these and check again.
- Problem kinds: {kinds}; matrix's own: {own}. A failed run exits `run_failed` with the
  component's error kind in `error.details.cause` (`contract`: it broke what it declares;
  `component`: it raised).
- Tolerate an error kind, a problem kind or a field you do not know: each set grows. Refuse
  a `schema` whose major is not `v1`.

| Exit | Kind | Meaning | What to do next |
|---|---|---|---|
{rows}"""


#: The references ``matrix --skill -r NAME`` prints, and what each holds.
REFERENCES: dict[str, str] = {
    "config": "every config key in full: the store, limits and retries, merging, --only",
    "agents": "agent and model steps in full, the mocks' replies, each runtime's options",
    "running": "plan then run: inputs, run ids, reading a run's record, `matrix runs`, --from",
    "telemetry": "OpenTelemetry from the standard variables, the conventions followed, the "
    "local event log",
    "loading": "the loader's Python API: one file, a folder, tiers; markers; problem records",
    "components": "a component in full: `ctx`, registering one as an extension, the needs, "
    "runtimes and conformance suites, matrix as a library",
}


def _references() -> str:
    lines = "\n".join(f"- `{name}`: {what}" for name, what in REFERENCES.items())
    return f"""\
## References

`matrix --skill -r NAME` prints one:

{lines}"""


RETRY_EXAMPLE = """\
matrix:
  store: {type: jsonl, root: runs}          # default: jsonl under .matrix/runs
  limits:
    concurrency: 4                          # components at once; default: as wired
    deadline_s: 600                         # each component, from its start
    grace_s: 5                              # to return after a stop request
    cleanup_s: 30                           # a cancelled component, or one async release
    on_failure: isolate                     # fast (default): stop all; isolate: dependents
    retry: {attempts: 3, backoff_s: 2, errors: [transient]}
    components:
      review: {deadline_s: 1800, retry: {attempts: 5, errors: [rate_limited]}}
"""


def _reference_config() -> str:
    fields = ", ".join(f"`{name}`" for name in Retry.model_fields)
    return f"""\
# matrix config, in full

The tiers and the `matrix:` keys are in the main skill. This is the rest.

## Merging

Later tiers win. Mappings merge key by key, so `agent_runtimes`, `model_runtimes` and
`agents` hold every tier's entries, a later tier's replacing an earlier one's of the same
name; lists replace, except `definitions`, which keeps every tier's directories, each read
from beside the file that names it: an agent defined in two of them is a `name_taken`
problem at `matrix.definitions`. A problem names the file that set the value it is about
(`source`), so `matrix config --sources` is rarely needed.

Each `CONFIG` given to a command is a tier above the others, in the order given; `-` reads
one from standard input, where a relative directory stays as written. `--only` reads the
`CONFIG` files and none of the tiers, so a config runs on its own. The record still goes
to the store the files name, by default `jsonl` under `.matrix/runs` in the working
directory:

```bash
matrix plan live.yaml --only                        # live.yaml alone
matrix run live.yaml --only --input acme.v1.diff=d.jsonl
matrix run ~/.matrix/config.yaml live.yaml --only --input acme.v1.diff=d.jsonl
```

## store

`{{type, ...options}}`: a built-in's short name (`jsonl`, `memory`) or the type URL of a store
a package registered at the `store` point. `jsonl` takes `root` (default `.matrix/runs`,
relative to the working directory) and `fsync` (default false: a kill loses nothing, a power
cut may lose the last rows). `matrix describe matrix.v1.store.jsonl` prints the schema. A
store of your own registers like a component, at the point `store`, and is then named here.

## limits

{_fence("yaml", RETRY_EXAMPLE)}

`retry` is the policy every component gets; `components.<name>.retry` replaces it for one.
Its fields: {fields}. A failure is retried when `errors` names its kind (`transient`) or its
reason (`unavailable`, `rate_limited`, `timeout`), fewer than `attempts` have been made, the
run is not stopping, and the failed attempt handed over no rows: rows are part of the
record and a second attempt would add to them. The wait is `backoff_s * multiplier ** (n -
1)`, or the `retry_after_s` the failure reported, never more than `max_wait_s`. The key is
`errors`, not `on`: YAML reads a bare `on` as `true`.
"""


def _reference_running() -> str:
    return """\
# Running a matrix config

## Plan, then run

`matrix plan [CONFIG] --json` composes, wires and reports, calling nothing:
`stages` (what starts together), each component's `requires`, `provides`, `after` and
`attempts`, the `agents`, `agent_runtimes` and `model_runtimes` in use (each runtime's
`stand_in` says whether its answers are canned), `agent_calls_min` and `agent_calls_max`, and
`model_calls_min` and `model_calls_max` (one per step at least, one per attempt at most; the
maxima are null when a component that is neither an agent step nor a model step needs
`agents` or `model_runtimes`, and so may make sessions of its own), the `store` and where a
run would be recorded, and `settings`: the effective value of every key the run is made from
(the limits and each component's, the store, each runtime, agent, observer and component
config), each `{path, value, origin, file, note}`. `origin` is `config` (with the `file`
that set it), `definition`, `extension` (a runtime's or the store's own default) or `matrix`
(matrix's default); `note` says what a default means where the value does not, as
`deadline_s: null`, which is no deadline. Read the settings before a long run: unset,
`deadline_s` is an hour for each component, and a component past it fails, naming the key to
raise; a soak run writes `deadline_s: null`. A problem anywhere is the error envelope with
every problem.

Without `--json`, `matrix plan` prints the same in lines: `inputs:`, a `stage N:` line per
stage, a line per component, `agent calls: N to M`, `model calls: N to M`, `record:`, then the
settings. No line says the plan is sound: exit 0 does.

`matrix run [CONFIG] --input KIND=PATH ... --json` runs it. Each `--input` file holds one
JSON value a line, the rows of that run-input kind (`-` is standard input, once): a file of
two rows, a string and an object, is the two lines `"some text"` and `{"id": 7}`. It prints
`matrix.v1.run`: `run_id`, `status`, `components` (how each ended: `completed`, `stopped`,
`failed`, `cancelled`, `skipped`, `reused`, with `attempts` when retried), `failures`, `releases`,
`location` and `warnings`. A run that fails exits 8 (`run_failed`) and still prints the
document; Ctrl-C or SIGTERM stops every component, calls every release, and exits 130.
`--run-id` names the run (default `<UTC time>-<4 hex>`); an id already taken is a `store`
error.

## The record, and how to read it

`matrix run` prints where the record is and its files; `matrix runs` lists every recorded
run, oldest first, a line each: id, status, start and where; with `--json`, `run_id`,
`status`, `started`, `ended`, `location`. A record it cannot read is skipped and named on a
`damaged:` line with why (`damaged`: `location`, `reason`).
With the default store a run is a directory under `.matrix/runs/<run_id>/`:

- `run.json`: the run document, replaced once when the run ends: `status`, `components` (how
  each ended), `failures`, and `tables` (each kind's file and row count);
- `<kind>.jsonl`: one per kind, each line one row as recorded; an agent step's `response`
  rows are `AgentResponse`s, the task as sent in `task`, the reply in `content`; a model
  step's are `ModelCall`s, the prompt as sent in `prompt`, the reply in `text`, why it
  ended (`finish_reason`); each points at its session row (`session`);
- `matrix.v1.session.jsonl`: one line per agent session or model call, a failed one
  included: `status` (`completed`; `failed` with its `reason` and `error`; or `cancelled`),
  `runtime`, the
  model that answered, `stop`, `finish_reason`, `usage` (`input_tokens` counts the cache's),
  `cost_usd`, `session_id`, `request_id`, `trace_id` and `span_id`, `fallback_from`,
  `attempts`, `attempt_log`, and `sent` (a digest of what was sent); a failed or cancelled
  one keeps what it was asked, as sent (`task`, or `prompt` for a model call). The line's
  position (from 0) is the row a reply's `session` names;
- `matrix.v1.ledger.jsonl`: which component handed each row over, when, and the session
  rows behind it (`sessions`);
- `events.jsonl`: the run's events, telemetry: lossy by design (`events_dropped` in
  `run.json` says how many are missing), so never read a fact from it. What a step that
  failed was asked is on its session row (`task` or `prompt`);
- `writer.lock`: an empty file the writing process holds a lock on while it lives. It stays
  when the run ends, and `matrix run` does not list it: a reader tests the lock to tell a run
  still going from one whose writer is gone. Leave it in place.

```bash
jq . .matrix/runs/RUN_ID/run.json
jq -c '{task, content, session}' .matrix/runs/RUN_ID/acme.v1.claim-reply.jsonl
jq -c '{status, reason, runtime, model, stop, usage}' .matrix/runs/RUN_ID/matrix.v1.session.jsonl
jq -c 'select(.status != "completed")' .matrix/runs/RUN_ID/matrix.v1.session.jsonl
```

A run killed mid-way keeps every row it had recorded. The first matrix command that reads
it (`matrix runs` will) writes `interrupted` into its `run.json` and moves any cut-short last
line aside to `<file>.torn`, so `jq` reads every file whole; a reader without write access
reads it as `interrupted` and changes nothing. Reading a run that is still
going, skip a line cut short mid-write: `jq -cR 'fromjson? // empty' FILE`.

## Starting from a recorded run

`matrix run --from RUN_ID` runs again with that run's inputs, and reuses the rows of each
component that completed there (`stopped` is not completed), was built from the same
type, config and needs (an agent step's agent definition, runtime and what its runtime
resolved, its model runtimes included; a model step's model runtime and the models it
resolved; the working directory), and whose providers are reused too: those
components end `reused`, the rest run. A code change with the same config is not seen. A
reused row of a kind with a registered schema reaches its consumers as an instance of that
schema, as on a fresh run; a kind without one is reused as the JSON the store kept.
`--input` cannot be given with it.

## From Python

```python
import asyncio
import matrix

# plan_config(tool="matrix", config=None, *, only=False): config is a path, a stream, or a
# list of them, each a tier above the tool's; the first argument is the tool, not a path.
plan = matrix.plan_config(config="live.yaml", only=True)
container = matrix.compose(matrix.load_config(sources=["live.yaml"]))
run = asyncio.run(container.run({"acme.v1.diff": ["..."]}))
print(run.status, container.location(run.run_id))
```

`check_config`, `list_agents` and `list_runs` take the same `(tool, config, *, only)`.
"""


def _reference_agents() -> str:
    return f"""\
# Agent steps, model steps and runtimes

## matrix.v1.agent-step

```yaml
- name: claim
  type: matrix.v1.agent-step
  config:
    agent: claimer                    # a matrix.agents name
    inputs: {{diff: acme.v1.diff}}      # placeholder -> the kind whose rows fill it
    task: "Claims in:\\n{{diff}}"        # {{placeholder}}s; {{{{ }}}} for literal braces
    response: acme.v1.claim-reply     # default {AGENT_RESPONSE}: one step per kind
    output: acme.v1.claims            # optional: the reply, parsed as one JSON document
```

- It requires the kinds `inputs` names; one row fills a placeholder as itself (text as it
  stands, data as JSON), several as a JSON list. Without `task`, a single input is the task.
  Each placeholder must name an input and each input must have a placeholder: the step is
  refused when it is built (`config`), not when a run reaches it.
- It provides an `AgentResponse` under `response`: `content` (the session's final result),
  `transcript` (every text block, in order), `task` (as sent), `tool_calls`, `stop`
  (`completed`, `max_turns`, `max_budget_usd`), `finish_reason`, `family`, and `session`,
  the row of `matrix.v1.session` that holds the rest: the model that answered, tokens (input
  counts the cache's), cost, turns, duration and the session id. A kind has one
  provider: two steps on the default clash, and the problem's path is the second step's
  `config.response`.
- With `output`, the reply must be one JSON document, alone or in a ```` ```json ```` block;
  it is validated against the kind's schema when a package registered one. A reply without
  JSON fails the step (`contract`), quoting the reply. Ask for the JSON in the agent's
  `system_prompt` or the task, and give the mock that JSON.

## matrix.v1.model-step

```yaml
- name: rate
  type: matrix.v1.model-step
  config:
    runtime: fast                     # a matrix.model_runtimes name; unset, the only one
    model: haiku                      # a name the runtime resolves; unset, its default
    system: "Rate the claims 1-5."    # optional, as written
    inputs: {{claims: acme.v1.claims}}  # placeholder -> the kind whose rows fill it
    prompt: "Rate:\\n{{claims}}"         # {{placeholder}}s, checked as an agent step's task
    response: acme.v1.rate-call       # default {MODEL_CALL}: one step per kind
    output: acme.v1.rating            # optional: the reply as one row of this kind
```

- One call of one prompt: no loop, no tools. The model name, and with `output` the structure,
  are checked with the runtime when the step is built, so an unknown model is a `config`
  problem at `matrix check`.
- It provides a `ModelCall` under `response`: `text`, `value` (the structured reply),
  `tool_calls`, `prompt` (as sent), `finish_reason` (`stop`, `length`, `content_filter`,
  `refusal`, `tool_call`, `other`; null when the runtime does not say), `refusal`, `family`,
  and `session`, the row of `matrix.v1.session` that holds the rest: `name` and `model` (the
  runtime's name and the provider's id of the model that answered), `provider`, `usage`
  (`input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`),
  `request_id`, latency, and `provenance`: what only that model runtime knows, documents by
  type URL (`hardline.v1.call` for hardline: its attempts, retries, `fallback_from`, what it
  sent and the registry row that answered), each valid against the schema its package
  registered (`matrix describe <type URL>`).
- A reply that is not a whole answer (refused, cut at `max_tokens`, withheld, empty) is not
  provided: the step fails with reason `refused` or `failed`, naming the `finish_reason`, and
  the fix says what to change (`max_tokens` for a cut reply). The call is still a row of
  `matrix.v1.session`, under the step's name.
- With `output`, when a package registered a schema for the kind, the runtime is asked for
  that structure and validates the reply (a runtime may repair a reply that does not fit, as
  hardline does within its bound); the row is the validated value. Without a schema, the
  reply must be one JSON document, as for an agent step.

## Runtimes

`matrix describe matrix.v1.agent-runtime.<type>` or `matrix.v1.model-runtime.<type>` prints
each one's options. A mock is a stand-in: `stand_in: true` in `matrix catalog` and
`matrix plan --json`.

Agent runtimes (`matrix.agent_runtimes`):

- `mock`: offline. A reply is the first of `responses` (keyed by the whole task as sent),
  `by_agent` (keyed by agent name), `default`; else the echo `mock:<agent>:<task>`, which
  shows each task as sent. `model` is recorded, never used.
- `claude-sdk`: Claude Agent SDK sessions with tools. Its config is all a
  session can be given: `permission_mode` (default `default`), `cwd`, `setting_sources`
  (`user`, `project`, `local`; `[]` is hermetic), `plugins` (`{{type: local, path}}`),
  `skills` (names, or `all`), `agents` (inline subagents: `description`, `prompt`, `tools`,
  `disallowed_tools`, `model`, `skills`, `max_turns`), `fallback_model`, `max_budget_usd`.
  An agent whose `tools` leave out `Skill` on a runtime with `skills`, or an option the
  installed SDK lacks, is refused at binding. `model`: an alias the Claude Code CLI knows
  (`haiku`, `sonnet`, `opus`) or a full model id (as `claude-sonnet-4-5`); unset, the CLI's
  default. `max_budget_usd` is the SDK's own option: the SDK ends a session once it has spent
  that many USD (`stop: max_budget_usd`), and `cost_usd` is what the SDK reported;
  `max_turns` (on the agent) bounds its turns.
- `pydantic-ai`: a pydantic-ai agent loop whose every model call is one call on the model
  runtime its `model_runtime` names (one of `matrix.model_runtimes`; unset, the only one the
  config composes, refused when it composes none or several). Options:
  `model_runtime`, `default_model` (a name that runtime resolves; unset, its default),
  `tools` (name to `module:function`, a Python function whose module is
  found when the runtime is built and imported when a session first offers it; one whose
  import fails fails every session that offers it, and is not imported again; naming a
  tool is a grant to run its code with the process's authority, owner ruling 2026-10-22),
  `temperature`, `max_tokens`. An agent's `tools` choose from the
  runtime's (unset: all; `[]`: none); `max_turns` bounds its model calls (`stop: max_turns`).
  A tool it does not have, a model its model runtime cannot resolve, or tools on a model it
  cannot offer them to is refused at binding. Its tokens are counted by its model runtime,
  once; it reports no cost. A pydantic-ai setting a model call cannot carry (anything but
  `max_tokens` and `temperature`) is refused, never dropped.

Model runtimes (`matrix.model_runtimes`):

- `mock`: offline. A reply is the first of `responses` (keyed by the whole prompt as sent),
  `by_model` (keyed by model name), `default`; else the echo `mock:<model>:<prompt>`. Any
  model name is accepted.
- `hardline`: one call through hardline, in any family it has a row for. Options: `models`
  (a hardline registry; unset, hardline's own tiers), `default_model`, `max_tokens`,
  `temperature`. `model`: a hardline registry name; unset, `default_model`, then the
  registry's default. Tools and an `output` structure in one call are refused at binding.
  `max_tokens` bounds a reply; it reports no cost.
- `matrix.pydantic_ai_model(runtime, model)` is pydantic-ai's `Model` over any of them, for
  a caller that runs pydantic-ai itself.
"""


def _reference_telemetry() -> str:
    return """\
# Telemetry

## With nothing configured

A run recorded by the JSONL store keeps its events beside its tables, `events.jsonl`, one
`matrix.v1.event` a line, flushed as written. The `console` observer (on a terminal, `matrix
run` adds it) shows progress on stderr; `observers: [jsonl]` streams events to stderr or a
file. Events are telemetry: lossy by design (dropped when the bounded queue is full, counted in
`events_dropped` in `run.json`), never the result. Read facts from the tables.

## OpenTelemetry

The OpenTelemetry SDK and the OTLP/HTTP exporter are installed with matrix, so the standard
variables are enough: when `OTEL_EXPORTER_OTLP_ENDPOINT` (or
its `_TRACES_` and `_METRICS_` forms) is set, or `OTEL_TRACES_EXPORTER` /
`OTEL_METRICS_EXPORTER` names an exporter other than `none`, every run gets the `otel`
observer and `matrix run` installs the SDK: exporters `otlp` (default) or `console`, OTLP
over http/protobuf only (owner ruling 2026-10-22: `grpc` in an `OTEL_EXPORTER_OTLP_*PROTOCOL`
is a warning saying to set `http/protobuf`, and that signal is not exported), the resource from
`OTEL_SERVICE_NAME` and `OTEL_RESOURCE_ATTRIBUTES` (`service.name` is `matrix` unless they
set it). `OTEL_SDK_DISABLED=true` turns it off. Asked for in an install that lacks them,
nothing is exported and every document's `warnings` says so (`dependency_missing`). From
Python, call `matrix.configure_telemetry()` once, and `.shutdown()` on what it returns at the
end.

No content leaves by default: no task, no error message, no string field of a component's
`ctx.span`; `error.type` says what failed. `observers: [{type: otel, capture_content: true}]`
exports them too, as `matrix.task`, `matrix.error` and `<root>.<field>`.

## What is emitted

The GenAI semantic conventions as read on 2026-10-19 (repository
`open-telemetry/semantic-conventions-genai`, no release tagged, status Development), scope
`matrix`. These names (spans, metrics, events, attributes) are not contract (owner ruling
2026-10-22): they may change without notice, so read facts from the record, not from them.

- spans: `invoke_workflow` (a run), `matrix.component`, `invoke_agent {agent}` with
  `gen_ai.agent.name`, `gen_ai.request.model`, `gen_ai.response.model`,
  `gen_ai.provider.name`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` and
  `error.type`; `matrix.model` for a model step's call (no usage: the model runtime's own
  spans count each attempt); `execute_tool {tool}` for each tool call a runtime timed
  (`claude-sdk` does), with `gen_ai.tool.name`, and its arguments as
  `gen_ai.tool.call.arguments` only with `capture_content`; `matrix.release`; a component's
  own `ctx.span`. Each is current in the task doing its work, so a span a library opens there
  (an HTTP client, a model runtime) nests under it; each ends with its work, whatever events were
  dropped. `ctx.emit` opens no span;
- metrics: `gen_ai.invoke_workflow.duration`, `gen_ai.invoke_agent.duration`,
  `gen_ai.invoke_agent.tool_calls`, `gen_ai.execute_tool.duration`,
  `gen_ai.client.inference.usage.input_tokens` / `output_tokens` (agent sessions only: a
  model call's tokens are counted by the model runtime that made it, and are on the call's
  session row; a `pydantic-ai` session's calls are its model runtime's too, and composition
  knows it; nothing is counted twice); matrix's own where the
  conventions have none: `matrix.component.duration`, `matrix.component.count`,
  `matrix.component.retries`, `matrix.agent.cost_usd` (as a runtime reported it),
  `matrix.events.dropped`; and each
  `ctx.measure` under its own name.
"""


def _reference_loading() -> str:
    return """\
# Loading documents as your own types

One loader, gnx's, reads every document matrix reads, and any document a caller names a
pydantic type for. A source reads plain data; the loader validates it once and reports every
problem as a `gnx.problems.Problem` (`path`, `kind`, `message`, `fix`, `allowed`, `got`,
`source`) in one `gnx.errors.ConfigError` (exit 3); nothing at the location is a
`NotFoundError` (exit 4). `gnx` comes with matrix.

```python
from typing import Annotated

from gnx.config import BesideFile, Config
from gnx.files import load, load_each
from pydantic import Field

import matrix


class Probe(Config):                            # an unknown key is refused, by its path
    id: str
    kind: str = "prompt"
    prompt: str = Field("", alias="body")      # a markdown file's text arrives as `body`


class Experiment(Config):
    name: str
    probes: Annotated[str, BesideFile()]        # a relative path is read from beside the file


experiment = load(Experiment, "lab/experiment.yaml")   # one file, or a stream
probes = load_each(Probe, experiment.probes, key="id", name_from_file=True)
settings = matrix.load_config(MySettings, client_key="acme")  # the tiers, section `acme:`
```

- `load(model, location)`: one YAML file, one markdown file (frontmatter, with its text
  under `body`), or a text stream read as YAML.
- `load_each(model, *locations, key="name", name_from_file=False, suffixes=...)`: every
  document in each folder (a file is a folder of one), in name order; a `key` value defined
  twice is a `name_taken` problem naming both files; one unreadable file hides nothing.
- `matrix.load_config(client_type, client_key, sources=None, loader=None)`: matrix's tiers,
  merged, the `matrix:` section and the tool's validated together.
- A location is a path, a folder inside an installed package
  (`importlib.resources.files("acme") / "kinds"`), or a stream.
- Markers on top-level fields: `BesideFile()` resolves relative paths against the folder of
  the file that wrote them (a default no file wrote stays as it is); `Accumulate()` keeps a
  list from every tier when merging.
- `gnx.config.Loader(source)` takes any `DocumentSource` (`document`, `documents`, `beside`):
  files are one source, not the only one.
"""


def _reference_components() -> str:
    points = _keys(sorted(MATRIX_POINTS))
    needs = "\n".join(
        f"  - `{need.name}: {need.type}`, {need.summary}"
        + (" (components only)" if need.components_only else "")
        + (" (beta)" if need.stability != "stable" else "")
        for need in NEEDS.values()
    )
    return f"""\
# Components in full

The main skill has the protocol's four rules (kinds, wiring, `inputs`, returning) and an
example that runs. This is the rest: what `ctx` gives a running component, and how a
component becomes a type that config can name.

## `ctx`, while a component runs

- **`ctx.provide(kind, row)`** hands one row over while still running; when it returns the
  row is checked, recorded and durable. Use it for long work: a run given a store
  (`Executor().run(..., store=JsonlConstructStore(dir))`) and then killed keeps it.
- **`ctx.attributed()`**: for work run in tasks side by side (trials in flight), open
  `async with ctx.attributed() as trial:` in each task and hand its row over with
  `ctx.provide(kind, row, sessions=trial.sessions())`: its ledger entry then names the agent
  sessions and model calls of that task alone, never a neighbour's. Without it, a row names
  every session the component ran since its last hand-over.
- **`ctx.stopping`** is an `asyncio.Event` set when the run asks the component to finish
  (its deadline, another component's failure, a cancel). Check it and return what you
  have: it is recorded, and the component ends `stopped` (past its deadline, `failed`), not
  `completed`, because what it returned may be partial; `--from` never reuses it. A
  component that does not return is cancelled after the grace period.
- **`ctx.defer(release)`** registers a sync or async release, called once when the run
  ends, last first, whether it completed, failed or was cancelled.
- **`ctx.emit`, `ctx.measure`, `ctx.span`** are telemetry under your own namespace
  (`acme.*`; `matrix.*` is matrix's). They are never part of the result. OpenTelemetry
  gets only the numbers and booleans among a `ctx.span`'s fields: a string is content.
- **Configuration** arrives when the component is built, never through `run`.

## Write and register a component

Declare an entry point in the `gnx.extensions` group in the package's `pyproject.toml`:

{_fence("toml", ENTRY_POINT)}

Its value is `register(registry)`, which registers each component under a type URL in the
package's own namespace (`acme` owns `acme.*`):

{_fence("python", EXTENSION_EXAMPLE)}

- The points matrix declares: {points}. Register a component at `component`.
- `build` is called as `build(validated_config, **needs)`, or `build(**needs)` without a
  `config` model. The needs it may declare, with `needs={{...}}`:
{needs}
- A runtime registers at `agent-runtime` or `model-runtime` and is held to that point's port
  (`check` and async `run`; `check` and async `call`) when it is registered and when it is
  built: one that lacks a member is a `config` error naming it. A mock declares
  `declares=matrix.RuntimeSpec(stand_in=True)`; a runtime over a package declares it as
  `drives=("<distribution>",)`, so a tool can record that package's version (`matrix catalog
  --json` shows both). What only some implementations do is a protocol of its own
  (`matrix.SupportsWarnings`, `matrix.SupportsAclose`, ...), checked with `isinstance`; an
  agent runtime's config type says what its sessions do under it (skills, file writes) in a
  `capabilities()` method (`matrix.SupportsCapabilities`).
- The schema a kind's rows validate against is a pydantic model registered at `payload-type`:
  `registry.register("payload-type", "acme.v1.review", Review)`.
- `matrix.testing` holds a conformance suite per port (`AgentRuntimeConformance`,
  `ConstructStoreConformance`, `ComponentConformance`, ...): subclass it in a test, say how
  to build yours, and pytest runs what the port promises against it.
- An extension that fails to import or register is quarantined: its entries are dropped,
  the others load, and `matrix catalog` lists it as `FAILED`.

Install the package beside matrix, name the component in config (`components:`, a `{{name,
type, config}}` entry whose `type` is its type URL) and run `matrix check`.

## matrix as a library

{_fence("bash", LIBRARY)}

`import matrix` then works as in the examples. pydantic-ai, hardline and the OpenTelemetry SDK
with its OTLP/HTTP exporter are installed with it and imported only when what uses them is
built (hardline's types also when a registry that reads payload types loads). The Claude
Agent SDK is the `claude` extra: `gnx-sdk[claude]`.
"""


_RENDERERS = {
    "config": _reference_config,
    "agents": _reference_agents,
    "running": _reference_running,
    "telemetry": _reference_telemetry,
    "loading": _reference_loading,
    "components": _reference_components,
}


def reference(name: str) -> str:
    """One reference's text. Raises UsageError for one the skill does not have."""
    render_one = _RENDERERS.get(name)
    if render_one is None:
        names = ", ".join(REFERENCES)
        raise UsageError(
            f"the skill has no reference {name!r}. References: {names}",
            fix=f"name one of: {names}",
            value=name,
            allowed=list(REFERENCES),
        )
    return render_one()


def render(version: str, name: str | None = None) -> str:
    """The skill for this matrix, or its reference ``name``."""
    if name is not None:
        return reference(name)
    lead = (
        f"# matrix {version}: steps wired by the data they exchange, every row recorded\n\n"
        "matrix runs a config of steps: agent sessions, single model calls, and components "
        "written in Python. Each step says which kinds of data it needs and which it produces; "
        "matrix works out the order from that, runs the steps, and writes every row a step "
        "hands over into the run's record as the run goes. A person picks matrix over a script "
        "when they must be able to show afterwards what each step was sent and what it "
        "answered: an agent lists the claims in a diff, a model rates them, and the record "
        "holds the diff, the task as sent, both replies, and which call produced each row."
    )
    sections = [
        _frontmatter(version),
        lead,
        _when(),
        _install(version),
        _first_run(),
        _config(),
        _commands(),
        _reading(),
        _errors(),
        _component(),
        _references(),
    ]
    return "\n\n".join(sections) + "\n"
