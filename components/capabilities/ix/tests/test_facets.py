"""A facet is a closed, versioned record: what a probe leaves is held to it where the run
receives it, so a probe and a sensor that never met agree on more than a name."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from ix.adapters._out.mutation.suite import Outcome
from ix.extension import FACETS, Facet, Response, Usage

EVERY: list[type[Facet]] = [*FACETS.values(), Outcome]


@pytest.mark.parametrize("facet", EVERY, ids=lambda facet: facet.facet)
def test_every_facet_is_closed_and_names_its_schema(facet: type[Facet]) -> None:
    assert facet.model_config["extra"] == "forbid"
    schema = facet.model_fields["schema_"].default
    assert schema.startswith("ix.v1.")
    assert len({one.model_fields["schema_"].default for one in EVERY}) == len(EVERY)


def test_a_renamed_key_is_refused_not_read_as_missing() -> None:
    with pytest.raises(ValidationError, match="tool_call"):
        Response.model_validate({"text": "done", "tool_call": []})


def test_what_a_runtime_did_not_report_is_none() -> None:
    assert Usage().model_dump(exclude_defaults=True) == {}
    assert Usage().tokens_total is None and Usage().turns is None
