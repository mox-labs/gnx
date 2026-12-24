"""An adapter's options are its own closed pydantic model, and what ix needs of an option beyond
its type is metadata on the field.

The requirements pinned here: what is written is read into the model whole when nothing in it
waits for a trial, and option by option when something does, so that a placeholder never hides
a mistake beside it; every problem is at the option it is about; a default is the model's, seen
before the run; and every brace keeps its meaning.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Annotated, Any, Literal

import pytest
from gnx.config import Config
from pydantic import (
    BaseModel,
    Field,
    TypeAdapter,
    ValidationError,
    create_model,
    field_validator,
    model_validator,
)

from ix.domain.config import (
    Arrivals,
    Choices,
    Command,
    DefaultBy,
    DefaultFrom,
    Duration,
    Files,
    LeftOut,
    Prompt,
    Rate,
    Read,
    Seconds,
    Text,
    Within,
    defaults,
    fill_options,
    incoherent,
    left_out,
    left_to_runtime,
    merged,
    misfit,
    read,
    unfollowed,
)
from ix.domain.placeholders import as_text, fill, placeholders
from ix.domain.provenance import placed

if TYPE_CHECKING:
    from collections.abc import Mapping


class LoadConfig(Config):
    """A probe's options, with a rule about two of them and a default that follows another."""

    target: str
    model: Literal["open", "closed"]
    rate: Rate | None = Field(default=None, description="arrivals")
    clients: Annotated[int, DefaultBy("model", {"closed": 1, "open": 100})]
    length: Duration = 60.0
    warmup: Seconds = 0.0
    headers: dict[str, Any] = {}

    @model_validator(mode="after")
    def _open_has_a_rate(self) -> LoadConfig:
        if self.model == "open" and self.rate is None:
            raise misfit("rate", "an open model holds a rate", missing=True)
        return self


class LoopConfig(Config):
    strategy: Literal["review", "tests"]
    rounds: int = Field(default=3, ge=1)
    prompt: Annotated[
        str,
        DefaultBy("strategy", {"review": "{response}?", "tests": "{failed}"}),
        Prompt(("response", "failed")),
    ]


class AgentConfig(Config):
    """A subject's options, with one of each other kind of metadata."""

    runtime: Annotated[str, Choices({"real": "calls a model", "mock": "calls none"})]
    turns: Annotated[int | None, DefaultFrom(("runtime",))] = None
    tools: Annotated[tuple[str, ...] | None, LeftOut("every tool")] = None
    system: Annotated[str | None, Prompt()] = None
    loop: LoopConfig | None = None
    fixtures: Annotated[tuple[str, ...], Files()] = ()
    setup: Annotated[Command, Within()] = ()
    cwd: str = "."
    python: Annotated[str, Within("cwd")] = "python3"


class ServiceConfig(Config):
    command: Command
    cwd: str = "."
    up_in: Duration = 30.0


class StackConfig(Config):
    services: dict[str, ServiceConfig]


class Cases(Config):
    """Options inside an option, with a rule of their own about two of them."""

    name: str
    cases: tuple[int, ...] = ()
    all_of_them: bool = False

    @model_validator(mode="after")
    def _some(self) -> Cases:
        if not self.cases and not self.all_of_them:
            raise misfit("cases", "name some, or say all_of_them", missing=True)
        return self


class SuiteConfig(Config):
    """Options that hold others: a list, a mapping and a model."""

    command: Command = ("run",)
    env: dict[str, Text] = {}
    span: tuple[int, int] = (0, 1)
    tests: Cases | None = None
    label: str = ""

    @field_validator("label")
    @classmethod
    def _one_word(cls, value: str) -> str:
        if " " in value:
            raise ValueError("a label is one word")
        return value


LOAD = {"target": "http://x", "model": "closed"}


def _read(model: type[BaseModel], options: Mapping[str, Any], *, whole: bool = False) -> Read:
    return read(model, options, "probes.0", "probe load", whole=whole)


def _found(model: type[BaseModel], options: Mapping[str, Any]) -> set[tuple[str, str]]:
    return {(p.path.removeprefix("probes.0."), p.kind) for p in _read(model, options).problems}


