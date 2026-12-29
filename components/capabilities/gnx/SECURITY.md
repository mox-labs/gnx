# Security — gnx

gnx reads a catalog and writes a plugin tree, and runs the commands installed packages declare
to it. When asked and approved, it installs a plugin in Claude Code. Of its own it runs no model, opens no socket, and holds no credential. Its security
surface is **what it writes, where, and on whose say-so** — and the output it writes is a
directory that other people install and execute — and **which package's code it runs**: a
`gnx <name>` (boundary 4), and the extensions each component loads through it (boundary 5) — and
what `gnx plugin install` changes on a person's machine (boundary 7).

Audience: anyone running `gnx build` or `gnx plugin install`, anyone reviewing a `bundles.yaml` change, and anyone
installing a package beside gnx or a component built on it.

## Blast radius

`gnx build` writes `plugins/` and `.claude-plugin/marketplace.json` under the repository
root. Nothing else. It executes nothing it reads.

`gnx plugin install` writes one folder, `gnx/marketplace` in the person's data directory
(`XDG_DATA_HOME`, else `~/.local/share`), and changes Claude Code's settings through Claude Code.
Under `uvx` it also installs gnx-sdk, through uv. `gnx plugin list` and `gnx plugin check` change
nothing.

But the output is a **plugin tree that other people install**, so a defect here is a supply
problem for them, not a correctness problem for you. That is the asymmetry worth keeping in
mind: gnx's blast radius is downstream of gnx.

## Trust boundaries

### 1. `bundles.yaml` → what gets published

The bundling declaration decides which components land in which plugin, and the projector
copies whatever it names. **A `bundles.yaml` change is a publishing decision**, and it is the
one file in the repository where a one-line edit changes what a stranger installs.

What constrains it: `gnx build --check` is a commit gate, so the committed projection cannot
silently diverge from `components/`. A component added to a bundle shows up as a projection
diff in the same commit.

What does not: nothing validates that a component *should* be published. There is no
maturity gate on projection — `bundles.yaml` is trusted completely. Its schema is checked: a name
in it is lowercase letters, digits and hyphens, so none is an option of a command or a path. The
`path` of a skill a package carries is relative and has no `..`, so it names something in that package;
a link inside the package is followed.

### 2. Component content → the plugin tree

Component bodies are copied, not interpreted. gnx does not execute skills, agents, or scripts
it projects, and does not evaluate templates in them. A malicious component is copied
faithfully and becomes a malicious plugin — gnx is a conduit here and does not pretend to be
a filter.

`scripts/` inside a projected component is copied with its mode bits. An executable script in
a component is an executable script in the installed plugin.

### 3. The write path

`gnx build` stages into a temporary directory and swaps atomically, so an interrupted build
cannot leave a half-written plugin tree that someone then installs. It also **prunes**: a
plugin removed from `bundles.yaml` has its directory deleted rather than left behind as a
stale install target — a stale plugin directory is worse than a missing one, because it still
resolves.

Paths derive from bundle names and component directory names, both from the repository. gnx
does not accept an output path from the environment or a flag.

### 4. An installed package → a gnx command

Any distribution installed in gnx's environment can add `gnx <name>` by declaring it in the
`gnx.commands` entry-point group. Invoking that name imports and runs the distribution's code,
with the caller's privileges, as running its own executable would. **An installed package is
trusted as much as its own executable**; gnx widens nothing here, since the package's code
already runs whenever anything in the environment imports it.

What gnx checks:
- **gnx's own command names are reserved.** A package that declares `list`, `build` or any
  later command of gnx's own is refused, that declaration alone. gnx's own command keeps
  running, so no installed package can take over or disable `gnx build` through metadata.
  The refusal is listed in `gnx --help` and `gnx --skill` with the package's name.
- **A name two packages declare is refused for both** and reported with both, so which code
  runs never depends on install order.
- **Listing reads metadata only.** `gnx --help`, `gnx --skill` and `gnx --version` import no
  package's code.
- **A declaration that does not import** is reported with its distribution.
- **A name that is not a plain one is never shown.** A command's name and its distribution's
  name are text the distribution chose, and `gnx --help` and `gnx --skill` put them in front
  of an agent before any of its code runs. A name outside letters, digits, `.`, `_` and `-`,
  or a value that is no `module:attribute`, is refused and listed as `(unreadable)`; so is a distribution whose entry points cannot be
  read, which stops no other command.

What gnx does not check: who published a declaring distribution, whether its command does what
its name suggests, or whether a name is one the user expected. A package can declare a name
that shadows nothing and looks like a familiar tool's. A second distribution of the same name
earlier on `sys.path` replaces the first, as it does for every reader of installed metadata.

### 5. An installed package → an extension of a component

