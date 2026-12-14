"""The User-Agent every HTTP collector sends unless its source sets ``user_agent:``: what is
calling and where to read about it, and the version recon reports.

Both name the distribution that installs the ``recon`` package when the installed metadata
names exactly one (``gnx-sdk``, from its wheel), else the one named ``recon`` (an editable
install, which the metadata names nowhere). Reporting a version is no trust decision, so this is
not matrix's ownership check, and recon keeps its own copy of the rule.

Its own module, without the HTTP client, so a plan can show the header a run would send.
"""

from __future__ import annotations

import functools
from importlib.metadata import PackageNotFoundError, packages_distributions, version


@functools.cache
def installed() -> tuple[str, str]:
    """The distribution that installs recon, and its version. Read on first use and kept: the
    metadata takes a tenth of a second or more to read."""
    named = set(packages_distributions().get("recon", ()))
    distribution = named.pop() if len(named) == 1 else "recon"
    try:
        return distribution, version(distribution)
    except PackageNotFoundError:  # running from a source tree that was never installed
        return "recon", "0+unknown"


def recon_version() -> str:
    """The version of the distribution that installs recon."""
    return installed()[1]


def default_user_agent() -> str:
    """``<distribution>/<version>``, and where to read about it."""
    distribution, release = installed()
    return f"{distribution}/{release} (+https://github.com/mox-labs/gnx)"
