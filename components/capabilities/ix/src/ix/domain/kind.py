"""Kinds: what a subject, a probe, a sensor or an environment of a given kind is, as data.

A kind's declaration says which options it takes (their types, which are required, and the
``default`` an entry that leaves one out is carried out with), which facets it ``offers``
and which it ``needs``, and, for a sensor, the metrics it provides (with whether a model
judges them) and the probe truth it reads. ``validate`` holds an experiment to these
declarations, so it does not depend on the author asserting them. A default is the
declaration's, never an adapter's constant: the design resolves it, the plan shows it, a
registration freezes it, and an adapter is given it with the options written.

A declaration starts nothing and measures nothing: the adapter registered under the kind's
type URL does. What carrying a kind out needs of the host (a program, a daemon, a variable)
is the adapter's to check (:class:`~ix.domain.ports.Preflight`), not the declaration's to
claim.

**The families are closed** (:data:`KIND_FAMILIES`). Each has its own place in a run: the
environment is brought up once, a subject is reached for each trial, a probe applied to it,
a sensor reads what it left behind. A new family would need a new place in that loop and in
the schedule, the record and the analysis, which a declaration cannot give it; a new kind of
an existing family needs only its file and its adapter.

**Each family has its own record** (:class:`SubjectKind`, :class:`ProbeKind`,
:class:`SensorKind`, :class:`EnvironmentKind`), and :data:`Kind` is their union, told apart by
the family segment of the ``name``: a key one family needs (a sensor's ``metrics``, a probe's
``duration``) is on that family's record alone, so a kind of another family cannot hold it.

**Facets** are how kinds fit together without knowing each other. A subject kind offers how
it can be reached (``url``, ``pid``, ``respondent``); a probe kind needs some of those and offers
what applying it leaves behind (``load``, ``response``, ``usage``); a sensor needs what it
measures from.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any, ClassVar, Literal, Self, overload

from gnx.problems import Problem
from pydantic import Discriminator, Field, Tag, TypeAdapter, ValidationError, model_validator

from ix.domain import schema
from ix.domain.experiment import Direction, Level, Name, Shape, cells
from ix.domain.problem import from_validation_error, problem
from ix.domain.schema import DeclarationFile, Record

#: A family of kind.
Family = Literal["subject", "probe", "sensor", "environment"]
#: The families of kind, in the order a run uses them; closed (see the module docstring).
KIND_FAMILIES: tuple[Family, ...] = ("subject", "probe", "sensor", "environment")

#: Whether two trials may overlap in a kind's use, or a genre's trials at all.
Overlap = Literal["forbidden", "allowed"]

OptionType = Literal[
    "string",
    "integer",
    "number",
    "boolean",
    "duration",
    "rate",
    "list",
    "mapping",
    "path",
    "paths",
    "command",
    "any",
]

_NAME = r"[A-Za-z_][A-Za-z0-9_.-]*"
#: A placeholder (group 2), or one doubled (group 1). A doubled one is its own text,
#: ``{{name}}`` is ``{name}``: always, in an option that is not prompt text; in prompt text,
#: where its name is filled there. Every other brace, doubled or not, is text as written, so
#: a prompt holding JSON (``{"a": {"b": 1}}``) or a template (``{{ user.name }}``,
#: ``{{user}}`` where nothing fills ``user``) is sent as it was written; so is a ``{name}``
#: nothing fills, which validation refuses outside prompt text.
_PLACEHOLDER = re.compile(rf"\{{\{{({_NAME})\}}\}}|\{{({_NAME})\}}")
#: A value that is one placeholder and nothing else: filled, it becomes the level itself.
_WHOLE = re.compile(rf"\{{({_NAME})\}}")
_DURATION = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(ms|s|m|h)\s*$")
_SECONDS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
_RATE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(?:/\s*(s|m))?\s*$")

#: The prefix of a key that is a note: it sits beside a kind's options and is not checked.
NOTE_PREFIX = "x-"


def placeholders(value: Any) -> list[str]:
    """Every ``{name}`` in the strings of ``value``, in order of appearance; a doubled one
    (``{{name}}``) is text, not one: its own (``{name}``) where ``name`` is filled, else as
    written."""
    if isinstance(value, str):
        return [name for _, name in _PLACEHOLDER.findall(value) if name]
    if isinstance(value, Mapping):
        return [name for item in value.values() for name in placeholders(item)]
    if isinstance(value, list | tuple):
        return [name for item in value for name in placeholders(item)]
    return []


def escapes(value: Any) -> list[str]:
    """The name of every doubled placeholder (``{{name}}``) in the strings of ``value``, in
    order of appearance."""
    if isinstance(value, str):
        return [name for name, _ in _PLACEHOLDER.findall(value) if name]
    if isinstance(value, Mapping):
        return [name for item in value.values() for name in escapes(item)]
    if isinstance(value, list | tuple):
        return [name for item in value for name in escapes(item)]
    return []


def fill(
    value: Any,
    bound: Mapping[str, Any],
    *,
    escaped: bool = False,
    later: Collection[str] = (),
    literal: bool = False,
) -> Any:
    """``value`` with each ``{name}`` that ``bound`` knows replaced by its level, in every
    string at any depth of mappings and lists. A string that is one placeholder and nothing
    else becomes the level itself, with its type (``"{t}"`` filled with 0.5 is 0.5); one
    inside more text is written into it. A doubled placeholder (``{{name}}``) whose name
    ``bound`` knows, or any when ``literal`` (an option that is not prompt text), becomes
    its text (``{name}``); one a later filling fills (``later``, or every one when
    ``escaped``) stays doubled for it. An unknown name, and every other brace, stays as
    written."""
    if isinstance(value, str):
        whole = _WHOLE.fullmatch(value)
        if whole is not None and whole.group(1) in bound:
            return bound[whole.group(1)]

        def replaced(match: re.Match[str]) -> str:
            text, name = match.group(1), match.group(2)
            if text is not None:
                kept = escaped or text in later
                undoubled = not kept and (literal or text in bound)
                return f"{{{text}}}" if undoubled else match.group(0)
            return str(bound[name]) if name in bound else match.group(0)

        return _PLACEHOLDER.sub(replaced, value)
    if isinstance(value, Mapping):
        return {
            key: fill(item, bound, escaped=escaped, later=later, literal=literal)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [fill(item, bound, escaped=escaped, later=later, literal=literal) for item in value]
    return value


def fill_options(
    options: Mapping[str, Any], bound: Mapping[str, Any], kind: Kind | None
) -> dict[str, Any]:
    """The ``options`` of an entry of ``kind`` filled with ``bound``, as a trial has them. In
    prompt text (an option the kind declares ``text``), a doubled name is its text where
    ``bound`` fills it and is sent as written where nothing does (a template's
    ``{{user}}``); one the adapter fills again itself (the option's ``binds``: a loop's
    ``{response}``) stays doubled, so that it is un-doubled once, by the adapter's filling.
    In any other option every doubled name is its text, filled there or not: ``{{HOME}}``
    in a command is ``{HOME}``. Only a subject's and a probe's options are filled; an
    environment's and a sensor's are sent as written."""
    declared = kind.options if kind is not None else {}
    filled: dict[str, Any] = {}
    for key, value in options.items():
        option = declared.get(key)
        if option is not None and option.text:
            filled[key] = fill(value, bound, later=option.binds)
        else:
            filled[key] = fill(value, bound, literal=True)
    return filled


def per_cell(
    options: Mapping[str, Any],
    factors: Mapping[str, tuple[Level, ...]],
    *,
    text: Collection[str] = (),
) -> list[Any]:
    """``options`` filled for each cell of ``factors``, as a trial in that cell has them
    but with each doubled placeholder kept doubled: an adapter asked about them (a preflight,
    a review) reads a placeholder that is left as one only a trial fills (an environment's
    binding), and an escaped ``{{name}}`` as text. In an option that is prompt text
    (``text``), every ``{name}`` left is doubled too: no setting is read from it, and code
    in a prompt (``f"{user}"``) is text. Each distinct filling once, in the order of the
    cells."""
    found: list[Any] = []
    for cell in cells(dict(factors)):
        filled = fill(options, cell, escaped=True)
        filled = {key: _as_text(value) if key in text else value for key, value in filled.items()}
        if filled not in found:
            found.append(filled)
    return found


def _as_text(value: Any) -> Any:
    """``value`` with each ``{name}`` in it doubled, the text it is to an adapter."""
    return fill(value, {name: f"{{{{{name}}}}}" for name in placeholders(value)}, escaped=True)


def seconds(value: Any) -> float | None:
    """A duration option as seconds: ``60s``, ``2m``, ``500ms``, ``1h`` or a bare number of
    seconds. None when it is not a duration."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        match = _DURATION.match(value)
        if match:
            return float(match.group(1)) * _SECONDS[match.group(2)]
    return None


