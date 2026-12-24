"""Configs: an adapter's options are its own pydantic model, handed to it built and validated.

The model is closed (:class:`gnx.config.Config`): an option it does not declare is refused by
its name. A field's type, default and ``description`` say what the option is, and what ix needs
to know of it beyond those is metadata in its ``Annotated``: :class:`Prompt`, :class:`Files`,
:class:`Within`, :class:`DefaultBy`, :class:`DefaultFrom`, :class:`LeftOut` and
:class:`Choices`. A default is the model's, never a constant of the adapter's code, so the
design resolves it, the plan shows it and a registration freezes it.

An option may itself be a model (a session's ``loop``) or a mapping of names to one (an
environment's ``services``). What ix knows of an option it knows of those inside, at any depth:
:func:`walk` goes over them all.

**A rule about one option is in its type; a rule about several is a**
``model_validator(mode="after")`` **of the model**, which places what it refuses at an option by
raising :func:`misfit`.

**How options are read** (:func:`read`). pydantic runs no rule about several options once one of
them has failed, so a failure that is only a placeholder waiting for its trial would hide every
such rule behind it. So each model, those inside one first, is read:

* whole, with no placeholder left in it;
* option by option, while it holds one only a trial fills: a name it does not have, one it needs,
  and every value against its type but for what fails only as a placeholder. The rules about
  several wait for the trial, and :attr:`Read.waits` says for which options;
* never with a placeholder inside longer text where no text goes: whatever fills it is text.

Values are held to their types strictly, as JSON data: ``"8"`` is not an integer, nor is
``true``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from functools import cache
from typing import TYPE_CHECKING, Annotated, Any, Literal, NamedTuple, get_args, get_origin

from gnx.config import Config
from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    PlainSerializer,
    PlainValidator,
    ValidationError,
    WithJsonSchema,
    create_model,
    field_validator,
)
from pydantic_core import ErrorDetails, InitErrorDetails, PydanticCustomError, to_json

from ix.domain.placeholders import as_text, fill, is_one, placeholders
from ix.domain.problem import problem

if TYPE_CHECKING:
    from gnx.problems import Problem
    from pydantic.fields import FieldInfo

    from ix.domain.experiment import Level

#: The prefix of a key that is a note: it sits beside the options and is none of them.
NOTE_PREFIX = "x-"

#: An option of the subjects a probe or a sensor reads, as :class:`DefaultFrom` names one.
SUBJECT_PREFIX = "subject."

#: An option of the probes applied to a subject, as :class:`Within` names one.
PROBE_PREFIX = "probe."
ELSEWHERE = (SUBJECT_PREFIX, PROBE_PREFIX)

#: The defaults an entry is carried out with besides what it writes: an option's value, or,
#: for a mapping that is a model, the defaults inside it.
type Filled = dict[str, Any]


# --- what a field's metadata says --------------------------------------------------------


@dataclass(frozen=True)
class _Marker:
    """Metadata of a field, shown in the config's JSON schema under its own name."""

    def __get_pydantic_json_schema__(self, core: Any, handler: Any) -> dict[str, Any]:
        shape: dict[str, Any] = handler(core)
        return {**shape, f"ix-{type(self).__name__.lower()}": asdict(self)}


@dataclass(frozen=True)
class Prompt(_Marker):
    """The value is prompt text, sent to a model as text, and not a setting. A ``{name}`` in it
    that nothing fills is sent as written, since a prompt may hold code (``f"{user}"``), and is
    warned of, not refused. ``fills``: the placeholders the adapter fills in it itself, at run
    time (a loop's ``{prompt}`` and ``{response}``)."""

    fills: tuple[str, ...] = ()


@dataclass(frozen=True)
class Files(_Marker):
    """The value names a file or a folder of the experiment, or a list of them, relative to its
    directory: digested as what was tested. ``upto``: what ends the path in the value, where
    more follows it (``@`` in ``task.py@name``). One that is also :class:`Within` a directory may
    name something else (a URL, a package's task), and is digested where a file is there."""

    upto: str = ""


