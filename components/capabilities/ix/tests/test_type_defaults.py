"""An option's default is its config's (review D1, ruling Q1).

The adapter's pydantic model holds it, and nothing else does: the design resolves it for each
entry that leaves the option out, the plan shows it with the type it came from, a registration
freezes it, so a default that moves later is a deviation and never a silent change of what a
registered run does, and the adapter is built with it. A value an option takes from its runtime
is one ix cannot know, and the plan says whose it is.
"""

from __future__ import annotations

import copy
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from ix_fakes import FakeLoad, experiment, fake_registry, moved, shipped_types

import ix
from ix.adapters._out.matrix_agents import ROUND
from ix.application.experiments import Vocabulary, examine, find_deviations, register
from ix.composition import Root
from ix.domain.config import defaults, left_out, left_to_runtime, model_in, read
from ix.domain.placeholders import placeholders
from ix.domain.run import Target

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator

    from pydantic import BaseModel

    from ix.domain.types import Types

PACKAGE = Path(ix.__file__).resolve().parents[2]

Write = Any  # the write_experiment fixture


def _design(data: dict[str, Any], vocabulary: Vocabulary) -> ix.Design:
    examined = examine(data, vocabulary)
    assert examined.design is not None, examined.problems
    return examined.design


def _sourced(design: ix.Design) -> dict[str, tuple[Any, str, str]]:
    return {value.path: (value.value, value.origin, value.note) for value in design.provenance}


def _models(model: type[BaseModel]) -> Iterator[type[BaseModel]]:
    """``model``, and every model a mapping among its options is read as."""
    yield model
    for field in model.model_fields.values():
        inner, _ = model_in(field)
        if inner is not None:
            yield from _models(inner)


@pytest.mark.parametrize("name", sorted(shipped_types().types))
def test_every_default_is_one_its_option_takes(name: str) -> None:
    """pydantic does not check a default. The plan shows each as an author would write it, so
    each reads back as the adapter would be given it; and one holds no placeholder but those its
    adapter fills itself (a loop's ``{response}``)."""
    for model in _models(shipped_types().types[name].config):
        given = defaults(model, {})
        assert set(placeholders(given)) <= set(ROUND), (name, given)
        problems = read(model, given, "entry", name).problems
        wrong = [p for p in problems if p.kind != "option_missing"]
        assert wrong == [], (name, wrong)


def test_what_an_entry_leaves_out_is_what_it_is_given(builtin_types: Types) -> None:
    load = builtin_types.types["ix.v1.probe.http-load"].config
    assert defaults(load, {"timeout": "5s"}) == {"warmup": "0s", "method": "GET"}
    session = builtin_types.types["ix.v1.subject.agent-session"].config
    assert left_to_runtime(session, {"runtime": "claude-sdk"}, []) == {
        "model": "claude-sdk",
        "max_turns": "claude-sdk",
    }
    assert left_to_runtime(session, {"runtime": "mock", "max_turns": 3}, []) == {"model": "mock"}


