# Changelog — gnx

## Unreleased

### Added

- **`gnx plugin list`, `gnx plugin install <name>` and `gnx plugin check [name]`**, each with `--json`,
  wherever gnx is installed. The package carries the catalog, and `install` projects it into a folder of
  the person's, which Claude Code reads as the marketplace `gnx-local`: plugins and the commands they
  call are one release. It shows what the plugin is for, its steps and how to undo them, and asks
  once. Without a terminal it changes nothing and exits 12, and `--approve <id>`, the id being that of
  the plan shown, carries out that one and no other. Under `uvx` it first installs the same gnx-sdk to stay.
  `check` says when the folder is behind the installed gnx or was changed, a plugin is disabled, or a
  command is not on `PATH`.
- **A plugin says what it requires and needs**, in `components/bundles.yaml`. `requires` names other
  plugins, projected to Claude Code's `dependencies`; `needs` names the commands its text calls.
- A validator can name the kind of problem it reports, its fix and the values allowed, by raising a
  `PydanticCustomError` whose type is one of `gnx.problems.PROBLEM_KINDS`.
- Exit codes `not_found` (4), `run_failed` (8), `unmet` (11) and `not_approved` (12).

### Changed

- **`components/bundles.yaml` is typed.** An unknown key, component, plugin or command, or a name
  declared twice, is refused, every one at once and each with a fix, and nothing is written. Such a
  build exits 3, where a missing component exited 1 and an unknown key was ignored.
- `components/bundles.yaml` is a link to the file inside the gnx package, and `gnx build` looks for
  components beside that file, so one the package does not carry fails the build.
- An `external_skills` entry names a `package` and a `path` in it, where it had a path in the
  repository.
- `plugin` is a command name of gnx's own: a package that declares it is refused, that declaration
  alone.

## 0.4.0 — 2026-12-24

gnx is what every component is built on, as well as the command line composed from them. What the
components share moved here from matrix, so a component that needs a registry no longer installs an
agent runtime.

### Added

- **`gnx.registry`, `gnx.extensions`, `gnx.installed`**: the registry every component's extensions
  come through, how installed ones are found, and which distribution installs a package. A registry
  starts with no point: each is declared by whoever it belongs to.
- **What an entry says of itself is typed data.** `add_point(..., declares=AcmeSpec)` names a
  pydantic model, `register(..., declares=AcmeSpec(...))` gives one, and `must_declare=True` makes a
  point ask every entry for it. The registry holds a declaration to its type and knows nothing of
  what it means.
- **`Entry.validated(config)`** is a config as the entry's own type, with nothing built: a caller
  asks that object what the entry would do under it.
- **`Registry.close()`.** A closed registry refuses a registration, naming the module that made it.
- **`gnx.type_urls`**, **`gnx.config`** and **`gnx.files`** (documents read as typed config; `Config`
  is the base of a config type, frozen and refusing an unknown key), **`gnx.problems`** and
  **`gnx.errors`** (the one `Problem` and the one error base, `GnxError`, that every component's
  errors derive from), and **`gnx.testing`**. Importing them loads no click, rich or YAML;
  `gnx.files` alone loads YAML.
- `CONTRACT.md`, and [the library reference](docs/reference/library.md).

### Changed

- **What the command line is written over is `gnx.commandline`**, where it was `gnx` itself:
  `gnx.components`, `gnx.commands`, `gnx.project`, `gnx.skill` and the rest are there, and `import
  gnx` loads none of them.
- **A gnx command's failure is a `CommandError`**, over `GnxError`. A problem's `source` is `""` in
  `--json` where it was `null`.
- **An extension waiting on a point is retried until nothing more loads**, where it was retried
  once: the point's owner may itself be waiting for another's.
- **A `config` type registered must refuse an unknown key** (`extra="forbid"`, as `gnx.config.Config`
  does): one that does not is refused, whichever host loads it.
- **A point the host declares itself is the host's.** An extension that declares it is refused, where
  it took the point, with a port of its own; a host leaves a component's points to that component.
- `gnx --version` and `gnx.__version__` read the distribution that installs gnx as every component
  does, and say `0+unknown` when none does.

### Fixed

In what moved from matrix 0.12:

- **A badly installed extension is said by every session**: one whose entry points cannot be read, or
  are named with no point, was left out unsaid by a registry with a scope, which every tool's is.
- **An entry never stays at a point that is gone.** When an extension was quarantined for taking
  another's name, what others had registered at its points stayed (building it was a `KeyError`), and
  what was registered at a point its owner took back was never held to the owner's port. The rest now
  load again without it.
- **A port may have attributes.** One with a property or an annotated attribute refused every class.
- **A config section that is no mapping is a problem**: `acme: []`, `false`, `0` and `''` were read as
  no settings, and one in a later file could end in a `TypeError`. A section with nothing under it
  (`acme:`) no longer undoes what an earlier file set.
