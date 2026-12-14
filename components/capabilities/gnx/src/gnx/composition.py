"""The composition root: the one module that wires gnx's outbound adapters.

What gnx answers to is decided here from what is installed, through the ``gnx.commands``
contract; no command a distribution adds is named in gnx.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from gnx.adapters._out import catalog_files, entry_points, installed, projection
from gnx.domain.catalog import Component, check_layout
from gnx.domain.commands import Commands, Declaration, resolve

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence
    from pathlib import Path

    from gnx.adapters._out.projection import Projection


def components(root: Path) -> list[Component]:
    """The catalog's components under ``root/components``."""
    return catalog_files.load_components(root)


def project(root: Path, check: bool) -> Projection:
    """Project the catalog at ``root`` into plugins, or with ``check`` diff it only."""
    doc = catalog_files.load_bundles(root)
    if layout := check_layout(catalog_files.load_components(root)):
        return projection.Projection(layout=layout)
    return projection.project(root, doc, check)


def commands(own: Collection[str]) -> Commands:
    """The commands installed distributions declare, sorted against gnx's ``own``."""
    return resolve(entry_points.declared(), own)


def version() -> str:
    """``<distribution> <version>`` of the distribution that installed gnx: ``gnx 0.1.0``
    installed alone, ``gnx-sdk 0.0.1`` inside the one wheel."""
    return " ".join(installed.owner("gnx"))


def run_command(declaration: Declaration, prog: str, args: Sequence[str], *, quiet: bool) -> int:
    """Run one declared command over ``args``, as ``prog``; returns its exit code."""
    return entry_points.run(declaration, prog, args, quiet=quiet)
