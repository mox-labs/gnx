"""An adapter's options are its pydantic model, and until its kind is declared by that model
alone, the kind's YAML says the same: the same options, the same required ones, the same
defaults (record 2026-12-24, §4). A default that differed would show one value in the plan and
be carried out with another.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError

from ix.adapters._out.fuzz.campaigns import CodeConfig
from ix.adapters._out.fuzz.hypothesis_tests import PropertyConfig
from ix.adapters._out.fuzz.libfuzzer import FuzzTargetConfig
from ix.adapters._out.fuzz.schemathesis_api import ApiFuzzConfig
from ix.adapters._out.inspect_samples import (
    InspectConfig,
    InspectSampleConfig,
    InspectScoreConfig,
)
from ix.domain.kind import seconds

if TYPE_CHECKING:
    from ix.adapters._out.options import Options
    from ix.domain.kind import Kinds

TYPED: dict[tuple[str, str], type[Options]] = {
    ("subject", "code"): CodeConfig,
    ("subject", "inspect"): InspectConfig,
    ("probe", "property"): PropertyConfig,
    ("probe", "api-fuzz"): ApiFuzzConfig,
    ("probe", "fuzz-target"): FuzzTargetConfig,
    ("probe", "inspect-sample"): InspectSampleConfig,
    ("sensor", "inspect-score"): InspectScoreConfig,
}


@pytest.mark.parametrize("of", TYPED, ids=lambda of: ".".join(of))
def test_a_kinds_declaration_and_its_adapters_model_say_the_same(
    builtin_kinds: Kinds, of: tuple[str, str]
) -> None:
    declared, model = builtin_kinds.get(*of), TYPED[of]
    assert declared is not None
    assert set(declared.options) == set(model.model_fields)
    for name, option in declared.options.items():
        field = model.model_fields[name]
        assert option.required == field.is_required(), name
        if option.default is not None:
            given: Any = option.default
            assert field.default == (seconds(given) if option.type == "duration" else given), name
        elif not option.required:  # left out, it is empty or None, and the YAML says what that is
            assert not field.get_default(call_default_factory=True), name


def test_an_adapters_options_are_closed_and_a_note_beside_them_is_not_one() -> None:
    noted = {"files": ["a.py"], "x-why": "the module under test"}
    assert CodeConfig.model_validate(noted).files == ("a.py",)
    with pytest.raises(ValidationError, match="fils"):
        CodeConfig.model_validate({"files": ["a.py"], "fils": ["b.py"]})
    with pytest.raises(ValidationError, match="not a duration"):
        PropertyConfig.model_validate({"test": "a.py::b", "timeout": "a while"})
