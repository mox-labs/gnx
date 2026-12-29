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
gnx plugin list                # the plugins, and the commands each calls
gnx plugin install <name>      # shows its steps, and changes nothing until they are approved
gnx plugin check               # are the installed ones this gnx's, and their commands reachable?
```

A plugin adds skills or agents to the person's Claude Code, in every project unless `--scope`
says `project` or `local`. Installing one is theirs to approve, and yours to carry out:

1. Run `gnx plugin install <name>`. With no terminal it changes nothing, shows its plan and
   exits 12: what the plugin is for, the steps, and how to undo them.
2. Show the person all of it as printed, and ask.
3. Once they agree, run the command in `fix` as it is. Its `--approve` id stands for the plan they
   saw: if it exits 12 again the plan has changed, so show them the new one and ask again.
4. Pass on the `next` line it ends with: how the plugin reaches a session already open.

The plugins come from the installed gnx. After gnx is upgraded, `check` says they are behind, and its
`fix` brings them all up to date: that is an install too, so ask first. With gnx not installed,
`uvx gnx-sdk plugin install <name>` does it all, and its first step installs gnx-sdk to stay.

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
| 8 | run_failed | a step of `gnx plugin install` failed: do what the message says, then run the command in `fix` |
| 10 | unloadable | the named package's command does not import: reinstall it; the other commands still work |
| 11 | unmet | a plugin, a command it calls, or Claude Code is not there as it should be: do what `fix` says, and ask before an install |
| 12 | not_approved | an install needs the person's yes, and nothing was changed: show them the steps, then run the `fix` |
| 130 | interrupted | run it again |

`gnx list` and `gnx build` are for maintainers working in a clone of the gnx repository,
where they list its components and build its Claude Code plugins. `gnx list --help` and
`gnx build --help` describe them.
