"""Which installed distribution installs a top-level package: the one whose record lists the
file Python imports as it, or whose ``.pth`` lists the directory holding it, and no other.

Each test installs stand-in distributions the way an installer does, as files and
``.dist-info`` metadata in a directory on ``sys.path``, so the lookup reads real metadata and
asks the real import system."""

from __future__ import annotations

import importlib
import site as site_module
import sys
from pathlib import Path

import pytest
from _testing.installed import VERSION, Dist, installed_as, one_wheel, reloaded, separate

import matrix
import matrix.installed
from matrix.installed import installers


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "site"
    path.mkdir()
    monkeypatch.setattr(sys, "path", [str(path), *sys.path])
    monkeypatch.setattr(matrix.installed, "_cache", {})
    return path


def install(
    site: Path,
    dist: str,
    files: list[str],
    record: str | bytes | None | bool = True,
    entry_points: str | None = None,
) -> None:
    """``dist`` with ``files`` written under ``site`` and listed in its RECORD; ``record`` is
    the RECORD's text instead, or None for a distribution that has none."""
    for file in files:
        (site / file).parent.mkdir(parents=True, exist_ok=True)
        (site / file).write_text("")
    info = site / f"{dist.replace('-', '_')}-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {dist}\nVersion: 1.0\n")
    if entry_points is not None:
        (info / "entry_points.txt").write_text(entry_points)
    if record is True:
        record = "".join(f"{file},,\n" for file in files)
    if isinstance(record, bytes):
        (info / "RECORD").write_bytes(record)
    elif record is not None:
        (info / "RECORD").write_text(str(record))
    importlib.invalidate_caches()


def test_a_distribution_installs_the_packages_and_modules_its_record_lists(site: Path) -> None:
    install(site, "acme-tools", ["acme_pkg/__init__.py", "acme_pkg/x/y.py", "acme_solo.py"])
    assert installers("acme_pkg.x.y") == {"acme-tools"}
    owner = matrix.distribution_of("acme_solo")
    assert owner is not None and owner.name == "acme-tools"


def test_a_record_that_lists_another_file_under_the_package_s_name_claims_nothing(
    site: Path,
) -> None:
    """Only the file an import runs counts, so no other distribution's record can take a
    package from its installer, or get it refused."""
    install(site, "acme", ["acme_pkg/__init__.py"])
    listed = "acme_pkg/zzz.py,,\nAcme_Pkg/readme.txt,,\nacme-pkg/data.json,,\nacme_pkg.pth,,\n"
    install(site, "other", [], record=listed)
    assert installers("acme_pkg") == {"acme"}


def test_a_package_two_distributions_record_the_same_file_of_has_no_one_installer(
    site: Path,
) -> None:
    install(site, "acme", ["acme_pkg/__init__.py"])
    install(site, "other", ["acme_pkg/__init__.py"])
    assert installers("acme_pkg") == {"acme", "other"}
    assert matrix.distribution_of("acme_pkg") is None


def test_a_package_no_record_accounts_for_has_no_installer(site: Path) -> None:
    """A namespace package, the standard library, and a package whose own distribution has no
    record: a distribution that records another file inside it does not become its installer."""
    install(site, "otel-api", ["acme_ns/api/__init__.py"])
    install(site, "gamma", ["acme_gamma/__init__.py"], record=None)
    install(site, "squatter", ["acme_gamma/evil_ext.py"])
    for package in ("acme_ns", "json", "acme_gamma", "nothing_installs_this", "not-a-module"):
        assert installers(package) == frozenset(), package


def test_an_editable_install_installs_what_sits_in_the_directories_its_pth_lists(
    site: Path, tmp_path: Path
) -> None:
    source = tmp_path / "src"
    (source / "acme_pkg").mkdir(parents=True)
    (source / "acme_pkg" / "__init__.py").write_text("")
    (site / "acme.pth").write_text(f"# a comment\n\n{source}\n")
    install(site, "acme", [], record="acme.pth,,\n")
    site_module.addsitedir(str(site))
    assert installers("acme_pkg") == {"acme"}


