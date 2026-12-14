---
name: dao
description: Audit how a project's agent setup under `.claude/` and `CLAUDE.md` is organized, against the eleven parts of the dao spec. Use when a person asks whether their agents, skills and CLAUDE.md add up to a working organization, or what is missing from one. Not for validating Claude Code's own configuration (settings, hooks, frontmatter), and not for writing an organization.
---

# dao

`dao check` reads a project's `.claude/` directory and `CLAUDE.md` and reports, for each of
eleven parts, whether the agent setup has it. It runs no model, uses no network, writes
nothing, and does not validate Claude Code's own configuration: settings, hooks and
frontmatter are not looked at.

A **dao** (Directed Agentic Organization) is the set of agents that maintains a project,
together with the person who directs them. The eleven **parts** (the spec also calls them
components) are what such an organization needs to work: who does the work, what they commit
to, how a task finds the right agent, how work is checked, who answers for it.

Use it when the person wants to know whether their agent setup is organized, or only looks
that way: one thin prompt in `.claude/agents/` looks like a team on disk. Do not use it to find
out whether Claude Code will load the files, and do not expect it to write anything. It has no
`init`, because the text that matters is a judgment the person makes.

## First result

```bash
dao check .
```

This works on any directory, with no key and no network. It arrives with `gnx-sdk`:
`uv tool install gnx-sdk`, or `uvx --from gnx-sdk dao check .` to run it without installing.

Each part is printed with one of three statuses:

| status | means |
|---|---|
| `PRESENT` | the file is there and passes the part's check |
| `PARTIAL` | the file is there and the check found gaps |
| `ABSENT` | the file, or the text the check reads for, is not there |

Under a part, `found:` is what the check saw, `gap:` is what it did not, and `fix:` is the file
to change and what to put in it. There is no score: one number would let a strong `CLAUDE.md`
average away a missing check on the work.

The last lines give two verdicts, each listing which parts are absent and which partial:

