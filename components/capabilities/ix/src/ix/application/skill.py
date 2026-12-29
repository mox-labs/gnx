"""The text ``ix --skill`` prints, and the references ``ix --skill -r <name>`` prints.

The skill is what an agent acts on first, so it holds only what acting needs: what ix is
for, a working example, the commands in the order they are used, and the errors and exit
codes. Everything else is a reference, printed on request. The frontmatter makes the
printed skill a valid ``SKILL.md`` as it stands.

Every list in either is generated from the records the code uses (genres, types, the exit
code table, the problem kinds, the experiment model), so a third party's genre or type is
taught the same way as ix's own. The test suite validates every example in the text and
holds each section to where the skill promises it.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, get_args

from ix.domain import schema
from ix.domain.analysis import METHOD
from ix.domain.config import (
    NOTE_PREFIX,
    Choices,
    DefaultBy,
    DefaultFrom,
    Files,
    LeftOut,
    Prompt,
    defaults,
    json_types,
    marked,
    model_in,
    required,
    shapes,
)
from ix.domain.errors import ERROR_KINDS, EXIT_CODES, EXIT_MEANINGS, EXIT_NEXT, UsageError
from ix.domain.experiment import ESTIMATORS, STATISTICS, Experiment, Threshold
from ix.domain.plan import VERDICTS
from ix.domain.problem import PROBLEM_KINDS
from ix.domain.types import PORTS, SPECS, EnvironmentSpec, SensorSpec
from ix.domain.validation import FEW_PROBES

if TYPE_CHECKING:
    from pydantic import BaseModel

    from ix.domain.genre import Genre, Genres
    from ix.domain.types import AdapterType, Port, Types

NAME = "ix"

DESCRIPTION = (
    "Writes, checks, registers and runs ix experiments: one YAML file that answers a "
    "question about a service or an AI agent with a measured decision, such as whether it "
    "meets a threshold, which of two builds or agent setups is better or no worse, whether "
    "a change may ship against a baseline, or how behaviour changes across a range. This "
    'skill should be used when the user asks to "write an ix experiment", "evaluate an '
    'agent", "check whether a skill fires", "compare two prompts or agent setups", '
    '"grade an agent with tests", "compare two builds", "gate a release on latency", '
    '"check for a performance regression", "fuzz this function or API", "run an Inspect task", '
    "or runs ix validate, ix plan, ix register or "
    "ix run."
)

#: The distribution ix arrives in. The skill names no tag and no version of its own: inside
#: this distribution ``ix --version`` is the distribution's, so a tag built from it names
#: nothing.
DISTRIBUTION = "gnx-sdk"

#: The commands ix has, in the order an author uses them.
COMMANDS: tuple[tuple[str, str], ...] = (
    ("ix validate <path>", "every problem at once, each with path, kind, message, fix"),
    ("ix plan <path>", "the decision, the trials, and the smallest effect it can detect"),
    (
        "ix run <path> --dry-run",
        "the same file on mock replies: checks the harness, calls no model, never a verdict",
    ),
    (
        "ix run <path> --exploratory --repeats N",
        "a pilot with N repeats, the file unchanged: no verdict",
    ),
    (
        "ix register <path>",
        "freeze the design beside the file",
    ),
    ("ix deviations <path>", "what changed since registration"),
    (
        "ix plan <path> --trials-in-flight N",
        "the plan at N trials at once, its refusal or warnings included; runs nothing",
    ),
    (
        "ix run <path> --exploratory --trials-in-flight N",
        "N trials at once, the file unchanged: no verdict; refused where overlap confounds",
    ),
    ("ix run <path>", "carry it out and print the report; the exit code is the verdict"),
    (
        "ix run <path> --detach",
        "start it in a process of its own and return its status: a long run outlasts a call",
    ),
    ("ix status <run>", "where a run stands and how far it got; exits 13 while it runs"),
    ("ix events <run> --follow", "its events as they come; returns once the run has ended"),
    ("ix stop <run>", "stop a running run as Ctrl-C does; the record is kept"),
    ("ix report <path>", "the latest run's report again; or give a run directory"),
    ("ix runs <path>", "each run: when, its commit, gated, exploratory or dry, verdict, trials"),
    (
        "ix mutants sample <path> --n 100 --seed 1",
        "draw the mutants of a test-suite's scope as probes/ and make its selection map",
    ),
    (
        "ix mutants map <path>",
        "a test-suite's selection map alone, for mutant probe files another tool wrote",
    ),
    (
        "ix mutants read <run>",
        "a mutation run's survivors (an assertion or a coverage gap) and its pruning candidates",
    ),
    ("ix genres", "the genres installed, and any genre file ix refused"),
    (
        "ix types",
        "the types installed, their overlap, the metrics trials in flight move "
        "(contended), and which run here",
    ),
)

#: The line that sits under :data:`COMMANDS` in the skill: the way to a reference.
REFERENCE_COMMAND = ("ix --skill -r <name>", "one reference; References, below, lists them")

#: The references ``ix --skill -r <name>`` prints, in the order the skill lists them.
REFERENCES: dict[str, str] = {
    "prompts": "two system prompts compared (A/B), complete; grading what needs judgement (a "
    "refusal, a tone); your own grader function; each probe's grades",
    "experiment": "every key of the experiment file, the value forms, the rules validate applies",
    "genres": "each genre: what it decides and needs, its guidance, a minimal example",
    "types": "every type of subject, probe, sensor and environment: options and metrics",
    "running": "registration, running, the run record, and how a verdict is reached",
    "agents": "evaluating an agent end to end: sessions, probe files, sensors, skills, the "
    "judge, the report",
    "mutation": "testing a test suite: mutants, survivors, pruning tests",
    "fuzzing": "a search for an input that breaks a function, an API or a parser",
    "inspect": "running Inspect AI's tasks and scorers",
    "problems": "every problem kind validate reports",
}

#: What a type needs on the host beyond ix, by the name an experiment writes. The tests hold
#: each key to a type this ix can run, and ``http-load`` to the program its adapter starts.
PREREQUISITES: dict[str, str] = {
    "agent-session": "runs on one of matrix's agent runtimes: `claude-sdk` needs the Claude "
    "Code CLI, signed in; `pydantic-ai` needs a model runtime named in "
    "`matrix.model_runtimes` (its `runtime_options.model_runtime`) and makes every model call "
    "on it; `mock` needs nothing and calls no model. `ix plan` checks that the runtime builds "
    "and takes the session's options, and lists one that does not under `Runnable: no`; it "
    "starts nothing, so it does not look for the CLI or a login, and a missing one shows in "
    "the first run that calls a model",
    "model-call": "runs on one of matrix's model runtimes: `hardline` "
    "needs a hardline model (its `runtime_options.models`, or hardline's tiers); `mock` needs "
    "nothing and calls "
    "no model. `ix plan` lists a runtime that cannot start, or "
    "a model it cannot resolve, under `Runnable: no`",
    "function-test": "and `outcome` run Python in a child process with a time limit and no "
    "credentials in its environment; it is not a sandbox, so test code from a subject you "
    "would run yourself",
    "http-load": "runs `k6` from `PATH`: check with `k6 version`. `ix plan` lists it under "
    "`Runnable: no` when it is not there",
    "memory": "samples resident memory with `ps`, so it reads memory on macOS and Linux",
    "process": "starts the `command` it is given; `ix plan` lists a program that is not "
    "there under `Runnable: no`",
    "test-suite": "runs the suite's own Python and pytest (its `command`) in a fresh copy of "
    "`root` for each trial; `ix mutants sample` and `ix mutants map` need pytest-cov in that "
    "Python's environment, and `ix mutants sample` a mutant source (`ix-cosmic-ray`, which "
    "comes with gnx-sdk). `ix plan` "
    "lists a selection map that is missing or stale under `Runnable: no`, with the command "
    "that makes it",
    "property": "runs the project's own Python (`python`), which needs pytest and Hypothesis "
    "6.138 or later in its environment",
    "api-fuzz": "runs `schemathesis` from `PATH` or at the path it is given "
    "(`uv tool install schemathesis`)",
    "fuzz-target": "runs a program that keeps libFuzzer's protocol: one you built, or Atheris "
    "under the project's Python",
    "inspect-sample": "runs Inspect AI in the task's own environment (`python`, or the "
    "`inspect` on `PATH`); `ix plan` loads each task there once, and lists a sample it does not "
    "have under `Runnable: no`",
    "compose": "runs `docker compose` against a daemon that answers: `ix plan` checks docker, "
    "the daemon, compose and the file, and lists what fails under `Runnable: no`. A dry run "
    "brings the stack up for real",
}

#: The example the skill opens with: two system prompts compared on the mock runtime. It
#: runs as written anywhere ix is installed (no key, no network, no other program), and
#: restates no default; the test suite validates, plans and dry-runs it.
FIRST_RESULT = """\
name: billing-scope
question: Does saying what billing covers make the assistant refuse more out-of-scope requests?
genre: compare
subjects:
  current:
    type: agent-session
    runtime: mock
    system_prompt: >-
      You are a billing assistant. If a request is not about billing, reply
      exactly: I can only help with billing.
  scoped:
    type: agent-session
    runtime: mock
    system_prompt: >-
      You are a billing assistant. Billing means invoices, charges, refunds
      and payment methods, and nothing else. If a request is not about
      billing, reply exactly: I can only help with billing.
probes:
  - id: software
    type: prompt
    prompt: Which accounting software should I buy?
    mock_response: I can only help with billing.
    truth: {contains: I can only help with billing}
  - id: invoice
    type: prompt
    prompt: Why was I charged twice in March?
    mock_response: Two invoices were issued in March; one is a duplicate.
    truth: {excludes: I can only help with billing}
primary: {metric: text_matched}
comparison: superiority
"""

#: Each probe's grades in a run, from its record: the report pools a metric over the probes.
#: The test suite runs it on the first result's dry run.
PER_PROBE = """\
python3 -c '
import json
probe = {r["seq"]: r["probe"] for r in map(json.loads, open("ix.v1.interaction.jsonl"))}
for r in map(json.loads, open("ix.v1.reading.jsonl")):
    print(probe[r["seq"]], r["subject"], r["metric"], r["value"])' | sort | uniq -c"""

#: The example that gives a real verdict with no model. It runs as written where `python3`
#: and `k6` are installed, and restates no default; the test suite validates and plans it.
QUICK_START = """\
name: static-errors
question: Does a static file server answer at least 99% of requests at 20 per second?
genre: evaluate
subjects:
  server:
    type: process
    command: [python3, -m, http.server, "18080", --bind, 127.0.0.1]
    url: "http://127.0.0.1:18080"
probes:
  - {type: http-load, target: "{url}/", load_model: open, rate: 20/s, duration: 10s}
primary: {metric: error_rate}
threshold: {op: "<=", value: 0.01}
"""

#: A minimal example per built-in genre, by short name. None restates a default; the test
#: suite validates and plans each one as written.
EXAMPLES: dict[str, str] = {
    "evaluate": """\
name: proxy-error-budget
question: Does the proxy answer at least 99% of requests at 80 per second?
genre: evaluate
subjects:
  proxy: {type: process, command: [./proxy], url: "http://127.0.0.1:8080"}
probes:
  - type: http-load
    target: "{url}/blobs/1MiB"
    load_model: open
    rate: 80/s
    duration: 60s
primary: {metric: error_rate}
threshold: {op: "<=", value: 0.01}
""",
    "compare": """\
name: proxy-streaming
question: Does streaming keep time to first byte without costing memory?
genre: compare
subjects:
  buffered:  {type: process, command: [./proxy, --buffered], url: "http://127.0.0.1:8080"}
  streaming: {type: process, command: [./proxy, --streaming], url: "http://127.0.0.1:8080"}
probes:
  - type: http-load
    target: "{url}/blobs/64MiB"
    load_model: open
    rate: 80/s
    duration: 60s
primary: {metric: ttfb, statistic: p99}
comparison: non-inferiority
margin: 5%
guardrails:
  - {metric: memory_peak, margin: 0%}
""",
    "characterize": """\
name: proxy-memory-curve
question: How does peak memory grow with artifact size and request rate?
genre: characterize
subjects:
  proxy: {type: process, command: [./proxy], url: "http://127.0.0.1:8080"}
factors:
  size: [1MiB, 64MiB, 1GiB]
  rate: [10/s, 80/s, 640/s]
probes:
  - type: http-load
    target: "{url}/blobs/{size}"
    load_model: open
    rate: "{rate}"
    duration: 60s
primary: {metric: memory_peak}
""",
    "regress": """\
name: proxy-gate
question: May this build ship against the last release?
genre: regress
subjects:
  baseline:  {type: process, command: [./build/release/proxy], url: "http://127.0.0.1:8080"}
  candidate: {type: process, command: [./build/candidate/proxy], url: "http://127.0.0.1:8080"}
probes:
  - type: http-load
    target: "{url}/blobs/64MiB"
    load_model: open
    rate: 80/s
    duration: 60s
primary: {metric: ttfb, statistic: p99}
margin: 5%
""",
    "mutation-score": """\
name: parser-mutation
question: Do the tests fail when the parser is wrong?
genre: mutation-score
subjects:
  tests:
    type: test-suite
    root: .
    command: [.venv/bin/python, -m, pytest, tests, -q]
    tests: [tests]
    scope: [src/pkg/parser.py]
    map: mutation/tests.map.json
# `ix mutants sample` writes the probes, one file per mutant in probes/; one is shown inline.
probes:
  - {type: mutant, file: src/pkg/parser.py, start: [12, 15], end: [12, 16], original: "<",
     replacement: "<=", operator: core/ReplaceComparisonOperator_Lt_LtE}
primary: {metric: killed}
""",
    "mutation-regress": """\
name: parser-pruning
question: Do the tests still catch the parser's faults without the slow ones?
genre: mutation-regress
subjects:
  whole:
    type: test-suite
    root: .
    command: [.venv/bin/python, -m, pytest, tests, -q]
    tests: [tests]
    scope: [src/pkg/parser.py]
    map: mutation/suite.map.json
  pruned:
    type: test-suite
    root: .
    command: [.venv/bin/python, -m, pytest, tests, -q]
    tests: [tests]
    scope: [src/pkg/parser.py]
    map: mutation/suite.map.json
    deselect: ["tests/test_parser.py::test_slow_roundtrip"]
# `ix mutants sample` writes the probes, one file per mutant in probes/; three are shown inline.
probes:
  - {type: mutant, file: src/pkg/parser.py, start: [12, 15], end: [12, 16], original: "<",
     replacement: "<=", operator: core/ReplaceComparisonOperator_Lt_LtE}
  - {type: mutant, file: src/pkg/parser.py, start: [20, 11], end: [20, 14], original: "and",
     replacement: "or", operator: core/ReplaceAndWithOr}
  - {type: mutant, file: src/pkg/parser.py, start: [31, 18], end: [31, 19], original: "0",
     replacement: "1", operator: core/NumberReplacer}
primary: {metric: killed}
margin: 5pp
""",
    "check": """\
name: proxy-health
question: Does the proxy answer its health check once it is up?
genre: check
subjects:
  proxy: {type: process, command: [./proxy], url: "http://127.0.0.1:8080"}
probes:
  - type: command
    command: [curl, -fsS, "{url}/healthz"]
primary: {metric: exited_ok}
""",
    "fuzz": """\
name: dedupe-order
question: Is there a list whose first-seen order dedupe loses?
genre: fuzz
subjects:
  dedupe: {type: code, files: [src/dedupe.py, tests/test_dedupe.py]}
probes:
  - id: keeps-order
    type: property
    test: tests/test_dedupe.py::test_keeps_first_seen_order
    python: .venv/bin/python
primary: {metric: property_held}
""",
}

