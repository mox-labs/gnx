# Changelog — gnx-sdk

One entry per release of `gnx-sdk`. An entry names the version of each package the release
holds; what changed in a package is in that package's own changelog, under that version.

## 0.0.1 — unreleased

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

| Package | Changelog |
|---|---|
| matrix | [matrix/CHANGELOG.md](../matrix/CHANGELOG.md) |
| hardline | [hardline/CHANGELOG.md](../hardline/CHANGELOG.md) |
| ix | [ix/CHANGELOG.md](../ix/CHANGELOG.md) |
| ix-cosmic-ray | [ix-cosmic-ray/CHANGELOG.md](../ix-cosmic-ray/CHANGELOG.md) |
| recon | [recon/CHANGELOG.md](../recon/CHANGELOG.md) |
| dao | [dao/CHANGELOG.md](../dao/CHANGELOG.md) |
| gnx | [gnx/CHANGELOG.md](../gnx/CHANGELOG.md) |

Each package's version is added to this table when the release is cut.
