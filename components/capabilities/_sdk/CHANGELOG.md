# Changelog — gnx-sdk

One entry per release of `gnx-sdk`. An entry names the version of each package the release
holds; what changed in a package is in that package's own changelog, under that version.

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
