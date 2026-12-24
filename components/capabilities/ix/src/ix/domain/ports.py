"""The ports of ix: what the model and the run path ask of the world.

Each hides a decision that changes: how a subject is started and stopped (:class:`Subject`),
which tool applies a stimulus (:class:`Probe`), how a measurement is taken
(:class:`Sensor`), and what is brought up around the subjects (:class:`Environment`).
:class:`Scope` is all ix assumes of whatever runs its work. The rest are optional, so an
adapter need not answer what it cannot tell: any adapter may also be a :class:`Review`, a
:class:`Preflight`, a :class:`StandIn` and a :class:`ModelCalls`, a sensor a
:class:`SpanReader`, an environment a :class:`Liveness`, and a scope :class:`Traced` and
:class:`Recorded`. Without one there is nothing to check, to stand in, to trace or to name, and
the run proceeds.

**An adapter is built with its config**, the options of one entry as its own model
(:mod:`ix.domain.config`), so none of its members is given an option. An environment and a
sensor are built once for a run; a subject and a probe for each trial, since a cell, or what the
subject offers, may fill their options: what one of these keeps does not outlive its trial.

**An adapter is asked about an entry before any trial** (a review, a preflight, a count of model
calls), once for each cell that fills its options differently. Its config is then as its trials
will have it, but for what only a trial fills, a service's address or a process's id: an option
that waits for one holds the text that was written (``{db.url}``), and every other brace in the
config is doubled, so that a :func:`~ix.domain.placeholders.placeholders` it finds is always one
that waits. What an adapter cannot tell yet it leaves out. If it raises on such a config, the
entry is one of those the plan says wait.

The four ports are runtime-checkable: each is the port of its extension point, so a class
registered there that lacks one of its members is refused when it is registered, and whatever a
factory builds is held to it when it is built.

**Contracts the signatures do not show.**

* *Order.* ``reach`` is entered before any ``watch``; every ``watch`` exits before ``reach``
  does; ``sense`` is called only for an interaction that has no failure.
* *Failure.* ``reach`` and ``apply`` raise :class:`~ix.domain.run.SubjectError` when the
  subject failed and :class:`~ix.domain.run.HarnessError` when the harness or its tool did;
  anything else is read as the harness's. None of these fails the run.
* *Release.* Leaving ``reach`` releases everything it started, however it is left.
* *Blocking.* Every method that waits is ``async`` and yields.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping, Sequence
    from contextlib import AbstractAsyncContextManager, AbstractContextManager

    from gnx.problems import Problem

    from ix.domain.facets import Facet
    from ix.domain.run import Bindings, Interaction, Target

#: What a sensor returns for one metric of one trial: a boolean, a number, each statistic
#: of the trial's distribution by name (a histogram or a series), or ``{events, units}``
#: (a count: failed requests out of requests sent).
type Measured = bool | float | Mapping[str, float]


@dataclass(frozen=True)
class Sensed:
    """What a sensor read from one interaction, when it has more to say than its numbers:
    ``detail`` (the skill that fired, the tests that failed), kept with each of its readings."""

    values: Mapping[str, Measured]
    detail: Mapping[str, Any] = field(default_factory=dict)


class Flag(Protocol):
    """A flag that is set once: an ``asyncio.Event`` is one."""

    def is_set(self) -> bool: ...

    async def wait(self) -> Any: ...


class Scope(Protocol):
    """All ix assumes of whatever runs its components."""

    #: The run's id, unique to it: what an adapter names what it starts for the run after,
    #: so that two runs, or a run and what a killed one left behind, do not collide.
    @property
    def run_id(self) -> str: ...

    #: Set when the run is asked to finish now. Work that returns soon after keeps what it
    #: has recorded.
    @property
    def stopping(self) -> Flag: ...

    def defer(self, release: Callable[[], Awaitable[None] | None], /) -> None:
        """Register something to undo when the run ends, however it ends."""
        ...

    def emit(self, name: str, /, **fields: Any) -> None:
        """Say that something happened. Telemetry: it may be dropped, and nothing reads a
        result from it."""
        ...


class Span(Protocol):
    """One span of ix's own work, open while its ``with`` block runs."""

    def set(self, **attributes: Any) -> None:
        """Add attributes, as known by the time the work ends."""
        ...

    def failed(self, reason: str) -> None:
        """Say that the work ended in a failure, and its reason (``timeout``, ``exited``)."""
        ...

    def evaluated(
        self,
        metric: str,
        *,
        score: float | None = None,
        label: str | None = None,
        failure: str | None = None,
    ) -> None:
        """Record one metric read inside the span: its score as a number, or a pass/fail
        ``label``, or the reason no value could be read (``failure``)."""
        ...


