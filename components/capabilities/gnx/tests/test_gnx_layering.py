"""gnx's layers, checked on every test run: ``layers.json`` against ``src/gnx``.

The map is read by the workspace's shared checker (``components/capabilities/_testing``), as
its siblings' are. Each rule has a planted violation, so a check that stopped biting fails
here. Two things a prefix allowance cannot say are checked beside it: the command line
reaches gnx only by ``gnx.__all__``, and no gnx source names a package that declares a gnx
command, since gnx composes components through the ``gnx.commands`` contract alone. The one
table of what each family command is for, and the guide that prints it, are the exception
(design record, 2026-12-14, section 2).
"""

from __future__ import annotations

import re
from importlib.metadata import entry_points
from pathlib import Path

import pytest

try:
    from _testing.layers import Plant, check, copy_tree, load, plant, plants, reaches_outside
except ImportError:  # a package run apart from its workspace has no shared checker
    pytest.skip(
        "not run from the workspace: no _testing beside the packages", allow_module_level=True
    )

import gnx

PACKAGE = Path(__file__).resolve().parents[1]
SRC = PACKAGE / "src" / "gnx"
MAP = load(PACKAGE)


def test_every_file_is_in_a_layer_and_every_dependency_points_inward() -> None:
    report = check(MAP, PACKAGE)
    assert (report.errors, report.findings, report.exit_code) == ([], [], 0)
    assert report.files_in_scan == len(list(SRC.rglob("*.py")))
    assert all(count > 0 for count in report.layers.values()), report.layers


def test_the_command_line_reaches_gnx_through_its_public_names_alone() -> None:
    driving = sorted((SRC / "adapters" / "_in").rglob("*.py"))
    assert reaches_outside(driving, "gnx", gnx.__all__) == []


#: Where gnx says what each family command is for: words about them, and no import of them.
PURPOSES = {SRC / "domain" / "routes.py", SRC / "assets" / "SKILL.md"}


def test_only_the_routes_and_the_guide_name_a_package_that_declares_a_command() -> None:
    roots = {ep.module.split(".")[0] for ep in entry_points(group="gnx.commands")} - {"gnx"}
    named = [
        f"{path.relative_to(PACKAGE)}: {root}"
        for path in sorted(SRC.rglob("*"))
        if path.is_file() and path.suffix in {".py", ".md"} and path not in PURPOSES
        for root in sorted(roots)
        if re.search(rf"\b{re.escape(root)}\b", path.read_text(encoding="utf-8"))
    ]
    assert named == []


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    return copy_tree(PACKAGE, tmp_path)


@pytest.mark.parametrize("violation", [pytest.param(p, id=p.rule) for p in plants(MAP, PACKAGE)])
def test_each_rule_of_the_map_bites(tree: Path, violation: Plant) -> None:
    plant(tree, violation)
    assert any(violation.finding in f for f in check(MAP, tree).findings), violation.finding
