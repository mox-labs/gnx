"""Types: what each subject, probe, sensor and environment takes, does, offers and needs.

The requirements pinned here: an experiment is held to what each adapter's registration says of
it (options, fit, one provider per metric); ``judged`` comes from the registration and never from
the author; a package adds a type with one registration, and one at fault is refused alone.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

import matrix
import pytest
import yaml
from gnx.config import Config
from gnx.errors import GnxError
from ix_fakes import FakeTiming, shipped_types
from pydantic import BaseModel, Field, ValidationError

import ix
from ix.composition import Root
from ix.composition.entry_point import register
from ix.domain import schema
from ix.domain.config import Choices, DefaultFrom, Prompt, marked, model_in, read, shapes
from ix.domain.design import select_sensors
from ix.domain.experiment import Experiment, probe_set
from ix.domain.types import (
    AdapterType,
    EnvironmentSpec,
    Metric,
    ProbeSpec,
    SensorSpec,
    SubjectSpec,
    types,
)
from ix.domain.validation import check, parse
from ix.extension import POINTS

if TYPE_CHECKING:
    from pathlib import Path

    from gnx.problems import Problem
    from gnx.registry import Registry

    from ix.domain.genre import Genres
    from ix.domain.types import Port, Types

Write = Any  # the write_experiment fixture

#: The types ix ships, by port.
EXPECTED: dict[Port, set[str]] = {
    "subject": {"process", "http", "agent-session", "model-call", "test-suite", "code", "inspect"},
    "probe": {
        "prompt",
        "http-load",
        "command",
        "mutant",
        "property",
        "api-fuzz",
        "fuzz-target",
        "inspect-sample",
    },
    "sensor": {
        "timing",
        "memory",
        "activation",
        "function-test",
        "usage",
        "judge",
        "tool-usage",
        "outcome",
        "text-match",
        "exit-status",
        "evaluator",
        "mutant-kill",
        "wall-time",
        "counterexample",
        "inspect-score",
    },  # fmt: skip
    "environment": {"none", "process", "compose"},
}


def _load(data: dict[str, Any]) -> Experiment:
    experiment, problems = parse(data)
    assert experiment is not None, problems
    return experiment


def _found(data: dict[str, Any], genres: Genres, declared: Types) -> set[tuple[str, str]]:
    experiment = _load(data)
    assert isinstance(experiment.probes, tuple)
    checked = check(experiment, genres, declared, probe_set(experiment.probes))
    return {(p.path, p.kind) for p in checked.problems}


def _histogram(metric: str) -> SensorSpec:
    """The spec of a sensor that reads one time from a load."""
    read = Metric(name=metric, unit="ms", direction="lower", shape="histogram")
    return SensorSpec(needs=("load",), metrics=(read,))


def _with(declared: Types, name: str, spec: Any, config: type[BaseModel] | None = None) -> Types:
    """``declared``, and one type more."""
    more = AdapterType[Any](name=name, summary="A test's.", config=config or _None, spec=spec)
    return types([*declared.types.values(), more])


class _None(Config):
    pass


def _problems(port: Port, name: str, options: dict[str, Any], path: str) -> list[Problem]:
    """What is wrong with ``options`` as those of the type ix ships as ``name``."""
    one = shipped_types().get(port, name)
    assert one is not None
    return list(read(one.config, options, path, f"{port} {name}", whole=False).problems)


# --- what a registration says --------------------------------------------------------------


class TestWhatIxShips:
    def test_every_type_the_plan_names_is_there(self, builtin_types: Types) -> None:
        assert builtin_types.unusable == {}
        for port, names in EXPECTED.items():
            assert set(builtin_types.names(port)) == names, port

    def test_a_type_is_named_by_type_url_and_written_short(self, builtin_types: Types) -> None:
        process = builtin_types.get("subject", "process")
        assert process is not None
        assert (process.name, process.label, process.port) == (
            "ix.v1.subject.process", "process", "subject",
        )  # fmt: skip
        assert builtin_types.get("subject", "ix.v1.subject.process") is process
        environment = builtin_types.get("environment", "process")
        assert environment is not None and environment.name == "ix.v1.environment.process"

    def test_an_entry_names_a_type_of_its_own_port(self, builtin_types: Types) -> None:
        """Regression (found building review D5): a type URL passes through as written, so a
        probe that named ``ix.v1.subject.process`` was given the subject and held to its
        options. A type of another port is none of this one's."""
        assert builtin_types.get("probe", "ix.v1.subject.process") is None
        assert builtin_types.get("sensor", "ix.v1.probe.prompt") is None

    def test_every_option_has_a_type_and_says_what_it_is(self, builtin_types: Types) -> None:
        load = builtin_types.get("probe", "http-load")
        assert load is not None
        assert load.required == ("target", "load_model", "duration")
        assert load.spec.duration == ("warmup", "duration")
        for one in builtin_types.types.values():
            described = {name: shape.get("description") for name, shape in _shapes(one).items()}
            assert all(described.values()), (one.label, described)

    def test_subjects_offer_and_probes_need(self, builtin_types: Types) -> None:
        offers = {one.label: set(one.spec.offered) for one in builtin_types.of("subject")}
        needs = {one.label: set(one.spec.needed) for one in builtin_types.of("probe")}
        assert offers == {
            "process": {"pid", "url"},
            "http": {"url", "headers"},
            "agent-session": {"respondent", "workdir"},
            "model-call": {"respondent"},
            "test-suite": {"workspace"},
            "code": set(),
            "inspect": {"inspect_model"},
        }
        # A command needs nothing of the subject: it checks whatever is up, by the options
        # and facets a trial fills into it.
        assert needs == {
            "prompt": {"respondent"}, "http-load": {"url"}, "inspect-sample": {"inspect_model"},
            "command": set(), "mutant": {"workspace"}, "property": set(), "api-fuzz": {"url"},
            "fuzz-target": set(),
        }  # fmt: skip

    def test_a_sensor_says_which_of_its_metrics_a_model_judges(self, builtin_types: Types) -> None:
        judged = {
            metric.name: metric.judged
            for sensor in builtin_types.of("sensor")
            for metric in sensor.spec.metrics
        }
        assert {name for name, is_judged in judged.items() if is_judged} == {
            "judged_score", "judged_pass", "judge_agreement", "judge_inconsistent",
            # a pydantic-evals evaluator that calls a model (LLMJudge, GEval)
            "judged_eval_passed", "judged_eval_score",
            # an Inspect scorer not known to call none
            "judged_inspect_passed", "judged_inspect_score",
        }  # fmt: skip
        assert judged["activated_correctly"] is False and judged["ttfb"] is False
        activation = builtin_types.get("sensor", "activation")
        assert activation is not None and activation.spec.truth == ("expectation", "expected_skill")

    def test_no_metric_has_two_built_in_providers(self, builtin_types: Types) -> None:
        names = [m.name for sensor in builtin_types.of("sensor") for m in sensor.spec.metrics]
        assert len(names) == len(set(names))

    def test_an_environment_says_the_keys_it_binds_a_service_with(
        self, builtin_types: Types
    ) -> None:
        keys = {one.label: one.spec.service_keys for one in builtin_types.of("environment")}
        assert keys == {"none": (), "process": ("host", "port", "url"),
                        "compose": ("host", "port", "url")}  # fmt: skip

    def test_each_type_says_whether_two_uses_of_it_may_overlap(self, builtin_types: Types) -> None:
        """Ruling X3 (record §27): a type allows overlap when two trials may use it at once
        without one changing what the other measures, and forbids it otherwise; one
        that does not say forbids it. A port or a load generator is one machine's, and a run
        brings its environment up once for every trial."""
        allowed: dict[Port, set[str]] = {
            # Each trial of a test-suite has a fresh copy of its tree of its own.
            "subject": {"agent-session", "model-call", "test-suite", "code"},
            "probe": {"prompt", "mutant"},
            "environment": {"none"},
            "sensor": {"judge", "evaluator", "text-match", "tool-usage", "outcome",
                       "activation", "usage", "function-test", "exit-status", "mutant-kill",
                       "counterexample", "inspect-score"},
        }  # fmt: skip
        for port, names in allowed.items():
            declared = {one.label: one.spec.overlap for one in builtin_types.of(port)}
            assert declared == {
                # Inspect's sandboxes are counted and built once for a process, and two would race.
                name: "allowed" if name in names else "forbidden"
                for name in EXPECTED[port]
            }
        for spec in (SubjectSpec(), ProbeSpec(), _histogram("x"), EnvironmentSpec()):
            assert spec.overlap == "forbidden"

    def test_a_reading_of_time_or_of_a_resource_is_contended(self, builtin_types: Types) -> None:
        """Ruling X3: a metric is ``contended`` when what it reads (time, memory, a load
        tool's throughput) moves with what else runs beside the trial. Every metric of
        ``timing`` and ``memory`` is, and ``usage``'s ``duration``; no other built-in is."""
        contended = {
            (sensor.label, metric.name)
            for sensor in builtin_types.of("sensor")
            for metric in sensor.spec.metrics
            if metric.contended
        }
        assert contended == {
            ("timing", "latency"), ("timing", "ttfb"), ("timing", "throughput"),
            ("timing", "error_rate"), ("memory", "memory_peak"), ("usage", "duration"),
            ("evaluator", "eval_duration_passed"), ("wall-time", "wall_time"),
        }  # fmt: skip

    def test_which_types_start_afresh_for_each_trial(self, builtin_types: Types) -> None:
        """Trials are independent only where nothing one leaves behind reaches the next: a
        subject started for each trial, and no environment. A type that does not say is taken
        to carry something over, so a limit that needs independence is not given for it."""
        subjects = {one.label for one in builtin_types.of("subject") if one.spec.fresh}
        assert subjects == EXPECTED["subject"] - {"http"}
        environments = {one.label for one in builtin_types.of("environment") if one.spec.fresh}
        assert environments == {"none"}
        assert not SubjectSpec().fresh


