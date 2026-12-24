"""The ``http-load`` probe, driven by k6.

One application is one k6 run: an optional warm-up, then the measured load for a fixed time.
The script takes its settings from the environment, so nothing an experiment writes is
interpolated into code and a credential is never written to disk.

It leaves the facet ``load``: ``{tool, load_model, duration_s, requests, throughput, sent,
failed, error_rate, dropped, latency_ms: {...}, ttfb_ms: {...}}``, the two distributions keyed by
``min, mean, p50, p90, p95, p99, p999, max``. ``latency_ms`` runs from request sent to
response complete, ``ttfb_ms`` to the first byte. Both distributions count the requests
the subject answered successfully, so a fast refusal never reads as a fast answer.

Every request sent in the measured window is waited for, past the window if need be, until
it is answered or its ``timeout`` runs out, so a request the subject never answers is a
failure, not a request nobody counted. ``sent`` counts every request
sent in the window and ``failed`` those that failed: refused, broken, timed out, or never
answered at all. ``requests`` and ``throughput`` (per second of measured load) count only
the answers that came inside the window. ``dropped`` counts the arrivals an open model
could not send, and ``error_rate`` is ``(failed + dropped) / (sent + dropped)``. Any load
tool that offers ``load`` leaves this shape, so a sensor reads it without knowing the tool.

Whose failure: k6 missing or failing, and no request sent, are the harness's. No request
answered successfully inside the window, and under ``verify_body`` a first response with no
body or a body that differs from it, are the subject's. Under an open model every client is
started before the load, so k6 drops an arrival only when every client is waiting on the
subject: the subject was too slow for the rate, so each drop is an error, and the
observation stands with the latencies that caused it.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal, Self

from gnx.config import Config
from pydantic import Field, model_validator

from ix.adapters._out.processes import startable
from ix.extension import (
    DefaultBy,
    Distribution,
    Duration,
    HarnessError,
    Load,
    Rate,
    Seconds,
    SubjectError,
    Text,
    misfit,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from ix.extension import Launcher, Requirement, Target

#: Time allowed beyond the load itself for k6 to start, stop and write its summary.
OVERHEAD_S = 60.0

#: Time past a request's timeout for its iteration to end, before k6 cuts it off.
SETTLE_S = 1.0

#: k6's names for the statistics ix keeps of one trial's distribution.
_STATISTICS = {
    "min": "min",
    "mean": "avg",
    "p50": "med",
    "p90": "p(90)",
    "p95": "p(95)",
    "p99": "p(99)",
    "p999": "p(99.9)",
    "max": "max",
}

SCRIPT = """\
import http from 'k6/http';
import crypto from 'k6/crypto';
import exec from 'k6/execution';
import { Counter, Rate } from 'k6/metrics';

const cfg = JSON.parse(__ENV.IX_LOAD);
const mismatch = new Rate('ix_body_mismatch');
// Counted before the request goes out, so a request k6 cuts off unanswered is still counted.
const attempts = new Counter('ix_attempts');
// Answers that came after the measured window closed: errors count them, throughput does not.
const late = new Counter('ix_late_answers');
const params = {
  headers: cfg.headers,
  responseType: cfg.verify ? 'binary' : 'none',
  timeout: `${cfg.timeout_s}s`,
};

export const options = {
  scenarios: cfg.scenarios,
  thresholds: {
    'http_req_duration{scenario:measured,expected_response:true}': [],
    'http_req_waiting{scenario:measured,expected_response:true}': [],
    'http_reqs{scenario:measured,expected_response:true}': [],
    'http_reqs{scenario:measured}': [],
    'http_req_failed{scenario:measured}': [],
    'dropped_iterations{scenario:measured}': [],
    'ix_attempts{scenario:measured}': [],
    'ix_late_answers{scenario:measured}': [],
  },
  summaryTrendStats: ['min', 'avg', 'med', 'max', 'p(90)', 'p(95)', 'p(99)', 'p(99.9)', 'count'],
};

function digest(response) {
  return response.body === null ? null : crypto.sha256(response.body, 'hex');
}

export function setup() {
  if (!cfg.verify) return {};
  const first = http.request(cfg.method, cfg.url, null, params);
  if (first.error_code || first.body === null) {
    return { digest: null, failed: first.error || `status ${first.status}` };
  }
  return { digest: digest(first) };
}

