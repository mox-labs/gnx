# gnx

What every gnx component is built on, one command line for the components installed beside it, and
the catalog CLI.

Each installed component that declares a command adds `gnx <command>`: `gnx ix ...`,
`gnx recon ...`, and so on. `gnx <command> ...` runs exactly what the component's own
executable runs, with the same arguments, output and exit codes, so `gnx recon survey x` and
`recon survey x` are one command. `gnx --help` lists what is installed, and
`gnx <command> --skill` prints a component's guide for an agent.

gnx's own commands, `list` and `build`, are a contributor's tools: they run inside a clone of
this repository, list its components and project them into the Claude Code plugins the
marketplace serves. gnx installs nothing on a user's machine. Users install plugins with Claude
Code's `/plugin install`; gnx builds what that command finds.

## Run it

```bash
gnx --help               # gnx's own commands and every installed tool's, with what each is for
gnx --skill              # where an agent starts: which tool fits a job, and how to begin
gnx recon --skill        # a tool's own guide
uvx gnx-sdk              # the same text as `gnx --skill`, with nothing installed
```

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

Installed on its own, gnx has only `list` and `build`: a component's command appears when the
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
`build`) are reserved: a declaration of one is refused and listed as refused in `gnx --help`.
A declaration that does not import is reported with its distribution. The rest of gnx works
in every case.
[docs/design/2026-12-11-record.md](docs/design/2026-12-11-record.md) says why it is built so.

## Next

- [docs/explanation/overview.md](docs/explanation/overview.md): why the projection is committed,
  and a worked run.
- [SECURITY.md](SECURITY.md): `bundles.yaml` decides what a stranger installs, and an installed
  package can add a gnx command.
- [CHANGELOG.md](CHANGELOG.md): what changed.
