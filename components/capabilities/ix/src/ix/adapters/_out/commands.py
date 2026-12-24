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
from typing import TYPE_CHECKING, Any

from ix.adapters._out.processes import run_to_end, startable
from ix.extension import HarnessError, Sensed, duration_of

if TYPE_CHECKING:
    from collections.abc import Mapping

    from ix.extension import Interaction, Launcher, Requirement, Target

#: How long past a command's ``timeout`` the run waits for the probe to give up, before it
#: records a harness timeout of its own.
BACKSTOP_S = 10.0


def _limit(options: Mapping[str, Any]) -> float:
    """How long the command may run: its ``timeout``. Raises :class:`HarnessError`
    (``option``) for one a cell filled with what is not a duration."""
    try:
        return duration_of(options, "timeout")
    except ValueError as error:
        raise HarnessError("option", str(error)) from error


class CommandProbe:
    """Runs a command once against the subject: see the module docstring. A
    :class:`~ix.extension.Preflight`: its program can be started here."""

    def __init__(self, launcher: Launcher) -> None:
        self._launcher = launcher

    def requirements(self, options: Mapping[str, Any], *, base: str) -> list[Requirement]:
        """That its program can be started here."""
        command = options.get("command")
        if not isinstance(command, list | tuple) or not command:
            return []  # the kind's declaration reports it
        found = startable(str(command[0]), base=base, cwd=str(options["cwd"]))
        return [] if found is None else [found]

    def budget_s(self, options: Mapping[str, Any]) -> float | None:
        return _limit(options) + BACKSTOP_S

    async def apply(
        self, options: Mapping[str, Any], target: Target, *, seed: int
    ) -> Mapping[str, Mapping[str, Any]]:
        added = {str(key): str(value) for key, value in (options.get("env") or {}).items()}
        ended = await run_to_end(
            self._launcher,
            [str(part) for part in options["command"]],
            cwd=str(options["cwd"]),
            env={**os.environ, **added},
            timeout_s=_limit(options),
        )
        return {
            "output": {
                "exit_code": ended.code,
                "stdout": ended.stdout,
                "stderr": ended.stderr,
                "truncated": ended.truncated,
                "duration_s": ended.duration_s,
            }
        }


class ExitStatusSensor:
    """Whether the command a probe ran exited with ``code``. Its detail keeps the exit code
    and the end of what the command wrote to stderr."""

    def watch(self, target: Target, options: Mapping[str, Any]) -> None:
        return None

    async def sense(
        self, interaction: Interaction, *, truth: Mapping[str, Any], options: Mapping[str, Any]
    ) -> Sensed:
        output = interaction.observations["output"]
        code = int(output["exit_code"])
        return Sensed(
            values={"exited_ok": code == int(options["code"])},
            detail={"exit_code": code, "stderr": str(output.get("stderr", ""))[-400:]},
        )


class WallTimeSensor:
    """How long the command a probe ran took, from being started to exiting."""

    def watch(self, target: Target, options: Mapping[str, Any]) -> None:
        return None

    async def sense(
        self, interaction: Interaction, *, truth: Mapping[str, Any], options: Mapping[str, Any]
    ) -> dict[str, float]:
        return {"wall_time": float(interaction.observations["output"]["duration_s"]) * 1000}
