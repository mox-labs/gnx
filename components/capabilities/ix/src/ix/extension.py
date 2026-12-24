"""What an extension of ix implements, and what it is handed: the whole adapter contract.

A package adds a kind in two parts. Its **declaration** is data: a YAML file at the
``ix.kind`` entry point (:data:`ix.Kind`, read as the record of the kind's family), saying
which options the kind takes and which facets it offers and needs. Its **adapter** is code:
registered from the package's ``gnx.extensions`` entry point, named for the package and the
family's point (:data:`POINTS`; ``"acme.ix.sensor" = "acme.ix_ext:register"``), under the
kind's type URL, held to the family's port (:data:`PORTS`) when it is registered and again
when it is built, and built with what its registration says it
``needs``::

    from ix.extension import LAUNCHER, POINTS

    def register(registry):
        registry.register(
            POINTS["subject"], "acme.v1.subject.echo", EchoSubject, needs={LAUNCHER}
        )

Each need is a name the adapter's factory takes as a keyword argument, and the Protocol of
what it is given:

========================  ==========================================================
:data:`LAUNCHER`          a :class:`Launcher`: starts a child in a process group of its
                          own and ends the whole group
:data:`RUNTIMES`          :class:`Runtimes`: matrix's agent and model runtimes, by point
                          and name
:data:`SESSIONS`          :class:`Sessions`: the agent sessions and model calls open
                          now, by handle, shared by a subject and a probe
:data:`JUDGE_MODELS`      :class:`JudgeModels`: a pydantic-ai ``Model`` making its calls
                          through a matrix model runtime
:data:`MUTANT_SOURCES`    :class:`MutantSources`: the mutant sources installed, by name
========================  ==========================================================

**A mutant source** is an extension of its own kind, not an adapter of a family: it makes the
mutants a mutation experiment samples (``ix mutants sample``). It registers at
:data:`MUTANT_SOURCE` under a type URL of its own namespace, held to :class:`MutantSource`:
given one Python file's text, every mutant it makes of it, each a :class:`Mutation` (the
span it replaces and the text put there), and what it meant to make and could not
(:class:`Unmade`). ix applies each to the text, keeps those that parse and differ from the
original, and draws the sample; a source decides nothing else. A probe file of kind
``mutant`` is the same record as data, so mutants written by any other tool, or by hand,
run with no source installed.

An adapter's own role is one of the four family ports (:class:`Subject`, :class:`Probe`,
:class:`Sensor`, :class:`Environment`). What else it can say is a separate optional
Protocol, read with ``isinstance`` and never by an attribute's name: :class:`Preflight`
(what it needs of this host), :class:`Review` (what is wrong with how an entry is written),
:class:`StandIn` (the entry on a stand-in for a dry run), :class:`ModelCalls` (how many
model calls a trial starts, which ``ix plan`` counts as work), :class:`SpanReader` (whether a
sensor reads a trial's spans) and :class:`Liveness` (whether an environment is still up).
An adapter that is none of them has nothing to say there, and the run proceeds. The scope a
run hands an environment is a :class:`Scope`, and may also be :class:`Traced` and
:class:`Recorded`.

**What an adapter is given.** A :class:`StandIn` is given an entry's options as
written, since what it returns is written in their place. Every other call (a
:class:`Review`, a :class:`Preflight`, :class:`ModelCalls` and every member of the family
ports) is given them as carried out: each option the entry leaves out that its kind
declares a default for is there, inside a mapping the kind declares field by field too, so
an adapter holds no default of its own. A sensor's options
also have each ``path`` option resolved against the experiment's directory; a subject, an
environment and a preflight are given that directory as ``base``.

**Two facets have a published shape** (:data:`FACETS`): ``campaign``, what one search for an
input that breaks a property found (:class:`Campaign`), and ``inspect_scores``, what Inspect's
scorers said of one sample (:class:`InspectScores`). Each is a closed record under a versioned
schema. A probe that offers one returns the record's ``document()``, and the run holds what it
returned to the record, so a sensor that needs the facet reads it whatever probe left it. Any
other facet is a mapping the probe and its sensors agree on.

**Failure is part of the contract.** ``reach`` and ``apply`` raise :class:`SubjectError`
when the subject failed and :class:`HarnessError` when the harness or its tool did; anything
else is read as the harness's. A sensor that raises gives each of its metrics a sensor
failure. None of these fails the run.

**Stability.** Everything here is ix's published extension contract (``ix.v1``) and changes
only with a version's breaking section in the changelog. :class:`JudgeModels` and
:class:`SpanReader` have one built-in user each and are **provisional**: they may change
without a deprecation until a second user arrives; so are :data:`MUTANT_SOURCE`, its records
and :class:`MutantSources`, until a second mutant source registers there. ``inspect_scores``
has one probe and is provisional too; ``campaign`` has three.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, Final, Literal, Protocol, runtime_checkable

from pydantic import Field

from ix.domain.campaign import Campaign, Counterexample
from ix.domain.design import SelectedSensor
from ix.domain.experiment import EnvironmentConfig, ProbeConfig, SubjectConfig
from ix.domain.facets import Distribution, Facet, Load, Output, Response, Usage
from ix.domain.kind import arrivals, duration_of, seconds
from ix.domain.placeholders import placeholders
from ix.domain.ports import (
    Attribution,
    Environment,
    Flag,
    Liveness,
    Measured,
    ModelCalls,
    Preflight,
    Probe,
    Recorded,
    Requirement,
    Review,
    Scope,
    Sensed,
    Sensor,
    Span,
    SpanReader,
    StandIn,
    StoodIn,
    Subject,
    Surroundings,
    Traced,
)
from ix.domain.problem import problem
from ix.domain.run import Bindings, HarnessError, Interaction, SubjectError, Target, TrialError
from ix.domain.schema import Record

if TYPE_CHECKING:
    import asyncio
    from collections.abc import Mapping, Sequence

    import matrix

#: The extension point of each family of adapter.
POINTS: Final[dict[str, str]] = {
    "subject": "ix.subject",
    "probe": "ix.probe",
    "sensor": "ix.sensor",
    "environment": "ix.environment",
}

#: The port each family's point holds what is registered there to: a class that lacks one
#: of its members is refused at registration, and what a factory builds when it is built.
PORTS: Final[dict[str, type]] = {
    "subject": Subject,
    "probe": Probe,
    "sensor": Sensor,
    "environment": Environment,
}

#: The need of an adapter that starts processes: a :class:`Launcher`.
LAUNCHER: Final = "launcher"
#: The need of an adapter that runs an agent or makes a model call: :class:`Runtimes`.
RUNTIMES: Final = "runtimes"
#: The need of the adapters that share an agent session or a model call by its handle: the
#: :class:`Sessions` open now.
SESSIONS: Final = "sessions"
#: The need of an adapter whose model is a pydantic-ai ``Model`` making its calls through a
#: matrix model runtime: :class:`JudgeModels`.
JUDGE_MODELS: Final = "judge_models"
#: The need of an adapter that asks which mutant sources are installed: :class:`MutantSources`.
MUTANT_SOURCES: Final = "mutant_sources"

#: The extension point of a mutant source, whose port is :class:`MutantSource`.
MUTANT_SOURCE: Final = "ix.mutant-source"

#: matrix's two runtime points: an agent session (a loop and tools) and one model call.
type Point = Literal["agent-runtime", "model-runtime"]
AGENT_RUNTIME: Final = "agent-runtime"
MODEL_RUNTIME: Final = "model-runtime"


class Launcher(Protocol):
    """Starts a child in a group of its own, and ends the whole group."""

    async def start(self, argv: Sequence[str], **options: Any) -> asyncio.subprocess.Process:
        """Start ``argv``. ``options`` are those of ``asyncio.create_subprocess_exec``."""
        ...

    async def stop(self, process: asyncio.subprocess.Process, *, grace_s: float = 5.0) -> None:
        """End the process and everything it started: politely, then for good."""
        ...


class Runtimes(Protocol):
    """matrix's runtimes, at its two points. A ``name`` is a runtime's short name at that
    point (``claude-sdk``) or its type URL."""

    def build(
        self, point: Point, name: str, config: Mapping[str, Any], *, cwd: str | None = None
    ) -> Any:
        """The runtime registered at ``point`` as ``name``, built with ``config``; ``cwd`` is
        where an agent runtime runs its sessions. Raises ``gnx.errors.GnxError``, or
        :class:`ix.NotFoundError` for a name nothing registered there."""
        ...

    def stand_in(self, point: Point, name: str) -> bool:
        """Whether the runtime declares itself a stand-in: its replies are canned, not a
        model's. Raises as :meth:`build` does for an unknown name."""
        ...

    def takes(self, point: Point, name: str) -> frozenset[str] | None:
        """The keys the runtime's config declares; an empty set for one that takes no
        config, None for a name nothing registered there."""
        ...

    def drives(self, point: Point, name: str) -> dict[str, str]:
        """Each distribution the runtime drives (``claude-agent-sdk`` for ``claude-sdk``), as
        its registration declares, with its installed version (``not installed`` for one
        that is not); none for a runtime that declares none. Raises as :meth:`build` does
        for an unknown name."""
        ...

    def capabilities(
        self, point: Point, name: str, config: Mapping[str, Any]
    ) -> matrix.AgentCapabilities | None:
        """What sessions on the runtime do when it is built with ``config``, as the runtime
        declares (whether they load skills, whether their tools can write): None for one that
        declares nothing, a config it refuses, or a name nothing registered there. Asks
        nothing of the host."""
        ...