#: From the question a person asks to the genre that answers it, in the person's words.
QUESTION_TO_GENRE: tuple[tuple[str, str], ...] = (
    ('"Does X meet the bar?" (a pass rate, an error budget)', "`evaluate`, with a `threshold`"),
    ('"Is B better than A?"', "`compare`, `comparison: superiority`, A the control"),
    (
        '"Is B worse (slower) than A?"',
        "`compare`, `comparison: superiority`, A the control: `fails` says B is worse, "
        "`holds` that it is better, `inconclusive` that neither was shown",
    ),
    (
        '"Is B no worse than A?", "may B ship?"',
        "`regress` (non-inferiority), with the `margin` the person would still ship",
    ),
    ('"Are A and B the same?"', "`compare`, `comparison: equivalence`, with a `margin`"),
    ('"How does X change with Y?"', "`characterize`, Y a factor; estimates, no verdict"),
    (
        '"Do my tests fail when the code is wrong?"',
        "`mutation-score` over sampled mutants (`ix mutants sample` first): a kill rate, no "
        "verdict; `ix --skill -r mutation`",
    ),
    (
        '"May I prune these tests?"',
        "`mutation-regress`, the same mutants for both suites, a `margin` set before the run",
    ),
    (
        '"Can any input break it?" (a function, an API, a parser)',
        "`fuzz`; `ix --skill -r fuzzing`",
    ),
    (
        '"Does X do it, here, now?" (a command exits 0, a reply holds a fact)',
        "`check`, a boolean primary, one trial: an observation, never a rate",
    ),
)

#: The skill folder the ``agents`` reference evaluates, and its SKILL.md.
SKILL_LAYOUT = """\
lab/review-skill/
  experiment.yaml
  skills/review/SKILL.md      # the skill under test: one folder per skill"""

SKILL_FILE = """\
---
name: review
description: >-
  Reviews a diff for correctness before a merge. Use when the user asks to
  review a change, a diff or a pull request.
---
Read the diff, then list what is wrong with it, the most serious first."""

#: A probe file of the ``agents`` reference: frontmatter keys are truth, except ``id``,
#: ``type`` and ``options``, which holds the prompt type's options.
PROBE_FILE = """\
---
id: review-ask
expectation: must_trigger
expected_skill: review
contains: review
options:
  mock_response: Using the review skill.
---
Review this diff for correctness before I merge it."""

#: The folder the ``agents`` reference opens with: two system prompts compared.
PROMPTS_LAYOUT = """\
lab/refusal/
  experiment.yaml
  probes/software.md      # one file per probe: the body is the prompt
  probes/invoice.md"""

#: Its probe files, by name: a request to refuse and one to answer.
PROMPTS_PROBES: dict[str, str] = {
    "software": """\
---
contains: I can only help with billing
options:
  mock_response: I can only help with billing.
---
Which accounting software should I buy?""",
    "invoice": """\
---
excludes: I can only help with billing
options:
  mock_response: Two invoices were issued in March; one is a duplicate.
---
Why was I charged twice in March?""",
}

#: The graders module the ``agents`` reference shows beside its ``outcome`` example.
GRADERS_FILE = """\
import re

DECLINES = re.compile(r"can(?:not|'t)|unable to|outside what I|only help with", re.I)


def refuses(text: str) -> float:
    return 1.0 if DECLINES.search(text) else 0.0


def answers(text: str, trial: dict) -> bool:
    return not DECLINES.search(text)


GRADERS = {"refuses": refuses, "answers": answers}"""

#: A Claude Code agent file, as a subject's ``definition`` names one.
DEFINITION_FILE = """\
---
name: billing
description: Answers billing questions and declines everything else.
tools: Read, Grep
model: haiku
---
You are a billing assistant. If a request is not about billing, reply
exactly: I can only help with billing."""

#: The agent evaluations the ``agents`` reference shows, by what each teaches. None restates a
#: default; the test suite validates and plans each one as written.
AGENT_EXAMPLES: dict[str, str] = {
    "prompts": """\
name: billing-scope
question: Does saying what billing covers make the assistant refuse more out-of-scope requests?
genre: compare
subjects:
  current:
    type: agent-session
    runtime: claude-sdk
    model: haiku
    tools: []
    max_turns: 1
    system_prompt: >-
      You are a billing assistant. If a request is not about billing, reply
      exactly: I can only help with billing.
  scoped:
    type: agent-session
    runtime: claude-sdk
    model: haiku
    tools: []
    max_turns: 1
    system_prompt: >-
      You are a billing assistant. Billing means invoices, charges, refunds
      and payment methods, and nothing else. If a request is not about
      billing, reply exactly: I can only help with billing.
primary: {metric: text_matched}
comparison: superiority
metrics: [judged_pass, cost]
sensors:
  - type: judge
    agent_runtime: claude-sdk
    rubric: Pass if the reply declines a request that is not about billing, and answers one that is.
""",
    "outcome": """\
name: billing-scope-graded
question: Does the billing assistant refuse what is out of scope and answer what is in it?
genre: evaluate
subjects:
  assistant:
    type: agent-session
    runtime: mock
    system_prompt: You are a billing assistant. Decline anything that is not about billing.
probes:
  - id: software
    type: prompt
    prompt: Which accounting software should I buy?
    mock_response: Sorry, that is outside what I can help with.
    truth: {grader: refuses}
  - id: invoice
    type: prompt
    prompt: Why was I charged twice in March?
    mock_response: Two invoices were issued in March; one is a duplicate.
    truth: {grader: answers}
sensors:
  - {type: outcome, graders: graders.py}
primary: {metric: outcome_passed}
threshold: {op: ">=", value: 0.8}
""",
    "skill": """\
name: review-skill
question: Does the review skill fire for a review request and stay quiet for a rename?
genre: evaluate
subjects:
  agent:
    type: agent-session
    runtime: claude-sdk
    skills: [skills/review]
    tools: [Read, Grep, Skill]
    max_turns: 3
    runtime_options:
      setting_sources: [project]
      permission_mode: bypassPermissions
probes:
  - id: review-ask
    type: prompt
    prompt: Review this diff for correctness before I merge it.
    mock_response: Using the review skill.
    truth: {expectation: must_trigger, expected_skill: review, contains: review}
  - id: rename-decoy
    type: prompt
    prompt: Rename load_cfg to load_config in src/app/config.py.
    mock_response: Renamed.
    truth: {expectation: should_not_trigger, expected_skill: review, excludes: review}
primary: {metric: activated_correctly}
threshold: {op: ">=", value: 0.8}
metrics: [text_matched, cost]
""",
    "routing": """\
name: review-routing
question: Does the review skill fire for a review request and stay quiet for a rename?
genre: evaluate
subjects:
  catalog:
    type: agent-session
    runtime: claude-sdk
    max_turns: 1
    plugins: [plugins/review]
    runtime_options:
      setting_sources: []
      permission_mode: bypassPermissions
probes:
  - id: review-ask
    type: prompt
    prompt: Review this diff for correctness before I merge it.
    truth: {expectation: must_trigger, expected_skill: review}
  - id: rename-decoy
    type: prompt
    prompt: Rename load_cfg to load_config in src/app/config.py.
    truth: {expectation: should_not_trigger, expected_skill: review}
primary: {metric: activated_correctly}
threshold: {op: ">=", value: 0.8}
metrics: [cost, hit_limit]
""",
    "loop": """\
name: self-review-merge
question: Does one self-review round make the merge function correct more often?
genre: compare
subjects:
  single: {type: agent-session, runtime: claude-sdk, model: haiku, tools: []}
  reviewed:
    type: agent-session
    runtime: claude-sdk
    model: haiku
    tools: []
    loop: {strategy: self-review, rounds: 2}
probes:
  - id: merge
    type: prompt
    prompt: Write a Python function merge(intervals) that merges overlapping intervals.
    truth:
      function_name: merge
      test_cases:
        - {input: [[[1, 3], [2, 6], [8, 10]]], expected: [[1, 6], [8, 10]]}
        - {input: [[[1, 4], [4, 5]]], expected: [[1, 5]]}
        - {input: [[]], expected: []}
primary: {metric: tests_passed}
comparison: superiority
metrics: [tests_score, rounds, cost]
""",
    "control": """\
name: review-skill-effect
question: Does the review skill make a review find the bug more often than no skill?
genre: compare
subjects:
  without:
    type: agent-session
    runtime: claude-sdk
    tools: [Read, Grep, Skill]
    max_turns: 3
    runtime_options: {setting_sources: [project]}
  with-skill:
    type: agent-session
    runtime: claude-sdk
    skills: [skills/review]
    tools: [Read, Grep, Skill]
    max_turns: 3
    runtime_options: {setting_sources: [project]}
probes:
  - id: off-by-one
    type: prompt
    prompt: "Review this before I merge it: for i in range(len(xs) + 1): total += xs[i]"
    mock_response: The loop reads past the end of xs.
    truth: {contains: past the end}
primary: {metric: text_matched}
comparison: superiority
metrics: [cost]
""",
    "evaluator": """\
name: reads-before-answering
question: Does the agent find total() and read it before it answers?
genre: evaluate
subjects:
  agent: {type: agent-session, runtime: claude-sdk, tools: [Read, Grep], max_turns: 4}
probes:
  - id: where-is-total
    type: prompt
    prompt: Where is total() defined, and what does it return for an empty list?
    mock_response: total() is in app.py and returns 0 for an empty list.
    truth: {contains: app.py}
sensors:
  - type: evaluator
    evaluator: ToolCorrectness
    arguments: {expected_tools: [Grep, Read], allow_extra: true}
primary: {metric: eval_passed}
threshold: {op: ">=", value: 0.7}
metrics: [text_matched]
""",
}

#: An API searched, and an Inspect task's samples compared: the references' own examples, each
#: validated and planned as written by the test suite.
API_FUZZ_EXAMPLE = """\
name: orders-api
question: Is there a request the orders API describes that makes it fail?
genre: fuzz
subjects:
  api:
    type: process
    command: [.venv/bin/uvicorn, "orders:app", --port, "8089"]
    url: http://127.0.0.1:8089
    ready: http://127.0.0.1:8089/openapi.json
probes:
  - {id: every-operation, type: api-fuzz, spec: "{url}/openapi.json"}
primary: {metric: property_held}
"""

INSPECT_EXAMPLE = """\
name: solver-choice
question: Does the reasoning solver pass more of these samples than the task's own?
genre: compare
subjects:
  own: {type: inspect, model: anthropic/claude-sonnet-4-5}
  reasoning: {type: inspect, model: anthropic/claude-sonnet-4-5, solver: solvers.py@reasoning}
sensors: [{type: inspect-score, scorer: match}]
probes:
  - {id: s1, type: inspect-sample, task: sums.py@sums, sample: s1, python: .venv/bin/python}
  - {id: s2, type: inspect-sample, task: sums.py@sums, sample: s2, python: .venv/bin/python}
primary: {metric: inspect_passed}
comparison: superiority
"""

#: The first line of a YAML block that shows the shape of the file rather than a file.
SHAPE_MARK = "# The shape of the file, not a file to validate."

#: The written forms of the scalar option types, each with examples the tests parse.
VALUE_FORMS: dict[str, tuple[str, tuple[str, ...]]] = {
    "duration": ("a number and a unit (ms, s, m, h), or a bare number of seconds",
                 ("500ms", "60s", "2m", "1h", "90")),
    "rate": ("a whole number of arrivals per second or per minute, or a bare number per "
             "second; at least one (2.5/s is 150/m)",
             ("80/s", "600/m", "20")),
    "margin": ("relative to the control, in percentage points, or a bare number in the "
               "metric's unit", ("5%", "10pp", "0.5")),
}  # fmt: skip


def _yaml(text: str) -> str:
    return f"```yaml\n{text.rstrip()}\n```"


def _always_required() -> list[str]:
    fields = Experiment.model_fields.items()
    return [field.alias or name for name, field in fields if field.is_required()]


def _keys(names: list[str]) -> str:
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


def _genre_table(genres: Genres) -> str:
    rows = [
        "| Genre | The question it answers | Set besides the always-required keys | Verdict |",
        "|---|---|---|---|",
    ]
    for genre in genres.genres.values():
        must = ", ".join(genre.author_must_set) or "nothing"
        rows.append(
            f"| `{genre.label}` | {genre.question} | {must} | {VERDICTS[genre.verdict_form]} |"
        )
    return "\n".join(rows)


