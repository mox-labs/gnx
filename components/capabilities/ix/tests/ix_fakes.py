"""Test-only adapters: a subject, a probe and a sensor that start nothing and call nothing.

They are registered under the built-in kinds' type URLs (``process``, ``http-load``,
``timing``), so the experiments the tests write are ordinary ones and everything between the
command line and the record is the real path: the registry, the use cases, the three matrix
components, matrix's store.

A subject says how it behaves in its ``env`` option, which the ``process`` kind takes:

* ``LATENCY_MS``: the latency its trials report (default 50);
* ``FAIL``: ``subject`` (the probe finds it broken), ``harness`` (the probe breaks),
  ``sensor`` (the reading cannot be taken), ``dies`` (it dies during the probe, so the
  probe gets no answer and its release finds it gone), or ``never`` (default);
* ``FAIL_SEQS``: comma-separated trial positions the failure applies to (default: all);
* ``HOLD_S``: how long one probe takes (default 0), for runs that are stopped or killed.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from matrix import default_registry

from ix.adapters._out.documents import KindFiles
from ix.adapters._out.environments import NoEnvironment
from ix.composition import type_url_problem
from ix.composition.entry_point import register_run_path
from ix.domain import schema
from ix.domain.kind import Kinds, kinds, merged
from ix.domain.run import HarnessError, SubjectError, Target
from ix.extension import POINTS

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Mapping, Sequence

    from gnx.registry import Registry

    from ix.domain.experiment import SubjectConfig
    from ix.domain.ports import Measured
    from ix.domain.run import Interaction

#: What the fakes did in this process, in order: each subject reached, probed and released.
LOG: list[str] = []


@cache
def _builtin_kinds() -> Kinds:
    return kinds(KindFiles(packages=["ix.builtin.kinds"]).files(), grammar=type_url_problem)


def carried(family: str, kind: str, options: Mapping[str, Any]) -> dict[str, Any]:
    """``options`` as a run hands them to the adapter of the built-in ``kind`` of ``family``:
    as written, with each default the kind declares for an option they leave out. A test
    that calls an adapter directly gives it no less than ix does."""
    declared = _builtin_kinds().get(family, kind)
    assert declared is not None, f"no built-in {family} kind {kind}"
    return merged(declared.defaults(options), options)


def declare_a_probe(lab: Path) -> None:
    """Declare the probe kind ``lab.v1.probe.ask`` beside an experiment, with no adapter: what a
    lab has that wrote the declaration alone."""
    (lab / "kinds").mkdir()
    (lab / "kinds" / "ask.yaml").write_text(
        "{name: lab.v1.probe.ask, summary: A question., needs: [respondent], "
        "offers: [response, usage]}"
    )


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


class FakeSubject:
    def __init__(self) -> None:
        self.reached = 0

    @asynccontextmanager
    async def reach(self, name: str, subject: SubjectConfig, *, base: str) -> AsyncIterator[Target]:
        env = {str(k): str(v) for k, v in (subject.options.get("env") or {}).items()}
        seq = self.reached
        self.reached += 1
        LOG.append(f"reach {name}")
        try:
            yield Target(subject=name, facets={"url": subject.options.get("url", ""), "env": env})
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

    def __init__(self) -> None:
        self.applied = 0

    def budget_s(self, options: Mapping[str, Any]) -> float | None:
        return 30.0

    async def apply(
        self, options: Mapping[str, Any], target: Target, *, seed: int
    ) -> Mapping[str, Mapping[str, Any]]:
        env = target.facets["env"]
        seq = self.applied
        self.applied += 1
        LOG.append(f"apply {target.subject}")
        if _fails(env, "subject", seq):
            raise SubjectError("exited", "the fake subject died")
        if _fails(env, "harness", seq):
            raise HarnessError("tool_failed", "the fake load tool broke")
        if _fails(env, "dies", seq):
            raise HarnessError("tool_failed", "the load tool gave up: nothing answered")
        await asyncio.sleep(float(env.get("HOLD_S", "0")))
        latency = float(env.get("LATENCY_MS", "50")) * (1 + ((seed % 1000) / 1000 - 0.5) * 0.01)
        spread = {
            name: latency for name in ("min", "mean", "p50", "p90", "p95", "p99", "p999", "max")
        }
        return {
            "load": {
                # What the fake sensor reads as one it cannot.
                "tool": "broken" if _fails(env, "sensor", seq) else "fake",
                "load_model": "closed",
                "duration_s": 1.0,
                "requests": 100,
                "throughput": 1000.0 / latency,
                "sent": 100,
                "failed": 0,
                "error_rate": 0.0,
                "latency_ms": spread,
                "ttfb_ms": spread,
            }
        }


class FakeTiming:
    def watch(self, target: Target, options: Mapping[str, Any]) -> None:
        return None

    async def sense(
        self, interaction: Interaction, *, truth: Mapping[str, Any], options: Mapping[str, Any]
    ) -> Mapping[str, Measured]:
        load = interaction.observations["load"]
        if load["tool"] == "broken":
            raise RuntimeError("the fake sensor could not read this")
        return {
            "latency": dict(load["latency_ms"]),
            "ttfb": dict(load["ttfb_ms"]),
            "throughput": float(load["throughput"]),
            "error_rate": {"events": int(load["failed"]), "units": int(load["sent"])},
        }


def fake_registry(**replacing: Any) -> Registry:
    """A registry of ix's run path with the fakes as its adapters: ``process`` subjects,
    ``http-load`` probes, the ``timing`` sensor and no environment. ``replacing`` gives
    another adapter for a family (``environment=Broken``), or None to leave the family
    without one."""
    registry = default_registry(discover=False)
    register_run_path(registry)
    adapters: dict[str, tuple[str, Any]] = {
        "subject": ("process", FakeSubject),
        "probe": ("http-load", FakeLoad),
        "sensor": ("timing", FakeTiming),
        "environment": ("none", NoEnvironment),
    }
    for family, (name, build) in adapters.items():
        chosen = replacing.get(family, build)
        if chosen is not None:
            registry.register(POINTS[family], schema.url(family, name), chosen)
    return registry


def experiment(variant_ms: float = 50.0, **changes: Any) -> dict[str, Any]:
    """A ``compare`` experiment the fakes can run: a control at 50 ms and one variant."""
    url = "http://fake"
    data: dict[str, Any] = {
        "name": "fake-compare",
        "question": "Is the candidate faster than the baseline?",
        "genre": "compare",
        "subjects": {
            "baseline": {"kind": "process", "command": ["fake"], "url": url, "env": {}},
            "candidate": {
                "kind": "process",
                "command": ["fake"],
                "url": url,
                "env": {"LATENCY_MS": str(variant_ms)},
            },
        },
        "probes": [
            {
                "id": "get",
                "kind": "http-load",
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