class TestWhatIsWritten:
    def test_it_is_handed_over_as_the_model(self) -> None:
        found = _read(LoadConfig, {**LOAD, "model": "open", "rate": "80/s", "length": "2m"})
        assert found.problems == () and found.waits == ()
        assert isinstance(found.config, LoadConfig)
        assert (found.config.rate, found.config.length) == (Arrivals(80, "s"), 120.0)

    def test_an_option_the_model_does_not_have_is_refused_with_those_it_has(self) -> None:
        (found,) = _read(LoadConfig, {**LOAD, "lenght": "5s"}).problems
        assert (found.path, found.kind, found.got) == (
            "probes.0.lenght",
            "option_unknown",
            "lenght",
        )
        assert "length" in found.allowed and "length" in found.fix
        assert found.message.startswith("probe load takes no option 'lenght'; it takes target")

    def test_an_option_it_needs_is_asked_for_with_what_it_is_and_its_choices(self) -> None:
        (found,) = _read(AgentConfig, {}).problems
        assert (found.path, found.kind) == ("probes.0.runtime", "option_missing")
        assert found.fix.endswith("; choose one of real (calls a model), mock (calls none)")
        assert found.allowed == ()  # an open set: another is accepted
        assert _found(AgentConfig, {"runtime": "acme.v1.agent-runtime.x"}) == set()

    @pytest.mark.parametrize(
        ("option", "value"),
        [
            ("model", "half-open"),
            ("clients", "8"),
            ("clients", True),
            ("clients", 8.0),
            ("length", "a while"),
            ("length", "0s"),
            ("headers", "x: y"),
            ("target", 80),
        ],
    )
    def test_a_value_of_another_type_is_refused_never_converted(
        self, option: str, value: Any
    ) -> None:
        (found,) = _read(LoadConfig, {**LOAD, option: value}).problems
        assert (found.path, found.kind) == (f"probes.0.{option}", "option_invalid")
        assert found.got == value and found.fix
        assert found.allowed == (("open", "closed") if option == "model" else ())

    def test_a_note_beside_the_options_is_none_of_them_and_a_header_is_no_note(self) -> None:
        found = _read(LoadConfig, {**LOAD, "x-why": "the old one", "headers": {"x-key": "1"}})
        assert found.problems == () and found.config.headers == {"x-key": "1"}
        looped = {"runtime": "mock", "loop": {"strategy": "review", "x-why": "kept"}}
        assert _found(AgentConfig, looped) == set()

    def test_a_mapping_that_is_a_model_is_held_to_it_at_each_key(self) -> None:
        assert _found(AgentConfig, {"runtime": "m", "loop": {"strategy": "r", "roundz": 2}}) == {
            ("loop.strategy", "option_invalid"),
            ("loop.roundz", "option_unknown"),
        }
        assert _found(AgentConfig, {"runtime": "m", "loop": {"rounds": 2, "prompt": "p"}}) == {
            ("loop.strategy", "option_missing")
        }
        assert _found(StackConfig, {"services": {"db": {"up_in": "soon"}}}) == {
            ("services.db.command", "option_missing"),
            ("services.db.up_in", "option_invalid"),
        }
        (unknown,) = _read(
            StackConfig, {"services": {"db": {"command": ["x"], "cdw": "."}}}
        ).problems
        assert unknown.allowed == ("command", "cwd", "up_in")
        assert unknown.message.startswith("services 'db' takes no option 'cdw'")
        beside = {"services": {"db": {"command": ["x"], "cdw": "."}, "up": 3}}
        found = {p.path: p.message for p in _read(StackConfig, beside).problems}
        assert set(found) == {"probes.0.services.db.cdw", "probes.0.services.up"}
        assert "takes none" not in found["probes.0.services.db.cdw"]

    def test_a_branch_of_a_union_is_no_key_of_what_was_written(self) -> None:
        class Either(Config):
            plugins: tuple[str | dict[str, str], ...] = ()

        assert _found(Either, {"plugins": ["a", 3]}) == {("plugins.1", "option_invalid")}

    def test_a_rule_about_several_options_is_told_at_the_one_it_wants(self) -> None:
        (found,) = _read(LoadConfig, {**LOAD, "model": "open"}).problems
        assert (found.path, found.kind) == ("probes.0.rate", "option_missing")
        assert "an open model holds a rate" in found.message and "arrivals" in found.message


