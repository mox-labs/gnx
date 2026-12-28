"""The composition root: the one place adapters meet ports.

It names recon's built-ins (:func:`builtins`): each built-in adapter module's own
``register(registry)`` (collector types, source kinds, converters, deliverers, the
``$markitdown`` transform) and the pure transforms, which recon registers from its
``gnx.extensions`` entry points exactly as a third party registers its own
(``recon._registry``); and it reads the installed ones back from there (:func:`load_plugins`).
A plugin that fails to load is reported as a ``BrokenPlugin`` and left out; every other plugin
still loads.

:func:`root` binds the rest: missions as files under the project root, archives as
directories of JSONL, DuckDB for queries, the system clock, httpx2 for HTTP, a shell for
commands, credentials and capture logs over each mission's files, and telemetry to two sinks:
the survey's event log in its archive, always, and OpenTelemetry's API, which exports only when
the application has installed an SDK. It holds no policy of its own: what each collector type
is handed, and what recon holds every type to, is the application's
(``recon.core.application.collectors``, ``recon.core.application.items``).

recon is a library here, so the root never installs OpenTelemetry's SDK: OpenTelemetry's
guidance is that libraries use the API and applications configure the SDK.
:func:`configure_telemetry` is what an application calls to do that from ``OTEL_*``; the
command line is such an application.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from recon.adapters._out.archive_files import ArchiveFiles
from recon.adapters._out.capture_files import MissionCaptureLogs
from recon.adapters._out.cli_collector import PopenRunner
from recon.adapters._out.credentials import Credentials
from recon.adapters._out.duckdb_query import DuckdbJoin, DuckdbQuery, TableFiles
from recon.adapters._out.event_channel import ThreadChannel
from recon.adapters._out.mission_files import MissionFiles, find_project
from recon.adapters._out.mission_layout import JOINS, mission_dir
from recon.adapters._out.otel_telemetry import OtelEvents, export_from_env
from recon.adapters._out.schedule_files import ScheduleFiles
from recon.adapters._out.schedulers import (
    host_platform,
    make_scheduler,
    run_command,
    safe_path,
    scheduler_commands,
    this_recon,
)
from recon.adapters._out.subscription_files import SubscriptionFiles
from recon.adapters._out.system_clock import SystemClock
from recon.adapters._out.user_agent import default_user_agent
from recon.adapters._out.user_agent import recon_version as recon_version
from recon.core.application.collection import Collection
from recon.core.application.collectors import (
    ActCollectors,
    CollectorPorts,
    MissionPorts,
    build_collectors,
    stand_ins,
)
from recon.core.application.stream import StreamStop as StreamStop
from recon.core.domain.errors import UsageError
from recon.core.domain.normalize import BUILTIN_TRANSFORMS
from recon.core.domain.telemetry import Telemetry
from recon.observe.application.changes import MEMORY_KEYS
from recon.observe.application.deliverers import Deliverers
from recon.observe.application.observation import Observation
from recon.observe.domain.scheduling import ScheduleHost

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from datetime import datetime

    from gnx.problems import Problem

    from recon._registry import Register
    from recon.core.application.collection import ChannelFactory
    from recon.core.domain.archives import Store
    from recon.core.domain.clock import Clock
    from recon.core.domain.collector import Plugins, Transform
    from recon.core.domain.credentials import Credentials as CredentialsPort
    from recon.core.domain.deadline import Deadline
    from recon.core.domain.http import Reply, Requester
    from recon.core.domain.models import ReconConfig
    from recon.core.domain.ratelimit import RateLimiter
    from recon.core.domain.schedule import Platform
    from recon.core.domain.shell import ShellRunner
    from recon.core.domain.telemetry import Channel, EventSink
    from recon.observe.domain.joins import KeyJoin
    from recon.observe.domain.scheduling import Scheduler

#: Builds a survey's Requester, reporting through the survey's telemetry, keeping to its
#: deadline and drawing from its rate limiter, which every collector of the survey shares.
type RequesterFactory = Callable[[Telemetry, Deadline, RateLimiter], Requester]


@dataclass(frozen=True)
class Recon:
    """recon, opened over one project: the collect core's driving port (``collection``: an
    act planned and run, a stream read into windows, SQL over what was landed, missions made)
    and the observe layer's (``observation``: a mission planned and surveyed over time, its
    streams, what changed, subscriptions and their delivery, schedules, status)."""

    collection: Collection
    observation: Observation


def builtins() -> tuple[tuple[Register, ...], dict[str, Transform]]:
    """recon's own built-ins: each built-in adapter module's ``register(registry)``, and the
    pure transforms by their short names: what recon registers at its points
    (``recon._registry.register``)."""
    from recon.adapters._out import (
        api_collector,
        capture_collector,
        cli_collector,
        command_deliverer,
        markitdown_converter,
        mcp_collector,
        parsing,
        sse_collector,
        tail_collector,
        webhook_deliverer,
    )

    registers: tuple[Register, ...] = (
        api_collector.register,
        cli_collector.register,
        capture_collector.register,
        mcp_collector.register,
        tail_collector.register,
        sse_collector.register,
        parsing.register,
        markitdown_converter.register,
        command_deliverer.register,
        webhook_deliverer.register,
    )
    return registers, dict(BUILTIN_TRANSFORMS)


def load_plugins(extensions: Iterable[Register] = ()) -> Plugins:
    """Every collector type, source kind, converter, transform and deliverer registered at
    recon's points in the registry, recon's own and every installed extension's, and each of
    ``extensions`` registers in-process; each collector type and deliverer built once with
    stand-in needs to read what it declares; with what failed to load. Raises UsageError for
    an extension given that takes a type URL registered already."""
    from recon import _registry

    return _registry.plugins(extensions, stand_ins=stand_ins(SystemClock(), default_user_agent()))


def root(
    env: Mapping[str, str] | None = None,
    *,
    project: Path | None = None,
    clock: Clock | None = None,
    plugins: Plugins | None = None,
    archives: Callable[[Path], Store] | None = None,
    requester: RequesterFactory | None = None,
    shell: ShellRunner | None = None,
    channel: ChannelFactory | None = None,
    schedulers: Callable[[Platform | None], Scheduler] | None = None,
    schedule_host: ScheduleHost | None = None,
    local: Callable[[datetime], datetime] | None = None,
    key_join: Callable[[str], KeyJoin] | None = None,
    memory_keys: int = MEMORY_KEYS,
) -> Recon:
    """recon wired to this process: missions under ``project`` (default: the project root of
    the working directory), and the environment ``env`` (default: the process environment).
    Installs nothing of OpenTelemetry's: see :func:`configure_telemetry`.

    Each port the rest names is bound to its real adapter unless one is given: the clock,
    the installed plugins, the archives (``archives`` builds them over the project's
    ``.recon`` directory; they are the landing, what is read back, and the files DuckDB
    queries), the survey's Requester (built per survey by
    ``requester`` from the survey's telemetry), the shell, and each survey's event channel
    (``channel``, default a :class:`ThreadChannel` with its defaults),
    the operating system's scheduler of each platform (``schedulers``: the user's own
    launchd, systemd or crontab, run by their commands), what a scheduled tick runs
    (``schedule_host``: this installation's ``recon`` command, and the ``PATH`` of ``env``
    kept to absolute directories no other user can write), ``local``, the clock's time as
    the host's local time, which every scheduler keeps its calendar in, and the join of a
    mission's change detection's large comparisons (``key_join``, by the mission's name;
    default DuckDB's, spilling under the mission), each of more than ``memory_keys`` keys
    (200,000 by default; fewer is joined in memory). What each of a
    mission's subscriptions acked is kept beside the mission, in its files, and each delivery is
    given by the deliverer its ``deliver:`` names, one of the plugins', a program it starts
    having the ``PATH`` a scheduled tick runs with.
    A test's root is this one with fakes given for the ports it stands in for."""
    clock = clock or SystemClock()
    process_env = os.environ if env is None else env
    plugins = plugins if plugins is not None else load_plugins()
    found, found_by = (project.resolve(), "argument") if project else find_project(Path.cwd())
    missions = MissionFiles(found, clock)
    home = missions.root
    store = archives(home) if archives is not None else ArchiveFiles(home, clock)
    if not isinstance(store, TableFiles):
        raise UsageError(
            f"the landing given ({type(store).__name__}) keeps its tables where recon's query "
            "engine cannot read them",
            fix="land into recon's archive directory (no landing), or one built over another "
            "directory: recon.open(landing=...) with recon's own archive store",
        )
    runner = shell or PopenRunner()
    ports = CollectorPorts(
        requester=requester or partial(_http_requester, clock),
        shell=runner,
        user_agent=default_user_agent(),
        clock=clock,
        project=missions.project,
    )

    def telemetry(
        events: EventSink | None, channel: Channel | None, reads: Clock | None = None, /
    ) -> Telemetry:
        otel = OtelEvents(recon_version())
        sinks: list[EventSink] = [otel if channel is None else channel.sink(otel)]
        if events is not None:
            sinks.insert(0, events)
        return Telemetry(sinks, reads or clock)

    def collectors(
        mission: str,
        config: ReconConfig,
        telemetry: Telemetry,
        deadline: Deadline,
        /,
    ) -> ActCollectors:
        directory = mission_dir(home, mission)
        own = MissionPorts(
            credentials=partial(_credentials, directory, runner),
            capture_logs=MissionCaptureLogs(directory),
            roots=(directory,),
        )
        return build_collectors(plugins, ports, process_env, own, config, telemetry, deadline)

    host = schedule_host or ScheduleHost(
        this_recon(), safe_path(process_env.get("PATH", ""), project=found)
    )
    collection = Collection(
        missions=missions,
        landing=store,
        archives=store,
        query=DuckdbQuery(store),
        clock=clock,
        plugins=plugins,
        build_collectors=collectors,
        telemetry=telemetry,
        env=process_env,
        version=recon_version(),
        root_found_by=found_by,
        channel=channel or ThreadChannel,
    )
    observation = Observation(
        collection=collection,
        missions=missions,
        archives=store,
        clock=clock,
        schedulers=schedulers or partial(_scheduler, process_env),
        schedule_store=ScheduleFiles(home),
        schedule_host=host,
        local=local or _local,
        key_join=key_join if key_join is not None else partial(_mission_join, home),
        memory_keys=memory_keys,
        subscriptions=SubscriptionFiles(home),
        giving=Deliverers(
            installed=plugins.deliverers,
            env=process_env,
            path=host.path,
            project=missions.project,
            clock=clock,
            post=_post,
            credentials=lambda mission, readable: Credentials(readable, mission_dir(home, mission)),
        ).giving,
    )
    return Recon(collection, observation)


def open_session(
    project: Path | None = None,
    *,
    extensions: Iterable[Register] = (),
    landing: Store | None = None,
) -> Recon:
    """recon opened over ``project`` (default: the git root of the working directory, or the
    working directory outside a repository), with the installed collector types and transforms
    and the ones each of ``extensions`` registers in-process, its acts landing in ``landing``
    (default: the project's archive directory). Each call opens a session of its own."""
    plugins = load_plugins(extensions)
    given = None if landing is None else (lambda home: landing)
    return root(project=project, plugins=plugins, archives=given)


#: The session each project's module functions run over, made on first use.
_DEFAULTS: dict[tuple[Path, bool], Recon] = {}
_DEFAULTS_HELD = threading.Lock()


def default(project: Path | None = None) -> Recon:
    """The session the module functions run over for ``project`` (None: the project the working
    directory is in, found again each call), opened once and kept: the plugins and adapters of
    its first use, the environment as it is at each call."""
    key = (project.resolve(), True) if project is not None else (find_project(Path.cwd())[0], False)
    with _DEFAULTS_HELD:
        if key not in _DEFAULTS:
            _DEFAULTS[key] = root(project=project)
        return _DEFAULTS[key]


def _scheduler(env: Mapping[str, str], platform: Platform | None) -> Scheduler:
    """The user's own scheduler of ``platform`` (None: this host's), run by its commands."""
    home = Path(env.get("HOME") or Path.home())
    configured = env.get("XDG_CONFIG_HOME", "")
    config_home = Path(configured) if configured.startswith("/") else home / ".config"
    return make_scheduler(
        platform or host_platform(env), home=home, config_home=config_home, uid=os.getuid(),
        run=run_command, commands=scheduler_commands(),
    )  # fmt: skip


def _mission_join(home: Path, mission: str) -> KeyJoin:
    """DuckDB's join of a large told index, spilling under the mission's own directory."""
    return DuckdbJoin(scratch=mission_dir(home, mission) / JOINS)


def _local(at: datetime) -> datetime:
    """``at`` in the host's local time, which every scheduler keeps its calendar in."""
    return at.astimezone()


def _credentials(
    directory: Path, shell: ShellRunner, env: Mapping[str, str], deadline: Deadline
) -> CredentialsPort:
    """A type's credentials for one act: over the environment it may read, a relative
    ``file:`` the mission's, a helper run through the shell within the act's deadline."""
    return Credentials(env, directory, shell, deadline)


def _http_requester(
    clock: Clock, telemetry: Telemetry, deadline: Deadline, rate_limiter: RateLimiter
) -> Requester:
    """The survey's Requester over httpx2, imported only when a survey runs, so planning and
    status never import it."""
    from recon.adapters._out.http_requester import HttpRequester

    return HttpRequester(rate_limiter, clock, telemetry, deadline=deadline)


def _post(url: str, body: bytes, headers: Mapping[str, str], *, timeout_s: float) -> Reply:
    """The Post port over httpx2, imported only when one is sent, under recon's User-Agent, and
    timed by the system's clock, as a command's run is, whatever clock the session was given."""
    from recon.adapters._out.http_requester import post

    named = {"user-agent": default_user_agent(), **headers}
    return post(url, body, named, timeout_s=timeout_s, clock=SystemClock())


def configure_telemetry(env: Mapping[str, str] | None = None) -> list[Problem]:
    """For an application: install OpenTelemetry's SDK from the ``OTEL_*`` variables in
    ``env`` (default: the process environment), for each signal they ask for whose provider
    is not installed yet; return warnings for what they ask and cannot get."""
    return export_from_env(os.environ if env is None else env, recon_version())
