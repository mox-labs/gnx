# Changelog — gnx-sdk

One entry per release of `gnx-sdk`. An entry names the version of each package the release
holds; what changed in a package is in that package's own changelog, under that version.

## 0.1.0 — 2026-12-20

A lighter install: 90 packages and about 146 MB, where 0.0.2 installed 117 and about 706 MB.

- Two parts are now extras. `gnx-sdk[claude]` brings the Claude Agent SDK, for agent sessions
  on the `claude-sdk` runtime in matrix and ix. `gnx-sdk[documents]` brings markitdown, for
  recon reading web pages, PDFs and Office files. `gnx-sdk[all]` brings both, and is what
  0.0.2 installed.
- Everything else works from `gnx-sdk` alone: every guide, every first example, dao,
  hardline, matrix and ix on the `pydantic-ai`, `hardline` and `mock` runtimes, recon's
  collectors and SQL. A command that needs a missing extra fails and gives the install line
  as its `fix`.
- **Extensions.** A package that adds a collector, a sensor, a runtime or any other extension
  depends on `gnx-sdk` and registers at the `gnx.extensions` entry-point group, renamed from
  `matrix.extensions` with no alias. Before 1.0 a minor release of `gnx-sdk` may break the
  extension contracts and a patch release does not, so an extension bounds it `>=0.1,<0.2`.
  This release is 0.1.0 for that reason.
- **What every component shares is imported from `gnx`**: the registry an extension registers in,
  type URLs, typed config, `Problem`, `ConfigError`. matrix no longer exports them, and an extension
  written against 0.0.2 that imported `matrix.Registry` changes that line; one whose
  `register(registry)` imports nothing needs no edit, but for `registry.register_payload(kind,
  Model)`, which is `registry.register("payload-type", kind, Model)`.
- **Upgrading from 0.0.2:** install `gnx-sdk[all]` to keep what you had.

Holds gnx 0.4.0, matrix 0.14.0, hardline 0.5.0, ix 0.13.0, ix-cosmic-ray 0.2.3, recon 0.23.0,
dao 0.2.0.

## 0.0.2 — 2026-12-14

Agent onboarding, and a security fix in hardline and matrix.

- `uvx gnx-sdk` now runs: with no arguments it prints the guide an agent starts from, which
  says what each tool is for and is not for, what needs the person's yes, and which one guide
  to read next. `uvx gnx-sdk <tool> ...` runs a tool.
- Every tool's `--skill` leads with a first result that needs no network and no key, and
  names `gnx-sdk` as the install. `dao --skill` is new.
- Security: hardline no longer prints a key or a URL password it refuses, and hardline and
  matrix mask the `user:password@` part of a URL wherever they show one.
- Holds matrix 0.12.0, hardline 0.4.0, ix 0.11.0, ix-cosmic-ray 0.2.1,
  recon 0.21.0, dao 0.2.0 and gnx 0.3.0.

## 0.0.1 — 2026-12-14

The first release: every gnx capability as one distribution on PyPI. Before it, each package
installed from this repository at its own tag.

- Installs the commands `gnx`, `ix`, `recon`, `matrix`, `hardline` and `dao`, and the library
  `ix_cosmic_ray`: seven import packages. Import names are unchanged, but for `matrix_hardline`,
  which is gone: the hardline model runtime is one of matrix's built-ins from matrix 0.11.0
  (`type: hardline`; matrix's changelog has the migration).
- `gnx <tool>` runs each tool exactly as its own command does.
- Every tool's `--version` and `__version__` is gnx-sdk's; `gnx --version` names the distribution.
- No extras: every runtime, collector and telemetry exporter is installed.
- Cannot share an environment with the unrelated PyPI projects named `matrix`, `ix`, `recon`,
  `hardline`, `dao` or `gnx`.

| Package | Version | Changelog |
|---|---|---|
| matrix | 0.11.0 | [matrix/CHANGELOG.md](../matrix/CHANGELOG.md) |
| hardline | 0.3.2 | [hardline/CHANGELOG.md](../hardline/CHANGELOG.md) |
| ix | 0.10.0 | [ix/CHANGELOG.md](../ix/CHANGELOG.md) |
| ix-cosmic-ray | 0.2.0 | [ix-cosmic-ray/CHANGELOG.md](../ix-cosmic-ray/CHANGELOG.md) |
| recon | 0.20.0 | [recon/CHANGELOG.md](../recon/CHANGELOG.md) |
| dao | 0.1.1 | [dao/CHANGELOG.md](../dao/CHANGELOG.md) |
| gnx | 0.2.0 | [gnx/CHANGELOG.md](../gnx/CHANGELOG.md) |