@dataclass(frozen=True)
class Within(_Marker):
    """The value is relative to the directory the option ``directory`` names, itself relative to
    the experiment's; to the experiment's, when it names none. ``probe.<option>`` is an option of
    the probes, for a subject that is run where they are. A command (a program and its arguments)
    has each file it names digested."""

    directory: str = ""


@dataclass(frozen=True)
class DefaultBy(_Marker):
    """The default follows another option's value: the option beside it, and the default for
    each of its values. The field itself has none, and is an error to leave out where the other
    option's value is not named here, or is one a cell fills."""

    option: str
    values: Mapping[str, Level]


@dataclass(frozen=True)
class DefaultFrom(_Marker):
    """The value, left out, is the runtime's own (an agent's ``max_turns``), which ix cannot
    know. ``options`` are those that may name that runtime, the first one written deciding:
    beside it, or, for a probe or a sensor, ``subject.<option>`` of the subjects it reads."""

    options: tuple[str, ...]


@dataclass(frozen=True)
class LeftOut(_Marker):
    """Leaving the option out is a behaviour, not a value ix could show (an agent's ``tools``
    left out is every tool the runtime offers): what it means."""

    meaning: str


@dataclass(frozen=True)
class Choices(_Marker):
    """The values to choose between, each with what choosing it means, where the set is open:
    another value is accepted. A missing option's fix lists them, so an author picks one
    knowingly rather than inheriting a default."""

    meanings: Mapping[str, str]


def marked[T](field: FieldInfo, by: type[T]) -> T | None:
    """The metadata of ``field`` that is a ``by``; None when it has none."""
    return next((item for item in field.metadata if isinstance(item, by)), None)


# --- the types an option's text is read as -----------------------------------------------

_DURATION = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(ms|s|m|h)\s*$")
_SECONDS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
_RATE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(?:/\s*(s|m))?\s*$")


def _seconds(value: Any) -> float:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    match = _DURATION.match(value) if isinstance(value, str) else None
    if match is None:
        raise ValueError(f"{value!r} is not a duration, such as 60s or 2m")
    return float(match.group(1)) * _SECONDS[match.group(2)]


#: A time in seconds, none at all included, written ``60s``, ``2m``, ``500ms``, ``1h`` or as a
#: number of seconds.
Seconds = Annotated[
    float,
    BeforeValidator(_seconds),
    Field(ge=0),
    PlainSerializer(lambda value: f"{value:.12g}s", return_type=str),
    WithJsonSchema({"type": ["string", "number"], "format": "duration"}),
]
#: :data:`Seconds`, and more than none.
Duration = Annotated[Seconds, Field(gt=0)]


class Arrivals(NamedTuple):
    """An arrival rate: a whole number of arrivals each second or each minute."""

    number: int
    per: Literal["s", "m"]


def _arrivals(value: Any) -> Arrivals:
    match = None if isinstance(value, bool) else _RATE.match(str(value))
    count = float(match.group(1)) if match is not None else 0.0
    if match is None or count < 1 or not count.is_integer():
        raise ValueError(
            f"{value!r} is not a whole number of arrivals, such as 80/s or 600/m (2.5/s is 150/m)"
        )
    return Arrivals(int(count), "m" if match.group(2) == "m" else "s")


#: An arrival rate, written ``80/s``, ``600/m`` or as a number of arrivals a second.
Rate = Annotated[
    Arrivals,
    PlainValidator(_arrivals),
    WithJsonSchema({"type": ["string", "number"], "format": "rate"}),
]


def _number_as_text(value: Any) -> Any:
    return str(value) if isinstance(value, int | float) and not isinstance(value, bool) else value


