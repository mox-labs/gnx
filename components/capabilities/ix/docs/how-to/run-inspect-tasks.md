# Running Inspect AI's tasks

You have an [Inspect AI](https://inspect.aisi.org.uk/) task, and a question that needs a design
around it: is this solver better than that one, does this model still pass after the prompt
changed. ix runs the task's samples as trials. Inspect keeps its solvers, tools, sandboxes and
scorers; ix keeps the order, the repeats, the A/A check, the registration and the verdict.

One trial is one sample, run once: `inspect eval <task> --sample-id <id> --epochs 1`, in the task's
own environment. Each trial starts Inspect again, which takes a second or two. For thousands of
cheap samples in one pass, use Inspect alone.

## What you need

Inspect in the environment that has the task, with whatever its model provider needs. ix does not
depend on it. Name that environment's Python as `python`, or have `inspect` on `PATH`. This page was
written with Inspect 0.3.298.

## Two solvers on one task

`arith.py` holds a task, `sums`, whose samples are `s1` to `s5`, scored by `match()` and
`includes()`, and a solver, `adds`
(`components/capabilities/ix/examples/inspect-solvers`). On Inspect's mock model, which calls no provider:

```yaml
name: solvers
question: Does the solver that works the sum out pass more samples than the model alone?
genre: compare
control: alone
subjects:
  alone: {type: inspect, model: mockllm/model}
  works-it-out: {type: inspect, model: mockllm/model, solver: arith.py@adds}
comparison: superiority
primary: {metric: inspect_passed}
metrics: [tokens_total]
sensors: [{type: inspect-score, scorer: match}]
repeats: 5
probes:
  - {id: s1, type: inspect-sample, task: arith.py@sums, sample: s1, python: .venv/bin/python, files: [arith.py]}
  - {id: s2, type: inspect-sample, task: arith.py@sums, sample: s2, python: .venv/bin/python, files: [arith.py]}
```

```bash
ix validate . && ix plan .
ix run . --exploratory
```

`ix plan` loads the task once, in its environment, and says what it found:

```
Requires:     yes  '.venv/bin/python' is an executable file  (probes.0, probes.1)
              yes  Inspect loads arith.py@sums and finds sample s1 in it (sandbox none, sample_digest sha256:27d0…)  (probes.0)
```

```
Verdict:      none: Dry run on mock replies: checks the harness, not the agent
…
  works-it-out: holds
    primary: inspect_passed value (rate) better than alone: holds
      difference +100.00pp [+44.49pp, +100.00pp] (95%, unadjusted, these probes), higher is better, tango (paired), n 10, decided at 0.00157 (allowed 0.05)
```

A run on `mockllm` measures the harness, so it never gives a verdict. Put a real model in both
subjects, look at `Model calls` in the plan, then register and run. `--dry-run` is refused for an
`inspect` subject: a task or a solver may name a model of its own, which ix cannot replace.

**The subject is what is under test**: `model`, `solver`, `generate` (Inspect's generation settings),
`max_retries`, `model_args`, `sandbox`. Change one of them between two subjects. **The probe is the
stimulus**: a task and one sample of it. Keep probes in a `probes/` folder, one file each, once there
are more than a few.

## Which score may decide

`inspect-score` reads one scorer. Name it, unless the sample has only one.

| The scorer | Read as | May decide |
|---|---|---|
| `answer`, `choice`, `exact`, `f1`, `includes`, `match`, `math`, `pattern` | `inspect_passed`, `inspect_score` | yes |
| `model_graded_qa`, `model_graded_fact` | `judged_inspect_passed`, `judged_inspect_score` | no |
| any other, yours included | `judged_…` | no, until you say `judged: false` |

A model's judgement never decides a verdict in ix, and Inspect's scorers may call a model, so one
ix does not know is taken to. `judged: false` says yours does not. The log shows which models each
scorer called: if it did call one, the reading is refused whatever the file says. A scorer of your
own with the name of one of Inspect's is taken for Inspect's until its log shows otherwise.

**A sample passes** when its score reaches `pass_at`, 1 when left out. `C` is 1, `P` 0.5, `I` and `N`
0. A score that is a list, a mapping, a word or missing gives no reading, with the reason, and is
never counted as 0.

**Name a grader.** A model-graded scorer asks for the role `grader`. With none, Inspect lets the
model under test grade its own answer. ix refuses that reading, and any by a model the subject itself
called. Give one:

```yaml
subjects:
  model: {type: inspect, model: openai/gpt-5, model_roles: {grader: anthropic/claude-sonnet-4-5}}
```

`tokens_total` and the rest of `usage` count the subject's calls alone, never the grader's.

## Sandboxes

A sample runs in the sandbox its task or the sample names, or the subject's `sandbox` in place of
both. Inspect's `local` sandbox runs what the model wrote on this machine, as you. ix reads which
sandbox a sample would use before it runs, and refuses `local` (`sandbox_local`) unless the subject
says `sandbox: local`. This is about Inspect's sandbox. The task's own code, its solvers and its
scorers run on this machine either way: run a task only if you would run its author's program.

Trials run one at a time. When one is stopped, Inspect is interrupted as by Ctrl-C and given a
minute to bring its sandbox down.

## Whose failure

| What happened | Whose |
|---|---|
| the solver raised, whether or not a call to a model had failed before | the subject's |
| a limit was reached | no failure: the sample is scored as it stands, and `hit_limit` is true |
| a limit was reached and nothing was scored | the subject's |
| Inspect did not start, the task did not load, the sandbox did not come up | the harness's |
| scoring raised | the harness's |
| a call to a model provider failed, and that ended the sample | the harness's: Inspect does not say if the provider or the request was at fault |

A harness failure is missing data. If a subject's hard samples are the ones that fail this way, the
rest flatter it, so read the report's `Failures` before the verdict. `timeout` is given to Inspect as
the sample's time limit, unless the task sets a shorter one, so that a sample that runs long is
scored and not lost.

## What to know before comparing with Inspect's own numbers

- **ix combines the trials, not Inspect.** A task may combine several epochs of a sample (`pass_at(3)`)
  or report a metric over its whole dataset (`grouped`). One sample run once cannot show either. The
  report flags such a task: its numbers here are ix's own.
- **The same sample every time.** ix digests what a sample asks when the task is read (its input with
  roles and images, its target, choices, setup, metadata and the names of its files), and a trial
  whose log asks something else is the harness's failure (`sample_changed`). A sample with no id has a
  number, and a task that shuffles with no seed gives another question under that number each time.
  So does metadata that holds a time or a random id made when the task loads.
  To pin a sample across runs, write the digest `ix plan` prints as the probe's `sample_digest`. What
  a sample's files hold is not in it: list those as the probe's `files`.
- **An id is one sample.** Inspect reads a comma as a list and `*?[` as a pattern. `ix validate` refuses
  both.
- **The seed.** Each trial passes a seed of its own in `generate`. It reaches the model only where the
  provider takes one, and it seeds neither a solver nor a tool.
- **The environment is not a setting.** Every `INSPECT_EVAL_*` variable sets an option of `inspect
  eval`. ix keeps them from Inspect, those in a `.env` file included. Keys and other variables pass
  through.
- **Spans stay in Inspect's process**, so an `evaluator` that reads them (`ToolCorrectness`,
  `TrajectoryMatch`) is refused on an `inspect` subject. `tool-usage` reads the calls instead.

Next: [types](../reference/types.md) for every option, [evaluating an agent](evaluate-an-agent.md) for
an agent that is not an Inspect task, and `ix --skill -r inspect`.
