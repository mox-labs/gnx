# gnx — gate single-source-of-truth.
# The git hook and CI both call `just`, so a local check and the CI check
# cannot drift. See CONTRIBUTING.md.

set shell := ["bash", "-uc"]

# The pre-commit hook calls this. Its lint and format gates are CI's own, so a line CI would
# refuse cannot be committed.
#
# docs-sync runs here with `--tree`, without its CHANGELOG check: that one reads the branch's
# commits and their `Docs-Unchanged:` trailers, and the commit this hook checks has none yet.
#
# Everything a commit must pass.
check: docs-check (docs-sync "--tree") secrets grammar payloads projection capabilities-lint sdk-check

# The hook's gates, the secret scan over all of history, and the slow ones. The capability
# tests need k6 on PATH and a docker daemon with alpine:3.20 pulled; without them, the tests
# that use them skip and the run fails.
#
# The CI gate: CI runs this recipe as it stands.
ci: docs-check docs-sync harness-test secrets-all audit workflows-lint grammar payloads projection recon-skill capabilities-test capabilities-lint capabilities-typecheck capabilities-standalone sdk-check sdk-build sdk-standalone lab

# `--project` not `--directory`: build reads ./components from the CWD, and
# --directory would move the CWD into the workspace.
#
# The committed plugin projection must match components/ (gnx build --check).
projection:
    uv --project components/capabilities run gnx build --check

recon-skill:
    uv --project components/capabilities run python \
        components/capabilities/recon/scripts/plugin_skill.py plugins/recon/skills/recon --check

# recon against the live APIs it collects from; not in ci, since it depends on third parties.
recon-live:
    RECON_LIVE=1 uv --directory components/capabilities run --group dev \
        python -m pytest recon/tests/test_integration.py -q

# Each check prints the file, what is wrong, and the fix (CONTRIBUTING.md, "Docs ship with the
# code"): every catalog component has its overview, every install line names its package's
# version, every relative link resolves, and a package whose surface changed since the
# merge-base with DOCS_SYNC_BASE (default origin/main) changed its CHANGELOG.md, or a commit
# says why not. `--tree` leaves out the last, which reads commits.
#
# Docs that change with the code.
docs-sync *flags:
    uv --directory components/capabilities run --group dev \
        python {{justfile_directory()}}/harness/docs_sync.py {{justfile_directory()}} {{flags}}

# Its tests run over the fixture trees in harness/tests/fixtures.
#
# The harness's own checkers (docs-sync, audit): their tests, lint, format and strict types.
harness-test:
    uv --directory components/capabilities run --group dev \
        python -m pytest {{justfile_directory()}}/harness/tests -q -p no:cacheprovider
    cd components/capabilities && uv run ruff check ../../harness/docs_sync.py ../../harness/audit.py ../../harness/tests
    cd components/capabilities && uv run ruff format --check ../../harness/docs_sync.py ../../harness/audit.py ../../harness/tests
    cd components/capabilities && .venv/bin/mypy --strict ../../harness/docs_sync.py ../../harness/audit.py ../../harness/tests

# The gnx identity grammar over every manifest (GEP-0001/0002/0003).
grammar:
    uv --directory components/capabilities run --group dev \
        python {{justfile_directory()}}/harness/check.py {{justfile_directory()}}/components

# Replaces plugin-dev's validate-agent.sh, which cannot parse a block-scalar
# description and exits mid-run under `set -e` — see the header of the script.
#
# Component payloads against Claude Code's documented agent/skill shape.
payloads:
    uv --directory components/capabilities run --group dev \
        python {{justfile_directory()}}/harness/validate_payload.py \
        {{justfile_directory()}}/components/agents {{justfile_directory()}}/components/skills

# The workspace's own Python (the tests' shared helpers in _testing, and conftest.py) is
# linted and formatted with the packages.
#
# Lint the capability packages (the puma/x.uma house set: + B, SIM, TC) and check their
# formatting, the Python blocks in their Markdown included.
capabilities-lint:
    uv --directory components/capabilities run ruff check hardline matrix ix ix-cosmic-ray recon dao gnx _testing conftest.py _sdk/sdk.py
    uv --directory components/capabilities run ruff format --check hardline matrix ix ix-cosmic-ray recon dao gnx _testing conftest.py _sdk/sdk.py

