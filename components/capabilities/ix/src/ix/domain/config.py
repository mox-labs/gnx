"""Configs: an adapter's options are its own pydantic model, handed to it built and validated.

The model is closed (:class:`gnx.config.Config`): an option it does not declare is refused by
its name. A field's type, default and ``description`` say what the option is, and what ix needs
to know of it beyond those is metadata in its ``Annotated``: :class:`Prompt`, :class:`Files`,
:class:`Within`, :class:`DefaultBy`, :class:`DefaultFrom`, :class:`LeftOut` and
:class:`Choices`. A default is the model's, never a constant of the adapter's code, so the
design resolves it, the plan shows it and a registration freezes it.

**A rule about one option is in its type; a rule about several is a**
``model_validator(mode="after")`` **of the model**, which places what it refuses at an option by
raising :func:`misfit`.

**How options are read** (:func:`read`). pydantic runs no rule about several options once one of
them has failed, so a failure that is only a placeholder waiting for its trial would hide every
such rule behind it. So:

* options with no placeholder left are read whole;
* options that still hold one only a trial fills are read option by option: a name the model
  does not have, one it needs, and each value without a placeholder against its own type. The
  rules about several wait for the trial, and :attr:`Read.waits` says for which options;
* a placeholder inside longer text, in an option that takes no text, is refused: whatever fills
  it, the value is text.

Values are held to their types strictly, as JSON data: ``"8"`` is not an integer, nor is
``true``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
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
)
from pydantic_core import InitErrorDetails, PydanticCustomError, to_json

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
    directory: digested as what was tested."""


@dataclass(frozen=True)
class Within(_Marker):
    """The value is a program, or a command (a program and its arguments), relative to the
    directory the option ``directory`` names, itself relative to the experiment's; to the
    experiment's, when it names none. Each file a command names is digested."""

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
    """The JSON types a value of ``shape`` may have; ``any`` for one that says none, and
    ``choice`` for a closed set of texts, which takes no other text."""
    if "anyOf" in shape:
        return {name for part in shape["anyOf"] for name in json_types(part)}
    if "enum" in shape or "const" in shape:
        return {"choice"}
    named = shape.get("type", "any")
    return {named} if isinstance(named, str) else set(named)


def model_in(field: FieldInfo) -> tuple[type[BaseModel] | None, bool]:
    """The model the mapping in ``field`` is read as, if any, and whether the mapping's keys are
    the author's, each value one of it (``services: dict[str, Service]``)."""
    annotation = field.annotation
    keyed = get_origin(annotation) is dict
    for part in (annotation, *get_args(annotation)):
        if isinstance(part, type) and issubclass(part, BaseModel):
            return part, keyed
    return None, False


def _inside(
    field: FieldInfo, value: Any, each: Callable[[type[BaseModel], Mapping[str, Any]], Any]
) -> Any:
    """``value`` with ``each`` applied to every mapping in it that ``field`` reads as a model."""
    model, keyed = model_in(field)
    if model is None or not isinstance(value, Mapping):
        return value
    if not keyed:
        return each(model, value)
    return {k: each(model, v) if isinstance(v, Mapping) else v for k, v in value.items()}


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
        elif model_in(field)[0] is not None and isinstance(written[name], Mapping):
            value = _inside(field, written[name], defaults)
            if model_in(field)[1]:
                value = {key: inner for key, inner in value.items() if inner}
        else:
            continue
        if value not in (None, {}):
            found[name] = value
    return found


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


def left_to_runtime(
    model: type[BaseModel], written: Mapping[str, Any], subjects: Sequence[Mapping[str, Any]]
) -> dict[str, str]:
    """Each option ``written`` leaves out whose value is then its runtime's own
    (:class:`DefaultFrom`), with the runtime as ``written`` names it, or, for
    ``subject.<option>``, as ``subjects`` do, joined; empty when none is."""
    found: dict[str, str] = {}
    for name, field in model.model_fields.items():
        source = marked(field, DefaultFrom)
        if source is None or name in written:
            continue
        runtimes: list[str] = []
        for key in source.options:
            of = subjects if key.startswith(SUBJECT_PREFIX) else [written]
            key = key.removeprefix(SUBJECT_PREFIX)
            runtimes = runtimes or sorted({str(options[key]) for options in of if options.get(key)})
        found[name] = ", ".join(runtimes)
    return found


def left_out(model: type[BaseModel], written: Mapping[str, Any]) -> dict[str, str]:
    """Each option ``written`` leaves out that says what that means, with its meaning."""
    return {
        name: said.meaning
        for name, field in model.model_fields.items()
        if name not in written and (said := marked(field, LeftOut)) is not None
    }


def required(model: type[BaseModel]) -> tuple[str, ...]:
    """The options of ``model`` an entry must write."""
    return tuple(
        name
        for name, field in model.model_fields.items()
        if field.is_required() and marked(field, DefaultBy) is None
    )


