"""Types: what a subject, a probe, a sensor or an environment of a given type is.

ix has four ports, each with its own place in a run: the **environment** is brought up once, a
**subject** is reached for each trial, a **probe** applied to it, a **sensor** reads what it left
behind. An adapter stands behind one of them, and an experiment chooses it by ``type:``.

What ix knows of an adapter without building it is its registration: its config (the model its
options are, :mod:`ix.domain.config`), a sentence, and a spec, the facts of its port's own record
(:class:`SubjectSpec`, :class:`ProbeSpec`, :class:`SensorSpec`, :class:`EnvironmentSpec`): the
facets it offers and needs, and, for a sensor, the metrics it provides, with whether a model
judges them. ``validate`` holds an experiment to these, so it does not depend on the author
asserting them.

**Facets** are how adapters fit together without knowing each other. A subject offers how it can
be reached (``url``, ``pid``, ``respondent``); a probe needs some of those and offers what
applying it leaves behind (:class:`~ix.domain.facets.Facet`); a sensor needs what it measures
from.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Literal, overload

from pydantic import Field, field_serializer, model_validator

from ix.domain import schema
from ix.domain.config import incoherent, json_types, required, shapes
from ix.domain.experiment import Direction, Name, Shape
from ix.domain.facets import Facet
from ix.domain.schema import Record

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from pydantic import BaseModel

type Port = Literal["subject", "probe", "sensor", "environment"]
#: ix's ports, in the order a run uses them.
PORTS: tuple[Port, ...] = ("subject", "probe", "sensor", "environment")

#: Whether two trials may overlap in an adapter's use, or a genre's trials at all.
Overlap = Literal["forbidden", "allowed"]


class Metric(Record):
    """A measurable a sensor provides: its unit, which way is better, and the shape of one
    reading. ``judged`` is true when a model produces the reading.

    ``bounds`` are the lowest and highest values a scalar reading can take, where it has
    any (a score from 0 to 1): a probe whose every reading sits at one of them cannot
    discriminate. ``flag`` makes a boolean a warning: the sentence a report prints when any
    trial reads true, and a metric with a flag is read whenever its sensor is in use.

    ``contended`` is true when the reading moves with whatever else runs beside the trial
    (a time, a throughput, a memory peak): trials in flight would confound it, so it never
    decides a run that carries more than one out at once.
    """

    name: Name
    unit: str = ""
    direction: Direction
    shape: Shape
    judged: bool = False
    contended: bool = False
    bounds: tuple[float, float] | None = None
    flag: str = ""
    description: str = ""

    @model_validator(mode="after")
    def _coherent(self) -> Metric:
        if self.bounds is not None and not self.bounds[0] < self.bounds[1]:
            raise ValueError(f"bounds {list(self.bounds)} are not [lowest, highest]")
        if self.bounds is not None and self.shape != "scalar":
            raise ValueError("only a scalar metric declares bounds; a rate is bounded already")
        if self.flag and self.shape != "boolean":
            raise ValueError("only a boolean metric declares a flag")
        return self


class Confusion(Record):
    """For a sensor that names what was expected and what it observed in each trial (a skill
    that should fire, the one that did): the ``detail`` keys that hold the two, and the label
    that means none. A report tabulates expected against observed, with precision and recall
    for each label but ``negative``."""

    expected: str = Field(min_length=1)
    observed: str = Field(min_length=1)
    negative: str = "none"


# --- what a registration declares, by port -----------------------------------------------


class _Spec(Record):
    port: ClassVar[Port]

    #: Whether two trials may use this at once: ``allowed`` when neither changes what the
    #: other measures (a fresh session each), ``forbidden`` when they would (a fixed port, a
    #: load generator, an environment brought up once for every trial), and when unsaid.
    overlap: Overlap = "forbidden"

    @property
    def offered(self) -> tuple[str, ...]:
        """The names of the facets it offers."""
        return ()

    @property
    def needed(self) -> tuple[str, ...]:
        """The names of the facets it needs."""
        return ()


class SubjectSpec(_Spec):
    """What is reached for each trial."""

    port: ClassVar[Port] = "subject"

    #: The names of the values a probe can address it by (``url``, ``pid``).
    offers: tuple[str, ...] = ()
    #: Whether each trial reaches one of its own (a program started for it, a new session), so
    #: that what one trial leaves behind in it does not reach the next. Trials are independent
    #: only when it does; one that does not say is taken not to.
    fresh: bool = False

    @property
    def offered(self) -> tuple[str, ...]:
        return self.offers


class ProbeSpec(_Spec):
    """What is applied to the subject in each trial."""

    port: ClassVar[Port] = "probe"

    needs: tuple[str, ...] = ()
    #: What applying it leaves behind: the run holds what it returns to these.
    offers: tuple[type[Facet], ...] = ()
    #: The durations among its options that add up to the length of one trial.
    duration: tuple[str, ...] = ()

    @field_serializer("offers")
    def _names(self, offers: tuple[type[Facet], ...]) -> list[str]:
        return [facet.facet for facet in offers]

    @property
    def offered(self) -> tuple[str, ...]:
        return tuple(facet.facet for facet in self.offers)

    @property
    def needed(self) -> tuple[str, ...]:
        return self.needs


class SensorSpec(_Spec):
    """What reads a trial, and the metrics it provides."""

    port: ClassVar[Port] = "sensor"

    needs: tuple[str, ...] = ()
    #: The metrics it provides: at least one, each name once.
    metrics: tuple[Metric, ...] = Field(min_length=1)
    #: The keys of a probe's truth it reads.
    truth: tuple[str, ...] = ()
    #: The expected and observed labels its readings' detail holds.
    confusion: Confusion | None = None

    @model_validator(mode="after")
    def _distinct(self) -> SensorSpec:
        names = [metric.name for metric in self.metrics]
        if len(set(names)) != len(names):
            raise ValueError("a metric is declared more than once")
        return self

    @property
    def needed(self) -> tuple[str, ...]:
        return self.needs


class EnvironmentSpec(_Spec):
    """What is brought up once, around every trial."""

    port: ClassVar[Port] = "environment"

    #: Whether it carries nothing from one trial to the next. It is brought up once for the
    #: run, so only one that brings nothing up does.
    fresh: bool = False
    #: The keys each service it brings up is bound with (``host``, ``port``, ``url``), which a
    #: subject's or a probe's option names as ``{<service>.<key>}``.
    service_keys: tuple[str, ...] = ()


type Spec = SubjectSpec | ProbeSpec | SensorSpec | EnvironmentSpec

#: The spec of each port's adapters.
SPECS: dict[Port, type[_Spec]] = {
    spec.port: spec for spec in (SubjectSpec, ProbeSpec, SensorSpec, EnvironmentSpec)
}


# --- the types installed -----------------------------------------------------------------


@dataclass(frozen=True)
class AdapterType[S: _Spec]:
    """One type an experiment may name: an adapter's registration, as ix's domain knows it."""

    #: Its type URL: ``<namespace>.v<N>.<port>.<name>``.
    name: str
    summary: str
    config: type[BaseModel]
    spec: S

    @property
    def port(self) -> Port:
        return self.spec.port

    @property
    def label(self) -> str:
        """The name an experiment writes: short for a built-in, the type URL otherwise."""
        return schema.short(self.name)

    @property
    def options(self) -> tuple[str, ...]:
        return tuple(self.config.model_fields)

    @property
    def required(self) -> tuple[str, ...]:
        """The options an entry must write."""
        return required(self.config)

    def refusal(self) -> str:
        """Why an experiment cannot name it, as it is registered; empty when it can."""
        if schema.family_of(self.name) != self.port:
            return (
                f"{self.name!r} is registered as a {self.port} and does not say so; name it "
                f"<namespace>.v1.{self.port}.<name>"
            )
        timed = self.spec.duration if isinstance(self.spec, ProbeSpec) else ()
        for name in timed:
            shape = shapes(self.config).get(name, {})
            if "number" not in json_types(shape):
                return f"its duration names {name!r}, which is not a duration among its options"
        return incoherent(self.config)

    def document(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "port": self.port,
            "summary": self.summary,
            **self.spec.document(),
            "config": self.config.model_json_schema(),
        }


@dataclass(frozen=True)
class Types:
    """The types an experiment may name."""

    types: Mapping[str, AdapterType[Any]] = field(default_factory=dict)
    #: The types (URLs) registered whose adapter cannot be used here, each with why. One with a
    #: need nothing supplies is among ``types``: an experiment that names it can be validated,
    #: planned and registered, not run. One whose registration is at fault is not.
    unusable: Mapping[str, str] = field(default_factory=dict)
    #: Extensions that failed to load, one sentence each: what one of them registers is missing.
    quarantined: tuple[str, ...] = ()

    @overload
    def get(self, port: Literal["subject"], name: str) -> AdapterType[SubjectSpec] | None: ...
    @overload
    def get(self, port: Literal["probe"], name: str) -> AdapterType[ProbeSpec] | None: ...
    @overload
    def get(self, port: Literal["sensor"], name: str) -> AdapterType[SensorSpec] | None: ...
    @overload
    def get(
        self, port: Literal["environment"], name: str
    ) -> AdapterType[EnvironmentSpec] | None: ...
    @overload
    def get(self, port: Port, name: str) -> AdapterType[Any] | None: ...
    def get(self, port: Port, name: str) -> AdapterType[Any] | None:
        """The type an entry of ``port`` names ``name`` (short for a built-in, a type URL
        otherwise); None when that port has none of the name, another port's included."""
        found = self.types.get(schema.url(port, name))
        return found if found is not None and found.port == port else None

    @overload
    def of(self, port: Literal["subject"]) -> tuple[AdapterType[SubjectSpec], ...]: ...
    @overload
    def of(self, port: Literal["probe"]) -> tuple[AdapterType[ProbeSpec], ...]: ...
    @overload
    def of(self, port: Literal["sensor"]) -> tuple[AdapterType[SensorSpec], ...]: ...
    @overload
    def of(self, port: Literal["environment"]) -> tuple[AdapterType[EnvironmentSpec], ...]: ...
    @overload
    def of(self, port: Port) -> tuple[AdapterType[Any], ...]: ...
    def of(self, port: Port) -> tuple[AdapterType[Any], ...]:
        return tuple(found for found in self.types.values() if found.port == port)

    def names(self, port: Port) -> tuple[str, ...]:
        return tuple(found.label for found in self.of(port))

    def document(self) -> dict[str, Any]:
        """The types as plain JSON data, as ``ix types --json`` prints them: each with the JSON
        schema of its config."""
        return {
            "schema": schema.TYPES,
            "types": {name: found.document() for name, found in self.types.items()},
            "unusable": dict(self.unusable),
            "quarantined": list(self.quarantined),
        }


def types(
    registered: Iterable[AdapterType[Any]],
    *,
    unsupplied: Mapping[str, str] | None = None,
    quarantined: tuple[str, ...] = (),
) -> Types:
    """The types ``registered``, less each whose registration is at fault. ``unsupplied`` says of
    each that is built with something nothing here supplies, what."""
    found: dict[str, AdapterType[Any]] = {}
    unusable = dict(unsupplied or {})
    for one in registered:
        if why := one.refusal():
            unusable[one.name] = why
        else:
            found[one.name] = one
    return Types(
        types=dict(sorted(found.items())),
        unusable=dict(sorted(unusable.items())),
        quarantined=quarantined,
    )