def duration_of(options: Mapping[str, Any], name: str) -> float:
    """The duration option ``name`` of ``options`` as an adapter is given them (its default
    filled in when it was left out), in seconds. Raises :class:`ValueError`, naming the
    option and its value, when it is not a duration: a placeholder a cell filled with
    something else, since validation holds what is written."""
    value = options[name]
    found = seconds(value)
    if found is None:
        raise ValueError(f"{name} {value!r} is not a duration")
    return found


def arrivals(value: Any) -> tuple[int, Literal["s", "m"]] | None:
    """A rate option as (arrivals, per second or per minute): ``80/s``, ``600/m`` or a bare
    number of arrivals per second. None when it is not a whole number of at least one
    arrival: ``2.5/s`` is written ``150/m``, never rounded."""
    if isinstance(value, bool):
        return None
    match = _RATE.match(str(value))
    if match is None:
        return None
    count = float(match.group(1))
    if count < 1 or not count.is_integer():
        return None
    return int(count), "m" if match.group(2) == "m" else "s"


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


#: The defaults an entry is carried out with besides what it writes: an option's value, or,
#: for a mapping declared field by field, the defaults inside it.
type Filled = dict[str, Level | Filled]

#: An option of the subjects a probe or a sensor reads, as ``default_from`` names one: the
#: runtime the subject runs on decides, not an option of the entry itself.
SUBJECT_PREFIX = "subject."


