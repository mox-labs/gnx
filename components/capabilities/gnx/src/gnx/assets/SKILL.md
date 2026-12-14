---
name: gnx
description: One command line for every gnx component installed beside it. Use to find which component commands are installed, reach each one as `gnx <command>`, and read each one's own guide with `gnx <command> --skill`; and, inside a clone of the gnx repository, to list the catalog's components and project them into Claude Code plugins.
---

# gnx

`gnx` is a command line composed from what is installed. Each installed distribution that
declares a command in the `gnx.commands` entry-point group adds `gnx <command>`, and
`gnx <command> ...` runs exactly what that distribution's own executable runs, with the same
arguments, output, JSON documents and exit codes. gnx adds nothing to a component's command
and takes nothing away.

The commands installed here are listed at the end of this text, and by `gnx --help`.

## Learn a component

```bash
gnx <command> --skill    # the component's own guide, where it has one
gnx <command> --help     # its subcommands and options
```

Read a component's guide before writing its config: it matches the installed version. A
component without `--skill` answers with a usage error; its `--help` is then the guide.

## gnx's own commands

These need a clone of the gnx repository, and run from its root:

```bash
gnx list                 # the catalog's components: kind, type URL, what each provides
gnx list --json          # {"schema": "gnx.v1.components", "components": [...], "warnings": [...]}
gnx build --check        # exit 1 when plugins/ differs from a fresh projection of components/
gnx build                # write plugins/ and .claude-plugin/marketplace.json
```

In `list --json`, each component is `{"kind", "type_url", "provides", "requires", "path"}`, and
each warning is a problem record: a component whose declared kind disagrees with its directory.

## When gnx itself fails

A failure of gnx's own, as against one a component reports, prints the `gnx.v1.error`
envelope on stderr: one JSON line when `--json` is among the arguments, in the shape every
capability CLI in gnx shares. Its `fix` is the next step.

| Exit | Kind | Meaning |
|---|---|---|
| 0 | ok | done |
| 1 | unknown | a failure gnx did not classify, or a defect in a component's command |
| 2 | usage | a bad command, flag or argument |
| 3 | config | `components/bundles.yaml` is missing or declares no plugins |
| 7 | conflict | two or more distributions declare one command name; gnx runs none of them |
| 10 | unloadable | a declared command does not import; the other commands still work |
| 130 | interrupted | Ctrl-C before the command finished |

A **conflict** names every distribution declaring the name; gnx never picks one. Uninstall all
but one, or run the command by its own executable. The names of gnx's own commands are
reserved: a distribution's declaration of one is refused, listed as refused at the end of this
text and in `gnx --help`, and gnx's own command runs.

Any other exit code comes from the component whose command ran, and its guide says what it
means.
