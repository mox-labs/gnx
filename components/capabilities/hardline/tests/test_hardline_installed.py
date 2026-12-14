"""hardline reports the version of the distribution that installs the ``hardline`` package when
the metadata names exactly one (``gnx-sdk``'s from its wheel), else the one named ``hardline``
(an editable install), read on first use rather than on import."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest
from _testing.installed import VERSION, Dist, editable, one_wheel, separate, versions_as

import hardline
from hardline.adapters._out import _installed, otel

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture
def fresh() -> Iterator[None]:
    _installed.installed_version.cache_clear()
    yield
    _installed.installed_version.cache_clear()


@pytest.mark.parametrize("shape", ["separate", "gnx-sdk", "editable"])
def test_hardline_reports_the_version_of_the_distribution_that_installs_it(
    monkeypatch: pytest.MonkeyPatch, fresh: None, tmp_path: Path, shape: str
) -> None:
    found = {
        "separate": lambda: separate("hardline"),
        "gnx-sdk": lambda: one_wheel("hardline", "matrix"),
        "editable": lambda: editable(tmp_path, "hardline"),
    }[shape]()
    versions_as(monkeypatch, _installed, found)
    assert hardline.__version__ == VERSION
    assert otel._version() == VERSION


def test_a_package_two_distributions_install_reports_the_one_named_hardline(
    monkeypatch: pytest.MonkeyPatch, fresh: None
) -> None:
    both = [Dist("hardline", ["hardline/__init__.py"], version="1.0"), *one_wheel("hardline")]
    versions_as(monkeypatch, _installed, both)
    assert hardline.__version__ == "1.0"


def test_importing_hardline_and_its_command_line_reads_no_metadata() -> None:
    code = (
        "import hardline\n"
        "import hardline.adapters._in.cli\n"
        "from hardline.adapters._out._installed import installed_version\n"
        "print(installed_version.cache_info().misses)\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0"