# Typecheck each capability FROM ITS OWN DIRECTORY. mypy resolves config from the
# invocation rootdir, so running it from the workspace root silently applies the root
# [tool.mypy] and ignores each package's scoped overrides (recon needs one for xmltodict,
# matrix for the OTLP exporters — neither ships py.typed).
# puma's gate does `cd puma && mypy src/xuma` for exactly this reason.
#
# Every package's source is checked under --strict, and so are the tests of each package in
# the second list: a test's stand-in that drifts from the port it stands for is then a type
# error, not a test that passes against a shape the code no longer has. Each list is the
# gate, not a wish: adding a package to it is how it stays clean. MYPYPATH is the workspace,
# where the tests' shared helpers (_testing) live; the workspace's own Python (those helpers
# and conftest.py) is checked from there.
#
# Typecheck every capability package under mypy --strict, and the tests that are typed.
capabilities-typecheck:
    #!/usr/bin/env bash
    set -uo pipefail
    fail=0
    for p in hardline matrix ix ix-cosmic-ray recon dao gnx; do
      paths=(src/${p//-/_})
      case " hardline matrix ix ix-cosmic-ray recon dao gnx " in *" $p "*) paths+=(tests) ;; esac
      ( cd components/capabilities/$p && \
        MYPYPATH=.. ../.venv/bin/mypy --strict "${paths[@]}" ) || fail=1
    done
    ( cd components/capabilities && .venv/bin/mypy --strict _testing conftest.py _sdk/sdk.py ) || fail=1
    exit $fail

# Every package's, and the workspace guard's own (_testing).
# A skip components/capabilities/conftest.py does not expect fails the run, and every test is
# bounded in time (pytest-timeout). conftest.py refuses a live model session, a socket or a name
# lookup in the test process to any host but this machine, and k6 started against one; its
# docstring lists the routes it does not see (a child process other than k6, among them).
#
# The capability packages' tests, each skip listed with its reason.
capabilities-test:
    uv --directory components/capabilities run --group dev \
        python -m pytest hardline/tests matrix/tests ix/tests ix-cosmic-ray/tests \
        recon/tests dao/tests gnx/tests _testing \
        -q -rs --strict-skips

# The docsite: svelte-kit sync + svelte-check + tsc --noEmit.
docs-check:
    cd docs/experience && bun run check

# Secret scan over staged changes — fast; blocks a commit that stages a secret.
secrets:
    gitleaks protect --staged --no-banner --redact

# Full-history secret scan — run in CI and on demand.
secrets-all:
    gitleaks detect --no-banner --redact

# osv-scanner reads both lockfiles and asks the OSV database (api.osv.dev, so it needs the
# network) which locked versions have a published vulnerability: GitHub's advisories, PyPA's
# and npm's. Every finding fails, printed with the version that fixes it and the command that
# applies the fix, unless audit-allow.toml accepts it, with a reason, until a date. An expired
# entry fails too. CI runs it on every push and pull request, and weekly against main
# (.github/workflows/audit.yml), so an advisory published against an unchanged lock is caught.
#
# Every locked dependency with a known vulnerability, unless accepted until a date.
audit:
    uv run --no-project --python 3.12 python harness/audit.py --allow audit-allow.toml \
        components/capabilities/uv.lock docs/experience/bun.lock

# zizmor's audits of every workflow and of dependabot.yml: template injection, credentials left
# in a checkout, permissions wider than a job needs, risky triggers. Offline unless GH_TOKEN is
# set; the weekly scan sets it, which adds the audits that ask GitHub, such as a pinned action
# with a known vulnerability or a SHA that is no commit of the action's repository. A finding
# that is not real is ignored on its line (`# zizmor: ignore[<audit>]`), the reason beside it.
#
# The GitHub Actions workflows and Dependabot config under zizmor's audits.
workflows-lint:
    zizmor .github

# Validate and plan every experiment in the lab. Nothing runs: this checks that each
# experiment is well-formed against the installed genres and types and that the installed
# CLI resolves them through its entry points. A run of catalog-routing starts real agent
# sessions and spends money, and one of mutation/recon-items runs recon's suite on 100
# mutants for an hour or more, so neither is ever part of a gate. A mutation experiment's
# plan says when its selection map is to be made (lab/README.md); that is no failure here.
lab:
    uv --project components/capabilities run ix validate lab/catalog-routing
    uv --project components/capabilities run ix plan lab/catalog-routing
    uv --project components/capabilities run ix validate lab/mutation/recon-items
    uv --project components/capabilities run ix plan lab/mutation/recon-items

# Every capability, built as the wheel a user installs and installed ALONE into a fresh venv
# from only its own declared dependencies (the `uv tool install` / `uvx` path), then driven
# through a real smoke test outside the repository.
#
# `just ci` runs inside the workspace, where the dev group installs every package and the
# UNION of their dependencies, and imports each from its checkout. So an under-declared
# dependency, an entry point the wheel's metadata lacks, or a file the wheel leaves out is
# invisible to every other gate. `--help` sees only what the CLI imports at start; a command
# reaches what a user's first use does. No package has extras, so each install is the plain
# one, and it carries every runtime and telemetry: a check that builds each runtime with the
# OTEL_* variables set, and expects no warning, fails on one an install lacks.
#
#   hardline  `models` and `check` of a registry with a local and a hosted row; `complete` of
#             a row on the mock backend, a real call through the runtime that calls no model
#   matrix    `check` and `plan` of a config with a mock agent and an agent step; `check` of
#             one with every runtime it ships (claude-sdk, pydantic-ai on the mock model
#             runtime), asked for OTLP export; a `run` of a model step on the mock model
#             runtime, read back from the store; `check` of a config naming its hardline
#             runtime, asked for OTLP export, and a `run` of a model step on hardline's mock
#             backend, its record read back from the store
#   ix        `validate`, `plan` and a dry run of examples/harness-integrity; `plan` of an
#             agent session on claude-sdk, asked for console export; an exploratory `run` of a
#             model-call experiment on a hardline row of the mock backend
#   recon     a survey of a cli collector, then a query of the timestamp it collected, as
#             a TIMESTAMP WITH TIME ZONE (which needs pytz)
#   gnx       `--help`, and the plugins it carries
#   dao       `--help`: its commands read a project
#
# ix depends on this repository's matrix, never PyPI's unrelated `matrix`: its venv is given
# matrix's wheel, hardline's and gnx's beside its own, so those dependencies are this repository's and
# ix's other imports are still held to what ix declares. Each venv is Python 3.12, the floor the packages
# declare, and HOME is a fresh directory, so no user config reaches a command.
#
# Every capability installed alone from its wheel, then driven through a smoke test.
# Every component but dao depends on gnx, matrix on hardline and ix on matrix: PyPI has unrelated
# packages of those names, so each is installed with this repository's wheels of what it depends on.
capabilities-standalone:
    #!/usr/bin/env bash
    set -uo pipefail
    tmp="$(mktemp -d)"; trap 'rip "$tmp" 2>/dev/null || true' EXIT
    source harness/smoke.sh
    packages=(hardline matrix ix ix-cosmic-ray recon gnx dao)
    for p in "${packages[@]}"; do
      uv build --quiet --directory components/capabilities --package "$p" --wheel --out-dir "$tmp/dist" \
        || { echo "  the $p wheel did not build"; exit 1; }
    done
    fail=0
    for p in "${packages[@]}"; do
      work="$tmp/$p"; mkdir -p "$work/home"
      wheels=("$tmp/dist/${p//-/_}"-*.whl)
      case "$p" in
        hardline | recon) wheels+=("$tmp/dist"/gnx-*.whl) ;;
        matrix) wheels+=("$tmp/dist"/gnx-*.whl "$tmp/dist"/hardline-*.whl) ;;
        ix) wheels+=("$tmp/dist"/gnx-*.whl "$tmp/dist"/matrix-*.whl "$tmp/dist"/hardline-*.whl) ;;
        ix-cosmic-ray)
          wheels+=("$tmp/dist"/gnx-*.whl "$tmp/dist"/ix-*.whl "$tmp/dist"/matrix-*.whl \
            "$tmp/dist"/hardline-*.whl) ;;
      esac
      # Not under `if`: there bash ignores the subshell's `set -e`, and a failed step goes on.
      ( set -euo pipefail
        uv venv --quiet --python 3.12 "$work/venv"
        uv pip install --quiet --python "$work/venv/bin/python" "${wheels[@]}"
        cd "$work"; export HOME="$work/home" PATH="$work/venv/bin:$PATH"
        "smoke_$p" ) > "$work/log" 2>&1
      if [ $? -eq 0 ]; then
        echo "  $p standalone OK"
      else
        cat "$work/log"
        echo "  $p standalone FAIL: installed alone from its wheel, it does not work (above)"; fail=1
      fi
    done
    exit $fail

