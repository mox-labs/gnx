---
title: Install a plugin
section: guides
mode: how-to
status: shipped
register: public
---

# Install a plugin

There are two ways, and one question decides: do you use gnx's tools?

- **No, only the skills.** Use the public marketplace, below. It needs nothing but Claude Code.
- **Yes, or you want recon's plugin**, whose skill runs the `recon` command. Use
  [gnx itself](#with-gnx): the plugins then match the tools you have.

Use one or the other for a given plugin. Installed both ways, Claude Code has it twice.

## From the public marketplace

Two commands, in Claude Code:

```
/plugin marketplace add mox-labs/gnx
/plugin install rational-inquiry@gnx
```

The first registers the marketplace — Claude Code clones the repository and reads
`.claude-plugin/marketplace.json` from its root. The second installs one plugin. Both were
run against this repository to confirm they work as written.

The same thing from a terminal:

```
claude plugin marketplace add mox-labs/gnx
claude plugin install rational-inquiry@gnx
claude plugin list
```

## With gnx

With [uv](https://docs.astral.sh/uv/) and Claude Code installed:

```
uvx gnx-sdk plugin install recon
```

It shows each step and its command, and asks. Nothing changes unless you say yes. It installs
`gnx-sdk`, which has the tools; writes the plugins into `~/.local/share/gnx/marketplace`; and has Claude
Code install yours from there. With `gnx-sdk` installed already, run `gnx plugin install recon`
instead, which skips the first step.

You can also ask Claude to do it: gnx gives it the same steps to show you, and waits for your yes.

`gnx plugin list` has every plugin, and `gnx plugin check` says whether the ones you installed are
up to date and the commands they run can be found.

### Upgrade

```
uv tool install gnx-sdk@latest
gnx plugin install recon
```

The second command updates every plugin you installed with gnx, not only the one it names. If you
installed yours with `--scope project` or `local`, say so again: `gnx plugin check` prints the command
to run. If you use an extra, name it again: `uv tool install "gnx-sdk[claude]@latest"`.
`uv tool upgrade gnx-sdk` does not move an install that `uvx gnx-sdk plugin install` made, because that
one is held to the release its plugins came from.

## What you can install

[The catalog](/catalog) lists every plugin and what each contains, read from source.
[What gnx is](/docs/what-is-gnx) says what each kind of component is.

## Using it

Skills activate on their own when a request matches what they describe — there is nothing
to invoke. Agents are dispatched by Claude Code when a task fits their role, and can be
asked for by name.

One honest caveat: **activation is not guaranteed.** Whether a skill fires depends on how
well its description matches the request, and that is measured rather than assumed — the
`catalog-routing` experiment in `lab/` is the measurement. If a skill does not engage, naming
it directly works.

## If it does not appear

Run `/plugin` and check the `gnx` marketplace is listed. If registration failed, the repo
was unreachable or `.claude-plugin/marketplace.json` was not found at its root.

Installed plugins are copied to `~/.claude/plugins/cache/gnx/<plugin>/<version>/`. The
version is the cache key, so an update lands when the version is bumped.

## Removing

```
claude plugin uninstall rational-inquiry@gnx
claude plugin marketplace remove gnx
```

For a plugin installed with gnx, the marketplace is `gnx-local`:

```
claude plugin uninstall recon@gnx-local
claude plugin marketplace remove gnx-local
```

Then delete `~/.local/share/gnx/marketplace`.
