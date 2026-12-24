"""Starting, readying and stopping the programs a run needs.

:class:`Launcher` is what the adapters here ask of whatever starts a child process: start it
so that it and everything it forks can be ended together, and end it. The composition root
supplies the one that does it.

:func:`wait_ready` and :func:`answers` are how a started program is known to be up: a URL
that answers, or failing that a port that accepts a connection. :func:`startable` is the
requirement that a program can be started here at all. :func:`run_to_end` runs a program that
ends by itself, and :func:`without_secrets` is what one wrote with no credential in it.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import signal
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import httpx2

from ix.domain.placeholders import placeholders
from ix.domain.ports import Requirement
from ix.domain.run import HarnessError

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from ix.extension import Launcher

#: How often a starting program is asked whether it is up.
POLL_S = 0.05

#: The most of each stream a program that ran to its end keeps, in bytes: its end, where it
#: says what failed.
OUTPUT_LIMIT = 64 * 1024

#: How long a program that has finished, or overrun, has to end with its group.
GRACE_S = 1.0

#: A variable whose name says it holds a credential, and the shortest value taken for one.
_CREDENTIAL = re.compile(r"KEY|TOKEN|SECRET|PASSW|CREDENTIAL", re.IGNORECASE)
_CREDENTIAL_MIN = 8


@dataclass(frozen=True)
class Ended:
    """A program that ran to its end: its exit code, the last :data:`OUTPUT_LIMIT` bytes of
    what it wrote as text, whether either stream held more, and how long it took from being
    started to exiting."""

    code: int
    stdout: str
    stderr: str
    truncated: bool
    duration_s: float


async def _tail(stream: asyncio.StreamReader | None) -> tuple[str, bool]:
    """The end of ``stream``, read to its end, and whether it held more."""
    if stream is None:
        return "", False
    kept = bytearray()
    cut = False
    while chunk := await stream.read(65536):
        kept += chunk
        if len(kept) > OUTPUT_LIMIT:
            del kept[: len(kept) - OUTPUT_LIMIT]
            cut = True
    return kept.decode("utf-8", errors="replace"), cut


async def run_to_end(
    launcher: Launcher,
    argv: Sequence[str],
    *,
    cwd: str,
    env: Mapping[str, str],
    timeout_s: float,
    interrupt_s: float = 0.0,
) -> Ended:
    """Run ``argv`` until it exits, and end its whole process group with it, however this
    returns. A program that cannot be started, or that runs past ``timeout_s``, is the
    harness's failure (``not_started``, ``timeout``). ``interrupt_s`` is how long one that is
    still running is first given to stop as it does on Ctrl-C, for one that cleans up then and
    not when it is terminated."""
    began = time.perf_counter()
    try:
        process = await launcher.start(
            argv,
            cwd=cwd,
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as error:
        raise HarnessError("not_started", f"{argv[0]!r} could not be started: {error}") from error

    async def exited() -> tuple[int, float]:
        return await process.wait(), time.perf_counter() - began

    try:
        async with asyncio.timeout(timeout_s):
            (out, out_cut), (err, err_cut), (code, took) = await asyncio.gather(
                _tail(process.stdout), _tail(process.stderr), exited()
            )
    except TimeoutError:
        raise HarnessError(
            "timeout", f"{argv[0]!r} ran past its timeout of {timeout_s:g}s"
        ) from None
    finally:
        if interrupt_s and process.returncode is None:
            with suppress(ProcessLookupError, TimeoutError):
                process.send_signal(signal.SIGINT)
                async with asyncio.timeout(interrupt_s):
                    await process.wait()
        await launcher.stop(process, grace_s=GRACE_S)
    return Ended(code, out, err, out_cut or err_cut, took)


def without_secrets(text: str, also: Iterable[str] = ()) -> str:
    """``text`` with every credential in it hidden: the value of each environment variable
    whose name says it is one, and each of ``also`` (a header's value). What a tool wrote goes
    into a trial's record and its report, and a tool may repeat what it was given."""
    held = {
        value: f"[{name}]" for name, value in os.environ.items() if _CREDENTIAL.search(name)
    } | dict.fromkeys(also, "[hidden]")
    for value in sorted(held, key=len, reverse=True):
        if len(value) >= _CREDENTIAL_MIN:
            text = text.replace(value, held[value])
    return text


def startable(program: str, *, base: str, cwd: str = ".") -> Requirement | None:
    """The requirement that ``program`` can be started here: a bare name is on PATH, a path
    (``./proxy``) is an executable file, relative to ``cwd`` under the directory ``base``.
    None when either holds a ``{placeholder}``: it is told when the trial starts."""
    if placeholders([program, cwd]):
        return None
    if Path(program).name != program:
        found = Path(base, cwd, program)
        if found.is_file() and os.access(found, os.X_OK):
            return Requirement(need=f"{program!r} is an executable file", holds=True)
        return Requirement(
            need=f"{program!r} is an executable file",
            holds=False,
            why=f"{program!r} is not an executable file at {found}",
            fix="correct the path (it is relative to the experiment's directory and the "
            "entry's cwd), or make the file executable",
        )
    if shutil.which(program) is not None:
        return Requirement(need=f"{program!r} on PATH", holds=True)
    return Requirement(
        need=f"{program!r} on PATH",
        holds=False,
        why=f"{program!r} is not on PATH",
        fix=f"install {program}, or name it by its path",
    )


async def answers(url: str) -> bool:
    """Whether an HTTP GET of ``url`` is answered now (any status below 500, a redirect
    included). No proxy variable reroutes it: the program asked is the one ix started."""
    try:
        async with httpx2.AsyncClient(timeout=2, trust_env=False) as client:
            response = await client.get(url)
    except (httpx2.HTTPError, httpx2.InvalidURL):
        return False
    return response.status_code < 500


async def accepts(url: str) -> bool:
    """Whether the host and port of ``url`` accept a connection now."""
    parts = urlsplit(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(parts.hostname or "127.0.0.1", port), timeout=2
        )
    except (OSError, TimeoutError):
        return False
    writer.close()
    return True


async def is_up(*, ready: str | None, url: str | None = None) -> bool:
    """Whether a program is up: its ``ready`` URL answers, or (with none) its ``url``
    accepts a connection. With neither there is nothing to ask and the answer is yes."""
    if ready:
        return await answers(ready)
    if url:
        return await accepts(url)
    return True


async def wait_ready(
    process: asyncio.subprocess.Process,
    *,
    ready: str | None,
    url: str | None = None,
    timeout_s: float,
) -> str:
    """Wait until the program is up. Returns ``""`` when it is, ``"exited"`` when the
    process ended first and ``"not_ready"`` when ``timeout_s`` passed."""
    loop = asyncio.get_running_loop()
    until = loop.time() + timeout_s
    while True:
        if process.returncode is not None:
            return "exited"
        if await is_up(ready=ready, url=url):
            # A program that died as it bound its port can leave an older one answering.
            return "exited" if process.returncode is not None else ""
        if loop.time() >= until:
            return "not_ready"
        await asyncio.sleep(POLL_S)