class DefaultBy(Record):
    """A default that follows another option's value: the option beside it, of the same
    kind or the same mapping (``load_model``), and the default for each of its values. A
    value it names nothing for leaves the option without a default."""

    option: Name
    values: dict[str, Level] = Field(min_length=1)


class Option(Record):
    type: OptionType = "string"
    required: bool = False
    #: The legal values, where the option is a closed choice.
    allowed: tuple[str, ...] = ()
    #: Other options' values that make this one required: ``{load_model: open}``.
    required_when: dict[str, str] = {}
    #: The values to choose between, each with what choosing it means, where the set is
    #: open (unlike ``allowed``, another value is accepted). A missing option's fix lists
    #: them, so an author picks one knowingly rather than inheriting a default.
    choices: dict[str, str] = {}
    #: For a ``command``, or a ``string`` that names a program or a file: the option that
    #: holds the directory its relative paths are relative to (``cwd``), itself relative to the
    #: experiment. Absent: the experiment's directory. Only a command's files are digested.
    within: str = ""
    #: The placeholders the adapter fills in this option's value itself, at run time (a
    #: loop's ``{prompt}`` and ``{response}``): validation reads them as bound, and a
    #: default inside the option may hold them.
    binds: tuple[str, ...] = ()
    #: The value is prompt text, sent to a model as text (a prompt, a system prompt, a
    #: rubric), not a setting. A ``{name}`` in it that nothing fills is sent as written,
    #: since a prompt may hold code (``f"{user}"``), and validation warns of it rather
    #: than refusing it.
    text: bool = False
    #: The value an entry that leaves the option out is carried out with. Data, not an
    #: adapter's constant: the design holds it, the plan shows it with the kind it came
    #: from, and a registration freezes it, so a later default moves no registered verdict
    #: unseen. None: the option has no value when it is left out (a feature not used).
    default: Level | None = None
    #: A default that follows another option's value (:class:`DefaultBy`): ``concurrency``
    #: follows ``load_model``. Resolved, shown and frozen as ``default`` is.
    default_by: DefaultBy | None = None
    #: For an option whose value, left out, is the runtime's own (an agent's ``max_turns``):
    #: the options that may name that runtime, the first one written deciding: options of
    #: the same kind, or, for a probe or a sensor, ``subject.<option>`` of the subjects it
    #: reads. ix cannot know such a value, so the plan says whose it is instead.
    default_from: tuple[str, ...] = ()
    #: For an option whose absence is a behaviour, not a value ix could hold (an agent's
    #: ``tools`` left out is every tool the runtime offers): what leaving it out means. The
    #: plan shows it as the option's default, from its kind.
    left_out: str = ""
    #: For a ``mapping`` whose keys are fixed (a loop's ``strategy`` and ``rounds``): each
    #: key, declared as an option is, with its type, whether it is required and its default.
    #: No other key may be written there.
    fields: dict[Name, Option] = {}
    #: For a ``mapping`` whose keys the author names (``services``): what each value is,
    #: declared as an option is, its ``fields`` and their defaults included.
    entries: Option | None = None
    description: str = ""

    @model_validator(mode="after")
    def _one_default(self) -> Option:
        given = [
            self.default is not None,
            self.default_by is not None,
            bool(self.default_from),
            bool(self.left_out),
        ]
        if sum(given) > 1:
            raise ValueError(
                "an option takes its default from one of default, default_by, default_from "
                "and left_out"
            )
        if any(given) and (self.required or self.required_when):
            raise ValueError("a required option has no default")
        candidates = [self.default] if self.default is not None else []
        candidates += list(self.default_by.values.values()) if self.default_by else []
        for value in candidates:
            if not _fits(value, self, placeheld=False):
                raise ValueError(
                    f"default {value!r} is not a {_TYPE_WORDS.get(self.type, self.type)}"
                    + (f" of {', '.join(self.allowed)}" if self.allowed else "")
                )
        if (self.fields or self.entries is not None) and self.type != "mapping":
            raise ValueError("only a mapping declares fields or entries")
        if self.fields and self.entries is not None:
            raise ValueError("a mapping declares its fields, or what each of its entries is")
        return self


