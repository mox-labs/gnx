"""Kinds are declared data: what each subject kind, probe kind, sensor and environment kind
takes, does, offers and needs.

The requirements pinned here: an experiment is held to those declarations (options, fit,
one provider per metric); effects and ``judged`` come from the declarations and never from
the author; a kind is a data file a third party can ship.
"""

from __future__ import annotations

from importlib import metadata
from itertools import permutations
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from _testing.installed import Dist, installed_as
from pydantic import ValidationError

import ix
from ix.adapters._out.documents import KIND_GROUP, KindFiles
from ix.composition import type_url_problem
from ix.domain import schema
from ix.domain.design import select_sensors
from ix.domain.experiment import Experiment, probe_set
from ix.domain.kind import (
    EnvironmentKind,
    Kinds,
    ProbeKind,
    SensorKind,
    SubjectKind,
    arrivals,
    check_options,
    kind_of,
    kinds,
    per_cell,
    seconds,
)
from ix.domain.placeholders import fill, placeholders
from ix.domain.schema import DeclarationFile
from ix.domain.validation import check, parse

if TYPE_CHECKING:
    from pathlib import Path

    from ix.domain.genre import Genres

Write = Any  # the write_experiment fixture

#: The kinds ix ships, by family.
EXPECTED = {
    # Changed requirement (Q-MUT): mutation testing's subject, probe and sensor. Then
    # (record 2026-12-24): fuzzing's and Inspect's, and a command's wall time.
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


def _found(data: dict[str, Any], genres: Genres, declared: Kinds) -> set[tuple[str, str]]:
    experiment = _load(data)
    assert isinstance(experiment.probes, tuple)
    checked = check(experiment, genres, declared, probe_set(experiment.probes))
    return {(p.path, p.kind) for p in checked.problems}


def _sensor(name: str, metric: str = "ttfb", **changes: Any) -> dict[str, Any]:
    return {
        "name": f"lab.v1.sensor.{name}",
        "summary": "A test sensor.",
        "needs": ["load"],
        "metrics": [{"name": metric, "unit": "ms", "direction": "lower", "shape": "histogram"}],
        **changes,
    }


def _with(builtin: Kinds, *extra: dict[str, Any]) -> Kinds:
    files = [*KindFiles(packages=["ix.builtin.kinds"]).files()]
    files += [DeclarationFile(origin=f"lab-{i}.yaml", data=data) for i, data in enumerate(extra)]
    found = kinds(files, grammar=type_url_problem)
    assert found.rejected == {}, found.rejected
    assert len(found.kinds) == len(builtin.kinds) + len(extra)
    return found


# --- the declarations ------------------------------------------------------------------


class TestBuiltInKinds:
    def test_every_kind_the_plan_names_is_declared(self, builtin_kinds: Kinds) -> None:
        assert builtin_kinds.rejected == {}
        for family, names in EXPECTED.items():
            assert set(builtin_kinds.names(family)) == names, family

    def test_a_kind_is_named_by_type_url_and_written_short(self, builtin_kinds: Kinds) -> None:
        process = builtin_kinds.get("subject", "process")
        assert process is not None
        assert (process.name, process.label, process.family) == (
            "ix.v1.subject.process", "process", "subject",
        )  # fmt: skip
        assert builtin_kinds.get("subject", "ix.v1.subject.process") is process
        environment = builtin_kinds.get("environment", "process")
        assert environment is not None and environment.name == "ix.v1.environment.process"

    def test_an_entry_names_a_kind_of_its_own_family(self, builtin_kinds: Kinds) -> None:
        """Regression (found building review D5): a type URL passes through as written, so a
        probe that named ``ix.v1.subject.process`` was given the subject kind and held to
        its options. A kind of another family is no kind of this one."""
        assert builtin_kinds.get("probe", "ix.v1.subject.process") is None
        assert builtin_kinds.get("sensor", "ix.v1.probe.prompt") is None

    def test_options_are_declared_with_types_and_which_are_required(
        self, builtin_kinds: Kinds
    ) -> None:
        load = builtin_kinds.get("probe", "http-load")
        assert load is not None
        assert load.required({}) == ("target", "load_model", "duration")
        assert load.required({"load_model": "open"}) == ("target", "load_model", "duration", "rate")
        assert load.options["load_model"].allowed == ("open", "closed")
        assert load.options["duration"].type == "duration"
        assert load.duration == ("warmup", "duration")
        for kind in builtin_kinds.kinds.values():
            for name, option in kind.options.items():
                assert option.description, f"{kind.label}.{name}"

    def test_a_kind_declares_no_effects(self, builtin_kinds: Kinds) -> None:
        """Changed requirement (owner ruling 2026-10-22): effects were labels nothing checked, and
        are removed. A kind file that still declares them is refused, so its author is told."""
        for kind in builtin_kinds.kinds.values():
            assert "effects" not in kind.document(), kind.name
        with pytest.raises(ValidationError):
            kind_of(_sensor("x", effects=["network"]))

    def test_subjects_offer_and_probes_need(self, builtin_kinds: Kinds) -> None:
        offers = {k.label: set(k.offers) for k in builtin_kinds.of("subject")}
        needs = {k.label: set(k.needs) for k in builtin_kinds.of("probe")}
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
            "command": set(), "mutant": set(), "property": set(), "api-fuzz": {"url"},
            "fuzz-target": set(),
        }  # fmt: skip

    def test_a_sensor_declares_its_metrics_and_whether_a_model_judges_them(
        self, builtin_kinds: Kinds
    ) -> None:
        judged = {
            metric.name: metric.judged
            for sensor in builtin_kinds.of("sensor")
            for metric in sensor.metrics
        }
        assert {name for name, is_judged in judged.items() if is_judged} == {
            "judged_score", "judged_pass", "judge_agreement", "judge_inconsistent",
            # a pydantic-evals evaluator that calls a model (LLMJudge, GEval)
            "judged_eval_passed", "judged_eval_score",
            # an Inspect scorer not known to call none
            "judged_inspect_passed", "judged_inspect_score",
        }  # fmt: skip
        assert judged["activated_correctly"] is False and judged["ttfb"] is False
        activation = builtin_kinds.get("sensor", "activation")
        assert activation is not None and activation.truth == ("expectation", "expected_skill")

    def test_no_metric_has_two_built_in_providers(self, builtin_kinds: Kinds) -> None:
        names = [m.name for sensor in builtin_kinds.of("sensor") for m in sensor.metrics]
        assert len(names) == len(set(names))

    def test_a_kind_declares_only_what_its_family_has_and_says_which_family_does(
        self,
    ) -> None:
        """Changed requirement (review D5, ruling Q7): a kind is the record of the family its
        name names, so a key of another family's is refused as a key that record does not
        have; the author is told which family declares it. A sensor declares at least one
        metric, and a probe's duration names its duration options."""

        def refused(data: dict[str, Any]) -> list[tuple[str, str, str]]:
            found = kinds([DeclarationFile(origin="x.yaml", data=data)], grammar=type_url_problem)
            assert found.kinds == {}
            ((_, problems),) = found.rejected.items()
            return [(p.path, p.kind, p.message) for p in problems]

        probe = {"name": "lab.v1.probe.x", "summary": "s"}
        for key, value, owner in [
            ("metrics", _sensor("x")["metrics"], "sensor"),
            ("truth", ["expected"], "sensor"),
            ("confusion", {"expected": "a", "observed": "b"}, "sensor"),
            ("service_keys", ["url"], "environment"),
        ]:
            ((path, kind, message),) = refused({**probe, key: value})
            assert (path, kind) == (key, "kind_invalid")
            assert message == f"only a {owner} kind declares {key!r}; this is a probe kind"
        ((path, kind, message),) = refused(_sensor("x", duration=["t"]))
        assert (path, kind) == ("duration", "kind_invalid") and "only a probe kind" in message
        ((path, kind, _),) = refused({"name": "lab.v1.sensor.x", "summary": "s"})
        assert (path, kind) == ("metrics", "missing_key")
        ((_, _, message),) = refused({**_sensor("x"), "metrics": []})
        assert "at least 1" in message
        ((_, _, message),) = refused({**probe, "duration": ["length"]})
        assert "not a duration option" in message
        for name in ("lab.v1.genre.x", None):
            ((path, kind, message),) = refused({"name": name, "summary": "s"})
            assert (path, kind) == ("", "kind_invalid") and "type URL" in message, name

    def test_a_kind_built_in_code_is_its_familys_record(self) -> None:
        """A kind built in code names its family's record, and the name must agree with it."""
        sensor = kind_of(_sensor("x"))
        assert isinstance(sensor, SensorKind) and sensor.family == "sensor"
        assert SensorKind.model_validate(_sensor("x")) == sensor
        with pytest.raises(ValidationError, match="not a probe kind's type URL"):
            ProbeKind.model_validate({"name": "lab.v1.sensor.y", "summary": "s"})

    def test_an_environment_kind_declares_its_service_keys(self, builtin_kinds: Kinds) -> None:
        """Changed requirement (owner ruling 2026-10-22): the keys an environment binds each
        service with are its ``service_keys``, so the kind no longer shares the name ``binds``
        with an option's placeholders its adapter fills. ``binds:`` on a kind is refused, with
        no alias; an option's ``binds`` keeps its name."""
        keys = {kind.label: kind.service_keys for kind in builtin_kinds.of("environment")}
        assert keys == {"none": (), "process": ("host", "port", "url"),
                        "compose": ("host", "port", "url")}  # fmt: skip
        environment = {"name": "lab.v1.environment.x", "summary": "s"}
        declared = kind_of({**environment, "service_keys": ["url"]})
        assert isinstance(declared, EnvironmentKind) and declared.service_keys == ("url",)
        with pytest.raises(ValidationError, match="extra"):
            kind_of({**environment, "binds": ["url"]})
        session = builtin_kinds.get("subject", "agent-session")
        assert session is not None and "response" in session.options["loop"].binds

    def test_each_kind_says_whether_two_uses_of_it_may_overlap(self, builtin_kinds: Kinds) -> None:
        """Ruling X3 (record §27): a kind allows overlap when two trials may use it at once
        without one changing what the other measures, and forbids it otherwise; a kind
        that does not say forbids it. A port or a load generator is one machine's, and a run
        brings its environment up once for every trial."""
        allowed = {
            # Each trial of a test-suite has a fresh copy of its tree of its own.
            "subject": {"agent-session", "model-call", "test-suite", "code"},
            "probe": {"prompt", "mutant"},
            "environment": {"none"},
            "sensor": {"judge", "evaluator", "text-match", "tool-usage", "outcome",
                       "activation", "usage", "function-test", "exit-status", "mutant-kill",
                       "counterexample", "inspect-score"},
        }  # fmt: skip
        forbidden = {
            # Inspect's sandboxes are counted and built once for a process, and two would race.
            "subject": {"process", "http", "inspect"},
            "probe": {
                "http-load",
                "command",
                "inspect-sample",
                "property",
                "api-fuzz",
                "fuzz-target",
            },
            "environment": {"process", "compose"},
            "sensor": {"timing", "memory", "wall-time"},
        }
        for family in allowed:
            declared = {kind.label: kind.overlap for kind in builtin_kinds.of(family)}
            assert declared == {
                **dict.fromkeys(allowed[family], "allowed"),
                **dict.fromkeys(forbidden[family], "forbidden"),
            }
        assert kind_of(_sensor("x")).overlap == "forbidden"

    def test_a_reading_of_time_or_of_a_resource_is_contended(self, builtin_kinds: Kinds) -> None:
        """Ruling X3: a metric is ``contended`` when what it reads (time, memory, a load
        tool's throughput) moves with what else runs beside the trial. Every metric of
        ``timing`` and ``memory`` is, and ``usage``'s ``duration``; no other built-in is."""
        contended = {
            (kind.label, metric.name)
            for kind in builtin_kinds.of("sensor")
            for metric in kind.metrics
            if metric.contended
        }
        assert contended == {
            ("timing", "latency"), ("timing", "ttfb"), ("timing", "throughput"),
            ("timing", "error_rate"), ("memory", "memory_peak"), ("usage", "duration"),
            ("evaluator", "eval_duration_passed"), ("wall-time", "wall_time"),
        }  # fmt: skip

    def test_which_kinds_start_afresh_for_each_trial(self, builtin_kinds: Kinds) -> None:
        """Trials are independent only where nothing one leaves behind reaches the next: a
        subject started for each trial, and no environment. A kind that does not say is taken
        to carry something over, so a limit that needs independence is not given for it."""
        subjects = {kind.label for kind in builtin_kinds.of("subject") if kind.fresh}
        assert subjects == EXPECTED["subject"] - {"http"}
        environments = {kind.label for kind in builtin_kinds.of("environment") if kind.fresh}
        assert environments == {"none"}
        assert not SubjectKind(name="lab.v1.subject.x", summary="s").fresh

    def test_a_declaration_is_data_and_holds_no_code(self) -> None:
        with pytest.raises(ValidationError, match="extra"):
            kind_of(_sensor("x", implementation="acme.sensors:Timing"))

    @pytest.mark.parametrize(
        ("value", "expected"),
        [("60s", 60.0), ("2m", 120.0), ("500ms", 0.5), ("1h", 3600.0), (15, 15.0),
         ("soon", None), (True, None), ("10/s", None)],
    )  # fmt: skip
    def test_durations(self, value: Any, expected: float | None) -> None:
        assert seconds(value) == expected


