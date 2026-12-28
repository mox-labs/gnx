"""A campaign: one search for an input that breaks a property, as the facet ``campaign``.

A tool searches from its own seed for a set effort, and what one search found is one record,
whatever the tool. It is a published contract: any probe that offers ``campaign`` returns this
shape, the run holds it to it, and a sensor, a genre and an analysis read it without knowing the
tool.

**A counterexample counts once it fails every time.** The tool found it, and it failed again each
time it was run again in a process of its own (``repeated``). One that did not is kept, so a
person can look at it, and decides nothing: ``property_held`` is then None.

**A campaign that tried no input held nothing**, so a record that says the property held must
have tried at least one, and its tool must have found no failure.
"""

from __future__ import annotations

from typing import ClassVar, Literal, Self

from pydantic import Field, model_validator

from ix.domain.facets import Facet
from ix.domain.schema import Record


class Counterexample(Record):
    """One input that broke the property, and how to see it break again."""

    #: What makes two counterexamples the same failure: the exception and where it was raised,
    #: the check and the operation it failed on, a crash's stack or its hash.
    key: str = Field(min_length=1)
    #: The input, as text.
    input: str
    #: What failed, in the tool's words.
    failure: str
    #: The command that repeats it.
    repeat: str
    #: Whether it failed again every time it was run again, each in a process of its own.
    repeated: bool
    #: The file that holds the input, for one that is bytes.
    artifact: str = ""


class Campaign(Facet):
    """What one campaign found: the facet ``campaign``."""

    facet: ClassVar[str] = "campaign"
    schema_: Literal["ix.v1.campaign"] = Field(default="ix.v1.campaign", alias="schema")
    #: The tool that searched, and its version where it says.
    tool: str
    version: str = ""
    #: The seed the search started from.
    seed: int
    #: How many inputs were tried, as the tool counts them, so it does not compare across
    #: tools; None when the tool did not say.
    inputs_tried: int | None = Field(ge=0)
    #: True when no input broke the property, False when one did and failed again, None when
    #: none that did failed again.
    property_held: bool | None
    #: How many different failures the tool found, as it tells them apart.
    distinct_failures: int = Field(ge=0)
    counterexamples: tuple[Counterexample, ...] = ()
    #: What the tool warned of that weakens the campaign (every request was refused).
    notes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _coherent(self) -> Self:
        repeated = any(found.repeated for found in self.counterexamples)
        says = True if not self.counterexamples else False if repeated else None
        if self.property_held is not says:
            raise ValueError(
                f"property_held is {self.property_held} where its counterexamples say {says}"
            )
        if self.property_held and not self.inputs_tried:
            raise ValueError("a campaign that tried no input did not show the property held")
        if self.property_held and self.distinct_failures:
            raise ValueError(
                f"property_held is True with distinct_failures {self.distinct_failures}"
            )
        if self.distinct_failures < bool(self.counterexamples):
            raise ValueError("a campaign with a counterexample has at least one distinct failure")
        return self

    @property
    def smallest(self) -> Counterexample | None:
        """The shortest input that failed again; None when none did."""
        repeated = [found for found in self.counterexamples if found.repeated]
        return min(repeated, key=lambda found: len(found.input), default=None)
