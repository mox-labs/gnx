# Types

The subjects, probes, sensors and environments ix runs: what each built-in does, what `ix validate` holds an experiment to, and how a package adds its own. `ix types` lists what is installed; `ix --skill -r types` shows each option with its default.

ix has four ports, each with its own place in a run: the **environment** is brought up once, a
**subject** is reached for each trial, a **probe** is applied to it, and a **sensor** reads what
that left behind. An adapter stands behind one of them, and an entry of an experiment chooses it
by its **type** (`type: http-load`), with the adapter's options beside it.

What ix knows of an adapter before it builds one is its registration:

- **its config**, the closed pydantic model its options are. The adapter is built with it, so an
  option the config does not have, one it needs, or a value of another type is refused at
  `validate`, for every combination of the factors' levels;
- **its spec**, the facts of its port. A subject says the names of the facets it `offers` and
  whether each trial reaches one of its own (`fresh`); a probe the facets it `needs` and `offers`,
  and the `duration` options that add up to one trial; a sensor what it `needs`, the `metrics` it
  provides (with whether a model judges each), the `truth` it reads and its `confusion` labels; an
  environment whether it is `fresh`, and the keys each service it brings up is bound with
  (`service_keys`, named `{<service>.<key>}`). Each may say its `overlap`.

Every type says whether two trials may use it at once (`overlap: allowed`, or `forbidden`, which
one that says nothing is), and each metric whether what it reads moves with whatever runs beside
the trial (`contended`: a time, a throughput, a memory peak). Of the built-ins, `agent-session`,
`model-call`, `test-suite`, `code`, `prompt`, `mutant`, `none` and every sensor that reads what a
trial stored allow overlap; `process`, `http` and `inspect` subjects, `http-load`, `command`,
`inspect-sample` (two Inspects would build and clean up sandboxes against each other), `property`,
`api-fuzz`, `fuzz-target`, `timing`, `memory`, `wall-time` and the `process` and `compose`
environments forbid it. Every metric of `timing`, `memory` and `wall-time` is contended, and
`usage`'s `duration` and the evaluator's `eval_duration_passed`. `ix types` shows both.

A subject says whether each trial starts one of its own (`fresh`: every built-in but `http`), and
an environment whether it carries nothing from one trial to the next (`none` alone does). One that
does not say is taken to carry something over. Only `fuzz` reads it: its limit needs campaigns that
share nothing.

## Options and their defaults

An option left out has its config's default (a `prompt` probe's `timeout` is `600s`, a `process`
subject's `startup_timeout` `30s`). `ix plan` lists it under the entry (`probes.<id>.timeout`, from
`type`), a registration freezes it, and a later ix that changes it shows a deviation
(`design.defaults.probes.<id>.timeout`) rather than moving a registered verdict unseen. A time is
shown in seconds, whatever unit it was written in. An option whose value, left out, is its runtime's
own (an agent session's `model` and `max_turns`, a judge's `model`) is listed from `runtime`, naming
the runtime: ix cannot know that value. A mapping may be read as a model of its own (an agent
session's `loop`: `rounds` 3, `until`, `test_timeout`, and a `prompt` for each strategy; each
service of a `process` environment: `cwd`, `startup_timeout` 30s), its defaults filled inside what is
written. A default may follow another option (`http-load`'s `concurrency`: 1 client for a `closed`
model, 100 for an `open` one); when a factor fills the option it follows, it must be written.

**What waits for a trial.** An option may hold what only a trial fills: a service's address
(`{db.url}`), or a facet of the subject (`{pid}`). Every other option of that entry is still checked
at `validate`, each against its own type. The option itself, and a rule between it and another (an
`open` model needs a `rate`), are checked when that trial starts, and a value that does not fit is
the harness's failure (`option`). `ix plan` lists these entries under `Waits`. Such a placeholder
inside longer text is refused in an option that takes no text, since whatever fills it, the result
is text.

## What ix can run

