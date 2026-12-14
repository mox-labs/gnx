"""recon reports, as ``__version__`` and in its User-Agent, the distribution that installs the
``recon`` package when the metadata names exactly one (``gnx-sdk`` from its wheel), else the one
named ``recon`` (an editable install), read on first use rather than on import."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

import pytest
from _testing.installed import VERSION, editable, one_wheel, separate, versions_as

import recon
from recon.adapters._out import user_agent

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture
def fresh() -> Iterator[None]:
    user_agent.installed.cache_clear()
    yield
    user_agent.installed.cache_clear()


@pytest.mark.parametrize(
    ("shape", "distribution"),
    [("separate", "recon"), ("gnx-sdk", "gnx-sdk"), ("editable", "recon")],
)
def test_recon_names_the_distribution_that_installs_it_in_its_version_and_user_agent(
    monkeypatch: pytest.MonkeyPatch, fresh: None, tmp_path: Path, shape: str, distribution: str
) -> None:
    found = {
        "separate": lambda: separate("recon"),
        "gnx-sdk": lambda: one_wheel("recon", "matrix"),
        "editable": lambda: editable(tmp_path, "recon"),
    }[shape]()
    versions_as(monkeypatch, user_agent, found)
    assert recon.__version__ == VERSION
    assert user_agent.default_user_agent().startswith(f"{distribution}/{VERSION} ")


def test_importing_recon_and_its_command_line_reads_no_metadata() -> None:
    code = (
        "import importlib.metadata as metadata\n"
        "def refused():\n"
        "    raise AssertionError('read on import')\n"
        "metadata.packages_distributions = refused\n"
        "import recon\n"
        "import recon.adapters._out.user_agent\n"
        "import recon.adapters._in.cli\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
