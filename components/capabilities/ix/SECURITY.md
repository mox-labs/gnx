# Security — ix

ix validates, plans and registers an experiment, and runs one. Validating, planning and
registering read files, compute, and write one registration file. **Running does what the
experiment file says**: it starts programs, sends network requests, runs agent sessions
that call a paid model and use tools on this machine, and runs code (the agent's, and the
experiment's own graders) in child processes.

Audience: anyone running ix against an experiment, a genre or an extension they did not author.

## What ix touches

| Command | Reads | Writes |
|---|---|---|
| `validate`, `plan`, `deviations` | the experiment file (or standard input, given `-`); genre files; probe files; the registration file; ix's settings; for `plan`, the runs under `.ix/runs`; for `plan` and `deviations` (and `register` and `run`, below), every file and folder the subjects, sensors and environment name, to digest it | nothing |
| `register` | the same | `<file-stem>.registration.json` beside the experiment |
| `genres`, `types`, `--skill` | genre files; the registrations of installed extensions | nothing |
| `run` | the same as `plan`, the environment, and the git work tree the experiment sits in | `<experiment directory>/.ix/runs/<run id>/` (or under `runs:` in ix's settings); temporary directories it removes; whatever the programs and sessions it starts write |
| `report`, `runs` | the experiment file; the runs under `.ix/runs` | nothing, but for the first read of a run whose `ix run` was killed on this host: matrix's store finishes its record as `interrupted` (`run.json` replaced, a cut-short last line moved to `<file>.torn`) |

`report` and `runs` call no model and start no process. A report of a run that ended before
its sensors read its interactions reads them then, but only with sensors whose adapters ix
hands nothing that acts outside its own process: not matrix's runtimes or a judge's models
(a `judge`, an `evaluator`), and not a launcher (`function-test` and `outcome`, which run
the agent's code and the experiment's graders). A run that used one is reported without
readings, and the report says why and to run the experiment again (the test suite holds
this with a judge that counts its calls, and with graders that leave a mark if they run,
over two reports). A third-party sensor that reaches a model provider or starts a program by
its own means, not through what ix hands it, is outside what ix can tell.

`plan`, and `run` before its first trial, ask each adapter in use what it needs of this host:
that builds the runtimes the subjects and sensors name (no session starts and no model is
called), looks for programs on `PATH`, and starts `docker info` and `docker compose version`
for a `compose` environment. For a `property` probe it starts the project's Python to import pytest
and Hypothesis. For an `inspect-sample` probe it starts the task's Python to load the task, once for
a task: **that runs the task file's own code**, and downloads its dataset if the task does.

`run` also **starts**: `git -c core.fsmonitor=false -C <experiment directory>` three times
(`rev-parse --is-inside-work-tree`, `rev-parse --verify HEAD`, `status --porcelain
--untracked-files=no`) to record the commit, with the repository's file-system monitor
turned off. A repository's own config can still name a program git runs while it reads the
tree (a clean filter), as it can for any `git status`: the experiment's repository is
trusted as the experiment is (boundary 6). It also starts each `process` subject's
`command`, each `process` environment
service's `command`, `k6` for an `http-load` probe, `ps` for the `memory` sensor, an agent
session for each trial of an `agent-session` subject (on `claude-sdk`, the Claude Code CLI,
through the Claude Agent SDK), a model call for each trial of a `model-call` subject (on
`hardline`, an HTTP request to the provider its registry names), a subject's `setup`
command, `docker` for a `compose` environment (`info` and `compose version` from `ix plan`
too; `compose ls`, `up`, `ps` and `down` from `ix run`), and a Python child process for
each `function-test` reading, each `outcome` reading and each round of a `test-feedback`
loop. A `property` probe starts the project's Python on a copy of the project; an `api-fuzz` probe
`schemathesis`; a `fuzz-target` probe its `command`; an `inspect-sample` probe `inspect eval` in the
task's environment, which starts what the task's sandbox needs. And it **sends**: HTTP requests from k6 to each probe's `target`; requests Schemathesis makes up to an `api-fuzz`
subject's `url`, whatever they do there (a `DELETE` the specification describes is sent), so point
it at a service you can lose; whatever Inspect sends to the model providers a task, a solver or a
scorer names; readiness checks to
`ready` and `url`; each prompt, and what the session does, to the model provider of the
session's or the call's runtime; each reply and its rubric to the judge's model provider;
for a pydantic-evals judge evaluator (`LLMJudge`, `GEval`, `StructuredJudge`), each reply and its rubric or
criteria, with the prompt when its `include_input` is set and the probe's `expected_output`
when its `include_expected_output` is, to the model provider of the model runtime the
sensor's `model_runtime` names, and never to pydantic-evals' default model (an `evaluator`
sensor whose arguments name a `model` is refused by `ix validate`); and spans to an
OpenTelemetry endpoint when the `OTEL_*` variables name one. ix's own spans carry ids,
names, numbers and outcomes (and the message of an exception that ends one), never a prompt
or a reply; matrix's spans carry a session's
content (prompts, replies, tool arguments) only when its `otel` observer is told to capture
it (`capture_content`). The `evaluator` sensor's other
evaluators send nothing: they read what the run recorded.

## Trust boundaries

### 1. Files are data

The experiment file, genre files, probe files and ix's settings are parsed with
`yaml.safe_load`, through gnx's loader. A YAML tag that would construct a Python object
is a parse error and the file is refused. The test suite holds this for a genre file
and the experiment file, with a tag that creates a file under an unsafe loader (the test
checks that it does). Probe files and the settings go through the same loader and are not
tested separately. The registration is JSON.

### 2. An installed extension is imported

A package adds a type or a genre by registering it from a `gnx.extensions` entry point named for one
of ix's points. **ix imports that package and calls its `register`** whenever it reads its registry,
which every command does; an adapter it registers runs when an experiment uses its type, and
`validate` and `plan` build it to ask what it checks. This is the trust you already gave by
installing the package; ix adds nothing to it and removes nothing from it. A `genres/` directory
beside an experiment holds YAML only and imports nothing.

### 3. Paths in an experiment are followed

Probes not written inline are read from the `probes/` folder beside the experiment.
`fixtures`, `skills`, `plugins`, `definition`, `graders` and `rubric_file` are read from
where they point, relative to the experiment or absolute, as the user running ix, and so is
any other option whose config marks it as files, and each item of a `command` (a
`process` subject's `command`, an agent session's `setup`) that names a file. `plan`,
`register`, `deviations` and `run` read each of them, every file under a folder with links followed, to digest it. A
probe file's content goes into the probe set's digest; the plan prints probe ids and the
digest, not the content. Of the files the subjects and sensors name, the registration and
the run's record keep the path as written and the digest, never what the file holds. The registration is written beside the experiment file, under a name
derived from the file's own name.

### 4. A registration is a claim, not a control

An adapter's registration says its options, facets and metrics. That is a statement by whoever wrote
the package, and what the adapter does to the host is not among its claims. What a plan lists under
`Requires` is what each adapter checked of this host (a program on PATH, a daemon, a variable), not
what the run may touch. Two properties limit how one can mislead:

- a package that does not own a type URL's namespace cannot register it: the registry quarantines it
  whole, and every experiment is warned of it, so a package cannot quietly redeclare a built-in, or
  one of its metrics as not judged;
- a genre file must name the genre it is registered as, so it cannot take another's name either.

A third-party package is trusted to describe itself honestly, as in boundary 2.

### 5. The registration is not tamper-proof

A registration is a plain file. Its purpose is to make a change of design visible, not to
prevent one: anyone who can edit the experiment can edit or delete the record. Keep both in
version control, where an edit to the record is itself a visible change.

### 6. An experiment file is a program to run

`ix run` executes the `command` of every `process` subject and environment service, and an
agent subject's `setup`, with the user's environment and privileges, in the directory the
experiment names. **Running an experiment you did not write is running its author's
commands.** Nothing is sandboxed. `ix plan` shows the programs a run would start
(`Requires:`) without starting them; read the plan, and the file, before running someone
else's.

**A search runs code on inputs nobody chose.** A property or a fuzz target that writes files,
deletes them or calls out does so on this machine, thousands of times. **An Inspect task is a
program**: its solvers and scorers run here. Inspect's `local` sandbox runs what the model wrote here
too, and ix refuses a sample that would use it unless the subject says `sandbox: local`; that is a
check on what the task declares, not a sandbox.

What ix does to bound it:

- a command is an argument list passed to `exec`, never a shell string, so nothing in the
  file is interpreted by a shell;
- `ix run` refuses an unregistered experiment unless told `--exploratory`, so a run is
  normally of a design someone froze on purpose;
- each program is started in its own process group and the group is killed when its trial
  (or, for the environment, the run) ends, on completion, failure, Ctrl-C and SIGTERM alike.
  `kill -9` of ix itself leaves them running; a later trial whose subject's address already
  answers is recorded as a harness failure and not measured.

### 7. An agent session acts on this machine

An `agent-session` subject on the `claude-sdk` runtime is a Claude Code session with the
tools its definition allows. Its tools act as the user who runs ix, with ix's environment,
credentials included, as the `permission_mode` in its `runtime_options` allows:
`bypassPermissions` approves every tool call, and `ix plan` and the run's report say so in
their `warnings`, once per subject. Each trial's session starts in a fresh temporary
directory, removed when the trial ends, but nothing confines a tool to that directory.
`setting_sources: []` in its `runtime_options` keeps this machine's own settings and
plugins out of the session; without it the session reads them. ix passes a subject's
`runtime_options` to the runtime as written and grants nothing of its own: what a session
may do is what that config and its definition say, and the runtime's config schema refuses
a key it does not declare. The session sees its prompt and the files copied in; it never
sees the probe's truth.

An `agent-session` subject on the `pydantic-ai` runtime runs in ix's own process. Its
`runtime_options` may name tools, each a Python function (`tools: {name: module:function}`),
and **naming one is a grant to run that code** (owner ruling 2026-10-22). `ix plan`, and the
check before `ix run` starts, locate each module without running it; a trial's session
imports the module when it first offers the tool, and calls the function when the model
asks, with the whole authority of ix's process, its environment and credentials included,
and no permission mode between the model's request and the call. Read the functions an
experiment names before running it, as you would its commands (section 6).

matrix builds the session and owns its authority: matrix's SECURITY.md has the detail. A
`model-call` subject makes one model call per trial through a model runtime (`hardline`),
with no tools and no working directory, and the `mock` runtimes call no model. `ix run
--dry-run` puts every session, every call and a judge on the `mock` runtime of its port,
so it calls no model; it still copies the fixtures and skills, runs a subject's `setup`
command and runs the code the sensors run (section 8), as a real run would. **A dry run
brings the environment up for real**: no environment has a stand-in, so a `process`
environment starts its services' commands, and a `compose` environment pulls or builds its
images and starts its containers (section 13), exactly as `ix run` does. Which runtime
stands in is what its registration declares (`stand_in`), never read from its name.

### 8. Code runs in a child process that is not a sandbox

`function-test` and `outcome` run code: `function-test` the code the agent wrote (and a
`test-feedback` loop the same, between rounds), `outcome` the graders module the experiment
names. Each runs in a child Python process started with `-I`, in a fresh temporary
directory, with a time limit (30 seconds unless `timeout` says otherwise) after which its
process group is ended, and with only `PATH` and the locale in its environment, so no
credential of ix's environment is in reach through it. **That is not a sandbox**: the code
can still read and write files, open sockets and start programs as the user ix runs as.
Model-written code is untrusted; run code from a subject you would run yourself, or run ix
in a container. A graders module is trusted as far as the experiment's author is. Neither
is imported by `validate` or `plan`.

**Code under test may try to game its grader.** Code that knows it is being tested can
print what a passing run would report and exit, rewrite the expectations it can reach, or
return a value that claims to equal anything. So `function-test` gives the child only each
case's input, never what is expected of it; the child reports what each call returned (as
plain data) or raised, and ix compares that with the truth in its own process. Those
reports go back on a copy of the child's stdout made before the code is loaded, each line
carrying a token drawn for the run, while the code's own stdout goes nowhere. Code that
searches its own process can still find that copy and the token and report a value it did
not return, but it cannot learn the expected values from the harness, since they never
enter its process. It can read them from disk if it finds the experiment's files, because
the child is not a sandbox: run ix in a container when that matters.

### 9. Nothing in ix bounds what a run costs

A session on `claude-sdk`, a call on `hardline`, and a judge on either call a paid model,
and ix neither estimates what a run will cost nor stops one for what it has cost. What bounds a
run is its shape: the plan's `Trials` is how many sessions it starts (and a judge's
`repeats` how many calls it makes per trial), and `max_turns` bounds each session. The
Claude Agent SDK's own `max_budget_usd`, given in a subject's `runtime_options`, ends a
`claude-sdk` session once that session has cost that much (`stop: max_budget_usd`). What a
runtime reports a session cost is recorded with the session, in its `usage`, as a fact.
Read the plan before a run, and run with `--dry-run` first: it calls no model.

