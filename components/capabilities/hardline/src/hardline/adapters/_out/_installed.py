"""The version hardline reports: that of the distribution that installs the ``hardline``
package, when the installed metadata names exactly one (``gnx-sdk``, from its wheel); else that
of the distribution named ``hardline`` (an editable install, which the metadata names nowhere).

Reporting a version is no trust decision, so this is not matrix's ownership check; every
member keeps a copy this short (hardline imports nothing of matrix, ruling HO2).
"""

from __future__ import annotations

import functools
from importlib.metadata import PackageNotFoundError, packages_distributions, version


@functools.cache
def installed_version() -> str:
    """Read on first use and kept: the metadata takes a tenth of a second or more to read."""
    named = set(packages_distributions().get("hardline", ()))
    try:
        return version(named.pop() if len(named) == 1 else "hardline")
    except PackageNotFoundError:  # running from a source tree that was never installed
        return "0+unknown"
