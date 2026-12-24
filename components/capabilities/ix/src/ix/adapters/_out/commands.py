"""The ``command`` probe, and the two sensors that read what it leaves: ``exit-status`` and
``wall-time``.

**A command is a check of the subject.** Applying the probe runs its ``command`` once, with
the subject up: its options are filled as any probe's are (a factor's level, an option or a
facet of the subject, ``{url}``), and it runs in ``cwd``, which the run resolves against the
experiment's directory, in a process group of its own that ends when it finishes or
overruns. It leaves the facet ``output``: ``{exit_code, stdout, stderr, truncated,
duration_s}``, each stream the last :data:`~ix.adapters._out.processes.OUTPUT_LIMIT` bytes it
wrote, as text, ``truncated`` true when either wrote more, and ``duration_s`` the seconds from
starting it to its exit. ``exit-status`` reads ``exit_code`` against its ``code``, and
``wall-time`` reads ``duration_s``.

**Whose failure.** A command that cannot be started (its program is not there) and one that
runs past its ``timeout`` are the harness's: the check showed nothing, so a ``check`` reads
the trial as inconclusive, never as the subject failing. A command that runs and exits, with
any code, is an observation: what the code means is the sensor's to say.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Annotated, Any

from gnx.config import Config
from pydantic import Field

from ix.adapters._out.processes import run_to_end, startable
from ix.extension import (
    Command,
    Duration,
    Output,
    Sensed,
    Text,
    Within,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from ix.extension import Interaction, Launcher, Requirement, Target

#: How long past a command's ``timeout`` the run waits for the probe to give up, before it
#: records a harness timeout of its own.
BACKSTOP_S = 10.0


class CommandConfig(Config):
    """The ``command`` probe's options."""

    command: Annotated[Command, Within("cwd")] = Field(
        description="the program and its arguments, run with the subject up: [curl, -fsS, "
        "'{url}/health']. A {name} a factor fills, or an option or facet of the subject ({url}), "
        "is filled in; the program, and each file an argument names, relative to cwd, are "
        "digested as what was tested"
    )
    cwd: str = Field(
        default=".", description="the directory to run it in, relative to the experiment"
    )
    env: dict[str, Text] = Field(default={}, description="environment variables to add")
    timeout: Duration = Field(
        default=60.0,
        description="how long it may run before it is stopped; one that runs past it showed "
        "nothing, and the trial is the harness's failure (timeout)",
    )


class CommandProbe:
    """Runs a command once against the subject: see the module docstring. A
    :class:`~ix.extension.Preflight`: its program can be started here."""

    def __init__(self, config: CommandConfig, launcher: Launcher) -> None:
        self._config = config
        self._launcher = launcher

    def requirements(self, *, base: str) -> list[Requirement]:
        found = startable(self._config.command[0], base=base, cwd=self._config.cwd)
        return [] if found is None else [found]

    def budget_s(self) -> float:
        return self._config.timeout + BACKSTOP_S

    async def apply(self, target: Target, *, seed: int) -> dict[str, Output]:
        ended = await run_to_end(
            self._launcher,
            self._config.command,
            cwd=self._config.cwd,
            env={**os.environ, **self._config.env},
            timeout_s=self._config.timeout,
        )
        return {
            "output": Output(
                exit_code=ended.code,
                stdout=ended.stdout,
                stderr=ended.stderr,
                truncated=ended.truncated,
                duration_s=ended.duration_s,
            )
        }


class ExitStatusConfig(Config):
    """The ``exit-status`` sensor's options."""

    code: int = Field(default=0, description="the exit code that means success")


class ExitStatusSensor:
    """Whether the command a probe ran exited with ``code``. Its detail keeps the exit code
    and the end of what the command wrote to stderr."""

    def __init__(self, config: ExitStatusConfig) -> None:
        self._config = config

    def watch(self, target: Target) -> None:
        return None

    async def sense(self, interaction: Interaction, *, truth: Mapping[str, Any]) -> Sensed:
        output = Output.of(interaction)
        return Sensed(
            values={"exited_ok": output.exit_code == self._config.code},
            detail={"exit_code": output.exit_code, "stderr": output.stderr[-400:]},
        )


class WallTimeSensor:
    """How long the command a probe ran took, from being started to exiting."""

    def watch(self, target: Target) -> None:
        return None

    async def sense(
        self, interaction: Interaction, *, truth: Mapping[str, Any]
    ) -> dict[str, float]:
        return {"wall_time": Output.of(interaction).duration_s * 1000}
