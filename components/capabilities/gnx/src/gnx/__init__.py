"""gnx — one command line composed from the components installed beside it, and the catalog CLI
that lists the components and projects them into Claude Code plugins.

The names below are what the command line, and any other caller, uses.
"""

from gnx.composition import commands, components, project, run_command, version
from gnx.domain.catalog import Component, check_layout
from gnx.domain.commands import Commands, Declaration, refusal
from gnx.domain.errors import EXIT_CODES, EXIT_MEANINGS, EXIT_NEXT, GnxError, Problem
from gnx.domain.routes import PURPOSE
from gnx.skill import skill


def __getattr__(name: str) -> str:
    """``__version__``: that of the distribution that installs gnx, read on first use."""
    if name == "__version__":
        return version().rsplit(" ", 1)[1]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "EXIT_CODES",
    "EXIT_MEANINGS",
    "EXIT_NEXT",
    "PURPOSE",
    "Commands",
    "Component",
    "Declaration",
    "GnxError",
    "Problem",
    "__version__",
    "check_layout",
    "commands",
    "components",
    "project",
    "refusal",
    "run_command",
    "skill",
    "version",
]
