---
name: recon
description: "Writes, plans and runs recon missions: one YAML file that names sources (HTTP APIs, shell commands, files in a folder, web pages, MCP servers, capture logs) and what to ask them; recon collects the answers into timestamped JSONL archives and answers SQL over them with DuckDB. This skill should be used when the user asks to \"collect data from an API\", \"build a dataset from several sources\", \"query a folder of notes or files with SQL\", \"mine a codebase with ripgrep or git log\", \"snapshot an API over time\", \"normalize API responses\", \"query collected records with SQL\", \"collect from an MCP server\", \"capture MCP tool results\", \"write a recon mission\", \"watch a survey as it runs\", or runs recon survey, recon query, recon watch or recon init."
---

# recon: collect from many sources into tables SQL can query

recon runs a mission: one YAML file that lists sources (the catalog) and what to ask each of them (the collectors). A survey is one run of a mission: recon checks the file and shows every request, command and MCP call it would make, then fetches, runs or calls them, reshapes each answer into records with a declarative `normalize:` spec, and writes one table per collector and source into an archive, the timestamped set of tables that one survey wrote. `recon query` answers SQL over an archive, so a large result is read a few rows at a time instead of loaded whole. recon uses no model: it runs exactly the file you wrote.

## When to use it, and when not

Use recon when records from APIs, shell commands, files in a folder, web pages or MCP servers must be collected repeatably, kept, and queried: a folder of notes and a command's output joined in SQL, a literature search across several APIs, a census of patterns across repositories, a release or API snapshot taken on a schedule and compared with the last one.

Do not use recon:

- to read one page, one file or one API response once: read it directly.
- for a page that renders its content with JavaScript: recon does one HTTP GET and never runs its scripts, so the content does not come back.
- to write to a remote system: it reads, and posts what changed.

## Prerequisites

`recon --version` prints a version when the command is installed. It comes with `gnx-sdk`: `uv tool install gnx-sdk` installs it, and `uvx --from gnx-sdk recon --skill` runs it without installing. Read as a Claude Code plugin skill, this text may be newer or older than the installed command; `recon --skill` prints the text that matches it. If `recon` cannot be installed, say so; do not improvise it with curl and jq, because the archive and the query surface are what make the output reusable. A `cli` collector runs whatever program its command names (`rg`, `git`, `gh`), which must be installed too.

## Minimal example

Save this as `mission.yaml`. It needs no network, no key and no particular directory: its command prints two JSON lines that stand in for a real source.

```yaml
collectors:
  - name: fruit
    type: cli
    run: |
      echo '{"name": "apple", "grams": 180}'
      echo '{"name": "plum", "grams": 60}'
```

```
recon init first -c mission.yaml --json
recon survey first --dry-run --json
recon survey first --json
recon query first "SELECT name FROM fruit WHERE grams > 100" --json
```

`init` copies the file into the project as the mission's config and prints the copy's path as `config`, and says what it did as `outcome`: `created`, `unchanged` (run again with the same file, it changes nothing and succeeds) or `replaced` (with `--replace`, over a different config). The dry run prints the plan: the command each run would execute, in which directory, and its effects. The survey prints the archive and each table's status and record count. The query prints `"rows": [{"name": "apple"}]`.

Every later command reads the copy `init` made, never `mission.yaml`: after editing `mission.yaml`, run `recon init first -c mission.yaml --replace --json` before planning again. The copy is at `.recon/first/config.yaml` under the project root, which is the nearest directory at or above the working directory that holds `.git`, else the working directory; `--root <dir>` (or `RECON_ROOT`) names another.

This run shows that the four commands work here and that a JSON line becomes a row whose keys are columns. It shows nothing about your sources: the command is a stand-in. A real mission replaces it: for files on disk, with a `cli` collector whose command reads them ("Files on disk" below; the source kind `file` is not a file reader), for an API with an `api` collector.

## The loop