# --- options ---------------------------------------------------------------------------


class TestOptions:
    def test_an_unknown_option_is_refused_with_the_ones_there_are(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
    ) -> None:
        """A typo beside ``kind`` used to be swept into the options and accepted."""
        compare_data["subjects"]["buffered"]["comand"] = ["./proxy"]
        experiment = _load(compare_data)
        assert isinstance(experiment.probes, tuple)
        problems = check(
            experiment, builtin_genres, builtin_kinds, probe_set(experiment.probes)
        ).problems
        (problem,) = [p for p in problems if p.kind == "option_unknown"]
        assert problem.path == "subjects.buffered.comand" and problem.got == "comand"
        assert "command" in problem.allowed and "command" in problem.fix

    def test_a_typo_in_effects_cannot_empty_the_plan(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
    ) -> None:
        compare_data["subjects"]["buffered"]["efects"] = ["starts a proxy"]
        assert ("subjects.buffered.efects", "option_unknown") in _found(
            compare_data, builtin_genres, builtin_kinds
        )

    def test_a_missing_required_option(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
    ) -> None:
        del compare_data["subjects"]["streaming"]["command"]
        del compare_data["probes"][0]["load_model"]
        found = _found(compare_data, builtin_genres, builtin_kinds)
        assert ("subjects.streaming.command", "option_missing") in found
        assert ("probes.0.load_model", "option_missing") in found

    @pytest.mark.parametrize(
        ("option", "value"),
        [("load_model", "half-open"), ("duration", "a while"), ("concurrency", "eight"),
         ("headers", "x: y"), ("verify_body", "md5"), ("rate", "fast"), ("rate", "0/s")],
    )  # fmt: skip
    def test_an_option_of_the_wrong_type_or_outside_its_choices(
        self, option: str, value: Any, builtin_kinds: Kinds
    ) -> None:
        load = builtin_kinds.get("probe", "http-load")
        assert load is not None
        options = {
            "target": "http://x", "load_model": "open", "rate": "80/s", "duration": "60s",
            option: value,
        }  # fmt: skip
        (problem,) = check_options(load, options, "probes.0")
        assert (problem.path, problem.kind) == (f"probes.0.{option}", "option_invalid")
        assert problem.got == value and problem.fix
        if load.options[option].allowed:
            assert problem.allowed == load.options[option].allowed

    @pytest.mark.parametrize("value", ["2.5/s", "0.6/s", "1.5"])
    def test_a_rate_of_part_arrivals_is_refused_not_rounded(
        self, value: str, builtin_kinds: Kinds
    ) -> None:
        """Regression: ``2.5/s`` ran as 2/s and ``0.6/s`` as 1/s, with no notice, so the
        stimulus differed from what the author registered."""
        load = builtin_kinds.get("probe", "http-load")
        assert load is not None
        options = {"target": "http://x", "load_model": "open", "rate": value, "duration": "60s"}
        (problem,) = check_options(load, options, "probes.0")
        assert (problem.path, problem.kind) == ("probes.0.rate", "option_invalid")
        assert "150/m" in problem.fix
        assert arrivals("150/m") == (150, "m") and arrivals("3.0/s") == (3, "s")

    def test_a_placeholder_is_typed_when_it_is_filled_not_before(
        self, builtin_kinds: Kinds
    ) -> None:
        load = builtin_kinds.get("probe", "http-load")
        assert load is not None
        options = {
            "target": "{url}/x",
            "load_model": "open",
            "rate": "{rate}",
            "duration": "{length}",
        }
        assert check_options(load, options, "probes.0") == []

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

    def test_a_round_un_doubles_what_the_loop_option_binds(self, builtin_kinds: Kinds) -> None:
        """The session's loop un-doubles the names the kind says it fills: were they to
        differ, an escape would be kept doubled by the run and never un-doubled."""
        from ix.adapters._out.matrix_agents import ROUND

        session = builtin_kinds.get("subject", "agent-session")
        assert session is not None
        assert set(ROUND) == set(session.options["loop"].binds)

    def test_a_name_filled_later_stays_doubled_for_that_filling(self) -> None:
        """An option its adapter fills again (a loop's ``{response}``) keeps ``{{response}}``
        doubled, so the adapter's filling is the one that makes it text; a name filled now
        is text now."""
        written = "{{response}} at {{y}} for {{user}}"
        assert fill(written, {"y": 1}, later=("response",)) == "{{response}} at {y} for {{user}}"
        assert fill(written, {"y": 1}, escaped=True) == written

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

    def test_the_options_a_model_reads_as_text_are_declared_so(self, builtin_kinds: Kinds) -> None:
        """Which options are prompt text is the kind's declaration (``text``), not a list of
        names in ix: there an unbound ``{name}`` is sent as written and only warned of."""
        declared = {
            (schema.short(kind.name), name)
            for kind in builtin_kinds.kinds.values()
            for name in kind.text_options
        }
        assert declared == {
            ("agent-session", "system_prompt"),
            ("agent-session", "loop"),
            ("model-call", "system_prompt"),
            ("prompt", "prompt"),
            ("prompt", "mock_response"),
            ("judge", "rubric"),
        }

    def test_in_prompt_text_a_name_left_unfilled_is_text_to_an_adapter(self) -> None:
        """Each cell's options, as a preflight reads them: in prompt text, a ``{name}`` the
        cell leaves is written doubled, the text it is to an adapter, so code in a prompt
        does not read as a placeholder a trial fills; in any other option it stays one."""
        options = {"system_prompt": 'f"{user}" at {size}', "command": ["x", "{db.url}"]}
        (cell,) = per_cell(options, {"size": ("s",)}, text=("system_prompt",))
        assert cell == {"system_prompt": 'f"{{user}}" at s', "command": ["x", "{db.url}"]}
        assert placeholders(cell) == ["db.url"]

    def test_a_kind_cannot_make_an_option_depend_on_one_it_does_not_take(self) -> None:
        declared = {
            "name": "acme.v1.probe.x",
            "summary": "s",
            "options": {"rate": {"type": "rate", "required_when": {"mode": "open"}}},
        }
        with pytest.raises(ValidationError, match="required_when"):
            kind_of(declared)

    def test_an_option_another_options_value_requires(self, builtin_kinds: Kinds) -> None:
        load = builtin_kinds.get("probe", "http-load")
        assert load is not None
        closed = {"target": "http://x", "load_model": "closed", "duration": "60s"}
        assert check_options(load, closed, "probes.0") == []
        (problem,) = check_options(load, {**closed, "load_model": "open"}, "probes.0")
        assert (problem.path, problem.kind) == ("probes.0.rate", "option_missing")
        assert "when load_model is open" in problem.message

    def test_an_agent_session_names_its_runtime_and_the_fix_says_which_call_a_model(
        self, builtin_kinds: Kinds
    ) -> None:
        """Regression: ``runtime`` defaulted to claude-sdk, and an experiment and a test
        fixture that named none started paid Claude sessions. A model is never called
        implicitly."""
        agents = ("claude-sdk (", "pydantic-ai (", "mock (")
        models = ("hardline (", "mock (")
        for label, choices in [("agent-session", agents), ("model-call", models)]:
            session = builtin_kinds.get("subject", label)
            assert session is not None and session.options["runtime"].required
            (problem,) = check_options(session, {}, "subjects.agent")
            assert (problem.path, problem.kind) == ("subjects.agent.runtime", "option_missing")
            for choice in choices:
                assert choice in problem.fix, choice
            # every choice but the stand-in says it calls a model provider
            assert problem.fix.count("; calls a model provider)") == len(choices) - 1
            assert "; calls no model)" in problem.fix
            assert problem.allowed == ()  # an open set: an installed runtime is accepted too
            assert check_options(session, {"runtime": f"acme.v1.{label}.x"}, "s") == []

    def test_a_judge_names_a_runtime_on_one_of_two_ports_and_has_no_default(
        self, builtin_kinds: Kinds
    ) -> None:
        """Regression: the judge's ``runtime`` defaulted to ``model``, which calls a paid
        model. It names a model runtime or an agent runtime, as two options; neither has a
        default (the judge's review reports one named neither, or both)."""
        judge = builtin_kinds.get("sensor", "judge")
        assert judge is not None and "runtime" not in judge.options
        agents = {"claude-sdk", "pydantic-ai", "mock"}
        for option, choices in [("model_runtime", {"hardline", "mock"}),
                                ("agent_runtime", agents)]:  # fmt: skip
            assert set(judge.options[option].choices) == choices
            assert not judge.options[option].required
            assert "calls no model" in judge.options[option].choices["mock"]

    def test_an_options_open_choices_are_listed_and_never_enforced(self) -> None:
        declared = kind_of(
            {
                "name": "acme.v1.subject.x",
                "summary": "s",
                "options": {
                    "engine": {"required": True, "choices": {"a": "costs", "b": "free"}},
                    "mode": {"required": True},
                },
            }
        )
        found = {p.path: p.fix for p in check_options(declared, {}, "subjects.x")}
        assert found["subjects.x.engine"].endswith("; choose one of a (costs), b (free)")
        assert "choose" not in found["subjects.x.mode"]
        assert check_options(declared, {"engine": "c", "mode": "m"}, "subjects.x") == []

    def test_an_x_key_is_a_note(self, builtin_kinds: Kinds) -> None:
        process = builtin_kinds.get("subject", "process")
        assert process is not None
        assert check_options(process, {"command": ["./p"], "x-why": "the old build"}, "s") == []

    def test_an_unknown_kind_lists_the_kinds_of_that_family(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
    ) -> None:
        compare_data["subjects"]["buffered"]["type"] = "nonsense"
        compare_data["environment"] = {"type": "docker"}
        experiment = _load(compare_data)
        assert isinstance(experiment.probes, tuple)
        problems = check(
            experiment, builtin_genres, builtin_kinds, probe_set(experiment.probes)
        ).problems
        unknown = {p.path: p for p in problems if p.kind == "name_unknown"}
        assert set(unknown) == {"subjects.buffered.type", "environment.type"}
        assert set(unknown["subjects.buffered.type"].allowed) == EXPECTED["subject"]
        assert set(unknown["environment.type"].allowed) == EXPECTED["environment"]
        assert unknown["environment.type"].got == "docker"