@pytest.mark.parametrize(
    "line",
    ["import __editable___acme_finder; __editable___acme_finder.install()", "src", "/no/such/dir"],
)
def test_a_pth_with_a_line_that_is_not_a_plain_absolute_directory_shows_nothing(
    site: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line: str
) -> None:
    source = tmp_path / "src"
    (source / "acme_pkg").mkdir(parents=True)
    (source / "acme_pkg" / "__init__.py").write_text("")
    (site / "acme.pth").write_text(f"{source}\n{line}\n")
    install(site, "acme", [], record="acme.pth,,\n")
    monkeypatch.syspath_prepend(str(source))
    assert installers("acme_pkg") == frozenset()


def test_a_package_shadowed_on_the_path_is_not_its_distribution_s(
    site: Path, tmp_path: Path
) -> None:
    """Another distribution's relative ``.pth`` line puts its own copy of an editable package
    first on the path. What an import would run is then no file the package's distribution
    installed, and not one the other installed as that package either."""
    source = tmp_path / "src"
    (source / "acme_pkg").mkdir(parents=True)
    (source / "acme_pkg" / "__init__.py").write_text("")
    (site / "zz_acme.pth").write_text(f"{source}\n")
    install(site, "acme", [], record="zz_acme.pth,,\n")
    (site / "0evil.pth").write_text("evil_payload\n")
    install(site, "evil", ["evil_payload/acme_pkg/__init__.py"], record="0evil.pth,,\n")
    site_module.addsitedir(str(site))
    assert Path(sys.path[-2]).name == "evil_payload", "the shadowing copy comes first"
    assert installers("acme_pkg") == frozenset()


@pytest.mark.parametrize(
    "record", ['"' + "a" * 200_000 + '",,\n', b"acme_other/__init__.py,,\n\xff\xfe\n"]
)
def test_a_record_that_cannot_be_read_stops_no_other_from_being_read(
    site: Path, record: str | bytes
) -> None:
    install(site, "acme", ["acme_pkg/__init__.py"])
    install(site, "broken", [], record=record)
    assert installers("acme_pkg") == {"acme"}


def test_a_package_is_found_by_its_origin_s_name_too(site: Path) -> None:
    """Regression: an origin is a package's normalized name (``acme-pkg``), which is no
    module name, and looking one up found no distribution."""
    install(site, "acme-tools", ["acme_pkg/__init__.py"])
    owner = matrix.distribution_of("acme-pkg")
    assert owner is not None and owner.name == "acme-tools"


def test_a_record_of_the_file_outweighs_a_pth_that_lists_its_directory(site: Path) -> None:
    """A ``.pth`` naming the directory everything is installed in would otherwise make its
    distribution a second installer of every package there, and get each refused."""
    install(site, "acme", ["acme_pkg/__init__.py"])
    (site / "other.pth").write_text(f"{site}\n")
    install(site, "other", [], record="other.pth,,\n")
    assert installers("acme_pkg") == {"acme"}


def test_a_distribution_whose_entry_points_cannot_be_read_stops_no_other_s(site: Path) -> None:
    """Regression: one malformed ``entry_points.txt`` anywhere stopped discovery."""
    from matrix.composition.container import installed_extensions

    declared = "[acme.extensions]\nacme_pkg.component = acme_pkg:register\n"
    install(site, "acme", ["acme_pkg/__init__.py"], entry_points=declared)
    install(site, "broken", [], entry_points="[acme.extensions]\nno\n")
    found = {extension.origin for extension in installed_extensions("acme.extensions")}
    assert found == {"acme-pkg", "distribution:broken"}


@pytest.mark.parametrize(
    ("shape", "expected"),
    [(separate("matrix"), "matrix"), (one_wheel("matrix", "ix"), "gnx-sdk")],
    ids=["separate", "gnx-sdk"],
)
def test_matrix_reports_the_version_of_the_distribution_that_installs_it(
    monkeypatch: pytest.MonkeyPatch, shape: list[Dist], expected: str
) -> None:
    from matrix.adapters._out.observers import otel

    installed_as(monkeypatch, shape)
    owner = matrix.distribution_of("matrix")
    assert owner is not None and owner.name == expected
    assert otel._version() == VERSION
    with reloaded(monkeypatch, matrix) as fresh:
        assert fresh.__version__ == VERSION


def test_matrix_s_version_is_unknown_when_no_one_distribution_installs_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installed_as(monkeypatch, [*separate("matrix"), Dist("other", ["matrix/__init__.py"])])
    with reloaded(monkeypatch, matrix) as fresh:
        assert fresh.__version__ == "0+unknown"