class TestWhatWaitsForATrial:
    def test_a_mistake_beside_a_placeholder_is_still_found(self) -> None:
        """Neon's F04: with ``validate and drop what failed at a placeholder``, one placeholder
        hid every other mistake. Each option without one is held to its own type."""
        written = {
            "model": "open", "clients": "{db.pool}", "length": "bogus", "lenght": 1,
        }  # fmt: skip
        assert _found(LoadConfig, written) == {
            ("target", "option_missing"),
            ("length", "option_invalid"),
            ("lenght", "option_unknown"),
        }

    def test_a_rule_about_several_options_waits_and_is_said_to(self) -> None:
        """The case nothing was reported for: ``rate`` missing under ``model: open``, beside a
        placeholder only a trial fills."""
        waiting = {**LOAD, "model": "open", "clients": "{db.pool}"}
        found = _read(LoadConfig, waiting)
        assert found.problems == () and found.waits == ("clients",)
        filled = fill_options(LoadConfig, waiting, {"db.pool": 8})
        (told,) = _read(LoadConfig, filled, whole=True).problems
        assert (told.path, told.kind) == ("probes.0.rate", "option_missing")

    def test_no_rule_is_run_on_a_value_that_is_not_there_yet(self) -> None:
        """Nor does a placeholder read as a mistake of its own: ``rate`` is written, and what
        it will be is not known."""
        found = _read(LoadConfig, {**LOAD, "model": "open", "rate": "{pace}"})
        assert found.problems == () and found.waits == ("rate",)

    def test_a_list_for_an_option_that_takes_none_is_no_value_that_waits(self) -> None:
        """Whatever fills the placeholder in it, it is a list still."""
        assert _found(LoadConfig, {**LOAD, "length": ["{db.wait}"]}) == {
            ("length", "option_invalid")
        }

    def test_a_placeholder_waits_in_the_branch_of_a_union_that_holds_it(self) -> None:
        """The other branch refuses the list whole, which is no mistake of the author's."""

        class Ports(Config):
            ports: tuple[int, ...] | int = 1

        assert _read(Ports, {"ports": ["{db.port}", 80]}).problems == ()
        assert _found(Ports, {"ports": ["{db.port}", "http"]}) == {("ports.1", "option_invalid")}

    def test_what_is_known_is_handed_over_as_its_type(self) -> None:
        """An adapter asked about the entry before the run (a preflight) reads the rest."""
        options = {"runtime": "mock", "turns": "{db.n}", "loop": {"strategy": "review"}}
        found = _read(AgentConfig, options)
        assert isinstance(found.config, AgentConfig) and found.config.loop is not None
        assert found.config.loop.rounds == 3
        waiting: object = found.config.turns
        assert waiting == "{db.n}"

    def test_a_placeholder_inside_text_is_refused_where_no_text_goes(self) -> None:
        (found,) = _read(LoadConfig, {**LOAD, "clients": "workers-{n}"}).problems
        assert (found.path, found.kind) == ("probes.0.clients", "option_invalid")
        assert "clients: '{n}'" in found.fix
        assert _found(LoadConfig, {**LOAD, "model": "o{x}", "clients": 1}) == {
            ("model", "option_invalid")
        }

    @pytest.mark.parametrize(
        ("written", "wrong"),
        [
            ({"command": ["./s", "{db.url}", True]}, {("command.2", "option_invalid")}),
            ({"env": {"A": "{db.url}", "B": [1, 2]}}, {("env.B", "option_invalid")}),
            ({"span": ["{a}", "x"]}, {("span.1", "option_invalid")}),
            ({"span": ["{a}1", 2]}, {("span.0", "option_invalid")}),
            ({"span": ["{a}", 2, 3]}, {("span", "option_invalid")}),
            ({"command": {"{a}": "{b}"}}, {("command", "option_invalid")}),
            (
                {"tests": {"nane": "{db.host}", "cases": ["a"]}},
                {
                    ("tests.nane", "option_unknown"),
                    ("tests.name", "option_missing"),
                    ("tests.cases.0", "option_invalid"),
                },
            ),
            ({"command": ["{db.url}"], "label": "two words"}, {("label", "option_invalid")}),
        ],
    )
    def test_a_mistake_beside_a_placeholder_inside_one_option_is_found(
        self, written: dict[str, Any], wrong: set[tuple[str, str]]
    ) -> None:
        """Regression: one placeholder anywhere in a list, a mapping or a model turned off every
        check of that option."""
        assert _found(SuiteConfig, written) == wrong

    def test_only_what_holds_a_placeholder_inside_a_model_waits(self) -> None:
        """Regression: a loop's ``rounds`` was refused for the placeholder it held."""
        written = {"runtime": "mock", "loop": {"strategy": "review", "rounds": "{db.pool}"}}
        found = _read(AgentConfig, written)
        assert found.problems == () and found.waits == ("loop.rounds",)
        # An adapter asked about it before the run reads the rest as it will be.
        assert isinstance(found.config.loop, LoopConfig)
        assert (found.config.loop.strategy, found.config.loop.prompt) == ("review", "{response}?")

    def test_a_models_own_rule_waits_for_what_is_in_it_and_nothing_else(self) -> None:
        told = {("tests.cases", "option_missing")}
        beside = {"command": ["{db.url}"], "tests": {"name": "n"}}
        assert _found(SuiteConfig, beside) == told
        within = {"tests": {"name": "{db.host}"}}
        assert _read(SuiteConfig, within).waits == ("tests.name",)
        assert _found(SuiteConfig, within) == set()
        filled = fill_options(SuiteConfig, within, {"db.host": "h"})
        found = _read(SuiteConfig, filled, whole=True).problems
        assert {(p.path.removeprefix("probes.0."), p.kind) for p in found} == told

    @pytest.mark.parametrize(
        "written",
        [{"target": "{url}/x"}, {"length": "{n}s"}, {"rate": "{n}/s"}, {"clients": "{n}"}],
    )
    def test_it_waits_where_text_goes_and_where_it_is_the_whole_value(
        self, written: dict[str, Any]
    ) -> None:
        found = _read(LoadConfig, {**LOAD, **written})
        assert found.problems == () and found.waits == tuple(written)

    def test_a_name_left_when_nothing_more_is_filled_is_text(self) -> None:
        assert _read(LoadConfig, {**LOAD, "target": "{url}"}, whole=True).waits == ()
        assert _read(LoadConfig, {**LOAD, "clients": "{n}"}, whole=True).problems != ()

    def test_a_default_that_follows_an_option_a_cell_fills_must_be_written(self) -> None:
        (found,) = unfollowed(LoadConfig, {**LOAD, "model": "{model}"}, "probes.0")
        assert (found.path, found.kind) == ("probes.0.clients", "option_missing")
        assert unfollowed(LoadConfig, {"model": "{model}", "clients": 8}, "probes.0") == []
        (nested,) = unfollowed(AgentConfig, {"loop": {"strategy": "{s}"}}, "subjects.a")
        assert nested.path == "subjects.a.loop.prompt"


