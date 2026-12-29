"""The ``gnx`` command line: its own ``list`` and ``build``, and every command an installed
distribution declares in ``gnx.commands``, as ``gnx <name> ...``.

An inbound adapter over the names :mod:`gnx.commandline` declares and nothing else. ``list``
and ``build`` operate on the current working directory (the gnx repo): they read ./components
and write ./plugins + ./.claude-plugin.

A declared command is listed from metadata and imported only when it is the one invoked; its
arguments reach it unparsed, and its output and exit code are its own. A failure of gnx's own
prints the ``gnx.v1.error`` envelope on stderr (one JSON line when ``--json`` is among the
arguments) and exits with the code its kind maps to.
"""

from __future__ import annotations

import json
import sys
import traceback
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

import click
from rich.console import Console
from rich.table import Table

from gnx import commandline

if TYPE_CHECKING:
    from collections.abc import Callable

console = Console()

EXIT_CODES = "Exit codes of gnx's own:\n\n" + "\n\n".join(
    f"{code}  {kind}: {commandline.EXIT_MEANINGS[kind]}. Next: {commandline.EXIT_NEXT[kind]}"
    for kind, code in commandline.EXIT_CODES.items()
)


def _fail(error: commandline.CommandError, *, as_json: bool) -> NoReturn:
    if as_json:
        click.echo(json.dumps(error.document(), default=str), err=True)
    else:
        click.echo(f"error ({error.kind}): {error}", err=True)
        for fix in dict.fromkeys(p.fix for p in error.problems if p.fix) or [error.fix]:
            if fix:
                click.echo(f"fix: {fix}", err=True)
    sys.exit(error.exit_code)


class _Declared(click.Command):
    """A command gnx does not parse: what follows its name reaches ``action`` as given."""

    def __init__(self, name: str, short_help: str, action: Callable[[str, list[str]], int]) -> None:
        super().__init__(name, short_help=short_help, add_help_option=False)
        self.action = action

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        ctx.args = list(args)
        return ctx.args

    def invoke(self, ctx: click.Context) -> Any:
        ctx.exit(self.action(ctx.command_path, ctx.args))