def _shapes(one: AdapterType[Any]) -> dict[str, dict[str, Any]]:
    return shapes(one.config)


class _Timed(Config):
    length: float = Field(default=1.0, description="how long")
    note: str = Field(default="", description="a text")


class _Open(BaseModel):
    pass


class _Astray(Config):
    model: str | None = Field(default=None, description="a model")
    other: Annotated[str | None, DefaultFrom(("runtime",))] = Field(default=None, description="x")


class TestARegistrationAtFault:
    """It is refused alone, with why, and an experiment that names it is told it is no type."""

    def _why(self, name: str, spec: Any, config: type[BaseModel] = _None) -> str:
        found = types([AdapterType[Any](name=name, summary="s", config=config, spec=spec)])
        assert found.types == {}
        return found.unusable[name]

    def test_its_name_says_its_port(self) -> None:
        for name in ("lab.v1.sensor.x", "lab.v1.genre.x", "lab.v1.adapter.x"):
            assert f"{name!r} is registered as a probe" in self._why(name, ProbeSpec())

    def test_its_config_is_closed_and_its_metadata_names_its_own_options(self) -> None:
        """An option ix would not refuse is one a typo could lose."""
        assert "is open" in self._why("lab.v1.probe.x", ProbeSpec(), _Open)
        assert "names runtime" in self._why("lab.v1.probe.x", ProbeSpec(), _Astray)

    def test_a_probes_duration_names_its_durations(self) -> None:
        name = "lab.v1.probe.x"
        for option in ("absent", "note"):
            why = self._why(name, ProbeSpec(duration=(option,)), _Timed)
            assert "not a duration among its options" in why
        whole = AdapterType[Any](name, "s", _Timed, ProbeSpec(duration=("length",)))
        assert whole.refusal() == ""

    def test_a_spec_holds_only_what_its_port_has(self) -> None:
        """A sensor declares at least one metric, each once; a key of another port's spec is no
        key of this one's."""
        for wrong in ({"metrics": _histogram("x").metrics}, {"service_keys": ("url",)}):
            with pytest.raises(ValidationError, match="extra"):
                ProbeSpec.model_validate(wrong)
        with pytest.raises(ValidationError, match="at least 1"):
            SensorSpec(metrics=())
        with pytest.raises(ValidationError, match="more than once"):
            SensorSpec(metrics=_histogram("x").metrics * 2)