class _Declared(Record):
    """What every kind declares, whatever its family; each family's record adds its own.

    A record of one family has only that family's fields, so a key another family declares
    is refused like any other key the record does not have.
    """

    #: The family the record is of; its ``name`` names the same one.
    family: ClassVar[Family]

    schema_: Literal["ix.v1.kind"] = Field(default=schema.KIND, alias="schema")
    #: Type URL: ``<namespace>.v<N>.<family>.<name>``.
    name: str
    summary: str = Field(min_length=1)
    options: dict[Name, Option] = {}
    offers: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    #: Whether two trials may use this kind at once: ``allowed`` when neither changes what
    #: the other measures (a fresh session each), ``forbidden`` when they would (a fixed
    #: port, a load generator, an environment brought up once for every trial). A kind
    #: that does not say forbids it.
    overlap: Overlap = "forbidden"

    @model_validator(mode="after")
    def _coherent(self) -> Self:
        if schema.family_of(self.name) != self.family:
            raise ValueError(
                f"{self.name!r} is not a {self.family} kind's type URL; write "
                f"<namespace>.v1.{self.family}.<name>"
            )
        _coherent(self.options, (), reads_subjects=self.family in ("probe", "sensor"))
        return self

    @property
    def label(self) -> str:
        """The name an experiment writes: short for a built-in, the type URL otherwise."""
        return schema.short(self.name)

    @property
    def text_options(self) -> tuple[str, ...]:
        """The options whose value is prompt text (``text``)."""
        return tuple(name for name, option in self.options.items() if option.text)

    def defaults(self, written: Mapping[str, Any]) -> Filled:
        """What an entry written as ``written`` is carried out with besides what it writes:
        the default of each option it leaves out, ``default`` or ``default_by``, and inside
        a mapping it writes that declares its ``fields`` (or what each of its ``entries``
        is), the default of each key it leaves out there."""
        return _filled(self.options, written)

    def left_to_runtime(
        self, written: Mapping[str, Any], subjects: Iterable[Mapping[str, Any]] = ()
    ) -> dict[str, str]:
        """Each option ``written`` leaves out whose value is then its runtime's own
        (``default_from``), with the runtime as ``written`` names it: the value of the first
        of its ``default_from`` options written there, or, for ``subject.<option>``, the
        values ``subjects`` write, joined; empty when none is."""
        named = list(subjects)
        found: dict[str, str] = {}
        for name, option in self.options.items():
            if not option.default_from or name in written:
                continue
            runtimes: list[str] = []
            for key in option.default_from:
                if key.startswith(SUBJECT_PREFIX):
                    key = key.removeprefix(SUBJECT_PREFIX)
                    runtimes = sorted({str(s[key]) for s in named if s.get(key)})
                elif written.get(key):
                    runtimes = [str(written[key])]
                if runtimes:
                    break
            found[name] = ", ".join(runtimes)
        return found

    def left_out(self, written: Mapping[str, Any]) -> dict[str, str]:
        """Each option ``written`` leaves out that declares what that means (``left_out``),
        with its meaning."""
        return {
            name: option.left_out
            for name, option in self.options.items()
            if option.left_out and name not in written
        }

    def required(self, options: Mapping[str, Any]) -> tuple[str, ...]:
        """The options that must be written beside this kind, given the ``options`` that are."""
        return _required(self.options, options)


class SubjectKind(_Declared):
    """A subject kind: what is reached for each trial."""

    family: ClassVar[Family] = "subject"

    #: Whether each trial reaches one of its own (a program started for it, a new session), so
    #: that what one trial leaves behind in it does not reach the next. Trials are independent
    #: only when it does; a kind that does not say is taken not to.
    fresh: bool = False


class ProbeKind(_Declared):
    """A probe kind: what is applied to the subject in each trial."""

    family: ClassVar[Family] = "probe"

    #: The duration options that add up to the length of one trial.
    duration: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _timed(self) -> ProbeKind:
        for name in self.duration:
            if name not in self.options or self.options[name].type != "duration":
                raise ValueError(f"duration names {name!r}, which is not a duration option")
        return self


class SensorKind(_Declared):
    """A sensor kind: what reads a trial, and the metrics it provides."""

    family: ClassVar[Family] = "sensor"

    #: The metrics this sensor provides: at least one, each name once.
    metrics: tuple[Metric, ...] = Field(min_length=1)
    #: The probe truth keys this sensor reads.
    truth: tuple[str, ...] = ()
    #: The expected and observed labels its readings' detail holds.
    confusion: Confusion | None = None

    @model_validator(mode="after")
    def _distinct(self) -> SensorKind:
        names = [metric.name for metric in self.metrics]
        if len(set(names)) != len(names):
            raise ValueError("a metric is declared more than once")
        return self


class EnvironmentKind(_Declared):
    """An environment kind: what is brought up once, around every trial."""

    family: ClassVar[Family] = "environment"

    #: Whether it carries nothing from one trial to the next. It is brought up once for the
    #: run, so only one that brings nothing up does.
    fresh: bool = False
    #: The keys each service it brings up is bound with (``host``, ``port``, ``url``), which a
    #: subject's or a probe's option names as ``{<service>.<key>}``.
    service_keys: tuple[str, ...] = ()


#: The record of each family, by family.
KIND_RECORDS: Mapping[Family, type[_Declared]] = {
    record.family: record for record in (SubjectKind, ProbeKind, SensorKind, EnvironmentKind)
}


def _family_tag(value: Any) -> str | None:
    """Which record a declaration is: the family its ``name`` names, read from the data or
    from a record already built. None when it names no kind's family."""
    name = value.get("name") if isinstance(value, Mapping) else getattr(value, "name", None)
    family = schema.family_of(name) if isinstance(name, str) else None
    return family if family in KIND_FAMILIES else None


#: A kind of any family: one of the four records, which one by the family segment of its
#: ``name``. A kind file is read as one, its YAML unchanged; a kind built in code names its
#: family's record (``SensorKind(...)``), and data is read with :func:`kind_of`.
Kind = Annotated[
    Annotated[SubjectKind, Tag(SubjectKind.family)]
    | Annotated[ProbeKind, Tag(ProbeKind.family)]
    | Annotated[SensorKind, Tag(SensorKind.family)]
    | Annotated[EnvironmentKind, Tag(EnvironmentKind.family)],
    Discriminator(
        _family_tag,
        custom_error_type="kind_name",
        custom_error_message="'name' is not a kind's type URL; write name: "
        f"<namespace>.v1.<{'|'.join(KIND_FAMILIES)}>.<name>",
    ),
]

