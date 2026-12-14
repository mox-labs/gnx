# The smoke tests that drive each capability's commands, sourced by the justfile's
# `capabilities-standalone` (each package installed alone from its wheel) and `sdk-standalone`
# (all of them from the one gnx-sdk wheel); the justfile says what each one checks.
#
# smoke_<package> runs in a fresh directory, with the commands on PATH, the venv that holds
# them at $PWD/venv, and HOME a directory of its own.

examples="$(cd "$(dirname "${BASH_SOURCE[0]}")/../components/capabilities/ix/examples" && pwd)"
# expect EXPRESSION: the JSON document on stdin makes EXPRESSION (over `d`) true.
expect() { python -c 'import json, sys; d = json.load(sys.stdin); assert eval(sys.argv[1]), d' "$1"; }
smoke_hardline() {
  printf '%s\n' 'default: local' 'models:' \
    '  local: {backend: openai-compat, base_url: "http://127.0.0.1:9/v1", model: m, family: qwen}' \
    '  hosted: {backend: anthropic, model: claude-haiku-4-5, family: claude, api_key: "env:SMOKE_KEY"}' \
    > hardline.yaml
  SMOKE_KEY=unused hardline models --json | expect '{m["name"] for m in d["models"]} == {"local", "hosted"}'
  SMOKE_KEY=unused hardline check --json | expect 'd["ok"]'
  printf '%s\n' 'models:' '  echo: {backend: mock, model: m, family: mock, options: {default: hello}}' \
    > hardline.yaml
  hardline complete echo "Say hello." --json \
    | expect 'd["text"] == "hello" and d["answered"] and d["record"]["backend"] == "mock"'
}
smoke_matrix() {
  printf '%s\n' 'matrix:' '  agent_runtimes: {offline: {type: mock}}' \
    '  agents: {greeter: {runtime: offline, system_prompt: "Say hello."}}' \
    '  inputs: [smoke.v1.name]' '  components:' \
    '    - {name: greet, type: matrix.v1.agent-step,' \
    '       config: {agent: greeter, inputs: {name: smoke.v1.name}, output: smoke.v1.greeting}}' \
    > matrix.yaml
  matrix check --only matrix.yaml --json | expect 'd["ok"]'
  matrix plan --only matrix.yaml --json | expect 'd["ok"] and d["stages"] == [["greet"]]'
  printf '%s\n' 'matrix:' \
    '  agent_runtimes: {claude: {type: claude-sdk}, loop: {type: pydantic-ai, model_runtime: calls}}' \
    '  model_runtimes: {calls: {type: mock}}' \
    > runtimes.yaml
  OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:9 matrix check --only runtimes.yaml --json \
    | expect 'd["ok"] and d["warnings"] == [] and d["agent_runtimes"] == ["claude", "loop"]'
  printf '%s\n' 'matrix:' '  model_runtimes: {calls: {type: mock, default: hello}}' \
    '  inputs: [smoke.v1.name]' '  components:' \
    '    - {name: greet, type: matrix.v1.model-step,' \
    '       config: {runtime: calls, inputs: {name: smoke.v1.name}, prompt: "Greet {name}."}}' \
    > model.yaml
  echo '"Ada"' > names.jsonl
  matrix run --only model.yaml --input smoke.v1.name=names.jsonl --json > run.json
  expect 'd["status"] == "completed" and d["tables"]["matrix.v1.model-call"]["rows"] == 1' < run.json
  # The row the step recorded, read back from the run's store.
  expect '[json.loads(row)["text"] for row in open(d["location"] + "/matrix.v1.model-call.jsonl")] == ["hello"]' < run.json
}
smoke_matrix-hardline() {
  printf '%s\n' 'matrix:' '  model_runtimes:' '    calls:' \
    '      type: matrix-hardline.v1.model-runtime' \
    '      models: {models: {local: {backend: openai-compat, base_url: "http://127.0.0.1:9/v1", model: m, family: qwen}}}' \
    > runtimes.yaml
  OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:9 matrix check --only runtimes.yaml --json \
    | expect 'd["ok"] and d["warnings"] == [] and d["model_runtimes"] == ["calls"]'
  printf '%s\n' 'matrix:' '  model_runtimes:' '    calls:' \
    '      type: matrix-hardline.v1.model-runtime' \
    '      models: {models: {echo: {backend: mock, model: m, family: mock, options: {default: hello}}}}' \
    '  inputs: [smoke.v1.name]' '  components:' \
    '    - {name: greet, type: matrix.v1.model-step,' \
    '       config: {runtime: calls, model: echo, inputs: {name: smoke.v1.name}, prompt: "Greet {name}."}}' \
    > model.yaml
  echo '"Ada"' > names.jsonl
  matrix run --only model.yaml --input smoke.v1.name=names.jsonl --json > run.json
  expect 'd["status"] == "completed" and d["tables"]["matrix.v1.model-call"]["rows"] == 1' < run.json
  # hardline's own record of the call, in the session row the step recorded.
  expect '[json.loads(row)["provenance"]["hardline.v1.call"]["backend"] for row in open(d["location"] + "/matrix.v1.session.jsonl")] == ["mock"]' < run.json
}
smoke_ix() {
  cp -R "$examples/harness-integrity" .
  ix validate harness-integrity --json | expect 'd["valid"]'
  ix plan harness-integrity --json | expect 'd["runnable"]'
  ix run harness-integrity --dry-run --json | expect 'd["status"] == "completed"'
  mkdir on-claude
  printf '%s\n' 'name: on-claude' 'question: Does the agent name a fruit?' 'genre: evaluate' \
    'subjects:' '  agent: {kind: agent-session, runtime: claude-sdk, runtime_options: {setting_sources: []}}' \
    'probes:' '  - {id: ask, kind: prompt, prompt: "Name a fruit."}' \
    'sensors:' '  - {kind: text-match, contains: banana}' \
    'primary: {metric: text_matched}' 'threshold: {op: ">=", value: 0.5}' > on-claude/experiment.yaml
  OTEL_TRACES_EXPORTER=console OTEL_METRICS_EXPORTER=none ix plan on-claude --json \
    | expect 'd["runnable"] and d["warnings"] == []'
  printf '%s\n' 'models:' '  echo: {backend: mock, model: m, family: mock, options: {default: hello}}' \
    > hardline.yaml
  mkdir on-model
  printf '%s\n' 'name: on-model' 'question: Does the model say hello?' 'genre: evaluate' \
    'subjects:' '  it: {kind: model-call, runtime: matrix-hardline.v1.model-runtime, model: echo}' \
    'probes:' '  - {id: ask, kind: prompt, prompt: "Say hello."}' \
    'sensors:' '  - {kind: text-match, contains: hello}' \
    'primary: {metric: text_matched}' 'threshold: {op: ">=", value: 0.5}' > on-model/experiment.yaml
  ix run on-model --exploratory --json | expect 'd["status"] == "completed" and d["simulated"] == "none" and [(e["metric"], e["value"]) for e in d["analysis"]["estimates"]] == [("text_matched", 1.0)]'
}
smoke_ix-cosmic-ray() {
  mkdir -p tree/src/calc tree/tests experiment
  : > tree/src/calc/__init__.py
  printf '%s\n' 'def small(x):' '    return x < 3' > tree/src/calc/core.py
  printf '%s\n' 'from calc.core import small' '' '' 'def test_small():' \
    '    assert small(2) and not small(3)' > tree/tests/test_core.py
  printf '%s\n' 'name: calc' 'question: Do the tests catch a wrong comparison?' \
    'genre: mutation-score' 'subjects:' '  suite:' '    kind: test-suite' '    root: ../tree' \
    "    command: [\"$PWD/venv/bin/python\", -m, pytest, tests, -q, -p, no:cacheprovider]" \
    '    tests: [../tree/tests]' '    scope: [../tree/src/calc/core.py]' \
    '    map: mutation/suite.map.json' 'primary: {metric: killed}' > experiment/experiment.yaml
  # The suite's environment, not ix's, carries pytest and pytest-cov: ix depends on neither.
  uv pip install --quiet --python "$PWD/venv/bin/python" pytest pytest-cov
  ix mutants sample experiment --json \
    | expect 'd["source"]["type_url"] == "ix-cosmic-ray.v1.mutant-source" and d["census"] and d["population"] > 0'
  ix run experiment --exploratory --json | expect 'd["status"] == "completed"'
  ix mutants read experiment --json | expect 'd["subjects"][0]["killed"] > 0'
}
smoke_recon() {
  printf '%s\n' 'collectors:' '  - name: releases' '    type: cli' '    run: |' \
    "      echo '{\"tag\": \"v1\", \"published\": \"2026-03-15T18:42:31Z\"}'" > mission.yaml
  recon init smoke -c mission.yaml --json | expect 'd["outcome"] == "created"'
  recon survey smoke --json | expect 'd["status"] == "complete" and d["tables"][0]["records"] == 1'
  # A TIMESTAMP WITH TIME ZONE's value, which DuckDB returns through pytz: typeof()
  # alone would pass without it.
  recon query smoke "SELECT published::TIMESTAMPTZ AS t FROM releases" --json \
    | expect 'd["rows"][0]["t"].startswith("2026-03-15T")'
}
smoke_gnx() { gnx --help >/dev/null; }
smoke_dao() { dao --help >/dev/null; }