Do these in order. Every command takes `--json`: it then prints one JSON document on stdout (`recon watch --json`: one a line, a read each), and an error is one JSON line on stderr.

Ask the person what to collect, from where, and what question the tables must answer; table names, `normalize:` columns and the SQL are yours to choose. Show the person the plan and ask before a survey that reaches the network, uses a key, or runs a command they have not seen.

1. **Create the mission.** `recon init <name> -c <file> --json` (`-c -` reads the file from stdin), or `recon init <name> -t <template> --json` from a built-in template (`recon templates` lists them). Edit the file the document names as `config`, or your own file and `init` again with `--replace`.
2. **Plan.** `recon survey <name> --dry-run --json`. Exit 3 lists every problem with its path and fix; fix them all and plan again. When the error says `complete: false`, part of the file could not be checked (an entry of the wrong shape), so more problems may follow the fixes. Exit 0 prints `recon.v1.plan`; nothing is written, fetched, run or connected to. Read these before going on:
   - `runs`, one per table: its `output` (the table's name), its `source`, and what it would do: its `commands` and the `cwd` they run in (null: the working directory), or its request (`method`, the `url` with every query parameter, `headers`, `body`; a credential shows as `REDACTED`), or its MCP call (`server`, `method`, `tool` and `arguments`, or `resource`).
   - `effects`: what the survey can touch (`network`, `subprocess`, `filesystem`).
   - `warnings`, each with a `fix`, and `skipped`: the sources a collector passed over.

   The rest can wait. `problems` is empty in a valid plan. `writes` says what the survey keeps beside its tables: a config given with `-c`, the capture log, the streams. `provenance` lists every setting recon filled in and where the value came from (`mission`, `type`, `command` or `recon`); it is most of the document, and a first run can skip it. `requirements`, `runnable` and `preflight` are filled by `--check` alone, which an `mcp` run needs before its survey: `-r collectors`.
3. **Probe.** Keep the first survey small (a `limit` or `per_page` of 3, `-n 3` on a command) and leave `normalize:` out, so records are written as the source returned them. Ask for more than one: a list of one record looks like a field, and the survey recognizes a response's list only when it holds two or more. Run `recon survey <name> --json`, then look at the shape: `recon query <name> "SELECT * FROM <table> LIMIT 3" --json`. An API whose records sit under a key needs `extract:` naming it, or its table is one record holding the whole response. The survey warns when it sees that (`extract_missing`, naming the list's path), when `extract:` finds nothing in a response that is not empty (`extract_unresolved`, `records_not_objects`), and when a table's records cannot be made into columns (`table_unreadable`). Each case, with a mission and its fix: `recon --skill -r normalize-spec`, Extract path.
4. **Normalize.** Write `normalize:` from the shape you saw, raise the limits, plan again (step 2), then survey.
5. **Query.** `recon query <name> "<SQL>" --json`. `recon query <name> "SHOW TABLES" --json` lists the archive's tables and `recon query <name> "DESCRIBE <table>" --json` a table's columns and their types. Each table is a view named after its output, with every character but a letter, a digit or `_` turned into `_` (`oa-works` is `oa_works`, `v1.2` is `v1_2`); SQL matches the name without regard to case. Two outputs that would be one view (`a-b` and `a_b`, `Foo` and `foo`) are a plan problem, as is an output name holding `/`, `\` or `..`, or not starting with a letter, a digit or `_`. The document names the archive the rows came from by its id, `archive` (what `--archive` takes). Each row is an object keyed by column, so a name the SQL gives twice (`SELECT a.id, b.id`) is made unique in `columns` and in every row: `id`, `id_1`. The SQL is DuckDB's; a refused query exits 10 with DuckDB's message in the `fix`. To count the items of a list column, unnest it in a subquery and group outside it (DuckDB does not unnest beside `count(*)`): `SELECT author, count(*) AS n FROM (SELECT unnest(authors) AS author FROM papers) GROUP BY author ORDER BY n DESC`.

A survey with failed tables still writes its archive, marked incomplete, and lists every table's status; its exit code says what to do about the failures. `recon status --json` lists missions and their latest archive; `recon status <name> --json` lists every archive of that mission, oldest first, as `missions[0].history`: each archive's `id`, `started_at`, `finished_at`, `state` and `tables`. `state`: `complete`, `incomplete` or `writing`; for an incomplete one, `ended` says whether its survey `finished` (a table failed), was `stopped` on request, or `crashed`. `recon types --json` lists each collector type with its config's JSON Schema, `recon schema` the mission file's.

## Collector types

A collector's `type` says how it asks. Those that end, in a survey:

| Type | Use it for | Each record is |
|---|---|---|
| `cli` | a shell command: files on disk, `git`, `rg`, `gh` | each stdout line: a JSON object as is, other text as `{line_number, line}` |
| `api` | one HTTP request per source | each object at `extract` in the JSON or XML body |
| `api`, `response_format: document` | a web page or a document at a URL | one `{url, title, content, content_type}`, as markdown |
| `mcp` | an MCP server's tool or resource | each object at `extract` in what it returns |
| `capture` | bodies captured earlier, read again; fetches nothing | each object in each matching body |

`tail` (a file that grows) and `sse` (server-sent events) do not end: they are streams, below. Each type in full (retries, rate limits, timeouts, deadlines, what fails a table): `recon --skill -r collectors`.

**A `cli` collector and its directory.** In a mission with no `catalog:`, a `cli` collector runs once, in the working directory. Once the mission has a catalog, pin every `cli` collector with `source:`: one without it runs in every `local` source's directory and writes a table `<name>-<source>` for each, so a command that has nothing to do with a folder (`sw_vers`, `date`) is run there too. For a command that belongs to no directory, add a `local` source for `.` and pin the collector to it:

```yaml
catalog:
  - name: here
    type: local
    url: .
