"""gnx — one command line composed from the components installed beside it, and the catalog CLI
that lists the components and projects them into Claude Code plugins.

The names below are what the command line, and any other caller, uses.
"""

from gnx.composition import commands, components, project, run_command, version
from gnx.domain.catalog import Component, check_layout
from gnx.domain.commands import Commands, Declaration, refusal
from gnx.domain.errors import EXIT_CODES, EXIT_MEANINGS, EXIT_NEXT, GnxError, Problem
from gnx.skill import skill

__version__ = "0.1.0"

__all__ = [
    "EXIT_CODES",
    "EXIT_MEANINGS",
    "EXIT_NEXT",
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
