"""The adapters ix ships, each registered as a third party registers its own: at its port's
point, under its type URL, with its config, what it is built with, a sentence, and the spec of
its port. One registration is everything ix knows of a type before it is built.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ix.adapters._out.agent_sensors import (
    ActivationConfig,
    ActivationSensor,
    FunctionTestConfig,
    FunctionTestSensor,
    OutcomeConfig,
    OutcomeSensor,
    TextMatchConfig,
    TextMatchSensor,
    ToolUsageConfig,
    ToolUsageSensor,
    UsageSensor,
)
from ix.adapters._out.commands import (
    CommandConfig,
    CommandProbe,
    ExitStatusConfig,
    ExitStatusSensor,
    WallTimeSensor,
)
from ix.adapters._out.compose import ComposeConfig, ComposeEnvironment
from ix.adapters._out.environments import NoEnvironment, ProcessEnvironment, ProcessesConfig
from ix.adapters._out.evaluators import EvaluatorConfig, EvaluatorSensor
from ix.adapters._out.fuzz.campaigns import CodeConfig, CodeSubject, CounterexampleSensor
from ix.adapters._out.fuzz.hypothesis_tests import PropertyConfig, PropertyProbe
from ix.adapters._out.fuzz.libfuzzer import FuzzTargetConfig, FuzzTargetProbe
from ix.adapters._out.fuzz.schemathesis_api import ApiFuzzConfig, ApiFuzzProbe
from ix.adapters._out.inspect_samples import (
    InspectConfig,
    InspectSampleConfig,
    InspectSampleProbe,
    InspectScoreConfig,
    InspectScoreSensor,
    InspectSubject,
)
from ix.adapters._out.k6_load import K6Load, LoadConfig
from ix.adapters._out.matrix_agents import (
    AgentSessionSubject,
    PromptConfig,
    PromptProbe,
    SessionConfig,
)
from ix.adapters._out.matrix_calls import CallConfig, ModelCallSubject
from ix.adapters._out.matrix_judge import JudgeConfig, JudgeSensor
from ix.adapters._out.mutation.runner import SuiteConfig
from ix.adapters._out.mutation.suite import (
    MUTANT,
    TEST_SUITE,
    Mutant,
    MutantConfig,
    MutantKill,
    Outcome,
    TestSuite,
)
from ix.adapters._out.sensors import MemoryConfig, MemorySensor, TimingSensor
from ix.adapters._out.subjects import HttpConfig, HttpSubject, ProcessConfig, ProcessSubject
from ix.extension import (
    JUDGE_MODELS,
    LAUNCHER,
    MUTANT_SOURCES,
    POINTS,
    RUNTIMES,
    SESSIONS,
    Campaign,
    Confusion,
    EnvironmentSpec,
    InspectScores,
    Load,
    Metric,
    Output,
    ProbeSpec,
    Response,
    SensorSpec,
    SubjectSpec,
    Usage,
)

if TYPE_CHECKING:
    from gnx.registry import Registry


def register_adapters(registry: Registry) -> None:
    """Register each at ix's points, which are declared already."""
    # --- what a program or a service is reached by, loaded and timed with

    registry.register(
        POINTS["subject"],
        "ix.v1.subject.process",
        ProcessSubject,
        config=ProcessConfig,
        needs={LAUNCHER},
        summary="A program ix starts for each trial and stops after it.",
        declares=SubjectSpec(fresh=True, offers=("pid", "url")),
    )
    registry.register(
        POINTS["subject"],
        "ix.v1.subject.http",
        HttpSubject,
        config=HttpConfig,
        summary="An endpoint that is already running; ix only sends it requests.",
        declares=SubjectSpec(offers=("url", "headers")),
    )
    registry.register(
        POINTS["probe"],
        "ix.v1.probe.command",
        CommandProbe,
        config=CommandConfig,
        needs={LAUNCHER},
        summary="A command run once against the subject, as a check of it; its exit status and "
        "what it wrote are what is measured.",
        declares=ProbeSpec(offers=(Output,)),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.exit-status",
        ExitStatusSensor,
        config=ExitStatusConfig,
        summary="Whether the command a probe ran exited with the code that means success.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("output",),
            metrics=(
                Metric(
                    name="exited_ok",
                    direction="higher",
                    shape="boolean",
                    description="the command exited with code",
                ),
            ),
        ),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.wall-time",
        WallTimeSensor,
        summary="How long the command a probe ran took.",
        declares=SensorSpec(
            needs=("output",),
            metrics=(
                Metric(
                    name="wall_time",
                    unit="ms",
                    direction="lower",
                    shape="scalar",
                    contended=True,
                    description="from starting the command to its exit, its start-up included",
                ),
            ),
        ),
    )
    registry.register(
        POINTS["probe"],
        "ix.v1.probe.http-load",
        K6Load,
        config=LoadConfig,
        needs={LAUNCHER},
        summary="HTTP load against a URL for a fixed time, driven by a load tool.",
        declares=ProbeSpec(needs=("url",), offers=(Load,), duration=("warmup", "duration")),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.timing",
        TimingSensor,
        summary="Latency and throughput, read from what a load probe recorded.",
        declares=SensorSpec(
            needs=("load",),
            metrics=(
                Metric(
                    name="latency",
                    unit="ms",
                    direction="lower",
                    shape="histogram",
                    contended=True,
                    description="time from request sent to response complete",
                ),
                Metric(
                    name="ttfb",
                    unit="ms",
                    direction="lower",
                    shape="histogram",
                    contended=True,
                    description="time from request sent to first byte",
                ),
                Metric(
                    name="throughput",
                    unit="req/s",
                    direction="higher",
                    shape="scalar",
                    contended=True,
                    description="successfully answered requests per second",
                ),
                Metric(
                    name="error_rate",
                    unit="ratio",
                    direction="lower",
                    shape="count",
                    contended=True,
                    description="requests that failed (refused, broken, timed out or never "
                    "answered) and arrivals dropped, out of requests sent and arrivals dropped",
                ),
            ),
        ),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.memory",
        MemorySensor,
        config=MemoryConfig,
        summary="Peak resident memory of the subject's process group, sampled while the probe "
        "runs.",
        declares=SensorSpec(
            needs=("pid",),
            metrics=(
                Metric(
                    name="memory_peak",
                    unit="bytes",
                    direction="lower",
                    shape="scalar",
                    contended=True,
                    description="the highest resident memory sampled during the trial",
                ),
            ),
        ),
    )

    # --- agents and models, and what reads them

    registry.register(
        POINTS["subject"],
        "ix.v1.subject.agent-session",
        AgentSessionSubject,
        config=SessionConfig,
        needs={SESSIONS, RUNTIMES, LAUNCHER},
        summary="An agent on a matrix agent runtime; each trial is a fresh session in a working "
        "directory of its own.",
        declares=SubjectSpec(overlap="allowed", fresh=True, offers=("respondent", "workdir")),
    )
    registry.register(
        POINTS["probe"],
        "ix.v1.probe.prompt",
        PromptProbe,
        config=PromptConfig,
        needs={SESSIONS},
        summary="One prompt put to an agent session or a model call; what it said and did is what "
        "is measured.",
        declares=ProbeSpec(overlap="allowed", needs=("respondent",), offers=(Response, Usage)),
    )
    registry.register(
        POINTS["subject"],
        "ix.v1.subject.model-call",
        ModelCallSubject,
        config=CallConfig,
        needs={SESSIONS, RUNTIMES},
        summary="A model on a matrix model runtime; each trial is one call: no tools, turns or "
        "working directory, so sensors that read tool calls, and probes that collect files, do "
        "not apply.",
        declares=SubjectSpec(overlap="allowed", fresh=True, offers=("respondent",)),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.activation",
        ActivationSensor,
        config=ActivationConfig,
        summary="Whether the expected skill fired, or stayed quiet for a decoy; the report "
        "tabulates expected against fired.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("response",),
            metrics=(
                Metric(
                    name="activated_correctly",
                    direction="higher",
                    shape="boolean",
                    description="the skill fired when it should (expectation: must_trigger), "
                    "nothing fired when nothing should (should_not_trigger); acceptable always "
                    "passes",
                ),
            ),
            truth=("expectation", "expected_skill"),
            confusion=Confusion(expected="expected", observed="fired"),
        ),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.tool-usage",
        ToolUsageSensor,
        config=ToolUsageConfig,
        summary="Whether the agent used the expected tool with the expected command and "
        "arguments, called directly or through Bash.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("response",),
            metrics=(
                Metric(
                    name="tool_used_correctly",
                    direction="higher",
                    shape="boolean",
                    description="the tool was used with the expected command (arguments aside) "
                    "when it should be, and not used when it should not (expectation: "
                    "should_not_trigger)",
                ),
                Metric(
                    name="tool_usage_score",
                    unit="ratio",
                    direction="higher",
                    shape="scalar",
                    bounds=(0, 1),
                    description="1: the expected command and arguments; 0.5: the command with "
                    "other arguments; 0: neither, or the tool used when it should not be",
                ),
            ),
            truth=("expectation", "expected_command", "expected_args"),
            confusion=Confusion(expected="expected", observed="used"),
        ),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.function-test",
        FunctionTestSensor,
        config=FunctionTestConfig,
        needs={LAUNCHER},
        summary="Runs the probe's test cases against code from the response, or from a file the "
        "agent wrote, in a separate Python process.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("response",),
            metrics=(
                Metric(
                    name="tests_passed",
                    direction="higher",
                    shape="boolean",
                    description="the weighted score reached pass_at",
                ),
                Metric(
                    name="tests_pass_share",
                    unit="ratio",
                    direction="higher",
                    shape="count",
                    description="test cases that passed out of test cases run",
                ),
                Metric(
                    name="tests_score",
                    unit="ratio",
                    direction="higher",
                    shape="scalar",
                    bounds=(0, 1),
                    description="the share of the weight of the test cases that passed, each case "
                    "weighted by its tier",
                ),
            ),
            truth=("function_name", "test_cases", "tiers"),
        ),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.outcome",
        OutcomeSensor,
        config=OutcomeConfig,
        needs={LAUNCHER},
        summary="Grades the response with grader functions in a Python module the experiment "
        "owns, run in a separate process.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("response",),
            metrics=(
                Metric(
                    name="outcome_score",
                    unit="ratio",
                    direction="higher",
                    shape="scalar",
                    bounds=(0, 1),
                    description="the grader's score; without a grader, the share of "
                    "expected_facts the response contains",
                ),
                Metric(
                    name="outcome_passed",
                    direction="higher",
                    shape="boolean",
                    description="the score is above pass_above",
                ),
            ),
            truth=("grader", "expected_facts"),
        ),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.text-match",
        TextMatchSensor,
        config=TextMatchConfig,
        summary="Checks the reply's text against plain rules (starts with, ends with, contains, "
        "excludes, equals, matches a regular expression), no code of your own needed.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("response",),
            metrics=(
                Metric(
                    name="text_matched",
                    direction="higher",
                    shape="boolean",
                    description="every check given passed: the sensor's options apply to every "
                    "probe, and a check in a probe's truth replaces the option of the same name",
                ),
            ),
            truth=("starts_with", "ends_with", "contains", "excludes", "equals", "matches"),
        ),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.usage",
        UsageSensor,
        summary="What a session or a call consumed and how it ended, as its runtime reported it; "
        "what the runtime did not report is left out.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("usage",),
            metrics=(
                Metric(
                    name="tokens_total",
                    unit="tokens",
                    direction="lower",
                    shape="scalar",
                    description="input and output tokens of the session or call",
                ),
                Metric(
                    name="tokens_input",
                    unit="tokens",
                    direction="lower",
                    shape="scalar",
                    description="input tokens of the session or call",
                ),
                Metric(
                    name="tokens_output",
                    unit="tokens",
                    direction="lower",
                    shape="scalar",
                    description="output tokens of the session or call",
                ),
                Metric(
                    name="cost",
                    unit="USD",
                    direction="lower",
                    shape="scalar",
                    description="what the session cost, where the runtime reports it (claude-sdk "
                    "does; a model call does not)",
                ),
                Metric(
                    name="turns",
                    unit="turns",
                    direction="lower",
                    shape="scalar",
                    description="turns an agent session took",
                ),
                Metric(
                    name="tool_calls",
                    unit="calls",
                    direction="lower",
                    shape="scalar",
                    description="tool calls an agent made",
                ),
                Metric(
                    name="duration",
                    unit="ms",
                    direction="lower",
                    shape="scalar",
                    contended=True,
                    description="how long the session or call took, as the runtime timed it",
                ),
                Metric(
                    name="rounds",
                    unit="rounds",
                    direction="neither",
                    shape="scalar",
                    description="rounds an agent session took: 1, or more under a loop",
                ),
                Metric(
                    name="hit_limit",
                    direction="lower",
                    shape="boolean",
                    description="an agent session ended at a limit (max_turns, the SDK's "
                    "max_budget_usd) rather than by finishing",
                ),
            ),
        ),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.judge",
        JudgeSensor,
        config=JudgeConfig,
        needs={RUNTIMES},
        summary="A model scores the response against a rubric. Its readings never decide a "
        "verdict.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("response",),
            metrics=(
                Metric(
                    name="judged_score",
                    unit="ratio",
                    direction="higher",
                    shape="scalar",
                    judged=True,
                    bounds=(0, 1),
                    description="the judge's score against the rubric, the mean of its repeats",
                ),
                Metric(
                    name="judged_pass",
                    direction="higher",
                    shape="boolean",
                    judged=True,
                    description="the score reached pass_at",
                ),
                Metric(
                    name="judge_agreement",
                    unit="ratio",
                    direction="higher",
                    shape="scalar",
                    judged=True,
                    bounds=(0, 1),
                    description="the share of the judge's repeats that agree with their majority "
                    "on pass or fail",
                ),
                Metric(
                    name="judge_inconsistent",
                    direction="lower",
                    shape="boolean",
                    judged=True,
                    flag="the judge's repeated readings of one response disagreed on pass or "
                    "fail: its scores are not reliable here",
                    description="the judge's repeats disagreed on pass or fail",
                ),
                Metric(
                    name="judge_in_family",
                    direction="lower",
                    shape="boolean",
                    flag="the judge is of the subject's model family, and may favour its own "
                    "family's answers: judge with another family",
                    description="the judge's model family is the subject's, as each runtime "
                    "stamped it",
                ),
            ),
        ),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.evaluator",
        EvaluatorSensor,
        config=EvaluatorConfig,
        needs={RUNTIMES, JUDGE_MODELS},
        summary="One of pydantic-evals' evaluators reads the trial: the reply, the probe's "
        "expected output, how long the probe took, and the spans of the session's tool calls.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("response",),
            metrics=(
                Metric(
                    name="eval_passed",
                    direction="higher",
                    shape="boolean",
                    description="every assertion an evaluator that calls no model gave held: "
                    "ToolCorrectness, MaxToolCalls, Equals, Contains and the other pass/fail "
                    "evaluators; MaxDuration gives eval_duration_passed instead",
                ),
                Metric(
                    name="eval_duration_passed",
                    direction="higher",
                    shape="boolean",
                    contended=True,
                    description="MaxDuration's assertion passed: the probe took no longer than "
                    "its seconds. A time, so what runs beside the trial moves it",
                ),
                Metric(
                    name="eval_score",
                    direction="higher",
                    shape="scalar",
                    description="the score an evaluator that calls no model gave, on its own "
                    "scale: TrajectoryMatch's F1 from 0 to 1",
                ),
                Metric(
                    name="judged_eval_passed",
                    direction="higher",
                    shape="boolean",
                    judged=True,
                    description="every assertion an evaluator that calls a model gave held: "
                    "LLMJudge's pass",
                ),
                Metric(
                    name="judged_eval_score",
                    direction="higher",
                    shape="scalar",
                    judged=True,
                    description="the score an evaluator that calls a model gave, on its own "
                    "scale: GEval's, LLMJudge's when it is asked for one",
                ),
            ),
            truth=("expected_output", "metadata"),
        ),
    )
    registry.register(
        POINTS["subject"],
        "ix.v1.subject.inspect",
        InspectSubject,
        config=InspectConfig,
        summary="A model and a solver as Inspect AI runs them, with Inspect's own tools, "
        "sandboxes and scorers; each trial is one sample, run once in a process of its own.",
        declares=SubjectSpec(fresh=True, offers=("inspect_model",)),
    )
    registry.register(
        POINTS["probe"],
        "ix.v1.probe.inspect-sample",
        InspectSampleProbe,
        config=InspectSampleConfig,
        needs={LAUNCHER},
        summary="One sample of an Inspect AI task, run once by Inspect in the task's own "
        "environment.",
        declares=ProbeSpec(needs=("inspect_model",), offers=(Response, Usage, InspectScores)),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.inspect-score",
        InspectScoreSensor,
        config=InspectScoreConfig,
        summary="One of Inspect's scorers, read from the sample it scored; as judged, which never "
        "decides, unless the scorer is known to call no model.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("inspect_scores",),
            metrics=(
                Metric(
                    name="inspect_passed",
                    direction="higher",
                    shape="boolean",
                    description="the score of a scorer that calls no model reached pass_at",
                ),
                Metric(
                    name="inspect_score",
                    direction="higher",
                    shape="scalar",
                    description="the score of a scorer that calls no model, on its own scale",
                ),
                Metric(
                    name="judged_inspect_passed",
                    direction="higher",
                    shape="boolean",
                    judged=True,
                    description="the score of a scorer that calls a model, or is not known not "
                    "to, reached pass_at",
                ),
                Metric(
                    name="judged_inspect_score",
                    direction="higher",
                    shape="scalar",
                    judged=True,
                    description="the score of a scorer that calls a model, or is not known not "
                    "to, on its own scale",
                ),
                Metric(
                    name="inspect_aggregated",
                    direction="lower",
                    shape="boolean",
                    flag="the task computes something over several epochs of a sample, or over "
                    "its whole dataset, which one sample run once cannot show: the numbers here "
                    "are ix's own, over its trials, and are not the ones Inspect reports for this "
                    "task",
                    description="the task has such a reducer (pass_at) or metric (grouped)",
                ),
            ),
        ),
    )

    # --- a search for an input that breaks a property

    registry.register(
        POINTS["subject"],
        "ix.v1.subject.code",
        CodeSubject,
        config=CodeConfig,
        summary="Code that nothing has to start, for a probe that runs it itself (property, "
        "fuzz-target); its files are what was tested.",
        declares=SubjectSpec(overlap="allowed", fresh=True),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.counterexample",
        CounterexampleSensor,
        summary="What one campaign of a search found, whatever tool ran it.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("campaign",),
            metrics=(
                Metric(
                    name="property_held",
                    direction="higher",
                    shape="boolean",
                    description="no input broke the property; false when one did and broke it "
                    "every time it was run again, and no reading when none did again",
                ),
                Metric(
                    name="distinct_failures",
                    direction="lower",
                    shape="scalar",
                    description="how many different failures the campaign found, as its tool "
                    "tells them apart",
                ),
                Metric(
                    name="inputs_tried",
                    unit="inputs",
                    direction="neither",
                    shape="scalar",
                    description="how many inputs the campaign tried, as its tool counts them, so "
                    "it does not compare across tools",
                ),
            ),
        ),
    )
    registry.register(
        POINTS["probe"],
        "ix.v1.probe.property",
        PropertyProbe,
        config=PropertyConfig,
        needs={LAUNCHER},
        summary="One Hypothesis test run as one campaign, by the project's own Python and pytest, "
        "in a fresh copy of its tree; what it finds is run again before it counts.",
        declares=ProbeSpec(offers=(Campaign,)),
    )
    registry.register(
        POINTS["probe"],
        "ix.v1.probe.fuzz-target",
        FuzzTargetProbe,
        config=FuzzTargetConfig,
        needs={LAUNCHER},
        summary="One run as one campaign of a program that keeps libFuzzer's protocol (a "
        "libFuzzer build, an Atheris script, a cargo-fuzz binary); an input that breaks it is run "
        "again before it counts.",
        declares=ProbeSpec(offers=(Campaign,)),
    )
    registry.register(
        POINTS["probe"],
        "ix.v1.probe.api-fuzz",
        ApiFuzzProbe,
        config=ApiFuzzConfig,
        needs={LAUNCHER},
        summary="One Schemathesis run as one campaign, requests made from an API's own "
        "specification sent to the subject; each failure is sent again before it counts.",
        declares=ProbeSpec(needs=("url",), offers=(Campaign,)),
    )

    # --- a test suite, one mutant at a time

    registry.register(
        POINTS["subject"],
        TEST_SUITE,
        TestSuite,
        config=SuiteConfig,
        needs={MUTANT_SOURCES},
        summary="A Python test suite over a source tree, copied fresh for each trial and run by "
        "pytest in the copy with the copy imported; the tree is read, never written.",
        declares=SubjectSpec(overlap="allowed", fresh=True, offers=("workspace",)),
    )
    registry.register(
        POINTS["probe"],
        MUTANT,
        Mutant,
        config=MutantConfig,
        needs={LAUNCHER},
        summary="One mutant spliced into the trial's copy, then the tests that ran its statement "
        "run, a kill counted only when a test fails again alone on it and passes alone without "
        "it; what failed, and why, is what it leaves.",
        declares=ProbeSpec(overlap="allowed", needs=("workspace",), offers=(Outcome,)),
    )
    registry.register(
        POINTS["sensor"],
        "ix.v1.sensor.mutant-kill",
        MutantKill,
        summary="Whether the suite failed because of the mutant, read from the mutant probe's "
        "outcome, which its detail keeps whole.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("outcome",),
            metrics=(
                Metric(
                    name="killed",
                    direction="higher",
                    shape="boolean",
                    description="at least one test failed with the mutant and passed without it; "
                    "a mutant no test ran, and one that survived, read false",
                ),
            ),
        ),
    )

    # --- what is brought up around the subjects

    registry.register(
        POINTS["environment"],
        "ix.v1.environment.none",
        NoEnvironment,
        summary="Nothing to bring up; the subjects are all a run needs.",
        declares=EnvironmentSpec(overlap="allowed", fresh=True),
    )
    registry.register(
        POINTS["environment"],
        "ix.v1.environment.process",
        ProcessEnvironment,
        config=ProcessesConfig,
        needs={LAUNCHER},
        summary="Programs started before the trials and stopped after them.",
        declares=EnvironmentSpec(service_keys=("host", "port", "url")),
    )
    registry.register(
        POINTS["environment"],
        "ix.v1.environment.compose",
        ComposeEnvironment,
        config=ComposeConfig,
        needs={LAUNCHER},
        summary="A docker compose project brought up before the trials and down after them, each "
        "service bound with its published port.",
        declares=EnvironmentSpec(service_keys=("host", "port", "url")),
    )
