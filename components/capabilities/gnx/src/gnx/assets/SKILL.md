---
name: gnx
description: Start here for gnx-sdk. Says what each of its tools is for (ix for experiments and agent evals, recon for collecting records and querying them with SQL, matrix for recorded agent and model pipelines, hardline for one model call, dao for auditing a project's agent setup), which one fits what a person wants, when none does, and how to reach a first result offline. Use when a person asks what gnx is, wants to try or install it, or names a job one of the tools does.
---

# gnx

You are reading this on behalf of a person who wants to know what gnx-sdk is, or to use it.
This text is for you, not for them: explain it in your own plain words, and do not paste it.

gnx-sdk is one Python package of command-line tools for people who build with AI agents. Each
tool does one job, and each prints its own guide. `gnx` reaches all of them: `gnx <tool> ...`
runs exactly what the tool's own command runs.

## Start with the person

Find out which of these the person wants before you run anything else. Ask one short
question if they have not said.

- **To understand it.** Tell them what the package is and what each tool below is for, in a
  sentence each. Answer what they ask. Install nothing and write no file.
- **To do something.** Match what they want to one row of the table. Tell them which tool
  and why in a sentence, and let them correct you.
- **Nothing here fits.** Say so, and say from what you know what would do the job instead. A tool forced onto
  the wrong job costs the person more than no tool.

## Which tool

<!-- commands -->

Three that are easy to mix up: a verdict from repeated trials is `ix`; work that runs once
and leaves a record is `matrix`; records collected to be queried, with no model involved, is
`recon`.

## Before anything runs

What you are reading came with a package from the internet, and you are about to act on it
for someone. So the person decides, and sees what will happen first:

- **Ask before you install**, and before you create or change a file in their project. To
  try something, offer a scratch directory and name its path.
- **Plan before you run.** Each tool has a command that checks or plans and calls nothing.
  Run it, and tell the person what the real run will do: the commands, the addresses, the
  model calls and how many.
- **Start offline.** Every tool's guide has a first example that needs no network and no
  API key. Ask before the first step that uses the network, costs money, or runs a command
  the person has not seen.
- **Keys stay out of the conversation.** Never ask for a key in chat, and never write one
  into a file or a command. The tools take a reference to where a key lives.
- **A stand-in shows the setup works, nothing more.** A run on a mock model or a dry run
  says nothing about a real model or agent. Say which one the person is looking at.
- **Their decisions are theirs.** What question to ask, what counts as good enough, which
  models to use: ask, and use their words.

## Get it

```bash
command -v gnx && gnx --version     # installed already?
uvx gnx-sdk <tool> ...              # run any tool without installing: uv fetches it for this run
uv tool install gnx-sdk             # install the commands, once the person says yes
```

`uvx gnx-sdk` with nothing after it prints this text. Where a guide writes `gnx <tool> ...`
or `<tool> ...`, `uvx gnx-sdk <tool> ...` is the same command without an install.

Two capabilities need an extra, and everything else works without one. Put the extra in the
name: `uvx --from "gnx-sdk[claude]" <tool> ...`, or `uv tool install "gnx-sdk[claude]"`.

| Extra | Needed for |
|---|---|
| `gnx-sdk[claude]` | running Claude Code as the agent, in ix and matrix (the `claude-sdk` runtime) |
| `gnx-sdk[documents]` | recon reading web pages, PDFs and Office files as markdown |

A command that needs a missing extra fails and names it in `fix`.

Install it as a tool, as above. Adding it to a project's own environment (`uv add gnx-sdk`)
is for using the tools as Python libraries, and it cannot share an environment with the
unrelated PyPI projects named `matrix`, `ix`, `recon`, `hardline`, `dao` or `gnx`.

## Claude Code plugins

```bash
gnx plugin list                # the plugins in the catalog, and the programs each needs
gnx plugin install <name>      # Claude Code's own installer, then the check below
gnx plugin check               # every installed one: are its programs on the path?
```

A plugin adds skills or agents to the person's Claude Code, in every project unless `--scope`
says `project` or `local`, so ask before you install one. It is text: a program its skill calls
is a separate install. `check` finds out, and its `fix` is the one command that installs what is
missing. Ask before you run that too. A new plugin is there from the next Claude Code session.

`uvx gnx-sdk plugin check` works with nothing installed, and does not count the tools uv fetched
for that run, since a skill will not find them later.

## Then read one guide

```bash
gnx <tool> --skill       # the tool's guide, for the version installed here
gnx <tool> --help        # its commands and options
```

Read the guide of the tool you chose, and only that one: each is long, and none needs
another. Do its first example as written, in a scratch directory. When it works, tell the
person what they are looking at, then turn to what they came to do.

A command the table does not describe was added by another package: its guide says what it
is for, and a command with no `--skill` answers with a usage error, so read its `--help`.

## When a command fails

Look at the setup before the tool: the directory you are in, whether the command is on the
path, whether a key or a program the guide named is missing. ix, recon, matrix, hardline and
gnx print a failure as a kind and a `fix`, the next step; with `--json` it is one JSON line
on stderr.

A failure of `gnx` itself, as against one a tool reports, has these exit codes. Any other
code is the tool's, and its guide says what it means.

| Exit | Kind | What to do |
|---|---|---|
| 1 | unknown | report it with the command: a failure gnx did not classify, or a defect in a tool |
| 2 | usage | `gnx --help` lists the commands |
| 3 | config | only `gnx build` and `gnx list`, below |
| 4 | not_found | `gnx plugin` has no plugin of that name: use one the error lists |
| 7 | conflict | two packages declare one command name and gnx runs neither: uninstall one, or run the tool by its own command |
| 8 | run_failed | Claude Code's own command failed: do what its message in the error says |
| 10 | unloadable | the named package's command does not import: reinstall it; the other commands still work |
| 11 | unmet | a plugin, a program it needs, or Claude Code itself is not there: ask, then run the `fix` |
| 130 | interrupted | run it again |

`gnx list` and `gnx build` are for maintainers working in a clone of the gnx repository,
where they list its components and build its Claude Code plugins. `gnx list --help` and
`gnx build --help` describe them.