| port | type | what the adapter does |
|---|---|---|
| subject | `process` | starts the command for each trial in its own process group, waits for `ready` to answer (or `url` to accept a connection), and kills the group after the trial |
| subject | `http` | starts nothing: an endpoint that is already up, with optional `headers` and a bearer token read from `auth: env:NAME` |
| subject | `agent-session` | a fresh session per trial on the matrix agent runtime its required `runtime` names (`claude-sdk` calls a model provider; `pydantic-ai` runs pydantic-ai's loop with every model call on the model runtime its `runtime_options.model_runtime` names, one of `matrix.model_runtimes`; `mock` calls no model; any agent runtime installed, by type URL), in a new temporary working directory seeded from `fixtures`, `skills` and a `setup` command, removed after the trial; `runtime_options` are the runtime's config, passed through as written; a `loop` asks again for a self-review or with the tests that failed |
| subject | `model-call` | one call per trial on the matrix model runtime its required `runtime` names (`hardline` calls a model provider through hardline; `mock` calls no model; any model runtime installed, by type URL), with its `model` resolved before anything starts; no tools, turns or working directory, so `activation`, `tool-usage`, `collect` and a `function-test` `file` are refused on it (`unobservable`) |
| subject | `code` | starts nothing: code a probe runs itself. Its `files` are digested as what was tested, and one that is not there is refused before a run |
| subject | `inspect` | a model and a solver as Inspect AI runs them: `model` (required, by Inspect's name; `mockllm/model` calls none), `model_args`, `model_base_url`, `model_roles`, `solver`, `solver_args`, `generate`, `max_retries` (5 when left out), `sandbox`. The probe starts Inspect; the subject says what with |
| probe | `http-load` | runs k6 for `warmup` then `duration`, with `load_model: closed` (`concurrency` clients, 1 when left out) or `open` (an arrival `rate`, with `concurrency` clients started before the load, 100 when left out; an arrival when every one is waiting is dropped, and counted an error); only the measured part is read, and each request sent in it is waited for until it is answered or its `timeout` (60s when left out) runs out |
| probe | `prompt` | puts the prompt to the session or the call and keeps the reply; for a session also every tool call, each round's transcript and the files named in `collect` |
| probe | `command` | runs `command` once with the subject up, in `cwd` (the experiment's directory when left out) with `env` added, its `{url}` and every other placeholder filled as a probe's are, and keeps its exit code, the last 64 KiB of what it wrote to stdout and stderr, and how long it took; one that cannot start or runs past its `timeout` (60s when left out) is the harness's failure. The program and each file an argument names are digested as what was tested |
| probe | `property` | runs one Hypothesis `test` as a campaign of `max_examples` inputs (1000 when left out), with the project's own `python` and pytest, in a fresh copy of `cwd` less `exclude`. The seed is the trial's, every phase is on, and the example database, `derandomize` and `@seed` are off; a failing input is run again alone 5 times, each in a new process and a fresh copy, and counts when it fails every time |
| probe | `api-fuzz` | runs Schemathesis once against the subject's `url`, on requests made from `spec`, `max_examples` for each operation (100 when left out), each answer held to `checks` (`not_a_server_error` when left out); each failure is sent again by `schemathesis replay` |
| probe | `fuzz-target` | runs `command`, a program that keeps libFuzzer's protocol, for `runs` inputs (100,000 when left out) from a copy of `corpus`; an input that breaks it is kept under `.ix/artifacts` in `cwd` and run again 5 times, each in new directories |
| probe | `inspect-sample` | runs one `sample` of an Inspect `task` once, in the task's own `python` environment, and reads the JSON log: the reply and tool calls (`response`), the subject's tokens and how it ended (`usage`), and what each scorer said (`inspect_scores`). It reads the task before any sample runs, for the sample's sandbox and a digest of what it asks |
| sensor | `timing` | `latency`, `ttfb`, `throughput`, and `error_rate` as a count (failed requests and dropped arrivals, of those sent and dropped), from what the load probe recorded |
| sensor | `memory` | `memory_peak`: the highest resident memory of the subject's process group, sampled with `ps` every `interval` while the probe runs |
| sensor | `activation` | `activated_correctly`: the expected skill fired (a call of the tool the session's runtime says fires a skill, claude-sdk's `Skill`, or of the sensor's `tool`, naming it whole: `review` is fired by `review` or `plugin:review`, never by `code-review-lite`), or nothing fired for a decoy |
| sensor | `tool-usage` | `tool_used_correctly`, `tool_usage_score`: the agent used a tool with the expected command (the whole word, ignoring case: `dig` is not `digest`) and arguments, called by name or run through `Bash` |
| sensor | `function-test` | `tests_passed`, `tests_pass_share`, `tests_score`: the truth's test cases run against the code in the reply, or a file the agent wrote, in a child process |
| sensor | `outcome` | `outcome_score`, `outcome_passed`: the experiment's own grader functions, run in a child process; without one, the share of the truth's `expected_facts` the reply holds |
| sensor | `text-match` | `text_matched`: the reply starts or ends with, equals, contains, excludes or matches (a regular expression) what the probe's truth or the sensor's options say; no code of your own |
| sensor | `exit-status` | `exited_ok`: the command a probe ran exited with `code` (0 when left out) |
| sensor | `wall-time` | `wall_time`: how long the command a probe ran took, from its start to its exit |
| sensor | `counterexample` | `property_held`, `distinct_failures`, `inputs_tried`: what one campaign found, whatever tool ran it. An input that did not fail again gives no `property_held` |
| sensor | `inspect-score` | `inspect_passed` (the score reached `pass_at`) and `inspect_score`, for a `scorer` of Inspect's that calls no model or one said not to (`judged: false`); `judged_inspect_passed` and `judged_inspect_score`, which never decide, for any other. A flag is raised when the task aggregates over epochs or its whole dataset |
| sensor | `usage` | tokens, `cost`, `turns`, `tool_calls`, `duration`, `rounds`, and `hit_limit`, as the runtime reported them; what it did not report (a model call's cost or turns) is left out |
| sensor | `judge` | a model scores the reply against a rubric, by one call on the model runtime `model_runtime` names or a one-turn session on the agent runtime `agent_runtime` names; its metrics are reported and never decide |
| sensor | `evaluator` | one of pydantic-evals' evaluators, named by `evaluator` with its `arguments`, reads the trial: the reply, the probe's truth `expected_output` and `metadata`, how long the probe took, and the spans that ended in the trial (matrix's `execute_tool` spans, for `ToolCorrectness`, `TrajectoryMatch`, `MaxToolCalls`). Its assertions are `eval_passed` and its score `eval_score`, but `MaxDuration`'s is `eval_duration_passed`, a time and so contended; an evaluator that calls a model (`LLMJudge`, `GEval`) gives `judged_eval_passed` and `judged_eval_score`, on the model its `model_runtime` gives, never pydantic-evals' default. ix keeps the loop: `Dataset.evaluate` is not used |
| environment | `none`, `process` | nothing; or programs started before the trials and stopped when the run ends, each bound with where it listens (`{<service>.url}`, `.host`, `.port`), which a subject's or a probe's options name |
| environment | `compose` | a docker compose project brought up once for the run (`docker compose up -d --wait`, healthchecks included) and down after it (`down -v --remove-orphans`, deferred before `up`, so a stack that came up in part still comes down); each running service bound with its first published port (`{web.url}`) and the image id it runs, in the run's bindings row; a service found stopped or unhealthy after a trial fails the run. Without `project`, the project is named for the run, and a stack a killed run left is swept; a `project` written that already has containers is refused |
| subject | `test-suite` | a Python test suite over a source tree, copied fresh for each trial and run by pytest in the copy ([test a test suite](../how-to/test-a-test-suite.md)) |
| probe | `mutant` | one mutant spliced into the trial's copy, then the tests that ran its statement; needs a `test-suite` subject |
| sensor | `mutant-kill` | `killed`: a test failed with the mutant and passed without it |

An adapter that cannot be built here (it needs what nothing supplies) is listed by `ix types`
under `unusable`, with why. An experiment that names it is still valid: `ix validate` warns
(`adapter_unbuildable`), `ix plan` prints `Runnable: no`, and `ix run` refuses it before anything
starts. A registration at fault (a config that would ignore a misspelt option, a type URL that names
another port) is listed there too, and names no type an experiment may use. An extension that could
not be loaded is a warning on every experiment (`extension_refused`), since what it would have
registered is missing.

An adapter whose review of an entry raises makes the experiment invalid (`adapter_failed`, naming
the adapter and its error). One that raises as it is built, or whose preflight does, is a requirement
that does not hold, so `ix plan` prints `Runnable: no` and `ix run` refuses it. A review and a
preflight are asked with each cell's options as its trials will have them, with one difference:
every escape is kept doubled (`${{HOME}}` in a `setup` command, which a trial is given as `${HOME}`),
so that a `{name}` the adapter reads is always one a trial still fills, and an adapter that skips
its check on a placeholder still checks the rest.

## Facets

A facet is how two adapters fit together without knowing each other. What a probe leaves behind is
a closed record under a versioned `schema` (`ix.extension.Facet`), and the run holds what a probe
returned to the facets its registration offers. What does not fit is the probe's defect: the trial is
the harness's failure (`facet`), and no sensor reads it. ix publishes six (`ix.extension.FACETS`):

| facet | record | left by |
|---|---|---|
| `load` | `Load`: what a load tool measured in its window | `http-load` |
| `output` | `Output`: a program's exit code, the end of each stream, how long it took | `command` |
| `response` | `Response`: what an agent or a model said and did | `prompt`, `inspect-sample` |
| `usage` | `Usage`: what a session or a call consumed; a fact its runtime did not report is null | `prompt`, `inspect-sample` |
| `campaign` | `Campaign`: what one search for a counterexample found | `property`, `api-fuzz`, `fuzz-target` |
| `inspect_scores` | `InspectScores`: what each of Inspect's scorers said | `inspect-sample` |

So a fourth fuzzing tool is a probe that returns a `Campaign`, and nothing in ix changes. A package's
own facet is a `Facet` of its own.

## What `ix validate` holds an experiment to

- an option its type does not take, a required one that is missing, or a value that does not fit
  is refused (`option_unknown`, `option_missing`, `option_invalid`). Values are held to their
  types as JSON data: `"8"` is not an integer. A key starting with `x-` is a note;
- a probe must be offered what it needs by every subject (`type_unfit`): a
  prompt cannot be put to a process;
- every metric named by `primary`, `guardrails` or `metrics:` must have exactly one sensor
  that provides it and can be fed here (`metric_unprovided`, `metric_ambiguous`); listing a
  sensor under `sensors:` settles an ambiguity or gives it options;
- a probe's truth key that no sensor in use reads is refused (`truth_unclaimed`), so a typo
  does not pass silently;
- `trials_in_flight` above 1 is refused (`trials_in_flight_refused`) where a type in use
  or the genre forbids overlap, or a deciding metric is contended; the fix names
  each and says `trials_in_flight: 1`. A contended metric only reported is a warning
  (`trials_in_flight_contended`);
- a `{name}` placeholder must be bound to what a trial fills it with
  (`unbound_placeholder`). A subject's options are filled with the cell's levels, so a
  factor binds them: `characterize` over `factors: {rounds: [1, 2, 3]}` with `loop:
  {strategy: self-review, rounds: "{rounds}"}` runs each level. A value that is one
  placeholder takes the level with its type (`3`, not `"3"`), and each cell's options are
  reviewed as its trials will have them. A probe's options, inline or from a file, are
  filled with the levels, the subject's options and its facets: a factor, an option every
  subject sets, or a facet every subject's type offers (`{pid}`). A loop's `prompt` fills
  `{prompt}`, `{response}`, `{until}` and `{failures}` itself. In prompt text (a probe's
  `prompt`, a `system_prompt`, a `loop`, a judge's `rubric`), a name nothing fills is sent as written and is a warning, not a
  problem, so a prompt can hold code (`print(f"{user}")`); the warning names the
  placeholder a typo is likely to be (`{sise}` for the factor `size`), and `validate`,
  `plan`, `register` and `run` each print it, and a run's record keeps it. Nothing fills a
  sensor's options, so every `{name}` in a rubric is such a warning. A name a probe takes
  from some subjects and not others is refused, written `{name}` or `{{name}}`, since the
  subjects would be put different prompts. In prompt text `{{name}}`, where `name` is
  filled there, is the text `{name}`, and every other brace is sent as written, so a
  prompt holding JSON (`{"a": {"b": 1}}`) or a template (`{{ user.name }}`, or `{{user}}`
  where nothing fills `user`) reaches the agent unchanged. So a template's own `{{model}}`,
  `{{runtime}}` or `{{workdir}}` is the text `{model}` wherever something fills that name
  there, an option every subject sets or a facet as much as a factor; write it with spaces,
  `{{ model }}`, which is never a placeholder, to send it as written whatever fills the
  name. A doubled name nothing fills that is near one that is filled (`{{sise}}` for the
  factor `size`) is warned of as a likely typo. In a subject's or a probe's other options
  `{{name}}` is always the text `{name}`: `setup: [sh, -c, 'echo ${{HOME}}']` runs `echo
  ${HOME}`. Nothing fills an environment's options or a sensor's, nor un-doubles an escape
  in them: `{name}` and `{{name}}` are sent as written, so a shell there takes its own
  `${HOME}`. Validate warns of a `{name}` there that a trial fills elsewhere (a
  `text-match`'s `contains: '{size}'` is compared as the text `{size}`, whatever the cell's
  level) and of every `{{name}}`;
- **a model-judged metric never decides.** Whether a metric is judged is its sensor's to say, not the author's. A judged metric is refused as `primary` and as a guardrail
  in every genre with a verdict (`judged_gate`); it can be reported under `metrics:`.

A metric decision has two reductions: `statistic` reduces one trial's reading to a number
(the p99 of a latency histogram) and `estimator` combines the trials (their mean; the rate
of a boolean or a count). Both default. A verdict rests on a mean, a median (6 blocks or
more) or a rate; `min` and `max` are measured, never decided on (`estimator_illegal`). A
rate's margin is in points (`10pp`) or a share, never percent (`unit_mismatch`), and below
the whole range (`1`, `100pp`); a rate's threshold is a share between 0 and 1, never 0 or 1
themselves (`invalid_value`).

## A type of your own

A package adds a type with one registration, made from its `gnx.extensions` entry point at ix's
point for the port (`ix.extension.POINTS`: `ix.subject`, `ix.probe`, `ix.sensor`,
`ix.environment`). The entry point is named for the package and that point, so only a session that
reads ix's points imports the package. ix registers every adapter it ships the same way.

```toml
[project.entry-points."gnx.extensions"]
"acme.ix.sensor" = "acme.ix_ext:register"
```

This is a whole sensor: how many of a glossary's terms the reply uses.

```python
from typing import Annotated

from gnx.config import Config
from ix.extension import POINTS, Files, Metric, Response, Sensed, SensorSpec
from pydantic import Field


class GlossaryConfig(Config):
    terms: Annotated[str, Files()] = Field(description="a file of terms, one a line")


class Glossary:
    def __init__(self, config: GlossaryConfig) -> None:
        self._config = config

    def watch(self, target):
        return None

    async def sense(self, interaction, *, truth):
        with open(self._config.terms, encoding="utf-8") as file:
            terms = file.read().split()
        text = Response.of(interaction).text
        return Sensed(values={"terms_used": sum(term in text for term in terms)})


def register(registry):
    registry.register(
        POINTS["sensor"],
        "acme.v1.sensor.glossary",
        Glossary,
        config=GlossaryConfig,
        summary="How many of a glossary's terms the reply uses.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("response",),
            metrics=(Metric(name="terms_used", direction="higher", shape="scalar"),),
        ),
    )
```

An experiment then names it by its type URL:

```yaml
sensors:
  - {type: acme.v1.sensor.glossary, terms: glossary.txt}
metrics: [terms_used]
```

**The config** derives from `gnx.config.Config`, so it is closed and frozen. Each field's type,
default and `description` are what ix checks, shows in the plan and teaches in its skill. What ix
needs to know beyond those is metadata in the field's `Annotated`:

| marker | says |
|---|---|
| `Prompt(fills=(...))` | the value is text sent to a model: a name nothing fills is sent as written, and warned of. `fills` are the placeholders the adapter fills in it itself |
| `Files(upto)` | it names a file or a folder of the experiment, or a list of them: digested as what was tested, and given to a probe or a sensor as a path that opens. `upto` ends the path where more follows it: `Files("@")` for `task.py@name` |
| `Within(directory)` | it is relative to the directory another option names, or, for `probe.<option>`, an option of the probes. A command has each file it names digested; so has an option that is `Files` too, where a file is there |
| `DefaultBy(option, {value: default})` | its default follows another option's value |
| `DefaultFrom(options)` | left out, its value is the runtime's own, which one of `options` names |
| `LeftOut(meaning)` | leaving it out is a behaviour rather than a value: what it means |
| `Choices({value: meaning})` | an open set of values, each with what choosing it means |

An option may itself be a model (`loop: LoopConfig | None`), or a mapping of names to one
(`services: dict[str, ServiceConfig]`). Put the markers on the options inside it. A list of models is
refused, and so is a model that is open.

`Duration`, `Seconds`, `Rate`, `Command` and `Text` read the forms an author writes (`2m`,
`600/m`). A rule about one option goes in its type; a rule about several is a
`model_validator(mode="after")` that raises `misfit(option, message)`, which places the problem at
one of them.

**An adapter is built with its config** as its first argument, and with what its registration says
it `needs`, each a keyword argument:

| need | given | for |
|---|---|---|
| `launcher` (`LAUNCHER`) | a `Launcher` | starting processes, each in a group of its own that ends whole |
| `runtimes` (`RUNTIMES`) | `Runtimes` | running an agent or making a model call on matrix's runtimes, at its `agent-runtime` or `model-runtime` point |
| `sessions` (`SESSIONS`) | `Sessions` | sharing an agent session or a model call (a `Respondent`) between a subject and a probe, by the handle the subject offers as its `respondent` facet |
| `judge_models` (`JUDGE_MODELS`) | `JudgeModels` | a pydantic-ai `Model` that makes its calls through a matrix model runtime, as a pydantic-evals judge needs |
| `mutant_sources` (`MUTANT_SOURCES`) | `MutantSources` | asking which mutant sources are installed |

An environment and a sensor are built once for a run; a subject and a probe once for each trial,
since what fills their options may differ. Each point holds what is registered there to its port
(`ix.extension.PORTS`): a class that lacks one of its members is refused at registration. What else
an adapter can say is a separate optional Protocol, read with `isinstance`: `Preflight`, `Review`,
`StandIn`, `ModelCalls`, `SpanReader`, `Liveness`, and for the scope a run hands an environment,
`Traced` and `Recorded` (with the `Attribution` it yields). `JudgeModels` and `SpanReader` have one
user each and are provisional.

## A genre of your own

A genre is a YAML file. A package registers each of its own at `ix.genre`, under the genre's type
URL, as what gives the file (its entry point is `"acme.ix.genre"`):

```python
from importlib.resources import files

from ix.extension import GENRE


def register(registry):
    registry.register(GENRE, "acme.v1.genre.soak", lambda: files("acme") / "soak.yaml")
```

A lab keeps its own in a `genres/` directory beside its experiments; `ix genres --lab <dir>` lists
them. A name belongs to the package that owns its namespace (`ix` owns `ix.*`). A file that names
another genre than it is registered as, or that cannot be read, is refused alone, and `ix genres`
says why.