#: Text, or a number where text goes: a port in a command is written ``8080``.
Text = Annotated[
    str, BeforeValidator(_number_as_text), WithJsonSchema({"type": ["string", "number"]})
]
#: A program and its arguments.
Command = Annotated[
    tuple[Text, ...],
    Field(min_length=1),
    WithJsonSchema({"type": "array", "items": {"type": ["string", "number"]}, "format": "command"}),
]


class NoOptions(Config):
    """The config of an adapter that takes no option."""


# --- a config as declared ----------------------------------------------------------------


@cache
def shapes(model: type[BaseModel]) -> dict[str, dict[str, Any]]:
    """The JSON schema of each option of ``model``, a definition it refers to in its place."""
    schema = model.model_json_schema()
    held = schema.get("$defs", {})

    def inline(shape: dict[str, Any]) -> dict[str, Any]:
        named = shape.get("$ref", "").rpartition("/")[2]
        shape = {**held.get(named, {}), **shape}
        if "anyOf" in shape:
            shape["anyOf"] = [inline(part) for part in shape["anyOf"]]
        return shape

    return {name: inline(shape) for name, shape in schema.get("properties", {}).items()}


def json_types(shape: Mapping[str, Any]) -> set[str]:
    """The JSON types a value of ``shape`` may have; ``any`` for one that says none."""
    if "anyOf" in shape:
        return {name for part in shape["anyOf"] for name in json_types(part)}
    named = shape.get("type", "any")
    return {named} if isinstance(named, str) else set(named)


def model_in(field: FieldInfo) -> tuple[type[BaseModel] | None, bool]:
    """The model the value of ``field`` is read as, if any, and whether it is a mapping whose
    keys are the author's, each value one of it (``services: dict[str, Service]``)."""
    held = get_args(field.annotation)
    some = [part for part in held if part is not type(None)]
    annotation = some[0] if len(some) == 1 < len(held) else field.annotation
    keyed = get_origin(annotation) is dict
    one = get_args(annotation)[1] if keyed else annotation
    return (one, keyed) if isinstance(one, type) and issubclass(one, BaseModel) else (None, False)


def inside(field: FieldInfo, value: Any) -> dict[Any, tuple[type[BaseModel], Mapping[str, Any]]]:
    """Each mapping in ``value`` that ``field`` reads as a model, by its key; by None for the
    value itself. None where any of it is something else: the option is then one value."""
    model, keyed = model_in(field)
    if model is None or not isinstance(value, Mapping):
        return {}
    held = value if keyed else {None: value}
    whole = all(isinstance(one, Mapping) for one in held.values())
    return {key: (model, one) for key, one in held.items()} if whole else {}


def together(field: FieldInfo, parts: Mapping[Any, Any]) -> Any:
    """What :func:`inside` took apart, put together again."""
    return parts if model_in(field)[1] else parts[None]


class Option(NamedTuple):
    """One option of a config, at any depth: its path, its field, and the options as written of
    the model it is in, its own value among them where it is written."""

    path: str
    name: str
    field: FieldInfo
    beside: Mapping[str, Any]

    @property
    def value(self) -> Any:
        return self.beside.get(self.name)


def walk(model: type[BaseModel], written: Mapping[str, Any], at: str = "") -> Iterator[Option]:
    """Every option of ``model``, and of each model inside it that ``written`` writes, but for
    those models themselves."""
    for name, field in model.model_fields.items():
        models = inside(field, written.get(name))
        for key, (inner, held) in models.items():
            yield from walk(inner, held, f"{at}{name}." + ("" if key is None else f"{key}."))
        if not models:
            yield Option(f"{at}{name}", name, field, written)


def _followed(model: type[BaseModel], by: DefaultBy, beside: Mapping[str, Any]) -> Any:
    """What ``by`` gives, with the options ``beside`` it as written; None for nothing."""
    value = beside.get(by.option, _constants(model).get(by.option))
    named = str(value).lower() if isinstance(value, bool) else str(value)
    return by.values.get(named)