Any installed distribution can register extensions through the `gnx.extensions` entry-point group.
A component's session imports each one that declares a point it reads, with the caller's
privileges. **Installing a package is trusting it.** The names are read from metadata, so an
extension of another component's points is not imported.

What gnx checks, before it imports one:

An extension's origin, which owns its namespace, is its top-level package, accepted only when
the installed metadata shows the declaring distribution alone installs that package. The check
is bound to the file an import of the package would run: the declaring distribution's record
must list that file, directly where the distribution is installed, or its plain `.pth` must
list the directory holding it. It stops one installed package from registering under another's
name by pointing its entry point into it, by recording other files under its name, or by
shadowing it from a nested directory. A package whose name is not lowercase is refused, since
its origin would be another package's, and the declaring distribution is matched by its name as
its metadata spells it.

It does not make an installed package safe, and three things remain. A distribution that
records the very file another installed (it overwrote it, or says it did) leaves that package
with two installers, and its extensions refused: a denial, not a takeover. A distribution whose
plain `.pth` lists a directory holding a copy of an editable package, ahead of the real one on
the path, is taken for that package's installer, because its copy is what every import in the
process already runs. And an import hook (`sys.meta_path`) can answer for any name; the check
reads what the import system reports and does not look behind it.

Once a component builds from its registry it is closed: nothing registers in it after that, an
extension that kept a reference to it included.

### 6. A document a component reads → its config

`gnx.files` parses YAML and markdown frontmatter with `yaml.safe_load`, which builds no object and
runs no code. A document larger than memory, or one built to expand, is not bounded here.

### 7. `gnx plugin` → Claude Code and the person's machine

**Installing a plugin is trusting it.** Its skills and agents become instructions in the person's
later sessions, with whatever those sessions may do, until it is removed. What it holds is what the
installed gnx package holds: nothing is fetched, so trusting it adds nothing to having installed
gnx-sdk, but that its text now reaches an agent unasked.

What gnx does:
- **It changes nothing before a yes.** Every step is shown first, with its exact command where it is
  one. The question is asked only of a person at a terminal, and its default is no. Anywhere else gnx
  shows the steps and exits 12.
- **It carries out what was shown.** `--approve` takes an id made from the steps as they were shown. If
  the steps are different by then, gnx shows the new ones and stops, as it does when they change while
  a person at a terminal is thinking. Under `uvx` the command to run next names this release.
- **It drives Claude Code and uv, and writes none of their files.** Each command is an argument list,
  never a shell line, with nothing on stdin. The plugin's name is one the manifest has, the scope one
  of three, the folder gnx's own.
- **It touches no folder it did not make.** The folder has a mark, `.made-by-gnx`. One without it, or
  a link, is refused, and that is looked at again just before the folder is replaced. A new one is written
  beside it and swapped in; whatever stops the swap, the old one is put back.
- **It takes no marketplace's name.** If Claude Code has a `gnx-local` from anywhere else, gnx says from
  where and stops.
- **uv is run for one thing**: under `uvx`, `uv tool install gnx-sdk==<this version>`, which fetches
  that release from the package index the person's uv is set to. gnx fetches no installer, and refuses
  when gnx-sdk is installed already, so that install is not replaced.

What gnx does not do: an id proves that the steps were shown, not to whom, so an agent that passes it on
without asking has approved for the person. `claude` is whatever `PATH` finds, and `uv` what `UV` names, which uv sets for
what it runs. A command a plugin needs is looked for by name: an unrelated or hostile program of that
name passes the check, as it would be what an agent runs. Anything that can write the person's files
can change the folder, as it can Claude Code's own; `check` reports the difference when it is run. A link
in place of a directory above the folder is followed: people do keep their data directory elsewhere.

## Why the projection is committed at all

Claude Code has **no install-time build hook** — hooks are session-lifecycle only. Nothing can
run at install time to build a plugin from source, so the built form has to be in the
repository before publish.

That is a platform constraint, not a preference, and it is the reason the drift check exists:
generated output that is committed will drift from its source unless something fails when it
does.

## Findings

None. No security-relevant defect was found in gnx during the 2026-08 pass.

## Not covered

- gnx does not sign or verify anything it publishes. There is no attestation on a projected
  plugin, and no way for an installer to check that `plugins/` was produced by `gnx build`
  from the committed `components/` rather than edited by hand.
- No maturity or review gate stands between a component and publication.
- `gnx list` and `gnx build` read every component body; a pathological file (enormous, or a
  symlink loop) is a denial-of-service against the build, not against a consumer.

## Reporting

Report a vulnerability privately, through GitHub's private vulnerability reporting: see the
repository's [SECURITY.md](../../../SECURITY.md). Do not open a public issue for one.
