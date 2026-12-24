"""Test-only adapters: a subject, a probe and a sensor that start nothing and call nothing.

They are registered under the type URLs of ix's own (``process``, ``http-load``,
``timing``), so the experiments the tests write are ordinary ones and everything between the
command line and the record is the real path: the registry, the use cases, the three matrix
components, matrix's store.

A subject says how it behaves in its ``env`` option, which ``process`` takes:

* ``LATENCY_MS``: the latency its trials report (default 50);
* ``FAIL``: ``subject`` (the probe finds it broken), ``harness`` (the probe breaks),
  ``sensor`` (the reading cannot be taken), ``dies`` (it dies during the probe, so the
  probe gets no answer and its release finds it gone), or ``never`` (default);
* ``FAIL_SEQS``: comma-separated trial positions the failure applies to (default: all);
* ``HOLD_S``: how long one probe takes (default 0), for runs that are stopped or killed.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from matrix import default_registry
from pydantic import create_model

from ix.adapters._out.documents import read_genres
from ix.adapters._out.environments import NoEnvironment
from ix.composition import Root
from ix.composition.entry_point import register, register_run_path
from ix.domain import schema
from ix.domain.config import read
from ix.domain.facets import Distribution, Load
from ix.domain.run import HarnessError, SubjectError, Target
from ix.extension import GENRE, POINTS

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Mapping, Sequence

    from gnx.registry import Registry

    from ix.domain.ports import Measured, Scope
    from ix.domain.run import Bindings, Interaction
    from ix.domain.schema import DeclarationFile
    from ix.domain.types import Port, Types

#: What the fakes did in this process, in order: each subject reached, probed and released.
LOG: list[str] = []


#: How many trials the run in this process has reached a subject for, and applied a probe in:
#: a subject and a probe are built for each trial, so neither counts them.
SEQ: Counter[str] = Counter()


@cache
def shipped() -> Registry:
    """A registry of what ix ships, and nothing else installed here."""
    registry = default_registry(discover=False)
    register(registry)
    return registry


@cache
def shipped_types() -> Types:
    return Root(registry=shipped()).types()


def genre_files(lab: Path | None = None) -> list[DeclarationFile]:
    """The genre files ix ships, read, and those in ``<lab>/genres``."""
    own = {entry.type_url: entry.build for entry in shipped().entries(GENRE)}
    return list(read_genres(own, None if lab is None else str(lab)))


def config_of(port: Port, name: str, options: Mapping[str, Any]) -> Any:
    """``options`` as ix hands them to the adapter it ships as ``name``: its config, with each
    default they leave out."""
    one = shipped_types().get(port, name)
    assert one is not None, f"ix ships no {port} {name}"
    found = read(one.config, options, name, f"{port} {name}")
    assert not found.problems, found.problems
    return found.config


def made(port: Port, name: str, options: Mapping[str, Any] | None = None, **needs: Any) -> Any:
    """The adapter ix ships as ``name``, built as a run builds it: with the config ``options``
    are, and what it ``needs``."""
    entry = shipped().entry(POINTS[port], schema.url(port, name))
    if entry.config is None:
        assert not options, f"{port} {name} takes no option"
        return entry.build(**needs)
    return entry.build(config_of(port, name, options or {}), **needs)


class _Finished:
    """A process that has written what it wrote and exited."""

    def __init__(self, code: int, stdout: str, stderr: str) -> None:
        self.returncode = code
        self.stdout, self.stderr = asyncio.StreamReader(), asyncio.StreamReader()
        for stream, text in ((self.stdout, stdout), (self.stderr, stderr)):
            stream.feed_data(text.encode())
            stream.feed_eof()

    async def wait(self) -> int:
        return self.returncode


class Programs:
    """A :class:`~ix.extension.Launcher` that starts nothing: ``program`` is called with each
    command, its environment and its directory, writes the files the real one would, and
    returns ``(exit code, stdout, stderr)``. ``started`` keeps what each was given."""

    def __init__(
        self, program: Callable[[list[str], dict[str, str], Path], tuple[int, str, str]]
    ) -> None:
        self._program = program
        self.started: list[tuple[list[str], dict[str, str], Path]] = []

    async def start(self, argv: Sequence[str], **options: Any) -> Any:
        given = (list(argv), dict(options["env"]), Path(options["cwd"]))
        self.started.append(given)
        return _Finished(*self._program(*given))

    async def stop(self, process: Any, *, grace_s: float = 5.0) -> None:
        return None


def load(latency: float = 50.0, **changes: Any) -> Load:
    """A ``load`` facet in which every request took ``latency`` milliseconds."""
    spread = Distribution(**dict.fromkeys(Distribution.model_fields, latency))
    said = Load(
        tool="fake",
        load_model="closed",
        duration_s=1.0,
        requests=100,
        throughput=1000.0 / latency,
        sent=100,
        failed=0,
        error_rate=0.0,
        latency_ms=spread,
        ttfb_ms=spread,
    )
    return said.model_copy(update=changes)


class FakeSubject:
    def __init__(self, config: Any) -> None:
        self._config = config

    @asynccontextmanager
    async def reach(self, name: str, *, base: str) -> AsyncIterator[Target]:
        env = self._config.env
        seq = SEQ["reached"]
        SEQ["reached"] += 1
        LOG.append(f"reach {name}")
        try:
            yield Target(subject=name, facets={"url": self._config.url or "", "env": env})
        finally:
            LOG.append(f"release {name}")
        if _fails(env, "dies", seq):
            raise SubjectError("died", f"{name} exited during the probe")


def _fails(env: Mapping[str, str], what: str, seq: int) -> bool:
    if env.get("FAIL", "never") != what:
        return False
    listed = env.get("FAIL_SEQS", "")
    return not listed or str(seq) in listed.split(",")


class FakeLoad:
    """Reports the latency the subject was told to have, with a small jitter fixed by the
    trial's seed, so two runs of one design measure the same thing."""

    def __init__(self, config: Any) -> None:
        self._config = config

    def budget_s(self) -> float | None:
        return 30.0

    async def apply(self, target: Target, *, seed: int) -> Mapping[str, Load]:
        env = target.facets["env"]
        seq = SEQ["applied"]
        SEQ["applied"] += 1
        LOG.append(f"apply {target.subject}")
        if _fails(env, "subject", seq):
            raise SubjectError("exited", "the fake subject died")
        if _fails(env, "harness", seq):
            raise HarnessError("tool_failed", "the fake load tool broke")
        if _fails(env, "dies", seq):
            raise HarnessError("tool_failed", "the load tool gave up: nothing answered")
        await asyncio.sleep(float(env.get("HOLD_S", "0")))
        latency = float(env.get("LATENCY_MS", "50")) * (1 + ((seed % 1000) / 1000 - 0.5) * 0.01)
        # What the fake sensor reads as one it cannot.
        tool = "broken" if _fails(env, "sensor", seq) else "fake"
        return {"load": load(latency, tool=tool)}