@cache
def _constants(model: type[BaseModel]) -> Filled:
    """Every default of ``model`` that is a value, as it is written: not None, nor empty."""
    held = model.model_construct().model_dump(mode="json", warnings=False)
    return {name: value for name, value in held.items() if value not in (None, [], {}, "")}


def defaults(model: type[BaseModel], written: Mapping[str, Any]) -> Filled:
    """What an entry written as ``written`` is carried out with besides what it writes: the
    default of each option it leaves out, and, inside a mapping it writes that is a model, of
    each it leaves out there. An option with no value when it is left out is not among them."""
    found: Filled = {k: v for k, v in _constants(model).items() if k not in written}
    for name, field in model.model_fields.items():
        by = marked(field, DefaultBy)
        if name not in written:
            value = None if by is None else _followed(model, by, {**found, **written})
        else:
            held = inside(field, written[name]).items()
            left = {key: more for key, (of, one) in held if (more := defaults(of, one))}
            value = left if model_in(field)[1] else left.get(None)
        if value not in (None, {}):
            found[name] = value
    return found


def merged(defaults: Mapping[str, Any], written: Mapping[str, Any]) -> dict[str, Any]:
    """``written`` with each value of ``defaults`` it leaves out, mapping by mapping: an
    entry's options as it is carried out. What is written wins."""
    return {**defaults, **written} | {
        key: merged(held, written[key])
        for key, held in defaults.items()
        if isinstance(held, Mapping) and isinstance(written.get(key), Mapping)
    }


def left_to_runtime(
    model: type[BaseModel], written: Mapping[str, Any], subjects: Sequence[Mapping[str, Any]]
) -> dict[str, str]:
    """Each option ``written`` leaves out whose value is then its runtime's own
    (:class:`DefaultFrom`), with the runtime as ``written`` names it, or, for
    ``subject.<option>``, as ``subjects`` do, joined; empty when none is."""
    found: dict[str, str] = {}
    for option in walk(model, written):
        source = marked(option.field, DefaultFrom)
        if source is None or option.name in option.beside:
            continue
        runtimes: list[str] = []
        for key in source.options:
            of = subjects if key.startswith(SUBJECT_PREFIX) else [option.beside]
            key = key.removeprefix(SUBJECT_PREFIX)
            runtimes = runtimes or sorted({str(options[key]) for options in of if options.get(key)})
        found[option.path] = ", ".join(runtimes)
    return found


def left_out(model: type[BaseModel], written: Mapping[str, Any]) -> dict[str, str]:
    """Each option ``written`` leaves out that says what that means, with its meaning."""
    return {
        option.path: said.meaning
        for option in walk(model, written)
        if option.name not in option.beside and (said := marked(option.field, LeftOut)) is not None
    }


def required(model: type[BaseModel]) -> tuple[str, ...]:
    """The options of ``model`` an entry must write."""
    return tuple(
        name
        for name, field in model.model_fields.items()
        if field.is_required() and marked(field, DefaultBy) is None
    )


def _models(annotation: Any) -> set[type[BaseModel]]:
    """Every model in ``annotation``, at any depth of it."""
    annotation = getattr(annotation, "__value__", annotation)  # one given a name with ``type``
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return {annotation}
    return {model for part in get_args(annotation) for model in _models(part)}


