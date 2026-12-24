"""``gnx --version`` names the distribution that installed gnx, whatever that is called."""

from __future__ import annotations

import pytest
from _testing.installed import Dist, installed_as
from click.testing import CliRunner

import gnx
from gnx.adapters._in.cli import main


@pytest.mark.parametrize(("dist", "version"), [("gnx", "0.2.0"), ("gnx-sdk", "0.1.0")])
def test_it_is_the_distribution_that_installs_gnx_alone_or_in_the_one_wheel(
    monkeypatch: pytest.MonkeyPatch, dist: str, version: str
) -> None:
    installed_as(monkeypatch, [Dist(dist, ["gnx/__init__.py"], version=version)])
    result = CliRunner().invoke(main, ["--version"])
    assert (result.exit_code, result.stdout.strip()) == (0, f"{dist} {version}"), result.output
    assert gnx.__version__ == version


def test_it_is_unknown_when_no_one_distribution_installs_gnx(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installed_as(monkeypatch, [])
    assert CliRunner().invoke(main, ["--version"]).stdout.strip() == "gnx 0+unknown"