class TestDefaults:
    def test_what_is_left_out_is_seen_as_it_would_be_written(self) -> None:
        assert defaults(LoadConfig, LOAD) == {"clients": 1, "length": "60s", "warmup": "0s"}
        assert defaults(LoadConfig, {"model": "open", "length": "5s"}) == {
            "clients": 100, "warmup": "0s",
        }  # fmt: skip
        assert defaults(LoadConfig, {}) == {"length": "60s", "warmup": "0s"}

    def test_a_mapping_that_is_a_model_has_its_own(self) -> None:
        looped = defaults(AgentConfig, {"loop": {"strategy": "tests", "rounds": 2}})
        assert looped["loop"] == {"prompt": "{failed}"}
        assert defaults(StackConfig, {"services": {"db": {"cwd": "x"}, "up": {}}}) == {
            "services": {"db": {"up_in": "30s"}, "up": {"cwd": ".", "up_in": "30s"}}
        }
        numbered = {"services": {0: {"command": ["x"]}}}
        assert merged(defaults(StackConfig, numbered), numbered) == {
            "services": {0: {"command": ["x"], "cwd": ".", "up_in": "30s"}}
        }

    def test_what_is_written_wins_key_by_key(self) -> None:
        held = {"loop": {"rounds": 3, "until": "DONE"}, "timeout": "600s"}
        written = {"loop": {"rounds": 1, "strategy": "review"}, "timeout": "5s"}
        assert merged(held, written) == {
            "loop": {"rounds": 1, "until": "DONE", "strategy": "review"},
            "timeout": "5s",
        }

    def test_a_default_read_back_is_the_models_own(self) -> None:
        options = merged(defaults(LoadConfig, LOAD), LOAD)
        assert _read(LoadConfig, options).config == _read(LoadConfig, LOAD).config

    def test_a_value_the_runtime_decides_names_the_runtime(self) -> None:
        class Sensed(Config):
            tool: Annotated[str | None, DefaultFrom(("subject.runtime",))] = None

        subjects: list[Mapping[str, Any]] = [{"runtime": "b"}, {"runtime": "a"}]
        assert left_to_runtime(AgentConfig, {"runtime": "real"}, []) == {"turns": "real"}
        assert left_to_runtime(AgentConfig, {"runtime": "real", "turns": 3}, []) == {}
        assert left_to_runtime(Sensed, {}, subjects) == {"tool": "a, b"}
        assert left_out(AgentConfig, {}) == {"tools": "every tool"}
        assert left_out(AgentConfig, {"tools": []}) == {}