collectors:
  - name: host
    type: cli
    source: here
    run: "uname -s"
```

A command succeeds on exit 0, and on exit 1 with nothing on stderr (grep's and rg's no match). Its stdin is empty, so give a tool an explicit path (`rg --json TODO .`). It is killed after its source's `timeout`, 60 seconds unless set, or after 300 seconds with no source.

A text line lands as one column, `line`. `normalize:` renames and reshapes fields and cannot split a string, so split in SQL. For a table `log` of lines like `2026-01-05 ERROR disk full`: `SELECT regexp_extract(line, '^(\S+) (\S+)', 2) AS level, count(*) AS n FROM log GROUP BY level`.

## Files on disk

A `local` source is a directory (a relative `url` is relative to the project root), not a file reader: a `cli` collector reads files by running a command there. A `file` source is for `tail` alone, which follows one growing file. Which command depends on the file:

- **JSON lines**: `run: cat people.jsonl`, a record a line.
- **CSV, or one JSON array**: convert in the command, one JSON object a line (`-r config-patterns`, Files on Disk, has both).
- **Text lines** (a log): `run: cat app.log`, each line a `{line_number, line}` record.
- **A folder of notes or documents, a record a file**: list the files, and let `$markitdown` read each one the listing names:

```yaml
catalog:
  - name: notes
    type: local
    url: notes
collectors:
  - name: notes
    type: cli
    source: notes
    run: "find . -type f -name '*.md'"
    normalize: {file: line, body: "line|$markitdown"}