class Attribution(Protocol):
    """The sessions one block of work made: what :meth:`Recorded.attributed` yields."""

    def sessions(self) -> tuple[int, ...]:
        """The rows recorded in the block's task, and in the tasks it started, while the
        block was open, in the order made. Final once the block has been left."""
        ...


@runtime_checkable
class Recorded(Protocol):
    """Optional for a :class:`Scope`: the model sessions recorded on its behalf. Whatever
    runs ix keeps a table of the agent sessions and model calls its adapters made, failed
    ones included (matrix's ``matrix.v1.session``); this names their rows, so an interaction
    or a reading can say which sessions are behind it, whatever else runs beside it."""

    def attributed(self) -> AbstractAsyncContextManager[Attribution]:
        """``async with scope.attributed() as attribution:`` names in
        ``attribution.sessions()`` exactly the sessions made in this task, and in the
        tasks started inside the block, while it is open: none a concurrent task made."""
        ...


@runtime_checkable
class Traced(Protocol):
    """Optional for a :class:`Scope`: spans of ix's own work (a trial, a sensor reading one),
    under ix's own instrumentation scope. Telemetry: nothing reads a result from it."""

    def trace(self, name: str, /, **attributes: Any) -> AbstractContextManager[Span]: ...


@runtime_checkable
class Subject(Protocol):
    """Brings one subject up for one trial and takes it down again."""

    def reach(self, name: str, *, base: str) -> AbstractAsyncContextManager[Target]:
        """Bring the subject the experiment calls ``name`` up and yield how to address it;
        release it on exit. ``base`` is the directory its relative paths resolve against."""
        ...


@dataclass(frozen=True)
class Requirement:
    """Something an adapter needs of this host to carry an entry out as written, and whether
    it holds here now: a program on PATH, a daemon that answers, a variable that is set, a
    file that is there, a runtime that resolves the model. ``need`` says what, in words that
    stay the same whether it holds or not; ``why`` says what was found when it does not, and
    ``fix`` how to make it hold."""

    need: str
    holds: bool
    why: str = ""
    fix: str = ""


@runtime_checkable
class Preflight(Protocol):
    """Optional for any adapter (a subject, probe, sensor or environment): what it needs of
    this host, each checked before anything starts. ``ix plan`` lists them with whether each
    holds, and ``ix run`` refuses to start while one does not."""

    def requirements(self, *, base: str) -> Sequence[Requirement]:
        """What carrying the entry out needs of this host, each checked now. ``base`` is the
        directory the experiment's relative paths resolve against. A requirement that depends
        on an option that waits is left out: it is told when the trial starts."""
        ...


@runtime_checkable
class ModelCalls(Protocol):
    """Optional for any adapter: how many model calls it starts in one trial of an entry, so
    that ``ix plan`` can say how much work a run asks of model providers, never what it costs.
    An adapter that may call a model (one that needs ``runtimes`` or ``judge_models``) and is
    not a ``ModelCalls`` is listed as not counted."""

    def model_calls(self) -> int:
        """The most model calls one trial of the entry starts: each agent session, model call
        or judge's agent run once, however many model requests it makes inside; 0 on a
        stand-in, which calls no model. Asks nothing of the host; raises for options it cannot
        count, which leaves the entry not counted."""
        ...


