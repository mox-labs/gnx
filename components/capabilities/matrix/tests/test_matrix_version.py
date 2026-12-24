"""``matrix.__version__``, and what matrix's telemetry reports, is the version of the distribution
that installs matrix, whatever that is called."""

from __future__ import annotations

import pytest
from _testing.installed import VERSION, Dist, installed_as, one_wheel, reloaded, separate
from gnx.installed import distribution_of

import matrix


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
    owner = distribution_of("matrix")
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