# --- options ---------------------------------------------------------------------------


class TestOptions:
    def test_an_unknown_option_is_refused_with_the_ones_there_are(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        """A typo beside ``type`` used to be swept into the options and accepted."""
        compare_data["subjects"]["buffered"]["comand"] = ["./proxy"]
        experiment = _load(compare_data)
        assert isinstance(experiment.probes, tuple)
        problems = check(
            experiment, builtin_genres, builtin_types, probe_set(experiment.probes)
        ).problems
        (problem,) = [p for p in problems if p.kind == "option_unknown"]
        assert problem.path == "subjects.buffered.comand" and problem.got == "comand"
        assert "command" in problem.allowed and "command" in problem.fix

    def test_a_missing_required_option(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        del compare_data["subjects"]["streaming"]["command"]
        del compare_data["probes"][0]["load_model"]
        found = _found(compare_data, builtin_genres, builtin_types)
        assert ("subjects.streaming.command", "option_missing") in found
        assert ("probes.0.load_model", "option_missing") in found

    @pytest.mark.parametrize(
        ("option", "value"),
        [("load_model", "half-open"), ("duration", "a while"), ("concurrency", "eight"),
         ("headers", "x: y"), ("verify_body", "md5"), ("rate", "fast"), ("rate", "0/s")],
    )  # fmt: skip
    def test_an_option_of_the_wrong_type_or_outside_its_choices(
        self, option: str, value: Any
    ) -> None:
        options = {
            "target": "http://x", "load_model": "open", "rate": "80/s", "duration": "60s",
            option: value,
        }  # fmt: skip
        (problem,) = _problems("probe", "http-load", options, "probes.0")
        assert (problem.path, problem.kind) == (f"probes.0.{option}", "option_invalid")
        assert problem.got == value and problem.fix
        closed = {"load_model": ("open", "closed"), "verify_body": ("sha256",)}
        assert problem.allowed == closed.get(option, ())

    def test_a_placeholder_is_typed_when_it_is_filled_not_before(self) -> None:
        options = {
            "target": "{url}/x",
            "load_model": "open",
            "rate": "{rate}",
            "duration": "{length}",
        }
        assert _problems("probe", "http-load", options, "probes.0") == []

    def test_a_round_un_doubles_what_the_loop_fills(self, builtin_types: Types) -> None:
        """The session's loop un-doubles the names its config says it fills: were they to
        differ, an escape would be kept doubled by the run and never un-doubled."""
        from ix.adapters._out.matrix_agents import ROUND

        session = builtin_types.get("subject", "agent-session")
        assert session is not None
        loop, _ = model_in(session.config.model_fields["loop"])
        assert loop is not None
        prompt = marked(loop.model_fields["prompt"], Prompt)
        assert prompt is not None and prompt.fills == ROUND

    def test_the_options_a_model_reads_as_text_are_marked_so(self, builtin_types: Types) -> None:
        """Which options are prompt text is the config's to say, not a list of names in ix:
        there an unbound ``{name}`` is sent as written and only warned of."""
        fields = [
            (one.label, name, field)
            for one in builtin_types.types.values()
            for name, field in one.config.model_fields.items()
        ]
        fields += [
            (label, f"{name}.{key}", inside)
            for label, name, field in fields
            if (inner := model_in(field)[0]) is not None
            for key, inside in inner.model_fields.items()
        ]
        said = {(label, name) for label, name, field in fields if marked(field, Prompt)}
        assert said == {
            ("agent-session", "system_prompt"),
            ("agent-session", "loop.prompt"),
            ("agent-session", "loop.until"),
            ("model-call", "system_prompt"),
            ("prompt", "prompt"),
            ("prompt", "mock_response"),
            ("judge", "rubric"),
        }

    def test_an_option_another_options_value_requires(self) -> None:
        closed = {"target": "http://x", "load_model": "closed", "duration": "60s"}
        assert _problems("probe", "http-load", closed, "probes.0") == []
        (problem,) = _problems("probe", "http-load", {**closed, "load_model": "open"}, "probes.0")
        assert (problem.path, problem.kind) == ("probes.0.rate", "option_missing")
        assert "when load_model is open" in problem.message

    def test_an_agent_session_names_its_runtime_and_the_fix_says_which_call_a_model(self) -> None:
        """Regression: ``runtime`` defaulted to claude-sdk, and an experiment and a test
        fixture that named none started paid Claude sessions. A model is never called
        implicitly."""
        agents = ("claude-sdk (", "pydantic-ai (", "mock (")
        models = ("hardline (", "mock (")
        for label, choices in [("agent-session", agents), ("model-call", models)]:
            (problem,) = _problems("subject", label, {}, "subjects.agent")
            assert (problem.path, problem.kind) == ("subjects.agent.runtime", "option_missing")
            for choice in choices:
                assert choice in problem.fix, choice
            # every choice but the stand-in says it calls a model provider
            assert problem.fix.count("; calls a model provider)") == len(choices) - 1
            assert "; calls no model)" in problem.fix
            assert problem.allowed == ()  # an open set: an installed runtime is accepted too
            assert _problems("subject", label, {"runtime": f"acme.v1.{label}.x"}, "s") == []

    def test_a_judge_names_a_runtime_on_one_of_two_ports_and_has_no_default(
        self, builtin_types: Types
    ) -> None:
        """Regression: the judge's ``runtime`` defaulted to ``model``, which calls a paid
        model. It names a model runtime or an agent runtime, as two options, exactly one; and
        there is no default."""
        judge = builtin_types.get("sensor", "judge")
        assert judge is not None and "runtime" not in judge.options and judge.required == ()
        agents = {"claude-sdk", "pydantic-ai", "mock"}
        for option, choices in [("model_runtime", {"hardline", "mock"}),
                                ("agent_runtime", agents)]:  # fmt: skip
            listed = marked(judge.config.model_fields[option], Choices)
            assert listed is not None and set(listed.meanings) == choices
            assert "calls no model" in listed.meanings["mock"]
        (none,) = _problems("sensor", "judge", {"rubric": "r"}, "sensors.0")
        assert (none.path, none.kind) == ("sensors.0.model_runtime", "option_missing")
        assert "agent_runtime" in none.message and "mock (" in none.fix
        both = {"rubric": "r", "model_runtime": "mock", "agent_runtime": "mock"}
        (two,) = _problems("sensor", "judge", both, "sensors.0")
        assert (two.path, two.kind) == ("sensors.0.agent_runtime", "option_invalid")

    @pytest.mark.parametrize(
        ("wrong", "at", "kind"),
        [
            ({"repeats": 0}, "repeats", "option_invalid"),
            ({"rubric": None}, "rubric", "option_missing"),
        ],
    )
    def test_a_judge_that_could_not_judge_is_refused(
        self, wrong: dict[str, Any], at: str, kind: str
    ) -> None:
        """One asked to read each response fewer than once, and one with nothing to read it
        against: neither would give a reading."""
        written = {"model_runtime": "mock", "rubric": "r"}
        assert _problems("sensor", "judge", written, "sensors.0") == []
        (refused,) = _problems("sensor", "judge", {**written, **wrong}, "sensors.0")
        assert (refused.path, refused.kind) == (f"sensors.0.{at}", kind)

    def test_an_unknown_type_lists_those_of_its_port(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        compare_data["subjects"]["buffered"]["type"] = "nonsense"
        compare_data["environment"] = {"type": "docker"}
        experiment = _load(compare_data)
        assert isinstance(experiment.probes, tuple)
        problems = check(
            experiment, builtin_genres, builtin_types, probe_set(experiment.probes)
        ).problems
        unknown = {p.path: p for p in problems if p.kind == "name_unknown"}
        assert set(unknown) == {"subjects.buffered.type", "environment.type"}
        assert set(unknown["subjects.buffered.type"].allowed) == EXPECTED["subject"]
        assert set(unknown["environment.type"].allowed) == EXPECTED["environment"]
        assert unknown["environment.type"].got == "docker"


# --- fit -------------------------------------------------------------------------------


class TestFit:
    def test_a_probe_needs_what_the_subject_offers(
        self, evaluate_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        """A prompt cannot be put to a process: that is refused before anything is spent."""
        evaluate_data["subjects"]["catalog"] = {"type": "process", "command": ["./server"]}
        experiment = _load(evaluate_data)
        assert isinstance(experiment.probes, tuple)
        problems = check(
            experiment, builtin_genres, builtin_types, probe_set(experiment.probes)
        ).problems
        (unfit,) = [p for p in problems if p.kind == "type_unfit"]
        assert unfit.path == "probes.0.type" and unfit.got == "process"
        assert unfit.allowed == ("agent-session", "model-call")
        assert "needs respondent" in unfit.message

    def test_a_sensor_needs_what_subjects_or_probes_offer(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        """Peak memory needs a pid. An endpoint that is already running offers only a url, so
        the metric has no provider there, and the message says why."""
        for subject in compare_data["subjects"].values():
            subject.clear()
            subject.update(type="http", url="http://127.0.0.1:8080")
        compare_data["probes"][0]["target"] = "{url}/x"
        compare_data["guardrails"] = [{"metric": "memory_peak", "margin": "0%"}]
        experiment = _load(compare_data)
        assert isinstance(experiment.probes, tuple)
        problems = check(
            experiment, builtin_genres, builtin_types, probe_set(experiment.probes)
        ).problems
        (unprovided,) = [p for p in problems if p.kind == "metric_unprovided"]
        assert unprovided.path == "guardrails.0.metric"
        assert "needs pid" in unprovided.message
        assert "ttfb" in unprovided.allowed and "memory_peak" not in unprovided.allowed

    def test_a_listed_sensor_that_cannot_be_fed_is_refused(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        compare_data["sensors"] = [{"type": "activation"}]
        assert ("sensors.0.type", "type_unfit") in _found(
            compare_data, builtin_genres, builtin_types
        )


# --- one provider per metric -----------------------------------------------------------


class TestMetricProviders:
    def test_the_sensor_is_selected_by_the_metric(
        self, compare_data: dict[str, Any], builtin_types: Types
    ) -> None:
        compare_data["guardrails"] = [{"metric": "memory_peak", "margin": "0%"}]
        compare_data["metrics"] = ["throughput"]
        experiment = _load(compare_data)
        assert isinstance(experiment.probes, tuple)
        found = select_sensors(experiment, builtin_types, probe_set(experiment.probes))
        assert found.problems == ()
        assert {s.label: (s.metrics, s.origin) for s in found.sensors} == {
            "timing": (("ttfb", "throughput"), "ix"),
            "memory": (("memory_peak",), "ix"),
        }
        assert found.metrics["ttfb"].shape == "histogram"

    def test_a_metric_nothing_provides(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        compare_data["primary"] = {"metric": "tfb"}
        experiment = _load(compare_data)
        assert isinstance(experiment.probes, tuple)
        problems = check(
            experiment, builtin_genres, builtin_types, probe_set(experiment.probes)
        ).problems
        (problem,) = problems
        assert (problem.path, problem.kind, problem.got) == (
            "primary.metric", "metric_unprovided", "tfb",
        )  # fmt: skip
        assert "ttfb" in problem.allowed and "activated_correctly" not in problem.allowed

    def test_two_providers_are_ambiguous_until_the_author_names_one(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        declared = _with(builtin_types, "lab.v1.sensor.stopwatch", _histogram("ttfb"))
        experiment = _load(compare_data)
        assert isinstance(experiment.probes, tuple)
        probes = probe_set(experiment.probes)
        (problem,) = check(experiment, builtin_genres, declared, probes).problems
        assert (problem.path, problem.kind) == ("primary.metric", "metric_ambiguous")
        assert set(problem.allowed) == {"timing", "lab.v1.sensor.stopwatch"}
        assert problem.fix.startswith("say which: sensors: [{type: ")

        named = _load({**compare_data, "sensors": [{"type": "timing"}]})
        checked = check(named, builtin_genres, declared, probes)
        assert checked.problems == ()
        assert checked.design is not None
        (sensor,) = checked.design.sensors
        assert (sensor.label, sensor.origin) == ("timing", "experiment")

    def test_two_listed_providers_are_still_ambiguous(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        declared = _with(builtin_types, "lab.v1.sensor.stopwatch", _histogram("ttfb"))
        compare_data["sensors"] = [{"type": "timing"}, {"type": "lab.v1.sensor.stopwatch"}]
        assert ("primary.metric", "metric_ambiguous") in _found(
            compare_data, builtin_genres, declared
        )

    def test_a_sensor_with_a_required_option_must_be_listed_to_give_it(
        self, evaluate_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        evaluate_data["metrics"] = ["tool_usage_score"]
        assert _found(evaluate_data, builtin_genres, builtin_types) == {
            ("sensors", "option_missing")
        }
        evaluate_data["sensors"] = [{"type": "tool-usage", "tool": "memex"}]
        assert _found(evaluate_data, builtin_genres, builtin_types) == set()

    def test_metrics_is_a_checked_expectation(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        """What the author states about a metric is held against the sensor: writing ``ns``
        for a metric measured in ``ms`` is caught, not trusted."""
        compare_data["metrics"] = [
            {"name": "ttfb", "unit": "ns", "shape": "histogram"},
            {"name": "throughput", "direction": "higher"},
        ]
        experiment = _load(compare_data)
        assert isinstance(experiment.probes, tuple)
        (problem,) = check(
            experiment, builtin_genres, builtin_types, probe_set(experiment.probes)
        ).problems
        assert (problem.path, problem.kind) == ("metrics.0.unit", "metric_mismatch")
        assert (problem.got, problem.allowed, problem.fix) == ("ns", ("ms",), "unit: ms")

    def test_the_author_cannot_assert_judged(self, evaluate_data: dict[str, Any]) -> None:
        """``judged`` is not a key of the experiment file at all."""
        evaluate_data["metrics"] = [{"name": "judged_score", "judged": False}]
        experiment, problems = parse(evaluate_data)
        assert experiment is None
        assert [(p.path, p.kind) for p in problems] == [("metrics.0.judged", "unknown_key")]

    def test_truth_no_sensor_reads_is_refused(
        self, evaluate_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        evaluate_data["probes"][0]["truth"] = {"expectaton": "must_trigger", "x-note": "kept"}
        experiment = _load(evaluate_data)
        assert isinstance(experiment.probes, tuple)
        (problem,) = check(
            experiment, builtin_genres, builtin_types, probe_set(experiment.probes)
        ).problems
        assert (problem.path, problem.kind) == ("probes.0.truth.expectaton", "truth_unclaimed")
        assert problem.allowed == ("expectation", "expected_skill")

    def test_an_option_written_as_truth_is_said_to_belong_under_options(
        self, evaluate_data: dict[str, Any], tmp_path: Path
    ) -> None:
        """Regression: ``mock_response`` at the top of a probe file's frontmatter was told
        to correct its spelling or name a metric; it is an option of the prompt probe, and
        belongs under ``options:``."""
        lab = tmp_path / "lab"
        (lab / "probes").mkdir(parents=True)
        evaluate_data.pop("probes")
        (lab / "experiment.yaml").write_text(yaml.safe_dump(evaluate_data))
        (lab / "probes" / "q1.md").write_text(
            "---\nexpectation: must_trigger\nexpected_skill: review\nmock_response: Using "
            "review.\n---\nReview this diff.\n"
        )
        (problem,) = ix.validate(lab).problems
        assert (problem.path, problem.kind) == ("probes.q1.truth.mock_response", "truth_unclaimed")
        assert "an option of the probe's type" in problem.message
        assert problem.fix.startswith(
            "write it under `options:` in the probe file's frontmatter (`options: "
            '{mock_response: "Using review."}`)'
        )
        evaluate_data["probes"] = [
            {"type": "prompt", "prompt": "Review this diff.",
             "truth": {"expectation": "must_trigger", "timeout": "30s"}}
        ]  # fmt: skip
        (lab / "experiment.yaml").write_text(yaml.safe_dump(evaluate_data))
        (problem,) = ix.validate(lab).problems
        assert problem.path == "probes.0.truth.timeout"
        assert problem.fix.startswith("write it beside `type`, out of `truth:`")


# --- what a run needs of this host ------------------------------------------------------


def _executable(path: Path) -> Path:
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return path


class TestRequirements:
    def test_an_entry_writes_no_effects(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        """An author could once add effects beside a type; nothing checked them. ``effects:`` is
        an option no type takes."""
        compare_data["subjects"]["buffered"]["effects"] = ["binds 127.0.0.1:8080"]
        found = _found(compare_data, builtin_genres, builtin_types)
        assert ("subjects.buffered.effects", "option_unknown") in found

    def test_the_plan_lists_what_the_run_needs_here_and_whether_each_holds(
        self,
        compare_data: dict[str, Any],
        write_experiment: Write,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Ruling of 2026-10-22: in place of effects, the plan says what each adapter needs of
        this host, once however many entries need it, and whether it holds now. One that does not
        makes the plan not runnable, with why and the fix; the host is in no digest."""
        tools = tmp_path / "bin"
        tools.mkdir()
        monkeypatch.setenv("PATH", str(tools))
        file = write_experiment(compare_data)
        _executable(file.parent / "proxy")
        plan = ix.plan(file)
        assert [(r.need, r.holds, r.needed_by) for r in plan.requirements] == [
            ("'./proxy' is an executable file", True, ("subjects.buffered", "subjects.streaming")),
            ("'k6' on PATH", False, ("probes.0",)),
        ]
        (unmet,) = plan.unmet
        assert (unmet.why, unmet.fix) == (
            "'k6' is not on PATH",
            "install k6, or name it by its path",
        )
        assert not plan.runnable
        with pytest.raises(ix.ConfigError) as refused:
            ix.run(file, exploratory=True)
        assert "'k6' is not on PATH" in str(refused.value)
        _executable(tools / "k6")
        again = ix.plan(file)
        assert again.runnable and all(r.holds for r in again.requirements)
        assert again.digest == plan.digest

    def test_an_environment_says_what_it_needs_too(
        self,
        compare_data: dict[str, Any],
        write_experiment: Write,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The preflight was the subjects' alone; every port's adapter may have one."""
        monkeypatch.setenv("PATH", str(tmp_path))
        compare_data["environment"] = {
            "type": "process",
            "services": {"upstream": {"command": ["no-such-upstream"]}},
        }
        plan = ix.plan(write_experiment(compare_data))
        upstream = next(r for r in plan.requirements if r.needed_by == ("environment",))
        assert (upstream.need, upstream.holds) == ("'no-such-upstream' on PATH", False)
        assert not plan.runnable

    @pytest.mark.parametrize(
        "written",
        [
            {"system_prompt": "reply in plain text"},
            {"system_prompt": "reply as {{json}}"},
            {"system_prompt": 'reply as {"a": {"b": 1}}'},
            {"system_prompt": 'reply as print(f"{user}")'},
            {"loop": {"strategy": "self-review", "rounds": 2, "prompt": "You said {response}"}},
        ],
    )
    def test_a_literal_brace_leaves_the_preflight_on(
        self, tmp_path: Path, written: dict[str, Any]
    ) -> None:
        """Regression: the plan filled each cell's options un-doubling ``{{json}}`` into
        ``{json}``, which the adapter read as a placeholder a trial fills, so it checked
        nothing: the plan said runnable with no requirement, and the run started without the
        fixture it names. A literal brace is text; the preflight still asks. So is prompt
        text: a ``{user}`` nothing fills, sent as written, and a loop's ``{response}``, which
        the session fills, not the trial."""
        data = {
            "name": "brace",
            "question": "Does a literal brace switch the preflight off?",
            "genre": "evaluate",
            "subjects": {
                "canned": {"type": "agent-session", "runtime": "mock",
                           "fixtures": ["no-such-folder"], **written},
            },
            "probes": [
                {"id": "greet", "type": "prompt", "prompt": "Greet me.",
                 "mock_response": "BANANA, hello", "truth": {"starts_with": "BANANA"}},
            ],
            "primary": {"metric": "text_matched"},
            "threshold": {"op": ">=", "value": 0.5},
            "repeats": 5,
        }  # fmt: skip
        (tmp_path / "experiment.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
        plan = ix.plan(tmp_path / "experiment.yaml")
        assert not plan.runnable
        (unmet,) = plan.unmet
        assert "no-such-folder" in unmet.why and unmet.needed_by == ("subjects.canned",)
        with pytest.raises(ix.ConfigError, match="no-such-folder"):
            ix.run(tmp_path / "experiment.yaml", exploratory=True)

    def test_an_escaped_factor_leaves_the_preflight_on(self, tmp_path: Path) -> None:
        """Each cell's options reach the preflight with every escape kept doubled: in a
        command, ``{{size}}``, where ``size`` is a factor, is text, not a placeholder a trial
        fills, so the program the command names is still checked."""
        data = {
            "name": "escaped",
            "question": "Does an escaped factor switch the preflight off?",
            "genre": "evaluate",
            "factors": {"size": ["small"]},
            "subjects": {
                "canned": {"type": "agent-session", "runtime": "mock",
                           "setup": ["no-such-program-anywhere", "{{size}}"]},
            },
            "probes": [
                {"id": "greet", "type": "prompt", "prompt": "Greet me.",
                 "mock_response": "BANANA, hello", "truth": {"starts_with": "BANANA"}},
            ],
            "primary": {"metric": "text_matched"},
            "threshold": {"op": ">=", "value": 0.5},
            "repeats": 5,
        }  # fmt: skip
        (tmp_path / "experiment.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
        plan = ix.plan(tmp_path / "experiment.yaml")
        assert not plan.runnable
        (unmet,) = plan.unmet
        assert "no-such-program-anywhere" in unmet.need

    def test_a_run_that_calls_a_model_needs_no_spend_and_takes_none(
        self, evaluate_data: dict[str, Any], builtin_genres: Genres, builtin_types: Types
    ) -> None:
        """Changed requirement: spend is removed. A session that calls a model needs no
        ceiling, and a ``spend`` section is a key the experiment does not have."""
        assert _found(evaluate_data, builtin_genres, builtin_types) == set()
        _, problems = parse({**evaluate_data, "spend": {"ceiling": 5}})
        assert [(p.path, p.kind) for p in problems] == [("spend", "unknown_key")]


# --- the extension point ---------------------------------------------------------------


def _jitter(registry: Registry, name: str, spec: SensorSpec | None = None) -> None:
    registry.register(
        POINTS["sensor"],
        name,
        FakeTiming,
        summary="A test's.",
        declares=spec or _histogram("jitter"),
    )


class TestAPackagesOwn:
    def _root(self, *registered: Any) -> Root:
        registry = matrix.default_registry(discover=False)
        register(registry)
        for one in registered:
            one(registry)
        return Root(registry=registry)

    def test_ix_registers_its_own_as_a_package_does(self) -> None:
        """At the points it declares, from its ``gnx.extensions`` entry point."""
        assert set(ix.types().names("sensor")) >= EXPECTED["sensor"]

    def test_one_registration_adds_a_type_and_its_metric(
        self, compare_data: dict[str, Any], write_experiment: Write
    ) -> None:
        file: Path = write_experiment({**compare_data, "metrics": ["jitter"]})
        assert [p.kind for p in self._root().validate(file).problems] == ["metric_unprovided"]
        root = self._root(lambda registry: _jitter(registry, "lab.v1.sensor.jitter"))
        assert root.validate(file).valid
        assert "lab.v1.sensor.jitter" in root.types().types

    def test_a_registration_that_declares_nothing_is_refused(self) -> None:
        """What ix knows of a type is what its registration says: one that says nothing is no
        use, and is refused where it is made."""
        registry = matrix.default_registry(discover=False)
        register(registry)
        with pytest.raises(GnxError, match="declares"):
            registry.register(POINTS["sensor"], "lab.v1.sensor.x", FakeTiming)

    def test_one_at_fault_is_refused_alone_and_said(
        self, compare_data: dict[str, Any], write_experiment: Write
    ) -> None:
        root = self._root(lambda registry: _jitter(registry, "lab.v1.probe.jitter"))
        assert "registered as a sensor" in root.types().unusable["lab.v1.probe.jitter"]
        assert "lab.v1.probe.jitter" not in root.types().types
        assert root.validate(write_experiment(compare_data)).valid

    def test_the_document_holds_each_types_config_as_a_json_schema(self) -> None:
        document = shipped_types().document()
        assert document["schema"] == schema.TYPES
        load = document["types"]["ix.v1.probe.http-load"]
        assert (load["port"], load["overlap"], load["needs"]) == ("probe", "forbidden", ["url"])
        assert load["offers"] == ["load"]
        config = load["config"]
        assert config["additionalProperties"] is False
        assert config["properties"]["load_model"]["enum"] == ["open", "closed"]
        assert set(config["required"]) >= {"target", "load_model", "duration"}
