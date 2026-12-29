"""Plugins on a person's machine: projected by the gnx installed there into a folder, which a
plugin host is told of as a marketplace. The plugins and the commands they call then come from
one installation.

Installing is a few :class:`Step`\\ s, all worked out, and shown, before any is run.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping, Sequence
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
    run: Callable[[], object]
    command: str | None = None


def approval(steps: Sequence[Step]) -> str:
    """What a person's yes to ``steps`` is known by: it changes when anything they are shown
    does."""
    shown = repr([(step.does, step.command) for step in steps])
    return hashlib.sha256(shown.encode()).hexdigest()[:12]


@dataclass(frozen=True)
class Installed:
    plugin: str
    marketplace: str
    scope: str
    version: str


class PluginHost(Protocol):
    """What plugins are installed in."""

    name: str
    #: Where in it a plugin can be installed, and who that reaches: the widest first, each
    #: covering those after it.
    scopes: Mapping[str, str]
    #: What a person does for a change to reach a session already open.
    takes_effect: str

    def absent(self) -> Problem | None:
        """Why nothing can be installed; None when the host is here."""

    def source(self, marketplace: str) -> str | None:
        """Where the host reads ``marketplace`` from: a folder's path, or else what the host
        says of it. None when it knows none of that name."""

    def installed(self) -> list[Installed]:
        """What a session opened here would have."""

    def add(self, folder: Path) -> Step: ...

    def install(self, plugin: str, requires: Sequence[str], marketplace: str, scope: str) -> Step:
        """Installs ``plugin``, and with it those it ``requires`` that are not there."""

    def forget_command(self, marketplace: str) -> str: ...

    def uninstall_command(self, installed: Installed) -> str: ...


class Folder(Protocol):
    """The folder the plugins are projected into."""

    path: Path
    #: The gnx that projects them now, and the one that made what is there.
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
    #: The command a person is given to install a plugin in a scope.
    install_command: Callable[[str, str], str]
    #: How a person has the commands found.
    reach: str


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
    absent = on.host.absent()
    source = None if absent else on.host.source(market)
    wrong = [absent, _foreign(on) if state == "foreign" else None, _taken(on, source)]
    if keep is None:
        wrong += [_unreachable(on, p.name, c) for p in plugins for c in p.needs if not on.find(c)]
    if found := [each for each in wrong if each]:
        raise _unmet("nothing was changed", found)
    steps = [keep] if keep else []
    if state != "current":
        does = f"write the plugins of {on.folder.maker} into {on.folder.path}"
        if state == "stale":
            does += f", replacing those of {on.folder.made_by()}"
        steps.append(Step(does, on.folder.write))
    if source is None:
        steps.append(on.host.add(on.folder.path))
    here = [i for i in on.host.installed() if i.marketplace == market]
    required = [plugin.name for plugin in plugins[1:]]
    if (name, scope) not in {(i.plugin, i.scope) for i in here} or not all(
        _covered(on, here, each, scope) for each in required
    ):
        steps.append(on.host.install(name, required, market, scope))
    return steps


def carry_out(
    steps: Sequence[Step], announce: Callable[[Step], None], again: Callable[[], str]
) -> None:
    """Run ``steps`` in order, and stop at the first that fails or is interrupted, saying what
    was done, and with ``again``, asked then, how to go on."""
    for i, step in enumerate(steps):
        announce(step)
        try:
            step.run()
        except (CommandError, OSError, KeyboardInterrupt) as error:
            done = [s.does for s in steps[:i]]
            stopped = isinstance(error, KeyboardInterrupt)
            raise CommandError(
                f"could not {step.does}: {'interrupted' if stopped else error}\n"
                f"done before it: {'; '.join(done) or 'nothing'}",
                kind="interrupted" if stopped else "run_failed",
                fix=f"{'' if stopped else 'deal with that message, then '}run `{again()}` to go on",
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
        if plugin.name == name and not mine:
            message = f"{name} is not installed from {market}"
            report.problems.append(_problem(on, name, "missing", message, here, name))
        report.problems += [
            Problem(
                path=plugin.name,
                kind="missing",
                message=f"{plugin.name} is installed in {i.scope} scope and requires {other}, "
                "which is not there",
                fix=on.install_command(plugin.name, i.scope),
            )
            for i in mine
            for other in plugin.requires
            if not _covered(on, here, other, i.scope)
        ]
        report.problems += [_unreachable(on, plugin.name, c) for c, at in needs.items() if not at]
        report.warnings += [
            Problem(
                path=plugin.name,
                kind="name_taken",
                message=f"{plugin.name} is also installed from {i.marketplace}, so {on.host.name} "
                "has it twice",
                fix=on.host.uninstall_command(i),
            )
            for i in every
            if mine and i.plugin == plugin.name and i.marketplace != market
        ]
    for gone in (i for i in here if i.plugin not in known):
        message = f"{gone.plugin} is installed, and {on.folder.maker} has no such plugin"
        fix = on.host.uninstall_command(gone)
        report.problems.append(Problem(path=gone.plugin, kind="missing", message=message, fix=fix))
    if asked:
        state, at, source = on.folder.state(), on.folder.path, on.host.source(market)
        first = asked[0].name
        if state == "foreign":
            report.problems.append(_foreign(on))
        elif state != "current":
            message = f"there are no plugins in {at}"
            if state == "stale":
                message = f"the plugins in {at} are those of {on.folder.made_by()}"
            message += f", and this is {on.folder.maker}"
            report.problems.append(_problem(on, "folder", state, message, here, first))
        elif source is None:
            message = f"{on.host.name} has not been told of {at}"
            report.problems.append(_problem(on, "marketplace", "missing", message, here, first))
        if taken := _taken(on, source):
            report.problems.append(taken)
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


def _covered(on: Machine, here: Sequence[Installed], plugin: str, scope: str) -> bool:
    """``plugin`` is installed wherever ``scope`` reaches."""
    widest_first = list(on.host.scopes)
    covering = widest_first[: widest_first.index(scope) + 1] if scope in widest_first else [scope]
    return any(i.plugin == plugin and i.scope in covering for i in here)


def _problem(
    on: Machine, path: str, kind: str, message: str, here: Sequence[Installed], plugin: str
) -> Problem:
    """One that installing ``plugin`` again, where it is, mends."""
    scope = next((i.scope for i in here if i.plugin == plugin), next(iter(on.host.scopes)))
    fix = on.install_command(plugin, scope)
    return Problem(path=path, kind=kind, message=message, fix=fix)


def _unreachable(on: Machine, plugin: str, command: str) -> Problem:
    return Problem(
        path=f"{plugin}.needs",
        kind="missing",
        message=f"{plugin} runs `{command}`, which is not on PATH",
        fix=on.reach,
    )


def _taken(on: Machine, source: str | None) -> Problem | None:
    market = on.bundles.local
    if source in (None, str(on.folder.path)):
        return None
    return Problem(
        path="marketplace",
        kind="name_taken",
        message=f"{on.host.name} has another marketplace called {market}, from {source}",
        fix=f"if it can go, with the plugins installed from it and their data, run "
        f"`{on.host.forget_command(market)}`, then this again",
    )


def _foreign(on: Machine) -> Problem:
    return Problem(
        path="folder",
        kind="name_taken",
        message=f"{on.folder.path} is where the plugins go, and gnx did not make it",
        fix="move it away, then run this again",
    )
