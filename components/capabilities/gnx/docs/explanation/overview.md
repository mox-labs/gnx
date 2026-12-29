---
title: gnx
summary: The catalog CLI that projects components into Claude Code plugins, for the public marketplace and on your own machine.
kind: capability
---

# gnx

## What it is

The tool that turns the components in this repository into the plugins Claude Code installs,
and fails a commit when the two disagree. The package is also what the Python components are built
on: the registry their extensions come through, typed config, problems and errors
([library reference](../reference/library.md)). This page is about the tool.

## The problem

You edit a skill under `components/skills/`. Claude Code doesn't install from there: it installs
from `plugins/`, a copy, committed to the repository. Nothing runs at install time to rebuild
the copy, so if you forget, users install yesterday's skill. Nothing tells you either, until
someone notices the fix they were promised is not in their install.

The person who installs has a problem too. A plugin is text, and recon's tells an agent to run
`recon`, a program. Installed from two places, the two drift apart: the skill describes an option the
program does not have yet, or the program is not there at all.

## How it works

A **component** is one skill, agent or capability, in its own directory under `components/`.
It is the unit you write.

A **plugin** is what a user installs: a bundle of components. One component can ship in
several plugins, and a bundle can be re-cut without touching its components.

The **bundles file**, `components/bundles.yaml`, declares which components go in which plugin.
Adding a plugin is a data change, not a code change. An entry can also name the plugins it
**requires**, which Claude Code installs with it, and the commands it **needs**, which its text calls.
The file is inside the gnx package, linked at that path, so an installed gnx has it and the components
it names.

The **projection** is what gnx writes from those two: `plugins/` and
`.claude-plugin/marketplace.json`. One projector writes it to two places.

`gnx build` writes it into the repository, for the public marketplace `gnx`. It is committed because Claude Code has no install-time
build hook: the built form has to be in the repository before anyone installs it.

**Drift** is a committed projection that differs from a fresh build. `gnx build --check` fails
on it, and the pre-commit gate runs it.

`gnx plugin install` writes it into a folder on a person's machine, for the marketplace `gnx-local`,
from the gnx installed there. The plugins then come from the same release as the programs they call.

## Try it

From the root of a clone:

```
$ uv --project components/capabilities run gnx list
┃ kind  ┃ type_url                    ┃ provides                                                   ┃
│ Skill │ gnx.dev.v1.intent-hardening │ intent.hardening, intent.adhikarana-protocol,              │
│       │                             │ intent.triguna-halt, intent.gradient                       │
│ Skill │ gnx.dev.v1.rational-inquiry │ inquiry.inference-validity, inquiry.fallacy-gate,          │
│       │                             │ inquiry.defeat-conditions                                  │
$ uv --project components/capabilities run gnx build --check
clean — 3 plugin(s); committed projection matches components/
```

Edit a projected skill, and the same check names the file and exits 1:

```
$ echo >> components/skills/rational-inquiry/SKILL.md
$ uv --project components/capabilities run gnx build --check
drift — 1 difference(s) vs the committed projection:
  changed: rational-inquiry/skills/rational-inquiry/SKILL.md
```

`gnx build` rewrites the projection, and the commit carries both.

On any machine with gnx, after it was upgraded:

```
$ gnx plugin check
recon: installed 0.22.0 (user)
  recon: /Users/ada/.local/bin/recon
error (unmet): the plugins are not all here as they should be:
  folder: the plugins in /Users/ada/.local/share/gnx/marketplace are those of gnx-sdk 0.1.0, and this is gnx-sdk 0.2.0
fix: gnx plugin install recon --scope user
```

## What it gives an agent

| What an agent can do | Why it can trust it | The command |
|---|---|---|
| See what the catalog holds | read from the manifests on disk, with any component filed under the wrong kind's directory flagged | `gnx list` |
| Know the plugins match their sources before committing | a fresh build is compared file by file with the committed tree | `gnx build --check` |
| Rebuild the plugins without leaving a broken tree | it builds into a staging directory and swaps; a plugin no longer declared is removed | `gnx build` |
| Install a plugin for a person | every step is shown, only the steps approved are run, and a check follows | `gnx plugin install <name>` |
| Know the plugins are those of the tools beside them, and their commands reachable | the folder is compared with a fresh projection, and each command is looked for on `PATH` | `gnx plugin check` |
| Catch a link that would break once installed | every relative link in a built plugin must resolve inside that plugin | `gnx build` |

## What it does not do

- **It installs nothing unasked.** `gnx plugin install` waits for a yes, and no other command updates
  the folder.
- **It does not repair `PATH`.** When a command a plugin calls is not there, it says so and stops.
- **It builds only in this repository.** `gnx list` and `gnx build` read `./components` from the
  directory they run in. `gnx plugin` works anywhere.
- **It projects skills and agents only.** A capability's Python package is installed with `uv`;
  only a skill a package carries (recon's) is projected.
- **It does not judge what it publishes.** Whatever `bundles.yaml` names is copied as written,
  scripts included, and nothing signs the result. See [SECURITY.md](../../SECURITY.md).

## Next

- [README](../../README.md): running it, and the install line.
- `gnx --help`.
- [SECURITY.md](../../SECURITY.md): the write path, and what is not covered.
