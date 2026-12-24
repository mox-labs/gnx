"""An adapter's options as a closed pydantic model: what the adapter reads, with its defaults.

A kind's YAML declares the same options for ``validate``, the plan and a registration, and
``tests/test_typed_options.py`` holds the two to each other. An adapter builds its model from
the options it is given in one line, where they arrive.
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, model_validator

from ix.domain.kind import NOTE_PREFIX, seconds


def _seconds(value: Any) -> float:
    found = seconds(value)
    if found is None or found <= 0:
        raise ValueError(f"{value!r} is not a duration, such as 30s or 10m")
    return found


#: A duration option, in seconds: ``30s``, ``10m`` or a bare number of seconds.
type Duration = Annotated[float, BeforeValidator(_seconds)]


class Options(BaseModel):
    """The options of one adapter: frozen, and an option it does not declare is refused."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _without_notes(cls, options: Any) -> Any:
        """A key that is a note (``x-why``) sits beside the options and is none of them."""
        if not isinstance(options, dict):
            return options
        return {k: v for k, v in options.items() if not str(k).startswith(NOTE_PREFIX)}