class Respondent(Protocol):
    """What a probe puts its prompt to, by the handle a subject opened it under: an agent
    session or a model call."""

    #: Whether a stand-in answers: canned replies, not a model's.
    simulated: bool

    async def answer(
        self, prompt: str, options: Mapping[str, Any]
    ) -> Mapping[str, Mapping[str, Any]]:
        """Put ``prompt`` and return what was left behind, by facet: ``response`` and
        ``usage``. ``options`` are the probe's. Raises the runtime's error as it stands."""
        ...


class Sessions(Protocol):
    """What is open now, by handle: a subject opens its session or call here and offers the
    handle as its ``respondent`` facet, and a probe built over the same table looks it up,
    so a target carries only the handle."""

    def open(self, respondent: Respondent) -> str:
        """Hold ``respondent`` open and return its handle, unique in this process."""
        ...

    def close(self, handle: str) -> None:
        """Let go of the respondent open under ``handle``; nothing for one not open."""
        ...

    def __getitem__(self, handle: str) -> Respondent:
        """The respondent open under ``handle``. Raises :class:`HarnessError`
        (``no_session``) for one that is not: the subject was released."""
        ...


class JudgeModels(Protocol):
    """Where a judge evaluator's model comes from: a pydantic-ai ``Model`` that makes its
    calls through a matrix model runtime. Provisional (see the module docstring)."""

    def model(self, runtime: str, model: str | None, config: Mapping[str, Any]) -> Any:
        """The pydantic-ai ``Model`` for ``model`` on the model runtime named ``runtime``,
        built with ``config``. Raises :class:`ix.IxError` (with a ``fix``),
        ``gnx.errors.GnxError`` or ``ValueError`` when there is none to give."""
        ...


