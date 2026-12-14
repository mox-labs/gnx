"""dao CLI — `dao check`, `dao spec`, `dao policy`, `dao figures`, and `dao --skill`.

`dao init` is deliberately NOT a code command. Scaffolding eleven components is a
judgment task (which seats, what method prose, which non-negotiables) and the research is
explicit that the method prose is the load-bearing part. A generator that emits eleven
plausible files would produce exactly the artifact-shaped-hole this audit exists to
catch. The method lives in the `dao` skill; the code checks the result.
"""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

import click
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from dao.adapters._out.corpus import CATALOG_REL, for_project, load_catalog, projects
from dao.application.audit import POLICY, audit, summarise
from dao.domain.spec import SPEC, Coverage, Tier

console = Console()

_STATUS_STYLE = {"PRESENT": "green", "PARTIAL": "yellow", "ABSENT": "red"}

_TIER_LABEL = {
    Tier.COUNCIL: "COUNCIL FLOOR: the minimum, what deliberating requires",
    Tier.ORGANIZATION: (
        "ORGANIZATION DELTA: what running a project adds, each part when a specific pain "
        "calls for it"
    ),
    Tier.CONDITIONAL: (
        "CONDITIONAL: the record every dao emits; its peer protocol applies only to a dao "
        "that coordinates with others"
    ),
}


def _skill(ctx: click.Context, _param: click.Parameter, value: bool) -> None:
    if value:
        click.echo(files("dao").joinpath("assets/SKILL.md").read_text(encoding="utf-8"), nl=False)
        ctx.exit()


@click.group()
@click.version_option(package_name="dao")
@click.option(
    "--skill",
    is_flag=True,
    is_eager=True,
    expose_value=False,
    callback=_skill,
    help="Print the guide for agents, then exit.",
)
def main() -> None:
    """Audit how a project's agent setup under .claude/ and CLAUDE.md is organized.

    `dao check PROJECT` reports each of the eleven parts of a dao (a Directed Agentic
    Organization: the agents that maintain a project and the person who directs them) as
    PRESENT, PARTIAL or ABSENT, with a fix beside every gap. It reads files as text, runs no
    model and writes nothing. It does not validate Claude Code's own configuration: settings,
    hooks, frontmatter.

    \b
    Exit codes:
      0  done; for `check`, the council floor (the five minimum parts) is complete
      1  `check` ran and the council floor is incomplete; or `figures` found
         no catalog, or no domains for the project
      2  a bad command, option or argument

    `dao --skill` prints the guide: how to read the report and what closes each gap.
    """


@main.command("spec")
@click.option(
    "--findings/--no-findings",
    default=False,
    help="Show the research finding that constrains each part, and its test.",
)
def spec_cmd(findings: bool) -> None:
    """The eleven parts of a dao, by tier."""
    for tier, label in _TIER_LABEL.items():
        console.print(f"\n[bold]{label}[/]")
        for c in (x for x in SPEC if x.tier is tier):
            console.print(f"  [cyan]#{c.n:<2}[/] [bold]{c.name}[/]  [dim]{c.group.value}[/]")
            console.print(f"      {c.summary}")
            if c.emits:
                console.print(f"      [dim]emits: {', '.join(c.emits)}[/]")
            if findings and c.finding:
                console.print(f"      [magenta]finding:[/] {c.finding}")
            if findings and c.substantive_test:
                console.print(f"      [yellow]test:[/] {c.substantive_test}")


def _verdict(coverage: list[Coverage], tier: Tier) -> str:
    rows = [c for c in coverage if c.component.tier is tier]
    by_status = {
        status.lower(): ", ".join(str(c.component.n) for c in rows if c.status == status)
        for status in ("ABSENT", "PARTIAL")
    }
    found = "; ".join(f"{status} {ns}" for status, ns in by_status.items() if ns)
    return f"INCOMPLETE: {found}" if found else "COMPLETE"


