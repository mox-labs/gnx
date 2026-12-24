"""What the ``gnx`` command is written over: the commands of the components installed beside
it, composed into one command line, and the catalog of this repository's components with their
projection into Claude Code plugins.
"""

from gnx.composition import commands, components, project, run_command, version
from gnx.domain.catalog import Component, check_layout
from gnx.domain.commands import Commands, Declaration, refusal
from gnx.domain.errors import EXIT_CODES, EXIT_MEANINGS, EXIT_NEXT, CommandError
from gnx.domain.routes import PURPOSE
from gnx.skill import skill

__all__ = [
    "EXIT_CODES",
    "EXIT_MEANINGS",
    "EXIT_NEXT",
    "PURPOSE",
    "CommandError",
    "Commands",
    "Component",
    "Declaration",
    "check_layout",
    "commands",
    "components",
    "project",
    "refusal",
    "run_command",
    "skill",
    "version",
]