```

`recon query <name> "SELECT file, length(body) AS chars FROM notes" --json` then reads them. A text or markdown file comes back as its own text, unchanged; a PDF, DOCX, PPTX or XLSX file as markdown. Name the files you want (`-name '*.md'`): a file `$markitdown` cannot convert fails the table. `$markitdown` and `response_format: document` need `gnx-sdk[documents]`.

## Errors and exit codes

Act on the exit code, then on the error's `fix`:

| Exit | Kind | Meaning | What to do next |
|---|---|---|---|
| 0 | `ok` | done | go on: plan, survey, query, in that order |
| 1 | `unknown` | a failure recon did not classify | report it as a bug in recon, with the command that raised it |
| 2 | `usage` | a bad command, flag or argument | correct the command; `recon <command> --help` lists its arguments |
| 3 | `config` | the mission config or another input is invalid | fix each problem at its `path` as its `fix` says, then plan again; when `complete` is false, more problems may follow the fix |
| 4 | `not_found` | no such mission, archive or template | run the command the error's `fix` names |
| 5 | `transient` | every failed table failed transiently (HTTP 429, 5xx, network, a deadline); the archive is kept, marked incomplete | if a table's error names a `deadline:` or `timeout:`, raise it (a retry fails too); else survey again later |
| 6 | `auth` | a table failed on credentials (HTTP 401, 403); the archive is kept, marked incomplete | give the failing source's auth.token (or headers_helper) a valid key, then survey again |
| 7 | `conflict` | init, or survey -c, would overwrite a different mission config | add --replace to overwrite it, or choose another mission name |
| 8 | `run_failed` | a table failed, and not only on credentials or transiently; the archive is kept, marked incomplete | read each failed table's error and fix its cause, then plan and survey again |
| 9 | `store` | the survey could not finish its archive; it is kept, marked incomplete | free space where the archive is, or make it writable, then survey again |
| 10 | `query` | the SQL failed, or reached outside the mission's archives | correct the SQL as the error's `fix` says; for a missing table, it names the tables there are |
| 11 | `busy` | another recon is writing the stream, surveying the mission, or reading the subscription | let it run, or stop it as the `fix` says (`kill -TERM <pid>`, the pid in `details`), then run the command again |
| 12 | `stale` | the config changed since its schedule was installed; ticks are refused | read what changed, then `recon schedule install <mission>` |
| 130 | `interrupted` | Ctrl-C or SIGTERM stopped the command; a survey's archive reads `ended: stopped` (a stopped `recon stream` exits 0) | run the command again |

A survey whose archive could not be finished (a full disk) exits 9 (`store`) whatever its tables did, an `archive_unfinished` warning saying why. The error is this envelope, on one line:

```json
{"schema": "recon.v1.error", "error": {"kind": "config", "message": "<file>: 1 problem(s)", "fix": "fix each problem, then: recon survey m --dry-run", "complete": true, "problems": [{"path": "collectors.0.type", "kind": "name_unknown", "message": "unknown collector type 'ftp'; installed: api, capture, cli, mcp, sse, tail", "fix": "use one of: api, capture, cli, mcp, sse, tail", "allowed": ["api", "capture", "cli", "mcp", "sse", "tail"], "got": "ftp", "source": ""}], "details": {}}}
```

A problem's `path` is dotted from the top of the file, list positions included (`collectors.0.type`); `allowed` lists the legal values where the set is closed; `got` is the value written, when there is one. `details` carries structured values: a failed survey's `archive` and `failed` tables, a wrong `value` and the `allowed` ones. A warning is a problem record in the document's `warnings` list (`recon.v1.plan`, `recon.v1.survey`, `recon.v1.query-rows`): it does not stop the command. `error.kind` is the table's Kind; every problem and warning `kind` is listed by `recon --skill -r errors`.

Documents name their shape in `schema`: `recon.v1.plan`, `recon.v1.survey`, `recon.v1.status`, `recon.v1.query-rows`, `recon.v1.templates`, `recon.v1.mission`, `recon.v1.capture`, `recon.v1.records-since`, `recon.v1.error`, and `recon.v1.event` for the lines of an archive's event log. A reader ignores a field it does not know, and handles an error or problem kind it does not know by the exit code; both sets grow. A document whose schema has another major version (`recon.v2.*`) is not a `recon.v1` document.

## Reading results

Everything a survey lands is read through recon, never from its files: where and how an archive is kept is recon's own, and changes without notice. An archive is named by its id (`missions[0].history`).

Each survey writes a whole new archive (no appends); `query` reads the latest archive unless `--archive <archive id>` names another, and reports `state: incomplete` for an incomplete archive, whose rows may be partial, or `state: writing`: the table being written is not a view yet. Beside each table's view, three schemas of views read the same records:

| View | Holds |
|---|---|
| `json.<table>` | each record as its JSON text, the one column `json`: for records SQL cannot make columns of (`json->>'id'`) |
| `lines.<table>` | each record with `line`, its place in its table counted from 1, as it was landed, before any `WHERE` or `ORDER BY` |
| `baseline.<table>` | with `--baseline <archive id>`: that earlier archive's table |

A table that collected nothing has no rows; when its collector has `normalize:`, its view still has the spec's columns, so a query of them runs on an empty table as on a full one (`_empty` is a column of it too). SQL reads only the tables of the archives the query names (the archive, and the baseline), loads no extension and reaches no network: a file path in SQL is refused. The session is in UTC (`now()`, `current_date`, `date_trunc`). A query runs SELECT statements only (`WITH`, `FROM`, `DESCRIBE` and `SUMMARIZE` among them); `COPY`, `ATTACH`, `CREATE` and the rest exit 10.

**What is new since an earlier archive:** name it as the baseline, `recon query <name> "SELECT title FROM papers EXCEPT SELECT title FROM baseline.papers" --baseline <archive id> --json`. For what changed record by record, with keys, across every archive and survey after survey, give the collector `changes:` (`recon --skill -r changes`).

**To cite a row,** cite its archive, its table and its line: `recon query <name> "SELECT line, title FROM lines.papers WHERE title = 'q'" --archive <archive id> --json` gives the `line`, and the citation is `<archive id>`, `papers`, line `line`. Over a stream's windows, query one window (`--stream <c> --archive <window id>`), since a line belongs to one window's table.

The same mission and the same answers from its sources give the same records: recon adds nothing that depends on the time.

## The mission file

```yaml
# Every key a mission file can hold, with its default; | separates the values allowed.
preserve_raw: false            # true: keep every fetched body in the archive's capture log
deadline: 600                  # optional: seconds the whole survey may take (> 0)
schedule: {every: 600, missed: once}   # optional: the OS scheduler runs it
subscriptions: [{name, output, match, deliver}]  # who is told what changed; -r subscriptions
catalog:                       # where to look; optional
  - name: <source>             # required, unique
    type: api                  # api | local (a directory) | file (for tail) | mcp, or a kind a plugin adds
    url: <base URL, or a directory for local>   # required, but by an mcp stdio source
    auth: {token: env:<VAR>, header: <Header-Name>, param: <query param>, prefix: "Bearer "}
    # or auth: {headers_helper: <command>}
    rate_limit: {rps: 1.0, burst: 1}    # requests a second (> 0), most at once (>= 1); raise to what it allows
    timeout: 60                # seconds a send may take, first byte to last (> 0)
    max_bytes: 50000000        # largest response body; a larger one fails the table
    user_agent: <string>       # default: <distribution>/<version> (+https://github.com/mox-labs/gnx)
    # mcp: command, args, env (as is, or env:NAME) for stdio; or url, token, headers_helper
