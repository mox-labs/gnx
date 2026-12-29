"""The composition root: the one module that wires gnx's outbound adapters.

What gnx answers to is decided here from what is installed, through the ``gnx.commands``
contract; no command a distribution adds is named in gnx.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from gnx.adapters._out import catalog_files, entry_points, projection, uv
from gnx.adapters._out.claude_code import ClaudeCode
from gnx.adapters._out.local_folder import LocalFolder
from gnx.domain.catalog import Component, check_layout
from gnx.domain.commands import Commands, Declaration, resolve
from gnx.domain.errors import CommandError
from gnx.domain.local import Machine, Report, Step, carry_out, check, plan
from gnx.domain.plugins import Bundles, check_bundles
from gnx.installed import distribution_of
from gnx.problems import counted, summary

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Sequence
    from pathlib import Path

    from gnx.adapters._out.projection import Projection


def components(root: Path) -> list[Component]:
    """The catalog's components under ``root/components``."""
    return catalog_files.load_components(root)


def project(root: Path, check: bool) -> Projection:
    """Project the catalog at ``root`` into plugins, or with ``check`` diff it only."""
    catalog = catalog_files.in_clone(root)
    bundles = catalog_files.load_bundles(catalog)
    if layout := check_layout(catalog_files.load_components(root)):
        return projection.Projection(layout=layout)
    wrong = projection.missing_components(catalog, bundles)
    wrong += check_bundles(bundles, catalog_files.load_commands(root))
    if wrong:
        raise CommandError(
            f"components/bundles.yaml cannot be projected ({counted(wrong)}):\n{summary(wrong)}",
            kind="config",
            fix=wrong[0].fix if len(wrong) == 1 else "correct each problem listed, by its fix",
            problems=wrong,
        )
    return projection.project(root, catalog, bundles, check)


#: The one distribution the components are published in: PyPI's `gnx` is another project.
SDK = "gnx-sdk"


def plugins() -> Bundles:
    """The plugins this gnx carries, wherever it is installed."""
    return catalog_files.load_bundles(catalog_files.installed())


def plan_install(name: str, scope: str) -> list[Step]:
    """What installing the plugin ``name`` would change. Nothing is changed."""
    _not_beside_a_kept_one()
    here, own = _machine(), distribution_of("gnx")
    keep = uv.keep(SDK, own.version) if own and uv.temporary() else None
    return plan(here, name, scope, keep)


def install(name: str, steps: Sequence[Step], announce: Callable[[Step], None]) -> Report:
    """Run the ``steps`` planned for the plugin ``name``, then check it."""
    carry_out(steps, announce)
    here = _machine()
    report = check(here, name)
    if steps and not report.problems:
        report.next = here.host.takes_effect
    return report


def check_plugins(name: str | None = None) -> Report:
    """The plugin ``name``, or every one installed, held to what this machine has."""
    _not_beside_a_kept_one()
    return check(_machine(), name)


def _machine() -> Machine:
    catalog = catalog_files.installed()
    bundles = catalog_files.load_bundles(catalog)
    if wrong := projection.missing_components(catalog, bundles):
        raise CommandError(
            f"this gnx lacks what its plugins are made of:\n{summary(wrong)}",
            kind="unmet",
            fix=f"install {SDK}, which has every component",
        )
    folder = LocalFolder(
        version(), lambda out: projection.render(catalog, bundles, bundles.local, out)
    )
    return Machine(bundles, ClaudeCode(), folder, uv.find, invocation())


def invocation() -> str:
    """How this gnx is run, for a command a person is given."""
    return f"uvx {SDK}" if uv.temporary() else "gnx"


def _not_beside_a_kept_one() -> None:
    """Refuse a run by ``uvx`` where gnx is installed to stay: that one's plugins are the ones to
    install, and to check."""
    if uv.temporary() and (at := uv.kept(SDK)):
        raise CommandError(
            f"{SDK} is installed here ({at}), and its plugins come from it, not from uvx",
            kind="unmet",
            fix="run the same command as `gnx plugin ...`, without uvx; to have a newer release "
            f"first, `uv tool install {SDK}@latest`",
        )


def commands(own: Collection[str]) -> Commands:
    """The commands installed distributions declare, sorted against gnx's ``own``."""
    return resolve(entry_points.declared(), own)


def version() -> str:
    """``<distribution> <version>`` of the distribution that installed gnx: ``gnx 0.2.0``
    installed alone, ``gnx-sdk 0.0.1`` inside the one wheel."""
    found = distribution_of("gnx")
    return f"{found.name} {found.version}" if found is not None else "gnx 0+unknown"


def run_command(declaration: Declaration, prog: str, args: Sequence[str], *, quiet: bool) -> int:
    """Run one declared command over ``args``, as ``prog``; returns its exit code."""
    return entry_points.run(declaration, prog, args, quiet=quiet)