class TestPaths:
    def test_every_path_an_option_names_is_the_experiments_wherever_ix_runs(self) -> None:
        """Regression: only an option that is one path was resolved, so each of a list was read
        from the directory ix was started in."""

        class Inner(Config):
            file: Annotated[str, Files()] = "a"

        class Paths(Config):
            one: Annotated[str, Files()] = "a"
            many: Annotated[tuple[str | dict[str, str], ...], Files()] = ()
            inner: Inner | None = None
            keyed: dict[str, Inner] = {}
            cwd: str = "."
            source: Annotated[str, Files("@"), Within("cwd")] = ""
            other: str = "a"

        written = {
            "one": "a", "many": ["b", "/c", {"type": "local", "path": "d"}],
            "inner": {"file": "e"}, "keyed": {"k": {"file": "f"}},
            "cwd": "sub", "source": "g.py@task", "other": "h",
        }  # fmt: skip
        assert placed(Paths, written, "/lab") == {
            "one": "/lab/a", "many": ["/lab/b", "/c", {"type": "local", "path": "/lab/d"}],
            "inner": {"file": "/lab/e"}, "keyed": {"k": {"file": "/lab/f"}},
            # What is relative to a directory another option names follows that directory.
            "cwd": "/lab/sub", "source": "g.py@task", "other": "h",
        }  # fmt: skip


class TestAModelThatCannotBeAConfig:
    def test_a_model_inside_one_is_held_to_what_it_is(self) -> None:
        """Regression: an open model inside a config was accepted, and a misspelt option in it
        dropped in silence."""

        class Open(BaseModel):
            size: int = 1

        class Lost(Config):
            size: Annotated[int, DefaultBy("nope", {"a": 1})]

        for inside, why in ((Open, "Open is open"), (Lost, "names nope")):
            shapes: list[Any] = [inside, inside | None, dict[str, inside]]  # type: ignore[valid-type]
            for shape in shapes:
                assert why in incoherent(create_model("C", __base__=Config, at=(shape, ...)))

    @pytest.mark.parametrize(
        "annotation",
        [tuple[Cases, ...], list[Cases], dict[str, tuple[Cases, ...]], str | Cases],
    )
    def test_one_where_ix_does_not_look_is_refused(self, annotation: Any) -> None:
        """Regression: the defaults of each of a list of models were left out of the plan."""
        assert "Cases" in incoherent(create_model("C", __base__=Config, at=(annotation, ...)))

    def test_one_that_holds_itself_is_looked_at_once(self) -> None:
        class Node(Config):
            size: int = 1
            under: dict[str, Node] = {}

        assert incoherent(Node) == ""

    def test_an_open_one_is_refused(self) -> None:
        class Open(BaseModel):
            files: tuple[str, ...] = ()

        assert "is open" in incoherent(Open)
        for model in (LoadConfig, AgentConfig, StackConfig):
            assert incoherent(model) == ""

    @pytest.mark.parametrize(
        "marker", [DefaultBy("nope", {"a": 1}), DefaultFrom(("nope",)), Within("nope")]
    )
    def test_metadata_names_an_option_beside_it(self, marker: Any) -> None:
        class Lost(Config):
            size: Annotated[int, marker]

        assert "names nope" in incoherent(Lost)