- The **council floor** is the minimum: the five parts (#1, #5, #6, #7, #10) a group of agents
  needs before it can deliberate at all. `dao check` exits 1 until all five are PRESENT.
- The **organization delta** is the five parts (#2, #3, #4, #8, #9) that running a project over
  time adds. Each is worth adding when a specific pain calls for it. An incomplete delta is a
  legitimate state, and it never changes the exit code.

Part #11 is **conditional**: it is PRESENT as soon as `.claude/` exists, and asks for more only
of a project that says it coordinates with peers (other daos or outside agents).

So a small project, with a short `CLAUDE.md` and one agent file, will show most parts ABSENT
and exit 1. That says the project is not organized as a dao. It does not say the Claude Code
setup is broken, and the person may not want a dao: ask before treating the report as a to-do
list.

## What the checks are

The checks are file-existence, length and keyword tests. They are heuristics: a padded file
can pass, PARTIAL is a reason to look and PRESENT is not a review. Each `fix:` names the words
the check reads for so that you can see what it will accept; write what is true of the
project, in the person's words, and let the keyword follow. Text written to satisfy the
keyword is the thing the audit exists to catch.

`dao check` reads only `CLAUDE.md` at the project root, `.claude/agents/*.md`,
`.claude/skills/*/SKILL.md`, and a ratchet file. It does not read `.claude/commands/`,
`settings.json`, hooks or nested `CLAUDE.md` files.

## The parts, and what closes each

Terms, as the output uses them. A **seat** is one agent file under `.claude/agents/`; its
**method** is the file's body, the text after the frontmatter. The **bench** is the seats
together. The **charter** is the commitments `CLAUDE.md` declares. A **practice** is a skill:
craft judgment the seats draw on. The **routing surface** is where a task is mapped to a seat.
The **gate** is the step that checks work before it counts as done. The **ratchet** is an
append-only file of learnings, each with a trigger saying when to re-read it. The
**perimeter** is what the project's agents may change, as against what belongs to others.
**Directed** means a named person steers the work and answers for it. To **convene** is to put
several seats on one question.

| # | part | tier | PRESENT when |
|---|---|---|---|
| 1 | A method-distinct bench | council floor | `.claude/agents/` holds at least 2 `.md` files; each body is 240 or more characters; each body has a line starting `Refuses:`, `Cannot discuss:` or `You refuse`, followed by what the seat does not take on |
| 5 | A practice library | council floor | at least one `.claude/skills/<name>/SKILL.md` exists |
| 6 | An active routing surface | council floor | `CLAUDE.md` says which task goes to which seat (`routing`, `which agent`, `which seat`, `dispatch` or `when to use`) and contains a Markdown table |
| 7 | A separated verification gate | council floor | `CLAUDE.md` names a `gate` or `verification`, or a seat's body says it reviews, verifies, audits or refuses; and `CLAUDE.md` says which kind of independence the gate has: **out-of-family** (run by a different model family than the one that made the work: `out-of-family`, `different model`, `cross-family`) or a **cold re-read** (a second pass by the same family with fresh context: `cold re-read`, `fresh eyes`, `second pass`, `two-pass`). Which kind catches more has not been measured, so either label passes |
| 10 | The human-accountability surface | council floor | `CLAUDE.md` names the person who answers for the work (`human`, `principal`, `non-delegable`, `accountable`) and says irreversible actions and novel situations go to that person (`irreversible`, `reversible`, `novel`) |
| 2 | A constitution of normative commitments | organization delta | `CLAUDE.md` exists, states what is never traded away (`non-negotiable`, `never`, `must not`, `floor`) and says how it is amended (`amend`, `revise`, `ratchet`) |
| 3 | Ceremonies and operating disciplines | organization delta | `CLAUDE.md` names a recurring discipline (`definition of done`, `verify`, `compact`, `handoff`, `sycophancy`, `context hygiene`, `cold re-read`, `reset`) and says what signal comes from outside the agent performing it (`external`, `outside`, `out-of-family`) |
| 4 | The flow / process-encoding | organization delta | `CLAUDE.md` describes how a unit of work runs (`phase`, `workflow`, `pipeline`, `flow`, `process`) and when several seats are convened and when not (`convene`, `stay thin`, `only for`) |
| 8 | The ratchet / learning loop | organization delta | `.claude/ratchet.md` or `RATCHET.md` exists and contains the word `trigger` |
| 9 | Membership, graduated sanctions, a legible perimeter | organization delta | `CLAUDE.md` states the perimeter (`perimeter`, `owns`, `steward`, `write access`, `boundary`, `scope`) and what happens when an agent steps outside it, cheapest step first (`flag`, `escalate`, `ladder`, `sanction`) |
| 11 | The emitted record and provenance | conditional | `.claude/` exists; and, if `CLAUDE.md` mentions peers, it also says their content is `untrusted` or `data, not instructions` |

Matching ignores case. The thresholds (2 seats, 240 characters, a trigger in the ratchet) are
printed by `dao policy`.

## What to ask, and what you may decide

dao only reads, so run `dao check` without asking. Before you edit `CLAUDE.md` or anything
under `.claude/`, show the person the gaps you mean to close and the text you propose. What is
non-negotiable, who is accountable, what a seat refuses and where the perimeter runs are the
person's decisions; you may draft them, not settle them. Say which parts you are leaving
ABSENT and why, since for a small project that is often the right call.

## Exit codes

| Exit | Meaning | Do this |
|---|---|---|
| 0 | done; for `check`, the council floor is complete | read the organization delta and decide with the person what is worth adding |
| 1 | `check` ran, and a council-floor part is PARTIAL or ABSENT; or `figures` found no catalog, or no domains for the project | for `check`, this is a result, not a crash: read each `fix:` |
| 2 | a bad command, option or argument, including `figures` without `--corpus` | read the message and correct the command |

## The other commands

```bash
dao check . -v        # adds, under each part with a gap, the test it is held to and the research behind it
dao spec              # the eleven parts by tier, one summary each
dao spec --findings   # plus the research finding that shaped each part, and its test
dao policy            # the thresholds the checks apply
```

`dao figures --corpus <dir> [project]` lists what a corpus holds for a project. A **corpus** is
a directory of distilled source material about people and disciplines that a seat's method can
be grounded in, with a catalog at `corpora/agent-craft/CATALOG.md` recording which project each
domain informs. dao ships no corpus and looks for one nowhere by default, so unless the person
has one, this command is not for you; nothing in `dao check` depends on it.

There is no `--json`: the report is text for a reader.