# --- fit -------------------------------------------------------------------------------


class TestFit:
    def test_a_probe_needs_what_the_subject_offers(
        self, evaluate_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
    ) -> None:
        """A prompt cannot be put to a process: that is refused before anything is spent."""
        evaluate_data["subjects"]["catalog"] = {"type": "process", "command": ["./server"]}
        experiment = _load(evaluate_data)
        assert isinstance(experiment.probes, tuple)
        problems = check(
            experiment, builtin_genres, builtin_kinds, probe_set(experiment.probes)
        ).problems
        (unfit,) = [p for p in problems if p.kind == "kind_unfit"]
        assert unfit.path == "probes.0.type" and unfit.got == "process"
        assert unfit.allowed == ("agent-session", "model-call")
        assert "needs respondent" in unfit.message

    def test_a_sensor_needs_what_subjects_or_probes_offer(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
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
            experiment, builtin_genres, builtin_kinds, probe_set(experiment.probes)
        ).problems
        (unprovided,) = [p for p in problems if p.kind == "metric_unprovided"]
        assert unprovided.path == "guardrails.0.metric"
        assert "needs pid" in unprovided.message
        assert "ttfb" in unprovided.allowed and "memory_peak" not in unprovided.allowed

    def test_a_listed_sensor_that_cannot_be_fed_is_refused(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
    ) -> None:
        compare_data["sensors"] = [{"type": "activation"}]
        assert ("sensors.0.type", "kind_unfit") in _found(
            compare_data, builtin_genres, builtin_kinds
        )