class _Composed(click.Group):
    """gnx's own commands, and those installed distributions declare, refused names included."""

    def _found(self, ctx: click.Context) -> commandline.Commands:
        """Read once per run: help asks for every command, each lookup for one."""
        if "gnx.commands" not in ctx.meta:
            ctx.meta["gnx.commands"] = commandline.commands(self.commands)
        found: commandline.Commands = ctx.meta["gnx.commands"]
        return found

    def list_commands(self, ctx: click.Context) -> list[str]:
        found = self._found(ctx)
        return sorted({*self.commands, *found.usable, *found.refused})

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        if cmd_name in self.commands:
            return self.commands[cmd_name]
        found = self._found(ctx)
        if (claimants := found.refused.get(cmd_name)) is not None:

            def refuse(prog: str, args: list[str]) -> int:
                raise commandline.refusal(cmd_name, claimants)

            return _Declared(cmd_name, f"refused: declared by {', '.join(claimants)}", refuse)
        if (declaration := found.usable.get(cmd_name)) is None:
            return None

        def run(prog: str, args: list[str]) -> int:
            return commandline.run_command(declaration, prog, args, quiet="--json" in args)

        what = commandline.PURPOSE.get(cmd_name, "its guide says what it is for")
        help_ = f"{what} ({declaration.distribution}; gnx {cmd_name} --skill)"
        return _Declared(cmd_name, help_, run)

    def format_commands(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        super().format_commands(ctx, formatter)
        if reserved := self._found(ctx).reserved:
            with formatter.section("Refused declarations"):
                formatter.write_dl(
                    [
                        (name, f"refused: name reserved by gnx; declared by {', '.join(dists)}")
                        for name, dists in reserved.items()
                    ]
                )

    def main(self, *args: Any, **kwargs: Any) -> NoReturn:
        given = kwargs.get("args", args[0] if args else None)
        argv = list(sys.argv[1:] if given is None else given)
        as_json = "--json" in argv
        kwargs["standalone_mode"] = False
        try:
            code = super().main(*args, **kwargs)
        except click.UsageError as error:
            usage = commandline.CommandError(
                error.format_message(),
                kind="usage",
                fix="`gnx --help` lists the commands; `gnx <command> --help` its arguments",
            )
            _fail(usage, as_json=as_json)
        except (click.Abort, KeyboardInterrupt):
            stopped = commandline.CommandError(
                "interrupted before the command finished",
                kind="interrupted",
                fix="run the command again",
            )
            _fail(stopped, as_json=as_json)
        except commandline.CommandError as error:
            _fail(error, as_json=as_json)
        except Exception as error:  # a defect: still one envelope, so a caller parses one shape
            if not as_json:
                traceback.print_exc()
            defect = commandline.CommandError(
                f"{type(error).__name__}: {error}",
                fix="report this as a bug in gnx, with the command that raised it",
            )
            _fail(defect, as_json=as_json)
        sys.exit(code if isinstance(code, int) else 0)


def _print_version(ctx: click.Context, _: click.Parameter, given: bool) -> None:
    """Read the installed metadata only when asked: it scans every distribution's record."""
    if given:
        click.echo(commandline.version())
        ctx.exit()


@click.group(cls=_Composed, name="gnx", invoke_without_command=True, epilog=EXIT_CODES)
@click.option(
    "--version",
    is_flag=True,
    is_eager=True,
    expose_value=False,
    callback=_print_version,
    help="Show the installed distribution and its version, and exit.",
)
@click.option("--skill", is_flag=True, help="Print how to use gnx (for an agent), then exit")
@click.pass_context
def main(ctx: click.Context, skill: bool) -> None:
    """gnx — one command line for the tools installed beside it. `gnx --skill` says what each
    is for and how to start; `gnx <command> --skill` prints that tool's guide.

    Each command an installed distribution declares runs exactly as its own executable does.
    `plugin` installs the catalog's Claude Code plugins. `list` and `build` are for a clone of the
    gnx repository.
    """
    if skill:
        click.echo(commandline.skill(main._found(ctx)), nl=False)
        ctx.exit(0)
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


@main.command("list")
@click.option(
    "--json", "as_json", is_flag=True, help="One JSON document on stdout; errors as JSON on stderr"
)
def list_cmd(as_json: bool) -> None:
    """List the registered components."""
    root = Path.cwd()
    comps = commandline.components(root)
    if as_json:
        document = {
            "schema": "gnx.v1.components",
            "components": [
                {
                    "kind": c.kind,
                    "type_url": c.type_url,
                    "provides": c.provides,
                    "requires": c.requires,
                    "path": c.dir.relative_to(root).as_posix(),
                }
                for c in comps
            ],
            "warnings": [p.document() for p in commandline.check_layout(comps)],
        }
        click.echo(json.dumps(document, indent=2))
        return
    if not comps:
        console.print("[yellow]no components found under ./components[/]")
        return
    t = Table(title="gnx components", title_style="bold")
    t.add_column("kind", style="cyan")
    t.add_column("type_url")
    t.add_column("provides", style="dim")
    for c in comps:
        t.add_row(c.kind, c.type_url, ", ".join(c.provides))
    console.print(t)
    for p in commandline.check_layout(comps):
        console.print(f"[red]layout:[/] {p.message}")


@main.command("build")
@click.option(
    "--check",
    is_flag=True,
    help="Build to a temp dir and diff against the committed projection; exit 1 on drift.",
)
def build_cmd(check: bool) -> None:
    """Project components/ → Claude Code plugins (marketplace.json + plugins/)."""
    outcome = commandline.project(Path.cwd(), check)
    for problem in outcome.layout:
        console.print(f"[red]layout:[/] {problem.message}")
    if outcome.layout:
        raise SystemExit(1)

    for p in outcome.link_problems:
        console.print(f"[yellow]link:[/] {p}")

    if (drift := outcome.drift) is not None:
        if drift:
            console.print(
                f"[red]drift[/] — {len(drift)} difference(s) vs the committed projection:"
            )
            for d in drift[:40]:
                console.print(f"  {d}")
            if len(drift) > 40:
                console.print(f"  … and {len(drift) - 40} more")
            raise SystemExit(1)
        console.print(
            f"[green]clean[/] — {len(outcome.entries)} plugin(s); "
            "committed projection matches components/"
        )
        return

    console.print(
        f"[green]projected[/] {len(outcome.entries)} plugin(s) → "
        f"[bold].claude-plugin/marketplace.json[/] + [bold]plugins/[/]"
    )
    for name, counts in outcome.counts.items():
        console.print(f"  • {name:<20} [dim]{', '.join(counts) or 'no components'}[/]")


@main.group("plugin", invoke_without_command=True)
@click.pass_context
def plugin_group(ctx: click.Context) -> None:
    """List, install and check the Claude Code plugins this gnx carries."""
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


_json_option = click.option(
    "--json", "as_json", is_flag=True, help="One JSON document on stdout; errors as JSON on stderr"
)


@plugin_group.command("list")
@_json_option
def plugin_list(as_json: bool) -> None:
    """List the plugins, what each holds and the commands it calls."""
    bundles = commandline.plugins()
    rows = [
        {
            "name": p.name,
            "version": p.version,
            "description": " ".join(p.description.split()),
            "agents": p.agents,
            "skills": p.skill_names,
            "requires": p.requires,
            "needs": p.needs,
        }
        for p in bundles.plugins
    ]
    if as_json:
        click.echo(json.dumps({"schema": "gnx.v1.plugins", "plugins": rows}, indent=2))
        return
    for row in rows:
        click.echo(f"{row['name']} {row['version']}\n  {row['description']}")
        for key in ("agents", "skills", "requires", "needs"):
            if row[key]:
                click.echo(f"  {key}: {', '.join(row[key])}")


@plugin_group.command("install")
@click.argument("name")
@click.option(
    "--scope",
    type=click.Choice(list(commandline.SCOPES)),
    default=next(iter(commandline.SCOPES)),
    show_default=True,
    help="; ".join(f"{scope}: {reaches}" for scope, reaches in commandline.SCOPES.items()),
)
@click.option(
    "--approve", metavar="ID", help="Go ahead with the steps of this id: a person agreed to them"
)
@_json_option
def plugin_install(name: str, scope: str, approve: str | None, as_json: bool) -> None:
    """Install a plugin from this gnx, once you approve the steps it shows.

    At a terminal it asks once. Anywhere else, and with --json, it changes nothing, exits 12 and
    gives the command that carries out those steps and no others. Run again after gnx is
    upgraded, it brings every plugin up to date.
    """
    plan = commandline.plan_install(name, scope)
    if not as_json:
        _show(plan)
    if plan.steps and approve is None and not as_json and _agreed():
        approve = plan.id
        plan = commandline.plan_install(name, scope)  # the question may have waited a long time
        if plan.id != approve:
            _show(plan)

    def say(status: str, report: commandline.Report | None = None) -> None:
        if as_json:
            document = {
                "schema": "gnx.v1.plugin-install",
                "status": status,
                "purpose": plan.purpose,
                "steps": [{"does": step.does, "command": step.command} for step in plan.steps],
                "undo": plan.undo,
            }
            click.echo(json.dumps(document | (_report(report) if report else {}), indent=2))

    if plan.steps and plan.id != approve:
        say("not_approved")
        why = "these steps are not the ones approved" if approve else "this needs a person's yes"
        again = f"{commandline.install_command(name, scope)} --approve {plan.id}"
        raise commandline.CommandError(
            f"{why}; nothing was changed",
            kind="not_approved",
            fix=f"show the person all of this; once they agree, run `{again}`",
        )
    try:
        report = commandline.install(
            scope, plan, lambda step: None if as_json else click.echo(f"... {step.does}")
        )
    except commandline.CommandError:
        say("failed")
        raise
    say("unmet" if report.problems else "done" if plan.steps else "nothing_to_do", report)
    _finish(report, as_json=as_json)


def _show(plan: commandline.Plan) -> None:
    if not plan.steps:
        return
    click.echo(f"{plan.plugin.name} {plan.plugin.version}: {plan.purpose}")
    click.echo("To install it, gnx will:")
    for i, step in enumerate(plan.steps, start=1):
        click.echo(f"  {i}. {step.does}" + (f"\n     {step.command}" if step.command else ""))
    click.echo("To undo it later:")
    for each in plan.undo:
        click.echo(f"  - {each}")


def _agreed() -> bool:
    """One question to a person at a terminal, whose default is no; no one else is asked."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    return click.confirm("Go ahead?", default=False)


@plugin_group.command("check")
@click.argument("name", required=False)
@_json_option
def plugin_check(name: str | None, as_json: bool) -> None:
    """Check a plugin, or every one installed from this gnx. Changes nothing."""
    report = commandline.check_plugins(name)
    if as_json:
        click.echo(json.dumps({"schema": "gnx.v1.plugin-check"} | _report(report), indent=2))
    _finish(report, as_json=as_json)


def _report(report: commandline.Report) -> dict[str, Any]:
    return {
        "plugins": [asdict(plugin) for plugin in report.plugins],
        "problems": [p.document() for p in report.problems],
        "warnings": [p.document() for p in report.warnings],
        "next": report.next,
    }


def _finish(report: commandline.Report, *, as_json: bool) -> None:
    if not as_json:
        for plugin in report.plugins:
            at = ", ".join(
                f"{i.version} ({i.scope}{'' if i.enabled else ', disabled'})"
                for i in plugin.installed
            )
            click.echo(f"{plugin.name}: {f'installed {at}' if at else 'not installed'}")
            for command, where in plugin.needs.items():
                click.echo(f"  {command}: {where or 'not on PATH'}")
        for warning in report.warnings:
            click.echo(f"warning: {warning.message}\n  {warning.fix}")
        if not (report.plugins or report.problems):
            click.echo("no plugin is installed here from this gnx")
        if report.next:
            click.echo(f"next: {report.next}")
    if report.problems:
        raise commandline.unmet(report)


def sdk() -> None:
    """``gnx-sdk``, the distribution's own name as a command, so ``uvx gnx-sdk`` needs no
    ``--from``: gnx itself, which with no arguments prints the guide an agent starts from."""
    main(args=sys.argv[1:] or ["--skill"], prog_name="gnx")


if __name__ == "__main__":
    main()