_KIND: TypeAdapter[Kind] = TypeAdapter(Kind)


def kind_of(data: Mapping[str, Any]) -> Kind:
    """The kind ``data`` declares, as the record of the family its ``name`` names. Raises
    :class:`pydantic.ValidationError` when it is not one; each error's location starts with
    the family's tag."""
    return _KIND.validate_python(data)


# --- the declaration's own rules, and its defaults ---------------------------------------


def _coherent(
    declared: Mapping[str, Option], binds: tuple[str, ...], *, reads_subjects: bool
) -> None:
    """Hold each option of ``declared`` (a kind's, or a mapping's ``fields``) to the options
    beside it: what makes it required, the directory a command is within, the option its
    default follows and those that name the runtime whose value it is are options beside it;
    a default holds no placeholder but those an option enclosing it ``binds``. Raises
    :class:`ValueError` naming the first that is not."""
    for name, option in declared.items():
        unknown = sorted(set(option.required_when) - set(declared))
        if unknown:
            raise ValueError(f"{name} is required_when {unknown}, which are not options")
        placed = option.type in ("command", "string")
        if option.within and (not placed or option.within not in declared):
            raise ValueError(
                f"{name} is within {option.within!r}: a command or a string names an option"
            )
        beside = {key for key in option.default_from if not key.startswith(SUBJECT_PREFIX)}
        of_subjects = set(option.default_from) - beside
        if name in beside or not beside <= set(declared) or (of_subjects and not reads_subjects):
            raise ValueError(
                f"{name} takes its default from {list(option.default_from)}: each names another "
                "option beside it, or, for a probe or a sensor, subject.<option>"
            )
        by = option.default_by
        if by is not None and (by.option == name or by.option not in declared):
            raise ValueError(
                f"{name}'s default follows {by.option!r}, which is not an option beside it"
            )
        bound = (*binds, *option.binds)
        held = [option.default] if option.default is not None else []
        held += list(by.values.values()) if by is not None else []
        stray = sorted({p for value in held for p in placeholders(value)} - set(bound))
        if stray:
            raise ValueError(f"{name}'s default holds {stray}, which nothing binds there")
        _coherent(option.fields, bound, reads_subjects=reads_subjects)
        if option.entries is not None:
            _coherent({name: option.entries}, bound, reads_subjects=reads_subjects)


def _default(option: Option, beside: Mapping[str, Any]) -> Level | None:
    """What ``option`` is left out as, given the values beside it: its ``default``, or what
    its ``default_by`` gives the value of the option it follows; None for neither."""
    if option.default is not None:
        return option.default
    by = option.default_by
    if by is None or placeholders(beside.get(by.option)):
        return None
    followed = beside.get(by.option)
    return None if followed is None else by.values.get(_level_text(followed))


def _level_text(value: Any) -> str:
    """A value as a ``default_by`` names it: ``true`` for True, as written otherwise."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _filled(declared: Mapping[str, Option], written: Mapping[str, Any]) -> Filled:
    """The defaults of what ``written`` leaves out of ``declared``, key by key, inside the
    mappings it writes too. A default that follows another option reads that option as it
    is carried out: written, or its own default."""
    found: Filled = {
        name: option.default
        for name, option in declared.items()
        if name not in written and option.default is not None
    }
    beside = {**found, **written}
    for name, option in declared.items():
        if name in written:
            inner = written[name]
            if isinstance(inner, Mapping) and (nested := _inner(option, inner)):
                found[name] = nested
        elif (value := _default(option, beside)) is not None:
            found[name] = value
    return found


def _inner(option: Option, written: Mapping[str, Any]) -> Filled:
    """The defaults inside the mapping ``written`` that ``option`` declares further."""
    if option.fields:
        return _filled(option.fields, written)
    if option.entries is None or not option.entries.fields:
        return {}
    return {
        key: nested
        for key, item in written.items()
        if isinstance(item, Mapping) and (nested := _filled(option.entries.fields, item))
    }


def merged(defaults: Mapping[str, Any], written: Mapping[str, Any]) -> dict[str, Any]:
    """``written`` with each value of ``defaults`` it leaves out, mapping by mapping: an
    entry's options as it is carried out. What is written wins."""
    found = dict(defaults)
    for key, value in written.items():
        held = found.get(key)
        if isinstance(held, Mapping) and isinstance(value, Mapping):
            found[key] = merged(held, value)
        else:
            found[key] = value
    return found


def _required(declared: Mapping[str, Option], options: Mapping[str, Any]) -> tuple[str, ...]:
    """The keys of ``declared`` that must be written, given the ``options`` that are."""
    return tuple(
        name
        for name, option in declared.items()
        if option.required
        or (
            option.required_when
            and all(options.get(key) == value for key, value in option.required_when.items())
        )
    )


# --- options -----------------------------------------------------------------------------