# gnx-sdk, the one distribution gnx publishes (components/capabilities/_sdk/README.md): every
# member's modules, scripts and entry points in one wheel. Its pyproject.toml, LICENSE and src/
# links are written by _sdk/sdk.py from the members' pyproject.toml files.
#
# Write gnx-sdk's files from the members as they are now.
sdk-write:
    uv --directory components/capabilities run python _sdk/sdk.py write

# gnx-sdk's files are what sdk.py writes from the members as they are now.
sdk-check:
    uv --directory components/capabilities run python _sdk/sdk.py check

# gnx-sdk's wheel is built from its sdist (`uv build`, the release's path), and every member's
# as `capabilities-standalone` builds it. The gnx-sdk wheel must hold exactly the members'
# files, byte for byte, outside .dist-info, and exactly their entry points, scripts included.
# With DIST, the gnx-sdk wheel checked is the one there (the release's), not a fresh one.
#
# gnx-sdk's wheel is the union of the members' wheels.
sdk-build dist="":
    #!/usr/bin/env bash
    set -euo pipefail
    tmp="$(mktemp -d)"; trap 'rip "$tmp" 2>/dev/null || true' EXIT
    dist='{{dist}}'
    uv build --quiet --directory components/capabilities --all-packages --wheel --out-dir "$tmp/all"
    if [ -z "$dist" ]; then uv build --quiet --directory components/capabilities/_sdk --out-dir "$tmp/sdk"; fi
    cp "${dist:-$tmp/sdk}"/gnx_sdk-*.whl "$tmp/all/"
    uv --directory components/capabilities run python _sdk/sdk.py compare "$tmp/all"

