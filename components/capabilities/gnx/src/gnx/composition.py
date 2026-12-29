"""The composition root: the one module that wires gnx's outbound adapters.

What gnx answers to is decided here from what is installed, through the ``gnx.commands``
contract; no command a distribution adds is named in gnx.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from gnx.adapters._out import catalog_files, entry_points, projection
from gnx.domain.catalog import Component, check_layout
from gnx.domain.commands import Commands, Declaration, resolve
from gnx.domain.errors import CommandError
from gnx.domain.plugins import check_bundles
from gnx.installed import distribution_of
from gnx.problems import counted, summary

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence
    from pathlib import Path

    from gnx.adapters._out.projection import Projection


def components(root: Path) -> list[Component]:
    """The catalog's components under ``root/components``."""
    return catalog_files.load_components(root)


def project(root: Path, check: bool) -> Projection:
    """Project the catalog at ``root`` into plugins, or with ``check`` diff it only."""
    bundles = catalog_files.load_bundles(root)
    if layout := check_layout(catalog_files.load_components(root)):
        return projection.Projection(layout=layout)
    release = catalog_files.load_release(root)
    wrong = projection.missing_components(root, bundles) + check_bundles(bundles, release)
    if wrong:
        raise CommandError(
            f"components/bundles.yaml cannot be projected ({counted(wrong)}):\n{summary(wrong)}",
            kind="config",
            fix=wrong[0].fix if len(wrong) == 1 else "correct each problem listed, by its fix",
            problems=wrong,
        )
    return projection.project(root, bundles, release.name, check)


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