@dataclass(frozen=True)
class Mutation:
    """One mutant a source makes of a file's text: ``replacement`` put in place of the text
    from ``start`` to ``end``, each ``(line, column)`` with the line from 1 and the column in
    characters from 0. ``key`` names it among the source's mutants of that text, the same for
    the same text and the same version of the source (cosmic-ray's is ``<operator>:<n>``);
    ``operator`` names what it changes, in the source's own words."""

    key: str
    operator: str
    start: tuple[int, int]
    end: tuple[int, int]
    replacement: str


@dataclass(frozen=True)
class Unmade:
    """Mutants a source meant to make of a file and could not (an operator that raised):
    which operator, how many, and why, in words."""

    operator: str
    count: int
    reason: str


@dataclass(frozen=True)
class Mutations:
    """Every mutant a source made of one file's text, and what it could not make."""

    made: tuple[Mutation, ...] = ()
    unmade: tuple[Unmade, ...] = ()


@runtime_checkable
class MutantSource(Protocol):
    """Makes mutants of Python source text: the port of :data:`MUTANT_SOURCE`.

    ``mutations`` is pure: it reads only ``text``, writes nothing and starts nothing, and gives
    the same mutants, under the same keys, for the same text. A mutant that would not parse,
    or that changes nothing, may be made: ix applies each, and leaves those out and counts
    them. Raising refuses the whole file, and ``ix mutants sample`` says why."""

    def mutations(self, text: str) -> Mutations: ...


