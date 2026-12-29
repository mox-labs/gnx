# gnx's contracts

What each published surface of gnx hides, how it fails, and how far it is promised. The
[library reference](docs/reference/library.md) has every name in full.

**Stable** changes only by addition; before 1.0 a break needs a minor release whose changelog says
so and that migrates every component in this repository in the same change. **Public** may change
in a minor release, said in the changelog. The modules named here are the surface; a name that
starts with an underscore, `gnx.domain`, `gnx.adapters` and `gnx.composition` are internal.

## Registering: `gnx.registry`, `gnx.extensions`

**Stability: stable.** Pinned by `tests/test_registry.py`, and by matrix's `tests/test_contract.py`
for the signature a component is registered with.

**The decision it hides.** How extensions are found, held to what they said, and kept apart. Every
component reaches it by its methods alone (`tests/test_gnx_layering.py` holds each to that), so the
registry can be replaced with no edit outside gnx.

**Members.** `Registry`: `add_point`, `register`, `entry`, `entries`, `create`, `load`, `close`,
`points`, `failures`, `serves`. `Entry` and its `validated(config)`, `Point`, `Extension`,
`Failure`. `load_extensions`, `installed_extensions`, and the `gnx.extensions` entry-point group.

**Guarantees.**

- A registry knows no point its owner has not declared, and no point by name.
- A point's entries keep its port and declare what it asks for, or are refused naming what is wrong;
  so is a config type that lets an unknown key through.
- An extension registers all or nothing. One that fails is recorded, and the rest load. One that
  cannot be read, or is refused before it is loaded, is recorded in every session.
- An extension is imported only by a session that reads a point it declares.
- An origin keeps its own points and type URLs whatever loads first. A point whose name carries no
  package's (`component`) belongs to whoever declares it first: its owner declares it before
  anything is discovered. A point the host declared itself is the host's, whatever its name.
- After `close()` nothing is registered.

**Failure behaviour.** A refusal is a `ConfigError` with a `fix`; a name nothing registered is a
`NotFoundError` listing what is. A `fix` names no command unless the host gave the words.

## Type URLs: `gnx.type_urls`

**Stability: stable.** The grammar is slick's; a change of shape gets a new name, never a new
reading of an old one.

## Typed configuration: `gnx.config`, `gnx.files`

**Stability: public.** The decision it hides is where documents are read from and in what format.
Every problem in every document is reported at once, in one `ConfigError`, and nothing written is
dropped unsaid: a key given twice is a problem. Files are data: the safe YAML loader builds no objects
and runs no code. YAML is held by `gnx.files` alone, so a
component that reads no document loads no file format.

## Problems and errors: `gnx.problems`, `gnx.errors`

**Stability: stable.** `Problem`'s fields and the envelope `GnxError.payload` gives are those
`components/capabilities/error-envelope.json` agrees, and `PROBLEM_KINDS` its kinds. The kinds are an
open set.

## The `gnx` command

**Stability: public.** Its commands, exit codes (`gnx --help`) and `--json` documents
(`gnx.v1.components`, `gnx.v1.plugins`, `gnx.v1.plugin-install`, `gnx.v1.plugin-check`,
`gnx.v1.error`). The `gnx.commands` entry-point group, through which a package
adds a command, is stable.

`gnx plugin` hides where the plugins are projected to and how their host is driven. `list` reads the
package alone. `check` changes nothing; it runs Claude Code's own listing commands. `install` changes
nothing before a yes to the plan it showed (what the plugin is for, the steps, how to undo them), at a
terminal or as `--approve` with its id, runs the steps in order and stops at the first that fails. An id
is good for that plan alone, and how it is made may
change. The marketplace's name, `gnx-local`, is stable: it is in the settings of whoever installed from
it. How a step is worded, a problem's kind, and the schema of `bundles.yaml` may change.