@dataclass(frozen=True)
class Beside:
    """Another entry of the experiment, as a :class:`Review` sees it."""

    #: Where it is written: ``probes.0``, ``sensors.1``.
    where: str
    #: Its type URL.
    type: str
    #: Its config; None when its options are not one, which is reported where they are written.
    config: Any = None
    #: The metrics the experiment reads from it, for a sensor.
    metrics: tuple[str, ...] = ()
    #: Whether it reads the spans a trial leaves in this process, for a sensor: a subject that
    #: runs in another leaves none.
    reads_spans: bool = False
    #: Its id and the truth it is measured against, for a probe.
    id: str = ""
    truth: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Surroundings:
    """What is around an entry a :class:`Review` reads: where the entry is written
    (``subjects.agent``, ``sensors.0``), the directory its relative paths resolve against,
    every sensor a run would use and every probe."""

    path: str
    base: str
    sensors: tuple[Beside, ...] = ()
    probes: tuple[Beside, ...] = ()


@runtime_checkable
class Review(Protocol):
    """Optional for any adapter: what is wrong with how an entry is written that only its
    adapter can tell, from the experiment alone: an option the runtime it names would refuse, a
    setting that leaves a sensor nothing to observe. It asks nothing of the host (that is a
    :class:`Preflight`'s), so what it finds is a problem with the experiment, and ``validate``
    reports it."""

    def review(self, around: Surroundings) -> Sequence[Problem]:
        """Every problem with the entry, each ``path`` dotted from the experiment's root."""
        ...


@dataclass(frozen=True)
class StoodIn:
    """What puts an entry on a stand-in: the options written in place of its own, those taken
    away, and a note for each thing changed or set aside on the way."""

    options: Mapping[str, Any] = field(default_factory=dict)
    without: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


@runtime_checkable
class StandIn(Protocol):
    """Optional for any adapter: the same entry on a stand-in that touches no model, for a dry
    run, which checks the harness and never the subject. A subject without one cannot be dry
    run."""

    def stand_in(self) -> StoodIn: ...


@runtime_checkable
class Probe(Protocol):
    """Applies one stimulus to a target."""

    def budget_s(self) -> float | None:
        """The longest one application may take before it is a harness timeout; None for
        no bound."""
        ...

    async def apply(self, target: Target, *, seed: int) -> Mapping[str, Facet]:
        """Apply the stimulus and return what it left behind, each facet its registration
        offers by name. Every path :class:`~ix.domain.config.Files` marks in its config, and
        every directory another option is within, is resolved against the experiment's.
        ``seed`` is the trial's own, drawn from the registered seed: a probe that makes a
        random choice (a sampled payload, a jittered arrival) draws it from ``seed``, so a
        rerun of the plan applies the same stimulus. One that chooses nothing ignores it."""
        ...


@runtime_checkable
class Sensor(Protocol):
    """Measures: during the probe when it must (``watch``), from the interaction after. The
    paths in its config are resolved as a probe's are."""

    def watch(self, target: Target) -> AbstractAsyncContextManager[dict[str, Any]] | None:
        """Watch the target while the probe runs, or return None when there is nothing to
        watch. What the context yields is complete once the context has exited, and is
        stored in the interaction under this sensor's type."""
        ...

    async def sense(
        self, interaction: Interaction, *, truth: Mapping[str, Any]
    ) -> Mapping[str, Measured] | Sensed:
        """This sensor's metrics for one interaction, by metric name, or a :class:`Sensed`
        that holds them with what more it has to say. A metric it cannot give is left out;
        raising gives every metric a ``sensor`` failure. ``truth`` is the probe's."""
        ...


@runtime_checkable
class SpanReader(Protocol):
    """Optional for a :class:`Sensor`: whether it reads the spans a trial leaves in this
    process (a session's tool calls, its model requests), as its ``watch`` keeps them. A run
    whose sensors read them keeps them in the process, exporting none unless export was
    asked for."""

    def reads_spans(self) -> bool: ...


@runtime_checkable
class Environment(Protocol):
    """Brings up what the subjects need around them, once per run. May also be a
    :class:`Liveness`."""

    async def up(self, *, base: str, scope: Scope) -> Bindings:
        """Bring the environment up and return each service by name with how to reach it.
        Whatever is started is released through ``scope.defer``, so it comes down when the
        run ends however that happens."""
        ...


@runtime_checkable
class Liveness(Protocol):
    """Optional for an :class:`Environment`: whether what it brought up is still up,
    asked after each trial."""

    async def lost(self, bindings: Bindings) -> str | None:
        """Why a service ``up`` returned as ``bindings`` is no longer up, in words; None
        while every one is."""
        ...
