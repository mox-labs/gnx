# Changelog — ix

## Unreleased

### Added

- **What the claim covers: `covers: these-probes | probes-like-these`.** The hypothesis, the plan,
  the registration and the report say which. `these-probes`, the default, reads as before.
  Under `probes-like-these` each probe is one unit of evidence, however often it is repeated
  (`probes_below_min`; `few_probes` warns under 20). The report shows both ranges, and the verdict
  rests on the one claimed. No plan digest moves unless `covers: probes-like-these` is written.

### Changed

- **The floor is on blocks, not repeats.** A genre's `repeats.min` is now `repeats.min_blocks`: the
  fewest blocks (repeats x probes) in a cell. 200 probes read once each are accepted, and the plan
  says what one repeat cannot show. A genre file of your own needs the key renamed.
- **A bound the decision never reads is refused** (`decision_inapplicable`): a margin under
  `superiority` or in a genre that compares nothing, and a primary's `threshold` in one that compares.
  Each was ignored without a word.
- **Too much lost decides nothing.** A decision, or the check of the control against itself, is
  `inconclusive` when fewer than half its planned blocks gave a value on every side, or when the
  harness or a sensor lost more of one side's than chance explains. A variant that lost 47 of its 50
  trials held on the other 3.
- **In a pass rate, a trial the subject failed is one failure**, for every subject, the control too.
  It used to fail the whole finding, and one of the control's left a comparison `inconclusive`. A
  claim of no worse holds only if it also holds without the blocks the control failed, on half the
  blocks planned or more. Where a number or a count decides, and under `equivalence`, the old rule
  stands; where no rate does (`characterize`, `mutation-score`, `check`) every rate leaves such
  trials out, as before.

### Fixed

- **A mutant applied again no longer counts as new evidence.** A genre may cap its repeats
  (`repeats.max`), and `mutation-score` and `mutation-regress` do, at 1 (`repeats_above_max`).
- A cell that the control's failures left `inconclusive` no longer loosens the correction for the
  other decisions of the run.
- The `characterize` example of `ix --skill` used `estimator: max`, which has no interval.

## 0.13.0 — 2026-12-24

### Added

- **Fuzzing: the genre `fuzz`.** Each trial is one campaign, a search from a seed of its own for an
  input that breaks a property. Its verdicts are its own: `falsified` (exit 17, a new code), once an
  input breaks the property every one of the 5 times it is run again alone, or the program under test
  dies in two campaigns; `not falsified` (exit 0), with the one-sided 95% upper limit
  on the chance that one such campaign finds something, for each probe alone; and `inconclusive`. It
  never says `holds`. `ix plan` says what a clean run could show before it runs.
  - Probes: `property` (a Hypothesis test, by the project's own pytest), `api-fuzz` (Schemathesis,
    against a subject that offers `url`), `fuzz-target` (a program that keeps libFuzzer's protocol).
    The last has been run only against a small program that keeps the protocol, not against a target
    built with libFuzzer, Atheris or cargo-fuzz.
  - Sensor `counterexample` (`property_held`, `distinct_failures`, `inputs_tried`) and subject
    `code`, for code that nothing has to start.
- **Inspect AI's tasks as trials**: subject `inspect`, probe `inspect-sample`, sensor
  `inspect-score`. One trial is one sample, run once by Inspect in the task's own environment. A
  scorer not known to call no model is read as judged, and never decides; the model under test never
  grades itself; a `local` sandbox is refused unless the subject names it. ix depends on none of
  Inspect, Hypothesis and Schemathesis.
- **pydantic-evals' `StructuredJudge`** (its 2.81 on) is one of the `evaluator` sensor's judges: it
  asks several questions in one model call, on the model runtime the sensor names.
- **A command's wall time**: the `command` probe keeps `duration_s` in its `output`, and the new
  sensor `wall-time` reads it as `wall_time`, in ms. `timing` still reads a load probe alone.
- **Every facet is a closed, versioned record** (`ix.extension.Facet`; `FACETS`: `load`, `output`,
  `response`, `usage`, `campaign`, `inspect_scores`), and the run holds what a probe returns to those
  its registration offers. What does not fit is the harness's failure (`facet`).
- **`ix plan` lists what waits for a trial** (`Waits`, `waits` in `--json`): each entry with an option
  that holds what only a trial fills. Everything else about the entry is checked at `validate`, for
  every combination of the factors' levels.
- `ix --skill -r types` and `ix types --json` give each type's options as its config has them, in the
  document as a JSON schema.
- A subject or an environment may say `fresh`, that a trial leaves nothing in it for the next.
- `ix --skill -r fuzzing` and `ix --skill -r inspect`, a how-to for each, and three examples with
  something to find: `examples/fuzz-function`, `examples/fuzz-api`, `examples/inspect-solvers`.

### Changed (breaking)

An adapter's options are a pydantic model, and one registration says everything ix knows of an
adapter. The option language of the kind files is gone, and with it the files.

- **An entry says `type:`, where it said `kind:`.** `type: process`, in every subject, probe, sensor
  and environment, and in a probe file's frontmatter. An experiment that still says `kind:` gets one
  error that shows the new form.
- **Every experiment registered before must be registered again.** The design is frozen under another
  form (`ix.v2.registered-design`), so an older registration cannot be compared: `plan`, `register`,
  `deviations` and `run` refuse it, saying so. Move the old `*.registration.json` away and
  `ix register` the experiment. A run recorded before is listed by `ix runs`; `report` and
  whatever else reads its design refuse it, and it is read with the ix that wrote it.
- **`ix kinds` is `ix types`, and `ix.kinds()` is `ix.types()`.** `--json` prints `ix.v1.types`:
  `types`, `unusable` (with why) and `quarantined`. It takes no `--lab`. `ix --skill -r kinds` is
  `-r types`. `ix.Kind`, `ix.Kinds` and the records of `ix.domain` for each family are gone;
  `ix.Types` and the specs (`SubjectSpec`, `ProbeSpec`, `SensorSpec`, `EnvironmentSpec`) are what
  there is.
- **An adapter is built with its config** (`Adapter(config, **needs)`), and no member of a port takes
  options any more: `reach(name, *, base)`, `apply(target, *, seed)`, `budget_s()`, `watch(target)`,
  `sense(interaction, *, truth)`, `up(*, base, scope)`, `requirements(*, base)`, `review(around)`,
  `model_calls()`, `stand_in()`, `reads_spans()`. A subject and a probe are built for each trial, so
  what one keeps does not outlive it. `ix.extension`'s docstring holds a whole sensor to copy.
- **A problem or a warning inside an option is at its own path**: `subjects.agent.loop.prompt`,
  `environment.services.db.command`, where a placeholder in either was said of the whole `loop` or
  `services`. Of a loop, `prompt` and `until` alone are prompt text: a `{name}` nothing fills in its
  `rounds` is refused, as in any other option.
- **The registration is the declaration**: `config=` is the closed model (`gnx.config.Config`), and
  `declares=` the spec of the port. The entry-point group `ix.kind` is gone; so is a lab's `kinds/`
  folder, where a type could be declared with no adapter.
- **A genre is registered at `ix.genre`**, a point like the others, as what gives its YAML file; the
  entry-point group `ix.genre` is gone. A lab's `genres/` folder is read as it was.
- **Options are held to their types more strictly.** `"8"` and `8.0` are no integers, and `true` in a
  command is no text. A value a factor fills is checked at `validate` for every cell, where a wrong
  one used to fail its trials; so are an Inspect `sample` that names several, a judge with no rubric,
  and a `mutant` probe beside a subject that is no `test-suite`.
- **A default time is shown in seconds**, whatever unit it is written in: the `memory` sensor's
  `interval` is `0.2s` in a plan and a registration.
- **Problem kinds**: `kind_unfit` is `type_unfit`, `kind_unimplemented` is `adapter_unbuildable`, and
  `kind_rejected` is `extension_refused`, an extension that could not be loaded. `kind_invalid` is
  gone. A judge that names two runtimes is one problem, at `agent_runtime`. In the plan,
  `unimplemented` is `unbuildable`.
- An event and a span name the environment's `type` (`ix.environment.type`), and a run's record keeps
  a sensor's files under its type (`sensors.outcome.graders`).
- **`Respondent.answer` takes one `Asked`** (the prompt, the canned reply, the `Feedback` tests, the
  files to collect), and returns facets.
- `ix.extension` no longer has `SubjectConfig`, `ProbeConfig`, `EnvironmentConfig`, `SelectedSensor`,
  `seconds`, `duration_of` and `arrivals`: a config's field has the type (`Duration`, `Rate`).

### Changed

- **A subject whose program ends during a probe fails with the reason `died`**, not `exited`, which now
  means only that it ended before it was up.
- **`Outcome` and `VerdictForm` have new values** (`falsified`, `not falsified`; `falsify`), and
  `ix.v1.report` has `analysis.findings[].searches`, `ix.v1.design` `shared`. A reader that matches
  every outcome meets two it does not know, on a `fuzz` run alone.
- **`ix.Problem` and `ix.extension.Problem` are `gnx.problems.Problem`**, the one record every
  component shares. `ix.extension.problem` still makes one, and refuses a kind ix does not have.
- **`IxError` is a `gnx.errors.GnxError`.** An adapter that builds a runtime catches `GnxError` where
  it caught `matrix.MatrixError`.
- **An agent runtime's config type says what its sessions do** (`capabilities()`), and a runtime
  declares itself a stand-in with `declares=matrix.RuntimeSpec(stand_in=True)`, as matrix 0.14 asks.
  `Runtimes` answers as it did.
- **`Root(registry=...)` closes the registry it is given.** Register your adapters first.
- Requires matrix 0.14 and gnx 0.4.

### Removed

- **The probe `inspect-task`**, which was declared and never had an adapter. An experiment that
  named it could be planned and never run; `inspect-sample` is what runs.

### Fixed

- **An edit to what a registered run reads is a deviation** where it was not: the script of a
  `process` environment's service, and the first file a `*` matches when it matched none before.
- **A prompt that asks nothing is refused**: a probe file with no text after its frontmatter was valid,
  and put an empty prompt.
- The judge in `docs/how-to/evaluate-an-agent.md` is YAML that parses: its rubric ends in a question
  mark, which a plain value inside braces may not.
- `ix mutants sample` puts a space between a census and the source it came from.
- **A header named `x-...` is in the probes' digest and the plan's.** Every key starting with `x-` was
  left out as a note, at any depth, so changing the header `x-mode` a probe sends moved neither. A
  note is now one that sits beside an entry's options; one inside an option is digested.

## 0.12.0 — 2026-12-18

### Changed

- **Extensions register at `gnx.extensions`.** The entry-point group `matrix.extensions` is
  renamed, with no alias: an extension written for the old group changes that one line of its
  `pyproject.toml`.
- **An agent session on `claude-sdk` needs `gnx-sdk[claude]`.** matrix 0.13 made the Claude
  Agent SDK an extra. Without it `ix plan` lists the session under `Runnable: no`, with the
  install line as the fix. Sessions on `pydantic-ai` and `mock`, model calls, judges and
  every other kind run from the plain install.
- Requires matrix 0.13.

## 0.11.0 — 2026-12-14

What a reader of `ix --skill` and a user of `ix plan` will notice. Four first-time agents
were given the installed commands and told to learn only from what they print; this is what
the one who compared two prompts met.

### Changed

- **`ix --skill` opens with a first result that needs nothing but ix**: two system prompts
  compared on the `mock` runtime, taken through `validate`, `plan` and `run --dry-run`, with
  what a dry run shows (the harness and the graders work) and does not (anything about either
  prompt; every subject gets the probe's `mock_response`, so it never shows a difference
  between subjects). The k6 quick start follows it as the example whose run gives a verdict,
  and says what it needs.
- **A new reference, `ix --skill -r prompts`**: the same experiment whole (two subjects that
  differ in `system_prompt` alone, a `probes/` folder, a text rule that decides and a judge
  reported beside it), the order of work, the lines that print each probe's grades from a
  run's record, what to do for a quality that seems to need a judge (a refusal, a tone), and
  an `outcome` grader module with the experiment that names it. The rule that a judged metric
  never decides is unchanged.
- **The skill installs `gnx-sdk`** (`uv tool install gnx-sdk`, `uvx --from gnx-sdk ix ...`) and
  names no git tag. It said "ix is on no package index" and built a tag from the running
  version, which inside gnx-sdk is gnx-sdk's and named no tag. The mutation reference says
  ix-cosmic-ray comes with gnx-sdk. The README keeps the from-a-tag line for ix alone.
- **The order of the skill**: what ix is for, the first result, what the person decides, the
  commands, the errors, the references; then the genre table and what each kind needs of the
  host, which were before the quick start. Nothing was removed.
- **`ix plan` ends with the dry run when a subject calls a model and nothing is registered**:
  `Next: ix run <path> --dry-run (mock replies: ...); then a pilot (--exploratory --repeats N),
  then ix register <path>`, where it said `Next: ix register <path>`. A plan of a service, or
  of stand-ins, ends as before.
- **`ix plan` under `Model calls` says what it did not check** when the run would call a
  model: `not checked here: a login, a key, or that the provider answers`. The plan's
  `Requires` line for an agent runtime holds when the runtime builds and takes the session's
  options; it starts nothing, so it is `yes` with no Claude Code CLI and no login. The skill
  says so where it said the plan lists a runtime that cannot start.
- **Terms are defined where a text first uses them** (matrix's agent runtimes and hardline's
  model calls, stand-in, gate, truth, sensor, facet, cell, block, the A/A check, contended),
  the `agents` reference lists the sensors one to a line, shows a `definition` agent file and
  says what `model` takes on each runtime, and the `kinds` reference says how to print one
  kind alone. References to files a reader cannot reach are gone or say where the file is.

### Fixed

- **A plan that said `Runnable: no` still ended `Next: ix register <path>`.** It ends
  `Next: fix what Runnable lists, then ix plan <path> again`, registered or not.
- **The skill announced a `Runnable` line that is printed only when the answer is no.** It
  says so; the output is unchanged.

`--json` documents, exit codes and flags are unchanged: the `Next:` lines and the line under
`Model calls` are terminal text only.

## 0.10.0 — 2026-12-14

### Changed (breaking)

- **The hardline model runtime is named `hardline`**, matrix 0.11's short name for
  `matrix.v1.model-runtime.hardline`: `runtime: hardline` (a `model-call` subject),
  `model_runtime: hardline` (a judge, a judge evaluator), where each was
  `matrix-hardline.v1.model-runtime`. The old id is no alias: `ix validate` passes it as an
  installed runtime's name might be, and `ix plan` says `Runnable: no`, naming the registered
  ones. A run's rows record the type URL, so rows from before name the old one. The kinds'
  `choices` list the new name.
- **ix depends on `matrix>=0.11,<0.12`, and no longer on `matrix-hardline`**, which matrix 0.11
  folds in. A run's recorded `versions` now always include `hardline`: matrix's built-in
  runtime declares it drives it.
- **ix's `matrix.extensions` entry points are named `ix.<point>`** (`ix.ix.sensor`,
  `ix.component`), as matrix 0.11.0 requires: an extension of ix's points names its own the same
  way (`"acme.ix.sensor" = "acme.ix_ext:register"`).