class MutantSources(Protocol):
    """The mutant sources installed at :data:`MUTANT_SOURCE`, each by its type URL."""

    def names(self) -> tuple[str, ...]:
        """The type URL of each source installed, in name order; none when none is."""
        ...

    def source(self, name: str) -> MutantSource:
        """The source registered as ``name``, built. Raises :class:`ix.NotFoundError` for a
        name nothing registered, and :class:`ix.ConfigError` for one that cannot be built."""
        ...

    def drives(self, name: str) -> dict[str, str]:
        """Each distribution the source drives (``cosmic-ray``), as its registration declares,
        with its installed version: what a population records it was made with."""
        ...


class InspectScore(Record):
    """What one of Inspect's scorers said of one sample."""

    #: The score as Inspect wrote it: ``C``, ``I``, ``P`` or ``N``, a number, a truth value, a
    #: list or a mapping. None when the scorer gave none, and ``unscored`` says why.
    value: Any = None
    unscored: str = ""
    answer: str | None = None
    explanation: str | None = None
    #: The models that were called while it scored: one that calls a model is a judge.
    graded_by: tuple[str, ...] = ()
    #: Whether the model under test graded itself: it scored on that model, and the subject
    #: names no ``grader`` role.
    self_graded: bool = False


class InspectScores(Facet):
    """What Inspect's scorers said of one sample: the facet ``inspect_scores``."""

    facet: ClassVar[str] = "inspect_scores"
    schema_: Literal["ix.v1.inspect-scores"] = Field(default="ix.v1.inspect-scores", alias="schema")
    #: The digest of what the sample asked: ``sample_digest`` pins it.
    sample_digest: str
    #: Each scorer's score, by the name Inspect gives it.
    scorers: dict[str, InspectScore]
    #: What the task computes over a sample's epochs or over its whole dataset (``pass_at_3``,
    #: ``grouped``), which one sample run once cannot show.
    aggregates: tuple[str, ...] = ()


#: The facets ix publishes, each with the record it is held to.
FACETS: Final[dict[str, type[Facet]]] = {
    facet.facet: facet for facet in (Load, Output, Response, Usage, Campaign, InspectScores)
}


__all__ = [
    "AGENT_RUNTIME",
    "FACETS",
    "JUDGE_MODELS",
    "LAUNCHER",
    "MODEL_RUNTIME",
    "MUTANT_SOURCE",
    "MUTANT_SOURCES",
    "POINTS",
    "PORTS",
    "RUNTIMES",
    "SESSIONS",
    "Attribution",
    "Bindings",
    "Campaign",
    "Counterexample",
    "Distribution",
    "Environment",
    "EnvironmentConfig",
    "Facet",
    "Flag",
    "HarnessError",
    "InspectScore",
    "InspectScores",
    "Interaction",
    "JudgeModels",
    "Launcher",
    "Liveness",
    "Load",
    "Measured",
    "ModelCalls",
    "MutantSource",
    "MutantSources",
    "Mutation",
    "Mutations",
    "Output",
    "Point",
    "Preflight",
    "Probe",
    "ProbeConfig",
    "Recorded",
    "Requirement",
    "Respondent",
    "Response",
    "Review",
    "Runtimes",
    "Scope",
    "SelectedSensor",
    "Sensed",
    "Sensor",
    "Sessions",
    "Span",
    "SpanReader",
    "StandIn",
    "StoodIn",
    "Subject",
    "SubjectConfig",
    "SubjectError",
    "Surroundings",
    "Target",
    "Traced",
    "TrialError",
    "Unmade",
    "Usage",
    "arrivals",
    "duration_of",
    "placeholders",
    "problem",
    "seconds",
]