class FakeTiming:
    def watch(self, target: Target) -> Any:
        return None

    async def sense(
        self, interaction: Interaction, *, truth: Mapping[str, Any]
    ) -> Mapping[str, Measured]:
        seen = Load.of(interaction)
        if seen.tool == "broken":
            raise RuntimeError("the fake sensor could not read this")
        return {
            "latency": seen.latency_ms.model_dump(),
            "ttfb": seen.ttfb_ms.model_dump(),
            "throughput": seen.throughput,
            "error_rate": {"events": seen.failed, "units": seen.sent},
        }


class FakeEnvironment(NoEnvironment):
    """No environment; the trials of its run are counted from 0."""

    async def up(self, *, base: str, scope: Scope) -> Bindings:
        SEQ.clear()
        return await super().up(base=base, scope=scope)


def moved(declared: Types, name: str, **options: Any) -> Types:
    """``declared`` as a later ix might have it: the type ``name`` with each of ``options``
    defaulting to another value, or read as another type (``(type, ...)``)."""
    one = declared.types[name]
    fields: dict[str, Any] = {
        option: given
        if isinstance(given, tuple)
        else (one.config.model_fields[option].rebuild_annotation(), given)
        for option, given in options.items()
    }
    later = create_model(one.config.__name__, __base__=one.config, **fields)
    return replace(declared, types={**declared.types, name: replace(one, config=later)})


def stand_for(
    registry: Registry, port: Port, name: str, build: Any, needs: set[str] | tuple[str, ...] = ()
) -> None:
    """Register ``build`` in place of the adapter ix ships as ``name``: with its config and its
    spec, under its type URL."""
    url = schema.url(port, name)
    own = shipped().entry(POINTS[port], url)
    registry.register(
        POINTS[port],
        url,
        build,
        config=own.config,
        needs=needs,
        summary=own.summary,
        declares=own.declares,
    )


def fake_registry(**replacing: Any) -> Registry:
    """A registry of ix's run path with the fakes as its adapters: ``process`` subjects,
    ``http-load`` probes, the ``timing`` sensor and no environment. ``replacing`` gives another
    adapter for a port (``environment=Broken``), or None for one that needs what nothing here
    supplies."""
    registry = default_registry(discover=False)
    register_run_path(registry)
    SEQ.clear()
    adapters: dict[Port, tuple[str, Any]] = {
        "subject": ("process", FakeSubject),
        "probe": ("http-load", FakeLoad),
        "sensor": ("timing", FakeTiming),
        "environment": ("none", FakeEnvironment),
    }
    for port, (name, build) in adapters.items():
        chosen = replacing.get(port, build)
        needs = {"what nothing supplies"} if chosen is None else set[str]()
        stand_for(registry, port, name, chosen or build, needs)
    return registry


def experiment(variant_ms: float = 50.0, **changes: Any) -> dict[str, Any]:
    """A ``compare`` experiment the fakes can run: a control at 50 ms and one variant."""
    url = "http://fake"
    data: dict[str, Any] = {
        "name": "fake-compare",
        "question": "Is the candidate faster than the baseline?",
        "genre": "compare",
        "subjects": {
            "baseline": {"type": "process", "command": ["fake"], "url": url, "env": {}},
            "candidate": {
                "type": "process",
                "command": ["fake"],
                "url": url,
                "env": {"LATENCY_MS": str(variant_ms)},
            },
        },
        "probes": [
            {
                "id": "get",
                "type": "http-load",
                "target": "{url}/x",
                "load_model": "closed",
                "duration": "1s",
            }
        ],
        "primary": {"metric": "latency", "statistic": "p50"},
        "comparison": "superiority",
        # The genre's minimum: it keeps a run's tables short.
        "repeats": 5,
    }
    data.update(changes)
    return data
