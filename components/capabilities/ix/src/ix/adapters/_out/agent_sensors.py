"""The sensors that read an agent session or a model call: ``activation``, ``tool-usage``,
``function-test``, ``outcome``, ``text-match`` and ``usage``.

Each reads what a ``prompt`` probe left behind (the ``response`` and ``usage`` facets: see
:mod:`ix.adapters._out.matrix_agents`) and the probe's truth, and none calls a model. The
function tests and the graders run in a Python process of their own
(:mod:`ix.adapters._out.python_checks`), never in ix's.

A truth that says nothing a sensor can read (no test cases, an expectation it does not
know) is the sensor's failure, raised: the trial happened and the instrument could not read
it. An answer that is wrong (no code in it, a skill that did not fire) is a reading.
"""

from __future__ import annotations

import re
import shlex
from typing import TYPE_CHECKING, Annotated, Any

from gnx.config import Config
from pydantic import AfterValidator, BeforeValidator, Field, WithJsonSchema

from ix.adapters._out.python_checks import GraderError, code_in, run_cases, run_grader
from ix.domain.config import read
from ix.extension import (
    DefaultFrom,
    Duration,
    Files,
    Response,
    Sensed,
    Usage,
    problem,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from gnx.problems import Problem

    from ix.domain.config import Read
    from ix.extension import Interaction, Launcher, Measured, Surroundings, Target

#: What a probe's truth says should happen, for the sensors that read an ``expectation``.
MUST_TRIGGER = "must_trigger"
SHOULD_NOT_TRIGGER = "should_not_trigger"
ACCEPTABLE = "acceptable"
EXPECTATIONS = (MUST_TRIGGER, SHOULD_NOT_TRIGGER, ACCEPTABLE)

#: The label a confusion table uses for nothing expected, or nothing observed.
NONE = "none"


def _expectation(truth: Mapping[str, Any]) -> str:
    expectation = str(truth.get("expectation", MUST_TRIGGER))
    if expectation not in EXPECTATIONS:
        raise ValueError(
            f"expectation {expectation!r} is not one of {', '.join(EXPECTATIONS)}; correct the "
            "probe's truth"
        )
    return expectation


class _Reads:
    """A sensor that watches nothing: it reads what the probe left behind."""

    def watch(self, target: Target) -> None:
        return None


class ActivationConfig(Config):
    """The ``activation`` sensor's options."""

    tool: Annotated[str | None, DefaultFrom(("subject.runtime",))] = Field(
        default=None,
        description="the tool whose calls are skill activations; left out, the one the session's "
        "agent runtime says fires a skill (claude-sdk: Skill)",
    )


class ActivationSensor(_Reads):
    """Whether the expected skill fired: a call whose ``skill`` names it, of the tool through
    which the session's agent runtime says a skill fires (the response's ``skill_tool``:
    claude-sdk's ``Skill``), or of the tool the option ``tool`` names. A session whose runtime
    names no such tool, and no option naming one, fired no skill. ``must_trigger`` passes when
    it fired, ``should_not_trigger`` when no skill fired at all, ``acceptable`` always. Names
    are compared whole, never as parts: ``expected_skill: review`` is fired by ``review`` or
    ``plugin:review``, and ``expected_skill: plugin:review`` only by ``plugin:review``.

    Its detail is what a confusion table needs: ``expected`` (the skill, or ``none`` for a
    decoy) and ``fired`` (the skill that fired, written as the expected name is: without its
    plugin's prefix unless the expected name has one; or ``none``), with every skill called
    as written.
    """

    def __init__(self, config: ActivationConfig) -> None:
        self._config = config

    async def sense(self, interaction: Interaction, *, truth: Mapping[str, Any]) -> Sensed:
        response = Response.of(interaction)
        tool = self._config.tool or response.skill_tool
        expectation = _expectation(truth)
        expected = truth.get("expected_skill")
        expected = str(expected) if expected else None
        skills = [
            str((call.get("input") or {}).get("skill", ""))
            for call in response.tool_calls
            if tool is not None and call.get("name") == tool
        ]
        qualified = expected is not None and ":" in expected

        def named(skill: str) -> str:
            """The skill as the expected name is written: with its plugin, or without."""
            return skill if qualified else skill.rsplit(":", 1)[-1]

        matching = [skill for skill in skills if named(skill) == expected]
        fired = matching[0] if matching else (skills[0] if skills else None)
        hit = fired is not None and (expected is None or named(fired) == expected)
        passed = {MUST_TRIGGER: hit, SHOULD_NOT_TRIGGER: fired is None, ACCEPTABLE: True}
        label = NONE if fired is None else named(fired)
        detail: dict[str, Any] = {
            "expectation": expectation,
            "fired": label,
            "skills_called": skills,
        }
        if expectation != ACCEPTABLE:
            detail["expected"] = (expected or "any") if expectation == MUST_TRIGGER else NONE
        return Sensed(values={"activated_correctly": passed[expectation]}, detail=detail)


def _segments(command: str) -> list[str]:
    """The simple commands of a shell line: split on ``&&``, ``||``, ``;`` and ``|``."""
    return [part.strip() for part in re.split(r"&&|\|\||;|\|", command) if part.strip()]


def _parsed(command: str, tool: str) -> dict[str, str] | None:
    """``memex dig "auth" --limit 3`` as ``{command: dig, args: auth}``: the first word after
    the tool that is not a flag, then the rest that are not flags. None when no simple
    command of ``command`` runs ``tool``."""
    for segment in _segments(command):
        try:
            words = shlex.split(segment)
        except ValueError:
            words = segment.split()
        names = [word.rsplit("/", 1)[-1] for word in words]
        if tool not in names:
            continue
        rest = [word for word in words[names.index(tool) + 1 :] if not word.startswith("-")]
        return {"command": rest[0] if rest else "", "args": " ".join(rest[1:])}
    return None


def _uses(tool_calls: Sequence[Mapping[str, Any]], tool: str) -> list[dict[str, str]]:
    """Each use of ``tool``: called by that name (its input's ``command`` and ``query`` or
    ``args``), or run as a program in a ``Bash`` command line."""
    direct = [
        {
            "via": "tool",
            "command": str((call.get("input") or {}).get("command", "")),
            "args": " ".join(
                str((call.get("input") or {}).get(key, "")) for key in ("query", "args")
            ).strip(),
        }
        for call in tool_calls
        if call.get("name") == tool
    ]
    if direct:
        return direct
    found = []
    for call in tool_calls:
        if call.get("name") != "Bash":
            continue
        parsed = _parsed(str((call.get("input") or {}).get("command", "")), tool)
        if parsed is not None:
            found.append({"via": "Bash", **parsed})
    return found


class ToolUsageConfig(Config):
    """The ``tool-usage`` sensor's options."""

    tool: str = Field(
        description="the tool expected: a tool's name, or a program the agent runs through Bash "
        "(memex)"
    )


class ToolUsageSensor(_Reads):
    """Whether the agent used the tool (option ``tool``) with the command the probe expects
    (``expected_command``, compared whole and ignoring case: ``dig`` is not ``digest``) and,
    when given, arguments containing ``expected_args``: called by name, or run as a program
    through ``Bash`` (``cd x && memex dig "q" | head``).

    Scores 1 for the command and the arguments, 0.5 for the command alone (a pass: the right
    tool was reached for), 0 otherwise. Under
    ``should_not_trigger`` any use of the tool scores 0. Its detail holds ``expected`` and
    ``used`` (the command, or ``none``) for a confusion table.
    """

    def __init__(self, config: ToolUsageConfig) -> None:
        self._config = config

    async def sense(self, interaction: Interaction, *, truth: Mapping[str, Any]) -> Sensed:
        tool = self._config.tool
        expectation = _expectation(truth)
        expected = str(truth.get("expected_command") or "")
        wanted_args = str(truth.get("expected_args") or "")
        uses = _uses(Response.of(interaction).tool_calls, tool)
        detail: dict[str, Any] = {"expectation": expectation, "uses": uses}
        if expectation == ACCEPTABLE:
            score = 1.0
        elif expectation == SHOULD_NOT_TRIGGER:
            score = 0.0 if uses else 1.0
            used = (uses[0]["command"] or tool) if uses else NONE
            detail |= {"expected": NONE, "used": used}
        else:
            if not expected:
                raise ValueError("expectation must_trigger needs expected_command in the truth")
            right = [use for use in uses if use["command"].casefold() == expected.casefold()]
            argued = [use for use in right if wanted_args.lower() in use["args"].lower()]
            score = 1.0 if argued else 0.5 if right else 0.0
            used = expected if right else (uses[0]["command"] if uses else NONE)
            detail |= {"expected": expected, "used": used}
        return Sensed(
            values={"tool_used_correctly": score >= 0.5, "tool_usage_score": score}, detail=detail
        )


def _weights(cases: Sequence[Mapping[str, Any]], tiers: Mapping[str, Any] | None) -> list[float]:
    """Each case's share of the score: equal shares, or with ``tiers`` each tier's weight
    divided among its cases and the whole scaled to the tiers present."""
    if not tiers:
        return [1 / len(cases)] * len(cases)
    named = [str(case.get("tier", "")) for case in cases]
    unknown = sorted({tier for tier in named if tier not in tiers})
    if unknown:
        raise ValueError(
            f"test cases name tiers {unknown} that tiers does not weigh; tiers: {sorted(tiers)}"
        )
    present = {tier: named.count(tier) for tier in set(named)}
    total = sum(float(tiers[tier]) for tier in present)
    if total <= 0:
        raise ValueError("the tiers in use weigh nothing")
    return [float(tiers[tier]) / present[tier] / total for tier in named]


class FunctionTestConfig(Config):
    """The ``function-test`` sensor's options."""

    timeout: Duration = Field(
        default=30.0, description="time allowed for all the tests of one trial"
    )
    file: str | None = Field(
        default=None,
        description="a file the probe collected from the working directory (collect:) to test "
        "instead of the response's last python block",
    )
    pass_at: float = Field(
        default=1.0,
        description="the weighted score at which tests_passed is true; 1 is every test",
    )


class FunctionTestSensor(_Reads):
    """Runs the probe's ``test_cases`` against ``function_name`` in the code the agent gave:
    the last python block of its response, or a file it wrote (option ``file``, one the probe
    collected). A case is ``{input, expected}`` or ``{input, raises}`` (an exception's name,
    or ``any``: code that must refuse an input), optionally with a ``tier`` that the truth's
    ``tiers`` weighs (``{basic: 0.5, edge: 0.3, security: 0.2}``) and a ``description``.

    The code runs in a Python process of its own with a time limit (option ``timeout``):
    see :mod:`ix.adapters._out.python_checks` for what that does and does not protect.
    """

    def __init__(self, config: FunctionTestConfig, launcher: Launcher) -> None:
        self._config = config
        self._launcher = launcher

    async def sense(self, interaction: Interaction, *, truth: Mapping[str, Any]) -> Sensed:
        function_name, cases = truth.get("function_name"), truth.get("test_cases")
        if not function_name or not isinstance(cases, list) or not cases:
            raise ValueError("function-test needs function_name and test_cases in the truth")
        weights = _weights(cases, truth.get("tiers"))
        response = Response.of(interaction)
        file = self._config.file
        if file and file in response.files_too_large:
            raise ValueError(
                f"{file} is larger than the probe's collect_limit, so it was not kept: no "
                "reading, rather than a failing one"
            )
        if file:
            code = response.files.get(file)
            source = f"the file {file}"
        else:
            code = code_in(response.text)
            source = "the response"
        if not code:
            failures = [f"{source} holds no code" if not file else f"{file} was not written"]
            results = [False] * len(cases)
        else:
            run = await run_cases(
                self._launcher,
                code,
                str(function_name),
                cases,
                timeout_s=self._config.timeout,
            )
            results = [result.passed for result in run.results]
            failures = [
                f"{case.get('description') or f'case {index}'}: {result.message}"
                for index, (case, result) in enumerate(zip(cases, run.results, strict=True))
                if not result.passed
            ]
        score = round(sum(w for w, ok in zip(weights, results, strict=True) if ok), 12)
        return Sensed(
            values={
                "tests_passed": score >= self._config.pass_at - 1e-12,
                "tests_pass_share": {"events": sum(results), "units": len(results)},
                "tests_score": score,
            },
            detail={"failures": failures[:20], "tested": source},
        )


class OutcomeConfig(Config):
    """The ``outcome`` sensor's options."""

    graders: Annotated[str, Files()] = Field(
        description="the module, relative to the experiment: GRADERS maps a probe id (or a "
        "probe's truth grader) to a function of the response text, or of the text and the trial, "
        "returning a score from 0 to 1"
    )
    timeout: Duration = Field(default=30.0, description="time allowed for one grading")
    pass_above: float = Field(
        default=0.5, description="the score above which outcome_passed is true"
    )


class OutcomeSensor(_Reads):
    """Grades the response with the experiment's own graders (option ``graders``: a module
    whose ``GRADERS`` maps a probe id, or the name a probe's truth gives as ``grader``, to a
    function of the response text, or of the text and the trial, returning a score from 0
    to 1). A probe with no grader is graded by the share of its ``expected_facts`` the
    response contains, ignoring case.

    The graders run in a Python process of their own (see
    :mod:`ix.adapters._out.python_checks`); the response reaches them as data.
    """

    def __init__(self, config: OutcomeConfig, launcher: Launcher) -> None:
        self._config = config
        self._launcher = launcher

    async def sense(self, interaction: Interaction, *, truth: Mapping[str, Any]) -> Sensed:
        response = Response.of(interaction)
        text = response.text
        name = str(truth.get("grader") or interaction.probe)
        trial = {
            "probe": interaction.probe,
            "truth": dict(truth),
            "files": response.files,
            "files_too_large": list(response.files_too_large),
            "tool_calls": list(response.tool_calls),
        }
        try:
            score = await run_grader(
                self._launcher,
                self._config.graders,
                name,
                text,
                trial,
                timeout_s=self._config.timeout,
            )
        except GraderError as error:
            raise ValueError(str(error)) from error
        detail: dict[str, Any] = {"graded_by": f"grader {name}"}
        if score is None:
            facts = truth.get("expected_facts")
            if not isinstance(facts, list) or not facts:
                raise ValueError(
                    f"the graders have no {name!r} and the probe's truth has no expected_facts"
                )
            found = [fact for fact in facts if str(fact).lower() in text.lower()]
            score = len(found) / len(facts)
            missed = [fact for fact in facts if fact not in found]
            detail = {"graded_by": "expected_facts", "found": found, "missed": missed}
        passed = score > self._config.pass_above
        return Sensed(values={"outcome_score": score, "outcome_passed": passed}, detail=detail)


def _listed(value: Any) -> Any:
    return (
        (value,) if isinstance(value, str) else tuple(value) if isinstance(value, list) else value
    )


def _compiled(value: str) -> str:
    try:
        re.compile(value)
    except re.error as error:
        raise ValueError(
            f"not a regular expression Python can compile ({error}); quote it in YAML"
        ) from error
    return value


#: A text, or a list of one or more.
Texts = Annotated[
    tuple[str, ...],
    BeforeValidator(_listed),
    Field(min_length=1),
    WithJsonSchema({"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]}),
]


class TextChecks(Config):
    """The checks ``text-match`` makes, from the sensor's options or a probe's truth."""

    starts_with: str | None = Field(default=None, description="the reply starts with this")
    ends_with: str | None = Field(default=None, description="the reply ends with this")
    contains: Texts | None = Field(
        default=None, description="the reply contains this text, or every text of a list"
    )
    excludes: Texts | None = Field(
        default=None, description="the reply contains none of this text, or of a list of texts"
    )
    equals: str | None = Field(default=None, description="the reply is exactly this")
    matches: Annotated[str, AfterValidator(_compiled)] | None = Field(
        default=None,
        description="a Python regular expression found somewhere in the reply (anchor it with ^ "
        "and $ for the whole)",
    )


class TextMatchConfig(TextChecks):
    """The ``text-match`` sensor's options."""

    ignore_case: bool = Field(default=False, description="compare without regard to case")
    strip: bool = Field(
        default=True, description="ignore whitespace at the start and end of the reply"
    )


TEXT_CHECKS = tuple(TextChecks.model_fields)


def _in_truth(truth: Mapping[str, Any], path: str) -> Read:
    """The checks a probe's truth gives."""
    given = {name: truth[name] for name in TEXT_CHECKS if name in truth}
    return read(TextChecks, given, path, "text-match's truth")


class TextMatchSensor(_Reads):
    """Checks the reply's text with plain rules, so a simple check needs no graders module. The
    sensor's options apply to every probe; a check in a probe's truth replaces the option of the
    same name. ``text_matched`` is true when every check given passes.

    A probe with no check at all is the sensor's failure, and ``validate`` reports it
    beforehand, with any check written wrong. Its detail names each check and whether it
    passed.
    """

    def __init__(self, config: TextMatchConfig) -> None:
        self._config = config

    def review(self, around: Surroundings) -> list[Problem]:
        """A probe's check written wrong, and a probe left with none."""
        found: list[Problem] = []
        given = any(getattr(self._config, name) is not None for name in TEXT_CHECKS)
        for probe in around.probes:
            found += _in_truth(probe.truth, f"{probe.where}.truth").problems
            if not given and not any(name in probe.truth for name in TEXT_CHECKS):
                found.append(
                    problem(
                        f"{probe.where}.truth",
                        kind="option_missing",
                        message=f"text-match has no check for probe {probe.id}: neither its "
                        "truth nor the sensor's options give one",
                        fix=f"give the probe one ({', '.join(TEXT_CHECKS)}), as in "
                        "starts_with: BANANA; or the sensor one for every probe, as in "
                        "sensors: [{type: text-match, starts_with: BANANA}]",
                        allowed=TEXT_CHECKS,
                    )
                )
        return found

    async def sense(self, interaction: Interaction, *, truth: Mapping[str, Any]) -> Sensed:
        said = _in_truth(truth, "truth")
        if said.problems:
            raise ValueError(
                f"probe {interaction.probe}: {'; '.join(one.message for one in said.problems)}"
            )
        checks = {
            name: value
            for name in TEXT_CHECKS
            for value in [getattr(said.config if name in truth else self._config, name)]
            if value is not None
        }
        if not checks:
            raise ValueError(
                f"text-match has no check for probe {interaction.probe}: give one of "
                f"{', '.join(TEXT_CHECKS)} in its truth or the sensor's options"
            )
        folded = self._config.ignore_case

        def fold(value: str) -> str:
            return value.casefold() if folded else value

        text = Response.of(interaction).text
        text = text.strip() if self._config.strip else text
        passed: dict[str, bool] = {}
        for name, value in checks.items():
            match name:
                case "starts_with":
                    passed[name] = fold(text).startswith(fold(value))
                case "ends_with":
                    passed[name] = fold(text).endswith(fold(value))
                case "contains":
                    passed[name] = all(fold(item) in fold(text) for item in value)
                case "excludes":
                    passed[name] = not any(fold(item) in fold(text) for item in value)
                case "equals":
                    passed[name] = fold(text) == fold(value)
                case _:
                    flags = re.IGNORECASE if folded else 0
                    passed[name] = re.search(value, text, flags) is not None
        return Sensed(
            values={"text_matched": all(passed.values())},
            detail={"checks": passed, "failed": [name for name, ok in passed.items() if not ok]},
        )


class UsageSensor(_Reads):
    """What the session or call consumed and how it ended, from the ``usage`` facet. A
    number the runtime did not report is left out: a model call reports no cost, and has no
    turns, tool calls, rounds or ``stop``."""

    async def sense(
        self, interaction: Interaction, *, truth: Mapping[str, Any]
    ) -> Mapping[str, Measured]:
        usage = Usage.of(interaction)
        reported = {
            "tokens_total": usage.tokens_total,
            "tokens_input": usage.tokens_input,
            "tokens_output": usage.tokens_output,
            "duration": usage.duration_ms,
            "turns": usage.turns,
            "tool_calls": usage.tool_calls,
            "rounds": usage.rounds,
            "cost": usage.cost_usd,
        }
        found: dict[str, Measured] = {
            metric: float(number) for metric, number in reported.items() if number is not None
        }
        if usage.turns is not None:  # a session: a call has no limit to end at
            found["hit_limit"] = usage.stop not in (None, "completed")
        return found