collectors:                    # what to ask; required, at least one
  - name: <output>             # required; names the table
    type: api                  # api | cli | capture | mcp | tail | sse, or a type a plugin adds
    source: <source>           # pin one source; omit to run against every one it can use
    type_url: recon.v1.records # optional label for what the records are: <namespace>.v<N>.<kebab-name>
    normalize: {<column>: "<path>|$<transform>"}   # every type; omit to keep records whole
    extract: <path>            # api, capture and mcp: where the records are in a body
    paginate: {type: link}     # api: page by page; -r pagination
    changes: {key: [<field>]}  # tell what changed; -r changes
    range: {step: 3600}        # ask for source time since the last run; -r ranges
    deadline: 120              # optional: seconds each of its tables may take (> 0)
    retain: all                # or {archives, seconds, bytes}: archives kept; -r schedules
    # Every other key is the type's own:
    # api:     endpoint, params (the query), vars (fill {placeholders}),
    #          method (GET | POST | PUT | PATCH | DELETE), body, response_format (json | xml)
    # cli:     run, patterns
    # capture: path, match {source, collector, kind}, response_format
    # mcp:     tool and arguments, or resource; vars (fill {placeholders});
    #          result (structured | text)
```

These are all the keys there are: an unknown key at the top level, in a source, a collector, `auth`, `rate_limit` or `match` is a plan problem with its path, so a typo like `normalise:` never passes silently. A collector's keys beyond the shared ones are its type's own, checked by that type (`run:` is unknown on an `api` collector), and a plugin's type may take keys of its own; its source kinds, too (a plugin here is an installed Python package that adds collector types to recon, not a Claude Code plugin). A top-level key beginning with `_` is ignored: a note, or a YAML anchor collectors alias. `params:` values are strings: quote a number (`limit: "20"`).

**Fan-out.** A collector with `source:` runs once and writes the table `<name>`. Without `source:` it runs against every catalog source of a kind its type uses (`cli`: `local`; `api`, `sse`: `api`; `mcp`: `mcp`; `tail`: `file`; `capture`: any) and writes `<name>-<source>` for each; with no catalog it runs once. The plan's `skipped` names each source it passed over, with its kind; a catalog with none it can use is a plan problem, and so is a pinned source of another kind.

**Placeholders.** A placeholder is `{name}`, the name a letter or `_` and then letters, digits or `_`, so a regular expression's `\w{3}` or `{2,5}` is not one; `{{` and `}}` are a literal brace (a GraphQL body's `{viewer{{login}}}`), except in `run:`. In an `api` collector, `{key}` in `endpoint` and in the string values of `body` is filled from `vars:`, which are sent nowhere else; `params:` are the query string, each value sent as written. A placeholder nothing fills is a plan problem (`unresolved`), and so is one in a `params:` value. In an `mcp` collector, `vars:` fill `{key}` in the string values of `arguments` and in `resource`. In a `cli` collector recon fills `{url}`, the source's `url`, and `{pattern}`, each entry of `patterns:` in turn: `{pattern}` without `patterns:` is a plan problem, and so is `{url}` in a run with no source. Any other `{...}` in `run:` is the command's own (`cargo tree --format '{p}'`, `'{{.Name}}'`) and is passed as written.

**Credentials.** A secret is never in the file. `auth.token` is `env:NAME` (a variable) or `file:PATH` (relative to the mission), sent as `auth.header` and/or `auth.param`, `auth.prefix` in front; or `auth.headers_helper`, a command printing JSON headers. An unset variable sends the request without it, and the plan warns. A `file:` token's permissions, a scheduled run, an MCP server's token and environment: `-r collectors`.

## Normalize

A spec maps each output column to a path into the record, optionally piped through a transform: `title: title`, `pdf: "openAccessPdf.url"`, `first: "authors.0.name"`, `authors: "authors.*.name"` (the rest of the path from every item), `abstract: "abstract_inverted_index|$inverted_index"`. A path that does not resolve gives `null`. Built-in transforms: `$html2text`, `$inverted_index`, `$join`, `$first`, `$markitdown` (a local file under the mission or a `local` source, to markdown; a file it cannot read or convert fails the table). An unknown transform, or a column whose name starts with `_` (recon's own), is a plan problem. The full syntax: `recon --skill -r normalize-spec`.

## More than one survey

**Watch.** `recon watch <name> --json` follows an archive as a survey writes it, a `recon.v1.records-since` line per read, and returns when the survey ends: `--stream` of a `--forever` stream never returns. To follow, poll: `--once` reads once and returns, and the next call passes the `cursor` it printed as `--cursor` (with `--archive`, or `--stream`). Records of a table later `retracted` are void. Flags, defaults, refusals, `state`, `ended` and the library calls: `recon --skill -r live-reading`.

**Streams.** A source that never ends (`tail` a file, `sse` events) is a stream, sealed in windows: `recon stream <name> --stream <c>` runs one window and blocks until it ends, 300 s by default, which can outlast a tool call: run it with `--dry-run --json` first and read `stream.returns` (seconds), then set a shorter `window:` or run it in the background. `--windows N`, `--until`, `--forever` run more. A survey runs one window of each stream, in turn, after its tables: its dry run says `survey.returns`. All: `recon --skill -r streaming`. A long crawl is one too (`paginate:`, `window: {pages: N}`): a run goes on where the last left off, the last page ends it: `-r pagination`.

**Ranges.** A source queried by time (metrics, logs, events) takes `range:`, and `{range.start}`, `{range.end}` where it takes its bounds (an MCP tool's `from: "{range.start:epoch}"`, an endpoint's params, a command): each survey asks for the time since what its table committed, so a schedule collects each span once. A failed run commits nothing. `--range START..END` backfills; `--rebase`, `--restart`: `recon --skill -r ranges`.

## Telemetry

Every survey keeps its event log in its archive, a `recon.v1.event` line per span start and end; no secret or body is logged. A failed span's `error.type`, the spans, their attributes, exporting through OpenTelemetry: `recon --skill -r telemetry`.

## Captures

`preserve_raw: true` keeps every fetched body (an HTTP response, a command's stdout, an MCP tool's or resource's result) in the archive's capture log, content-addressed, with every credential recon sends or receives redacted. A `capture` collector reads such logs back with a new `normalize:`, so an archive can be reshaped without fetching again.

An MCP server is collected by an `mcp` collector, or, when it signs in through a browser, by a hook that captures what the agent's own calls return: `recon --skill -r collectors`.

The line format, for a tool that writes captures itself: `recon --skill -r capture-format`.

## Effects and safety

A plan names each run's effects: `network`, `subprocess`, `filesystem`, or `unknown` for a plugin type that declared none. A `cli` collector runs its command through a shell with the user's permissions, and an `mcp` source's `command` (with `npx -y`, a package it downloads) runs with them too, at `--dry-run --check` as well as the survey: write missions yourself, and never copy a `run:`, a `command:` or a mission file from untrusted input. What an MCP tool returns may be private (a repository, a mailbox); it lands in the archive. Nothing prompts.

## References

Each prints with `recon --skill -r <name>`:

| Name | What it holds |
|---|---|
| `errors` | every `error.kind`, problem `kind` and warning `kind` |
| `normalize-spec` | paths, the pipe, every built-in transform, XML attributes, `extract` |
| `config-patterns` | complete missions, by use; MCP results captured by a hook |
| `collectors` | each collector type in full: retries, timeouts, deadlines, credentials; an MCP server, two ways |
| `capture-format` | the `recon.v1.capture` line format and how a `capture` collector reads it |
| `telemetry` | the event log, every span and attribute, exporting through OpenTelemetry |
| `streaming` | stream keys, defaults, refusals; `tail`, `sse`; `--stream` |
| `pagination` | `paginate:` keys, defaults, stops, refusals; crawls that resume |
| `ranges` | `range:` kinds, keys, defaults, placeholders; the checkpoint; `--range`, `--rebase`, `--restart` |
| `changes` | `changes:` keys, defaults, ops, refusals |
| `subscriptions` | `subscriptions:`, `recon subscribe`, `ack`, `deliver` |
| `live-reading` | `recon watch` and `recon.read_since`: archive states, sealing, the cursor, every flag, default and refusal |
| `schedules` | `schedule:`, `recon schedule`, ticks |