class TestTheDesign:
    def test_an_option_left_out_is_its_types_default_and_says_so(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        design = _design(compare_data, vocabulary)
        assert design.defaults["probes.download"] == {
            "warmup": "0s",
            "timeout": "60s",
            "method": "GET",
            "concurrency": 100,  # load_model: open
        }
        assert design.defaults["subjects.buffered"] == {"cwd": ".", "startup_timeout": "30s"}
        assert "sensors.timing" not in design.defaults  # it takes no option
        sourced = _sourced(design)
        assert sourced["probes.download.timeout"] == ("60s", "type", "ix.v1.probe.http-load")
        assert sourced["subjects.streaming.startup_timeout"] == (
            "30s",
            "type",
            "ix.v1.subject.process",
        )

    def test_an_option_written_is_not_its_types(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        compare_data["probes"][0]["timeout"] = "5s"
        design = _design(compare_data, vocabulary)
        assert "timeout" not in design.defaults["probes.download"]
        assert "probes.download.timeout" not in _sourced(design)
        assert design.options("probes.download", {"timeout": "5s"})["timeout"] == "5s"

    def test_a_value_left_to_the_runtime_is_said_to_be_the_runtimes(
        self, evaluate_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        design = _design(evaluate_data, vocabulary)
        value, origin, note = _sourced(design)["subjects.catalog.model"]
        assert (value, origin) == (None, "runtime") and "mock decides" in note
        assert "subjects.catalog.max_turns" not in _sourced(design)  # written: 1
        assert design.defaults["subjects.catalog"] == {"setup_timeout": "300s"}

    def test_the_example_plan_lists_every_default_its_types_have(self) -> None:
        """The second falsifier: ``ix plan --json`` on examples/harness-integrity leaves
        out no option its types default, and names each value left to the runtime. Its
        probes are files of type ``prompt`` that write no ``timeout``."""
        folder = PACKAGE / "examples" / "harness-integrity"
        plan, design, written = ix.plan(folder), ix.resolve(folder), ix.load(folder)
        found = ix.types().types
        entries = [
            (f"subjects.{name}", found[f"ix.v1.subject.{subject.type}"], subject.options)
            for name, subject in written.subjects.items()
        ]
        entries += [(f"sensors.{s.label}", found[s.type], s.options) for s in design.sensors]
        entries += [
            (f"probes.{probe}", found["ix.v1.probe.prompt"], {}) for probe in plan.probes.ids
        ]
        expected: dict[str, str] = {}
        subjects = [subject.options for subject in written.subjects.values()]
        for key, one, options in entries:
            runtimes = left_to_runtime(one.config, options, subjects)
            expected |= {f"{key}.{name}": "type" for name in defaults(one.config, options)}
            expected |= {f"{key}.{name}": "runtime" for name in runtimes}
            expected |= {f"{key}.{name}": "type" for name in left_out(one.config, options)}
        sourced = {value.path: value.origin for value in plan.provenance}
        assert "probes.correct-solution.timeout" in expected
        assert "subjects.canned.max_turns" in expected
        assert "subjects.canned.tools" in expected  # left out: every tool the runtime offers
        assert {path: sourced.get(path) for path in expected} == expected


class TestRegistration:
    def test_a_default_that_moves_after_registration_is_a_deviation(
        self, compare_data: dict[str, Any], vocabulary: Vocabulary
    ) -> None:
        registered = register(
            examine(compare_data, vocabulary), vocabulary, None, location="r", now="", version=""
        ).registration
        assert registered.design["defaults"]["probes.download"]["timeout"] == "60s"
        later = Vocabulary(
            genres=vocabulary.genres,
            types=moved(vocabulary.types, "ix.v1.probe.http-load", timeout=90.0),
        )
        found = find_deviations(examine(copy.deepcopy(compare_data), later), later, registered)
        by_field = {deviation.field: deviation for deviation in found.deviations}
        moved_default = by_field["design.defaults.probes.download.timeout"]
        assert (moved_default.registered, moved_default.current) == ("60s", "90s")
        assert "plan_digest" in by_field


class _Recording(FakeLoad):
    """The fake load probe, keeping each config it was built with."""

    given: list[Any] = []

    def __init__(self, config: Any) -> None:
        super().__init__(config)
        _Recording.given.append(config)


class _Reaching:
    """A subject that keeps each config it was built with, and starts nothing."""

    given: list[Any] = []

    def __init__(self, config: Any) -> None:
        _Reaching.given.append(config)

    @asynccontextmanager
    async def reach(self, name: str, *, base: str) -> AsyncIterator[Target]:
        yield Target(subject=name, facets={"url": "http://fake", "env": {}})


def test_the_adapter_is_built_with_each_default_and_what_is_written(
    write_experiment: Write,
) -> None:
    root = Root(registry=fake_registry(probe=_Recording, subject=_Reaching))
    _Recording.given.clear()
    _Reaching.given.clear()
    report = root.run(write_experiment(experiment()), exploratory=True)
    assert report.status == "completed", report.errors
    probe, subject = _Recording.given[-1], _Reaching.given[-1]
    assert (probe.timeout, probe.method, probe.warmup) == (60.0, "GET", 0.0)
    assert probe.duration == 1.0  # as written: 1s
    assert (subject.cwd, subject.startup_timeout) == (".", 30.0)
