"""The subjects ix can reach by an address: a program it starts, and an endpoint that is already up.

``process`` starts the subject's command for one trial, waits until it is up, and ends its
whole process group when the trial is over. ``http`` starts nothing: the subject is a URL.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any
from urllib.parse import urlsplit

from gnx.config import Config
from pydantic import AfterValidator, Field

from ix.adapters._out.processes import is_up, startable, wait_ready
from ix.extension import (
    Command,
    Duration,
    HarnessError,
    Requirement,
    SubjectError,
    Target,
    Text,
    Within,
    placeholders,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from ix.extension import Launcher


def _usable_port(url: str) -> str:
    """``url``, once its port is one: the readiness check could not ask it otherwise, so no
    trial could start."""
    try:
        _ = urlsplit(url).port  # raises for a port that is not one
    except ValueError as error:
        raise ValueError(
            f"{url!r} has no usable port ({error}): give one from 1 to 65535, or none for the "
            "scheme's"
        ) from error
    return url


Address = Annotated[str, AfterValidator(_usable_port)]


class ProcessConfig(Config):
    """The ``process`` subject's options."""

    command: Annotated[Command, Within("cwd")] = Field(
        description="the program and its arguments; the program, and each file an argument "
        "names, relative to cwd, are digested as what was tested"
    )
    url: Address | None = Field(default=None, description="where the program listens once it is up")
    ready: Address | None = Field(
        default=None,
        description="a URL that answers when the program is ready; without one, url accepting a "
        "connection",
    )
    cwd: str = Field(
        default=".", description="the directory to start it in, relative to the experiment"
    )
    env: dict[str, Text] = Field(default={}, description="environment variables to add")
    startup_timeout: Duration = Field(default=30.0, description="how long to wait for ready")


class HttpConfig(Config):
    """The ``http`` subject's options."""

    url: str = Field(description="the endpoint's base URL")
    headers: dict[str, Text] = Field(default={}, description="headers sent with every request")
    auth: str | None = Field(
        default=None,
        description="the variable that holds a bearer token, as env:TOKEN; never the token itself",
    )


def _said(path: str, limit: int = 400) -> str:
    """``: <the last of what the program wrote to stderr>``, or nothing when it wrote none."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    return f": {text[-limit:]}" if text else ""


class ProcessSubject:
    """A program started for each trial and stopped after it: up once ``ready`` answers, or,
    without one, once ``url`` accepts a connection. Offers ``pid`` (the process, which leads its
    own group) and ``url``. A :class:`~ix.extension.Preflight`: its program can be started here.

    Whose failure: a program that is not there is refused before the run starts. A command
    that cannot be started all the same, a program that exits before it is up, one that is
    not up in time, and one that dies during the probe are the subject's. An address that
    already answers before the subject was started is the harness's: something else holds
    it, and measuring that would measure the wrong thing.
    """

    def __init__(self, config: ProcessConfig, launcher: Launcher) -> None:
        self._config = config
        self._launcher = launcher

    def requirements(self, *, base: str) -> list[Requirement]:
        found = startable(self._config.command[0], base=base, cwd=self._config.cwd)
        return [] if found is None else [found]

    @asynccontextmanager
    async def reach(self, name: str, *, base: str) -> AsyncIterator[Target]:
        config = self._config
        command, url, ready = config.command, config.url, config.ready
        timeout_s = config.startup_timeout

        if (ready or url) and await is_up(ready=ready, url=url):
            raise HarnessError(
                "address_in_use",
                f"{ready or url} already answers before {name} was started; something else "
                "is listening there (a subject left by a killed run?)",
            )

        with tempfile.TemporaryDirectory(prefix="ix-subject-") as scratch:
            errors = str(Path(scratch, "stderr"))
            with open(errors, "wb") as sink:
                try:
                    process = await self._launcher.start(
                        command,
                        cwd=str(Path(base, config.cwd)),
                        env={**os.environ, **config.env},
                        stdin=asyncio.subprocess.DEVNULL,
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=sink,
                    )
                except OSError as error:
                    raise SubjectError(
                        "not_started", f"{name}: {command[0]!r} could not be started: {error}"
                    ) from error
            died: int | None = None
            try:
                state = await wait_ready(process, ready=ready, url=url, timeout_s=timeout_s)
                if state == "exited":
                    raise SubjectError(
                        "exited",
                        f"{name} exited with code {process.returncode} before it was up"
                        + _said(errors),
                    )
                if state:
                    raise SubjectError(
                        "not_ready", f"{name} was not up at {ready or url} after {timeout_s:g}s"
                    )
                facets: dict[str, Any] = {"pid": process.pid}
                if url:
                    facets["url"] = url
                yield Target(subject=name, facets=facets)
                died = process.returncode
            finally:
                await self._launcher.stop(process)
            if died is not None:
                raise SubjectError(
                    "died", f"{name} exited with code {died} during the probe" + _said(errors)
                )


def _token(auth: str) -> str:
    """The bearer token that ``auth`` (``env:NAME``) names. Raises :class:`HarnessError`
    (``auth_missing``) when it is not of that form or the variable is not set."""
    scheme, _, variable = auth.partition(":")
    if scheme != "env" or not variable:
        raise HarnessError(
            "auth_missing", f"auth is {auth!r}; write env:<NAME>, the variable that holds a token"
        )
    token = os.environ.get(variable)
    if not token:
        raise HarnessError("auth_missing", f"auth names {variable}, which is not set")
    return token


class HttpSubject:
    """An endpoint that is already running. ``auth`` names the variable that holds a bearer
    token: the token itself is never written into the experiment or the record. Offers ``url``
    and ``headers``. A :class:`~ix.extension.Preflight`: an ``auth`` that names no token is
    refused before the run starts."""

    def __init__(self, config: HttpConfig) -> None:
        self._config = config

    def requirements(self, *, base: str) -> list[Requirement]:
        """That the variable ``auth`` names is set. Neither the token nor what ``auth``
        holds when it is not of the form ``env:NAME`` is repeated: it may be a token."""
        auth = self._config.auth
        if not auth or placeholders(auth):
            return []
        scheme, _, variable = auth.partition(":")
        if scheme != "env" or not variable:
            return [
                Requirement(
                    need="auth names the variable that holds a bearer token",
                    holds=False,
                    why="auth is not of the form env:<NAME>",
                    fix="write auth: env:<NAME>, the variable that holds a token; never the "
                    "token itself",
                )
            ]
        held = bool(os.environ.get(variable))
        return [
            Requirement(
                need=f"variable {variable} is set (auth)",
                holds=held,
                why="" if held else f"auth names {variable}, which is not set",
                fix="" if held else f"set {variable} to the bearer token",
            )
        ]

    @asynccontextmanager
    async def reach(self, name: str, *, base: str) -> AsyncIterator[Target]:
        headers = dict(self._config.headers)
        if self._config.auth:
            headers["Authorization"] = f"Bearer {_token(self._config.auth)}"
        yield Target(subject=name, facets={"url": self._config.url.rstrip("/"), "headers": headers})