def _fits(value: Any, option: Option, *, placeheld: bool = True) -> bool:
    """Whether ``value`` is of ``option``'s type and allowed values. A value holding a
    placeholder fits while ``placeheld``: it is bound per cell, and its type known only
    then."""
    if placeheld and placeholders(value):
        return True
    match option.type:
        case "string":
            ok = isinstance(value, str)
        case "integer":
            ok = isinstance(value, int) and not isinstance(value, bool)
        case "number":
            ok = isinstance(value, int | float) and not isinstance(value, bool)
        case "boolean":
            ok = isinstance(value, bool)
        case "duration":
            ok = seconds(value) is not None
        case "rate":
            ok = arrivals(value) is not None
        case "list":
            ok = isinstance(value, list | tuple)
        case "mapping":
            ok = isinstance(value, Mapping)
        case "path":
            ok = isinstance(value, str) and bool(value)
        case "paths":
            ok = isinstance(value, list | tuple) and all(map(_a_path, value))
        case "command":
            ok = isinstance(value, list | tuple) and bool(value) and all(map(_an_argument, value))
        case _:
            ok = True
    return ok and (not option.allowed or str(value) in option.allowed)


def _an_argument(item: Any) -> bool:
    """An item of a ``command``: a program or an argument, written as text or a number."""
    return isinstance(item, str | int | float) and not isinstance(item, bool)


def _a_path(item: Any) -> bool:
    """An item of a ``paths`` option: a path, or a mapping that holds one (``{type: local,
    path: plugins/lint}``)."""
    path = item.get("path") if isinstance(item, Mapping) else item
    return isinstance(path, str) and bool(path)


#: A type's name in a sentence, where it is not the name itself.
_TYPE_WORDS = {
    "paths": "list of paths",
    "command": "command: a program and its arguments, as a non-empty list of text",
}

_EXAMPLES = {
    "duration": ", such as 60s or 2m",
    "rate": ", a whole number of arrivals such as 80/s or 600/m (2.5/s is 150/m)",
    "path": ", relative to the experiment's directory",
    "paths": ", each relative to the experiment's directory",
}


def services(options: Mapping[str, Any]) -> tuple[str, ...] | None:
    """The services an environment's options name: the keys of a ``services`` mapping or the
    items of a list; None when they name none, so which services come up is known only once
    they are up (a compose file's every service)."""
    named = options.get("services")
    if isinstance(named, Mapping):
        return tuple(str(name) for name in named)
    if isinstance(named, list | tuple) and named:
        return tuple(str(name) for name in named)
    return None


def binding_names(
    kind: EnvironmentKind | None, options: Mapping[str, Any]
) -> tuple[str, ...] | None:
    """Every ``<service>.<key>`` an environment of ``kind`` written with ``options`` binds;
    None when its services are not named, so any service may be."""
    if kind is None or not kind.service_keys:
        return ()
    named = services(options)
    if named is None:
        return None
    return tuple(f"{service}.{key}" for service in named for key in kind.service_keys)


def placed(kind: Kind, options: Mapping[str, Any], base: str) -> dict[str, Any]:
    """``options`` with each option ``kind`` declares a ``path``, and each directory a
    ``command`` is ``within`` (its ``cwd``), resolved against the directory ``base``: a
    relative one is joined to it, an absolute one stands."""
    joined = dict(options)
    within = {option.within for option in kind.options.values() if option.within}
    for name, option in kind.options.items():
        value = joined.get(name)
        if (
            (option.type == "path" or name in within)
            and isinstance(value, str)
            and not value.startswith("/")
        ):
            joined[name] = f"{base.rstrip('/')}/{value}"
    return joined


def check_options(kind: Kind, options: Mapping[str, Any], path: str) -> list[Problem]:
    """Hold the options written beside a kind to its declaration: unknown keys, missing
    required ones, wrong types, and the same inside each mapping it declares further.
    ``path`` is the entry (``subjects.buffered``)."""
    owner = _Owner(f"{kind.family} kind {kind.label}", kind.label, f"beside kind: {kind.label}")
    return _checked(kind.options, options, path, owner)


@dataclass(frozen=True)
class _Owner:
    """Whose options a problem is about, in its words: what holds them (``probe kind
    prompt``, ``option 'loop'``), its short name, and where a missing one is added."""

    holder: str
    label: str
    place: str


def _checked(
    declared: Mapping[str, Option], options: Mapping[str, Any], path: str, owner: _Owner
) -> list[Problem]:
    """:func:`check_options` for ``declared``, the options of ``owner``, written at
    ``path``."""
    known = tuple(declared)
    problems: list[Problem] = []
    for key, value in options.items():
        if key.startswith(NOTE_PREFIX):
            continue
        option = declared.get(key)
        if option is None:
            problems.append(
                problem(
                    f"{path}.{key}",
                    kind="option_unknown",
                    message=f"{owner.holder} takes no option {key!r}"
                    + (f"; it takes {', '.join(known)}" if known else "; it takes none"),
                    fix=f"remove {key!r} or correct its spelling"
                    + (f" (options: {', '.join(known)})" if known else "")
                    + f"; prefix a note with {NOTE_PREFIX!r}",
                    allowed=known,
                    got=key,
                )
            )
        elif not _fits(value, option):
            expected = (
                f"one of {', '.join(option.allowed)}"
                if option.allowed
                else f"a {_TYPE_WORDS.get(option.type, option.type)}"
            )
            problems.append(
                problem(
                    f"{path}.{key}",
                    kind="option_invalid",
                    message=f"{owner.label} option {key!r} is {expected}; got {value!r}",
                    fix=f"{key}: {option.allowed[0]}"
                    if option.allowed
                    else f"give {key!r} {expected}" + _EXAMPLES.get(option.type, ""),
                    allowed=option.allowed,
                    got=value if isinstance(value, str | int | float | bool) else None,
                )
            )
        elif isinstance(value, Mapping):
            problems += _within_mapping(option, value, f"{path}.{key}", key)
    for key in _required(declared, options):
        if key not in options:
            problems.append(_missing(declared[key], key, path, owner))
    problems += _unfollowed(declared, options, path)
    return problems


