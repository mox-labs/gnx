"""matrix_hardline reports the version of the distribution that installs it: its own installed
alone, ``gnx-sdk``'s from the one wheel. The metadata is faked before the package is imported, in
a process of its own, since the version is read when it is imported."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from _testing.installed import VERSION

#: The workspace directory that holds ``_testing``.
WORKSPACE = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("shape", ["separate", "one_wheel"], ids=["separate", "gnx-sdk"])
def test_matrix_hardline_reports_the_version_of_the_distribution_installing_it(shape: str) -> None:
    code = (
        "import matrix.installed as installed\n"
        f"from _testing.installed import fakes, {shape}\n"
        f"found = {shape}('matrix_hardline', 'matrix')\n"
        "vars(installed).update(fakes(found))\n"
        "import matrix_hardline\n"
        "print(matrix_hardline.__version__)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, cwd=WORKSPACE, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == VERSION