class TestTypes:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [("60s", 60.0), ("2m", 120.0), ("500ms", 0.5), ("1h", 3600.0), (15, 15.0)],
    )
    def test_durations(self, value: Any, expected: float) -> None:
        assert TypeAdapter(Duration).validate_python(value) == expected

    @pytest.mark.parametrize("value", ["soon", True, "10/s", "-1s", 0])
    def test_what_is_no_duration(self, value: Any) -> None:
        with pytest.raises(ValidationError):
            TypeAdapter(Duration).validate_python(value)

    @pytest.mark.parametrize("value", [0.2, 60.0, 1800.0, 100000.0])
    def test_a_duration_is_shown_as_one_that_reads_back(self, value: float) -> None:
        adapter: TypeAdapter[float] = TypeAdapter(Duration)
        assert adapter.validate_python(adapter.dump_python(value)) == value

    @pytest.mark.parametrize("value", ["2.5/s", "0.6/s", "1.5", "0/s", "fast", True])
    def test_a_rate_of_part_arrivals_is_refused_not_rounded(self, value: Any) -> None:
        """Regression: ``2.5/s`` ran as 2/s and ``0.6/s`` as 1/s, with no notice, so the
        stimulus differed from what the author registered."""
        with pytest.raises(ValidationError, match="150/m"):
            TypeAdapter(Rate).validate_python(value)
        assert TypeAdapter(Rate).validate_python("150/m") == (150, "m")
        assert TypeAdapter(Rate).validate_python("3.0/s") == (3, "s")

    def test_a_number_in_a_command_is_its_text(self) -> None:
        assert TypeAdapter(Command).validate_python(["x", "--port", 80]) == ("x", "--port", "80")
        assert TypeAdapter(Text).validate_python(3) == "3"
        for wrong in ([], ["x", True], "x"):
            with pytest.raises(ValidationError):
                TypeAdapter(Command).validate_json(json.dumps(wrong), strict=True)


