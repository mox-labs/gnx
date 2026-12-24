"""ix's side of a property campaign, loaded into the project's own pytest
(``-p ix_property_campaign``): it runs the one test asked for as one campaign, and writes what
Hypothesis saw to a file.

It imports the standard library, pytest and Hypothesis, and nothing of ix. ``IX_PROPERTY``
holds what is asked, as JSON: ``report`` (the file to write), ``seed``, ``max_examples``, and
for a replay ``replay``: the ``[version, blob]`` of a ``@reproduce_failure``, or an empty list
for a failing ``@example``.

**The campaign is ix's, whatever the test or its profile says.** Its seed is the trial's, its
example database is off, and ``derandomize`` is off: Hypothesis turns it on by itself where the
variable ``CI`` is set, and every campaign would then try the same inputs. Every phase is on: a
test told to try its ``@example``s alone would search nothing. A deadline is kept only where the
test sets its settings itself, since Hypothesis's default of 200 ms fails a slow machine and not
the property.

An ``@example`` that breaks the property is a counterexample, and none is counted as an input
tried: every campaign tries the same ones.

The settings, seed and blob of a test are read by Hypothesis from attributes of the test
function; its own pytest plugin and HypoFuzz set them the same way.
"""

from __future__ import annotations

import json
import os
from typing import Any

import pytest

ASKED: dict[str, Any] = json.loads(os.environ["IX_PROPERTY"])

#: What is written: each test collected and whether it is Hypothesis's, whether it has an
#: ``@example``, how the one run ended, how many inputs Hypothesis made that reached the
#: property, and each failing input it ended on.
FOUND: dict[str, Any] = {
    "hypothesis": "",
    "tests": [],
    "examples": False,
    "outcome": "",
    "error": "",
    "message": "",
    "tried": 0,
    "failing": [],
    "last_failing": None,
}


def _observe(case: Any) -> None:
    if case.type != "test_case" or case.status == "gave_up":
        return
    FOUND["tried"] += not case.how_generated.startswith("explicit")
    if case.status != "failed":
        return
    decorator = case.metadata.reproduction_decorator
    seen = {
        "input": case.representation,
        "failure": case.status_reason,
        "decorator": decorator or "",
    }
    if case.how_generated.startswith(("minimal failing", "explicit")):
        FOUND["failing"].append(seen)
    else:
        FOUND["last_failing"] = seen


def _campaign(item: pytest.Function) -> None:
    """Make the test's settings, seed and blob this campaign's."""
    from hypothesis import Phase, settings

    test: Any = getattr(item.obj, "__func__", item.obj)
    machine = getattr(test, "_hypothesis_state_machine_class", None)
    own = item.cls.settings if machine else test._hypothesis_internal_use_settings
    changed: dict[str, Any] = {
        "max_examples": ASKED["max_examples"],
        "database": None,
        "derandomize": False,
        "phases": (Phase.explicit,) if ASKED.get("replay") == [] else tuple(Phase),
    }
    if not machine and not hasattr(test, "_hypothesis_internal_settings_applied"):
        changed["deadline"] = None
    chosen = settings(own, **changed)
    if machine:
        item.cls.settings = chosen
    else:
        test._hypothesis_internal_use_settings = chosen
    FOUND["examples"] = bool(getattr(test, "hypothesis_explicit_examples", ()))
    holder = machine or test
    holder._hypothesis_internal_use_seed = ASKED["seed"]
    if ASKED.get("replay"):
        version, blob = ASKED["replay"]
        holder._hypothesis_internal_use_reproduce_failure = (version, blob.encode("ascii"))


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    import hypothesis
    from hypothesis.internal import observability

    FOUND["hypothesis"] = hypothesis.__version__
    FOUND["tests"] = [
        {
            "id": item.nodeid,
            "property": isinstance(item, pytest.Function)
            and hypothesis.is_hypothesis_test(item.obj),
        }
        for item in items
    ]
    if len(items) == 1 and FOUND["tests"][0]["property"]:
        item = items[0]
        assert isinstance(item, pytest.Function)
        _campaign(item)
        # Which lines each input reaches is not read here, and is slow to collect.
        observability.OBSERVABILITY_COLLECT_COVERAGE = False
        observability.add_observability_callback(_observe)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(call: pytest.CallInfo[None]) -> Any:
    report = (yield).get_result()
    if report.outcome != "passed" and FOUND["outcome"] in ("", "passed"):
        raised = call.excinfo.type if call.excinfo else None
        FOUND["error"] = raised.__name__ if raised else ""
        FOUND["message"] = str(call.excinfo.value)[:2000] if call.excinfo else ""
        # Hypothesis's own complaint (a health check, a failure that did not repeat) is not
        # the property failing.
        ours = raised is not None and raised.__module__.partition(".")[0] == "hypothesis"
        FOUND["outcome"] = "unsound" if ours and report.when == "call" else report.outcome
        if report.when != "call":
            FOUND["outcome"] = f"{report.when} {report.outcome}"
    elif report.when == "call":
        FOUND["outcome"] = "passed"


def pytest_unconfigure() -> None:
    with open(ASKED["report"], "w", encoding="utf-8") as sink:
        json.dump(FOUND, sink)