@main.command("check")
@click.argument(
    "project", type=click.Path(exists=True, file_okay=False, path_type=Path), default="."
)
@click.option(
    "--verbose",
    "-v",
    is_flag=True,
    help="Also show, for each part with a gap, the test it is held to and the research behind it.",
)
def check_cmd(project: Path, verbose: bool) -> None:
    """Audit PROJECT (any directory; default the current one) against the eleven parts.

    Each part is PRESENT (found, and it passes its test), PARTIAL (found, with gaps) or ABSENT
    (not found). Every gap comes with a fix: the file to change and what to put there.

    Exits 0 when the five parts of the council floor, the minimum, are all PRESENT, and 1
    while any of them is not. The other parts do not change the exit code.
    """
    coverage = audit(project)

    console.print(f"[bold]dao check: {escape(project.resolve().name)}[/]", highlight=False)
    for c in coverage:
        tier = _TIER_LABEL[c.component.tier].split(":")[0].lower()
        console.print(
            f"\n[cyan]#{c.component.n:<2}[/] [{_STATUS_STYLE[c.status]}]{c.status:<7}[/] "
            f"[bold]{c.component.name}[/]  [dim]{tier}[/]",
            highlight=False,
        )
        for e in c.evidence:
            console.print(f"    found: {escape(e)}", highlight=False)
        for g in c.gaps:
            console.print(f"    [yellow]gap:[/]   {escape(g.problem)}", highlight=False)
            console.print(f"    [green]fix:[/]   {escape(g.fix)}", highlight=False)
        if verbose and c.gaps:
            console.print(f"    test:  {c.component.substantive_test}", highlight=False)
            if c.component.finding:
                console.print(f"    why:   {c.component.finding}", highlight=False)

    console.print(f"\ncouncil floor       {_verdict(coverage, Tier.COUNCIL)}", highlight=False)
    console.print(f"organization delta  {_verdict(coverage, Tier.ORGANIZATION)}", highlight=False)
    console.print(
        "[dim]The council floor is the minimum, and the exit code is 1 until its five parts "
        "are PRESENT. The organization delta is what a running project adds when a specific "
        "pain calls for it: an incomplete one is a legitimate state.[/]"
    )
    raise SystemExit(0 if summarise(coverage)["council_complete"] else 1)


@main.command("figures")
@click.argument("project", default="")
@click.option(
    "--corpus",
    type=click.Path(path_type=Path),
    default=None,
    help=f"Root of a corpus: a directory holding {CATALOG_REL}. Required.",
)
def figures_cmd(project: str, corpus: Path | None) -> None:
    """Grounded domains a corpus holds for PROJECT; with no PROJECT, list every project.

    A corpus is a directory of distilled source material about people and disciplines that a
    seat's method can be grounded in, with a catalog saying which project each domain
    informs. dao ships none: pass yours with --corpus. `dao check` does not need one.
    """
    if corpus is None:
        raise click.UsageError(
            "figures needs --corpus <dir>: a corpus is a directory of distilled source "
            f"material with a catalog at {CATALOG_REL}. dao ships none and looks nowhere by "
            "default. `dao check` does not need one."
        )
    catalog = load_catalog(corpus)
    if not catalog:
        console.print(
            f"[yellow]no catalog found[/]: {corpus / CATALOG_REL} is missing or lists no "
            "domains. --corpus takes the root of a corpus, the directory that holds corpora/.",
            soft_wrap=True,
        )
        raise SystemExit(1)

    if not project:
        t = Table(title=f"dao-corpus — {len(catalog)} domains", title_style="bold")
        t.add_column("project", style="cyan")
        t.add_column("domains", justify="right")
        for p, n in projects(catalog).items():
            t.add_row(p, str(n))
        console.print(t)
        console.print("  [dim]`dao figures <project>` for one project's grounded bench[/]")
        return

    rows = for_project(catalog, project)
    if not rows:
        console.print(f"[yellow]no domains inform[/] {project!r}")
        raise SystemExit(1)
    t = Table(title=f"grounded domains — {project}", title_style="bold")
    t.add_column("domain", style="cyan")
    t.add_column("informs")
    t.add_column("type", style="dim")
    t.add_column("src", justify="right")
    t.add_column("grounding")
    for d in rows:
        style = {"DISTILLED": "green", "STAGED": "yellow"}.get(d.grounding.value, "red")
        t.add_row(
            d.name,
            ", ".join(d.informs_project(project)),
            d.type.value,
            str(d.sources),
            f"[{style}]{d.grounding.value}[/]",
        )
    console.print(t)
    raw = [d.name for d in rows if d.grounding.value == "RAW_GATHERED"]
    if raw:
        console.print(
            f"\n  [yellow]{len(raw)} of {len(rows)} are RAW_GATHERED[/] — sources collected, "
            "not distilled. A seat projected from\n  these is standing on ungrounded "
            "material; say so rather than implying the corpus validated it."
        )


@main.command("policy")
def policy_cmd() -> None:
    """The thresholds `dao check` applies, as declared policy."""
    t = Table(title="dao check: policy", title_style="bold")
    t.add_column("key", style="cyan")
    t.add_column("value")
    for k, v in POLICY.items():
        t.add_row(k, str(v))
    console.print(t)
    console.print(
        "[dim]Declared here and not left as constants in code: a threshold buried in code is "
        "a governance decision hidden from governance.[/]"
    )


if __name__ == "__main__":
    main()
