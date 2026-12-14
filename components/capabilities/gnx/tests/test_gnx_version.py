"""``gnx --version`` names the distribution that installed gnx, whatever that is called.

A stand-in distribution goes first on ``sys.path`` as ``.dist-info`` metadata, with the files
its record lists, as an installer leaves them. Its ``gnx/__init__.py`` is never imported: gnx
is imported already, and its submodules are found by its own path.
"""

from __future__ import annotations

from importlib.metadata import version as installed_version
from pathlib import Path

import pytest
from click.testing import CliRunner

from gnx.adapters._in.cli import main


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "site"
    path.mkdir()
    monkeypatch.syspath_prepend(str(path))
    return path


def install(site: Path, dist: str, version: str) -> None:
    """A wheel of ``dist`` that installs the ``gnx`` package."""
    (site / "gnx").mkdir()
    (site / "gnx" / "__init__.py").write_text("")
    info = site / f"{dist.replace('-', '_')}-{version}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {dist}\nVersion: {version}\n")
    (info / "RECORD").write_text(f"gnx/__init__.py,,\n{info.name}/METADATA,,\n")


def version() -> str:
    result = CliRunner().invoke(main, ["--version"])
    assert result.exit_code == 0, result.output
    return result.stdout.strip()


def test_installed_alone_it_is_the_gnx_distribution(site: Path) -> None:
    install(site, "gnx", "0.2.0")
    assert version() == "gnx 0.2.0"


def test_inside_the_one_wheel_it_is_the_distribution_that_installs_gnx(site: Path) -> None:
    install(site, "gnx-sdk", "0.1.0")
    assert version() == "gnx-sdk 0.1.0"


def test_an_editable_install_whose_metadata_names_no_package_is_read_by_its_name() -> None:
    assert version() == f"gnx {installed_version('gnx')}"


def test_the_package_s_version_is_that_distribution_s_too(site: Path) -> None:
    import gnx

    install(site, "gnx-sdk", "0.3.0")
    assert gnx.__version__ == "0.3.0"