### Fixed

- **A package a runtime drives is recorded at the version of the distribution that installs it.**
  Inside `gnx-sdk` a run's provenance said `"hardline": "not installed"` while hardline made its
  calls, since no distribution has that name there.

### Changed

- **A run's provenance names the distribution that installs ix and matrix, with its version**
  (`gnx-sdk 0.0.1` from the one wheel; `ix` and `matrix`, as before, installed apart), and each
  runtime the distribution that installs the package that registered it. The registration's,
  the manifest's and a selection map's `ix_version` is that distribution's version.
- **`ix.__version__` is the version of the distribution that installs the `ix` package** when
  the metadata names exactly one (`gnx-sdk`'s from its wheel), else of the one named `ix`, read
  on first use rather than on `import ix`; `ix --version` reads it only when asked.
- **An installed genre or kind owns its namespace when the distribution declaring its entry
  point alone installs the package it is in**, read through `matrix.distribution_of`; one
  pointed into another distribution's package owns nothing.
- **`gnx ix` runs this command line** (2026-12-11): ix declares it in the `gnx.commands`
  entry-point group, with the `ix` script's value; `ix` is unchanged.
- **`ix validate` refuses `FunctionEvaluator`** (`option_invalid`), saying it takes a Python
  function, which a spec cannot give. pydantic-evals exports it from 2.66, and ix offered every
  evaluator that package exports. The evaluators a spec can name are listed in the refusal as
  before. `docs/design/2026-10-19-record.md` §33 has the reasons.
- requires pydantic-evals >= 2.68, and matrix with pydantic-ai-slim >= 2.68 (matrix's Security
  entry names the three advisories that floor passes).

## 0.9.0 — 2026-11-07

On matrix 0.10, which depends on no model runtime; ix depends on the `matrix-hardline` bridge so
it works as installed. `docs/design/2026-10-19-record.md` §30 has the reasons. It adds mutation
testing (§32): whether a test suite fails when the code is wrong, estimated over sampled
mutants. Each entry compares with 0.8.0.

### Security

- floors raised past known advisories: httpx2 >= 2.12 (GHSA-8xx6-hgc6-gc2m, GHSA-h4x7-gw46-3wm6, GHSA-pf96-p4fj-6566)
- floors raised past known advisories: opentelemetry-api >= 1.45.1 (GHSA-xcq7-p3pf-p88h)

### Changed (breaking)

- **`ix.v1.analysis.compare` compares two booleans paired** (ruling R1). The interval of the
  difference of two booleans' rates is now Tango's score interval of the paired table of
  blocks, which only the blocks where the two sides disagree move. It replaces Newcombe's
  method 10, which ignored the pairing.
  - **The verdict of an existing `compare` or `regress` on a boolean primary can change, and
    no digest moves.** A run analysed again under 0.9 may decide differently from the one 0.8
    reported.
  - Where the two sides agree block by block, the interval is narrower. Two suites that kill
    the same 100 mutants bound a loss near 3.7 points, where the unpaired interval reached
    about 11, so non-inferiority at 5pp holds where it could not.
  - Where they disagree as independent sides would, it is about as wide as before. It is
    wider only where they disagree more often than that, the two sides negatively
    correlated.
  - A decision's `method` reads `tango (paired)` where it read `newcombe`. A count's difference
    keeps `newcombe (clustered wilson)`: its units do not pair.
  - Calibrated by simulation through `analyze()` (§32): a false `holds` at most 2.2% where
    2.5% is stated, and 95% intervals covering 94.8% to 97%. The named weakness: where only
    one side ever loses, a false `fails` reaches 4% (2.5% stated).

- **hardline is named by the bridge's type URL**: `runtime: matrix-hardline.v1.model-runtime`
  (a `model-call` subject), `model_runtime: matrix-hardline.v1.model-runtime` (a judge, a judge
  evaluator), where `hardline` was the short name. The kinds' `choices` say so. ix's code names
  no model runtime: its layer map forbids `hardline` and `matrix_hardline` in every layer.
- **`matrix.models` is no setting ix reads.** A model runtime's registry is its own config: a
  subject's or a judge's `runtime_options.models` for hardline, or hardline's own tiers.
  `provenance.settings` records `matrix.model_runtimes` in its place.
- **A `pydantic-ai` session names its model runtime**: `runtime_options.model_runtime`, one of
  `matrix.model_runtimes`, built afresh for each trial; its `models` option is gone. Its
  sessions' rows drive `pydantic-ai-slim` alone.
- **The versions a run records** are ix's, matrix's and each distribution an installed runtime
  declares it drives, where they were ix's, matrix's and hardline's.
- **A `model-call` subject's usage facet** keeps the neutral reply's facts: `backend`,
  `attempts`, `retries` and `fallback_from` are gone from it (they are the model runtime's own
  record, the session row's `provenance`).
- **`ix.Kind` is the union of four records, one per family** (review D5, ruling Q7):
  `SubjectKind`, `ProbeKind` (adds `duration`), `SensorKind` (adds `metrics`, at least one,
  `truth` and `confusion`) and `EnvironmentKind` (adds `service_keys`), each exported from
  `ix.domain`; which one a declaration is comes from the family segment of its `name`. **Kind
  files are unchanged.** Code that built `ix.Kind(...)` names its family's record; code that
  called `ix.Kind.model_validate(data)` calls `pydantic.TypeAdapter(ix.Kind).validate_python`.
  `ix kinds --json` shows each kind with its own family's keys alone: a subject kind has no
  `metrics`, `truth`, `duration`, `confusion` or `service_keys`. A kind file that holds a key
  of another family's is refused `kind_invalid` at that key, naming the family that declares
  it; a sensor kind file with no `metrics` is `missing_key` at `metrics`, where it was
  `kind_invalid`.

### Added

- **Mutation testing** (ruling Q-MUT, its design and rulings Q-MUT-R and Q-MUT-G). The
  `mutation-score` and `mutation-regress` genres are data only, over existing analyses: an
  estimate of the share of sampled mutants a suite kills, and paired non-inferiority of a
  changed suite on the same mutants. The kinds:
  - **`test-suite`**: the subject, a fresh copy of the tree per trial, imported ahead of an
    editable install, with where each scope module came from checked on every run;
  - **`mutant`**: the probe, one mutant spliced into the copy and the tests that ran its
    statement run (not only its line: a test that short-circuits a multi-line condition
    before the mutated line is still run against it). A kill counts only when the failing
    test fails again alone on the mutant and passes alone without it; each run of the suite
    has a temporary directory of its own;
  - **`mutant-kill`**: the sensor, the boolean `killed`.

  Timeouts are relative to the baseline and read as unread, never killed. A probe marked
  `equivalent` runs nothing. `ix --skill -r mutation` teaches all of it.
- **`ix mutants sample|map|read`** and **`ix.mutants`** (`sample`, `map`, `read`), provisional
  (ruling R2):
  - `sample` draws the mutants and pins them as `probes/m-<id>.yaml`, and makes each suite's
    selection map from coverage.py's per-test contexts in the suite's own environment, with
    coverage's tracer core: sys.monitoring's (Python 3.14's default) records a line once,
    so a second test that ran it would never be selected;
  - `map` makes the maps alone, for probe files another tool wrote;
  - `read` lists the survivors (an assertion gap, or a coverage gap) and the pruning candidates
    a greedy keep set leaves, for confirmation on a fresh, disjoint sample.

  ix depends on neither coverage.py nor pytest-cov: a suite without them is refused, and
  told to install pytest-cov.
- **A mutant source is an extension point of its own**, `ix.mutant-source` (`MUTANT_SOURCE`).
  It is held to `MutantSource` (`mutations(text) -> Mutations`, each a `Mutation`: key,
  operator, span, replacement; and `Unmade`). The installed sources are handed to an adapter
  as `MutantSources` (the `mutant_sources` need). All are in `ix.extension`, provisional until
  a second source registers.
  - ix ships no source: `ix-cosmic-ray`, installed beside ix, adds cosmic-ray's operators. With none
    installed, sampling and validation say so.
  - A probe file of kind `mutant` from any tool runs without a source.
 (owner ruling, panel 10-09 §6, reaffirmed as Q5):
  `ix run <path> --detach` starts the run in a process of its own and returns once it has
  opened its record, with its status; `ix status <run>` says where a run stands (running or
  how it ended, trials carried out of those planned, the process writing it); `ix events
  <run> --follow` prints its events until it ends, however it ends; `ix stop <run>` stops it
  as Ctrl-C does. Each prints `ix.v1.status` and exits as it says: 13 while the run runs, 0
  once it completed (no verdict: `ix report` gives that), 12 stopped or its process gone, 8
  failed. No new exit code. In the library: `ix.start`, `ix.status`, `ix.events`, `ix.stop`
  and `ix.Status`. `CONTRACT.md` has what each promises. `--follow` and `stop` refuse a run
  still written on another host (`usage`), whose end this host cannot see, so a follower
  always ends.
- **`ix run --run-id ID`** (`ix.run(run_id=)`) names the run; an id a run is kept under
  already, or one that is no safe directory name, is refused (`usage`).
- `python -m ix` runs the command line.

### Removed (breaking)

- **A model runtime that "gives no pydantic-ai Model" is no longer `Runnable: no` for a judge
  evaluator**: every model runtime can judge, through `matrix.pydantic_ai_model`.

### Changed

- The judge's model is built by matrix (`pydantic_ai_model`), and closed through
  `matrix.SupportsAclose`; an error's `fix` and the tracer provider's span processing are read
  through declared types, not by name.
- ix depends on `matrix>=0.10,<0.11` and `matrix-hardline>=0.1,<0.2`.
- `ix --skill -r kinds` says which keys every kind declares and which each family adds, read
  from the records.
- **The skill no longer hand-lists a runtime's config keys** (review D8): `runtime_options`
  points to `matrix describe <the runtime's type URL>`, which lists them from the runtime's
  own declaration. The lists for `claude-sdk` and hardline's model runtime had already
  drifted from it. `ix --skill -r running` has a **Long runs** section: `--detach`,
  `status`, `events --follow` and `stop`, with their exit codes.
- **The probe screen is skipped when no probe was read more than once by any subject** (design
  C2): one reading has no spread, and a floor or a ceiling restated it, so every survivor of a
  mutation run was labelled `floor`, to be fixed.
- **ix's `matrix.extensions` entry points name its points** (`ix.subject`, `ix.probe`,
  `ix.sensor`, `ix.environment`, `ix.mutant-source`, `component`, `payload-type`), as matrix
  0.10 reads them, so a
  session that reads none of them (a recon survey) does not import ix. ix's root asks for
  matrix's points and its own. A third party's adapter declares its family's point the same way
  (`"ix.sensor" = "acme.ix_ext:register"`).
- **The plan shows an agent session's `tools` left out** (ruling Q2): `subjects.<name>.tools`,
  every tool the runtime offers (default), from the kind, where it was not listed at all. What
  it means is unchanged. A kind declares such a meaning on an option whose absence is a
  behaviour rather than a value, `Option.left_out`, which the skill and `ix kinds` show too.
- ix's experiment runs keep no matrix deadline, as before: matrix 0.10 gives each component an
  hour unless told otherwise, and ix now says `deadline_s=None` for the one matrix run an
  experiment run is.

### Fixed

From a cold read of the docs and the skill by first users (2026-11-07):

- **The next step after a run that exits 0 is that run's own.** Every such run printed one
  hint, "register and run it for one; ... `ix report` gives its verdict", after a verdict
  that held, an indication, a dry run and a mutation run alike. Now `exit.next` (and the
  `Next:` line) says: after a genre that gives estimates, that it gives no verdict, and for a
  mutation run `ix mutants read <run directory>`; after a dry run, to hold each estimate to
  its canned grade and then pilot; after an indication, to register and run; after a verdict
  that holds, to act on it within the warrant. `EXIT_NEXT["ok"]`, which `ix status`, `ix
  validate` and the skill's exit table read, says `ix report` "reads what it found" in place
  of "gives its verdict".
- **A dry run's findings are not marked as a verdict.** Their heading says to hold each
  estimate to the grade its canned reply should get, and their outcome is printed plain.
  `examples/harness-integrity` states the readings it should give (`tests_passed` 0.25,
  `tests_score` 0.375), so its `fails` reads as the grading working.
- **`ix --skill -r mutation` gives ix-cosmic-ray's install line** in full, at its release's
  tag, where it said `--with "<its git URL>"`; so does the refusal when no mutant source is
  installed. It also says the package under test need not be installed.
- **pytest-cov's install names uv's form first**: `uv pip install --python <suite python>
  pytest-cov`, since an environment `uv venv` made has no pip. The refusal's fix and the
  skill both give it.
- **`ix mutants sample` names the five operators that made the most mutants** and how many
  more, where it listed every operator on one line; `--json` keeps every one. A label of 13
  characters (`Subject tests:`) is followed by a space.
- **`ix plan` of an experiment a stand-in answers points to `ix run <path> --exploratory`**
  (cold read, round 2), where it said `ix register`, whose run would exit `simulated` (16)
  with no verdict. `Plan.work.stood_in` names the entries on a mock runtime.
- **The plan's Design table never breaks a setting's path** (cold read, round 2): at the
  default width it wrapped `probes.<id>.collect_limit` mid-word. The path column is as wide
  as its longest path and the value folds; where even a narrow value cannot fit beside it,
  each setting is a `path: value (from)` line of its own.

### Documentation

- **The README is the entry**: what ix is, install (and the route from a clone), a first run
  that calls no model, reading a result, your own experiment. Its reference sections moved,
  whole, into `docs/`: `reference/` (terms and commands, genres, kinds, registration and
  runs, settings, the library, output), `explanation/` (what ix is, the verdict's method)
  and `how-to/` (comparing two services, testing a test suite). `docs/index.md` lists them.
- The README's agent example gives its probe a `mock_response`, so its dry run reads as it
  says; the plan's `Runnable` line is described as it is printed (only when a requirement
  does not hold).
- `SECURITY.md` points vulnerability reports to the repository's private reporting, where it
  said to open a public issue.
- `docs/how-to/evaluate-an-agent.md` has a two-prompts comparison (two subjects that differ
  only in `system_prompt`, which is inline text; `definition` takes a prompt kept in a file).
  The README says where a run's record lands and where the clone's environment is built.

## 0.8.0 — 2026-11-06

`docs/design/2026-10-19-record.md` has the reasons for this release's changes, in §28 and §29, and
`CONTRACT.md` what each surface it changed now promises. **Amend every registration once**
(`ix register <path> --amend --reason "ix 0.8: kind defaults and the registered form"`): the
plan digest of every experiment moves, with the kind defaults and the registered design's new
form below.

### Changed (breaking)

- **The extension contract is one public module, `ix.extension`** (the name is provisional
  until the owner picks one). It holds everything an adapter author writes against: the
  extension points (`POINTS`) and the port each holds to (`PORTS`); the four needs
  (`LAUNCHER`, `RUNTIMES`, `SESSIONS`, `JUDGE_MODELS`) with the Protocol of what each is
  given (`Launcher`, `Runtimes`, `Sessions` with the `Respondent` it holds, `JudgeModels`)
  and matrix's runtime points (`AGENT_RUNTIME`, `MODEL_RUNTIME`, `Point`); the family
  ports and every optional role (`Preflight`, `Review`, `StandIn`, `SpanReader`,
  `Liveness`, and for a scope `Traced`, `Recorded` with its `Attribution`); the records and
  errors an adapter speaks in (`Target`, `Interaction`, `Sensed`, `Requirement`,
  `Surroundings`, `StoodIn`, `SubjectError`, `HarnessError`, ...); and the option helpers
  (`seconds`, `arrivals`, `placeholders`, `problem`). The need Protocols were private
  (`Launcher` in `ix.adapters._out.processes`, `Runtimes`, `Respondent` and the sessions
  table in `matrix_agents`, `JudgeModels` in `evaluators`), and `SpanReader`, `Recorded`
  and `Attribution` were exported nowhere; ix's own adapters now import them from
  `ix.extension` as a third party's do. `JudgeModels` and `SpanReader` are provisional.
  Import the ports from `ix.extension`: `ix.domain` no longer exports them, nor `Target`,
  `Bindings`, `SubjectError`, `HarnessError` or `TrialError`. `ix.domain` holds what ix
  returns; `ix.extension` what an extension implements and is handed.
- **A kind option's default is declared data.** `ix.v1.kind`'s `Option` gains `default`
  (the value an entry that leaves the option out is carried out with) and `default_from`
  (the options that name the runtime whose own value it is then, which ix cannot know). A
  default must fit its option's type and allowed values, hold no placeholder, and stand on
  an option that is not required; `default_from` names other options of the kind. Every
  "N when absent" moved from a built-in kind's prose into its declaration (`prompt`'s
  `timeout` 600s; `http-load`'s `timeout` 60s, `warmup` 0s, `method` GET; `process`'s
  `startup_timeout` 30s and `cwd` `.`; `compose`'s `wait_timeout` 120s and `build` false;
  `memory`'s `interval` 200ms; `function-test`'s `timeout` 30s and `pass_at` 1; `outcome`'s
  `timeout` 30s and `pass_above` 0.5; `text-match`'s `ignore_case` false and `strip` true;
  `judge`'s `repeats` 1 and `pass_at` 0.5), and the adapter constants that duplicated them
  are gone. An agent session's `model` and `max_turns`, a model call's `model`, a judge's and
  an evaluator's `model` declare `default_from`. An agent session's `tools` is unchanged:
  what it means left out awaits a ruling.
- **A mapping option is declared key by key, and a default may follow another option.**
  `Option` gains `fields` (a mapping's fixed keys, each declared as an option is) and
  `entries` (what each value is, where the author names the keys), and `default_by` (a
  default that follows the value of an option beside it: `{option, values}`). A placeholder
  in a default is allowed only where an option enclosing it `binds` it; `default_from` may
  name `subject.<option>` for a probe or a sensor. Defaults fill inside a written mapping,
  the plan shows each at its dotted path (`environment.services.<name>.startup_timeout`), a
  registration freezes them, an adapter is given them merged deeply with what is written,
  and validation holds a written mapping to its declaration key by key. With them:
  an agent session's `loop` declares `strategy` (required), `rounds` 3, `until`
  `SOLUTION_VERIFIED`, `test_timeout` 30s and a `prompt` that follows the strategy (each
  strategy's wording, until now the adapter's text, is the declaration's); a `process`
  environment's `services` declares each service's `command` (required), `url`, `ready`,
  `cwd` `.`, `env` and `startup_timeout` 30s; `http-load`'s `concurrency` follows
  `load_model` (`closed`: 1, `open`: 100); `activation`'s `tool`, left out, is said to be its
  subjects' runtime's. New options: an agent session's `setup_timeout` (300s), and the
  prompt probe's `collect_limit` (1,000,000 bytes). **An open model's clients were 10 seconds
  of arrivals and at least 100; they are 100 unless written**, so above 10 arrivals a second
  a subject that answers slower than 100 / rate seconds has arrivals dropped, each an error:
  write `concurrency` to hold more. A default that follows an option a cell fills must be
  written (`option_missing`). The digests of experiments that leave any of these out move.
- **The design holds every default it carries an entry out with** (`Design.defaults`, by
  entry: `environment`, `subjects.<name>`, `probes.<id>`, `sensors.<kind>`), and its
  provenance lists each, from `kind` with the kind's type URL, and each value left to the
  runtime, from `runtime`, naming it: `SourcedValue.origin` takes `kind` and `runtime`. The
  plan shows them; `ix plan` prints a runtime's as `(unknown to ix)`. A registration freezes
  the defaults, so a default that moves is a deviation (`design.defaults.probes.<id>.timeout`)
  and never a silent change of a registered run. **Every plan digest of an experiment whose
  kinds default an option it leaves out moves once: amend each registration**
  (`ix register <path> --amend --reason "kind defaults frozen"`).
- **An adapter is given every default with what is written.** A run hands each entry's
  options as carried out (as written, each default filled in) to its adapter, and so do a
  preflight and a review; a stand-in, whose answer is written in the entry's place, sees the
  entry as written. An adapter that read an
  option with a fallback of its own reads it as given. `python_checks`' `run_cases` and
  `run_grader` take their `timeout_s` from the caller, always.
- **The plan digest is over a declared, versioned form, and the registration freezes the
  same form.** A registration's `design` is `ix.v1.registered-design` (`design_form`),
  built key by key from the design rather than dumped from its fields, and the plan digest
  is the digest of that form with the experiment's operative digest, the probe set's, the
  trial count and the schedule's. An internal rename moves no digest and leaves no value
  uncompared; a key added later is left out when absent. The hypothesis sentences and the
  provenance are not in the form (they were never compared), so a registration holds
  neither. Every plan digest moves once with this release, with the defaults above: amend
  each registration once. The example plans' digests, and the `--skill` examples' of each
  built-in genre, are pinned by `tests/test_plan_digest.py`: a change that moves one
  updates the literal and says here which registrations to amend.
- **A judge asked to read each response fewer than once is refused** at validate
  (`option_invalid` at `sensors.<n>.repeats`); it was quietly read once.
- **ix's `matrix.extensions` entry point is `ix.composition.entry_point:register`**, renamed
  from `ix.composition.extension` so that it is not mistaken for the public contract. It
  registers ix's run path and its adapters, and declares nothing a third party uses.

### Added

- **`CONTRACT.md`**: for each published surface this release changed, the decision it hides,
  its members, its defaults, how it fails and how far it is promised.
- **`check`, a genre for a predicate observed on every trial**, with an analysis of its own
  (`ix.v1.analysis.check`). One subject, a boolean primary, `repeats` 1 by default and at
  least 1, factors allowed. Three-way, with no interval: `holds` when the primary read true
  on every trial, `fails` when it read false on one or the subject failed one,
  `inconclusive` only when a trial could not be read (a harness failure, a reading that
  could not be taken), never because the subject failed. Its warrant says it is an
  observation, not an estimate, that it gates reliably only a subject that gives the same
  result on the same input, and, for one whose result varies, the 95% Wilson interval the
  share it saw leaves (1 of 1 leaves about [0.21, 1]). The plan's sensitivity says a check
  detects no effect. `--skill -r genres` has its example, and the question it answers.
- **Two problem kinds**: `decision_inapplicable` (a threshold, a margin or a guardrail that
  `check` never reads) and `metric_shape` (a primary `check` cannot decide on: not a
  boolean).
- **The `command` probe**: a command run once against the subject, as a check of it, in
  `cwd` (`.` when left out) with `env` added, its placeholders filled as a probe's are
  (`{url}`). It leaves `output` (`exit_code`, `stdout`, `stderr`, each the last 64 KiB, and
  `truncated`); a command that cannot start or runs past its `timeout` (60s) is the
  harness's failure. It needs nothing of the subject. The program, and each file an argument
  names, relative to `cwd`, are digested as what was tested, as a subject's are: a probe's
  `command` is now among the files a registration freezes.
- **The `exit-status` sensor**: `exited_ok`, the command exited with `code` (0).
- **A probe's `path` options and a command's directory are resolved against the
  experiment's** before the probe is applied, as a sensor's `path` options were.
- **The plan counts the model calls a run starts, as work, never as a price** (`Plan.work`,
  `Model calls` in `ix plan`). Each adapter that starts model calls says how many one trial
  of its entry starts, through a new optional role, `ModelCalls` (`model_calls(options)`,
  in `ix.extension`): an agent session one a round of its `loop` (one without), a model
  call one, a judge its `repeats`, a judge evaluator one, and each none on a stand-in. The
  plan adds them over every trial of the schedule, cell by cell (a factor on a loop's
  `rounds` counts each level), with each entry's share (`ModelCallCount`). An agent session
  or a judge's agent run counts once however many requests it makes. An entry whose
  adapter may call a model (it needs `runtimes` or `judge_models`) and does not say, or
  raises counting, is named under `uncounted`. The count is not in the digest: it is what
  the adapters installed here say.

### Changed

- **Built against matrix 0.9** (`matrix>=0.9,<0.10`). ix's three run-path components take
  matrix's `Context`, the protocol, rather than its `RunContext` class. A runtime's warnings
  and its `aclose()` are read through matrix's `SupportsWarnings` and `SupportsAclose`, not
  by name. The observer that relays a run's `ix.*` events, the stores and the agent runtimes
  ix's tests stand in with each pass matrix's conformance suite for its port; the agent
  runtimes among those stand-ins now say how their sessions end (`stop`), as the port asks.

### Fixed

- **A `characterize` refuses a threshold, a margin or a guardrail** it never reads
  (`decision_inapplicable` at its key, saying the genre gives no verdict); it accepted and
  ignored them. Any genre that gives no verdict does the same.
- **A collected file too large to keep is no reading, not a failing one.** A file over the
  probe's limit was left out, and `function-test` then read it as not written, a failure of
  the agent; it is listed as `files_too_large`, and a sensor reading it fails to read.
- **A deviation under a key that holds a dot names its values.** Deviations were found by a
  path split again on its dots, so one under a probe id like `a.b` (or an entry's key) was
  reported with `registered` and `current` both empty; paths are compared as keys now.
- **README lists all four needs**, `judge_models` among them, in a table with the Protocol
  each gives; it listed three, and the fourth was documented only in a private module.

- **An override on a run that gives a verdict is refused in one place, in one wording.**
  `--repeats` and `--trials-in-flight` on a run that is neither `--exploratory` nor
  `--dry-run` were refused twice, by the command's root and again by the run path, with two
  messages that could drift. The run path holds the rule alone now: it is given each
  override as `(flag, key, value, note)` and refuses with `usage` (exit 2), its
  `details.path` the first flag, its fix the pilot to run instead. Given both flags, it
  names both. The refusal comes before the changed experiment is judged, so a gated run
  given `--repeats 3` under a genre whose minimum is 5 is told about the flag, not about
  the repeats.
- **`examples/delay-server` accepts every connection that arrives at once** (up to 128).
  Its listen queue held 5, so the trials-in-flight control's four runs, opening sixteen
  connections together, could have some dropped. The client retries a second later, and
  that second read as the server's latency, biasing the control. Requests past
  `--capacity` still wait in the server.

## 0.7.0 — 2026-10-24

`docs/design/2026-10-19-record.md` has the reasons for this release's changes, in §27.

### Changed (breaking)

- **Where a design value came from is `origin`, not `source`.** Each entry of a design's
  and a plan's `provenance` (`SourcedValue`) is `{path, value, origin, note}`; `origin` is
  `experiment`, `genre` or `ix`, the name its type `Origin` and recon's provenance already
  use. Who chose a sensor is `origin` too (`SelectedSensor.origin`, `sensors[].origin` in
  the plan and the design). Read `.origin` where you read `.source`. A registration holds no
  provenance, so its design values still match; but an experiment that lists `sensors:`
  has a sensor whose `origin` is `experiment`, which the plan digest covers, so its digest
  moves and its registration shows a `plan_digest` deviation: amend it
  (`ix register <path> --amend --reason "origin rename"`). One whose sensors ix chose keeps
  its digest. A run keeps its design whole, so `ix report` on a run recorded by an earlier
  ix is refused (`config`): read it with the ix that wrote it.
- **The `Recorded` scope port names sessions per task.** Its one member is now
  `attributed()`, an async context whose `Attribution.sessions()` names the session rows
  made in that task and the tasks it starts (matrix's `RunContext.attributed()`), in place
  of `sessions()`, which named every row since the scope's last hand-over. A scope that
  implemented `sessions()` is no longer `Recorded`, and its trials name no sessions.
- **`MaxDuration` gives `eval_duration_passed`, not `eval_passed`.** The evaluator sensor
  reads how long the probe took into a metric of its own, declared contended, so a
  decision on it is refused with trials in flight. An experiment that decided `eval_passed`
  on a `MaxDuration` entry is refused (`metric_unprovided`, its fix naming
  `eval_duration_passed`): rename the metric and amend the registration.

### Added

- **`trials_in_flight`**: how many trials a run carries out at once, 1 when left out. It is
  a value of the design (`Design.trials_in_flight`, with where it came from in the plan's
  provenance), so it is in the plan's digest and frozen by registration; writing `1`
  digests as leaving it out. The plan's `order` states it (`OrderPlan.trials_in_flight`,
  and its description), and so does the report (`Report.trials_in_flight`, and its `Run`
  line). `ix run --trials-in-flight N` (`ix.run(trials_in_flight=N)`) overrides it for one
  run, noted under `Changed`; like `--repeats`, only with `--exploratory` or `--dry-run`,
  and a run that gives a verdict refuses either flag as `usage` (exit 2), its
  `details.path` the flag.
- **`ix plan --trials-in-flight N`** (`ix.plan(trials_in_flight=N)`): the plan of the run
  `ix run --exploratory --trials-in-flight N` would carry out, at that width, with the
  change in `Plan.overridden` (`Changed`), as the run's report words it, and the refusal or
  warnings that run would meet. It runs nothing and writes nothing.
- **The problems `trials_in_flight_refused` and `trials_in_flight_contended`.** A width
  above 1 is refused, never lowered on its own, where a kind in use or the genre forbids
  overlap, or a deciding metric (`primary`, a guardrail) is contended: the
  fix names each and says `trials_in_flight: 1`. A contended metric only reported is a
  warning.
- **Trials in flight.** A run starts its trials in the plan's order with at most
  `trials_in_flight` in flight, each in a task of its own, and lands each as it is
  finished and confirmed. With a `Liveness` environment, one checker asks whether it is
  still up, one call at a time and each within `Kit.liveness_timeout_s` (30s; a check that
  does not answer is a loss): a trial lands as carried out only once a check that began
  after it ended found the environment up. On a loss nothing more starts and every trial
  unconfirmed lands as `environment_lost`; on a stop nothing more starts and every trial in
  flight lands, its own outcome or `cancelled`. At 1 the run is the serial run it was.
  `invoke` takes the flag its probe races (`stopping=`; the scope's when not given). The
  trials a hard stop cuts off are released together, within the one `cleanup_s` matrix
  gives the release; one that cannot be released strands none of the others, and the
  release reports each that failed (`release_failed`).
- **Sensing at the same width.** `sense` reads as many interactions at once as
  `trials_in_flight`, each reading in a task of its own, naming only the sessions its
  sensor made for that trial; a sensor whose kind forbids overlap reads one at a time. Its
  readings come in `seq` order whatever order the interactions were landed in. It still
  begins only once every trial has ended.
- **`overlap` on every kind, `contended` on every metric.** A kind says whether two trials
  may use it at once (`overlap: allowed | forbidden`; a kind that says nothing, a third
  party's included, forbids it), and a metric whether its reading moves with whatever
  runs beside the trial (`contended: true`; false when unsaid). The built-in kinds and
  metrics declare theirs; `--skill` shows both (`-r experiment` names each kind and genre
  that forbids overlap and each contended metric, read from the declarations), and so does
  `ix kinds`: an `overlap`
  column in each kind table, and `judged` and `contended` columns in the metrics table,
  which lists each sensor's metrics under it (`--json` gives both fields). Neither enters a
  plan's digest or a registration: they are checked each time an experiment is.
- **`examples/trials-in-flight/`**: the live validation slice, run by hand and never in CI.
  Ten deterministic probes (five that read a fixture with tools), screened by a pilot;
  ten S and ten P runs paired by run, probe and repeat (200 pairs, the n at which it can
  show non-inferiority; about 450 sessions and 680 requests with the pilot); the decision in `analysis.py`
  (non-inferiority of the pass rate by Newcombe's paired interval, one-sided 2.5%, 5pp;
  tokens and turns by TOST at 5%; registered inconclusive rules), which CI tests and
  simulates; a k6 negative control on a delay server that takes `--capacity N`. A pass
  lets `regress` allow overlap only for what it tested.
- **`overlap` on a genre's `design`** (`allowed` when unsaid): whether its trials may
  overlap at all. A genre that extends another may tighten it to `forbidden`, never loosen
  it (`genre_narrowing`). `regress` forbids it; the other built-ins allow it.

### Fixed

- **Each row's ledger entry names its own sessions.** The `sense` component handed its
  readings over at once, so matrix's ledger credited every reading with every judgement of
  the run; each reading is now handed over naming the sessions its sensor made reading that
  trial (`Reading.sessions`), and each interaction those of its own trial.
- **A report does not depend on the order rows were landed in.** The confusion table was
  built in the order its readings came, so the same run read with its rows in another order
  gave another document; it is read in `seq` order now, and a shuffled record gives the
  same report byte for byte.

## 0.6.0 — 2026-10-22

`docs/design/2026-10-19-record.md` has the reasons for this release's changes, from §16 on.

### Removed (breaking)

- **Extras.** `claude`, `models`, `otel` and `dev` are gone. matrix, which ix depends on,
  brings every agent and model runtime and the OpenTelemetry SDK and OTLP exporters, so a
  plain install runs agent sessions on `claude-sdk` and exports spans. A requirement that
  names an extra (`ix[claude] @ ...`) now fails to resolve: drop the brackets. A warning
  matrix carries over for an install that lacks one is `dependency_missing` (was
  `extra_missing`; the rename is kept, owner ruling 2026-10-22).
- **Spend.** ix no longer limits or estimates what a run costs. The ceiling was checked only
  between trials, rested on whatever cost an adapter chose to report (the `model` runtime
  reports none), and counted calls matrix already accounts for; it is gone, and not
  replaced. Record §11 has the reasons.
  - An experiment's `spend:` (`ceiling`, `per_trial`, `currency`) is an unknown key, and
    `spend_cap` in ix's settings is refused. Delete both.
  - The problems `spend_unbounded` and `spend_over_ceiling` are gone, and `spend` is no
    longer a key a genre's `must_set` may name.
  - The plan has no `spend` (`SpendEstimate`), the report no `spend` (`Spent`), and
    `ix runs` no spent total (`RunSummary.spent`).
  - The run manifest has no `spends`, `spend_ceiling` or `spend_ceiling_source`; the
    interaction and the reading have no `cost_usd`; `TrialError` carries no cost; the spans
    have no `ix.trial.cost_usd` or `ix.sensor.cost_usd`, and the `ix.trial.end` event no
    `cost_usd`.
  - `Sensed.cost_usd` is gone from the `Sensor` port, and the port's spend contract with
    it.
  - `ix.domain` no longer exports `Spend`, `SpendEstimate`, `Spent` or `Halt`.
  - What a runtime reports a session cost stays a fact about the session: `cost_usd` in its
    `usage`, read by the `usage` sensor's `cost` metric. A judge's reported cost is in its
    readings' `detail`, beside its runtime and model. Nothing adds either up. The Claude
    Agent SDK's own `max_budget_usd`, given in `runtime_options`, still ends a `claude-sdk`
    session (`stop: max_budget_usd`, read as `hit_limit`).
- **The halt.** Spend was its only cause, so a run no longer stops short of its schedule on
  its own: the `ix.v1.halt` table and its row, `RunRecord.halt`, `Report.halt`, the
  `ix.run.halted` event and the trials component's `provides` entry are gone. A run is
  `interrupted` (exit 12) only when it is stopped.
- **Effects.** They were labels nothing checked; requirements take their place (below).
  `effects` in kind files (a kind file that still declares them is refused), `effects:`
  beside an experiment's subject, probe, sensor or environment (now an option the kind does
  not take), `Plan.effects` and `Effect`, `EffectName` and `EFFECTS`, and the `effects`
  column of `ix kinds` are gone. The plan digest no longer covers effects, so every
  experiment registered before this release shows a `plan_digest` deviation and its next run
  is ungated: amend the registration (`ix register <path> --amend --reason "effects
  removed"`) to gate it again.
- **`examples/catalog-routing`**, a smaller copy of the repository's `lab/catalog-routing`;
  the lab's is the one to read.

### Changed (breaking)

- **Agent runtimes and model runtimes are two ports.** matrix now has two runtime ports,
  `agent-runtime` and `model-runtime`, and ix moves onto them. Nothing in ix branches on a
  runtime's name. Record §17 has the reasons.
  - `agent-session` takes agent runtimes only (`claude-sdk`, `pydantic-ai`, `mock`, or any
    installed at matrix's `agent-runtime` point). `runtime: model` is gone from it; measure
    a model with `model-call` (Added, below).
  - Runtime options pass through. `permission_mode` and `setting_sources` are no longer
    options of `agent-session`: write them under `runtime_options`, which is handed to the
    runtime as written, and `validate` refuses a key the runtime's config does not declare
    (`option_unknown`). A runtime warning is reported at
    `subjects.<name>.runtime_options.<key>`. `plugins` stays ix's own option, its paths
    resolved and handed to the runtime as its `plugins`; on a runtime whose config takes
    none it is `option_inapplicable`.
  - The judge names `model_runtime` (one model call per reading) or `agent_runtime` (a
    one-turn session with no tools per reading), not `runtime`, and `validate` refuses one
    that names neither or both. The reading's `detail.judge` holds `port` and the runtime's
    type URL.
  - Stand-ins come from the registration (`Entry.stand_in`), not from effects or a name. A
    dry run puts each subject and judge on the `mock` of its own port and sets aside
    `runtime_options` and `plugins`. Skills are kept, as copied files. Any stand-in is
    handed each probe's `mock_response` as its config's `default`.
  - The `respondent` facet replaces `agent`. Both subject kinds offer it, and `prompt` and
    `inspect-task` need it.
  - `usage.runtime` is the runtime's type URL (`matrix.v1.agent-runtime.claude-sdk`). The
    `usage` sensor leaves out a metric whose fact the runtime did not report.
  - The `runtimes` need an adapter declares is built by point and name:
    `build(point, name, config, *, cwd=None)`, `stand_in(point, name)`, `takes(point,
    name)`, `capabilities(point, name, config)`, `drives(point, name)`.
- **What a session does is asked of its runtime, not read from option names.** The session
  reviews read `setting_sources` and `permission_mode` by name, and ix knew Claude Code's
  `Skill` tool and `.claude/skills`, for every runtime. ix now asks the runtime (matrix's
  `AgentCapabilities`): whether a session loads skills from settings or its working
  directory, whether its tools can write, which tool fires a skill, where a session finds
  its skills, and what config keeps the machine out. claude-sdk answers as before.
  - ix no longer adds `project` to `setting_sources` for a session given `skills`: skills a
    session cannot load are `unobservable`, and the problem names the option the runtime
    says decides it (on claude-sdk, `setting_sources` without `project`).
  - A session's skills go where its runtime says (`skills_dir`); `activation` reads calls of
    the tool the runtime says fires a skill (`skill_tool`, kept in the trial's `response`;
    the sensor's `tool` option still overrides it), and validate holds `tools` to that
    tool. Skills given to a session on a runtime that names no place for them, or that
    loads none (`pydantic-ai`), are `unobservable`. A runtime that declares nothing has no
    skills placed and none read as fired.
  - `activation` on a runtime that names no skill tool is refused at validate
    (`unobservable`), unless the sensor's `tool` names it, rather than reading every
    `must_trigger` probe as not fired and every decoy as right. A stand-in is not held to
    it.
  - A judge on an agent runtime runs in a fresh temporary directory, removed after, given
    the config its runtime declares keeps the machine out (claude-sdk: `setting_sources:
    []`) under its own `runtime_options`. On claude-sdk it ran in ix's own directory with
    the CLI's default sources, so a CLAUDE.md, a hook or a user's settings there could
    shape its scores.
- **Requirements in place of effects.** Every adapter may say what it needs of this host,
  checked now. `Preflight` was the subjects' alone (`unstartable`); it is now
  `requirements(options, *, base)`, optional for any adapter, each `Requirement` with
  `need`, `holds`, `why` and `fix`. `process`, `http`, `agent-session` and `model-call`
  check what they checked before; `http-load` checks `k6` on PATH, `environment.process`
  each service's program, `compose` docker, its daemon, compose and its files, and `judge`
  and `evaluator` their runtime. `Plan.requirements` (each with the entries that need it)
  replaces `Plan.unstartable`; `ix plan` prints them under `Requires:`, and those that do
  not hold under `Runnable: no` with the fix. `ix run` refuses to start while one does not
  hold. Record §21 has the reasons.
- **An adapter is held to its port, and one that cannot be built cannot run.**
  - `Subject`, `Probe`, `Sensor` and `Environment` are runtime-checkable, and each is the
    port of its family's point. A class registered there that lacks a member (a subject
    with no `reach`) is refused when it is registered, so its extension is quarantined,
    rather than validated and run with every trial a harness failure. What a factory builds
    is held to the port when it is built.
  - `ix kinds` lists the kinds whose adapter builds here as `runnable`, and the rest under
    `unbuildable` with why: a need nothing supplies, or any exception its constructor
    raised. `ix validate` warns of it (`kind_unimplemented`, with the reason), `ix plan`
    says `Runnable: no` with it, and `ix run` refuses it naming it. Every other kind, and
    every experiment that does not use it, is unaffected.
- **A `Traced` scope reports outcomes through `evaluated` and `failed`**, in place of
  `event`: a third-party scope implements the two methods. Only ix's OpenTelemetry tracer
  names the GenAI conventions; the spans it exports are unchanged, and bringing the
  environment up is now the span `ix.environment`, under `ix.run`.
- **A count's estimator is `rate`.** A `count` metric took the genre's estimator, so the
  plan, the registration and each decision said `mean` while the analysis pooled it as a
  rate. Like a boolean, it now resolves to `rate` (`source: ix`), from the one default the
  design, validation and the analysis share. A registration made before this release with a
  count it names no estimator for differs from its plan: amend it.
- **A prompt reaches the agent as it was written.** Every `{{` and `}}` in a subject's or a
  probe's options was un-doubled, so nested JSON and Handlebars or Mustache templates
  (`{{user}}`) were sent altered, while the registration digested the text as written.
  - In prompt text, only `{{name}}` where `name` is filled there is an escape (the text
    `{name}`). Every other brace is sent as written: `{{user}}`, where nothing fills
    `user`, now reaches the agent doubled, where it was `{user}`.
  - A `{name}` nothing fills in prompt text is sent as written too, and warned of, so a
    prompt can hold code (`print(f"{user}")`, a template literal), where it was refused as
    `unbound_placeholder`.
  - A name a probe takes from some subjects and not others is refused, written `{name}` or
    `{{name}}`: the subjects would be put different prompts.
  - In a subject's or a probe's other options `{{name}}` is the text `{name}`, as before:
    `setup: [sh, -c, 'echo ${{HOME}}']` runs `echo ${HOME}`. An environment's options and
    a sensor's are neither filled nor un-doubled, as before: both forms are sent as
    written.
  - A loop's prompt, filled twice, un-doubles each escape once, by the filling that knows
    its name.

### Added

- **Validate warns of a placeholder nothing will fill.** Nothing fills an environment's
  options or a sensor's, nor un-doubles an escape in them, so `${{HOME}}` in an
  `environment.process` command passed validate and then broke the shell (the run failed
  `environment_lost`), and a `text-match`'s `contains: '{size}'` was compared as that text
  whatever the cell's level. Each `{name}` there that a trial fills elsewhere (a factor, a
  subject's option or facet, a service's binding) and each `{{name}}` is now an
  `unbound_placeholder` warning. A `{name}` nothing fills (a shell's `${HOME}`) is not.
- **A typo inside an escape is warned of.** In prompt text a doubled name nothing fills is
  sent as written, so `{{sise}}` for the factor `size` reached the agent with no word. One
  near a name that is filled there is now a warning naming it; a template's name near none
  (`{{user}}`) is still sent as written without one.
- **pydantic-evals' evaluators as a sensor.** The `evaluator` sensor runs one of
  pydantic-evals' evaluators over each trial, named by `evaluator` with its `arguments`. ix
  keeps the loop: each trial is handed to the evaluator as pydantic-evals'
  `EvaluatorContext` (the prompt, the reply, the probe's truth `expected_output` and
  `metadata`, the probe's duration and its spans); `Dataset.evaluate` is not used. Record
  §24 has the reasons.
  - Its assertions are `eval_passed` and its score `eval_score` (`result` names one of
    several); an evaluator that calls a model (`LLMJudge`, `GEval`) gives
    `judged_eval_passed` and `judged_eval_score`, which never decide. Labels and every
    result with its reason are in the reading's detail.
  - The span evaluators (`ToolCorrectness`, `TrajectoryMatch`, `ArgumentCorrectness`,
    `MaxToolCalls`, `MaxModelRequests`, `HasMatchingSpan`) read the spans that ended in the
    trial, captured in process and kept in the interaction (`watched`). A run whose sensors
    read spans puts matrix's `otel` observer on itself and uses the tracer provider
    installed, exporters and all, or installs one with no exporter when there is none, so
    the evaluator reads the trial's spans and nothing leaves the process. A sensor says it
    reads spans by being a `SpanReader` (a new optional port). Without spans of the trial
    the reading fails and says why, rather than reading as no tool called.
  - A judge evaluator's model is the pydantic-ai model the matrix model runtime
    `model_runtime` names gives (matrix's `pydantic_ai_model`): on `hardline`, the registry
    row `model` names, each request a hardline call, from `matrix.models` or the sensor's
    `runtime_options` and from nowhere else; never its arguments or pydantic-evals' default
    model. A stand-in runtime judges on pydantic-ai's `TestModel`. A model runtime that
    gives no pydantic-ai model is `Runnable: no`, saying so. Each of the judge's calls is a
    row of the run's session table, and the reading names it (`sessions`).
  - `pydantic-evals` and `opentelemetry-sdk` are dependencies, pydantic-evals imported only
    inside the sensor's adapter.
- **An agent session on matrix's `pydantic-ai` runtime.** `runtime: pydantic-ai` is named as
  `claude-sdk` is: its `runtime_options` are that runtime's config (`models`,
  `default_model`, `tools`, ...), reviewed against what it declares, and each trial's
  session row names the model that answered and what the runtime drives (`pydantic-ai-slim`,
  `hardline`). The kinds list it among the runtime choices. Naming `tools` there is a grant
  to run that code in ix's process (owner ruling 2026-10-22; SECURITY.md section 7).
- **Subject kind `model-call`.** It takes model runtimes (`hardline`, `mock`, or any
  installed at `model-runtime`). Each trial is one model call, through `matrix.call_model`
  (a `matrix.model` span, as a model step's is), with `model`, `system_prompt` and
  `runtime_options`. The runtime resolves the `model` before anything starts. The
  interaction's `usage` keeps the call's facts: the model that answered, request id,
  attempts, retries, `fallback_from`, `finish_reason`, `refusal`, latency, and tokens with
  the cache's. `activation`, `tool-usage`, a `function-test` `file` and a probe's `collect`
  are refused on it (`unobservable`).
- **`environment.compose`.** A docker compose project brought up once for a run and down
  after it, for experiments whose subjects need several services. Record §22 has the
  reasons.
  - `docker compose up -d --wait` brings it up, healthchecks included; `down -v
    --remove-orphans` is deferred before `up`, so a stack that came up in part, or whose up
    was cancelled, still comes down. The environment's releases are given longer than
    matrix's default for it.
  - Each running service is bound with its first published port (`{web.url}`, `.host`,
    `.port`) and the image id it runs, in the run's bindings row. The compose file and
    `env_file` are digested into the registration and the manifest.
  - Without `project`, the project is named for the run and marked as ix's by a compose file
    of ix's own that adds nothing; a stack a killed run left, so marked, is swept, and one
    that only looks like ix's is not. A `project` written that already has containers is
    refused.
  - Options: `file` (a `path`), `project`, `services`, `wait_timeout`, `profiles`,
    `env_file`, `build`, `pull`. Liveness is `compose ps`, every replica of a scaled
    service read.
  - A dry run brings the environment up for real, `compose` and `process` alike, and says
    so (`stood_in`).
  - `Scope` has `run_id`.
- **Environment bindings reach the trials.** `{<service>.url}`, `.host` and `.port` in a
  subject's or a probe's options are filled from what the environment bound for that
  service, and `validate` accepts them for each service the environment's options name. An
  environment kind declares the keys it binds each service with (`service_keys:`; owner
  ruling 2026-10-22: not `binds`, which a kind option keeps for the placeholders its
  adapter fills, and with no alias). `environment.process` binds where a service listens:
  its new `url` option, or the address of its `ready` URL. A run whose
  environment came up without a service the experiment names fails before any trial
  (`unbound`), naming what it did bind.
- **A verdict traces to the model that answered.** Record §19 has the reasons.
  - `Interaction.sessions` holds the rows of the run's `matrix.v1.session` table behind the
    trial: every agent session (each round of a loop) and model call the subject made,
    failed ones included. `Reading.sessions` holds the rows its sensor made to read the
    trial: a judge's calls or sessions. A reading joins its interaction on `seq`, and each
    row says which runtime and which model answered, its usage and ids, and whether it
    failed and why. The README shows the join in DuckDB, and `ix --skill -r running` with
    `jq`.
  - ix's own model calls (a `model-call` trial, a judge on a model runtime) are rows of that
    table, failed or not, and `matrix.model` spans, as a model step's are. Agent sessions,
    the judge's included, are recorded under their runtime's type URL.
  - A run's executor is matrix's composed one, so with OpenTelemetry active each session row
    holds the trace and span ids of the trial or sensor it ran under.
- **A verdict is tied to what it judged.** The experiment's digest covers its document,
  which names the subject's files by path; now what is at those paths is digested too, and a
  run records where it ran from. Record §18 has the reasons.
  - The registration and each run's manifest hold the digest of every file and folder the
    subjects, sensors and environment name: `skills`, `plugins` (each folder a `*` matches),
    `fixtures`, `definition`, `graders`, `rubric_file`, a compose file, any option a kind
    declares `path` or `paths`, and each item of a `command` that names a file (`process`'s
    `command`, relative to `cwd`; `agent-session`'s `setup`, relative to the experiment).
    Each is kept as the path as written and the digest, never what the file holds. A
    folder's digest is its files' relative paths and bytes, never their times.
  - A skill, plugin, fixture, definition or program edited, deleted or added after
    registration is a deviation named by what changed (`skill review changed after
    registration`). A run of it is not gated and exits 14, as one with an edited probe file
    does. A registration written before this release holds no contents and is not compared
    on them; delete it and register again to freeze them.
  - The manifest's `provenance` holds the git commit the experiment sits at and `dirty`, or
    why there is none; the installed versions of ix, matrix and hardline; every agent and
    model runtime installed, by type URL, with the distribution that registered it, its
    version, and each distribution it drives with its version (`drives`); and each setting
    the run read (`ix.runs`, `matrix.observers`, `matrix.models`) with where it came from,
    never its value. `ix report` prints `Contents`, `Ran from` and `Versions`; `ix runs`
    prints each run's commit; `Report.contents`, `Report.provenance`, `RunSummary.commit`
    and `RunSummary.dirty` carry them in `--json`.
  - Kind option types `paths` (a list of paths, each a string or a mapping with a `path`)
    and `command` (a non-empty list of text, with `within` naming the option its relative
    paths are relative to). `command: []` is refused at validate.
- **Factors drive an agent's settings.** A value that is one placeholder takes the level
  with its type (`rounds: "{rounds}"` is the integer); each cell's options are reviewed and
  preflighted as its trials will have them; a placeholder in a subject's options or a probe
  file is checked, `unbound_placeholder` unless a factor, a binding, an option every subject
  sets, or a facet every subject's kind offers binds it; a kind option declares the
  placeholders its adapter fills itself (`binds`: a loop's `{prompt}` and `{response}`), and
  that it is prompt text (`text: true`: a probe's `prompt`, a `system_prompt`, a `loop`, a
  judge's `rubric`), where a name nothing fills is sent as written and is a warning that
  names the placeholder a typo is likely to be (`{sise}` for the factor `size`); a loop's
  `rounds` may be 1. Nothing fills a sensor's options, so every `{name}` in a rubric is
  such a warning. `validate`, `plan`, `register` and `run` each print these warnings: the
  run keeps them in its manifest (`RunManifest.warnings`, `Report.warnings`), and
  `Registered.warnings` (`ix register --json`) carries them.
- **The run store is the composition root's choice**, built at matrix's `store` point
  (`Root(run_store=...)`, `jsonl` by default, whose config takes the `root` directory) and
  handed in, for running, reporting and listing alike.
- **`ix.composition.using(root)`** runs the library functions and the `ix` command on a root
  for a block, and `Root(tracer=...)` takes where ix's spans go: a program that wires its own
  adapters no longer has to reach a private name to drive the command.
- **`ix.domain` exports `TrialError`**, the base of `SubjectError` and `HarnessError`.
- **What a caller may rely on is listed.** README names the run layout and table names and
  the exit kinds as contract, each pinned by a test, and the human text and every telemetry
  name as not: span and event names, their attributes and fields, the conventions' names
  (owner ruling 2026-10-22).

### Fixed

- **No proxy variable reroutes a readiness probe.** A started program's `ready` URL was asked
  through an httpx client that read `HTTP_PROXY` and its kin, so with a proxy set and no
  `NO_PROXY` a probe of a program on 127.0.0.1 went to the proxy, and a program that was up was
  never seen to be. A subject's and a service's readiness checks now go through httpx2, with
  `trust_env` off, and ix depends on `httpx2` in place of `httpx`, so an install carries one
  HTTP stack.
- **A literal brace leaves the preflight on**, and a subject with a mapping option
  (`runtime_options`, a `loop`) is preflighted. The plan treated any `{` in an option as a
  placeholder a trial fills, and checked nothing: it said runnable and the run started
  without the fixture the session names. Prompt text is text to the preflight, so a
  `{name}` in it that nothing fills, or a loop's `{response}`, leaves it on too.
- **One extension whose adapter raises while it is built no longer breaks every command.**
  Only a `MatrixError` was read as "cannot be built", so a third party's constructor that
  raised anything else made `validate`, `plan`, `register`, `run` and `kinds` raise for
  every experiment. Listing the kinds builds each adapter once, where it built each twice.
- **An adapter that raises while it checks an entry is named, not a crash.** An adapter
  whose `review()` raised made `validate`, `plan` and `run` of an experiment that used it
  raise the error as it stood. It is now a problem at the entry (`adapter_failed`), naming
  the adapter and its error. One whose `requirements()` raises is a requirement that does
  not hold, so the plan says `Runnable: no` and the run refuses to start.
- **A report never calls a model and never starts a process.** `ix report` of a run that
  ended before its sensors read its interactions derived the readings then: each report of a
  run with a `judge` asked the judge again, and one with `function-test` or `outcome` ran
  the agent's code and the graders again, from a read command. Readings are still derived at
  report time with sensors handed nothing that acts outside ix's process; a run that used
  another is reported with `readings: none` and `unread` naming the sensor and the fix (run
  the experiment again). `ix run`'s own report of a failed run is the same.
- **Each runtime ix builds is closed in the loop that made its calls.** A `model-call`
  trial, a judge's reading and each agent round built a runtime and never closed it, so
  each left hardline's connections open until garbage collection.
- **The plan's duration reads each subject's own options.** A probe's duration was filled
  with the first subject's options for every subject's turn.
- **A count's threshold decision at many units per trial.** Over thousands of units the
  score test's level is exactly 0, and the decision stopped there instead of also reading
  the t test at Korn and Graubard's effective sample size. A count could then hold `< 0.2`
  while its own printed 95% interval contained 0.2. The level is now the larger of the two
  whenever the bound lies inside (0, 1), as the interval is.
- **A rate's margin and threshold are range-checked.** On a boolean or a count a bare margin
  is a share, so `margin: 5` allowed a loss of 500 points and held for a variant that lost
  80; a threshold of `5`, or of 0 or 1, was passed by every rate or by none. `validate` now
  refuses a rate margin of the whole range or more (`1`, `100pp`) and a rate threshold
  outside (0, 1) as `invalid_value`. A rate threshold written in percent (`90%`) is still
  `unit_mismatch`, and its fix now says the share (`0.9`).
- **A/A with a control that reads the same every time.** A deterministic control read the
  same number in both samples, the check found no spread, could not be made, and made the
  run inconclusive with the reason "the environment did not hold still enough". Such a
  control held still: the check passes. One whose second sample reads the same amount off in
  every block differs from itself. A check that cannot be made now says that nothing shows
  the environment held still, not that it moved.
- **"No spread" in a relative comparison** was tested as exact proportionality between the
  two sides, which constant readings such as 0.7 and 0.3 miss in binary; Fieller's interval
  then had zero width and decided at a level of 0. It is now zero variance: every block
  reading the same number on both sides decides nothing, as documented.
- **A registered run a stand-in answered exits 16 (`simulated`), never 0.** An experiment
  registered with `runtime: mock` written in ran held to its registration, gave no verdict
  and exited 0, the code for `holds`. It now exits with ix's own kind `simulated` (16), and
  the report, `ix runs` and `RunSummary` say it was not `gated`. `--exploratory` and
  `--dry-run` still exit 0: no gate was asked for.
- **An agent session that runs past its probe's `timeout` is the subject's failure**
  (`overran`), not a harness timeout, which left exactly the hard probes out of the pass
  rate. A runtime's own `timeout` reason (a provider that did not answer) stays the
  harness's; ix's harness timeout is a backstop 30 s past the session's limit.
- **A genre's hypothesis sentence is read as `str.format` reads it.** A positional `{}` or a
  lone brace loaded, then raised a bare `ValueError` from every validate and plan of every
  experiment that named the genre. Such a genre file is now refused when it loads
  (`genre_invalid`); a literal brace is written doubled.
- **Factor levels that read the same in a cell are one level.** `1` and `"1"` were accepted
  and their blocks merged into one cell, keeping one trial of each block silently. Such
  levels are refused (`invalid_value`).
- **A rate of part arrivals is refused, not rounded.** `2.5/s` ran as 2/s. A `rate` is a whole
  number of arrivals per second or per minute (`option_invalid`, whose fix says `2.5/s` is
  `150/m`).
- **A reading outside its shape's domain is refused where it is made.** `Reading` accepted a
  boolean of 2, negative events, more events than units and a statistic that is not finite,
  and the analysis of such a row failed with a bare `math domain error`. Such a reading is
  now a `ValueError` when it is built, and a stored run holding one is a damaged record:
  `ix report` exits 3 (`config`) and names the file.
- **A sensor that gives the wrong shape fails its readings, not the run's sensing**: one
  that returned something other than a mapping of metrics to values, or a count with a
  number too large for a float, is a `sensor` failure (`shape`) of its readings.
- **An empty run says why it is inconclusive**: "no trial was carried out, so nothing was
  measured", where the reason was empty.
- **The median's interval is computed in linear time.** One interval over 3,000 values took
  50 s; the interval and its level are unchanged.
- **`validate` refuses a run too thin for any interval**: fewer than 3 blocks (repeats x
  probes) in a cell is `repeats_below_min` in a genre that decides, as a median's 6 already
  were. Repeats under the genre's own minimum are one problem with one fix, not two.
- **`activation` compares skill names whole.** `code-review-lite` firing read as `review`
  firing. Now `expected_skill: review` is fired by `review` or `plugin:review` only, and
  `expected_skill: plugin:review` by `plugin:review` only. `fired` is the skill that did
  fire, written as the expected name is.
- **`tool-usage` compares `expected_command` whole**, ignoring case: `dig` no longer matches
  `digest`.
- **`http-load` counts the requests a subject never answers.** A request still waiting when
  the measured window closed was counted nowhere, so a server that hung on one request in
  four read `error_rate` 0. Every request sent in the window is now waited for, until it is
  answered or times out, and one k6 cut off anyway still counts as sent and failed. The new
  option `timeout` sets how long a request may go unanswered (k6's 60s when absent), and a
  trial's time budget grows by it.
  - `error_rate` also counts each arrival an open model dropped: `(failed + dropped) /
    (sent + dropped)`.
  - A subject that answered nothing inside the window fails the trial (`no_answer`), where
    it was left out as missing data.
  - Latency and time to first byte include answers that came after the window closed, to
    requests sent inside it; throughput still counts only the answers inside the window.
- **`function-test`'s code no longer grades itself.** The child now gets only the inputs and
  reports what each call returned or raised, on a channel of its own with a per-run token;
  ix compares with the truth. A returned value is compared as JSON carries it; one JSON
  cannot carry fails its case with its `repr`.
- **Code that exits does not pass a must-raise case.** `raises: Exception` and `raises: any`
  passed on any `BaseException`, so code that called `sys.exit` on every input passed every
  must-raise case. `any` is now `Exception`, and `SystemExit` passes only where it is named.
- **`text-match` refuses an empty list.** `contains: []` or `excludes: []` checked for the
  literal text `[]`; it is now `option_invalid` at validate.
- **`environment.process` asks the process it started whether it is still up**, not
  `os.kill(pid, 0)` of a stored pid the system may have given to another process.
- **A sensor kind listed twice under `sensors:` is a problem** (`name_taken`), where the
  second silently replaced the first one's options.
- **Who keeps a kind or genre name does not depend on the order files are read.** An owner
  read after two impostors was refused as a third duplicate.
- **A lab's own kinds reach the run.** A kind declared in `<lab>/kinds/` validated against
  its declaration and then ran without it. The run, the preflight and a report now use the
  kinds the experiment was validated against.
- **A registration is written whole or not at all**: beside the record, then moved over it,
  with the mode a plain write gives.
- **A reworded note leaves the plan alone.** An `x-` note is outside the plan and probe-set
  digests, as the question and descriptions are; it stays in the experiment's own digest.
- **A margin or threshold removed or added is named** as a deviation of its own, with both
  values.
- **An address whose port is not one is refused at validate** (`option_invalid`), where it
  raised out of the readiness check and made every trial a harness `error`.
- **A failure inside a session is told by its source.** Only building and binding the
  runtime is `runtime`; any other error is the harness's `error`, named by its type.
- **`ix run`'s progress bar stops however the run ends.**
- **`ix runs` with no path lists what its help says**: every experiment's runs under the
  current directory (each `.ix/runs` of an experiment at most 6 directories below it;
  hidden folders and `node_modules` are not entered), or those under the settings' `runs`.
- **Each run is read once**, latest first where only the latest is wanted.
- **What ix says matches what it does.** The skill and `ix --help` no longer say ix shows
  what a run would cost; the skill says `-` runs with `--dry-run` as well as
  `--exploratory`; SECURITY.md says a report runs no code, a plan's preflight builds
  runtimes and starts `docker info`, a dry run brings the environment up for real, and what
  ix's and matrix's spans carry.

## 0.5.0 — 2026-10-19

ix runs agent evaluations as well as service comparisons, and the statistics behind a
verdict are replaced: they were wrong at the trial counts ix runs.

Simulations calling ix's own analysis (`tests/test_calibration.py`) showed a nominal 95%
interval covering 84% of the time at 5 trials, `evaluate` falsely holding 8.6% of the time
against a stated 2.5%, an interval of zero width for any number of error-free trials, and a
noise-floor widening that let two identical builds pass a non-inferiority gate 4.5% of the
time. The choices, their sources and the simulations are in
`docs/design/2026-10-19-record.md`.

### Changed (breaking)

- **Intervals.** A mean gets Student's t interval (of the per-block differences in a
  comparison; Fieller's interval for a relative one); a median the order-statistic
  interval, which needs 6 blocks; a boolean a Wilson score interval; a difference of rates
  Newcombe's. The percentile bootstrap, its 5000 resamples, its seed and its resolution floor
  are gone, and with them `Decision.at_floor` and the bound of 125 decisions.
- **Counts.** A new metric shape, `count`: events out of units, kept as the two counts and
  pooled over trials with the Wilson interval at Korn and Graubard's effective sample size,
  the trial as the cluster. `error_rate` (sensor `timing`) and `tests_pass_share` (sensor
  `function-test`) are counts; `http-load` leaves `sent` and `failed`. Zero failures never
  give an interval of zero width.
- **Multiplicity.** `holds` is read at the full level (the verdict needs every decision, an
  intersection-union test); `fails` is corrected by Holm's procedure across the family.
  `Analysis.family` counts the fails side.
- **A/A calibration is a check.** The noise floor no longer widens intervals. The control is
  compared with its second sample at 1% shared out over the run's checks; one that differs,
  or a check that cannot be made, makes the run `inconclusive` with `Analysis.reason`.
  `Analysis.noise_floors` is `Analysis.calibration` (`CalibrationCheck`), the report section
  `noise_floor` is `calibration`, and `Decision.noise_floor` is gone; `Decision.method`
  names the interval method.
- **What can decide.** `min` and `max` never decide (`estimator_illegal`; a genre with a
  verdict cannot default to one). A rate's margin is in points or a share, never percent
  (`unit_mismatch`). A median decision with fewer than 6 blocks is `repeats_below_min`.
  Every trial reading the same number decides nothing.
- **Repeats.** `compare` and `regress` need 5 and default to 10 (were 3 and 5); `evaluate`
  needs 5 and defaults to 10 (were 1 and 3); `characterize` needs 3 and defaults to 5.
  The examples follow: `catalog-routing` sets 12 repeats (36 trials, the fewest of its three
  probes that can show a pass rate above 0.9), the lab's routing experiment 5, and the
  delay server's `slower` candidate waits 60 ms against 40 (was 44) so its verdict does not
  depend on a quiet machine. `proxy-streaming`'s memory guardrail is the mean, within 5%.
- **A run of a changed experiment is ungated.** A registered experiment that changed since
  registration runs as an exploratory one does: its report gives an indication, not a
  verdict, and it exits 14 (`deviations`), never 0, until the registration is amended with
  a reason. `RunManifest.exploratory` and `Report.exploratory` say when a run was asked to
  be exploratory.
- **Exit codes** follow `components/capabilities/exit-codes.json`: `conflict` is 7 (was 3),
  `deviations` 14 (was 9), `unregistered` 15 (was 7); `run_failed` stays 8, now shared.
- **The error envelope** carries `complete`, false when checking stopped at the file's
  shape. Problem kinds use the shared `name_unknown` (was `genre_unknown`, `kind_unknown`,
  `control_unknown`, `genre_extends_unknown`) and `name_taken` (was `genre_duplicate`,
  `kind_duplicate`, `probe_duplicate_id`).
- **An agent session and a judge name their runtime.** `runtime` is a required option of
  `agent-session` (it defaulted to `claude-sdk`) and of the `judge` sensor (it defaulted to
  `model`), with no default: twice an experiment or a test fixture that named none started
  paid Claude sessions. Left out, `ix validate` reports `option_missing` with a fix listing
  `claude-sdk` (spends), `model` (spends) and `mock` (spends nothing). Every example, the
  lab's experiment, the skill's references and the how-to name one. A kind
  option may declare `choices`: an open set of values, each with what it means, that the
  fix for a missing option lists (`allowed` stays the closed set).
- **Names.** The ports drop `Kind`: `Subject`, `Probe`, `Environment` (was `SubjectKind`,
  `ProbeKind`, `EnvironmentProvider`); `Sensor` stays. An experiment's records are configs:
  `SubjectConfig`, `ProbeConfig`, `EnvironmentConfig`, `SensorConfig` (was `Subject`,
  `Probe`, `Environment`, `SensorSelection`).

### Added

- **`Plan.sensitivity`** (`Sensitivity:` in `ix plan`): the true difference a run of this
  size shows 4 times in 5, from the spread of the latest finished run of the experiment, or
  `unknown` with how to learn it; for a pass rate held to a threshold, whether even every
  trial passing could show it.
- `Plan.warnings`: what `ix validate` warns of, in the plan document.
- `-` reads an experiment from standard input wherever a file is read.
- `ix.domain` exports every type reachable from a public result and every port, and is the
  one public path to them.
- Output off a terminal is not wrapped, so a path or a command can be copied.
- `pyproject.toml` names `README.md` as the package's readme.

### Added: agent evaluation

- **Agents run again.** `agent-session` (a fresh session per trial, in a temporary working
  directory seeded from `fixtures`, `skills` and a `setup` command, on matrix's `claude-sdk`,
  `model` or `mock` runtime), `prompt`, and the sensors `activation`, `tool-usage` (new),
  `function-test`, `outcome` (new), `usage` and `judge` have adapters. A subject's `loop`
  runs self-review or test-feedback rounds. Extras: `ix[claude]`, `ix[models]`, `ix[otel]`.
- **Reports** carry `simulated` (a dry run on the mock runtime gives no verdict), `halt`,
  `spend`, `flags`, `confusion` (expected against observed, with precision and recall) and
  `screen` (probes at floor, ceiling, noisy or failed). Readings carry `detail`.
- **Spend.** A run stops starting trials once the next could pass its ceiling (exit 12);
  `ix plan` estimates spend from what an earlier run's trials cost, or from the declared
  `per_trial` before any run has.
- **Settings**: the `ix:` section of matrix's config tiers (`runs`, `spend_cap`).
- **Telemetry**: spans `ix.plan`, `ix.run`, `ix.trial`, `ix.sensor` under scope `ix`; the
  command installs the SDK from `OTEL_*` and carries its warnings in every `--json`
  document. `ix.configure_telemetry()`.
- **Breaking.** Probes are written inline or are the files of the `probes/` folder beside
  the experiment: `probes: {source: ...}`, the `ix.probe-source` point, `ProbeSource`,
  `ProbeSourceError` and the `probe_source` problem kind are gone. Experiments, probes,
  genres and kinds are read through matrix's loader (`python-frontmatter` is no longer a
  dependency), so a file's problems carry matrix's kinds and its source. A value of the
  wrong type is `wrong_shape`. `Sensor.sense` may return `Sensed`.

### Added: what an agent driving ix from `--skill` alone needed

- **`ix run <path> --dry-run`** (`ix.run(..., dry_run=True)`) runs the experiment as written
  on stand-ins: each agent session on matrix's `mock` runtime, replying with its probe's
  `mock_response`; the options only `claude-sdk` takes set aside; a judge scoring every
  reply 0.5. It is exploratory, spends nothing and is held to no registration. Its report
  says `Dry run on mock replies: checks the harness, not the agent` and gives neither a
  verdict nor an indication; `Report.dry_run` and `Report.stood_in` (what was set aside)
  record it, as do `RunManifest.dry_run` and `stood_in`. A subject with no stand-in (a
  `process`) is refused. Before, a dry run needed an edited copy of the experiment.
- **The `text-match` sensor**: `text_matched`, plain checks of the reply (`starts_with`,
  `ends_with`, `equals`, `contains`, `excludes`, `matches` a regular expression; options
  `ignore_case`, `strip`), from a probe's truth or the sensor's options. A rule such as
  "the reply starts with BANANA" no longer needs a graders module.
- **`ix runs` says what each run found**: `RunSummary.mode` (`gated`, `exploratory` or
  `dry`), `verdict`, `indication`, `spent` and `ended_at`, in the text and in `--json`.
- **`ix plan` prices a run from what a trial cost** once a run has measured it, in place of
  the declared `per_trial`, and says which it used (`SpendEstimate.source`: `measured` or
  `declared`).
- **The margin says whose it is.** `ix plan` prints `Margin:` with where it was set and what
  it means, and the design's provenance carries it.
- Two optional ports, both in `ix.domain`: `Review` (an adapter tells `validate` what only
  it knows; `Surroundings` is what it is shown) and `StandIn` (`StoodIn`), which a dry run
  uses. The `agent-session` subject, the `prompt` probe and the `judge` and `text-match`
  sensors implement them.
- The skill's "When to use ix" maps the person's question to the genre ("is B slower than
  A?" is `compare` with `superiority`; "is B no worse?" is `regress`), and says the margin
  is the person's. Its `agents` reference shows a complete skill evaluation (the folder,
  `SKILL.md` and its `name` and `description`, the `Skill` tool, the settings ix has the
  session read), `text-match`, what validate checks, and the dry run and pilot in order.

### Added: what a second agent driving ix from `--skill` alone needed

- **A run says its exit code and the next step.** After the report, `ix run` and `ix report`
  print on stderr the code, what it means and what to do next (`EXIT_NEXT`), with the
  experiment's path and the run's directory filled in; `Report.exit` (`code`, `kind`,
  `meaning`, `next`) carries the same in `--json`, and `Report.exit_kind` names the kind.
  The agent had learned a run's exit code only from `ix report`'s.
- **`Report.shows`** (`Shows:`): what the evidence shows, in plain words and in the
  direction it points, one sentence per primary decision with an interval:
  `build30's latency p50 is higher than build20's by 29.6% [26.2%, 33.1%]; lower is
  better, so build30 is worse`, or, against a threshold, which side of it the interval
  lies on. The verdict is unchanged; before, a `fails` on "build30 is better than build20"
  never said build30 was slower. A run a stand-in answered shows nothing.
- **`ix run --repeats N`** (`ix.run(..., repeats=N)`) pilots with N repeats in place of the
  file's, never below the genre's minimum, with `--exploratory` or `--dry-run` only; a run
  that gives a verdict refuses it (exit 2: it is held to the registered design). The
  report lists the change (`Report.overridden`, `RunManifest.overridden`, `Changed:`). The
  agent had edited the registered file to pilot.
- **`Report.best_case`** (`Best case:`): a run too small for even every trial passing to
  show a pass rate's threshold says so at the size it ran, as `ix plan` does at the file's.
  The agent's plan was at the file's 10 repeats, where 40 trials can show `>= 0.9`, so it
  said nothing; its pilot at 5 repeats (20 trials, best case `>= 0.839`) came out
  inconclusive with nothing saying why. The plan's check fires at 5 repeats, as tested.
- **A runtime warning is said once per run.** The warnings of the runtimes a run's subjects
  build (claude-sdk's permissive `permission_mode`) are taken once, before the run, at
  `subjects.<name>.<option>`: in `Report.warnings` (`RunManifest.warnings`) and
  `Plan.warnings`, and once on stderr without `--json`. What the runtime logs while ix
  builds it is not let through; before, it was printed once per trial, 20 times in a pilot.
- **An option written as truth is said to be one.** A probe's truth key that is an option
  of its kind (`mock_response` beside the truth in a probe file) is `truth_unclaimed` with
  a fix that shows it under `options:`; before, the fix said to correct its spelling.
- The probe screen is left out of a report a stand-in answered: canned replies read every
  probe at its floor or ceiling, which said nothing.
- The skill's `agents` reference shows a probe file with `options:`, the pilot with
  `--repeats`, and how to show that a skill made the difference: `activated_correctly`
  beside `text_matched`, and `compare` against a control with no skill. `EXIT_NEXT["ok"]`
  says what follows a run with no verdict.

### Changed: wording

- The non-inferiority sentence reads `<variant> is at most <margin> worse than <control> on
  <metric>` (was `is no worse than <control> by more than <margin>`), and a margin in the
  metric's own unit names it (`at most 3 ms worse`). Guardrails and `Decision.claim` read
  the same way.
- A report a stand-in answered gives no `indication`: what it found is about the harness.

### Packaging

- ix is installed from the repository at the release's tag:
  `uv tool install "git+https://github.com/mox-labs/gnx@ix-v0.5.0#subdirectory=components/capabilities/ix"`.
  The README and `ix --skill` name the tag, and a test fails when the version and the tag
  differ.
- The dependency on matrix is bounded to the minor ix is built against (`matrix>=0.6,<0.7`);
  matrix comes from the same repository through the workspace's `[tool.uv.sources]`, from a
  checkout and from a git URL alike.
- The package carries a copy of the repository's `LICENSE`, its classifiers and its project
  URLs. The `dev` extra adds `pytest-asyncio`.

### Fixed

- **A harness that could not see the agent gave a confident verdict.** A session given
  `skills` and `tools: []` ran with no `Skill` tool, so the skill could never fire, and the
  registered run said `fails`, 0 of 18, with no warning. `ix validate` now refuses a
  session its sensors cannot observe (`unobservable`): skills or `activation` with a
  `tools` list (or a `definition`'s) that leaves out the `Skill` tool, `activation` or
  `tool-usage` on the `model` runtime, a `tool-usage` tool the session may not call, an
  `activation` session with no skill, plugin or settings source to fire from, and files to
  `collect` with no tool to write them or in `plan` mode.
- **`validate` missed options of another runtime.** `skills`, `plugins`,
  `permission_mode` and `setting_sources` on a subject that does not run on `claude-sdk`
  were found only by `plan` and `run`, with a generic fix. `validate` reports each
  (`option_inapplicable`), naming the options to remove and the runtime that takes them.
- An `agent-session` subject whose `plugins` pattern (`plugins/*`) matched nothing ran its
  sessions without the plugins the experiment meant to measure. `ix plan` now lists it
  under `Runnable: no`, and `ix run` refuses it before anything starts.
- `Sensitivity:` in `ix plan` read the spread of the latest run even when a stand-in
  answered its trials (a dry run), or when every trial read the same number, and stated a
  detectable difference from it (0, for a run that never varied). Such a run is passed over.

### Documentation

- The README says what ix is for, the experiment model, and the sequence from `validate` to
  `report`, with a service comparison and an agent evaluation. A how-to,
  `docs/how-to/evaluate-an-agent.md`, takes an agent evaluation from the question to the
  verdict. SECURITY.md covers agent sessions, the code `function-test` and `outcome` run,
  and spend.
- The `catalog-routing` example loads the plugins this repository ships, from a checkout,
  and probes the skills they hold.

## 0.4.0 — 2026-10-13

ix runs an experiment. One run is one matrix run: three components wired by kind carry out the trials, matrix records them as they finish, and the analysis and the report are pure functions over that record.

### Added

- **`ix run <path> [--exploratory] [--json]`** carries out an experiment one trial at a time, in the order the plan fixed, and prints its report. It refuses an invalid experiment, a kind with no adapter, and (exit 7) an unregistered experiment. `--exploratory` runs an unregistered one and gives no verdict. A changed experiment runs, and its deviations are printed in the report.
- **`ix report <run>`** makes a run's report again from its record: `<run>` is a run directory, or an experiment, meaning its latest run. It works on a run in any state, one killed outright included.
- **`ix runs [path]`** lists the runs kept beside an experiment.
- **The record**: `<experiment directory>/.ix/runs/<experiment>-<UTC time>-<4 hex>/`, matrix's JSONL store, one file per kind. New kinds: `ix.v1.run` (the manifest: experiment, design, the registration held at run time, deviations), `ix.v1.trial` (the schedule), `ix.v1.bindings`, `ix.v1.interaction` (one row per trial, on disk when the trial finishes) and `ix.v1.reading`. ix keeps no file of its own.
- **Adapters** behind kinds that were only declared: subjects `process` (own process group, readiness check, the group killed after each trial) and `http`; the probe kind `http-load`, driven by k6 (closed and open load models, warm-up, body verification); sensors `timing` and `memory` (peak resident memory of the subject's process group, sampled with `ps` while the probe runs); environments `none` and `process`.
- **A verdict**: `holds`, `fails` or `inconclusive`, one finding per variant per cell and an overall verdict that holds only if every finding does. Intervals are a percentile bootstrap over blocks (seeded, so a report is reproducible) or a Wilson/Newcombe score interval for a rate; every comparison interval is widened by the A/A noise floor; decisions are corrected together by Holm's procedure; a model-judged metric never decides. **The method is provisional** and every report says so.
- **Failures with an owner**: `subject`, `harness` or `sensor`. A trial the subject failed counts against it; one the harness failed is missing data. A subject found dead when it is released is the cause of whatever the harness reported during the probe. Neither stops a run. A scalar reading that is NaN or infinite is a sensor failure (`not_finite`), never a value.
- **Exit codes** 7 (unregistered), 8 (the run failed), 10 (verdict fails), 11 (inconclusive), 12 (`run_interrupted`: a run that was stopped, with its report), 13 (`ix report` of a run that is still running), 130 (`interrupted`: any other command cut short by Ctrl-C, with the `ix.v1.error` envelope, as every capability CLI does). Ctrl-C and SIGTERM stop the trial in flight through matrix's stop path, kill what the run started, and leave a partial run that `ix report` reads.
- **What cannot be run says so early.** `ix validate` warns `kind_unimplemented` (and `analysis_unimplemented`) for a kind or analysis this ix has no code for; `ix plan` prints `Runnable: no`; `ix kinds` and `--skill` mark each kind; `Kinds.runnable` lists the type URLs with an adapter. `agent-session`, `prompt`, `inspect-task`, `activation`, `function-test`, `usage`, `judge` and `compose` are declared only.
- **`ix --skill` is a skill**: frontmatter (`name`, `description`, `metadata.version`) makes
  the printed text a `SKILL.md`. It holds what ix is for and when not to use it, install and
  prerequisites, a quick start that runs where `python3` and k6 are, the commands in order,
  and the errors and exit codes with what to do next. The genres, the kinds, the file's keys,
  running and the problem kinds moved to references: `ix --skill -r NAME`, where an unknown
  NAME is a usage error (exit 2). `ix.skill(reference)` is the same, and `ix.EXIT_NEXT` is the
  exit table's "what to do next" column.
- **Library**: `ix.run`, `ix.report`, `ix.runs`, the documents `ix.Report` (`ix.v1.report`) and `ix.Runs` (`ix.v1.runs`), and `ix.UnregisteredError`.
- `Plan.schedule_digest`: the digest of the list of trials in order. `Plan.unimplemented`. `Plan.runnable` (in `ix.v1.plan` as `runnable`): false when a kind has no adapter or a subject cannot start on this host; `ix plan` still exits 0.
- The example `examples/delay-server`: a small HTTP server with a configurable delay and two experiments over it.
- **Adapters plug in through matrix's registry.** ix's `matrix.extensions` entry point declares its points (`ix.subject`, `ix.probe`, `ix.sensor`, `ix.environment`, `ix.probe-source`) and registers its three components and its adapters under their kinds' type URLs; the composition root builds what an experiment names from the registry. A third party's adapter for its own kind is an entry point and no edit to ix. `matrix catalog` lists them all.
- A decision reports `decided_at`, the smallest significance level at which it would be made (none when no level makes it), and `allowed`, the level Holm's procedure gave it. Each interval method resolves levels down to a floor of its own: a percentile bootstrap of 5000 resamples to 2/4999, a score interval to 1e-6. A level at that floor is a bound, and Holm's procedure reads the bound. The family Holm's procedure corrects is fixed by the design: a decision that missing data left uncomputable stays in it, undecided.
- `http-load`: `requests`, `throughput`, `latency_ms` and `ttfb_ms` count only requests the subject answered successfully; a subject that answered none fails the trial (`no_answer`), and so does a first response with no body under `verify_body`. No request sent is the harness's (`no_requests`).
- **The run refuses what it can tell before starting**: a subject command that is not there, and an `http` subject whose `auth` names no set variable. A subject kind tells it by also being a `Preflight` (`unstartable`); one that is not has nothing to check. Likewise an environment provider that is a `Liveness` (`lost`) is asked after each trial whether its services are still up. Both ports are optional, so an adapter need not answer what it cannot tell. `Plan.unstartable` lists the same subjects before registration, and `ix plan` prints them under `Runnable: no`.
- A run's events reach the observers matrix's config names for ix (`observers:` under `matrix:`, in any tier `load_config` reads for the tool `ix`).
- `Decision.at_floor`, in the report document too: true when `decided_at` is the floor of the decision's interval method, a bound rather than a level found.
- The `ix.v1.error` envelope carries `details`: the wrong value (`value`) and where it is (`path`) when there is one, and a matrix error's own details when ix carries one over. `IxError.details` holds the same.
- `ix -h` is `ix --help`. A failure ix did not classify prints the `ix.v1.error` envelope with kind `unknown` (a traceback too, without `--json`). A failing command prints `error (<kind>): <message>` and `fix: <fix>` on stderr, as `matrix` does. Between trials it asks the environment whether its services are still up; one that went down fails the run, and the trial in flight is the harness's (`environment_lost`). A deferred release that failed or was abandoned is in the report's errors.

### Changed (breaking)

- The subject kind `agent` is `agent-session`: `agent` is a reserved segment in the registry's type-URL grammar, so `ix.v1.subject.agent` could never be registered. A genre or kind whose name that grammar refuses is refused (`genre_invalid`, `kind_invalid`) with the grammar's reason; ix adds only the `<namespace>.v<N>.<family>.<name>` structure on top.
- Text output: the `Next:` hints, the count and list of a validation's warnings, the "incomplete" note and the table footnotes of `ix genres` and `ix kinds` are commentary and go to stderr; stdout holds the result alone.
- **ix depends on `matrix`.** Importing `ix` still loads no matrix; only `ix.composition` and `ix/adapters/*/matrix_*.py` import it, and a test holds that.
- ix depends on `httpx`, with which a started program's `ready` URL is asked whether it answers.
- **The plan digest covers the order of the trials**, so every plan digest differs from 0.3.0's and an experiment registered under 0.3.0 shows a `plan_digest` deviation.
- Subject kind `http`: the option `base_url` is `url`, so `{url}` in a probe means the same thing for every subject kind; it offers `headers` as well as `url`. `auth` is `env:NAME`, a bearer token.
- Sensor `memory`: the option `source` is gone; its metric is resident memory of the subject's process group.
- Probe kind `http-load`: `rate` is a rate option (`80/s`, `600/m`), required when `load_model` is `open`, and `ix validate` checks both; `concurrency` bounds the load tool's clients under an open model; `verify_body` means every body matches the first one fetched; the option `tool` is gone. Under an open model, every client is started before the load, so arrivals k6 drops are measured as the subject's (it was too slow for the rate). `throughput` counts only requests answered within the measured time: a request still in flight when it ends is cut off, not counted.
- A kind option may be `required_when` another option has a value.
- The error kind for a failure ix did not classify is `unknown`, as in matrix and recon; a usage error is a `UsageError` (kind `usage`). `ix.EXIT_CODES` maps every kind and outcome to its code, and `ix.EXIT_MEANINGS` says what each means.
- `ix validate` on an agent experiment now carries `kind_unimplemented` warnings. It is still valid and still exits 0.
- Exit code 0, 3 and 4 gained meanings (see the table); the new problem kinds are `kind_unimplemented` and `analysis_unimplemented`.
- The `compare` genre's analysis takes no parameters (`pairing` and `correction` are gone): decisions are always corrected by Holm's procedure. A genre that gives one of ix's analyses a parameter is `analysis_unimplemented`, and `ix run` refuses it.

### Not built

- Trials run one at a time. No spend ceiling is enforced during a run. No leftover-subject sweep after a run is killed outright (a later trial whose subject's address already answers is a harness failure, `address_in_use`, not a measurement). The sensors cannot be re-run over a stored run and written back.

## 0.3.0 — 2026-10-13

ix is now the experiment model and nothing else: one file that names its genre, and commands that check it, plan it and register it. The agent-eval harness is removed. **ix does not run an experiment in this release**; there is no `ix run`.

### Removed (breaking)

- **The agent-eval harness**: the commands `ix run`, `ix results`, `ix compare`, `ix experiment` and `ix lab`; the engines (native and Inspect AI), the sensors' implementations, the simulated runtime, the results store, the config tiers (`ix.yaml`, `~/.ix/config.yaml`), and its documents (`ix.v1.results`, `ix.v1.results-list`, `ix.v1.comparison`, `ix.v1.labs`, `ix.v1.init`).
- The dependencies on `matrix`, `hardline` and `claude-agent-sdk`, the `inspect` and `deepeval` extras, and the `matrix.extensions` entry point.
- The earlier `experiment.yaml` format (`sensors:`/`sensor:`, `trials:`, `engine:`, `subjects:` as a list). A file in that format is refused key by key like any other unknown key; nothing converts it.

### Added

- **The experiment file** (`ix.v1.experiment`): `name`, `question`, `rationale`, `genre`, `subjects` (name to `{kind, options}`), `control`, `probes` (a list, or `{source: directory, path}`), `factors`, `environment`, `sensors`, `metrics`, `primary`, `threshold`, `comparison`, `margin`, `guardrails`, `repeats`, `seed`, `spend`. Unknown keys are refused at the top of the file and beside every `kind`.
- **Genres as data** (`ix.v1.genre`): `evaluate`, `compare`, `characterize` and `regress` (which extends `compare`). A genre declares `roles`, the factor policy, `must_set`, `comparisons` (each with the sentence it claims), `design` (`repeats: {default, min}`, `order`, `calibration`, `estimator`, and a note on its standing), the analysis, `verdict_form`, the report sections and `guidance`. Extension is narrowing only, one level deep; a child cannot add or change an analysis parameter.
- **Kinds as data** (`ix.v1.kind`): subject kinds `process`, `http`, `agent`; probe kinds `prompt`, `http-load`, `inspect-task`; sensors `timing`, `memory`, `activation`, `function-test`, `usage`, `judge`; environment kinds `none`, `process`, `compose`. Each declares its options (types, required), effects, the facets it offers and needs, and for a sensor its metrics (with whether a model judges them) and the probe truth it reads. They are declarations: nothing here starts or measures anything.
- **Entry points `ix.genre` and `ix.kind`**: a package registers a package of YAML files; ix registers its own the same way. A lab keeps `genres/` and `kinds/` beside its experiment. A name belongs to the package that owns its namespace (`ix` owns `ix.*`), and another file declaring it is refused alone; two other files declaring one name are both refused.
- **`ix validate`**: every problem in one batch, each with `path`, `kind`, `message`, `fix`, `allowed` and `got`. It checks the experiment against its genre; every kind's options (`kind_unknown`, `option_unknown`, `option_missing`, `option_invalid`); that probe kinds fit subject kinds (`kind_unfit`); that every named metric has exactly one provider (`metric_unprovided`, `metric_ambiguous`, `metric_mismatch`); probe truth no sensor reads (`truth_unclaimed`); and spend (`spend_unbounded`, `spend_over_ceiling`). `complete: false` when the file did not load and the later checks did not run.
- **A model-judged metric never decides.** `judged` is declared by the sensor and is not a key of the experiment file. A judged metric is refused as `primary` and as a guardrail in any genre with a verdict (`judged_gate`).
- **Two reductions**: `statistic` reduces one trial's reading (`p99` of a histogram); `estimator` combines the trials (`mean`; `rate` for a boolean), defaulted by the genre.
- **`ix plan`**: the question, the hypothesis rendered from the genre (`Decides:`), the guardrails and the form of the verdict; then subjects and roles, the trial arithmetic, the estimated duration where probe kinds declare one, the order, the sensors, the effects (from the kinds, plus any the author added), the spend, the registration status, and every design value with its source. The digest is over meaning: stable against a comment, key order, a default written out, reworded prose and a field a later ix adds.
- **`ix register`**: writes `<file-stem>.registration.json` with the design as resolved (what the file sets and what the genre supplies) and the digests of the probe set, the experiment and the plan. A changed experiment is refused (exit 3). `--amend --reason "<why>"` replaces the record and keeps the superseded one, with the reason and the deviations accepted, inside it. A stored record tolerates fields this ix does not know.
- **`ix deviations`**: lists each frozen value that changed; exits 9 when any did.
- **`ix genres`, `ix kinds`, `ix --skill`**: the installed genres and kinds, and a document generated from them that teaches how to write an experiment, with a minimal example per built-in genre.
- **One error envelope** (`ix.v1.error`) for every failing command, usage errors included, always with `problems` and `deviations`. One exit-code table (`ix.EXIT_CODES`): 0, 1, 2 usage, 3 config, 4 not found, 9 deviations.
- **A declared library API** (`ix.__all__`): `load`, `validate`, `resolve`, `plan`, `register`, `deviations`, `genres`, `kinds`, `skill`, `error_document`, the documents they return, `Experiment`, `Genre`, `Kind`, the errors, `PROBLEM_KINDS` and `EXIT_CODES`. Each function takes a path or an `Experiment` built in memory.
- Examples: `examples/proxy-streaming` (a service comparison) and `examples/catalog-routing` (an agent evaluation with probes in files).
- Tests that scan imports: `ix.domain` and `ix.application` import only from an allowlist; only `ix.composition` imports an outbound adapter; the command line imports only `ix`; nothing imports a host.

### Changed

- Every document id is `ix.v1.*`.
- SECURITY.md describes what ix now reads and writes.