def incoherent(model: type[BaseModel]) -> str:
    """Why ``model`` cannot be an adapter's config; empty when it can: it ignores an option it
    does not have, or a field's metadata names an option it does not have."""
    if model.model_config.get("extra") != "forbid":
        return f"{model.__name__} is open: it would ignore a misspelt option (gnx.config.Config)"
    for name, field in model.model_fields.items():
        by, within = marked(field, DefaultBy), marked(field, Within)
        source = marked(field, DefaultFrom)
        named = {by.option} if by is not None else set()
        named |= {within.directory} - {""} if within is not None else set()
        named |= set(source.options) if source is not None else set()
        beside = {key for key in named if not key.startswith(SUBJECT_PREFIX)}
        if name in beside or not beside <= set(model.model_fields):
            return (
                f"{model.__name__}.{name} names {', '.join(sorted(beside))}, not options beside it"
            )
    try:
        shapes(model)
    except Exception as error:  # pydantic's, of several classes
        return f"{model.__name__} has no JSON schema: {error}"
    return ""


# --- options, filled and placed ----------------------------------------------------------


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
        if ahead:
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


def placed(model: type[BaseModel], options: Mapping[str, Any], base: str) -> dict[str, Any]:
    """``options`` with each path :class:`Files` marks, and each directory another option is
    :class:`Within`, resolved against the directory ``base``; an absolute one stands."""
    joined = dict(options)
    within = {found.directory for f in model.model_fields.values() if (found := marked(f, Within))}
    for name, field in model.model_fields.items():
        value = joined.get(name)
        located = name in within or marked(field, Files) is not None
        if located and isinstance(value, str) and not value.startswith("/"):
            joined[name] = f"{base.rstrip('/')}/{value}"
    return joined


# --- options, read as a config -----------------------------------------------------------


@dataclass(frozen=True)
class Read:
    """Options read as their adapter's config, or why they are not one."""

    #: The config; None when there is a problem. Where options wait, each holds the text that
    #: was written, whatever its type.
    config: Any = None
    #: The options that hold a placeholder only a trial fills.
    waits: tuple[str, ...] = ()
    problems: tuple[Problem, ...] = ()


def misfit(option: str, message: str, *, missing: bool = False) -> ValidationError:
    """What a rule about several options raises to refuse them at ``option``, one it wants
    written when it is ``missing``."""
    kind = "option_missing" if missing else "option_invalid"
    # A brace in a pydantic message is a field of its context.
    said = PydanticCustomError(kind, "{said}", {"said": message})
    return ValidationError.from_exception_data(
        "config", [InitErrorDetails(type=said, loc=(option,), input=None)]
    )


def _completed(model: type[BaseModel], options: Mapping[str, Any]) -> dict[str, Any]:
    """``options`` without the notes beside them, and with each default that follows another
    option; in every mapping that is a model."""
    found = {key: value for key, value in options.items() if not str(key).startswith(NOTE_PREFIX)}
    for name, field in model.model_fields.items():
        by = marked(field, DefaultBy)
        if name in found:
            found[name] = _inside(field, found[name], _completed)
        elif by is not None and (value := _followed(model, by, found)) is not None:
            found[name] = value
    return found


@cache
def _one_by_one(model: type[BaseModel], waiting: frozenset[str]) -> type[BaseModel]:
    """``model``'s fields without its rules about several, each of ``waiting`` taking anything."""
    fields: dict[str, Any] = {
        name: (Any, ...) if name in waiting else (field.rebuild_annotation(), field)
        for name, field in model.model_fields.items()
    }
    return create_model(model.__name__, __base__=Config, **fields)


def read(
    model: type[BaseModel], options: Mapping[str, Any], path: str, label: str, *, whole: bool = True
) -> Read:
    """``options`` as a ``model``, the config of the adapter ``label`` (``probe http-load``)
    written at ``path``. ``whole`` when nothing more will be filled in, so a ``{name}`` left is
    text; otherwise one waits for its trial (see the module's docstring)."""
    given = _completed(model, options)
    # Prompt text is text whatever is filled into it: it waits for nothing.
    waits = tuple(
        name
        for name, field in model.model_fields.items()
        if not whole and marked(field, Prompt) is None and placeholders(given.get(name))
    )
    problems = [
        problem(
            f"{path}.{name}",
            kind="option_invalid",
            message=f"{name} holds a placeholder inside longer text, and takes no text",
            fix=f"write the placeholder alone, as in {name}: '{{{placeholders(given[name])[0]}}}'",
            got=given[name],
        )
        for name in waits
        if isinstance(given[name], str)
        and not is_one(given[name])
        and not json_types(shapes(model)[name]) & {"string", "any"}
    ]
    chosen = _one_by_one(model, frozenset(waits)) if waits else model
    try:
        config: Any = chosen.model_validate_json(to_json(given), strict=True)
    except ValidationError as error:
        problems += _problems(error, model, given, path, label)
    if problems:
        return Read(waits=waits, problems=tuple(problems))
    if waits:
        config = model.model_construct(**{n: getattr(config, n) for n in model.model_fields})
    return Read(config=config, waits=waits)