### 10. Load is sent where the file says

An `http-load` probe sends requests to its `target` for its `duration`, at the rate or
concurrency the file gives. ix does not check that the target is yours. Pointing one at a
service you do not operate is a load test of that service.

The k6 script is fixed text shipped in ix. A probe's URL, method and headers reach it as
JSON in an environment variable, so nothing an experiment writes is interpolated into code.

### 11. Credentials

A `http` subject's `auth: env:NAME` names the variable that holds a bearer token. The token
is read when the subject is reached, passed to k6 in its environment, and is not written to
the experiment, the registration, the run's record or the generated script. It is visible,
like any environment variable, to processes that can read k6's environment. Headers written
literally under `headers:` are part of the experiment and are stored in the run's manifest:
do not put a secret there. A model runtime finds its own credentials (the Claude Code CLI's,
or the keys hardline's registry names); ix neither reads nor stores them.

### 12. The record holds what the run saw

`.ix/runs/` holds the experiment as run (commands, URLs, literal headers), the design, the
path and digest of each file the subjects, sensors and environment name, the commit and the installed
versions, every measurement, and for an agent trial the prompt, the reply, every tool call with its input
(the commands a session ran included), each round's transcript and the files collected.
With an `evaluator` sensor it also holds every span that ended in each trial, with its
attributes: a tool call's arguments among them when matrix's `otel` observer captures
content.
Keep it out of version control if any of that is private. A record is plain files: it can be
edited, and `ix report` reports what the files say.

### 13. A compose environment runs what its file says, with the daemon's privileges

A `compose` environment hands its `file` to the docker daemon: images are pulled or built,
containers started with the ports, volumes, mounts and privileges the file asks for. Whoever
can reach the daemon is in effect root on its host, so running an experiment whose compose
file you did not write is running its author's containers (boundary 6). `ix run` takes the
stack down with `down -v --remove-orphans`, which removes the project's named volumes too,
and sweeps only stacks ix itself brought up (marked by a compose file of its own among the
project's files) for the same compose file whose process is gone; a
`project` an experiment names is never swept, and is refused while it has containers. The
compose file is digested like the subjects' files, and each service's image id is recorded
in the run's bindings, so what ran can be told afterwards.

### 14. A mutation run runs your test suite on mutated copies of your code

A `test-suite` subject's `command` is run, as written, once for the baseline and several times
a trial, in a fresh copy of `root` in the system's temporary directory. It is the suite's own
interpreter and its environment, with ix's environment and two additions:

- the copy's import roots, and a folder of ix's holding one pytest plugin, first on
  `PYTHONPATH`;
- `TMPDIR`, a temporary directory of the run's own, removed with it;
- `IX_MUTATION_*` variables naming the plugin's files.

**That is not a sandbox.** The suite runs mutated code with whatever access the suite has: a
test that writes outside its tree, opens sockets or reads credentials does so as it would
under `pytest`. The original tree is never written, but a test can write anywhere the user
can. Sample and run a suite you would run yourself.

- **ix's plugin** (`ix_mutation_trial`) runs inside the suite's interpreter. It imports only
  the standard library, selects tests, and writes a report of outcomes and of where each scope
  module was imported from.
- **coverage's data** is read by the suite's Python running ix's reader script by path, with
  `-I`.
- **A mutant source runs in ix's process** when `ix mutants sample` builds it: a source package
  is code you install. `ix-cosmic-ray` also loads every cosmic-ray operator provider installed
  beside it (its SECURITY.md).
- **A probe file of type `mutant` is data**: a span of a file in the scope and the text put
  there. A probe that names a file outside its subject's scope is refused by `validate`.

## Findings

### I-8 — `ix` is a taken name on PyPI (2026-10-09)

`ix` on PyPI is an unrelated package. Observed 2026-10-09: a throwaway extension package
that declared `dependencies = ["ix"]`, installed beside ix with `uv run --with <package>`,
pulled PyPI's `ix` instead of this one, and its import failed before this ix's CLI ran.

On the git-subdirectory install path it resolves correctly: uv clones the whole repository,
finds `components/capabilities/pyproject.toml` as the workspace root, and applies its
`[tool.uv.sources]`. It resolves to the stranger whenever a third-party package names `ix`
as a bare dependency, which is what a package shipping genres or adapters would naturally
write.

Decided 2026-12-20: a package extending ix depends on `gnx-sdk`, the one distribution on
PyPI that installs ix, and never on `ix` by name or by git URL beside it.

### Earlier findings

I-1 to I-7 concerned code this package no longer has: a sensor that executed generated code
in process, the scoring of results, an earlier dependency on `matrix`, and an optional
evaluator's telemetry. That code was removed in 0.3.0 and the findings went with it; they
are in the repository's history. Generated code runs again from 0.5.0, in a child process
(boundary 8), never in ix's own.

## Not covered

- ix does not verify the provenance of an experiment, a genre or an extension. Nothing is signed.
- ix does not check that a subject's `command`, a probe's `target` or a plugin an agent
  session loads is safe to use. It reports what the adapters say they need and then, on `ix run`,
  does what the file says.
- ix does not limit what a started program, an agent's tools or the code a sensor runs may
  do, or how much load a probe may send.

## Reporting

Report a vulnerability privately, through GitHub's private vulnerability reporting, as the
repository's [SECURITY.md](../../../SECURITY.md) says. Do not open a public issue for one.