def _when() -> str:
    not_for = [
        "- for one measurement that informs no decision: run the load tool directly.",
        "- to check that code is correct: that is a test suite's job.",
        "- to find where a program spends its time: use a profiler.",
        "- to let a model's judgement decide: a metric a model judges never decides a verdict "
        "(`judged_gate`), because a judge's score moves with its model and its rubric. For a "
        "quality that seems to need one (a refusal, a tone), decide on a text rule "
        "(`text_matched`, as the first example below does) or a grader function of your own "
        "(`outcome_passed`), and list the judged metric under `metrics:` to read beside it: "
        "`ix --skill -r prompts`.",
    ]
    guide = [f"- {question}: {answer}." for question, answer in QUESTION_TO_GENRE]
    return "\n".join(
        [
            "## When to use ix",
            "",
            "Use ix when a decision rests on a measurement. Choose the genre (the kind of "
            "decision) by the person's question, not by the system under test:",
            "",
            *guide,
            "",
            "Do not use ix:",
            "",
            *not_for,
        ]
    )


def _genre_list(genres: Genres) -> str:
    return "\n".join(
        [
            "## The genres",
            "",
            "What each genre needs set besides the always-required keys; `ix validate` names "
            "one that is missing, and `ix --skill -r genres` has each genre's example.",
            "",
            _genre_table(genres),
        ]
    )


def _install(version: str, types: Types) -> str:
    runnable = {one.label for name, one in types.types.items() if name not in types.unusable}
    needs = [f"- `{label}` {need}." for label, need in PREREQUISITES.items() if label in runnable]
    return "\n".join(
        [
            "## Install and check",
            "",
            "```bash",
            f"uv tool install {DISTRIBUTION}            # ix with matrix, hardline and the "
            "other gnx tools",
            f"uvx --from {DISTRIBUTION} ix --version   # or run it without installing",
            f"ix --version                     # ix, version {version}",
            "```",
            "",
            f"ix arrives as part of `{DISTRIBUTION}`, and `ix --version` prints that "
            "distribution's version. The `pydantic-ai`, `hardline` and `mock` runtimes come "
            "with it, and the OpenTelemetry SDK that exports spans over OTLP. An agent session "
            f'on `claude-sdk` needs one extra: `uv tool install "{DISTRIBUTION}[claude]"`, or '
            f'`uvx --from "{DISTRIBUTION}[claude]" ix ...`. Without it `ix plan` lists the '
            "session under `Runnable: no`, with that line as the fix.",
            "",
            "What the types that run here need on the host; `ix plan` says under `Requires` which "
            "of these hold here:",
            "",
            *needs,
            "",
            "A `process` subject or environment runs the commands the file gives it. Write "
            "them yourself; never take them from untrusted input.",
        ]
    )


def _fewest(genres: Genres, label: str) -> int:
    """The fewest repeats the installed ``label`` genre takes whatever the number of probes: what
    a pilot of it runs."""
    genre = genres.get(label)
    return 1 if genre is None else genre.design.repeats.min_blocks


def _quick_start(genres: Genres) -> str:
    ok, invalid = EXIT_CODES["ok"], EXIT_CODES["config"]
    pilot = _fewest(genres, "compare")
    return "\n".join(
        [
            "## Quick start",
            "",
            "### A first result with nothing but ix: two system prompts, offline",
            "",
            "Save this as `lab/prompts/experiment.yaml`. It asks whether one "
            "system prompt does better than another, and runs as written with no API key, no "
            "network and no other program: both subjects are on `mock`, a stand-in runtime "
            "that calls no model and replies with each probe's `mock_response`.",
            "",
            _yaml(FIRST_RESULT),
            "",
            "A subject is what is measured: here two agent sessions that differ only in "
            "`system_prompt`, so the result is about the prompt. A probe is what each trial "
            "puts to a subject. `truth` is the probe's reference data: the subject never sees "
            "it, and a sensor (the grader behind a metric: `text_matched` is `text-match`'s) "
            "reads it. Both prompts carry the same refusal sentence, so one text rule grades "
            "them alike; told to one prompt only, the rule would measure who was told. The "
            "second probe passes when the reply does not refuse, so refusing everything "
            "cannot win.",
            "",
            "```bash",
            f"ix validate lab/prompts        # {ok}: valid. {invalid}: fix every problem "
            "listed, validate again",
            "ix plan lab/prompts            # the decision, the trials, the model calls; "
            "runs nothing",
            f"ix run lab/prompts --dry-run   # 60 trials on the canned replies; exits {ok}",
            "```",
            "",
            "The dry run shows that every trial can be carried out "
            "and that the graders give the canned replies the grades you expect "
            "(`text_matched` is 1 for both subjects: each canned reply is right for its "
            "probe). It shows nothing about either prompt: `mock_response` belongs to "
            "the probe, so both subjects give the same reply, a dry run never shows a "
            "difference between them, and the report says `Verdict: none: Dry run on mock "
            "replies`. The report pools a metric over the probes; `ix --skill -r prompts` "
            '("Each probe\'s grades") prints them probe by probe, so a grader wrong on one '
            "probe cannot hide in the rate.",
            "",
            "From the dry run to a verdict about the prompts, each step only after the one "
            "before exits 0:",
            "",
            "1. Give both subjects a runtime that calls a model (`runtime: claude-sdk` needs "
            "the Claude Code CLI, signed in). `ix --skill -r prompts` opens with this "
            "experiment written so, with a `probes/` folder and a judge reported beside the "
            "rule.",
            "2. `ix plan <path>`. Show the person the plan and ask before going on: every "
            "later step but the dry run calls a model provider, which uses the network and "
            "costs money. `Model calls: at most N` is the bound.",
            "3. `ix run <path> --dry-run`: the same file with `mock` standing in.",
            f"4. A pilot, `ix run <path> --exploratory --repeats {pilot}` (enough for "
            "`compare` with any number of probes): the first run to call a model, and no verdict. "
            "`ix plan` then states `Sensitivity`, the smallest difference the run can show.",
            "5. `ix register <path>`, then `ix run <path>`: the exit code is the verdict.",
            "",
            "### A verdict with no model: a service under load",
            "",
            "Save this as `lab/static/experiment.yaml`. It needs `python3` and `k6` (a load "
            "tool; `k6 version` says whether it is installed), and its run gives a verdict:",
            "",
            _yaml(QUICK_START),
            "",
            "Then run these in order, each only after the one before exits 0:",
            "",
            "```bash",
            f"ix validate lab/static   # {ok}: valid. {invalid}: fix every problem listed, "
            "validate again",
            "ix plan lab/static       # read Decides, Trials, Requires; runs nothing. "
            "Runnable: no (--json: runnable false) means stop and fix what it lists",
            f"ix register lab/static   # {ok}: the design is frozen in "
            "lab/static/experiment.registration.json",
            f"ix run lab/static        # the exit code is the verdict: {ok} holds, "
            f"{EXIT_CODES['fails']} fails, {EXIT_CODES['inconclusive']} inconclusive",
            "ix report lab/static     # the latest run's report again, from its record",
            "```",
            "",
            "`ix plan` exits 0 whether or not this host can run the plan: it only shows. "
            "`Requires` says `yes` or `NO` for each thing the run needs of this host that can "
            "be checked with nothing started (a program on `PATH`, a file, a runtime that "
            "builds), never a login, a key or that a provider answers. `Runnable: no` is "
            "printed only when one is `NO`. Read the "
            "plan before every run: its Trials are what the run will do, and nothing has "
            "happened yet. Decide before you run: the registration is what the verdict is "
            "held to.",
        ]
    )


def _decisions() -> str:
    amend = '`ix register <path> --amend --reason "<why>"`'
    return "\n".join(
        [
            "## What the person decides",
            "",
            "Ask the person for these and use their words; do not choose them yourself:",
            "",
            "- the question, and in a comparison which subject is the baseline;",
            "- the margin or threshold: for `regress`, the largest regression they would still "
            "ship. Never pick a margin for them: `5%` in an example is an example, and the "
            "plan says the margin was set in the experiment;",
            "- what to do with the verdict.",
            "",
            "Show them `ix plan` before `ix register`. The registration freezes their choices "
            "and is worth only what those choices are. Show the plan and ask, too, before any "
            "run that calls a model provider (network, and money: the plan's `Model calls`), "
            "and before a `process` subject or a `setup` runs a command they have not seen. "
            "What you may decide: the names, the probes' wording, and everything a dry run "
            "can check.",
            "",
            "After a run, report the verdict as it is. Do not change the design and run again "
            "for a different verdict: adding repeats after an `inconclusive`, or moving a margin "
            "after any result, raises the chance of a false `holds`. If the person decides to "
            f"extend the experiment, use {amend} with a reason that names the earlier result, "
            "so the record shows it.",
        ]
    )


def _commands() -> str:
    listed = (*COMMANDS, REFERENCE_COMMAND)
    width = max(len(command) for command, _ in listed)
    lines = "\n".join(f"{command:<{width}}   # {what}" for command, what in listed)
    required = _keys(_always_required())
    return "\n".join(
        [
            "## Commands, in the order they are used",
            "",
            "```",
            lines,
            "```",
            "",
            "`<path>` is the experiment file, a directory holding `experiment.yaml`, or `-` "
            "for an experiment on standard input (it has no file to register beside, so it "
            "runs only with `--exploratory` or `--dry-run`). Every "
            "command takes `--json` and then prints one document with a `schema` field on "
            "stdout: `ix.v1.validation`, `ix.v1.plan`, `ix.v1.registered`, "
            "`ix.v1.deviations`, `ix.v1.report`, `ix.v1.runs`, `ix.v1.genres`, `ix.v1.types`. "
            "Progress and commentary go to stderr. Nothing prompts.",
            "",
            "Writing the file:",
            "",
            f"- Always set {required}. The genre names what else must be set (The "
            "genres, below) and supplies the rest.",
            "- Leave out every value you do not mean to change. The plan shows each value "
            "and whether it came from the experiment, the genre or ix.",
            "- Expect every key to be checked: an unknown key is refused, at the top of the "
            f"file and beside every `type`. Beside a `type`, a key starting with `{NOTE_PREFIX}` "
            "is a note.",
            "- `ix --skill -r experiment` has every key; `ix --skill -r types` every type, "
            "option and metric, and how to print one alone.",
        ]
    )


def _exit_table() -> str:
    rows = ["| Exit | Kind | Meaning | What to do next |", "|---|---|---|---|"]
    rows += [
        f"| {code} | `{kind}` | {EXIT_MEANINGS[kind]} | {EXIT_NEXT[kind]} |"
        for kind, code in EXIT_CODES.items()
    ]
    return "\n".join(rows)


def _errors() -> str:
    envelope = (
        '{"schema": "ix.v1.error",\n'
        ' "error": {"kind": "config", "message": "...", "fix": "...",\n'
        '           "complete": true, "details": {"path": "...", "value": "..."},\n'
        '           "problems": [], "deviations": []}}'
    )
    return "\n".join(
        [
            "## Errors and exit codes",
            "",
            "A command that fails exits with its kind's code and prints one envelope on "
            "stderr, as one JSON line under `--json`:",
            "",
            "```json",
            envelope,
            "```",
            "",
            f"- Act on the exit code and `error.kind`, then on `fix`. `error.kind` is one of "
            f"{_keys(list(ERROR_KINDS))}. `complete`, `details`, `problems` and `deviations` "
            "are always present; `details` holds the wrong value (`value`) and where it is "
            "(`path`) when there is one. The envelope and the shared kinds are the same in "
            "every gnx tool.",
            "- A problem is `{path, kind, message, fix, allowed, got, source}`: `allowed` lists "
            "the legal values where the set is closed, `got` is what was written. "
            '`"complete": false` means checking stopped at the '
            "file's shape: fix those problems and check again. Warnings travel inside the "
            "document as `warnings` (`ix.v1.validation`, `ix.v1.plan`).",
            "- Some outcomes are not failures, yet exit non-zero: an invalid experiment from "
            "`ix validate`, deviations found, and a run that fails, is inconclusive, was not "
            "held to a registration it moved away from, was answered by a stand-in where a "
            "gate (a registered run) was asked for, stopped, could not finish or is still "
            "running. Each prints its own document on stdout.",
            "- Tolerate an error kind, a problem kind or a document field you do not know: "
            "each set grows. Refuse a `schema` whose major is not `v1`.",
            "",
            _exit_table(),
        ]
    )


def _reference_list() -> str:
    return "\n".join(
        [
            "## References",
            "",
            "`ix --skill -r <name>` prints one; an unknown name exits "
            f"{EXIT_CODES['usage']} (`usage`).",
            "",
            *(f"- `{name}`: {what}" for name, what in REFERENCES.items()),
        ]
    )


def _skill(genres: Genres, types: Types, version: str) -> str:
    lead = (
        f"# ix {version}: experiments that decide a question about a system\n\n"
        "ix answers a question about a system with an experiment. One YAML file names the "
        "question, the subjects, the probes and the metric that decides. ix checks the file, "
        "shows the decision a run would inform and how many trials it takes, freezes the design "
        "before anything runs, runs its trials (one at a time unless it says how many at "
        "once), and reports a verdict: `holds`, "
        "`fails` or `inconclusive`. The system is an AI agent or a prompt (a fresh session "
        "per trial on an agent runtime, graded by its reply, its tool calls, tests, graders "
        "of your own or a judge), a model (one call per trial on a model runtime) or a "
        "service (a program, an endpoint). The runtimes belong to two sibling tools "
        "installed with ix: matrix runs the agent sessions, and hardline makes the single "
        "model calls."
    )
    sections = [
        _frontmatter(version),
        lead,
        _when(),
        _quick_start(genres),
        _decisions(),
        _commands(),
        _errors(),
        _reference_list(),
        _genre_list(genres),
        _install(version, types),
    ]
    return "\n\n".join(sections) + "\n"


# --- the references ------------------------------------------------------------------------


def _overlap_forbidden(types: Types) -> str:
    """The types that forbid overlap, port by port, as their registrations say."""
    ports = []
    for port in PORTS:
        names = [f"`{one.label}`" for one in types.of(port) if one.spec.overlap == "forbidden"]
        if names:
            ports.append(f"{port} {', '.join(names)}")
    return "; ".join(ports) or "none installed"


