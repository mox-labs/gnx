"""The ``fuzz-target`` probe: one run of a program that keeps libFuzzer's protocol, as one
campaign: a target built with libFuzzer, one Atheris runs, one ``cargo fuzz build`` made.

The protocol is libFuzzer's command line: ``-seed`` and ``-runs`` say where a search starts and
how many inputs it tries, ``-artifact_prefix`` where it writes an input that broke the target,
``-print_final_stats=1`` has it say how many it tried, and a command given a file runs that one
input. What broke it is told by the file, never by the exit code alone.

The corpus a search grows is a fresh copy of ``corpus``, in the campaign's scratch directory: a
corpus shared by two campaigns would start the second where the first ended. So ``command`` is
the target itself and never ``cargo fuzz run``, which builds it, looks for its project in the
directory it is started in, and keeps a corpus there.

An input that broke the target is run again in directories of its own, away from what the search
left behind, and broke it again when the run failed once it had said ``Running: <file>``.

An input is bytes, so it is kept as a file, named by its hash as libFuzzer names it, under
``.ix/artifacts`` in ``cwd``, where it is once the campaign's directory is gone.

Whose failure: a target that ends in an error and writes no input is the harness's, and so is a
run that says of no input that it tried it, and one that ends before it runs an input again.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from gnx.config import Config
from pydantic import Field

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
    Command,
    Counterexample,
    Duration,
    Files,
    HarnessError,
    LeftOut,
    Requirement,
    Within,
    placeholders,
)

if TYPE_CHECKING:
    from ix.extension import Launcher, Target

#: Where the inputs that broke a target are kept, in ``cwd``.
ARTIFACTS = Path(".ix", "artifacts")

#: The names libFuzzer gives an input that broke the target. A ``slow-unit-`` is not one.
_BROKE = ("crash-", "leak-", "timeout-", "oom-")
_TRIED = re.compile(r"stat::number_of_executed_units:\s*(\d+)")
_SUMMARY = re.compile(r"^SUMMARY: (.+)$", re.MULTILINE)
_EXCEPTION = re.compile(r"=== Uncaught Python exception: ===\s*\n(.+)")


class FuzzTargetConfig(Config):
    """The ``fuzz-target`` probe's options."""

    command: Annotated[Command, Within("cwd")] = Field(
        description="the target and its arguments: [./fuzz_parse], [.venv/bin/python, "
        "fuzz_x.py]; the program, and each file an argument names, relative to cwd, are digested "
        "as what was tested. For cargo-fuzz, the binary `cargo fuzz build` leaves. ix adds a "
        "corpus, -seed, -runs, -artifact_prefix and -print_final_stats"
    )
    cwd: str = Field(
        default=".",
        description="the directory the command's files are relative to, itself relative to the "
        "experiment; an input that breaks the target is kept there, under .ix/artifacts",
    )
    corpus: Annotated[str | None, Files(), LeftOut("each campaign starts from no input")] = Field(
        default=None,
        description="a folder of inputs each campaign starts from, relative to the experiment; "
        "copied, and never written",
    )
    runs: int = Field(
        default=100_000,
        ge=1,
        description="the campaign's effort: how many inputs it tries. Counted and not timed on "
        "purpose: a campaign limited by time (-max_total_time in command) tries more on a faster "
        "machine",
    )
    timeout: Duration = Field(
        default=600.0,
        description="how long the campaign may take, the replay of what it finds included; one "
        "that runs past it was not carried out (timeout)",
    )

    def on(self, given: Path, *flags: str) -> list[str]:
        """The command on ``given``, a corpus or one input, with each file it names from
        anywhere: a campaign runs in a directory of its own."""
        argv = [
            str(Path(self.cwd, part)) if Path(self.cwd, part).is_file() else part
            for part in self.command
        ]
        return [*argv, str(given), *flags]


class FuzzTargetProbe:
    """One libFuzzer run: see the module docstring. A :class:`~ix.extension.Preflight`: the
    target can be started here, and its seed corpus is there."""

    def __init__(self, config: FuzzTargetConfig, launcher: Launcher) -> None:
        self._config = config
        self._launcher = launcher

    def requirements(self, *, base: str) -> list[Requirement]:
        config = self._config
        found = startable(config.command[0], base=base, cwd=config.cwd)
        needs = [] if found is None else [found]
        if config.corpus is not None and not placeholders(config.corpus):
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

    def budget_s(self) -> float:
        return self._config.timeout + BACKSTOP_S

    async def apply(self, target: Target, *, seed: int) -> dict[str, Campaign]:
        async with limited(self._config.timeout):
            return await self._campaign(campaign_seed(seed))

    async def _campaign(self, seed: int) -> dict[str, Campaign]:
        config = self._config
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
                config.on(corpus, *flags),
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

                async def replay(file: Path = file) -> bool:
                    with scratch(seed) as (apart, env):
                        again = await run_to_end(
                            self._launcher,
                            config.on(file),
                            cwd=str(apart),
                            env=env,
                            timeout_s=config.timeout,
                        )
                    # Said first, so it is cut from an output too long to be a start that failed.
                    said = again.truncated or f"Running: {file}" in again.stderr + again.stdout
                    if not said:
                        raise HarnessError(
                            "replay_failed",
                            f"{config.command[0]} exited {again.code} and did not say it ran "
                            f"{file.name} again: {clipped(again.stderr[-600:])}",
                        )
                    return again.code != 0

                broken = await fails_again(replay)
                found.append(_counterexample(file, ended.stderr, config, repeated=broken))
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
    command = shlex.join([*config.command, str(ARTIFACTS / file.name)])
    return Counterexample(
        key=placed or file.name,
        input=clipped(f"{data!r}"),
        failure=clipped(placed or (summary.group(1) if summary else file.name)),
        repeat=f"cd {shlex.quote(os.path.normpath(config.cwd))} && {command}",
        repeated=repeated,
        artifact=str(kept / file.name),
    )
