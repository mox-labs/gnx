"""Plugins on a person's machine: projected by the gnx installed there into a folder, which a
plugin host is told of as a marketplace. The plugins and the commands they call then come from
one installation.

Installing is a few :class:`Step`\\ s, all worked out, and shown, before any is run.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from gnx.domain.errors import CommandError
from gnx.domain.plugins import Bundles, Plugin
from gnx.problems import Problem, problem, summary


@dataclass(frozen=True)
class Step:
    """One change to the machine, what it does in words, and its command when it is one."""

    does: str
    run: Callable[[], None]
    command: str | None = None


@dataclass(frozen=True)
class Installed:
    plugin: str
    marketplace: str
    scope: str
    version: str


class PluginHost(Protocol):
    """What plugins are installed in."""

    name: str
    #: What a person does for a change to reach a session already open.
    takes_effect: str

    def absent(self) -> Problem | None:
        """Why nothing can be installed; None when the host is here."""

    def folder(self, marketplace: str) -> Path | None:
        """The folder the host reads ``marketplace`` from; None when it has none."""

    def installed(self) -> list[Installed]: ...

    def add(self, folder: Path) -> Step: ...

    def install(self, plugin: str, marketplace: str, scope: str) -> Step: ...

    def uninstall_command(self, plugin: str, marketplace: str) -> str: ...


class Folder(Protocol):
    """The folder the plugins are projected into."""

    path: Path
    #: The gnx that projects them now, and the one that made what is there: "gnx-sdk 0.1.0".
    maker: str

    def made_by(self) -> str: ...

    def state(self) -> Literal["current", "stale", "missing", "foreign"]:
        """``stale``: not what this gnx would write. ``foreign``: gnx did not make it."""

    def write(self) -> None: ...


@dataclass(frozen=True)
class Machine:
    bundles: Bundles
    host: PluginHost
    folder: Folder
    #: Where a command is that sessions opened later will find; None when they will not.
    find: Callable[[str], str | None]
    #: How this gnx is run, for a command a person is given.
    gnx: str = "gnx"


@dataclass(frozen=True)
class Checked:
    name: str
    installed: tuple[Installed, ...]
    #: Each command it calls, and where that is.
    needs: dict[str, str | None]


@dataclass
class Report:
    plugins: list[Checked] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)
    #: What the person does next.
    next: str | None = None


def plan(on: Machine, name: str, scope: str, keep: Step | None) -> list[Step]:
    """What installing the plugin ``name`` takes here; empty when nothing. ``keep`` installs
    this gnx for good, when it is not. Raises when a person has to act first."""
    plugins = _named(on.bundles, name)
    state, market = on.folder.state(), on.bundles.local
    wrong = [on.host.absent(), _foreign(on) if state == "foreign" else None]
    if keep is None:
        wrong += [_unreachable(p.name, c) for p in plugins for c in p.needs if not on.find(c)]
    if found := [each for each in wrong if each]:
        raise _unmet("nothing was changed", found)
    steps = [keep] if keep else []
    if state != "current":
        does = f"write the plugins of {on.folder.maker} into {on.folder.path}"
        if state == "stale":
            does += f", replacing those of {on.folder.made_by()}"
        steps.append(Step(does, on.folder.write))
    if on.host.folder(market) != on.folder.path:
        steps.append(on.host.add(on.folder.path))
    here = [i for i in on.host.installed() if i.marketplace == market]
    wanted = [name]
    if any((i.plugin, i.scope) == (name, scope) for i in here):
        wanted = [p.name for p in plugins if p.name not in {i.plugin for i in here}]
    return steps + [on.host.install(each, market, scope) for each in wanted]


def carry_out(steps: Sequence[Step], announce: Callable[[Step], None]) -> None:
    """Run ``steps`` in order, and stop at the first that fails, saying what was done."""
    for i, step in enumerate(steps):
        announce(step)
        try:
            step.run()
        except (CommandError, OSError) as error:
            done = [s.does for s in steps[:i]]
            raise CommandError(
                f"could not {step.does}: {error}\ndone before it: {'; '.join(done) or 'nothing'}",
                kind="run_failed",
                fix="deal with that message, then run the same install again to go on",
                done=done,
                failed=step.does,
            ) from error


def check(on: Machine, name: str | None = None) -> Report:
    """Hold the plugin ``name``, or every one installed from the folder, to what is here."""
    report, market = Report(), on.bundles.local
    if absent := on.host.absent():
        report.problems.append(absent)
        return report
    every = on.host.installed()
    here = [i for i in every if i.marketplace == market]
    known = [plugin.name for plugin in on.bundles.plugins]
    names = [name] if name else [n for n in known if n in {i.plugin for i in here}]
    asked = list(dict.fromkeys(p for n in names for p in _named(on.bundles, n)))
    for plugin in asked:
        mine = tuple(i for i in here if i.plugin == plugin.name)
        needs = {command: on.find(command) for command in plugin.needs}
        report.plugins.append(Checked(plugin.name, mine, needs))
        if not mine:
            message = f"{plugin.name} is not installed from {market}"
            report.problems.append(_problem(on, plugin.name, "missing", message, plugin.name))
        report.problems += [_unreachable(plugin.name, c) for c, at in needs.items() if not at]
        report.warnings += [
            Problem(
                path=plugin.name,
                kind="name_taken",
                message=f"{plugin.name} is also installed from {i.marketplace}, so {on.host.name} "
                "has it twice",
                fix=on.host.uninstall_command(i.plugin, i.marketplace),
            )
            for i in every
            if mine and i.plugin == plugin.name and i.marketplace != market
        ]
    for gone in dict.fromkeys(i.plugin for i in here if i.plugin not in known):
        message = f"{gone} is installed, and {on.folder.maker} has no such plugin"
        fix = on.host.uninstall_command(gone, market)
        report.problems.append(Problem(path=gone, kind="missing", message=message, fix=fix))
    if asked:
        state, at = on.folder.state(), on.folder.path
        if state == "foreign":
            report.problems.append(_foreign(on))
        elif state != "current":
            message = f"there are no plugins in {at}"
            if state == "stale":
                message = f"the plugins in {at} are those of {on.folder.made_by()}"
            message += f", and this is {on.folder.maker}"
            report.problems.append(_problem(on, "folder", state, message, asked[0].name))
        elif on.host.folder(market) != at:
            message = f"{on.host.name} does not read {market} from {at}"
            report.problems.append(_problem(on, "marketplace", "missing", message, asked[0].name))
    return report


def unmet(report: Report) -> CommandError:
    return _unmet("the plugins are not all here as they should be", report.problems)


def _unmet(message: str, problems: Sequence[Problem]) -> CommandError:
    said = f"{message}:\n{summary(problems)}"
    return CommandError(said, kind="unmet", fix=problems[0].fix, problems=problems)


def _named(bundles: Bundles, name: str) -> tuple[Plugin, ...]:
    names = tuple(plugin.name for plugin in bundles.plugins)
    if name not in names:
        wrong = problem("plugin", "name_unknown", f"no plugin {name!r}", allowed=names, got=name)
        raise CommandError(wrong.message, kind="not_found", fix=wrong.fix, problems=[wrong])
    return bundles.with_required(name)


def _problem(on: Machine, path: str, kind: str, message: str, plugin: str) -> Problem:
    fix = f"{on.gnx} plugin install {plugin}"
    return Problem(path=path, kind=kind, message=message, fix=fix)


def _unreachable(plugin: str, command: str) -> Problem:
    return Problem(
        path=f"{plugin}.needs",
        kind="missing",
        message=f"{plugin} runs `{command}`, which is not on PATH",
        fix="put the directory of this gnx's commands on PATH, or install gnx-sdk as a tool",
    )


def _foreign(on: Machine) -> Problem:
    return Problem(
        path="folder",
        kind="name_taken",
        message=f"{on.folder.path} is where the plugins go, and gnx did not make it",
        fix="move it away, then run this again",
    )