def unfollowed(model: type[BaseModel], written: Mapping[str, Any], path: str) -> list[Problem]:
    """An option left out whose default follows one a cell fills: which default applies is
    known only per cell, and a design holds one default per entry, so it must be written."""
    found: list[Problem] = []
    for name, field in model.model_fields.items():
        by = marked(field, DefaultBy)
        if name in written:
            inner, keyed = model_in(field)
            if inner is not None and isinstance(written[name], Mapping):
                held = written[name].items() if keyed else [("", written[name])]
                for key, value in held:
                    at = f"{path}.{name}" + (f".{key}" if key else "")
                    found += unfollowed(inner, value, at) if isinstance(value, Mapping) else []
        elif by is not None and placeholders(written.get(by.option)):
            found.append(
                problem(
                    f"{path}.{name}",
                    kind="option_missing",
                    message=f"{name}'s default follows {by.option}, which a cell fills, so which "
                    "default applies is known only per trial",
                    fix=f"write {name!r}, or write {by.option!r} without a placeholder",
                )
            )
    return found


# --- pydantic's errors, as problems at the options ---------------------------------------

_QUOTED = re.compile(r"'([^']*)'")


def _keys(loc: tuple[Any, ...], given: Any, *, absent: bool) -> list[str]:
    """``loc`` without the names pydantic gives the branches of a union, which are no key of
    what was written. ``absent``: its last is a key that was to be written and was not."""
    keys: list[str] = []
    held = given
    for at, part in enumerate(loc, start=1):
        try:
            held = held[part]
        except (KeyError, IndexError, TypeError):
            if not (absent and at == len(loc)):
                continue
        keys.append(str(part))
    return keys


def _owner(model: type[BaseModel], keys: list[str], label: str) -> tuple[type[BaseModel], str]:
    """The model the last of ``keys`` is an option of, and what holds it, in words."""
    owner, skip = model, False
    for at, key in enumerate(keys[:-1]):
        if skip:
            skip, label = False, f"{keys[at - 1]} {key!r}"
            continue
        field = owner.model_fields.get(key)
        inner, skip = model_in(field) if field is not None else (None, False)
        if inner is None:
            break
        owner, label = inner, f"option {key!r}"
    return owner, label


def _problems(
    error: ValidationError, model: type[BaseModel], given: Mapping[str, Any], path: str, label: str
) -> list[Problem]:
    found: dict[tuple[str, str], Problem] = {}
    following: dict[tuple[str, str], str] = {}
    for item in error.errors():
        absent = item["type"] in ("missing", "option_missing")
        keys = _keys(tuple(item["loc"]), given, absent=absent)
        at, key = ".".join((path, *keys)), keys[-1] if keys else ""
        owner, holder = _owner(model, keys, label)
        field = owner.model_fields.get(key)
        message = str(item["msg"]).removeprefix("Value error, ")
        if item["type"] == "extra_forbidden":
            known = tuple(owner.model_fields)
            made = problem(
                at,
                kind="option_unknown",
                message=f"{holder} takes no option {key!r}; it takes {', '.join(known) or 'none'}",
                fix=f"remove {key!r} or correct its spelling"
                + (f" (options: {', '.join(known)})" if known else "")
                + f"; prefix a note with {NOTE_PREFIX!r}",
                allowed=known,
                got=key,
            )
        elif absent:
            described = field.description if field is not None else None
            choices = marked(field, Choices) if field is not None else None
            made = problem(
                at,
                kind="option_missing",
                message=f"{holder} requires option {key!r}"
                + (f": {described}" if described else "")
                + ("" if item["type"] == "missing" else f" ({message})"),
                fix=f"add {key!r} "
                + ("beside its type" if len(keys) == 1 else f"in {'.'.join(keys[:-1])}")
                + (
                    "; choose one of "
                    + ", ".join(f"{value} ({means})" for value, means in choices.meanings.items())
                    if choices is not None
                    else ""
                ),
            )
        else:
            got = item.get("input")
            closed = item["type"] == "literal_error"
            allowed = (
                _QUOTED.findall(str((item.get("ctx") or {}).get("expected"))) if closed else []
            )
            made = problem(
                at,
                kind="option_invalid",
                message=holder + (f" option {key!r}" if key else "") + f": {message}",
                fix=f"{key}: one of {', '.join(allowed)}"
                if closed
                else f"give {key or 'the options'} a value that fits: {message}",
                allowed=allowed,
                got=got if isinstance(got, str | int | float | bool) else None,
            )
        found.setdefault((at, made.kind), made)
        by = marked(field, DefaultBy) if absent and field is not None else None
        if by is not None:
            following[at, made.kind] = ".".join((path, *keys[:-1], by.option))
    # A default that follows an option that is wrong itself is that option's problem.
    wrong = {at for at, _ in found}
    return [one for where, one in found.items() if following.get(where) not in wrong]
