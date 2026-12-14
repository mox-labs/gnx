---
name: hardline
description: Make one call to a language model through a name in a registry file, and get back the text plus which model family answered. Use when a task needs a second model's reading, a cheap local model for bulk extraction, or a check by a different family than the author's. Three backends are installed - `anthropic` (Claude), `openai-compat` (any server that speaks the OpenAI chat protocol, which is how ollama, mlx_lm.server, OpenAI and Gemini's OpenAI-compatible endpoint are reached) and `mock` (offline, no key).
---

# hardline

hardline makes one call to a language model and says which model answered. The models it can
call are rows in a YAML file, the **registry**: each **row** gives a name to one model on one
server. A script calls the name; which model stands behind it is changed in the file, never in
the script.

Use it when a task needs a second model's reading, a cheap local model for bulk work, or a
check by a model **family** other than the author's. The family is a label whoever writes the
row gives it (`claude`, `gemini`, `qwen`); hardline never infers it. It makes one call at a
time: it runs no tools and keeps no conversation. To run an agent or a pipeline of steps, read
`matrix --skill`; to settle a question by experiment, `ix --skill`.

hardline is part of `gnx-sdk`: `uv tool install gnx-sdk` installs the `hardline` command, and
`uvx --from gnx-sdk hardline ...` runs it without installing.

## A first result, with no key and no network

The `mock` backend answers from the registry file itself, so this runs anywhere:

```bash
mkdir -p hardline-try && cd hardline-try
cat > hardline.yaml <<'EOF'
default: try
models:
  try:
    backend: mock
    model: echo
    family: mock
EOF
hardline check
hardline complete try "Say hello"
```

`check` ends with `ok: 1 model(s) valid against installed backends; every secret reference
resolves`, and `complete` prints `mock:echo:Say hello`: the word `mock`, the row's `model`, and
the prompt. That shows the registry is found, the row is valid and the command works. It shows
nothing about a real model, because none ran: say so when you report it. A mock row returns a
fixed text instead with `options: {default: "a canned reply"}`.

## What you ask, and what you decide

The **operator** is whoever runs the models and holds their keys, usually the person you are
working with. You may list and check the registry, write and call `mock` rows, and write the
rows the operator describes. Ask the operator for every fact about a real model: the server's
address, the model id, the family, and where its key is kept. Never invent one of them, and
never write a key into a file or a command: a row holds a reference to the key, below.

Before the first call to a row that is not `mock`, show the operator the row and the prompt,
say that the prompt is sent to that server and that a hosted model bills for it, and ask.

## Set up a registry

When `hardline models` prints `no models configured`, no registry exists yet. If the operator
asks for one, ask which models they run, then write a row for each in `./hardline.yaml` (read
when commands run in that directory) or `~/.hardline/config.yaml` (read everywhere). The
**backend** is the code that speaks to the server. Three are installed:

| `backend:` | speaks to | the row also needs |
|---|---|---|
| `mock` | nothing: it replies from the row | nothing |
| `openai-compat` | any server that speaks the OpenAI chat protocol, at `<base_url>/chat/completions` | `base_url`, unless it is OpenAI itself (`https://api.openai.com/v1`); `api_key` when the server asks for one |
| `anthropic` | Claude, at `https://api.anthropic.com` | `api_key` |

No backend is named after a family. ollama, mlx_lm.server, OpenAI and Gemini are all reached
through `openai-compat` with their own `base_url`. Any other `backend:` name fails `check`,
which lists the installed ones.

```yaml
default: qwen
models:
  qwen:                                  # ollama on this machine
    backend: openai-compat
    base_url: http://127.0.0.1:11434/v1  # mlx_lm.server: http://127.0.0.1:8080/v1
    model: qwen3:8b
    family: qwen
    local: true                          # a server on this machine; no quota spent
  gemini-flash:
    backend: openai-compat
    base_url: https://generativelanguage.googleapis.com/v1beta/openai/
    model: gemini-2.5-flash
    family: gemini
    api_key: env:GEMINI_API_KEY          # read from that environment variable
  haiku:
    backend: anthropic
    model: claude-haiku-4-5-20251001
    family: claude
    api_key: file:~/.secrets/claude-api  # read from that file
```

The model ids and addresses here are examples: use the ones the operator gives. `api_key` is
always a reference, `env:NAME` or `file:PATH`. A key written in the file itself is rejected,
and the error does not print it back.

Run `hardline check` after every change. It reads the files and resolves the key references
(a variable or file that is missing is exit 3, naming the reference), and calls no server, so
it passes for a server that is not running; the first `complete` is what shows that the
server answers and accepts the key.

## See what is configured

```bash
hardline models          # name, family, backend, local?, model id; * marks the default
hardline check           # every file read, each row's worst case, every key reference
hardline check --json    # {"ok", "tiers", "models": [{"name", "ok", "problem", "worst_case", "rungs", ...}], "warnings"}
hardline models --json   # every field of every row but api_key and options
```

hardline reads up to three files, its **tiers**, and merges them row by row and field by
field, a later tier winning: `user` (`~/.hardline/config.yaml`), then `cwd`
(`./hardline.yaml`), then the file `$HARDLINE_CONFIG` names, which must exist. `default:` is
the last tier's that sets one. `check` lists the tiers it read, and in its JSON each row's
`rungs` name, field by field, the tier the value came from (`default` when no tier set it).

`check` exits 0 only when every row is valid, has options its backend reads and an http(s)
`base_url`, and every key reference resolves. A key the provider then rejects is found only by
a call (exit 6). Each row's `worst_case` is the most one call on it can cost: backend calls for
a `complete` and an `extract`, and `seconds` and `tokens`, `null` when the row's `limits` set
none.

## Call a model

```bash
hardline complete try "Summarise in one line: ..."
hardline complete '' "Summarise in one line: ..."         # '' is the registry's default row
hardline complete try --system "You are a strict reviewer." "Is this claim supported? ..."
echo "long input" | hardline complete try -               # prompt from stdin
hardline complete try --json "..."                        # the reply and its record, as JSON
```

`--json` output is the reply: `text`, `answered`, `finish_reason`, `refusal`, `name`, `family`,
`model`, `provider`, `local`, `usage`, `latency_ms`; and `record`, how hardline made the call
(`backend`, `attempts`, `retries`, `fallback_from`, `params`, `attempt_log`, `turns_digest`,
`row`). Report the `family` when a second model's answer is used as evidence: a check by the
same family as the author is not an independent check. When `record.fallback_from` is set, the
model that answered is not the one asked for: use the `family` that answered, not the one in
`fallback_from`. `usage.input_tokens` counts every input token, the cache's included;
`cache_read_tokens` and `cache_write_tokens` are part of it, not added to it.

**Is it an answer?** Read `answered`: `true` only when the model ended its turn, did not refuse,
and said something. When it is `false`, `finish_reason` says why: `"length"` means the reply was
cut at `max_tokens` (raise `--max-tokens` and ask again); `refusal` set means the model refused;
`null` means the provider did not say; `"tool_call"` means it asked for a tool, which the command
never offers. Do not use such a reply as the model's answer. Without `--json`, the CLI writes a
`hardline:` note on stderr beside it; the exit is still 0.

`extract`, a reply validated against a schema, is not a command. It is a call of the Python
library, for a project that depends on `gnx-sdk`: with `rt = hardline.build_runtime()`,
`await rt.extract(name, prompt, output=SomePydanticModel)` returns the validated object as
`.value`, after showing the model an invalid reply and asking again as often as the row's
`schema_retries` allows (default 1).

## Switch the model behind a name

A script that calls `hardline complete reviewer ...` never changes. To move it to another
model or family, do one of these and run `hardline check`:

- edit the row `reviewer`: its `backend`, `base_url`, `model`, `family` and `api_key`;
- for scripts that call `''`, change `default:` to another row's name;
- keep the files and point `$HARDLINE_CONFIG` at another one for a run:
  `HARDLINE_CONFIG=/path/to/other.yaml hardline complete reviewer "..."`. That file is merged
  over the other two, so it needs only the fields that differ. When it changes a row's `backend`, give
  `options: {}` too: the old backend's options are merged in otherwise, and the new one
  refuses them.

## Fallbacks and limits

```yaml
models:
  reviewer:
    backend: mock
    model: echo
    family: mock
    retries: 0                 # how often a transient failure is retried on this row; default 2
    fallbacks: [spare]         # rows tried in order once the retries are spent
    limits: {attempts: 4, seconds: 300, tokens: 20000}   # bounds on one whole call; unset by default
    options: {script: [{error: unavailable}]}            # mock only: this row always fails
  spare:
    backend: mock
    model: echo
    family: mock
```

`hardline complete reviewer "hi"` prints `mock:echo:hi`, answered by `spare`: with `--json`,
`name` is `spare` and `record.fallback_from` is `reviewer`. A fallback is tried only after a
transient failure (rate limit, timeout, server unavailable), never after a rejected key or a
malformed request. `limits` stops a call that passes a bound: `attempts` counts backend calls,
`tokens` is input plus output, checked between calls. A `shared_fate` warning from `check` means
a fallback sends to the same server as its row, so it will not answer when that server is down:
tell the operator.

## When a command fails

The exit code is the next move. Pass `--json` and every failure, a usage error included, is one
JSON line on stderr: the envelope matrix, ix and recon print too,
`{"schema": "hardline.v1.error", "error": {"kind", "message", "fix", "complete", "problems",
"details"}}`. `fix` is always a step that can succeed. `problems` lists each bad registry key
(`path`, `kind`, `message`, `source`: the tier it came from, where one field set it). `details.reason` says why a
provider call failed (`rate_limit`, `timeout`, `unavailable`, `auth`, `bad_request`, `unknown`),
with `details.retry_after` when the provider gave one and `details.limit` when the row's
`limits` stopped the call.

| exit | kind | do this |
|---|---|---|
| 0 | `ok` | use the output |
| 1 | `unknown` | report the message; do not retry blindly |
| 2 | `usage` | fix the flags (`hardline <command> --help`) |
| 3 | `config` | change the input: the model name, the registry row (its options, `base_url`, `api_key`), the secret, or a request the provider rejected (`details.reason: bad_request`). A redirect lands here: `fix` names the `base_url` to set |
| 5 | `transient` | retry later, after `details.retry_after` seconds if set. A local server that is not running lands here: `fix` names the address to start it at |
| 6 | `auth` | stop and tell the operator the key was rejected |
| 130 | `interrupted` | run the command again |

The runtime has already spent the row's retries and fallbacks, or reached its `limits`, before
exit 5, so an immediate retry is unlikely to help.

## Choosing a model

- **Bulk extraction, triage, summarising**: a `local: true` row. No quota spent.
- **A verdict another model will be judged against**: a row whose `family` differs from the
  author's. Same-family checkers fail on the same hard items.
- **Nothing configured suits the task**: say so, and ask the operator whether to add a row. Do
  not call a model the registry does not name.

A row with no `base_url` sends to its backend's default; nothing in the environment changes
that. `hardline models --json` shows each row's `base_url`.