export default function (data) {
  attempts.add(1);
  const response = http.request(cfg.method, cfg.url, null, params);
  const closed = exec.scenario.startTime + cfg.window_ms;
  if (response.status >= 200 && response.status < 400 && Date.now() > closed) late.add(1);
  if (!cfg.verify) return;
  const found = digest(response);
  mismatch.add(found === null || found !== data.digest);
}

export function handleSummary(data) {
  return { [__ENV.IX_SUMMARY]: JSON.stringify(data) };
}
"""


class LoadConfig(Config):
    """The ``http-load`` probe's options."""

    target: str = Field(description="the URL to load")
    load_model: Literal["open", "closed"] = Field(
        description="open holds an arrival rate; closed holds a number of clients. It changes "
        "what latency means"
    )
    duration: Duration = Field(description="how long the measured load lasts")
    rate: Rate | None = Field(
        default=None, description="arrivals for an open model, such as 20/s or 600/m"
    )
    concurrency: Annotated[int, DefaultBy("load_model", {"closed": 1, "open": 100})] = Field(
        ge=1,
        description="clients for a closed model; for an open model, how many the load tool "
        "starts before the load, each waiting on one request at a time: an arrival when every "
        "one is waiting is dropped, and a drop is an error",
    )
    warmup: Seconds = Field(default=0.0, description="load applied before measuring starts")
    timeout: Duration = Field(
        default=60.0,
        description="how long a request may go unanswered before it fails; every request of the "
        "measured window is waited for this long, past the window if need be",
    )
    method: str = Field(default="GET", description="the HTTP method")
    headers: dict[str, Text] = Field(default={}, description="headers sent with every request")
    verify_body: Literal["sha256"] | None = Field(
        default=None,
        description="every response body must have the digest of the first one fetched",
    )

    @model_validator(mode="after")
    def _an_open_model_has_a_rate(self) -> Self:
        if self.load_model == "open" and self.rate is None:
            raise misfit("rate", "required when load_model is open", missing=True)
        return self


def scenarios(config: LoadConfig) -> dict[str, Any]:
    """The k6 scenarios of a probe, by name."""
    clients = config.concurrency
    executor: dict[str, Any] = {"executor": "constant-vus", "vus": clients}
    if config.load_model == "open" and config.rate is not None:
        # Every client is started before the load: k6 drops an arrival while it starts a
        # client of its own, so a drop then would not mean the subject kept them all waiting.
        executor = {
            "executor": "constant-arrival-rate",
            "rate": config.rate.number,
            "timeUnit": f"1{config.rate.per}",
            "preAllocatedVUs": clients,
            "maxVUs": clients,
        }
    found: dict[str, Any] = {}
    if config.warmup > 0:
        found["warmup"] = {**executor, "duration": f"{config.warmup:g}s", "gracefulStop": "0s"}
    found["measured"] = {
        **executor,
        "duration": f"{config.duration:g}s",
        "startTime": f"{config.warmup:g}s",
        # A request still waiting when the window closes is waited for until it is answered
        # or times out, so it is counted either way.
        "gracefulStop": f"{config.timeout + SETTLE_S:g}s",
    }
    return found