def incoherent(model: type[BaseModel]) -> str:
    """Why ``model`` cannot be an adapter's config; empty when it can: it, or a model inside it,
    ignores an option it does not have, holds a model where ix does not look inside, or has
    metadata that names an option it does not have."""
    held = [model]
    for one in held:  # which grows by the models each holds
        if one.model_config.get("extra") != "forbid":
            return f"{one.__name__} is open: it would ignore a misspelt option (gnx.config.Config)"
        for name, field in one.model_fields.items():
            models = _models(field.annotation)
            if models - {model_in(field)[0]} or (
                models and any(marked(field, by) for by in (Prompt, Files, Within))
            ):
                return (
                    f"{one.__name__}.{name} holds {', '.join(m.__name__ for m in models)} where ix "
                    "does not look inside: write an option as a model, or as a mapping of names to "
                    "one, and put what ix needs to know on the options in it"
                )
            held += models - set(held)
            by, within = marked(field, DefaultBy), marked(field, Within)
            source = marked(field, DefaultFrom)
            named = [*(source.options if source else ()), by.option if by else ""]
            named.append(within.directory if within else "")
            beside = {key for key in named if key and not key.startswith(ELSEWHERE)}
            if name in beside or not beside <= set(one.model_fields):
                said = ", ".join(sorted(beside))
                return f"{one.__name__}.{name} names {said}, not options beside it"
    try:
        shapes(model)
    except Exception as error:  # pydantic's, of several classes
        return f"{model.__name__} has no JSON schema: {error}"
    return ""


# --- options, filled ---------------------------------------------------------------------


def fill_options(
    model: type[BaseModel],
    options: Mapping[str, Any],
    bound: Mapping[str, Any],
    *,
    ahead: bool = False,
) -> dict[str, Any]:
    """The ``options`` of a subject or a probe filled with ``bound``, as a trial has them. In
    prompt text, a doubled name is its text where ``bound`` fills it and is sent as written
    where nothing does (a template's ``{{user}}``); one the adapter fills again itself stays
    doubled, so that it is un-doubled once, by the adapter's filling. In any other option every
    doubled name is its text, filled there or not: ``{{HOME}}`` in a command is ``{HOME}``. A
    number that fills an option that takes text and no number is its text.

    ``ahead`` of the trial, every escape stays doubled and every ``{name}`` left in prompt text
    is doubled too: an adapter asked about the options (a preflight, a review) reads a
    placeholder that is left as one only a trial fills, and any other brace as text."""
    filled: dict[str, Any] = {}
    for key, value in options.items():
        field = model.model_fields.get(key)
        prompt = None if field is None else marked(field, Prompt)
        if field is not None and (models := inside(field, value)):
            each = {k: fill_options(of, one, bound, ahead=ahead) for k, (of, one) in models.items()}
            found = together(field, each)
        elif ahead:
            found = fill(value, bound, escaped=True)
            found = found if prompt is None else as_text(found)
        elif prompt is not None:
            found = fill(value, bound, later=prompt.fills)
        else:
            found = fill(value, bound, literal=True)
        if is_one(value) and json_types(shapes(model).get(key, {})) <= {"string", "null"}:
            found = _number_as_text(found)
        filled[key] = found
    return filled


# --- options, read as a config -----------------------------------------------------------


@dataclass(frozen=True)
class Read:
    """Options read as their adapter's config, or why they are not one."""

    #: The config; None when there is a problem. Where options wait, each holds the text that
    #: was written, whatever its type.
    config: Any
    #: The options that hold a placeholder only a trial fills, each by its path.
    waits: tuple[str, ...]
    problems: tuple[Problem, ...]
    #: The options as they were read: no notes, and each default that follows another.
    options: Mapping[str, Any]


def misfit(option: str, message: str, *, missing: bool = False) -> ValidationError:
    """What a rule about several options raises to refuse them at ``option``, one it wants
    written when it is ``missing``."""
    kind = "option_missing" if missing else "option_invalid"
    # A brace in a pydantic message is a field of its context.
    said = PydanticCustomError(kind, "{said}", {"said": message})
    return ValidationError.from_exception_data(
        "config", [InitErrorDetails(type=said, loc=(option,), input=None)]
    )


@cache
def _one_by_one(model: type[BaseModel], loose: frozenset[str]) -> type[BaseModel]:
    """``model``'s fields, each with the validators written for it, without its rules about
    several, and each of ``loose`` taking anything."""
    fields: dict[str, Any] = {
        name: (Any, ...) if name in loose else (field.annotation, field)
        for name, field in model.model_fields.items()
    }
    held = {}
    for name, one in model.__pydantic_decorators__.field_validators.items():
        of = [f for f in fields.keys() - loose if {f, "*"} & set(one.info.fields)]
        if of:
            held[name] = field_validator(*of, mode=one.info.mode)(one.func)
    return create_model(model.__name__, __base__=Config, __validators__=held, **fields)