- **A key written twice in a YAML mapping, and `body:` in a markdown file's frontmatter, are
  problems.** The last one won, and the text after the frontmatter took the place of `body:`.
- `Registry.add_point` declares no point outside the registry's scope.

## 0.3.1 — 2026-12-18

### Changed

- The front door (`gnx --skill`, `gnx-sdk`) names the two extras, `gnx-sdk[claude]` and
  `gnx-sdk[documents]`, and what each is needed for.

## 0.3.0 — 2026-12-14

### Changed

- **`gnx --skill` is where an agent starts.** It says what each tool is for and what it is
  the wrong tool for (`ix`, `recon`, `matrix`, `hardline`, `dao`), in one table that also
  says which are installed here and by what; how to work out with the person which one fits,
  or that none does; what needs the person's yes first (installing, writing in their project,
  the network, money, a command they have not seen); and to read the chosen tool's guide and
  do its first example. It said how gnx composes commands and listed each one only by the
  distribution that declared it, so a first reader could not tell which tool a job was for.
  `gnx list` and `gnx build`, which need a clone of the repository, are two lines at the end.
- **`gnx --help` says what each of those commands is for**, where it said "gnx-sdk's command
  line" for every one. A command from outside the family is listed by who declares it.

### Added

- **`gnx-sdk`, a second command**: gnx itself, which with no arguments prints the guide. So
  `uvx gnx-sdk` shows an agent where to start with nothing installed, and
  `uvx gnx-sdk <tool> ...` runs any tool the same way. In 0.0.1 `uvx gnx-sdk` was refused,
  no command having that name.

## 0.2.0 — 2026-12-14

### Changed

- **gnx is the command line of the components installed beside it** (2026-12-11). A
  distribution that declares a command in the `gnx.commands` entry-point group, with its
  console script's value, adds `gnx <name>`, which runs exactly as its own executable does.
  `gnx --help` lists the declared commands from metadata and imports none of them. A name two
  distributions declare is refused for both (exit 7). gnx's own command names are reserved: a
  declaration of one is refused, listed as refused in `--help` and `--skill`, and gnx's own
  command still runs. A declaration that does not import is reported with its distribution
  (exit 10), and every other command still works. A name that is not a plain one (letters,
  digits, `.`, `_`, `-`), and a distribution whose entry points cannot be read, are refused and
  listed as `(unreadable)`, their text never shown. `gnx --help` says, for each exit code, what
  to do next. ix, recon, matrix, hardline and dao declare theirs.
- **`gnx --version` names the distribution that installed gnx**, as `<distribution>
  <version>`: `gnx 0.2.0` installed alone, `gnx-sdk 0.0.1` inside the one wheel. It read the
  distribution named `gnx`, which the one wheel does not have, and printed `gnx, version 0.1.0`.
- **`gnx --skill`**: gnx's guide for an agent, ending with the commands installed here.
- **`gnx list --json`**: the components as one `gnx.v1.components` document, a misplaced
  component as a warning.
- **gnx's own failures print the `gnx.v1.error` envelope** with the workspace's agreed exit
  codes, one JSON line on stderr under `--json`. A missing or empty `components/bundles.yaml`
  is `config`, exit 3; it was exit 1. `build`'s projection problems and drift keep exit 1.
- **The package takes its siblings' layout**: domain, driven adapters, a composition root and
  the command line in `adapters/_in`, checked by `layers.json`. The script is
  `gnx.adapters._in.cli:main`; `gnx.cli` is gone. `gnx list` and `gnx build` print what they
  printed, byte for byte.
- **`gnx.__version__`** is the version of the distribution that installs gnx, as `gnx --version` is.

## 0.1.0 — 2026-11-07

The first version. It has been in this repository since 2026-08-18.

### What it holds

- `gnx list`: the components under `components/`, with each one's kind, type URL and what it
  provides, and any component whose declared kind disagrees with its directory.
- `gnx build`: projects the components into Claude Code plugins, `plugins/` and
  `.claude-plugin/marketplace.json`, as `components/bundles.yaml` declares. It builds into a
  staging directory and swaps, so an interrupted build leaves no half-written tree, and it
  removes the directory of a plugin no longer declared. Skills are copied whole, and every
  relative link in a built plugin must resolve inside that plugin.
- `gnx build --check`: exits 1 when the committed projection differs from a fresh build. It is
  a commit gate (`just projection`).

### Changed since it arrived

- **The help text and the package description say what ships** (2026-11-07): a CLI that lists
  the components and projects them into plugins. They named a registry and an agentic CLI,
  which are not built.
- **A copy of the repository's LICENSE ships in the package** (2026-11-07).
- **`gnx build` works in a linked git worktree** (2026-10-09). It staged under `.git`, which in
  a worktree is a file, and failed.
- **SECURITY.md** (2026-08-21): gnx runs no model and holds no credential, but it writes a
  plugin tree other people install, and `bundles.yaml` decides what that tree contains.
