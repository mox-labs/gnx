# gnx

What every gnx component is built on, one command line for the components installed beside it, and
the catalog CLI.

Each installed component that declares a command adds `gnx <command>`: `gnx ix ...`,
`gnx recon ...`, and so on. `gnx <command> ...` runs exactly what the component's own
executable runs, with the same arguments, output and exit codes, so `gnx recon survey x` and
`recon survey x` are one command. `gnx --help` lists what is installed, and
`gnx <command> --skill` prints a component's guide for an agent.

`gnx plugin` installs this catalog's plugins in Claude Code, from the gnx you have. gnx's other two
commands, `list` and `build`, are a contributor's tools: they run inside a clone of this
repository, list its components and project them into the plugins the public marketplace serves.

## Run it

```bash
gnx --help               # gnx's own commands and every installed tool's, with what each is for
gnx --skill              # where an agent starts: which tool fits a job, and how to begin
gnx recon --skill        # a tool's own guide
uvx gnx-sdk              # the same text as `gnx --skill`, with nothing installed
```

## Plugins

```
$ gnx plugin install recon
recon 0.22.0: Heterogeneous sources in, structured data out. Fetch from APIs, CLIs, and web pages; reshape to uniform JSONL queryable with SQL.
To install it, gnx will:
  1. write the plugins of gnx-sdk 0.1.0 into /Users/ada/.local/share/gnx/marketplace
  2. tell Claude Code of /Users/ada/.local/share/gnx/marketplace
     claude plugin marketplace add /Users/ada/.local/share/gnx/marketplace
  3. install the plugin recon in Claude Code, user scope
     claude plugin install recon@gnx-local --scope user
To undo it later:
  - claude plugin uninstall recon@gnx-local --scope user
  - claude plugin marketplace remove gnx-local
  - delete /Users/ada/.local/share/gnx/marketplace
Go ahead? [y/N]:
```

```bash
gnx plugin list               # each plugin, what it holds and the commands it calls
gnx plugin install <name>     # --scope user (the default), project or local
gnx plugin check [name]       # that one, or every one installed from gnx; changes nothing
```

gnx carries the catalog and projects it into a folder of yours, which Claude Code reads as the
marketplace `gnx-local`. The plugins and the commands they call are then one release. After gnx is
upgraded the folder is behind: `check` says so, and one `install` brings every plugin up to date.

`install` asks once and the default is no. Away from a terminal, and with `--json`, it never asks:
it shows the steps, changes nothing, exits 12, and gives the command that carries them out. That
command ends in `--approve` and an id made from all that was shown, so if that has changed it shows
the new plan and stops. Run by `uvx`, which is temporary, `install` has a step that installs
the same `gnx-sdk` to stay. When a command the plugin calls is not on `PATH`, or `gnx-local` is
already another marketplace, it says so and does nothing.

[Install a plugin](../../../docs/content/guides/1-install-a-plugin.md) says when to use the public
marketplace instead, and how to upgrade and remove.

## In a clone

`gnx list --json` is one document, `{"schema": "gnx.v1.components", "components": [...],
"warnings": [...]}`: each component is `{"kind", "type_url", "provides", "requires", "path"}`,
and each warning a component whose declared kind disagrees with its directory.

From the root of a clone:

```bash
uv --project components/capabilities run gnx list            # the components, by kind and type URL
uv --project components/capabilities run gnx list --json     # the same, as one JSON document
uv --project components/capabilities run gnx build --check   # exits 1 if plugins/ has drifted from components/
uv --project components/capabilities run gnx build           # write plugins/ and .claude-plugin/marketplace.json
```

`just projection` runs `gnx build --check`, and `just check` runs it before every commit.

To install the command on its own:

```bash
uv tool install "git+https://github.com/mox-labs/gnx@gnx-v0.4.0#subdirectory=components/capabilities/gnx"
```

Installed on its own, gnx has only `plugin`, `list` and `build`, and `plugin install` refuses, since
the catalog names a skill of recon's: a component's command appears when the
component is installed in the same environment.

## As a library

A component imports what it shares with the others from here: the registry its extensions come
through (`gnx.registry`, `gnx.extensions`), type URLs (`gnx.type_urls`), documents read as typed
config (`gnx.config`, `gnx.files`), and the form a problem and an error take (`gnx.problems`,
`gnx.errors`). Importing them loads nothing of the command line.
[docs/reference/library.md](docs/reference/library.md) has each with an example, and
[CONTRACT.md](CONTRACT.md) says what is promised.

## Add a command to gnx

A distribution declares its command line in the `gnx.commands` entry-point group, under the
name it is to have, with the same value as its console script:

```toml
[project.scripts]
acme = "acme.cli:main"

[project.entry-points."gnx.commands"]
acme = "acme.cli:main"
```

gnx reads the group from metadata and imports the command only when `gnx acme` is invoked. A
name two distributions declare is refused for both. The names of gnx's own commands (`list`,
`build`, `plugin`) are reserved: a declaration of one is refused and listed as refused in `gnx --help`.
A declaration that does not import is reported with its distribution. The rest of gnx works
in every case.
[docs/design/2026-12-11-record.md](docs/design/2026-12-11-record.md) says why it is built so.

## Next

- [docs/explanation/overview.md](docs/explanation/overview.md): why the projection is committed,
  and a worked run.
- [SECURITY.md](SECURITY.md): `bundles.yaml` decides what a stranger installs, `gnx plugin
  install` changes your machine, and an installed package can add a gnx command.
- [docs/design/2026-12-29-record.md](docs/design/2026-12-29-record.md): why plugins are installed
  from a local folder.
- [CHANGELOG.md](CHANGELOG.md): what changed.