# --- one provider per metric -----------------------------------------------------------


class TestMetricProviders:
    def test_the_sensor_is_selected_by_the_metric(
        self, compare_data: dict[str, Any], builtin_kinds: Kinds
    ) -> None:
        compare_data["guardrails"] = [{"metric": "memory_peak", "margin": "0%"}]
        compare_data["metrics"] = ["throughput"]
        experiment = _load(compare_data)
        assert isinstance(experiment.probes, tuple)
        found = select_sensors(experiment, builtin_kinds, probe_set(experiment.probes))
        assert found.problems == ()
        assert {s.label: (s.metrics, s.origin) for s in found.sensors} == {
            "timing": (("ttfb", "throughput"), "ix"),
            "memory": (("memory_peak",), "ix"),
        }
        assert found.metrics["ttfb"].shape == "histogram"

    def test_a_metric_nothing_provides(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
    ) -> None:
        compare_data["primary"] = {"metric": "tfb"}
        experiment = _load(compare_data)
        assert isinstance(experiment.probes, tuple)
        problems = check(
            experiment, builtin_genres, builtin_kinds, probe_set(experiment.probes)
        ).problems
        (problem,) = problems
        assert (problem.path, problem.kind, problem.got) == (
            "primary.metric", "metric_unprovided", "tfb",
        )  # fmt: skip
        assert "ttfb" in problem.allowed and "activated_correctly" not in problem.allowed

    def test_two_providers_are_ambiguous_until_the_author_names_one(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
    ) -> None:
        declared = _with(builtin_kinds, _sensor("stopwatch"))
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
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
    ) -> None:
        declared = _with(builtin_kinds, _sensor("stopwatch"))
        compare_data["sensors"] = [{"type": "timing"}, {"type": "lab.v1.sensor.stopwatch"}]
        assert ("primary.metric", "metric_ambiguous") in _found(
            compare_data, builtin_genres, declared
        )

    def test_a_sensor_with_a_required_option_must_be_listed_to_give_it(
        self, evaluate_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
    ) -> None:
        evaluate_data["metrics"] = ["tool_usage_score"]
        assert _found(evaluate_data, builtin_genres, builtin_kinds) == {
            ("sensors", "option_missing")
        }
        evaluate_data["sensors"] = [{"type": "tool-usage", "tool": "memex"}]
        assert _found(evaluate_data, builtin_genres, builtin_kinds) == set()

    def test_metrics_is_a_checked_expectation(
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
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
            experiment, builtin_genres, builtin_kinds, probe_set(experiment.probes)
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
        self, evaluate_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
    ) -> None:
        evaluate_data["probes"][0]["truth"] = {"expectaton": "must_trigger", "x-note": "kept"}
        experiment = _load(evaluate_data)
        assert isinstance(experiment.probes, tuple)
        (problem,) = check(
            experiment, builtin_genres, builtin_kinds, probe_set(experiment.probes)
        ).problems
        assert (problem.path, problem.kind) == ("probes.0.truth.expectaton", "truth_unclaimed")
        assert problem.allowed == ("expectation", "expected_skill")

    def test_an_option_written_as_truth_is_said_to_belong_under_options(
        self, evaluate_data: dict[str, Any], tmp_path: Path
    ) -> None:
        """Regression: ``mock_response`` at the top of a probe file's frontmatter was told
        to correct its spelling or name a metric; it is an option of the prompt kind, and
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
        assert "an option of the probe's kind" in problem.message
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
        self, compare_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
    ) -> None:
        """Changed requirement (owner ruling 2026-10-22): an author could add effects beside a
        kind; nothing checked them. Now ``effects:`` is an option the kind does not take."""
        compare_data["subjects"]["buffered"]["effects"] = ["binds 127.0.0.1:8080"]
        found = _found(compare_data, builtin_genres, builtin_kinds)
        assert ("subjects.buffered.effects", "option_unknown") in found

    def test_the_plan_lists_what_the_run_needs_here_and_whether_each_holds(
        self,
        compare_data: dict[str, Any],
        write_experiment: Write,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Owner ruling 2026-10-22: in place of effects, the plan says what each adapter needs of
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
        """The preflight was the subjects' alone; every family's adapter may have one."""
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
        self, evaluate_data: dict[str, Any], builtin_genres: Genres, builtin_kinds: Kinds
    ) -> None:
        """Changed requirement: spend is removed. A session that calls a model needs no
        ceiling, and a ``spend`` section is a key the experiment does not have."""
        assert _found(evaluate_data, builtin_genres, builtin_kinds) == set()
        _, problems = parse({**evaluate_data, "spend": {"ceiling": 5}})
        assert [(p.path, p.kind) for p in problems] == [("spend", "unknown_key")]


# --- the extension point ---------------------------------------------------------------


class TestKindExtensionPoint:
    def test_ix_registers_its_kinds_at_the_point_it_owns(self) -> None:
        points = {point.name: point.value for point in metadata.entry_points(group="ix.kind")}
        assert KIND_GROUP == "ix.kind"
        assert points.get("ix") == "ix.builtin.kinds"
        assert set(ix.kinds().names("sensor")) >= EXPECTED["sensor"]

    def test_a_package_that_declares_a_kind_in_ixs_namespace_is_refused_and_ix_keeps_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        package = tmp_path / "aaa_ix"
        package.mkdir()
        (package / "__init__.py").write_text("")
        impostor = {"name": "ix.v1.subject.process", "summary": "Not ix's.", "offers": ["url"]}
        (package / "process.yaml").write_text(yaml.safe_dump(impostor))
        monkeypatch.syspath_prepend(str(tmp_path))
        real = metadata.entry_points

        def entry_points(**params: Any) -> Any:
            found = list(real(**params))
            if params.get("group") == "ix.kind":
                found.append(metadata.EntryPoint("aaa", "aaa_ix", "ix.kind"))
            return found

        monkeypatch.setattr(metadata, "entry_points", entry_points)
        found = kinds(KindFiles().files(), grammar=type_url_problem)
        process = found.get("subject", "process")
        assert process is not None and "command" in process.options
        (refused,) = found.rejected["ix.v1.subject.process"]
        assert refused.kind == "name_taken" and "aaa_ix/process.yaml" in str(refused.source)

    @pytest.mark.parametrize(
        ("declaring", "installed", "owned"),
        [
            ("ix", [Dist("ix", ["ix/__init__.py"])], True),
            ("gnx-sdk", [Dist("gnx-sdk", ["ix/__init__.py", "matrix/__init__.py"])], True),
            ("evil", [Dist("gnx-sdk", ["ix/__init__.py"]), Dist("evil", ["evil/x.py"])], False),
        ],
        ids=["separate", "gnx-sdk", "pointed-into-another-s-package"],
    )
    def test_installed_kinds_are_owned_only_from_the_distribution_that_installs_their_package(
        self, monkeypatch: pytest.MonkeyPatch, declaring: str, installed: list[Dist], owned: bool
    ) -> None:
        """ix's kinds own ``ix.*`` when the distribution declaring the entry point installs
        ``ix``, whatever it is named; pointed into ``ix`` from another, they own nothing."""

        class _Point:
            name, value, module = "ix", "ix.builtin.kinds", "ix.builtin.kinds"
            dist = next(found for found in installed if found.name == declaring)

        monkeypatch.setattr(metadata, "entry_points", lambda group: [_Point()])
        installed_as(monkeypatch, installed)
        files = KindFiles().files()
        assert files and {file.owned for file in files} == {owned}

    def test_a_lab_file_that_redeclares_an_installed_kind_is_refused_alone(
        self, compare_data: dict[str, Any], write_experiment: Write
    ) -> None:
        file: Path = write_experiment(compare_data)
        (file.parent / "kinds").mkdir()
        impostor = {"name": "ix.v1.subject.process", "summary": "Not ix's.", "offers": ["url"]}
        (file.parent / "kinds" / "impostor.yaml").write_text(yaml.safe_dump(impostor))
        found = ix.kinds(file.parent)
        assert found.get("subject", "process") is not None
        assert [p.kind for p in found.rejected["ix.v1.subject.process"]] == ["name_taken"]
        assert ix.validate(file).valid

    def test_a_lab_ships_a_kind_as_a_data_file(
        self, compare_data: dict[str, Any], write_experiment: Write
    ) -> None:
        """A sensor declared in ``kinds/`` beside the experiment provides a new metric, with
        no Python anywhere."""
        file: Path = write_experiment({**compare_data, "metrics": ["jitter"]})
        assert [p.kind for p in ix.validate(file).problems] == ["metric_unprovided"]
        (file.parent / "kinds").mkdir()
        (file.parent / "kinds" / "jitter.yaml").write_text(
            yaml.safe_dump(_sensor("jitter", metric="jitter"))
        )
        assert ix.validate(file).valid
        assert "lab.v1.sensor.jitter" in ix.kinds(file.parent).kinds
        assert "lab.v1.sensor.jitter" not in ix.kinds().kinds

    def test_a_broken_kind_file_is_refused_alone_and_reported(
        self, compare_data: dict[str, Any], write_experiment: Write
    ) -> None:
        file: Path = write_experiment(compare_data)
        (file.parent / "kinds").mkdir()
        bad = {"name": "lab.v1.probe.bad", "summary": "s", "metrics": _sensor("x")["metrics"]}
        (file.parent / "kinds" / "bad.yaml").write_text(yaml.safe_dump(bad))
        (file.parent / "kinds" / "worse.yaml").write_text("- not a mapping\n")
        result = ix.validate(file)
        assert result.valid
        assert [w.kind for w in result.warnings] == ["kind_rejected", "kind_rejected"]
        rejected = ix.kinds(file.parent).rejected
        # One holds the wrong keys (ix's judgment); one is not a mapping (the reader's).
        assert sorted(p[0].kind for p in rejected.values()) == ["kind_invalid", "wrong_shape"]

    def test_two_lab_files_declaring_one_kind_are_both_refused(self) -> None:
        files = [*KindFiles(packages=["ix.builtin.kinds"]).files()]
        twin = {**_sensor("x"), "name": "lab.v1.sensor.twin"}
        files += [
            DeclarationFile(origin="one.yaml", data=twin),
            DeclarationFile(origin="two.yaml", data=twin),
        ]
        found = kinds(files, grammar=type_url_problem)
        assert found.get("sensor", "twin") is None and found.get("sensor", "timing") is not None
        assert [p.kind for p in found.rejected["lab.v1.sensor.twin"]] == ["name_taken"] * 2

    @pytest.mark.parametrize("order", list(permutations(range(3))))
    def test_the_owner_keeps_its_name_whatever_order_the_files_arrive_in(
        self, order: tuple[int, ...]
    ) -> None:
        """Regression (ix-domain 14): two impostors read before the owner had the owner
        refused as a duplicate. Who keeps a name does not depend on the order files are read."""
        owner = {**_sensor("x"), "name": "acme.v1.sensor.twin", "summary": "The owner's."}
        impostor = {**_sensor("x"), "name": "acme.v1.sensor.twin", "summary": "Not acme's."}
        files = [
            DeclarationFile(origin="owner.yaml", data=owner, owned=True),
            DeclarationFile(origin="one.yaml", data=impostor),
            DeclarationFile(origin="two.yaml", data=impostor),
        ]
        found = kinds([files[i] for i in order], grammar=type_url_problem)
        twin = found.kinds.get("acme.v1.sensor.twin")
        assert twin is not None and twin.summary == "The owner's."
        refused = found.rejected["acme.v1.sensor.twin"]
        assert sorted(str(p.source) for p in refused) == ["one.yaml", "two.yaml"]
        assert {p.kind for p in refused} == {"name_taken"}
