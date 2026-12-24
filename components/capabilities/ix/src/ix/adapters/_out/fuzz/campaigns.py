"""What every fuzzing probe shares: how one campaign is kept apart from the next, the
``counterexample`` sensor that reads what any of them leaves, and the ``code`` subject.

**A campaign shares nothing with another**, or the limit a clean run gives is false. Each has a
seed of its own, drawn from the trial's, and a scratch directory of its own, which is its
temporary directory and goes when it ends (:func:`scratch`); whatever a tool would remember
from one search to the next (an example database, a corpus it grew) is kept in there. An input
that broke a program is run again from another, so that a failure that needs what the search left
behind is not taken for one the input makes.

**Whose failure.** A tool that is missing, breaks or runs out of time, and a search that tried
nothing, are the harness's: nothing was searched, so there is neither a counterexample nor a
clean campaign. A counterexample is an observation, never a failure.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from contextlib import asynccontextmanager, contextmanager
from glob import glob
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

from gnx.config import Config
from pydantic import Field

from ix.adapters._out.processes import without_secrets
from ix.extension import (
    Campaign,
    Counterexample,
    Files,
    HarnessError,
    Requirement,
    Sensed,
    Target,
    placeholders,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping, Sequence

    from ix.extension import Interaction

#: How long past a campaign's ``timeout`` the run waits for the probe to give up, before it
#: records a harness timeout of its own.
BACKSTOP_S = 30.0

#: How many times what a tool found is run again, each time in a process of its own; it counts
#: only when it fails every time. Once is not enough: a property that fails one time in three,
#: whatever the input, would pass for a counterexample in a third of the campaigns.
REPLAYS = 5

#: The most of an input or of what a tool said a record keeps, in characters.
KEPT = 4000


def campaign_seed(seed: int) -> int:
    """A trial's seed as every tool can take it: from 1 to 2^31 - 1. libFuzzer reads 0 as
    "choose one", and a larger one overflows some parsers."""
    return seed % (2**31 - 1) + 1


def clipped(text: str, limit: int = KEPT) -> str:
    text = without_secrets(text.strip())
    return text if len(text) <= limit else f"{text[:limit]}... ({len(text)} characters)"


async def fails_again(replay: Callable[[], Awaitable[bool]]) -> bool:
    """Whether what was found fails each of :data:`REPLAYS` times ``replay`` runs it again; the
    first time it does not is enough to say no."""
    for _ in range(REPLAYS):
        if not await replay():
            return False
    return True


@asynccontextmanager
async def limited(timeout_s: float) -> AsyncIterator[None]:
    """A campaign's whole time, the replay of what it finds included."""
    try:
        async with asyncio.timeout(timeout_s):
            yield
    except TimeoutError:
        raise HarnessError(
            "timeout",
            f"the campaign ran past its timeout of {timeout_s:g}s, so it was not carried out: "
            "give it longer, or fewer inputs",
        ) from None


@contextmanager
def scratch(seed: int) -> Iterator[tuple[Path, dict[str, str]]]:
    """A campaign's own directory, and the environment its tool runs in: this process's, with
    its temporary directory in there and Python's hashes drawn from the campaign's seed."""
    with tempfile.TemporaryDirectory(prefix="ix-campaign-") as made:
        temporary = Path(made, "tmp")
        temporary.mkdir()
        yield Path(made), {**os.environ, "TMPDIR": str(temporary), "PYTHONHASHSEED": str(seed)}


def record(
    *,
    tool: str,
    version: str,
    seed: int,
    inputs_tried: int | None,
    distinct_failures: int,
    counterexamples: Sequence[Counterexample],
    notes: Sequence[str] = (),
) -> dict[str, Campaign]:
    """What a fuzzing probe returns: the facet ``campaign``, held by whether what the tool
    found failed again."""
    repeated = any(found.repeated for found in counterexamples)
    return {
        "campaign": Campaign(
            tool=tool,
            version=version,
            seed=seed,
            inputs_tried=inputs_tried,
            property_held=True if not counterexamples else False if repeated else None,
            distinct_failures=distinct_failures,
            counterexamples=tuple(counterexamples),
            notes=tuple(notes),
        )
    }


class CounterexampleSensor:
    """What a campaign found: whether the property held, how many different failures there
    were and how many inputs were tried. A campaign whose counterexample did not fail again
    says nothing of ``property_held``, and the detail holds what was found
    (``unrepeated``); one that did is there as ``counterexample``."""

    def watch(self, target: Target) -> None:
        return None

    async def sense(self, interaction: Interaction, *, truth: Mapping[str, Any]) -> Sensed:
        found = Campaign.of(interaction)
        values: dict[str, bool | float] = {"distinct_failures": float(found.distinct_failures)}
        if found.inputs_tried is not None:
            values["inputs_tried"] = float(found.inputs_tried)
        detail: dict[str, Any] = {"tool": found.tool, "seed": found.seed}
        if found.notes:
            detail["notes"] = list(found.notes)
        if found.property_held is not None:
            values["property_held"] = found.property_held
        if found.smallest is not None:
            detail["counterexample"] = found.smallest.document()
        elif found.counterexamples:
            detail["unrepeated"] = found.counterexamples[0].document()
        return Sensed(values=values, detail=detail)


class CodeConfig(Config):
    """The ``code`` subject's options."""

    files: Annotated[tuple[str, ...], Files()] = Field(
        description="the files and folders tested, the test's own among them, relative to the "
        "experiment: digested as what was tested, so a change after registration is a deviation"
    )


class CodeSubject:
    """Code that nothing has to start: the subject of a probe that runs it itself. ``files``
    are what is tested, digested as such; a file that is not there is refused before a run."""

    def __init__(self, config: CodeConfig) -> None:
        self._config = config

    def requirements(self, *, base: str) -> list[Requirement]:
        named = [file for file in self._config.files if not placeholders(file)]
        missing = [file for file in named if not glob(os.path.join(base, file))]
        return [
            Requirement(
                need="every file the subject names is there",
                holds=not missing,
                why=f"nothing at {', '.join(missing)}" if missing else "",
                fix="correct the paths: they are relative to the experiment" if missing else "",
            )
        ]

    @asynccontextmanager
    async def reach(self, name: str, *, base: str) -> AsyncIterator[Target]:
        yield Target(subject=name)