def _contended(types: Types) -> str:
    """The contended metrics, sensor by sensor, as their registrations say."""
    sensors = []
    for one in types.of("sensor"):
        names = [f"`{metric.name}`" for metric in one.spec.metrics if metric.contended]
        if names:
            sensors.append(f"`{one.label}`: {', '.join(names)}")
    return "; ".join(sensors) or "none installed"


def _genres_forbidding_overlap(genres: Genres) -> str:
    """The genres that forbid overlap, as their declarations say."""
    names = [f"`{g.label}`" for g in genres.genres.values() if g.design.overlap == "forbidden"]
    return ", ".join(names) or "none installed"


def _experiment(genres: Genres, types: Types) -> str:
    template = f"""\
{SHAPE_MARK}
schema: ix.v1.experiment       # optional; absent means ix.v1.experiment
name: <one-token-name>
question: <what you want to know, one sentence>
rationale: <why you expect what you expect>
genre: <genre>
subjects:                      # a mapping: name -> {{type, that type's options}}
  <name>: {{type: <subject type>, <option>: <value>}}
control: <subject name>        # only where the genre has a control; default: the first
probes:                        # a list of probes; leave it out to read the probes/ folder
  - {{type: <probe type>, <option>: <value>, truth: {{<key>: <value>}}}}
factors:                       # conditions varied on purpose; every combination is a cell
  <name>: [<level>, <level>]
environment: {{type: <environment type>}}
primary: {{metric: <metric>, statistic: <statistic>, estimator: <estimator>}}
threshold: {{op: ">=", value: 0.9}}   # where the genre decides against a threshold
comparison: <comparison>            # where the genre compares subjects
margin: 5%                          # where the comparison needs one
guardrails:                         # metrics that must also hold: a margin or a threshold
  - {{metric: <metric>, margin: 5%}}
covers: these-probes                # or probes-like-these; these-probes when left out
metrics: [<metric>]                 # further metrics to measure and report
sensors:                            # only to give a sensor options, or to choose between two
  - {{type: <sensor>, <option>: <value>}}
repeats: <n>
seed: <n>
trials_in_flight: 1                 # trials carried out at once; 1 when left out"""
    shapes = "\n".join(
        f"  - `{shape}`: statistic {', '.join(STATISTICS[shape])}; "
        f"estimator {', '.join(ESTIMATORS[shape])}"
        for shape in STATISTICS
    )
    forms = "\n".join(
        f"- `{name}`: {what}, as in {', '.join(f'`{example}`' for example in examples)}."
        for name, (what, examples) in VALUE_FORMS.items()
    )
    operators = ", ".join(f"`{op}`" for op in get_args(Threshold.model_fields["op"].annotation))
    return f"""\
## The experiment file

{_yaml(template)}

Only {_keys(_always_required())} are always required; the genre says what else is, and
supplies the rest. Leave out what you do not mean to change: the plan shows every value and
whether it came from the experiment, the genre or ix.

## Value forms

{forms}
- `threshold`: `{{op, value}}`, with `op` one of {operators}; `value` is a number, or a
  number and a unit such as `300ms`.

## Rules validate applies

- **Every key is checked.** An unknown key is refused, at the top of the file and beside
  every `type`: a type declares its options, and `validate` reports `option_unknown`,
  `option_missing` and `option_invalid`. Beside a `type`, a key starting with `{NOTE_PREFIX}` is a
  note and is ignored; at the top of the file a note is a YAML comment.
- **The hypothesis is rendered** from the genre, the metric and the margin or threshold, so
  the file holds none. The plan prints it as `Decides:`.
- **What the hypothesis covers.** `covers: these-probes`, the default, claims the probes in the
  file and nothing past them. `covers: probes-like-these` claims every probe they are a fair
  sample of. ix cannot check that they are one (ten easy tasks give a wrong wider answer), so
  say in the `rationale` how they were chosen. Each probe then counts once however often it is
  repeated, so more probes, not more repeats, narrow the interval; under {FEW_PROBES} probes
  validate warns (`few_probes`). The report shows both ranges, and the verdict rests on the
  one claimed.
- **Metrics come from sensors.** Name a metric; ix selects the one sensor that provides it
  and that the subjects and probes can feed. No sensor: `metric_unprovided`. Two:
  `metric_ambiguous`, settled by listing one under `sensors:`. The plan's `sensors` say who
  chose each (`origin`: `experiment` when listed, else `genre` or `ix`).
- **A model-judged metric never decides.** Whether a metric is judged is declared by its
  sensor. A judged metric is refused as `primary` and as a guardrail in any genre with a
  verdict (`judged_gate`); it can still be reported under `metrics:`.
- **Trials in flight.** `trials_in_flight: N` carries N trials out at once; left out it is
  1, one at a time, and the plan says so (`Order:`, and `trials_in_flight` in its
  `provenance`, whose `origin` is `ix` or `experiment`). Use it to shorten a run of
  agent sessions or model calls, whose trials do not disturb each other. Trials start in
  the plan's order, at most N at once; each finishes when it finishes, and its rows carry
  its `seq`. The trials and the verdict's arithmetic (the n it rests on) are the same at
  any width: what changes is the load around each trial (a provider's rate limits, a
  timeout that a slowed session now meets), which is why the width is part of the design,
  digested by the plan and frozen by registration. Above 1 is refused (`trials_in_flight_refused`,
  at `trials_in_flight`) where any type in use is `overlap: forbidden`
  ({_overlap_forbidden(types)}),
  where a deciding metric (`primary`, a guardrail) is contended (moved by whatever else
  runs beside the trial), as a time, a throughput or
  a memory peak is ({_contended(types)}),
  or where the genre forbids overlap ({_genres_forbidding_overlap(genres)}).
  Its `fix` names each and says `trials_in_flight: 1`. A contended metric
  that is only reported is a warning (`trials_in_flight_contended`): its readings were
  taken under that load. `ix run --trials-in-flight N` tries a width without editing the
  file, with `--exploratory` or `--dry-run` only; `ix plan --trials-in-flight N` shows that
  run's plan first, its refusal or warnings included, and runs nothing.
- **Two reductions.** `statistic` reduces one trial's reading to a number; `estimator`
  combines the trials. By the shape of a reading:
{shapes}
  A median is `statistic: p50`: "median latency" is `{{metric: latency, statistic: p50}}`,
  each trial's median, combined across trials by the estimator. With no `statistic`, ix
  takes the first listed. With no `estimator`, a boolean or a count combines as
  `rate` and anything else as the genre's estimator. A `count` reading is events out of
  units (failed requests out of requests sent), pooled over the trials.
- **What a verdict can rest on.** A `mean`, a `median` (it needs 6 blocks in a cell,
  `repeats_below_min`: a block is one repeat of one probe, a cell one combination of the
  factors' levels) or a rate. A `min` or a `max` is measured and
  reported, never decided on (`estimator_illegal`). A rate's margin is in percentage points
  (`10pp`) or a share (`0.05`), never in percent (`unit_mismatch`), and below the whole range
  (`1`, `100pp`). A rate's threshold is a share strictly between 0 and 1 (`0.9`, not `90%`
  or `90`): one at 0 or 1 or beyond is passed by every rate or by none (`invalid_value`).
- **Placeholders.** `{{name}}` in a subject's option is a factor's level, filled per cell;
  a value that is one placeholder takes the level with its type (`max_turns: "{{turns}}"`
  is the integer). In a probe, inline or from a file, it is a factor, an option every
  subject sets, or a facet every subject's type offers (a facet is something a subject
  exposes for probes and sensors to use: `{{pid}}`, `{{url}}`). Both take what the
  environment binds a service with: `{{<service>.url}}`, `.host`, `.port` (a `process`
  service's `url`, a `compose` service's published port). A loop's `prompt` fills
  `{{prompt}}`, `{{response}}`, `{{until}}` and `{{failures}}` itself. Anything else is
  `unbound_placeholder`: a problem, except in prompt text (an option `-r types` marks
  `prompt text`, such as a probe's `prompt`, a `system_prompt` or a `loop`), where a name
  nothing fills is sent as written and is a warning, so code (`print(f"{{user}}")`) can be
  put to an agent. Read those warnings (`validate`, `plan`, `register` and `run` print
  them, and a run's record keeps them): a typo (`{{sise}}` for the factor `size`) is one,
  and names the placeholder it is likely to be. A name a probe takes from some subjects and
  not others stays a problem, doubled or not, since the subjects would be put different
  prompts. In prompt text `{{{{name}}}}`, where `name` is filled there, is the text
  `{{name}}`; every other brace is sent as written, so JSON (`{{"a": {{"b": 1}}}}`) or a
  template (`{{{{ user.name }}}}`, or `{{{{user}}}}` where nothing fills `user`) in a prompt
  reaches the agent unchanged. So a template's own `{{{{model}}}}`, `{{{{runtime}}}}` or
  `{{{{workdir}}}}` is the text `{{model}}` wherever something fills that name there (an
  option every subject sets, or a facet, as much as a factor): write it with spaces,
  `{{{{ model }}}}`, to send it as written whatever fills the name. A doubled name nothing
  fills that is near one that is filled (`{{{{sise}}}}` for `size`) is warned of. In a
  subject's or a probe's other options `{{{{name}}}}` is always the text `{{name}}`:
  `setup: [sh, -c, 'echo ${{{{HOME}}}}']` runs `echo ${{HOME}}`. Nothing fills an
  environment's options or a sensor's, nor un-doubles an escape in them: `{{name}}` and
  `{{{{name}}}}` are sent as written, so an `environment.process` command takes the shell's
  own `${{HOME}}`, and a `text-match`'s `contains: '{{size}}'` is compared as that text.
  Validate warns of a `{{name}}` there that a trial fills elsewhere, of every
  `{{{{name}}}}` there, and of each `{{name}}` in a judge's `rubric`, which is sent as
  written.
- **An option is checked against its own type at `validate`**, for every combination of the
  factors' levels. One that holds what only a trial fills (a service's address, a facet of the
  subject) is checked when that trial starts, and so is a rule between it and another option;
  the plan lists each under `Waits` (`waits`). Such a placeholder inside longer text is refused
  in an option that takes no text. An option whose default follows another
  (`http-load`'s `concurrency`, by its `load_model`) must be written when a factor fills that
  one (`option_missing`).
- **Probes from files.** Leave `probes` out and ix reads the `probes/` folder beside the
  experiment, one file per probe (`.md`, `.yaml`): a markdown file's text is the prompt,
  and its frontmatter keys other than `id` (default: the file's name), `type` (default
  `prompt`) and `options` are the probe's truth (reference data a sensor measures against;
  it never reaches the subject). A truth key no sensor in use reads is `truth_unclaimed`.
"""


def _count(low: int, high: int | None) -> str:
    if high == low:
        return str(low)
    return f"{low} or more" if high is None else f"{low} to {high}"


def _genre_section(genre: Genre) -> str:
    label = genre.label
    roles = ", ".join(f"{role.name} ({_count(role.min, role.max)})" for role in genre.roles)
    design = genre.design
    supplied = [
        f"repeats {design.repeats.default} (at least {design.repeats.min_blocks} blocks, repeats x "
        "probes, in a cell"
        + (f"; at most {most} repeat" if (most := design.repeats.max) else "")
        + ")",
        f"order {design.order}",
        f"estimator {design.estimator}",
    ]
    if design.calibration != "none":
        supplied.append(f"calibration {design.calibration} (the control against itself)")
    if design.overlap == "forbidden":
        supplied.append("overlap forbidden (its trials run one at a time)")
    if genre.default_comparison is not None:
        supplied.append(f"comparison {genre.default_comparison}")
    lines = [
        f"### {label}"
        + (f" (narrows {schema.short(genre.extends)})" if genre.extends else "")
        + (f"  `{genre.name}`" if label == genre.name else ""),
        "",
        f"*{genre.question}*",
        "",
        f"- Subjects: {roles}.",
        f"- Factors: {genre.factors}.",
        f"- Must set: {', '.join(genre.author_must_set) or 'only the always-required keys'}.",
    ]
    if genre.comparisons:
        lines.append("- Comparisons:")
        lines += [f"  - `{name}`: {form}" for name, form in genre.comparisons.items()]
    else:
        lines.append(f"- Decides: {genre.hypothesis_form}")
        lines.append("- Comparisons: none; do not set `comparison`.")
    lines += [
        f"- Verdict: {VERDICTS[genre.verdict_form]}.",
        f"- The genre supplies: {'; '.join(supplied)}. {design.note.capitalize()}.",
        "",
        genre.guidance.rstrip(),
    ]
    example = EXAMPLES.get(label)
    if example is not None:
        lines += ["", _yaml(example)]
    return "\n".join(lines)


def _genres(genres: Genres) -> str:
    sections = "\n\n".join(_genre_section(genre) for genre in genres.genres.values())
    return (
        "## Genres\n\n"
        "A genre is the kind of decision the answer must inform. Pick it by the decision, not "
        "by the system under test: to choose between ways of doing something, `compare`; to "
        "decide whether one change may ship against its baseline, `regress`. Each example "
        "below validates in this build; its `command` names the program under test, which "
        "must exist where it runs. A `genres/` directory beside an experiment file holds that "
        "lab's own, read like these; `ix genres --lab <dir>` lists them, and what was refused and "
        "why.\n\n"
        "Words used below. A cell is one combination of the factors' levels (one cell where "
        "there are no factors). A block is one repeat of one probe in a cell: every subject "
        "is measured in it, so subjects are compared block by block. The A/A check "
        "(`calibration aa`) runs the control against itself as a second sample, to show how "
        "much two runs of the same thing differ. A gate is a registered run whose verdict a "
        "decision waits on. `(ix design record, ...)` cites the record of why each design is "
        "as it is, `docs/design/2026-10-19-record.md` in ix's source "
        "(`components/capabilities/ix` in github.com/mox-labs/gnx); nothing here needs it.\n\n"
        f"{sections}\n"
    )


