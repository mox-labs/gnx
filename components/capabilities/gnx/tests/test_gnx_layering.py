"""gnx's layers, checked on every test run: ``layers.json`` against ``src/gnx``.

The map is read by the workspace's shared checker (``components/capabilities/_testing``), as
its siblings' are. Each rule has a planted violation, so a check that stopped biting fails
here. What a prefix allowance cannot say is checked beside it:

* importing the kernel loads nothing of the command, and no file format;
* the command line reaches gnx only by ``gnx.commandline.__all__``;
* no gnx source names a package that declares a gnx command, since gnx knows its components
  through its entry-point groups alone. The one table of what each family command is for, and
  the guide that prints it, are the exception (design record, 2026-12-14, section 2), and so is
  the extension group's old name, which discovery reports;
* no other package reads or writes a registry's state but by its methods.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from importlib.metadata import entry_points
from pathlib import Path

import pytest

try:
    from _testing.layers import Plant, check, copy_tree, load, plant, plants, reaches_outside
except ImportError:  # a package run apart from its workspace has no shared checker
    pytest.skip(
        "not run from the workspace: no _testing beside the packages", allow_module_level=True
    )

from gnx import commandline
from gnx.extensions import RENAMED_FROM
from gnx.registry import Registry

PACKAGE = Path(__file__).resolve().parents[1]
SRC = PACKAGE / "src" / "gnx"
MAP = load(PACKAGE)


def test_every_file_is_in_a_layer_and_every_dependency_points_inward() -> None:
    report = check(MAP, PACKAGE)
    assert (report.errors, report.findings, report.exit_code) == ([], [], 0)
    assert report.files_in_scan == len(list(SRC.rglob("*.py")))
    assert all(count > 0 for count in report.layers.values()), report.layers


#: What a component imports. ``gnx.files`` is the kernel's too, and the one that holds YAML: a
#: component that reads documents imports it, and only then.
KERNEL = [
    "config",
    "errors",
    "extensions",
    "installed",
    "problems",
    "registry",
    "testing",
    "type_urls",
]


def test_importing_the_kernel_loads_nothing_of_the_command_and_no_file_format() -> None:
    """``gnx`` was the command line's package first: its ``__init__`` imported the catalog and the
    projection, and any ``gnx.registry`` would have brought them, and YAML, to each component."""
    kernel = {"gnx", *(f"gnx.{name}" for name in KERNEL)}
    script = (
        f"import sys\nimport {', '.join(sorted(kernel))}\n"
        "print(*sorted(m for m in sys.modules if m.split('.')[0] in "
        "{'gnx', 'click', 'rich', 'rich_click', 'yaml'}))"
    )
    ran = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=True)
    assert set(ran.stdout.split()) == kernel


def test_the_command_line_reaches_gnx_through_its_public_names_alone() -> None:
    driving = sorted((SRC / "adapters" / "_in").rglob("*.py"))
    assert reaches_outside(driving, "gnx", {"commandline"}) == []
    assert reaches_outside(driving, "commandline", commandline.__all__) == []


#: Where gnx says what each family command is for: words about them, and no import of them.
PURPOSES = {SRC / "domain" / "routes.py", SRC / "assets" / "SKILL.md"}


def test_only_the_routes_and_the_guide_name_a_package_that_declares_a_command() -> None:
    roots = {ep.module.split(".")[0] for ep in entry_points(group="gnx.commands")} - {"gnx"}
    named = [
        f"{path.relative_to(PACKAGE)}: {root}"
        for path in sorted(SRC.rglob("*"))
        if path.is_file() and path.suffix in {".py", ".md"} and path not in PURPOSES
        for root in sorted(roots)
        if re.search(
            rf"\b{re.escape(root)}\b",
            path.read_text(encoding="utf-8").replace(f'"{RENAMED_FROM}"', ""),
        )
    ]
    assert named == []


#: A registry's state: what an instance holds, every name of it private.
STATE = frozenset(vars(Registry()))


def _reads_state(file: Path) -> list[str]:
    """Each place ``file`` names a registry's state on anything but its own ``self``."""
    return [
        f"{file.name}:{node.lineno}: .{node.attr}"
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8")))
        if isinstance(node, ast.Attribute)
        and node.attr in STATE
        and not (isinstance(node.value, ast.Name) and node.value.id == "self")
    ]


def test_no_other_package_reads_or_writes_a_registry_s_state(tmp_path: Path) -> None:
    """A registry is asked by its methods, so its implementation can be replaced with no edit
    outside gnx (design record, 2026-12-24, the adaptable claim)."""
    assert all(name.startswith("_") for name in STATE), STATE
    siblings = [d for d in PACKAGE.parent.iterdir() if (d / "layers.json").is_file()]
    files = [f for d in siblings if d != PACKAGE for f in sorted((d / "src").rglob("*.py"))]
    assert len({f.relative_to(PACKAGE.parent).parts[0] for f in files}) >= 5
    assert [found for f in files for found in _reads_state(f)] == []
    planted = tmp_path / "planted.py"
    planted.write_text("class A:\n    def f(self):\n        self._points = 1\n")
    assert _reads_state(planted) == []
    planted.write_text("def f(registry, box):\n    registry._entries = {}\n    box.reg._points\n")
    assert _reads_state(planted) == ["planted.py:2: ._entries", "planted.py:3: ._points"]


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    return copy_tree(PACKAGE, tmp_path)


@pytest.mark.parametrize("violation", [pytest.param(p, id=p.rule) for p in plants(MAP, PACKAGE)])
def test_each_rule_of_the_map_bites(tree: Path, violation: Plant) -> None:
    plant(tree, violation)
    assert any(violation.finding in f for f in check(MAP, tree).findings), violation.finding