class TestFilling:
    def test_a_whole_value_placeholder_keeps_its_levels_type(self) -> None:
        """Regression: ``fill`` wrote every level as text, so ``{temperature: "{t}"}`` reached
        a runtime as ``"0.5"`` and ``{rounds: "{r}"}`` as ``"2"``. A value that is one
        placeholder becomes the level itself; one inside more text is written into it."""
        bound = {"t": 0.5, "r": 2, "on": True, "size": "1MiB"}
        assert fill({"temperature": "{t}", "loop": {"rounds": "{r}"}}, bound) == {
            "temperature": 0.5, "loop": {"rounds": 2},
        }  # fmt: skip
        assert fill(["{on}", "--size={size}", "x{r}"], bound) == [True, "--size=1MiB", "x2"]
        assert fill("{unknown}", bound) == "{unknown}"

    def test_a_number_that_fills_an_option_that_takes_text_is_its_text(self) -> None:
        filled = fill_options(LoadConfig, {"target": "{n}", "clients": "{n}"}, {"n": 3})
        assert filled == {"target": "3", "clients": 3}

    def test_a_doubled_placeholder_is_the_text_of_the_placeholder(self) -> None:
        """``{{name}}``, where ``name`` is filled there, is the text ``{name}``: no
        placeholder, and filled to that text whatever ``name`` is bound to."""
        assert placeholders("{{x}} and {y} and {{ z }}") == ["y"]
        assert fill("{{y}}", {"y": 1}) == "{y}"
        assert fill("{{y}} is {y}", {"y": 1}) == "{y} is 1"
        assert fill(["{{db.url}}", {"k": "{{y}}"}], {"y": 1, "db.url": "u"}) == [
            "{db.url}",
            {"k": "{y}"},
        ]

    def test_a_doubled_name_nothing_fills_there_is_left_as_written(self) -> None:
        """Regression: ``{{user}}`` became ``{user}`` whatever ``user`` was, so a Mustache or
        Handlebars line was altered. A name that is not filled in that place is not an
        escape."""
        assert fill("Hello {{user}}, {{y}}", {"y": 1}) == "Hello {{user}}, {y}"
        assert fill(["{{db.url}}", {"k": "{{user}}"}], {"y": 1}) == [
            "{{db.url}}",
            {"k": "{{user}}"},
        ]

    def test_a_name_filled_later_stays_doubled_for_that_filling(self) -> None:
        """An option its adapter fills again (a loop's ``{response}``) keeps ``{{response}}``
        doubled, so the adapter's filling is the one that makes it text; a name filled now
        is text now."""
        written = "{{response}} at {{y}} for {{user}}"
        assert fill(written, {"y": 1}, later=("response",)) == "{{response}} at {y} for {{user}}"
        assert fill(written, {"y": 1}, escaped=True) == written
        options = {"loop": {"prompt": written}, "setup": ["echo", "{{HOME}}"], "system": written}
        filled = fill_options(AgentConfig, options, {"y": 1})
        assert filled["loop"] == {"prompt": "{{response}} at {y} for {{user}}"}
        assert filled["setup"] == ["echo", "{HOME}"]
        assert filled["system"] == "{{response}} at {y} for {{user}}"

    @pytest.mark.parametrize(
        "written",
        [
            'Return JSON like {"a": {"b": 1}} and nothing else.',
            '{"outer": {"inner": {"deep": [1, {"x": 2}]}}}',
            "{% for user in users %}Hello {{ user.name }}!{% endfor %}",
            "{{ '{' }} and {{- name -}} and {{#if ok}}yes{{/if}}",
            "f = {{a: 1}}",
            "{{}} and }} and {{ and {",
            "dict(a={'k': {'v': 1}})",
        ],
    )
    def test_every_other_brace_is_left_as_written(self, written: str) -> None:
        """Regression: every ``{{`` and ``}}`` was un-doubled, so nested JSON (``}}``) and a
        template (``{{ user.name }}``) reached the agent altered. Only a doubled placeholder
        is an escape; every other brace, doubled or not, is the text as written."""
        bound = {"a": 9, "name": "N", "user.name": "U", "x": 3}
        assert placeholders(written) == []
        assert fill(written, bound) == written

    def test_ahead_of_the_trial_only_what_a_trial_fills_reads_as_a_placeholder(self) -> None:
        """What a preflight reads: in prompt text, a ``{name}`` the cell leaves is written
        doubled, the text it is to an adapter, so code in a prompt does not read as a
        placeholder a trial fills; an escape stays doubled; in any other option a name that is
        left stays one."""
        options = {"system": 'f"{user}" at {size}', "setup": ["x", "{db.url}", "{{size}}"]}
        ahead = fill_options(AgentConfig, options, {"size": "s"}, ahead=True)
        assert ahead == {"system": 'f"{{user}}" at s', "setup": ["x", "{db.url}", "{{size}}"]}
        assert placeholders(ahead) == ["db.url"]
        assert as_text("{a} {{b}}") == "{{a}} {{b}}"


def test_paths_and_directories_resolve_against_the_experiment() -> None:
    class Graded(Config):
        graders: Annotated[str, Files()]
        cwd: str = "."
        out: str = "x"
        python: Annotated[str, Within("cwd")] = "python3"

    written = {"graders": "g.py", "cwd": "sub", "out": "y", "python": ".venv/bin/python"}
    assert placed(Graded, written, "/lab") == {
        "graders": "/lab/g.py", "cwd": "/lab/sub", "out": "y", "python": ".venv/bin/python",
    }  # fmt: skip
    assert placed(Graded, {"graders": "/abs.py"}, "/lab") == {"graders": "/abs.py"}