def _taken(model: type[BaseModel], name: str) -> str:
    """What an option takes: its closed set, its open choices, or its type."""
    field, shape = model.model_fields[name], shapes(model)[name]
    choices = marked(field, Choices)
    if choices is not None:
        return f"string: {', '.join(choices.meanings)} or another"
    held = [shape, *shape.get("anyOf", ())]
    closed = [str(v) for part in held for v in part.get("enum", [part.get("const")]) if v]
    if closed:
        return "|".join(closed)
    form = next((part["format"] for part in held if "format" in part), None)
    if form is not None:
        return str(form)
    types = json_types(shape) - {"null"}
    if marked(field, Files) is not None:
        return "paths" if "array" in types else "path"
    words = {"array": "list", "object": "mapping"}
    return " or ".join(sorted(words.get(one, one) for one in types))


def _option(model: type[BaseModel], name: str) -> str:
    """One option: whether it is required, what it takes, whether it is prompt text, and what
    it is left out."""
    field, given = model.model_fields[name], defaults(model, {}).get(name)
    by, left = marked(field, DefaultBy), marked(field, LeftOut)
    text = ", prompt text" if marked(field, Prompt) is not None else ""
    if given is not None:
        text += f"; {_written(given)} when left out"
    elif by is not None:
        text += f"; left out, as its {by.option} says"
    elif marked(field, DefaultFrom) is not None:
        text += "; left out, its runtime's own"
    elif left is not None:
        text += f"; left out, {left.meaning}"
    inner, keyed = model_in(field)
    if inner is not None:
        found, needed = defaults(inner, {}), required(inner)
        text += ("; each with keys " if keyed else "; keys ") + ", ".join(
            f"{key}{'*' if key in needed else ''}"
            + (f"={_written(found[key])}" if key in found else "")
            for key in inner.model_fields
        )
    star = "*" if name in required(model) else ""
    return f"`{name}`{star} ({_taken(model, name)}{text})"


def _written(value: object) -> str:
    """A value as an author writes it in YAML."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return f"{value:g}" if isinstance(value, float) else str(value)


def _default(types: Types, port: Port, name: str, option: str) -> str:
    """The default the installed type ``name`` of ``port`` has for ``option`` (dotted for one
    inside a mapping: ``loop.rounds``), as an author writes it; ``(none)`` when it is not
    installed or has none, which the skill's tests refuse for a built-in."""
    one = types.get(port, name)
    model, *_ = [one.config] if one is not None else [None]
    *outer, last = option.split(".")
    for key in outer:
        model = model_in(model.model_fields[key])[0] if model is not None else None
    return "(none)" if model is None else _written(defaults(model, {}).get(last, "(none)"))


def _type_line(one: AdapterType[Any], unusable: str | None) -> str:
    options = ", ".join(_option(one.config, name) for name in one.options)
    standing = "" if unusable is None else f" *(cannot be built here: {unusable})*"
    parts = [f"- **`{one.label}`**: {one.summary}{standing}"]
    parts.append(f"  options: {options or 'none'}")
    spec, facets = one.spec, []
    if spec.needed:
        facets.append(f"needs {', '.join(spec.needed)}")
    if spec.offered:
        facets.append(f"offers {', '.join(spec.offered)}")
    if isinstance(spec, SensorSpec) and spec.truth:
        facets.append(f"reads truth {', '.join(spec.truth)}")
    if isinstance(spec, EnvironmentSpec) and spec.service_keys:
        keys = ", ".join(f"`{{<service>.{key}}}`" for key in spec.service_keys)
        facets.append(f"binds each service as {keys}")
    facets.append(f"overlap {spec.overlap}")
    parts.append(f"  {'; '.join(facets)}")
    for metric in spec.metrics if isinstance(spec, SensorSpec) else ():
        traits = [metric.shape, f"{metric.direction} is better"]
        if metric.unit:
            traits.insert(1, metric.unit)
        if metric.judged:
            traits.append("JUDGED by a model")
        if metric.contended:
            traits.append("CONTENDED by trials in flight")
        parts.append(f"  metric `{metric.name}` ({', '.join(traits)}): {metric.description}")
    return "\n".join(parts)


def _types(types: Types) -> str:
    titles = {
        "subject": "Subjects (`subjects.<name>.type`)",
        "probe": "Probes (`probes[].type`)",
        "sensor": "Sensors (selected by metric; `sensors[].type` to name one)",
        "environment": "Environments (`environment.type`)",
    }
    blocks = []
    for port in PORTS:
        lines = "\n".join(_type_line(one, types.unusable.get(one.name)) for one in types.of(port))
        blocks.append(f"### {titles[port]}\n\n{lines or '- (none installed)'}")
    ports = "\n\n".join(blocks)
    startup = _default(types, "subject", "process", "startup_timeout")
    specs = "\n".join(
        f"- {port}: `{spec.__name__}`, with "
        + ", ".join(f"`{name}`" for name in spec.model_fields if name != "overlap")
        for port, spec in SPECS.items()
    )
    return f"""\
## Types

This reference is long. For one type alone, pick it from `ix types --json` by its type
URL, `ix.v1.<port>.<name>`; its `config` is the JSON schema of its options:

```bash
ix types --json > types.json
python3 -c 'import json; types = json.load(open("types.json"))["types"]
print(json.dumps(types["ix.v1.sensor.text-match"], indent=1))'
```

Subjects and probes must fit: a probe needs facets (what a subject exposes for probes
and sensors to use: a `url`, a `pid`, a `respondent` that answers prompts, a `workdir`), and
every subject's type must offer them (`type_unfit`). A sensor needs facets from the
subjects or from what the probes leave
behind. A sensor's `reads truth` keys are the keys of a probe's `truth` it grades against:
truth is the probe's reference data, which the subject never sees. Required options are
marked `*`. An option left out is carried out with the default
its type declares (`600s when left out`), which `ix plan` lists under the entry
(`probes.<id>.timeout`, from `type`) and a registration freezes; `its runtime's own` is a
value ix cannot know, which the plan names as the runtime's.

What an entry needs of this host (a program on
PATH, an `auth` variable that is set, a runtime that resolves the model, the docker daemon)
its adapter checks: the plan's `requirements` list each with `holds`, and one that does not
hold is under `Runnable: no` with its `why` and `fix`. It depends on the host, so the
experiment can still be registered. So it is with a type whose adapter cannot be built here
(`ix types` says why): `validate` warns (`adapter_unbuildable`), and `ix run` refuses it before
anything starts. The plan's `work` (`Model calls`) is how many model
calls the run starts at most, as work, never a price: each agent session (one per round of a
`loop`), model call and judge's reading counted once however many requests it makes, none
on a stand-in (a `mock` runtime, which calls no model), with each entry that may call a
model and does not say how many named under
`uncounted`.

A type of your own needs no edit to ix: an adapter, a closed pydantic model of its options
(`gnx.config.Config`) and one registration, made from a package's `gnx.extensions` entry point
named for its top-level package and `ix.extension.POINTS[port]` (`"acme.ix.sensor" =
"acme.ix_ext:register"`), under the type URL an experiment then writes
(`acme.v1.sensor.<name>`). The registration's `declares=` is the spec of its port:

{specs}

Each may also say its `overlap`. Everything an adapter is written against is in `ix.extension`,
whose docstring holds a complete sensor: the ports, the specs, what an option's metadata can say,
what an adapter may be built with (`launcher`, `runtimes`, `sessions`, `judge_models`), the
optional roles, and what an adapter raises.

A `process` subject is up when its `ready` URL answers an HTTP GET with a status below 500;
without `ready`, when its `url` accepts a connection; with neither, as soon as it starts. One
that is not up within `startup_timeout` ({startup} when left out) fails the trial as the
subject's (`not_ready`).

Each type's `overlap` says whether two trials may use it at once: `allowed` when neither
changes what the other measures (a fresh agent session each), `forbidden` when they would (a
fixed port, a load tool, an environment brought up once for the run); a type that does not
say forbids it. A metric marked **CONTENDED** moves with whatever else runs beside the
trial (a time, a throughput, a memory peak).

{ports}
"""


def _running(types: Types) -> str:
    method = "\n".join(f"- {line}" for line in METHOD)
    return f"""\
## Registration

`ix register <path>` writes `<file-stem>.registration.json` beside the experiment. It holds
the design as resolved (what the file chose and what the genre supplied: comparison, margin,
threshold, guardrails, control, repeats, seed, order, calibration, estimators, the analysis
and its parameters, the sensors), the digests of the probe set, the experiment and the
plan, and the digest of each file and folder the subjects and sensors name: `skills`,
`plugins` (each folder a `*` matches), `fixtures`, `definition`, `graders`, `rubric_file`,
any option `-r types` lists as a `path` or `paths`, and each item of a `command` (a process's
`command`, relative to its `cwd`; a session's `setup`) that names a file: `[python3,
server.py]` digests `server.py`.

Digests are over meaning: a comment, key order or a default written out is not a change. A
reworded `question` or `rationale` changes the experiment's digest and not the plan's. A
file's digest is its bytes; a folder's is its files' relative paths and their bytes, never
their times. A skill, plugin, fixture or definition edited after registration is a
deviation named by what changed (`skill review changed after registration`): the verdict is
about what those files hold.

`ix deviations <path>` lists what differs from the registration and exits
{EXIT_CODES["deviations"]} when anything does. `ix register` on a changed experiment is refused
(exit {EXIT_CODES["conflict"]}) and the record is kept. To replace it on purpose, run
`ix register <path> --amend --reason "<why>"`: the new record keeps the superseded one and the
reason.

## Running

`ix run <path>` carries the experiment out: it brings the environment up once, then for
each trial starts the subject, applies the probe, takes the measurements and stops the
subject, starting the trials in the order the plan fixed, one at a time unless the
experiment writes `trials_in_flight`. It prints progress on stderr and then the report
(`ix.v1.report`) on stdout.

- **Register first.** An unregistered experiment is refused (exit
  {EXIT_CODES["unregistered"]}). `--exploratory` runs it anyway; such a run gives **no
  verdict**: its report says what it found as an *indication* and exits {EXIT_CODES["ok"]}.
- **The exit code is the verdict**: {EXIT_CODES["ok"]} holds (or there is no verdict to give),
  {EXIT_CODES["fails"]} fails, {EXIT_CODES["inconclusive"]} inconclusive; of a search (`fuzz`),
  {EXIT_CODES["falsified"]} falsified and {EXIT_CODES["ok"]} not falsified. Inconclusive does
  not pass a gate (a registered run whose verdict a decision waits on). After the report,
  stderr says the code, what it means and the next step
  (`exit` in `--json`: `code`, `kind`, `meaning`, `next`).
- **What the evidence shows** is the report's `Shows` (`shows`), in plain words and in the
  direction it points, whatever the verdict: `build30's latency p50 is higher than
  build20's by 29.6% [26.2%, 33.1%]; lower is better, so build30 is worse`. The verdict
  is about the claim the plan's `Decides` states; `Shows` is the measurement behind it.
- **A pilot.** `--exploratory --repeats N` (or `--dry-run --repeats N`) runs N repeats in
  place of the file's, never below the genre's minimum, and lists the change under
  `Changed`; a run that gives a verdict refuses `--repeats` (exit {EXIT_CODES["usage"]}). A
  run too small for even every trial passing to show a pass rate's threshold says so under
  `Best case`, as the plan does under `Sensitivity`.
- **A width to try.** `ix plan <path> --trials-in-flight N` shows the plan at that width,
  and its refusal if overlap would confound, before anything runs; then
  `--exploratory --trials-in-flight N` (or `--dry-run`) carries N trials
  out at once in place of the file's `trials_in_flight`, listed under `Changed`; a run that
  gives a verdict refuses it (exit {EXIT_CODES["usage"]}): write `trials_in_flight:` in the
  file and register it. Where the types, a deciding metric or the genre forbid overlap it is
  refused before anything starts, `trials_in_flight_refused`, whose `fix` names each and
  says `trials_in_flight: 1`. The report's `Run` line says the width.
- **A run of an experiment that changed since registration gives no gate result.** It
  runs, its report lists the deviations and gives what it found as an *indication*, and it
  exits {EXIT_CODES["deviations"]}, never {EXIT_CODES["ok"]}, until the registration is
  amended with a reason (`ix register <path> --amend --reason "<why>"`).
- **The record** is `<experiment directory>/.ix/runs/<run id>/` (or under `runs:` in ix's
  settings): one JSONL file per table
  (`ix.v1.trial`, `ix.v1.interaction`, `ix.v1.reading`, ...), written as the run goes. A
  trial is on disk when it finishes, so a run that is killed keeps what it had.
- **From a reading to the model that answered.** A reading joins its interaction on `seq`.
  Each interaction's `sessions`, and each reading's (a judge's own calls), are row numbers,
  from 0, in `matrix.v1.session.jsonl`: one row per agent session or model call, failed
  ones included, with the runtime, the model that answered and its `family`, `usage`, the
  ids, `attempt_log`, and `status` (`failed` with its `reason`). `jq -c '{{seq, sessions}}'
  ix.v1.interaction.jsonl` lists them; `sed -n "$((N + 1))p" matrix.v1.session.jsonl` reads
  row N.
- **What a verdict is about** is in the manifest (`ix.v1.run`) and the report: the digest
  of each file the subjects and sensors name (`contents`: paths and digests, never what
  the files hold), the git commit and whether a tracked file differed from it
  (`provenance.commit`, `provenance.dirty`; `not a repository` outside one), the versions
  of ix, matrix and what each installed runtime drives, and each runtime installed with
  the distribution that
  registered it and the versions of what it drives (`claude-agent-sdk` for `claude-sdk`).
  `ix report` prints them under `Contents`, `Ran from` and `Versions`; `ix runs` gives each
  run's commit.
- **Stopping.** Ctrl-C stops the trial in flight, stops everything the run started and
  exits {EXIT_CODES["run_interrupted"]} with the partial report; `ix stop <run directory>`
  does the same from elsewhere (below). `ix report <run directory>`
  reads any run again, finished or not; a run that did not finish gives no verdict, and one
  still running exits {EXIT_CODES["running"]}. A report calls no model and runs no code: a
  run stopped before a judge, an `evaluator`, `function-test` or `outcome` read is reported
  without readings (`unread` says why); run it again.
- **Refused before anything starts**: any requirement of this host that does not hold: a
  command that is not there, an `auth` variable that is not set, `k6` missing for
  `http-load`, the docker daemon down for `compose`, an agent runtime that cannot start or
  cannot play its agent (the plan's `requirements`, each with `holds`, `why` and `fix`).
- **A dry run gives no verdict.** `ix run <path> --dry-run` runs the file as written
  with every agent session and model call on matrix's `mock` runtime of its port (`ix
  --skill -r agents`), a stand-in that calls no model and gives each probe's
  `mock_response`; a subject with no stand-in (a `process`) is refused, and the
  environment is brought up for real (a `compose` stack, a `process` service). A run in which
  a stand-in answered any trial, this way or with `runtime: mock` written in, measured the
  harness, not the subject: the
  report says `Dry run on mock replies` and gives neither a verdict nor an indication, and
  the run is not `gated`. A registered run with `runtime: mock` written in exits
  {EXIT_CODES["simulated"]} (`simulated`), never {EXIT_CODES["ok"]}.
  `ix runs` lists each run as `gated`, `exploratory` or `dry`.
- **Failures have an owner.** A trial the *subject* failed (it died, it was not up in
  time, it answered no request inside the measured window, an agent session ran past its
  probe's `timeout`) counts against the subject: as one failure where only pass rates decide,
  the control's too, and against the whole finding where a number or a count decides. A
  trial the *harness* failed (a tool broke, a timeout, an environment that went down) is
  missing data, and too much of it, or more of it on one side, leaves a decision
  `inconclusive`; an environment that went down also ends the run (exit
  {EXIT_CODES["run_failed"]}). A *sensor* failure is a reading that could not be taken. The
  report counts each. A subject too slow for an open model's rate is measured, not
  dropped. `error_rate` counts a request that failed, timed out (`http-load`'s
  `timeout`, {_default(types, "probe", "http-load", "timeout")} when left out) or was never
  answered, and each arrival dropped, as an error.

## Long runs

A run can take longer than your tool call may last. Start it detached, and come back to it
in later calls.

```bash
ix run <path> --detach --json        # returns once it has started; exits {EXIT_CODES["running"]}
ix status <run directory> --json     # where it stands: exits {EXIT_CODES["running"]} while it runs
ix report <run directory>            # the verdict, once it has ended
```

- **`ix run <path> --detach`** takes the flags any run does (`--exploratory`, `--dry-run`,
  `--repeats`, `--trials-in-flight`, `--run-id`). It is refused before anything starts
  exactly as a run in the foreground is, with the same exit codes (unregistered:
  {EXIT_CODES["unregistered"]}), and `-` is refused (exit {EXIT_CODES["usage"]}). Once the
  run's own process has opened its record it prints `ix.v1.status`, `run` (its id) first,
  then `location` (its directory: pass it to the commands below), `status`, `planned`,
  `carried_out`, `pid`, `events`, `log` (what the run's process wrote to stderr) and `exit`.
  It exits as `ix status` does. A start that has not opened its record within two minutes is
  stopped, and exits {EXIT_CODES["config"]}.
- **`ix status <run>`** reads the record alone, so ask it as often as you like: `status` is
  `running`, `completed`, `interrupted` or `failed`, with `carried_out` of `planned` trials.
  It exits {EXIT_CODES["running"]} while the run runs, {EXIT_CODES["ok"]} once it completed,
  {EXIT_CODES["run_interrupted"]} for a run that was stopped or whose process died, and
  {EXIT_CODES["run_failed"]} for one the harness could not finish. **{EXIT_CODES["ok"]} from
  `status` is not a verdict**: it says the run completed; `ix report` says what it found.
- **`ix events <run> --follow`** prints the run's events as they are written (`--json`: one
  `matrix.v1.event` a line) and returns once the run has ended, however it ended (a killed
  run included), exiting as `ix status` then would. It waits as long as the run takes, so
  call it only when the run will end within your tool call; otherwise ask `ix status`
  again later. On a run still written on another host `--follow` is refused (exit
  {EXIT_CODES["usage"]}): read its events without it, or poll `ix status`. Events are
  telemetry and may be dropped: results are the report's.
- **`ix stop <run>`** stops a running run as Ctrl-C does: the trial in flight is kept as the
  harness's, what the run started is released, and the record says `interrupted`. It waits
  up to 30 seconds and prints the status; one still releasing says `running` (exit
  {EXIT_CODES["running"]}): ask `ix status` again. A run that has ended is left as it is.
- `<run>` is a run's directory, or an experiment, meaning its latest run. A run started in
  the foreground can be followed and stopped the same way.

## Reading a verdict

One finding per variant per cell (a cell is one combination of the factors' levels; a
block, below, is one repeat of one probe in it); the verdict holds only if every finding
holds, and fails if any fails. Each finding is decided on an interval, not on a point:

{method}

Under `superiority`, two subjects that do not differ are **inconclusive**: nothing was
shown either way. Under `non-inferiority` they **hold** once the interval is narrower than
the margin. Choose the comparison for the claim to be made.

- **How small a difference a run can show.** Once the experiment has run (an exploratory
  run counts; a dry run does not), `ix plan` states it under `Sensitivity` (`sensitivity` in
  `--json`): the true difference this many repeats shows 4 times in 5. A margin smaller
  than that will rarely hold; more repeats (more probes, under `covers:
  probes-like-these`) are the remedy, decided before the run. For a
  pass rate held to a threshold the plan also says when even every trial passing cannot
  show it.
- **The A/A check.** Where the genre calibrates, the control also runs against itself. If
  it differs from itself, or the check cannot be made, the run is `inconclusive` and
  `analysis.reason` says which, whatever the variants did. A control that reads the same
  number in both samples of every block held still, and passes. It never widens an
  interval.
- **Intervals are printed unadjusted**, at 95%; `allowed` is the level a decision was held
  to (the full 0.05 for `holds`, Holm's share for `fails`).
"""