#: What pydantic, and :func:`misfit`, say of an option that is to be written and is not.
_ABSENT = {"missing", "option_missing"}
#: What pydantic says of a value whatever text it holds, beside its errors that end in ``_type``.
_ANY_TEXT = {"literal_error", "enum", "none_required", "too_short", "too_long"}


def _waiting(model: type[BaseModel], keys: tuple[str, ...], item: ErrorDetails) -> bool:
    """Whether a value failed only as one that waits for its trial: it is a placeholder, or it
    holds one and what refused it is a validator that read the text."""
    kind, value = item["type"], item["input"]
    if kind in ("missing", "extra_forbidden"):
        return False
    read = kind not in _ANY_TEXT and not kind.endswith("_type")
    if len(keys) == 1 and not isinstance(value, str):  # a list, for an option that takes none
        read &= bool(json_types(shapes(model)[keys[0]]) & {"array", "object", "any"})
    return is_one(value) or (read and bool(placeholders(value)))


def read(
    model: type[BaseModel], options: Mapping[str, Any], path: str, label: str, *, whole: bool = True
) -> Read:
    """``options`` as a ``model``, the config of the adapter ``label`` (``probe http-load``)
    written at ``path``. ``whole`` when nothing more will be filled in, so a ``{name}`` left is
    text; otherwise one waits for its trial (see the module's docstring)."""
    given = {key: value for key, value in options.items() if not str(key).startswith(NOTE_PREFIX)}
    problems: list[Problem] = []
    within: dict[str, Any] = {}
    for name, field in model.model_fields.items():
        by = marked(field, DefaultBy)
        if name not in given and by and (value := _followed(model, by, given)) is not None:
            given[name] = value
        reads: dict[Any, Read] = {}
        for key, (of, one) in inside(field, given.get(name)).items():
            at, holder = f"{name}.{key}", f"{name} {key!r}"
            if key is None:
                at, holder = name, f"option {name!r}"
            reads[key] = read(of, one, f"{path}.{at}", holder, whole=whole)
            problems += reads[key].problems
        if reads:
            given[name] = together(field, {key: found.options for key, found in reads.items()})
            within[name] = together(field, {key: found.config for key, found in reads.items()})
    # Prompt text is text whatever is filled into it: it waits for nothing.
    waits = tuple(
        option.path
        for option in walk(model, given)
        if not whole and marked(option.field, Prompt) is None and placeholders(option.value)
    )
    loose = frozenset(within)
    config, failed = _tried(_one_by_one(model, loose), given)
    aside = {keys for keys, item in failed if not whole and _waiting(model, keys, item)}
    # A type that refused what holds one of them is another branch of a union.
    held = {keys[:n] for keys in aside for n in range(1, len(keys))}
    failed = [
        (keys, item)
        for keys, item in failed
        if keys not in aside and not (keys in held and item["type"].endswith("_type"))
    ]
    if aside and not failed:  # again, so that the rest is of its type
        loose |= {keys[0] for keys in aside}
        config, failed = _tried(_one_by_one(model, loose), given)
    if not (waits or failed or problems):
        config, failed = _tried(model, given)  # its rules about several
    problems += _problems(failed, model, path, label, whole=whole)
    if waits and not problems:
        known = {name: getattr(config, name) for name in model.model_fields}
        config = model.model_construct(**{**known, **within})
    return Read(None if problems else config, waits, tuple(problems), given)