def _within_mapping(option: Option, value: Mapping[str, Any], path: str, key: str) -> list[Problem]:
    """The problems inside a mapping ``option`` declares further: its ``fields``, or each of
    its ``entries``."""
    if option.fields:
        return _checked(option.fields, value, path, _Owner(f"option {key!r}", key, f"in {key}"))
    entry = option.entries
    if entry is None:
        return []
    problems: list[Problem] = []
    for name, item in value.items():
        if not _fits(item, entry):
            problems.append(
                problem(
                    f"{path}.{name}",
                    kind="option_invalid",
                    message=f"{key} {name!r} is a {_TYPE_WORDS.get(entry.type, entry.type)}; "
                    f"got {item!r}",
                    fix=f"give {key}.{name} as its declaration says",
                )
            )
        elif isinstance(item, Mapping) and entry.fields:
            within = _Owner(f"{key} {name!r}", name, f"in {key}.{name}")
            problems += _checked(entry.fields, item, f"{path}.{name}", within)
    return problems


def _unfollowed(
    declared: Mapping[str, Option], options: Mapping[str, Any], path: str
) -> list[Problem]:
    """An option left out whose default follows one a cell fills: which default applies is
    known only per cell, and a design holds one default per entry, so it must be written."""
    return [
        problem(
            f"{path}.{name}",
            kind="option_missing",
            message=f"{name}'s default follows {option.default_by.option}, which a cell fills, "
            "so which default applies is known only per trial",
            fix=f"write {name!r}, or write {option.default_by.option!r} without a placeholder",
        )
        for name, option in declared.items()
        if option.default_by is not None
        and name not in options
        and placeholders(options.get(option.default_by.option))
    ]


def _missing(option: Option, key: str, path: str, owner: _Owner) -> Problem:
    when = ", ".join(f"{other} is {value}" for other, value in option.required_when.items())
    return problem(
        f"{path}.{key}",
        kind="option_missing",
        message=f"{owner.holder} requires option {key!r}"
        + (f" when {when}" if when else "")
        + (f": {option.description}" if option.description else ""),
        fix=f"add {key!r} {owner.place}"
        + (
            "; choose one of "
            + ", ".join(f"{value} ({means})" for value, means in option.choices.items())
            if option.choices
            else ""
        ),
    )


# --- the set of kinds --------------------------------------------------------------------


class Kinds(Record):
    """The kinds an experiment may name, and the files that were refused, with reasons."""

    schema_: Literal["ix.v1.kinds"] = Field(default=schema.KINDS, alias="schema")
    kinds: dict[str, Kind] = {}
    #: Refused kind files, by kind name (or by origin when the file gave no name).
    rejected: dict[str, tuple[Problem, ...]] = {}
    #: The kinds (type URLs) whose adapter is registered and builds here: a run can use
    #: these. A kind that is declared and not listed here can be validated, planned and
    #: registered, not run.
    runnable: tuple[str, ...] = ()
    #: Kinds (type URLs) whose registered adapter cannot be built here, each with why: a
    #: need nothing supplies, or a factory that built something not of its port's shape.
    unbuildable: dict[str, str] = {}
    #: Extensions that failed to load, one sentence each: an adapter one of them registers
    #: is missing from ``runnable``.
    quarantined: tuple[str, ...] = ()

    @overload
    def get(self, family: Literal["subject"], name: str) -> SubjectKind | None: ...
    @overload
    def get(self, family: Literal["probe"], name: str) -> ProbeKind | None: ...
    @overload
    def get(self, family: Literal["sensor"], name: str) -> SensorKind | None: ...
    @overload
    def get(self, family: Literal["environment"], name: str) -> EnvironmentKind | None: ...
    @overload
    def get(self, family: str, name: str) -> Kind | None: ...
    def get(self, family: str, name: str) -> Kind | None:
        """The kind of ``family`` an entry names ``name`` (short for a built-in, a type URL
        otherwise); None when no kind of that family has the name, a kind of another
        family included."""
        found = self.kinds.get(schema.url(family, name))
        return found if found is not None and found.family == family else None

    @overload
    def of(self, family: Literal["subject"]) -> tuple[SubjectKind, ...]: ...
    @overload
    def of(self, family: Literal["probe"]) -> tuple[ProbeKind, ...]: ...
    @overload
    def of(self, family: Literal["sensor"]) -> tuple[SensorKind, ...]: ...
    @overload
    def of(self, family: Literal["environment"]) -> tuple[EnvironmentKind, ...]: ...
    @overload
    def of(self, family: str) -> tuple[Kind, ...]: ...
    def of(self, family: str) -> tuple[Kind, ...]:
        return tuple(kind for kind in self.kinds.values() if kind.family == family)

    def names(self, family: str) -> tuple[str, ...]:
        return tuple(schema.short(kind.name) for kind in self.of(family))