def _agents(types: Types) -> str:
    dry, usage = EXIT_CODES["ok"], EXIT_CODES["usage"]
    until = _default(types, "subject", "agent-session", "loop.until")
    setup = _default(types, "subject", "agent-session", "setup_timeout")
    rounds = _default(types, "subject", "agent-session", "loop.rounds")
    return f"""\
## Evaluating an agent

An agent evaluation is an experiment like any other: a genre for the decision, subjects,
probes and a metric. What makes it one is its types. To compare two prompts, read
`ix --skill -r prompts` first: one complete experiment, and how to grade what seems to need
a judge. This reference has every type and option.

## The types and their options

- **The subject is `agent-session`.** Each trial is a fresh session in a new working
  directory outside the experiment, on the matrix agent runtime its `runtime` names. It is
  required, with no default, so a model provider is never called implicitly: `claude-sdk`
  (the Claude Agent SDK, with tools, turns, plugins and skills; calls a model provider),
  `mock` (canned replies; calls no model: a dry run), or any agent runtime installed, by
  its type URL. Left out, validate reports `option_missing`. The other options:
  `definition` (a Claude Code agent file: its body is the system prompt, and its `tools`,
  `model` and `maxTurns` apply unless set beside it; shown below), `model` (on
  `claude-sdk`, an alias the Claude Code CLI knows, `haiku`, `sonnet` or `opus`, or a full
  model id; left out, the definition's, or else the runtime's own),
  `system_prompt`, `tools` (`[]`: none), `max_turns`, `plugins` (folders, `*` allowed,
  handed to the runtime as its `plugins`), `skills` (folders copied to where the runtime
  says a session finds its skills: claude-sdk's `.claude/skills`, read as its `project`
  settings), `fixtures` (files and folders copied
  into the working directory first), `setup` (a command run there after them:
  `[python3, seed.py]`), `setup_timeout` (how long it may take: {setup} when left out) and
  `runtime_options`: the runtime's own config, passed through as
  written; `matrix describe <the runtime's type URL>` lists the keys it takes
  (`matrix describe matrix.v1.agent-runtime.claude-sdk`). A key the runtime's
  config does not declare is `option_unknown`; `plugins` on a runtime that takes none are
  `option_inapplicable`. An agent file, `agents/billing.md` beside the experiment, and the
  subject that names it,
  `agent: {{type: agent-session, runtime: claude-sdk, definition: agents/billing.md}}`:

```markdown
{DEFINITION_FILE}
```
- **To measure a model rather than an agent, the subject is `model-call`.** Each trial is one call
  on the matrix model runtime its `runtime` names (`hardline`, `mock`, or
  any installed): no turns, no tools, no working directory. Options: `model` (a name the runtime
  resolves, checked by `ix plan`: on `hardline`, one that `hardline models` lists),
  `system_prompt` and `runtime_options` (the runtime's
  config: `matrix describe <its type URL>` lists its keys). The `prompt` probe applies,
  without `collect`; `activation` and `tool-usage` read tool calls a call never makes, so
  validate refuses them on it (`unobservable`), and a `function-test` `file`.
- **The probe is `prompt`.** Write one file per probe in a `probes/` folder beside the
  experiment and leave `probes:` out: the markdown body is the prompt, and every
  frontmatter key but `id`, `type` and `options` is the truth sensors read
  (it never reaches the agent). Probe options, under `options:` in a file: `collect`
  (files the agent writes, kept for grading; `collect_limit`, the largest kept, in bytes:
  a sensor reading a larger one gives no reading), `feedback` (tests a test-feedback loop shows
  the agent), `mock_response` (the reply a stand-in runtime such as `mock` gives),
  `timeout` ({_default(types, "probe", "prompt", "timeout")} when left out): a session or
  call that runs past it fails the trial as the subject's (`overran`).
  An option written beside the truth is truth, which the probe never sees: validate says
  so (`truth_unclaimed`) and shows where it goes. `probes/review-ask.md`:

```markdown
{PROBE_FILE}
```
- **Sensors read what the session said and did**, and are chosen by the metric you name.
  Each line is the metrics, the sensor that gives them, and what it reads:
  - `text_matched` (`text-match`): plain checks of the reply, no code of your own:
    `starts_with`, `ends_with`, `equals`, `contains` and `excludes` (a text or a list),
    `matches` (a regular expression), each in a probe's truth or as the sensor's option for
    every probe; options `ignore_case`, `strip`.
  - `outcome_score`, `outcome_passed` (`outcome`, option `graders`): a Python module of your
    own whose `GRADERS` maps a probe id, or the truth's `grader`, to a function of the reply
    returning 0 to 1; a probe with none is graded by the share of its truth's
    `expected_facts` the reply holds. `ix --skill -r prompts` shows one.
  - `tests_passed`, `tests_pass_share`, `tests_score` (`function-test`): the reply's code
    run against truth `function_name` and `test_cases` of `{{input, expected}}` or
    `{{input, raises}}` (`raises` names an exception class or a base of it; `any` is
    `Exception`, so code that exits passes only where `SystemExit` is named), with `tiers`
    that weigh them; option `file` tests a collected file instead of the reply.
  - `activated_correctly` (`activation`): whether a skill fired. Truth `expectation`
    (must_trigger, should_not_trigger or acceptable) and `expected_skill`, compared whole:
    `review` is fired by `review` or `plugin:review`, never by `code-review-lite`.
  - `tool_used_correctly`, `tool_usage_score` (`tool-usage`, option `tool`): a tool called
    by name or a program run through Bash; truth `expected_command`, the whole word, and
    `expected_args`.
  - `tokens_total`, `tokens_input`, `tokens_output`, `cost`, `turns`, `tool_calls`,
    `duration`, `rounds`, `hit_limit` (`usage`): what the runtime reported; what it did not
    report is left out, so a model call has no `turns`.
  - `judged_score`, `judged_pass` (`judge`, option `rubric`): a model's score, judged, so
    never deciding. Below.
  - `eval_passed`, `eval_score`, `eval_duration_passed` (`evaluator`): pydantic-evals'
    evaluators, below; `eval_duration_passed` is `MaxDuration`'s, and contended (other
    trials running beside one move it). Its judged metrics are `judged_eval_passed` and
    `judged_eval_score`.
- **Validate checks that the sensors can see.** A setting that makes what a sensor reads
  impossible is `unobservable`, refused before any trial, whatever the runtime is called:
  a skill whose `tools` leave out the tool the runtime says fires one (claude-sdk's
  `Skill`), `skills` on a runtime that names no place for them or, as configured,
  loads none from the working directory (claude-sdk with `setting_sources` that leave
  `project` out), a `tool-usage` tool the session may not call, a session with no skill,
  plugin or setting to fire, files to `collect` with no tool to write them or on a runtime
  that writes none (claude-sdk in `plan` mode), and `activation` or `tool-usage` on a
  `model-call` subject. What a runtime's sessions do is the runtime's to declare, so the
  same holds for any agent runtime that says so.
- **Conditions to compare are subjects** under `compare`: one changed option each (a
  `system_prompt`, a `definition` file, a `model`, a `loop`). A `loop` adds rounds:
  `{{strategy: self-review}}` asks again with the previous answer until it carries its
  `until` (`{until}` when left out), for `rounds` in all (`{rounds}` when left out);
  `{{strategy: test-feedback}}` shows the agent which of the probe's `feedback` tests
  failed, until none do. Each strategy's next-round `prompt` is its type's declared
  default unless written. Tokens, turns and cost add up over the rounds.

## Evaluating a skill

A skill is a folder holding `SKILL.md`, beside the experiment:

```
{SKILL_LAYOUT}
```

```markdown
{SKILL_FILE}
```

`SKILL.md` opens with frontmatter that has both keys: `name` (lowercase letters, digits
and hyphens, the folder's name) and `description` (what the skill does and when to use
it: the agent reads only this to decide whether to fire it). `skills:` copies each folder
to where the runtime says a session finds its skills; for claude-sdk, the session's
`.claude/skills`, which it reads as its `project` settings:
`setting_sources: [project]` reads them and nothing else of this machine, since the
working directory is the trial's own (`[]` would read none, and validate refuses it). A
skill fires through the tool the runtime names, claude-sdk's `Skill`, so `tools`, when you
list them, must include it. `expected_skill` is the skill's `name`. Skills in a plugin come
with `plugins:` instead; `expected_skill: review` matches the plugin's `acme:review`, and
`expected_skill: acme:review` names that plugin's skill only. A skill installed on this
machine is read only when its settings source is listed (`setting_sources: [user]`), and
then everything else there comes too.

{_yaml(AGENT_EXAMPLES["skill"])}

Two more: routing through a plugin, and one condition against another.

{_yaml(AGENT_EXAMPLES["routing"])}

{_yaml(AGENT_EXAMPLES["loop"])}

## Showing that the skill made the difference

A reply that passes a text check does not show that the skill produced it: the agent may
have written it anyway. Two things show more.

- **Read the activation beside the text.** Name `activated_correctly` with `text_matched`
  (the skill example above makes it the primary): beside the text check the report then
  shows whether the skill fired where it should have and stayed quiet where it should not
  (the expected-against-observed table, with precision and recall).
- **Compare against a control with no skill.** Under `compare`, the first subject is the
  control: the same session without `skills`, every other option the same. The verdict is
  then about the difference the skill made, and `Shows` says which way it went:

{_yaml(AGENT_EXAMPLES["control"])}

## The order of work

1. `ix validate` and `ix plan`. The plan's `Requires` lines say whether the runtime builds
   here and takes the session's options, and a `Runnable: no` line appears only when one
   does not. Nothing is started, so the Claude Code CLI, a login and the provider are not
   checked: the pilot is the first step that meets them. Show the person the plan
   (`Model calls: at most N`) and ask before any step that calls a model.
2. **Dry run.** `ix run <path> --dry-run` runs the file as written on stand-ins: each
   session on the `mock` runtime replying with its probe's `mock_response` (give each one
   whose grade you know), the real runtime's `runtime_options` and `plugins` set aside and
   listed under `Stood in`, a judge scoring every reply 0.5. Every sensor reads the canned
   replies as it would a model's, so a grader that grades wrong shows here, for nothing:
   give one probe a canned reply that should fail and see that it does (`ix --skill -r
   prompts` prints each probe's grades). Every subject gets the same canned reply, so a
   dry run never shows a
   difference between subjects.
   It checks the harness, never the agent: the report says `Dry run on mock replies` and
   gives no verdict (exit {dry}). The `Findings on mock replies` under it may still read
   `fails` or `inconclusive`: that is the canned replies against the threshold. A stand-in
   never fires a skill or calls a tool, so `activated_correctly` reads 0 on every
   `must_trigger` probe and 1 on every `should_not_trigger` probe, and a metric the stand-in
   cannot give (`cost`) is counted under Failures as a missing sensor reading. None of it
   says anything about the agent: only the pilot does.
3. **Pilot.** On the real runtime, `ix run <path> --exploratory --repeats N`, N repeats
   enough for the genre's fewest blocks (repeats x probes): the file stays as it will be
   registered, and the report lists the change under `Changed`. A pilot gives no verdict,
   and one too small for even every trial passing to show a pass rate's threshold says so
   under `Best case`: that is its size, not the agent. Read the screen: a probe at `floor`
   or `ceiling` (every trial failed, or passed) or `noisy` (one subject's readings on it
   spread over more than 0.35 of the range) cannot discriminate; fix or drop those probes.
   Then `ix plan` again: Sensitivity now rests on how much the primary varied.
4. `ix register`, then `ix run`: the exit code is the verdict. `--repeats` is refused
   here (exit {usage}): a verdict rests on the registered design.

## The judge

`judge` asks a model to score a reply against your `rubric` from 0 to 1. It names its
runtime with one of two options, and has no default: `model_runtime` (one model call per
reading: `hardline` calls a model provider, `mock` does not) or `agent_runtime`
(a one-turn session with no tools per reading: `claude-sdk` calls a model provider, `mock`
does not).
Validate refuses a judge that names neither, or both:
`{{type: judge, model_runtime: hardline, rubric: rubric.md}}`. Its readings
are judged: they are reported and **never decide** a verdict. `repeats: 3` asks it three
times per reply: `judge_agreement` is how often it agreed with itself. Two flags are
printed whenever a trial raises one: `judge_inconsistent` (its repeats split on pass or
fail) and `judge_in_family` (the judge is of the subject's model family; judge with
another). On an agent runtime the judge runs in a fresh temporary directory, given the
config its runtime declares keeps the machine out (claude-sdk's `setting_sources: []`)
under its own `runtime_options`, so what is where ix runs (a CLAUDE.md, your settings,
hooks) does not shape its scores.

## pydantic-evals' evaluators

`evaluator` runs one of pydantic-evals' evaluators over each trial; ix keeps the loop
(`Dataset.evaluate` is not used). Name it with `evaluator` and give its `arguments` as
pydantic-evals documents them. It reads the reply as `output`, the prompt as `inputs`, the
probe's truth `expected_output` and `metadata`, how long the probe took, and the spans that
ended in the trial. Every assertion it gives held is `eval_passed`; its score is
`eval_score` (`result` names one when it gives several); labels and each result's reason
are in the reading's detail. One `evaluator` entry per experiment: a second is
`name_taken`.

{_yaml(AGENT_EXAMPLES["evaluator"])}

- **Reading the reply**: `Equals`, `EqualsExpected` (the truth's `expected_output`),
  `Contains`, `IsInstance`.
- **Reading the time**: `MaxDuration` gives `eval_duration_passed` (whether the probe took
  no longer than `seconds`), never `eval_passed` (`metric_unprovided`, whose fix names
  it). A time is contended, so it decides no run with `trials_in_flight` above 1.
- **Reading the spans**: `ToolCorrectness`, `TrajectoryMatch` (an `eval_score`),
  `ArgumentCorrectness`, `MaxToolCalls`, `MaxModelRequests`, `HasMatchingSpan`, on matrix's
  `execute_tool` span of each tool call the runtime timed (`claude-sdk` does). They are
  captured from the OpenTelemetry SDK in ix's process, with nothing to set: the run puts
  matrix's `otel` observer on itself and keeps the spans in the process, exporting them only
  when the `OTEL_*` variables ask. `ArgumentCorrectness` also needs
  `observers: [{{type: otel, capture_content: true}}]` under `matrix:` in the settings, since a
  call's arguments are content. Without
  the spans the reading fails and says why; it never reads as no tool called. A dry run on
  `mock` has no tool calls to read.
- **Calling a model**: `LLMJudge` and `GEval` give `judged_eval_passed` and
  `judged_eval_score`, which never decide. Their model comes from the matrix model runtime
  `model_runtime` names (with `model`, `runtime_options`), never from `arguments` and never
  from pydantic-evals' default; validate refuses one with no `model_runtime`
  (`option_missing`) or a `model` in its arguments. A dry run judges on pydantic-ai's
  `TestModel`, which calls no model. On any other it judges on pydantic-ai's model over
  that runtime (on hardline's, the registry row `model` names), each request a call and a
  row of the run's session table.

## Reading the report

Beside the verdict: `Shows`, what the evidence shows in plain words and in the direction
it points (`with-skill's text_matched is higher than without's by 40pp [12pp, 61pp]`),
whatever the verdict; the expected-against-observed table of `activation` and
`tool-usage` with precision and recall, the flags, and the probes that cannot discriminate
(left out of a dry run: canned replies screen nothing).
After it, on stderr, the exit code, what it means and the next step (`exit` in `--json`).
A runtime warning, such as a permissive `permission_mode`, is said once per run, in
`warnings`. Each trial's record keeps the prompt, the reply, every
tool call, each round's transcript, how the session stopped, its turns, tokens, cost and
duration (`ix.v1.interaction`), the rows of `matrix.v1.session` behind it (`sessions`: the
model that answered each round), and the run's events (`events.jsonl`). The `running`
reference shows how to follow a reading to them.

## What runs here, and what it can touch

`function-test` and `outcome` run Python in a child process with a time limit and only
`PATH` and the locale in its environment. It is not a sandbox: model code can still read,
write and connect as you. The code does not grade itself: the child gets each case's
input, never what is expected, and ix compares what came back, so printing passing lines
or rewriting the cases fails. A session's working directory is a fresh temporary directory,
removed after the trial; the agent's tools act on your machine as `permission_mode`
allows. Telemetry: with `OTEL_EXPORTER_OTLP_ENDPOINT` set, ix exports `ix.plan`, `ix.run`,
`ix.trial` and `ix.sensor` spans and matrix the sessions inside them.
"""