def observation(
    summary: Mapping[str, Any], *, model: Literal["open", "closed"], duration_s: float
) -> Load:
    """The ``load`` facet from a k6 summary.

    Raises :class:`HarnessError` when no request was sent, and :class:`SubjectError` when
    none was answered successfully inside the measured window."""
    metrics = summary.get("metrics", {})

    def values(name: str, *, answered: bool = False) -> dict[str, Any]:
        tags = "scenario:measured,expected_response:true" if answered else "scenario:measured"
        found: dict[str, Any] = metrics.get(f"{name}{{{tags}}}", {}).get("values", {})
        return found

    finished = int(values("http_reqs").get("count", 0))
    # A request k6 cut off before it ended was sent and never answered.
    sent = max(int(values("ix_attempts").get("count", 0)), finished)
    if sent == 0:
        raise HarnessError("no_requests", "no request was sent during the measured load")
    late = int(values("ix_late_answers").get("count", 0))
    answered = int(values("http_reqs", answered=True).get("count", 0)) - late
    if answered <= 0:
        raise SubjectError(
            "no_answer",
            f"none of {sent} request(s) was answered successfully inside the measured window",
        )
    # k6 counts a request for which http_req_failed is true as a "pass" of that rate.
    failed = int(values("http_req_failed").get("passes", 0)) + sent - finished
    dropped = int(values("dropped_iterations").get("count", 0))

    def distribution(name: str) -> Distribution:
        found = values(name, answered=True)
        return Distribution(**{ours: float(found[k6s]) for ours, k6s in _STATISTICS.items()})

    return Load(
        tool="k6",
        load_model=model,
        duration_s=duration_s,
        requests=answered,
        throughput=answered / duration_s,
        sent=sent,
        failed=failed,
        error_rate=(failed + dropped) / (sent + dropped),
        dropped=dropped,
        latency_ms=distribution("http_req_duration"),
        ttfb_ms=distribution("http_req_waiting"),
    )


def load_observation(
    summary: Mapping[str, Any],
    *,
    verify: bool,
    duration_s: float,
    model: Literal["open", "closed"],
) -> Load:
    """The ``load`` facet of one k6 ``summary``.

    Raises :class:`SubjectError` when nothing was answered, or under ``verify`` when the
    first response had no body or a later body differed from it, and :class:`HarnessError`
    when nothing was sent."""
    first = summary.get("setup_data") or {}
    if verify and first.get("digest") is None:
        raise SubjectError(
            "no_answer",
            f"the first response, which every body is checked against, failed: "
            f"{first.get('failed', 'no body')}",
        )
    seen = observation(summary, model=model, duration_s=duration_s)
    metrics = summary.get("metrics", {})
    wrong = metrics.get("ix_body_mismatch", {}).get("values", {}).get("rate", 0)
    if verify and wrong and not math.isclose(wrong, 0.0):
        raise SubjectError(
            "body_mismatch", f"{wrong:.1%} of response bodies differed from the first one"
        )
    return seen


class K6Load:
    """HTTP load against the target's URL for a fixed time. A :class:`~ix.extension.Preflight`:
    k6 is on PATH."""

    def __init__(self, config: LoadConfig, launcher: Launcher, binary: str = "k6") -> None:
        self._config = config
        self._launcher = launcher
        self._binary = binary

    def requirements(self, *, base: str) -> list[Requirement]:
        found = startable(self._binary, base=base)
        return [] if found is None else [found]

    def budget_s(self) -> float:
        config = self._config
        return config.warmup + config.duration + config.timeout + SETTLE_S + OVERHEAD_S

    async def apply(self, target: Target, *, seed: int) -> dict[str, Load]:
        binary = shutil.which(self._binary)
        if binary is None:
            raise HarnessError(
                "tool_missing", f"{self._binary} is not on PATH; http-load needs it installed"
            )
        config = self._config
        verify = config.verify_body is not None
        settings = {
            "url": config.target,
            "method": config.method.upper(),
            "headers": {**(target.facets.get("headers") or {}), **config.headers},
            "verify": verify,
            "timeout_s": config.timeout,
            "window_ms": config.duration * 1000,
            "scenarios": scenarios(config),
        }
        with tempfile.TemporaryDirectory(prefix="ix-k6-") as scratch:
            script, summary = Path(scratch, "load.js"), Path(scratch, "summary.json")
            script.write_text(SCRIPT, encoding="utf-8")
            process = await self._launcher.start(
                [binary, "run", "--quiet", "--no-color", "--no-usage-report", str(script)],
                cwd=scratch,
                env={**os.environ, "IX_LOAD": json.dumps(settings), "IX_SUMMARY": str(summary)},
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                _, errors = await process.communicate()
            finally:
                await self._launcher.stop(process)
            if process.returncode != 0 or not summary.is_file():
                tail = errors.decode("utf-8", errors="replace").strip()[-400:]
                raise HarnessError(
                    "tool_failed", f"k6 exited with code {process.returncode}: {tail}"
                )
            data = json.loads(summary.read_text(encoding="utf-8"))

        return {
            "load": load_observation(
                data, verify=verify, duration_s=config.duration, model=config.load_model
            )
        }