def unfollowed(model: type[BaseModel], written: Mapping[str, Any], path: str) -> list[Problem]:
    """An option left out whose default follows one a cell fills: which default applies is
    known only per cell, and a design holds one default per entry, so it must be written."""
    return [
        problem(
            f"{path}.{option.path}",
            kind="option_missing",
            message=f"{option.name}'s default follows {by.option}, which a cell fills, so which "
            "default applies is known only per trial",
            fix=f"write {option.name!r}, or write {by.option!r} without a placeholder",
        )
        for option in walk(model, written)
        if option.name not in option.beside
        and (by := marked(option.field, DefaultBy)) is not None
        and placeholders(option.beside.get(by.option))
    ]


# --- pydantic's errors, as problems at the options ---------------------------------------

_QUOTED = re.compile(r"'([^']*)'")

type _Failed = tuple[tuple[str, ...], ErrorDetails]


def _tried(model: type[BaseModel], given: Mapping[str, Any]) -> tuple[Any, list[_Failed]]:
    """``given`` as a ``model``, or each failure with the keys to it: its place without the names
    pydantic gives the branches of a union, which are no key of what was written."""
    try:
        return model.model_validate_json(to_json(given), strict=True), []
    except ValidationError as error:
        items = error.errors()
    failed: list[_Failed] = []
    for item in items:
        keys: list[str] = []
        held: Any = given
        for at, part in enumerate(item["loc"], start=1):
            try:
                held = held[part]
            except (KeyError, IndexError, TypeError):
                # The last of a key that was to be written, and was not, is still one.
                if item["type"] not in _ABSENT or at < len(item["loc"]):
                    continue
            keys.append(str(part))
        failed.append((tuple(keys), item))
    return None, failed


def _problems(
    failed: list[_Failed], model: type[BaseModel], path: str, label: str, *, whole: bool
) -> list[Problem]:
    found: dict[tuple[str, str], Problem] = {}
    wrong = {keys[0] for keys, _ in failed if keys}
    for keys, item in failed:
        at, key, got = ".".join((path, *keys)), ".".join(keys), item["input"]
        field, absent = model.model_fields.get(key), item["type"] in _ABSENT
        message = str(item["msg"]).removeprefix("Value error, ")
        kind, allowed = "option_invalid", tuple[str, ...]()
        if item["type"] == "extra_forbidden":
            kind, got = "option_unknown", key
            allowed = tuple(model.model_fields) if len(keys) == 1 else ()
            said = f"takes no option {key!r}"
            said += f"; it takes {', '.join(allowed) or 'none'}" if len(keys) == 1 else ""
            fix = f"remove {key!r} or correct its spelling"
            fix += f" (options: {', '.join(allowed)})" if allowed else ""
            fix += f"; prefix a note with {NOTE_PREFIX!r}"
        elif absent:
            by = marked(field, DefaultBy) if field is not None else None
            if by is not None and by.option in wrong:
                continue  # a default that follows an option that is wrong is that option's problem
            choices = marked(field, Choices) if field is not None else None
            kind, got = "option_missing", None
            said = f"requires option {key!r}"
            said += f": {field.description}" if field is not None and field.description else ""
            said += "" if item["type"] == "missing" else f" ({message})"
            fix = f"add {key!r} to {label}"
            if choices is not None:
                each = (f"{value} ({means})" for value, means in choices.meanings.items())
                fix += f"; choose one of {', '.join(each)}"
        else:
            fix = f"give {key or 'the options'} a value that fits: {message}"
            if item["type"] == "literal_error":
                allowed = tuple(_QUOTED.findall(str(item["ctx"]["expected"])))
                fix = f"{key}: one of {', '.join(allowed)}"
            if not whole and isinstance(got, str) and (held := placeholders(got)):
                message = "it holds a placeholder inside longer text, and takes no text"
                fix = f"write the placeholder alone, as in {key}: '{{{held[0]}}}'"
            said = (f"option {key!r}" if key else "its options") + f": {message}"
            got = got if isinstance(got, str | int | float | bool) else None
        found.setdefault(
            (at, kind),
            problem(at, kind=kind, message=f"{label} {said}", fix=fix, allowed=allowed, got=got),
        )
    return list(found.values())
