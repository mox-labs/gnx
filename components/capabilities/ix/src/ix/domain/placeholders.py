"""Placeholders: a ``{name}`` in an option, filled for each trial with a factor's level, an
option of the subject, a facet or a service's binding."""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from typing import Any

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


def is_one(value: Any) -> bool:
    """Whether ``value`` is one placeholder and nothing else."""
    return isinstance(value, str) and _WHOLE.fullmatch(value) is not None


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


def as_text(value: Any) -> Any:
    """``value`` with each ``{name}`` in it doubled, the text it is to an adapter."""
    return fill(value, {name: f"{{{{{name}}}}}" for name in placeholders(value)}, escaped=True)
