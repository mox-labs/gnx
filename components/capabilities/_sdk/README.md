# gnx-sdk

Every gnx capability in one Python distribution: matrix, ix, recon, hardline, dao, the gnx
catalog CLI, and the library ix-cosmic-ray.

Working with a coding agent? Have it run this, with nothing installed, and it prints what each
tool is for, how to choose one with you, and how to begin:

```
uvx gnx-sdk
```

To install:

```
uv tool install gnx-sdk      # the commands: matrix, ix, recon, hardline, dao, gnx
uv add gnx-sdk               # the libraries, in a project
```

Each package keeps its own import name (`import matrix`, `import ix`, ...), so code written
against a package from a clone of [gnx](https://github.com/mox-labs/gnx) runs unchanged.
Two parts are extras, because together they are six sevenths of the full install:

| Extra | Brings | Needed for |
|---|---|---|
| `gnx-sdk[claude]` | `claude-agent-sdk`, with its Claude Code binary | agent sessions on the `claude-sdk` runtime, in matrix and ix |
| `gnx-sdk[documents]` | `markitdown` and its format libraries | recon's `response_format: document` and `$markitdown` (web pages, PDF, Office files) |
| `gnx-sdk[all]` | both | |

Everything else works from `gnx-sdk` alone. A command that needs a missing extra fails with
the install line as its `fix`.

PyPI has unrelated projects named `matrix`, `ix`, `recon`, `hardline`, `dao` and `gnx`, so
these packages are never published under their own names. Install gnx-sdk instead of them,
never beside them: the extensions of a module two distributions install are refused by
gnx's registry.

## How it is made

This directory is not a workspace member, and nothing installs it into the workspace's venv,
which has the members already. Everything here but `README.md`, `CHANGELOG.md`, `build-constraints.txt` and `sdk.py` is
written by `sdk.py` from the members' `pyproject.toml` files, and `sdk-check` fails on any
other file here, so nothing hatchling would read (a `hatch.toml`, a build hook) can change the
wheel unseen:

- `pyproject.toml`: the union of the members' third-party dependencies (bounds that point the
  same way intersected; a marker, a URL or a clashing pin fails; bounds that allow no version
  fail `sdk-standalone`), scripts and entry-point
  groups (a name declared twice in a group fails), and the members' include patterns.
- `src/<package>`: a symlink to each member's `src/<package>`. hatchling follows them, so the
  sdist holds the files themselves, and the wheel is built from the sdist. A Windows checkout
  needs symlink support (`git config core.symlinks true`, with Developer Mode on).
- `LICENSE`: a copy of the repository's.

The name, version and description are the constants at the top of `sdk.py`. From the
repository root:

| Recipe | What it does |
|---|---|
| `just sdk-write` | write the files above from the members |
| `just sdk-check` | fail when they differ from what `sdk.py` writes (part of `just check`) |
| `just sdk-build [DIR]` | gnx-sdk's wheel holds exactly the members' files, byte for byte, and their entry points, and requires what they require (part of `just ci`) |
| `just sdk-standalone [DIR]` | gnx-sdk's wheel installed alone into a fresh venv, its modules from it alone, every installed extension loaded in the registry without a failure, and every command through the smoke test `capabilities-standalone` uses (part of `just ci`) |

With `DIR`, the last two check the gnx-sdk wheel already built there, as the release does.

## Releasing

One tag releases one version. Pushing `gnx-sdk-v<version>` runs
`.github/workflows/release.yml`:

1. Set `VERSION` in `sdk.py` and run `just sdk-write`. Give `CHANGELOG.md` its entry for the
   version, dated, with the version of each package it holds. Merge to `main` and wait for
   `ci` to pass there.
2. Tag the merge commit and push the tag:
   `git tag gnx-sdk-v<version> <commit> && git push origin gnx-sdk-v<version>`.
3. The workflow refuses a tag that does not match the generated `pyproject.toml`'s version,
   that is not on `main`, that has no released changelog entry, or whose commit `ci` did not
   pass on. It builds the sdist and the wheel from the sdist, with the build backend pinned by
   hash (`build-constraints.txt`), and stores them. A second job runs `sdk-check`, `sdk-build`
   and `sdk-standalone` on a copy. The stored files are then given GitHub build provenance and
   published to TestPyPI, then to PyPI; each of those jobs checks them against the digests the
   build job stated.

`build-constraints.txt` is refreshed by hand, with versions at least a week old:

```
echo hatchling | uv pip compile - --generate-hashes --python-version 3.12 \
    --exclude-newer <a week ago> -o components/capabilities/_sdk/build-constraints.txt
```

### Before the first release

The workflow's own checks are in a file that a pushed tag carries with it: someone who can
push a tag can push one whose copy of the workflow checks nothing. What keeps a run that was
not meant to publish from publishing is these repository settings, made in this order, all
before a trusted publisher is added on PyPI:

1. A tag ruleset on `gnx-sdk-v*`: only an organization admin creates, updates or deletes such a tag.
2. The environments `testpypi` and `pypi`, each deployable only from tags `gnx-sdk-v*`, with
   a required reviewer on `pypi`. An environment a workflow names that does not exist is
   created with no rules, so these come before the publishers.
3. A branch ruleset on `main`: no direct push, and `ci`'s `gate` required.
4. A pending trusted publisher on PyPI and on TestPyPI, every field filled. With the
   environment left blank, any job of `release.yml` could publish.

| Field | PyPI | TestPyPI |
|---|---|---|
| PyPI project name | `gnx-sdk` | `gnx-sdk` |
| Owner | `mox-labs` | `mox-labs` |
| Repository name | `gnx` | `gnx` |
| Workflow name | `release.yml` | `release.yml` |
| Environment name | `pypi` | `testpypi` |

An account that administers the repository can still change these settings and publish; only
a second person as the required reviewer covers that.

**Attestations.** Each release carries GitHub build provenance
(`gh attestation verify <file> --repo mox-labs/gnx`). PEP 740 attestations on PyPI are not
made yet: `uv publish` uploads attestation files it finds beside the distributions but makes
none, and no signer has been verified for this workflow.
