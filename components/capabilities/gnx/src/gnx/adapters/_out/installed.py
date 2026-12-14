"""Which installed distribution holds a package, read from installed metadata.

gnx ships as its own distribution and inside one that holds several packages, so the version
to report is that of whichever distribution installed the ``gnx`` package.
"""

from __future__ import annotations

from importlib.metadata import packages_distributions, version


def owner(package: str) -> tuple[str, str]:
    """(name, version) of the one distribution the metadata says installs ``package``; else
    of the distribution named ``package``, as an editable install, whose metadata names none."""
    names = packages_distributions().get(package, [])
    name = names[0] if len(names) == 1 else package
    return name, version(name)
