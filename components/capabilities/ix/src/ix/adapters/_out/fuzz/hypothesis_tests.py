"""The ``property`` probe: one Hypothesis test, run as one campaign by the project's own Python
and pytest.

The campaign runs in a fresh copy of ``cwd``, so a test that writes beside the code leaves
nothing for the next one, under ix's pytest plugin (``plugin/ix_property_campaign.py``), which
makes the seed, the number of examples and the example database this campaign's and reports what
Hypothesis saw through its observability interface, never its terminal text.

Hypothesis shrinks what it finds. Each failing input is then run again alone, several times,
each in a new process, by the blob ``@reproduce_failure`` takes: that is what the report tells a
person to do, so what it tells has been done. A failure Hypothesis itself calls flaky is not run
again: it has already passed on the same input.

Whose failure: a test that could not be collected, that is not a Hypothesis test, that was
skipped, or that failed for a reason of Hypothesis's own (a health check) or in a fixture is the
harness's: nothing was searched.
"""

from __future__ import annotations

import ast
import asyncio
import json
import os
import shlex
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

from gnx.config import Config
from pydantic import AfterValidator, Field

from ix.adapters._out.fuzz.campaigns import (
    BACKSTOP_S,
    campaign_seed,
    clipped,
    fails_again,
    limited,
    record,
    scratch,
)
from ix.adapters._out.processes import run_to_end, startable
from ix.extension import (
    Campaign,
    Counterexample,
    Duration,
    Files,
    HarnessError,
    Requirement,
    Within,
    placeholders,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from ix.extension import Launcher, Target

PLUGIN_DIR = Path(__file__).resolve().parent / "plugin"
PLUGIN = "ix_property_campaign"

#: What is not copied with the code: environments, caches and version control.
EXCLUDE = ".git .venv .ix __pycache__ .mypy_cache .ruff_cache .pytest_cache node_modules"

#: Whether the project's environment can run a campaign: what the plugin imports, there.
CHECK = "import pytest; from hypothesis.internal.observability import add_observability_callback"
CHECK_TIMEOUT_S = 60


def _one_test(value: str) -> str:
    if "::" not in value:
        raise ValueError(f"{value!r} names no one test: write it as tests/test_x.py::test_y")
    return value


class PropertyConfig(Config):
    """The ``property`` probe's options."""

    test: Annotated[str, AfterValidator(_one_test), Files("::"), Within("cwd")] = Field(
        description="the one test, as pytest names it, relative to cwd: tests/test_x.py::test_y. "
        "A state machine is its TestCase: tests/test_x.py::TestStore::runTest"
    )
    python: Annotated[str, Within("cwd")] = Field(
        default="python3",
        description="the project's Python, which has pytest and Hypothesis: on PATH, or a path "
        "relative to cwd (.venv/bin/python)",
    )
    cwd: str = Field(
        default=".",
        description="the project's root, relative to the experiment: copied for each campaign, "
        "and never written",
    )
    exclude: str = Field(
        default=EXCLUDE,
        description="the names not copied, at any depth, separated by spaces",
    )
    max_examples: int = Field(
        default=1000,
        ge=1,
        description="the campaign's effort: how many inputs Hypothesis makes, whatever the "
        "test's own settings say. The seed is the trial's; the example database and derandomize "
        "are off",
    )
    timeout: Duration = Field(
        default=600.0,
        description="how long the campaign may take, the replay of what it finds included; one "
        "that runs past it was not carried out (timeout)",
    )

    @property
    def program(self) -> str:
        """The interpreter's path from anywhere: the copy a campaign runs in leaves
        environments out."""
        named = Path(self.python).name == self.python
        return self.python if named else str(Path(self.cwd, self.python))


class PropertyProbe:
    """One Hypothesis campaign: see the module docstring. A :class:`~ix.extension.Preflight`:
    the project's Python starts, has pytest and Hypothesis, and the test's file is there."""

    def __init__(self, config: PropertyConfig, launcher: Launcher) -> None:
        self._config = config
        self._launcher = launcher

    def requirements(self, *, base: str) -> list[Requirement]:
        config = self._config
        if placeholders([config.cwd, config.python, config.test]):
            return []
        root = Path(base, config.cwd)
        file = config.test.split("::")[0]
        there = (root / file).is_file()
        found = [
            Requirement(
                need=f"the test's file {file} is there",
                holds=there,
                why="" if there else f"no file at {root / file}",
                fix=""
                if there
                else "name the test as pytest does, relative to cwd: tests/test_x.py::test_y",
            )
        ]
        python = startable(config.python, base=base, cwd=config.cwd)
        if python is not None:
            found.append(python)
            if python.holds:
                found.append(_can_campaign(config, root))
        return found

    def budget_s(self) -> float:
        return self._config.timeout + BACKSTOP_S

    async def apply(self, target: Target, *, seed: int) -> dict[str, Campaign]:
        async with limited(self._config.timeout):
            return await self._campaign(campaign_seed(seed))

    async def _campaign(self, seed: int) -> dict[str, Campaign]:
        config = self._config
        with scratch(seed) as (own, env):
            tree = own / "tree"
            await asyncio.to_thread(
                shutil.copytree,
                config.cwd,
                tree,
                symlinks=True,
                ignore=shutil.ignore_patterns(*config.exclude.split()),
            )
            seen = await self._pytest(own, env, seed)
            failing = seen["failing"]
            if not failing and seen["outcome"] == "failed" and seen["examples"]:
                # Tried before any search, and an older Hypothesis does not report it.
                failing = [
                    {
                        "input": f"an @example of {config.test}",
                        "failure": f"{seen['error']}: {seen['message']}",
                        "decorator": "",
                    }
                ]
            flaky = seen["outcome"] == "unsound" and str(seen["error"]).startswith("Flaky")
            once = failing or ([seen["last_failing"]] if seen["last_failing"] else [])
            if once and (flaky or (not failing and seen["outcome"] == "unsound")):
                # It failed while searching, and not when Hypothesis ran it again.
                found = [_counterexample(one, config, own, seed, repeated=False) for one in once]
            elif not failing and seen["outcome"] != "passed":
                raise HarnessError(
                    "campaign_failed",
                    f"{config.test} did not run as a campaign ({seen['outcome']}): "
                    f"{seen['error']}: {clipped(seen['message'], 600)}",
                )
            elif not seen["tried"] and not failing:
                raise HarnessError("no_inputs", f"no input reached {config.test}")
            else:
                found = []
                for one in failing:

                    async def replay(blob: Sequence[str] = _blob(one)) -> bool:
                        again = await self._pytest(own, env, seed, replay=blob)
                        if again["outcome"] not in ("passed", "failed", "unsound"):
                            raise HarnessError(
                                "replay_failed",
                                f"a failing input could not be run again ({again['outcome']})",
                            )
                        return bool(again["outcome"] == "failed")

                    found.append(
                        _counterexample(one, config, own, seed, repeated=await fails_again(replay))
                    )
        return record(
            tool="hypothesis",
            version=seen["hypothesis"],
            seed=seed,
            inputs_tried=seen["tried"] or None,
            distinct_failures=len({one.key for one in found}),
            counterexamples=found,
        )

    async def _pytest(
        self,
        own: Path,
        env: Mapping[str, str],
        seed: int,
        replay: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Run the test once in the campaign's copy, and return what ix's plugin saw. Raises
        :class:`HarnessError` when it saw no test, more than one, or one that is not
        Hypothesis's."""
        config = self._config
        report = own / "report.json"
        report.unlink(missing_ok=True)
        asked = {
            "report": str(report),
            "seed": seed,
            "max_examples": config.max_examples,
            "replay": replay,
        }
        path = os.pathsep.join(filter(None, [str(PLUGIN_DIR), env.get("PYTHONPATH", "")]))
        ended = await run_to_end(
            self._launcher,
            [config.program, "-m", "pytest", "-p", PLUGIN, "-p", "no:cacheprovider", config.test],
            cwd=str(own / "tree"),
            env={
                **env,
                "PYTHONPATH": path,
                "PYTHONDONTWRITEBYTECODE": "1",
                "HYPOTHESIS_STORAGE_DIRECTORY": str(own / "hypothesis"),
                "IX_PROPERTY": json.dumps(asked),
            },
            timeout_s=config.timeout,
        )
        seen: dict[str, Any] = (
            json.loads(report.read_text(encoding="utf-8")) if report.is_file() else {"tests": []}
        )
        tests = seen["tests"]
        if len(tests) != 1:
            said = clipped((ended.stderr or ended.stdout).strip()[-1000:])
            raise HarnessError(
                "not_one_test",
                f"{config.test} names {len(tests)} tests, and a campaign is one; pytest exited "
                f"{ended.code}: {said}",
            )
        if not tests[0]["property"]:
            raise HarnessError("not_a_property", f"{config.test} is not a Hypothesis test (@given)")
        return seen


def _can_campaign(config: PropertyConfig, root: Path) -> Requirement:
    """That the project's Python has pytest, and a Hypothesis that says what it tried."""
    program = str(Path(root, config.python)) if "/" in config.python else config.python
    try:
        ran = subprocess.run(
            [program, "-c", CHECK],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=CHECK_TIMEOUT_S,
            check=False,
        )
        why = (ran.stderr.strip().splitlines() or [""])[-1] if ran.returncode else ""
    except (OSError, subprocess.TimeoutExpired) as error:
        why = str(error)
    return Requirement(
        need=f"{config.python} has pytest and Hypothesis 6.138 or later",
        holds=not why,
        why=why,
        fix=f"install them in the project's environment: `uv pip install --python {program} "
        f"pytest hypothesis`, or `{program} -m pip install pytest hypothesis`"
        if why
        else "",
    )


def _blob(failing: Mapping[str, Any]) -> list[str]:
    """The version and blob of the ``@reproduce_failure('6.1', b'...')`` Hypothesis gives for a
    failing input; none for a failing ``@example``, which every run tries first."""
    if not failing["decorator"]:
        return []
    call = ast.parse(failing["decorator"].lstrip("@"), mode="eval").body
    assert isinstance(call, ast.Call)
    version, blob = (ast.literal_eval(argument) for argument in call.args)
    return [version, blob.decode("ascii")]


def _counterexample(
    failing: Mapping[str, Any], config: PropertyConfig, own: Path, seed: int, *, repeated: bool
) -> Counterexample:
    """A failing input as a person reads it. Two are the same failure when they raise the same
    exception at the same place, which is how Hypothesis tells them apart."""
    failure = failing["failure"]
    for tree in (os.path.realpath(own / "tree"), str(own / "tree")):
        failure = failure.replace(f"{tree}/", "")
    called = " ".join(failing["input"].split())
    command = shlex.join([config.python, "-m", "pytest", config.test])
    command = f"cd {shlex.quote(os.path.normpath(config.cwd))} && PYTHONHASHSEED={seed} {command}"
    decorated = f", with {failing['decorator']} on the test" if failing["decorator"] else ""
    return Counterexample(
        key=f"{config.test}: {clipped(failure)}",
        input=clipped(called.replace("( ", "(").replace(", )", ")")),
        failure=clipped(failure),
        repeat=f"{command}{decorated}",
        repeated=repeated,
    )