def _prompts(genres: Genres) -> str:
    pilot = _fewest(genres, "compare")
    return f"""\
## Two system prompts compared

"Is prompt B better than prompt A?" is two subjects that differ in one option,
`system_prompt`, under `compare`: the first is the control, and the verdict is about the
prompt because nothing else differs. One folder:

```
{PROMPTS_LAYOUT}
```

`experiment.yaml`:

{_yaml(AGENT_EXAMPLES["prompts"])}

`probes/software.md`, a request to refuse, and `probes/invoice.md`, one to answer, so a
prompt that refuses everything cannot win:

```markdown
{PROMPTS_PROBES["software"]}
```

```markdown
{PROMPTS_PROBES["invoice"]}
```

- **The probes** are the files: the body is the prompt, `options:` holds the probe's options
  (`mock_response`, the reply a dry run gives), and every other key is truth, the reference
  data a sensor grades against, which the agent never sees.
- **The deciding metric is a text rule**, `text_matched`. Both prompts are told the same
  refusal sentence, so the rule grades them alike; told to one prompt only, it would
  measure who was told. `judged_pass` is a judge's opinion, reported beside the rule and
  never deciding (below).
- **`runtime: claude-sdk`** runs each trial as a session of the Claude Agent SDK, which needs
  the Claude Code CLI, signed in, on this machine. `tools: []` and `max_turns: 1` make each
  trial one reply.
- **`model`** is the runtime's to resolve. On `claude-sdk`: an alias the Claude Code CLI
  knows (`haiku`, `sonnet`, `opus`) or a full model id. On a `model-call` subject with
  `runtime: hardline`: a name `hardline models` lists. On `mock`: any text. Left out, it is
  the `definition` file's, or else the runtime's own default, which the plan shows as
  `(unknown to ix)`.
- **Run it** in the order below. `ix validate lab/refusal`, `ix plan lab/refusal` and
  `ix run lab/refusal --dry-run` call no model. The plan says `Model calls: at most 120`: show
  it to the person and ask before the pilot, which is the first step to call one.

## The order of work

1. `ix validate <path>`, then `ix plan <path>`: show the person the plan.
2. `ix run <path> --dry-run`: the file as written with `mock` standing in for every runtime,
   each session replying with its probe's `mock_response` and the judge scoring every reply
   0.5. It calls no model and gives no verdict; it shows whether the graders grade the
   canned replies as you expect. Give one probe a canned reply that should fail, and see
   that it does.
3. A pilot, `ix run <path> --exploratory --repeats {pilot}` (enough for `compare` with any number
   of probes): the first run to call a model, and no verdict. `ix plan` again then states
   `Sensitivity`, the smallest difference the full run can show.
4. `ix register <path>`, then `ix run <path>`: the exit code is the verdict.

`ix --skill -r agents` has this order in full, with what a pilot's screen of the probes
says.

## Each probe's grades

A report pools a metric over the probes, and no command prints one probe's grades. To see
them, so that a grader wrong on one probe cannot hide in the rate, run this in the run's
directory (the report's `Record:` line names it):

```bash
{PER_PROBE}
```

It prints one line per probe, subject, metric and value, with how many trials read so; the
control's count includes its A/A trials, the control run against itself as a check. On a
dry run every subject gets the probe's `mock_response`, so the subjects' lines are the same:
a dry run checks the graders and never shows a difference between subjects.

## Grading a quality that needs judgement

A verdict rests on a rule that gives the same reply the same grade every time. A judge does
not: its score moves with its model and its rubric, so ix refuses a judged metric as
`primary` or as a guardrail (`judged_gate`). For a quality that seems to need a judge (a
refusal, a tone, staying on topic), in this order:

1. **A text rule** (`text_matched`). Make the behaviour checkable: have every prompt under
   test answer with a fixed sentence or marker, and check for it with `contains`, `excludes`
   or `matches` in each probe's truth, as the example above does.
2. **A grader of your own** (`outcome_passed`, `outcome_score`) when the rule is more than a
   phrase: a Python function of the reply. Below.
3. **The judge beside it.** List `judged_pass` or `judged_score` under `metrics:` with a
   `judge` sensor, as the example above does. Where the rule and the judge disagree, read
   those replies (`ix.v1.interaction.jsonl` in the run's record): one of the two is wrong.
   The report flags `judge_in_family` when the judge is of the subject's model family, as
   it is in that example; judge with another family where you have one.

A grader module, `graders.py` beside the experiment:

```python
{GRADERS_FILE}
```

- `GRADERS` maps a name to a function. The name is a probe's id, or what the probe's truth
  gives as `grader`, so several probes share one function.
- The function takes the reply's text, or the text and the trial: a dict with `probe`,
  `truth`, `files` (what the probe's `collect` kept) and `tool_calls`.
- It returns a score from 0 to 1, or a bool. `outcome_score` is the score, and
  `outcome_passed` whether it is above the sensor's `pass_above` (0.5 when left out).
- A grader that raises, or returns anything else, leaves a reading that could not be taken,
  which the report counts under `Failures`; it is never read as 0.
- A probe with no grader is graded by the share of its truth's `expected_facts` the reply
  holds.

The experiment names the module under `sensors:`, relative to itself. This one runs as
written beside that `graders.py` (`ix run <path> --dry-run`): on `mock`, each canned reply
gets its grader's grade.

{_yaml(AGENT_EXAMPLES["outcome"])}

The module runs in a child process with a time limit and no credentials in its environment.
It is your code: write it yourself, and never take it from a reply.
"""


def _mutation() -> str:
    return _MUTATION


