# Changelog — dao

## 0.2.0 — 2026-12-14

### Added

- **`dao --skill` prints a guide for an agent**: what dao audits and what it does not, how to
  read a report, every term the report uses, what makes each part PRESENT, the exit codes, and
  what an agent asks the person before it edits anything.

### Changed

- **Every gap in `dao check` comes with a `fix:`**: the file to change, what to put there, and
  the words the check reads for. In the library, `Coverage.gaps` holds `Gap(problem, fix)`
  where it held strings.
- **`dao check` prints one block per part, not a table**, so it reads at 80 columns, and each
  verdict line says which parts are absent and which partial where it said "missing" for both.
- **No study code or run id reaches a reader**: `check`, `check -v`, `spec --findings` and
  `policy` say in words what they cited by private identifier.
- **`dao spec` lists all eleven parts.** It listed ten: part #11, the one conditional part, was
  left out.
- **`dao figures` needs `--corpus <dir>`.** There is no default path; without the option it
  says what a corpus is and exits 2 (a usage error), where it reported no catalog and exited 1.
- **`dao --help` says what is audited, what is not, and what each exit code means.** The exit
  codes of `dao check` are unchanged: 1 while the council floor is incomplete.

## 0.1.1 — 2026-12-14

### Changed

- **`gnx dao` runs this command line** (2026-12-11): dao declares it in the `gnx.commands`
  entry-point group, with the `dao` script's value; `dao` is unchanged.

## 0.1.0 — 2026-11-07

The first version. It has been in this repository since 2026-08-18.

### What it holds

- `dao check <project>`: audits `.claude/` and `CLAUDE.md` against the eleven parts of the dao
  spec and reports each as PRESENT, PARTIAL or ABSENT, never a score. Exits 1 while the
  council floor is incomplete.
- `dao spec`: the eleven parts, with `--findings` for the research finding behind each.
- `dao policy`: the audit's thresholds, as a declared map.
- `dao figures`: the grounded domains of a local corpus catalog, saying which are only
  gathered, not distilled.

### Changed since it arrived

- **The help text and the package description say what ships: an audit** (2026-11-07). They
  said dao would "stand up and audit" an organization; nothing in the package stands one up.
- **A copy of the repository's LICENSE ships in the package** (2026-11-07), so a wheel built
  from this directory alone carries it.
- **Out-of-family verification is recorded, not ranked** (2026-08-21). The audit had described
  an out-of-family gate as the stronger kind, which the research has not measured.
  `GateVerdict.out_of_family` travels with a verdict as a record, and the gate check accepts an
  out-of-family anchor or an honest cold re-read label alike.
- **pydantic is a declared dependency** (2026-10-09), and the `dev` extra is gone (2026-10-23):
  the test tools come from the workspace's dev group.
