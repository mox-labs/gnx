"""The ``fuzz-target`` probe: one run of a program that keeps libFuzzer's protocol, as one
campaign: a target built with libFuzzer, one Atheris runs, one ``cargo fuzz build`` made.

The protocol is libFuzzer's command line: ``-seed`` and ``-runs`` say where a search starts and
how many inputs it tries, ``-artifact_prefix`` where it writes an input that broke the target,
``-print_final_stats=1`` has it say how many it tried, and a command given a file runs that one
input. What broke it is told by the file, never by the exit code alone.

The corpus a search grows is a fresh copy of ``corpus``, in the campaign's scratch directory: a
corpus shared by two campaigns would start the second where the first ended. libFuzzer's flags
and the corpus are put where the command takes them: the corpus before a ``--`` (``cargo fuzz
run parse --``), the flags at the end.

An input is bytes, so it is kept as a file, named by its hash as libFuzzer names it, under
``.ix/artifacts`` in ``cwd``, where it is once the campaign's directory is gone.

Whose failure: a target that ends in an error and writes no input is the harness's, and so is a
run that says of no input that it tried it.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import Field

from ix.adapters._out.fuzz.campaigns import (
    BACKSTOP_S,
    campaign_seed,
    clipped,
    limited,
    record,
    scratch,
)
from ix.adapters._out.options import Duration, Options
from ix.adapters._out.processes import run_to_end, startable
from ix.extension import Counterexample, HarnessError, Requirement

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from ix.extension import Launcher, Target

#: Where the inputs that broke a target are kept, in ``cwd``.
ARTIFACTS = Path(".ix", "artifacts")

#: The names libFuzzer gives an input that broke the target. A ``slow-unit-`` is not one.
_BROKE = ("crash-", "leak-", "timeout-", "oom-")
_TRIED = re.compile(r"stat::number_of_executed_units:\s*(\d+)")
_SUMMARY = re.compile(r"^SUMMARY: (.+)$", re.MULTILINE)
_EXCEPTION = re.compile(r"=== Uncaught Python exception: ===\s*\n(.+)")


class FuzzTargetConfig(Options):
    """The ``fuzz-target`` probe's options."""

    #: The target, as it is started: the built program, or ``[.venv/bin/python, fuzz_x.py]``.
    command: tuple[str, ...] = Field(min_length=1)
    cwd: str = "."
    #: A folder of inputs each campaign starts from; none when left out.
    corpus: str | None = None
    #: How many inputs one campaign tries.
    runs: int = Field(default=100_000, ge=1)
    timeout: Duration = 600.0

    def on(self, given: Path) -> list[str]:
        """The command given a path, a corpus or one input, where it takes one."""
        at = self.command.index("--") if "--" in self.command else len(self.command)
        return [*self.command[:at], str(given), *self.command[at:]]

    def started(self, given: Path, flags: Sequence[str] = ()) -> list[str]:
        """The command on ``given`` with ``flags``, each file it names from anywhere: a
        campaign runs in a directory of its own."""
        argv = [
            str(Path(self.cwd, part)) if Path(self.cwd, part).is_file() else part
            for part in self.on(given)
        ]
        return [*argv, *flags]


class FuzzTargetProbe:
    """One libFuzzer run: see the module docstring. A :class:`~ix.extension.Preflight`: the
    target can be started here, and its seed corpus is there."""

    def __init__(self, launcher: Launcher) -> None:
        self._launcher = launcher

    def requirements(self, options: Mapping[str, Any], *, base: str) -> list[Requirement]:
        config = FuzzTargetConfig.model_validate(options)
        found = startable(config.command[0], base=base, cwd=config.cwd)
        needs = [] if found is None else [found]
        if config.corpus is not None:
            there = Path(base, config.corpus).is_dir()
            needs.append(
                Requirement(
                    need=f"the seed corpus {config.corpus} is a folder",
                    holds=there,
                    why="" if there else "no such folder",
                    fix=""
                    if there
                    else "correct the path, relative to the experiment, or leave "
                    "corpus out to start from none",
                )
            )
        return needs

    def budget_s(self, options: Mapping[str, Any]) -> float | None:
        return FuzzTargetConfig.model_validate(options).timeout + BACKSTOP_S

    async def apply(
        self, options: Mapping[str, Any], target: Target, *, seed: int
    ) -> Mapping[str, Mapping[str, Any]]:
        config = FuzzTargetConfig.model_validate(options)
        async with limited(config.timeout):
            return await self._campaign(config, campaign_seed(seed))

    async def _campaign(
        self, config: FuzzTargetConfig, seed: int
    ) -> Mapping[str, Mapping[str, Any]]:
        with scratch(seed) as (own, env):
            corpus, broke = own / "corpus", own / "broke"
            broke.mkdir()
            if config.corpus is None:
                corpus.mkdir()
            else:
                shutil.copytree(config.corpus, corpus)
            flags = [
                f"-seed={seed}",
                f"-runs={config.runs}",
                f"-artifact_prefix={broke}/",
                "-print_final_stats=1",
            ]
            ended = await run_to_end(
                self._launcher,
                config.started(corpus, flags),
                cwd=str(own),
                env=env,
                timeout_s=config.timeout,
            )
            inputs = [file for file in sorted(broke.iterdir()) if file.name.startswith(_BROKE)]
            tried = _TRIED.search(ended.stderr) or _TRIED.search(ended.stdout)
            inputs_tried = int(tried.group(1)) if tried else None
            if ended.code != 0 and not inputs:
                raise HarnessError(
                    "tool_failed",
                    f"{config.command[0]} exited {ended.code} and wrote no input that broke it: "
                    f"{clipped(ended.stderr[-600:])}",
                )
            if not inputs_tried and not inputs:
                raise HarnessError(
                    "no_inputs",
                    f"{config.command[0]} did not say it tried an input: does it keep "
                    f"libFuzzer's protocol? {clipped(ended.stderr[-600:])}",
                )
            found = []
            for file in inputs:
                again = await run_to_end(
                    self._launcher,
                    config.started(file),
                    cwd=str(own),
                    env=env,
                    timeout_s=config.timeout,
                )
                found.append(_counterexample(file, ended.stderr, config, repeated=again.code != 0))
        return record(
            tool="libfuzzer",
            version="",
            seed=seed,
            inputs_tried=inputs_tried,
            distinct_failures=len({one.key for one in found}),
            counterexamples=found,
        )


def _counterexample(
    file: Path, said: str, config: FuzzTargetConfig, *, repeated: bool
) -> Counterexample:
    """An input that broke the target, kept where it outlives the campaign. Two are the same
    failure when the sanitizer's summary places them in the same frame, or the target raised the
    same exception; one with neither is told by its hash."""
    kept = Path(config.cwd, ARTIFACTS)
    kept.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(file, kept / file.name)
    summary, raised = _SUMMARY.search(said), _EXCEPTION.search(said)
    placed = (
        raised.group(1)
        if raised
        else summary.group(1)
        if summary and not summary.group(1).startswith("libFuzzer:")
        else ""
    )
    data = file.read_bytes()
    command = shlex.join(config.on(ARTIFACTS / file.name))
    return Counterexample(
        key=placed or file.name,
        input=clipped(f"{data!r}"),
        failure=clipped(placed or (summary.group(1) if summary else file.name)),
        repeat=f"cd {shlex.quote(os.path.normpath(config.cwd))} && {command}",
        repeated=repeated,
        artifact=str(kept / file.name),
    )