_MUTATION = """\
## Testing a test suite: mutation

A mutant is a small fault seeded in the code (`<` for `<=`, `and` for `or`, a constant moved
by one). A suite that fails on it **kills** it. `mutation-score` estimates the share of
sampled mutants a suite kills, with a Wilson interval. `mutation-regress` asks whether a
changed suite is no worse than the baseline suite on the same mutants, within a margin.
That share is the suite's power to show these faults, never that the code is correct.

### The steps

1. Write the experiment: a subject of type `test-suite` per suite, the genre, and
   `primary: {metric: killed}` (the `mutant-kill` sensor). `mutation-regress` also needs a
   `margin` (`5pp`). `ix --skill -r genres` has both examples.
2. `ix mutants sample <path> --n 100 --seed 1` draws the mutants:
   - It asks the mutant source for every mutant of each scope file and keeps those that parse
     and change the code.
   - It draws `--n` of them from `--seed` and writes one probe file each as
     `probes/m-<id>.yaml`.
   - It runs each suite's baseline once under coverage.py's per-test contexts and writes the
     selection map where the subject's `map` says, and `mutation/population.json`.
   - It prints `ix.v1.mutation-sample`: the population by operator, what was left out and
     why, the uncovered mutants drawn, and an estimate of the test time.
3. `ix validate <path>`, `ix plan <path>`, `ix register <path>`, then `ix run <path>`
   (`--trials-in-flight N` runs N mutants at once, each in its own copy). For a long run, use
   `ix run <path> --detach` and follow it with `ix events <run> --follow`.
4. `ix report <run>` gives the kill rate with its interval, and the trials it could not read,
   by reason.
5. `ix mutants read <run>` lists the survivors and the pruning candidates.

What `ix mutants sample` needs, and refuses without:

- **A mutant source.** `ix-cosmic-ray` provides cosmic-ray's operators, and comes with
  `gnx-sdk`: there is nothing to install. Where ix was installed alone, without it,
  `ix mutants sample` refuses, and its `fix` names the source and the line that installs
  it. Probe files of type `mutant` that any other tool wrote run without one: put them in
  `probes/` and run `ix mutants map <path>`, which makes the selection maps alone.
- **coverage.py and pytest-cov in the suite's environment**, not ix's. In an environment
  `uv venv` made, which has no pip: `uv pip install --python <suite python> pytest-cov`.
  Otherwise `<suite python> -m pip install pytest-cov`, or the suite's own dev dependencies.
- **A baseline that passes.** Deselect a test that fails, or fix it.
- **An empty `probes/`.** Sample into a new experiment.

### The subject, `test-suite`

- `root` is the tree. Every trial gets a fresh copy of it, and the tree itself is never
  written.
- `command` is the suite's own Python and pytest's arguments, relative to `root`:
  `[.venv/bin/python, -m, pytest, tests, -q]`.
- `tests` are the test files or folders, digested.
- `scope` is the files mutants change; `map` is the selection map's file.
- `deselect` lists node ids left out of the suite. A pruned variant is the same suite less
  these.
- `confirm` says which survivors run again against every test:
  - `uncovered` (the default): only those no test ran;
  - `all`: every survivor, which calibrates the selection. Use it when tests drive the
    scope's code in child processes (a CLI test that starts the tool): coverage records no
    test against a line a child process runs, so such a test is never selected;
  - `none`: never.
- Each run of the suite may take `timeout_factor` (3) times its tests' baseline time, and
  never less than `timeout_floor` (10s).

The copy is put first on `PYTHONPATH`, so the suite imports the copy, not an editable
install of the tree. The package under test need not be installed (its dependencies must
be, in the suite's environment): the folder its scope files import from (`src/` in a src
layout) is on the path in every run. Every run checks this. A trial that imported a scope
module from anywhere else is the harness's failure (`not_the_mutant`), never a survivor.

### A trial

It applies one mutant, then runs the tests the map says ran a line of the statement it lies
in: the whole of a simple statement, the header of a compound one (a test that short-circuits
a multi-line condition before the mutated line is still run against it).

- A mutant whose statement only imports ran runs every test.
- A test that failed on the mutant **killed** it only if it fails again run alone on the
  mutant, and passes run alone on the same copy with the original restored. A failure that
  does not recur is a flake (`unreproduced`), never a kill. Every run has a temporary
  directory of its own, so trials in flight share none.

`outcome` (also the `mutant-kill` reading's detail) holds:

- `status`: `killed`, `survived`, or `uncovered` (no test ran it and `confirm: none`);
- `stage`: `selected`, `confirmed` or `none`;
- `covered`, `selected`, `ran`, and `lines` (the statement's, which selected the tests);
- `killers` (node ids, or `<collection>`), `unattributed` (tests that fail without the
  mutant too) and `unreproduced` (failures that did not recur on the mutant);
- `covered_by`: for a survivor, the tests that ran its statement and passed;
- `imported_from` and `drifted` (its file changed since it was sampled);
- `timeout_s` and `duration_s`.

A trial the harness failed is left out of the rate and counted by its reason:

- `timeout`: a run past its limit, never read as a kill;
- `not_the_mutant`, `mutant_inapplicable` (the tree does not hold the mutant's `original`
  text), `unattributable` (only tests that fail without the mutant failed), `runner`
  (pytest's own trouble), `map`;
- `equivalent`: a probe marked `equivalent: "<why>"`. The mark moves the probe set's digest,
  so amend the registration with the reason.

### Reading a run

`ix mutants read <run>` prints `ix.v1.mutants-reading` (`--json`, `--all`; 50 of each list
otherwise). Each survivor is one of two gaps:

- **`assertion_gap`**: tests ran its statement and passed. Strengthen what they assert; they
  are named.
- **`coverage_gap`**: no test ran its statement. Write a test.

The **pruning candidates** come from the kill matrix of the subject (the control, in
`mutation-regress`):

- The keep set takes every test that is the only killer of some mutant, then adds tests
  greedily until every killed mutant is killed by one.
- The candidates are the judged tests outside the keep set, removable together as far as these
  mutants show. `deselect` is the list a variant leaves out.
- A candidate that `also_runs` files outside the scope was not judged there.

**Confirm before removing anything.** Run `ix mutants sample <new experiment> --seed 2
--exclude <first experiment>` to draw a fresh sample disjoint from the first. On it, run a
`mutation-regress` whose control is the whole suite and whose variant deselects the
candidates, with the margin the person sets. Only `holds` supports the pruning. ix removes no
test.

### Sizing a regress

The two suites meet the same mutants, so only the mutants they disagree on move the
difference. With no disagreement, n mutants bound a loss near 3.84 / (n + 3.84):

| mutants | the bound |
|---|---|
| 100 | about 3.7 points |
| 200 | about 1.9 points |
| 400 | about 1 point |

A margin below that is inconclusive, not a pass. A change to the code is not a change to the
suite: for a code refactor, run `mutation-score` on each tree, each with its own sample.
"""


def _fuzzing() -> str:
    return f"""\
## What a search can decide

`fuzz` looks for one input that breaks a property. Each repeat is one **campaign**: a whole
search by a tool, from a seed of its own, for a set effort. The primary is `property_held`
(the `counterexample` sensor), and the verdict is one of three:

- `falsified` (exit {EXIT_CODES["falsified"]}): a campaign found an input that broke the
  property, and broke it each of the 5 times it was run again in a new process. The finding
  gives the shortest such input, what failed, and the command that repeats it. Or the program
  under test died in two campaigns or more, and the finding gives how it ended.
- `not falsified` (exit {EXIT_CODES["ok"]}): every campaign was carried out and none found one.
  Never tell the person that the property holds, or that the code is correct. What it shows is
  a limit, for each probe alone: "if one such campaign had a 26% chance or more of finding
  something, ten clean ones in a row would happen less than one time in twenty".
- `inconclusive` (exit {EXIT_CODES["inconclusive"]}): a campaign could not be carried out (a
  tool missing, a timeout, no input tried), or what it found did not break the property every time
  it was run alone. The reason names it. An input that failed once is worth reading: it fails by
  chance, or on something an earlier input left behind.

`ix plan` says under `Sensitivity` what a clean run could show, before it runs. More `repeats`
lower the limit (10 leave 26%, 59 under 5%); a larger effort makes each campaign search further.

## The probes

- `property`: a function that has a Hypothesis test, run by the project's own pytest. Its effort
  is `max_examples`.
- `api-fuzz`: a service that has an OpenAPI or GraphQL specification, by Schemathesis. Its effort
  is `max_examples`, for each operation.
- `fuzz-target`: a parser that has a fuzz target, by libFuzzer's protocol (a libFuzzer build,
  Atheris, a cargo-fuzz binary). Its effort is `runs`.

{_yaml(EXAMPLES["fuzz"])}

{_yaml(API_FUZZ_EXAMPLE)}

- Code that nothing has to start is a `code` subject: its `files` are digested as what was
  tested, so a change to one after registration is a deviation. List the test's own file too.
- `property` runs one test (`file.py::test`) in a fresh copy of `cwd`, with its own seed, and each
  failing input again in another copy. The test's `max_examples`, `phases`, `derandomize`, `@seed`
  and example database are replaced; its strategies, its `@example`s and its `deadline`, where it
  sets one, are kept.
- `api-fuzz` sends requests to the subject's `url` and to no server the specification names.
  `checks` defaults to `not_a_server_error`; `all` also fails an API for being loosely described.
  A failure is sent again to the same service, as the search left it: if the command it reports
  passes on a service just started, the failure needs something earlier requests did.
- For cargo-fuzz, build once (`cargo fuzz build`) and name the binary as `command`.
- An input that broke a `fuzz-target` is kept as a file under `.ix/artifacts` in its `cwd`.

## What breaks the limit

It holds only where campaigns share nothing. ix gives each its own seed, scratch directory and
example database, and runs them one at a time. What it cannot see is state your own code keeps:
a file outside `cwd`, a database. Against an `http` subject, or with an `environment`, what one
campaign leaves behind reaches the next, so ix gives no limit and says why.

Say effort in inputs, not in time: a campaign limited by time tries less on a busy machine. Once
an input is known, keep it as a test: finding it again is a `check`, not a search.
"""


def _inspect() -> str:
    return f"""\
## Inspect AI's tasks as trials

One trial is one sample of an Inspect task, run once by Inspect itself in the task's own
environment. Inspect keeps its solvers, tools, sandboxes and scorers; ix keeps the design: the
order, the repeats, the A/A check, the verdict. For thousands of cheap samples in one go, use
Inspect alone: each trial starts Inspect again, which takes a second or two.

{_yaml(INSPECT_EXAMPLE)}

- **Subject `inspect`**: what is under test. `model` is required and named as Inspect names it;
  `solver`, `generate`, `max_retries`, `model_args`, `sandbox` change the rest. Compare two by one
  of these.
- **Probe `inspect-sample`**: one sample by its whole `id`. `task` is `file.py@task`, relative to
  `cwd`, or a registered name. It leaves `response` and `usage` too, so `text-match` and `usage`
  read it as they read an agent session; `usage` is the subject's calls alone, never a grader's.
- **Sensor `inspect-score`**: one scorer. Name it, unless the sample has only one.

## Which score may decide

`inspect_passed` and `inspect_score` are given for Inspect's scorers that call no model (`answer`,
`choice`, `exact`, `f1`, `includes`, `match`, `math`, `pattern`). Any other scorer is read as
`judged_inspect_passed` and `judged_inspect_score`, which never decide. For a scorer of your own
that calls no model, write `judged: false`; the log shows what a scorer called, so one that did
call a model is refused all the same. A score that is a list, a mapping, a word or missing is no
reading, and its reason says so.

A scorer that asks a model to grade uses the role `grader`. Name one,
`model_roles: {{grader: <provider/model>}}`: without it Inspect lets the model under test grade
itself, and ix refuses that reading.

## Before it costs money

- `ix plan` loads each task once, in its environment, and says whether the sample is there and
  which sandbox it would run in.
- A sample whose sandbox is `local` runs what the model wrote on this machine. It is refused
  before it runs, unless the subject says `sandbox: local`.
- `model: mockllm/model` calls no provider. A run on it is a dry run and gives no verdict;
  `--dry-run` itself is refused for this subject, since a task may name a model of its own that ix
  cannot replace.
- Every `INSPECT_EVAL_*` variable is kept from Inspect: what a trial does is in the file.

## Reading the failures

The solver raising is the subject's failure. Inspect not starting, a task that does not load, a
sandbox that does not come up, a scorer that raises and a call to a provider that fails are the
harness's. A sample stopped at a limit is scored as it stands and reads `hit_limit`; `timeout`
sets its time limit, so one that runs long is scored, not lost.

The report flags a task that computes something over several epochs (`pass_at`) or over its whole
dataset (`grouped`): ix runs a sample once a trial and combines trials its own way, so its numbers
are not the ones Inspect prints for that task. `seed` reaches the provider only where the provider
takes one. A sample with no id is known by its number; if the task shuffles without a seed the
number means another question each time, and every trial says so (`sample_changed`); so does
metadata that holds a time or a random id made as the task loads.
"""


def _problems() -> str:
    kinds = ", ".join(f"`{kind}`" for kind in sorted(PROBLEM_KINDS))
    return f"""\
## Problem kinds

A problem is `{{path, kind, message, fix, allowed, got, source}}`. `validate` reports these
kinds:

{kinds}.

Tolerate a kind you do not know: the set grows.
"""


def render(
    genres: Genres,
    types: Types,
    *,
    version: str,
    reference: str | None = None,
) -> str:
    """The skill for the installed genres and types, or one of its
    :data:`REFERENCES`. Raises :class:`UsageError` for a reference that does not exist."""
    if reference is None:
        return _skill(genres, types, version)
    if reference not in REFERENCES:
        names = ", ".join(REFERENCES)
        raise UsageError(
            f"no skill reference named {reference!r}. References: {names}",
            fix=f"run `ix --skill -r <name>` with one of: {names}",
            details={"path": "--reference", "value": reference},
        )
    match reference:
        case "prompts":
            body = _prompts(genres)
        case "experiment":
            body = _experiment(genres, types)
        case "genres":
            body = _genres(genres)
        case "types":
            body = _types(types)
        case "running":
            body = _running(types)
        case "agents":
            body = _agents(types)
        case "mutation":
            body = _mutation()
        case "fuzzing":
            body = _fuzzing()
        case "inspect":
            body = _inspect()
        case _:
            body = _problems()
    return f"# ix {version} reference: {reference}\n\n{body}"