def kinds(files: Iterable[DeclarationFile], *, grammar: schema.Grammar) -> Kinds:
    """Build the set of kinds from kind files. A file with any problem is refused whole and
    the others are unaffected; a name ``grammar`` refuses is a problem. When two files
    declare one name, a file that does not own it is refused alone if the other does, and
    both are refused otherwise."""
    rejected: dict[str, list[Problem]] = {}
    declared: dict[str, list[tuple[DeclarationFile, Kind]]] = {}

    for file in files:
        kind = _parsed(file, grammar, rejected)
        if kind is not None:
            declared.setdefault(kind.name, []).append((file, kind))

    accepted = settle(declared, rejected, noun="kind")
    return Kinds(
        kinds={name: kind for name, (_, kind) in sorted(accepted.items())},
        rejected={name: tuple(found) for name, found in sorted(rejected.items())},
    )


def _parsed(
    file: DeclarationFile, grammar: schema.Grammar, rejected: dict[str, list[Problem]]
) -> Kind | None:
    """The kind ``file`` declares, or None with its problems added to ``rejected``: a file
    that could not be read, does not hold an ``ix.v1.kind``, or has a name ``grammar``
    refuses."""
    if file.data is None:
        rejected.setdefault(file.origin, []).extend(file.problems or unreadable(file.origin))
        return None
    name = file.data.get("name")
    key = name if isinstance(name, str) and name else file.origin
    try:
        kind = kind_of(dict(file.data))
    except ValidationError as error:
        family = _family_tag(file.data)
        rejected.setdefault(key, []).extend(
            _as_kinds(found, family)
            for found in from_validation_error(error, source=file.origin, tagged=True)
        )
        return None
    misnamed = grammar(kind.name)
    if misnamed is not None:
        rejected.setdefault(kind.name, []).append(
            problem(
                "name",
                kind="kind_invalid",
                message=misnamed,
                fix=f"rename the kind: {schema.NAMING}",
                got=kind.name,
                source=file.origin,
            )
        )
        return None
    return kind


def _as_kinds(found: Problem, family: str | None) -> Problem:
    """A problem with a kind file in a kind's words: a value that does not fit is
    ``kind_invalid``, and a key the file's family does not have that another family's
    record does says which family declares it."""
    if found.kind == "invalid_value":
        return found.model_copy(update={"kind": "kind_invalid"})
    owners = [
        other
        for other, record in KIND_RECORDS.items()
        if other != family and found.path in record.model_fields
    ]
    if found.kind != "unknown_key" or family is None or not owners:
        return found
    return found.model_copy(
        update={
            "kind": "kind_invalid",
            "message": f"only a {' or '.join(owners)} kind declares {found.path!r}; this is a "
            f"{family} kind",
            "fix": f"remove {found.path!r}, or name the kind <namespace>.v1.{owners[0]}.<name> "
            f"if it is a {owners[0]}",
        }
    )


def unreadable(origin: str) -> tuple[Problem, ...]:
    """What a file that could not be read and says nothing more about why is refused for."""
    return (
        problem(
            "",
            kind="wrong_shape",
            message="the file could not be read as a YAML mapping",
            fix="make the file a YAML mapping of keys to values",
            source=origin,
        ),
    )


def settle[T](
    declared: Mapping[str, list[tuple[DeclarationFile, T]]],
    rejected: dict[str, list[Problem]],
    *,
    noun: str,
) -> dict[str, tuple[DeclarationFile, T]]:
    """Of the files that declare each name, the one that keeps it; the others are added to
    ``rejected``. A file that owns the name's namespace keeps it, and every file that does
    not is refused; two or more files alike are all refused, so that none silently wins.
    Which file keeps a name does not depend on the order the files were read in."""
    accepted: dict[str, tuple[DeclarationFile, T]] = {}
    for name, held in declared.items():
        owners = [entry for entry in held if entry[0].owned]
        if owners:
            for file, _ in held:
                if not file.owned:
                    rejected.setdefault(name, []).append(
                        problem(
                            "name",
                            kind="name_taken",
                            message=f"{name} belongs to the package that owns its namespace; "
                            "this file cannot declare it again",
                            fix=f"give this {noun} a name in its own namespace",
                            source=file.origin,
                        )
                    )
        contenders = owners or held
        if len(contenders) == 1:
            accepted[name] = contenders[0]
            continue
        for file, _ in contenders:
            rejected.setdefault(name, []).append(
                problem(
                    "name",
                    kind="name_taken",
                    message=f"{name} is declared by more than one {noun} file",
                    fix="give one of them another name; ix refuses both so that neither "
                    "silently wins",
                    source=file.origin,
                )
            )
    return accepted
