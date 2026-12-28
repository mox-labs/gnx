# Searching for a counterexample

Can any input break this? A tool searches: Hypothesis for a function, Schemathesis for an API, a
libFuzzer target for a parser. ix runs the search several times over, from different seeds, runs
what it finds again before believing it, and says what a search that found nothing shows, which is
less than it seems. This page searches a small function, reads the answer, then does the same for
an API and a parser. It calls no model. Two of its experiments are in the repository, each with a bug
to find: `components/capabilities/ix/examples/fuzz-function` and `examples/fuzz-api`.

## What you need

The tool lives in the environment of the code under test, never in ix's. `ix plan` checks that it
is there and prints the install line when it is not.

| To search | Probe | Needs |
|---|---|---|
| a function that has a Hypothesis test | `property` | pytest and Hypothesis 6.138 or later in the project's Python |
| a service that has an OpenAPI or GraphQL specification | `api-fuzz` | `schemathesis`: `uv tool install schemathesis` |
| a parser that has a fuzz target | `fuzz-target` | the target, built: a libFuzzer binary, a cargo-fuzz one, or an Atheris script |

## A first search

`dedupe.py` should keep each value once, in the order first seen. Two Hypothesis tests say so, in
`tests/test_dedupe.py`: `test_keeps_first_seen_order` and `test_drops_every_repeat`. The
experiment, `experiment.yaml` at the project's root:

```yaml
name: dedupe
question: Is there a list whose first-seen order dedupe loses, or a repeat it keeps?
genre: fuzz
subjects:
  dedupe: {type: code, files: [dedupe.py, tests/test_dedupe.py]}
probes:
  - id: keeps-order
    type: property
    test: tests/test_dedupe.py::test_keeps_first_seen_order
    python: .venv/bin/python
  - id: drops-repeats
    type: property
    test: tests/test_dedupe.py::test_drops_every_repeat
    python: .venv/bin/python
primary: {metric: property_held}
```

`code` is a subject that nothing has to start. Its `files` are digested as what was tested, so list
the test's file too: a change to either after registration is a deviation.

```bash
ix validate . && ix plan .
ix register . && ix run .
```

```
Verdict:      falsified
Shows:        keeps-order: AssertionError at tests/test_dedupe.py:11, on test_keeps_first_seen_order(values=[0, 0, 0, 0, -1])
              drops-repeats: 10 campaigns found no counterexample: an upper limit of 25.9% on the chance that one such campaign finds a counterexample (one-sided, 95%): at 25.9% or more, 10 clean campaigns in a row would happen less than one time in twenty
…
    keeps-order: falsified (10 of 10 campaigns found a counterexample that failed again)
      input: test_keeps_first_seen_order(values=[0, 0, 0, 0, -1])
      failure: AssertionError at tests/test_dedupe.py:11
      repeat it: cd /work/dedupe && PYTHONHASHSEED=1670861596 .venv/bin/python -m pytest tests/test_dedupe.py::test_keeps_first_seen_order, with @reproduce_failure('6.177.1', b'AXicY3RkYESg/wwADa0CSg==') on the test
```

It exits 17. Add the decorator, run the line, and the test fails on that list. Fix `dedupe`, and keep
the list as an `@example`, so that it is tried every time from then on.

## Reading the answer

Each repeat is one **campaign**: a whole search, from a seed of its own.

- **`falsified`** (exit 17). One campaign found an input that broke the property, and broke it each
  of the 5 times it was run alone, in a new process and a fresh copy of the project. One is enough.
  The report gives the shortest.
- **`not falsified`** (exit 0). Every campaign ran, and none found anything. This does not say the
  property holds. It says how often a search like this one, at this effort, could still be finding
  something: if one campaign had a 26% chance or more, ten clean ones in a row would happen less
  than one time in twenty. Inputs this generator never makes are not covered at all.
- **`inconclusive`** (exit 11). A campaign could not be carried out, or found an input that did not
  break the property every time it was run alone. The reason says which. An input that failed once is
  worth a look: something in the code depends on more than its input, such as chance, or a file that
  an earlier input left behind.

