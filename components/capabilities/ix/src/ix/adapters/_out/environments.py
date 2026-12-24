"""The environments ix can bring up: nothing, and programs started beside the subjects."""

from __future__ import annotations

import asyncio
import os
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any
from urllib.parse import urlsplit

from gnx.config import Config
from pydantic import Field

from ix.adapters._out.processes import answers, is_up, startable, wait_ready
from ix.extension import (
    Command,
    Duration,
    HarnessError,
    StoodIn,
    Text,
    Within,
)

if TYPE_CHECKING:
    from ix.extension import Bindings, Launcher, Requirement, Scope


class NoEnvironment:
    """Nothing to bring up; and so its own stand-in in a dry run."""

    async def up(self, *, base: str, scope: Scope) -> Bindings:
        return {}

    def stand_in(self) -> StoodIn:
        return StoodIn()

    async def lost(self, bindings: Bindings) -> str | None:
        return None


class ServiceConfig(Config):
    """One program a ``process`` environment starts."""

    command: Annotated[Command, Within("cwd")] = Field(
        description="the program and its arguments; the program, and each file an argument "
        "names, relative to cwd, are digested as what was tested"
    )
    url: str | None = Field(default=None, description="where the program listens once it is up")
    ready: str | None = Field(
        default=None,
        description="a URL that answers when the program is ready; without one, it is up once "
        "it has started",
    )
    cwd: str = Field(
        default=".", description="the directory to start it in, relative to the experiment"
    )
    env: dict[str, Text] = Field(default={}, description="environment variables to add")
    startup_timeout: Duration = Field(
        default=30.0,
        description="how long it has to come up; one that is not up in time fails the run",
    )


class ProcessesConfig(Config):
    """The ``process`` environment's options."""

    services: dict[str, ServiceConfig] = Field(
        description="each program by the name a subject or a probe binds it under "
        "({<name>.url}): where it listens, and the URL that says it is up"
    )


class ProcessEnvironment:
    """Programs started before the trials and stopped when the run ends.

    Each of the ``services`` is started in order and waited for; its stop is deferred with the
    run, so it comes down however the run ends. A service that does not come up, or that is
    found down between trials, fails the run: nothing measured without it would mean what the
    experiment says.

    Each is bound with where it listens, its ``url`` (or, without one, the address of its
    ``ready`` URL), as ``host``, ``port`` and ``url``, which a subject or a probe names as
    ``{<service>.url}``. A :class:`~ix.extension.Preflight`: each program can be started here.
    """

    def __init__(self, config: ProcessesConfig, launcher: Launcher) -> None:
        self._config = config
        self._launcher = launcher
        #: Each process started, by pid: whether it is still up is asked of the process
        #: itself, never of a pid the system may have given to another since.
        self._started: dict[int, asyncio.subprocess.Process] = {}

    def requirements(self, *, base: str) -> list[Requirement]:
        programs = [
            startable(service.command[0], base=base, cwd=service.cwd)
            for service in self._config.services.values()
        ]
        return [program for program in programs if program is not None]

    async def up(self, *, base: str, scope: Scope) -> Bindings:
        bindings: Bindings = {}
        for name, service in self._config.services.items():
            ready, timeout_s = service.ready, service.startup_timeout
            if ready and await is_up(ready=ready):
                raise HarnessError(
                    "address_in_use",
                    f"{ready} already answers before service {name} was started",
                )
            try:
                process = await self._launcher.start(
                    service.command,
                    cwd=str(Path(base, service.cwd)),
                    env={**os.environ, **service.env},
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
            except OSError as error:
                raise HarnessError(
                    "not_started",
                    f"service {name}: {service.command[0]!r} could not be started: {error}",
                ) from error
            scope.defer(partial(self._launcher.stop, process))
            self._started[process.pid] = process
            state = await wait_ready(process, ready=ready, timeout_s=timeout_s)
            if state:
                raise HarnessError(
                    state,
                    f"service {name} "
                    + (
                        f"exited with code {process.returncode} before it was up"
                        if state == "exited"
                        else f"was not up at {ready} after {timeout_s:g}s"
                    ),
                )
            bindings[name] = {
                "pid": process.pid,
                **address(service.url or ready),
                **({"ready": ready} if ready else {}),
            }
        return bindings

    async def lost(self, bindings: Bindings) -> str | None:
        for name, service in bindings.items():
            process = self._started.get(int(service["pid"]))
            if process is None or process.returncode is not None:
                return f"service {name} exited"
            ready = service.get("ready")
            if ready and not await answers(ready):
                return f"service {name} no longer answers at {ready}"
        return None


def address(url: str | None) -> dict[str, Any]:
    """``host``, ``port`` and ``url`` (scheme, host and port) of where a service listens, from
    a URL it answers at; nothing for none."""
    if not url:
        return {}
    parts = urlsplit(url)
    if not parts.hostname:
        return {}
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return {}
    scheme = parts.scheme or "http"
    host = parts.hostname
    shown = f"[{host}]" if ":" in host else host
    return {"host": host, "port": port, "url": f"{scheme}://{shown}:{port}"}
