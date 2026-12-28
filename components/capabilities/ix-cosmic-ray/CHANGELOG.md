# Changelog — ix-cosmic-ray

## 0.2.3 — 2026-12-24

- Requires ix 0.13 and gnx 0.4, whose registry it registers with. Nothing else changed.

## 0.2.2 — 2026-12-18

- Registers at `gnx.extensions`, the new name of the `matrix.extensions` group.
- Requires ix 0.12.

## 0.2.1 — 2026-12-14

### Changed

- Requires ix 0.11. Nothing else changed.

## 0.2.0 — 2026-12-14

### Changed

- Its entry point is named `ix_cosmic_ray.ix.mutant-source`, as matrix 0.11.0 requires.
- `__version__` is the version of the distribution that installs it (`gnx-sdk`'s from its wheel).
- `CONTRACT.md` names the cosmic-ray minor the package pins, 8.9, where it said 8.7.
- Depends on `ix>=0.10,<0.11`.

## 0.1.0 — 2026-11-07

The first release: cosmic-ray's mutation operators as a mutant source at ix 0.9's `ix.mutant-source`
point (owner rulings Q-MUT-G and HO1 (c′), 2026-11-06). ix depends on no mutant source; this package
is the one to install for `ix mutants sample`.

### Added

- **`ix-cosmic-ray.v1.mutant-source`**: every argument-free cosmic-ray operator over the whole file,
  each mutant keyed `<operator>:<occurrence>`, its span the mutated node's (widened where an operator
  rewrote more), and every occurrence an operator raised on counted with its reason.
- **cosmic-ray 8.7 as a generator library only**: `operator_names`, `get_operator`,
  `Operator.mutation_positions`, `ast_nodes`, `get_ast` and `mutate_code`. Its `init`, work
  database, runner and distributors are not used.
- **The registration imports no cosmic-ray**, so a session that asks only which sources are installed
  (`ix plan`) loads none of its dependencies.

### Documentation

- `docs/explanation/overview.md` explains the source and what it gives an agent; `SECURITY.md`
  has a Reporting section that points to the repository's private vulnerability reporting.
