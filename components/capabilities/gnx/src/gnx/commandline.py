"""What the ``gnx`` command is written over: the commands of the components installed beside
it, composed into one command line, and the catalog of this repository's components with their
projection into Claude Code plugins.
"""

from gnx.composition import (
    SCOPES,
    check_plugins,
    commands,
    components,
    install,
    install_command,
    plan_install,
    plugins,
    project,
    run_command,
    version,
)
from gnx.domain.catalog import Component, check_layout
from gnx.domain.commands import Commands, Declaration, refusal
from gnx.domain.errors import EXIT_CODES, EXIT_MEANINGS, EXIT_NEXT, CommandError
from gnx.domain.local import Report, Step, approval, unmet
from gnx.domain.routes import PURPOSE
from gnx.skill import skill

__all__ = [
    "CommandError",
    "Commands",
    "Component",
    "Declaration",
    "EXIT_CODES",
    "EXIT_MEANINGS",
    "EXIT_NEXT",
    "PURPOSE",
    "Report",
    "SCOPES",
    "Step",
    "approval",
    "check_layout",
    "check_plugins",
    "commands",
    "components",
    "install",
    "install_command",
    "plan_install",
    "plugins",
    "project",
    "refusal",
    "run_command",
    "skill",
    "unmet",
    "version",
]