# The gnx-sdk wheel installed alone into a fresh Python 3.12 venv, from its own declared
# dependencies, as `uv tool install gnx-sdk` would, twice: with no extra, and with `[all]`.
# Each time, each module it installs comes from it and from no other distribution, the
# registry loads every installed extension without a failure, and each command is driven
# through the smoke test `capabilities-standalone` drives it through (harness/smoke.sh), every
# one in a directory and a HOME of its own. With no extra, what needs one must fail and name
# it, and everything else must work. Last, a third party's extension that depends on gnx-sdk is
# installed beside it and must register. With DIST, the wheel is the one there (the
# release's), not a fresh one.
#
# gnx-sdk installed alone from its wheel, bare and with every extra, then every command driven through a smoke test.
sdk-standalone dist="":
    #!/usr/bin/env bash
    set -uo pipefail
    tmp="$(mktemp -d)"; trap 'rip "$tmp" 2>/dev/null || true' EXIT
    source harness/smoke.sh
    dist='{{dist}}'
    if [ -z "$dist" ]; then dist="$tmp/dist"; uv build --quiet --directory components/capabilities/_sdk --out-dir "$dist" || exit 1; fi
    wheel=("$dist"/gnx_sdk-*.whl)
    fail=0
    # ix-cosmic-ray's smoke installs pytest into the one venv, so it runs last: no other
    # component's smoke then passes on a dependency gnx-sdk does not declare.
    smokes="$(compgen -A function smoke_ | grep -vx smoke_ix-cosmic-ray) smoke_ix-cosmic-ray extension_beside"
    for extras in "" all; do
      as="gnx-sdk${extras:+[$extras]}"; root="$tmp/${extras:-bare}"; mkdir -p "$root"
      uv venv --quiet --python 3.12 "$root/venv" \
        && uv pip install --quiet --python "$root/venv/bin/python" "gnx-sdk${extras:+[$extras]} @ file://$(cd "$(dirname "${wheel[0]}")" && pwd)/$(basename "${wheel[0]}")" || exit 1
      "$root/venv/bin/python" -I components/capabilities/_sdk/sdk.py installed || exit 1
      echo "  $as: $(uv pip list --python "$root/venv/bin/python" 2>/dev/null | tail -n +3 | wc -l | tr -d ' ') packages"
      for smoke in $smokes; do
        p="${smoke#smoke_}"; work="$root/$p"; mkdir -p "$work/home"; ln -s "$root/venv" "$work/venv"
        # Not under `if`: there bash ignores the subshell's `set -e`, and a failed step goes on.
        ( set -euo pipefail
          cd "$work"; export HOME="$work/home" PATH="$work/venv/bin:$PATH" SMOKE_EXTRAS="$extras"
          "$smoke" ) > "$work/log" 2>&1
        if [ $? -eq 0 ]; then
          echo "  $p from $as OK"
        else
          cat "$work/log"; echo "  $p from $as FAIL (above)"; fail=1
        fi
      done
    done
    exit $fail