The limit is for one probe alone. Two properties searched ten times each have a limit each, and
nothing is said about the two together.

**To lower the limit**, raise `repeats`: ten clean campaigns leave 26%, twenty 14%, 59 under 5%.
**To make each campaign say more**, raise its effort. `ix plan` prints the limit a clean run would
give, under `Sensitivity`, before you spend the time.

Say the effort in inputs (`max_examples`, `runs`). A campaign stopped by the clock tries fewer on a
busy machine, so two of them are not the same search.

## An API

```yaml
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
```

What `examples/fuzz-api`, a service that divides `a` by `b`, reports:

```
  api: falsified
    every-operation: falsified (3 of 3 campaigns found a counterexample that failed again)
      input: GET /divide?a=0&b=0
      failure: not_a_server_error on GET /divide (status 500)
      repeat it: curl -X GET 'http://127.0.0.1:18090/divide?a=0&b=0'
```

- The property is `checks`, by Schemathesis's names. It is `not_a_server_error` when left out: no
  request makes the service answer with a 5xx. `all` also fails an API whose description is loose.
- Requests go to the subject's `url`, whatever servers the specification names. `spec` may be a file.
- An `http` subject's `auth` and `headers` are sent. A credential is in no file, log or report: the
  `curl` line shows `[Filtered]` in its place, and you put yours back to run it.
- What Schemathesis warns of (every request refused for want of a login) is in the report's
  `Warrant`: a clean campaign of refused requests searched very little.
- A service that dies on a request ends that campaign (`died`), and no input can be sent again to
  it. When it dies in two campaigns or more, each on a service started afresh, the verdict is
  `falsified`, and the finding says how it ended and what it wrote. Once is `inconclusive`.

A failure is sent again to the same service, as the search left it. If the `curl` line passes on a
service just started, the failure needs something that earlier requests did.

Search a service started for each campaign, as above. One that is already running (`http`), or an
`environment` brought up once, carries what one campaign did into the next. The campaigns are then
not independent, and ix gives no limit and says so.

## A parser

```yaml
name: parse
question: Is there an input that crashes the parser?
genre: fuzz
subjects:
  parser: {type: code, files: [src/parse.c]}
probes:
  - {id: parse, type: fuzz-target, command: [./fuzz_parse], corpus: corpus/parse}
primary: {metric: property_held}
```

ix adds libFuzzer's flags (`-seed`, `-runs`, `-artifact_prefix`, `-print_final_stats=1`) and a copy
of `corpus`. An input that breaks the target is bytes, so it is kept as a file under
`.ix/artifacts`, and the report gives the command that runs it.

- **cargo-fuzz**: run `cargo fuzz build parse` once, and name the binary it leaves under
  `fuzz/target/`. `cargo fuzz run` itself will not do: it keeps a corpus between runs.
- **Atheris**: `command: [.venv/bin/python, fuzz_parse.py]`.

This probe is tested against a small program that keeps libFuzzer's protocol: its flags, its
artifact file, the line it writes before it runs a file, its closing statistics, its exit codes. **It
has not been run against a target built with libFuzzer, Atheris or cargo-fuzz.** Try one campaign with
`--exploratory --repeats 1` first, and look at `inputs_tried` in the readings.

## What a campaign shares, and what it does not

ix runs campaigns one at a time and gives each a seed drawn from the trial's, a temporary directory,
and a fresh copy of the project (`property`) or a scratch directory (the other two). Example
databases are off. For `property`, the `max_examples`, `derandomize`, `phases` and `@seed` of the test
or its profile are replaced, since a fixed seed would make every campaign the same search, and a test
told to try its `@example`s alone would search nothing; Hypothesis turns `derandomize` on by itself
where the variable `CI` is set. The test's strategies, `@example`s and the `deadline` it sets are
kept. An `@example` that fails is a counterexample, and none counts in `inputs_tried`.

ix cannot see state your code keeps elsewhere: a database, a file outside the project, a service it
calls. Where there is some, the limit is not to be relied on.

Next: [genres](../reference/genres.md) for what `fuzz` asks of an experiment, [types](../reference/types.md)
for the probes, and `ix --skill -r fuzzing`.
