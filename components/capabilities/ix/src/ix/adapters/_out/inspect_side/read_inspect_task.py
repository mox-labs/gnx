"""What an Inspect task holds, read in the task's own environment before any sample runs: its
samples, each with the sandbox it would run in and a digest of what it asks, and what the task
computes over more than one run of a sample.

Run by the task's Python as a program: the task and its arguments come as JSON on standard
input, and what was read goes as JSON to the file the one argument names, so nothing the task
prints is taken for it. ix imports :func:`digest_of` from here, so that a sample read now and
the same sample in a log are digested by one function; Inspect is imported only when the file
is run.

Loading a task by its name is ``inspect_ai._eval.loader``'s: Inspect publishes no other way,
and it is the function ``inspect eval`` calls. A sample is digested as the function that writes a
log writes it, so that the one in a log is the same to the last field.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import sys
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

#: What a message holds beside text, by the type of the part, which is also the key that holds
#: its data or its address.
MEDIA = ("image", "audio", "video", "document")


def _media(asked: Any) -> list[dict[str, Any]]:
    """The parts of an input's messages that are not text."""
    contents = [] if isinstance(asked, str) else [message["content"] for message in asked]
    parts = [part for said in contents if not isinstance(said, str) for part in said]
    return [part for part in parts if part["type"] in MEDIA]


def digest_of(
    sample: Mapping[str, Any],
    aside: Mapping[str, str] | None = None,
    addresses: Sequence[str | None] = (),
) -> str:
    """The digest of what a sample asks: its input whole (roles, images), its target, choices,
    setup and metadata, and the names of its files, whose content no log keeps.

    A log opens with the same sample, but has long text ``aside``, and an image's data where the
    task gave its address. ``addresses`` are those only a request would read, so that no digest of
    the task could be over their data: one for each image or other medium, None for the rest."""

    def whole(value: Any) -> Any:
        if isinstance(value, str):
            return (aside or {}).get(value.removeprefix("attachment://"), value)
        if isinstance(value, dict):
            return {key: whole(one) for key, one in value.items()}
        if isinstance(value, list):
            return [whole(one) for one in value]
        # Inspect writes a NaN as itself in a log's events, and as null elsewhere.
        return None if isinstance(value, float) and not math.isfinite(value) else value

    asks = {key: whole(sample.get(key)) for key in ("target", "choices", "setup", "metadata")}
    asked = whole(sample["input"])
    given = dict(enumerate(addresses))
    for at, part in enumerate(_media(asked)):
        held = part[part["type"]]
        # Inspect works out what kind of data it is once it has read it.
        part.pop("mime_type", None)
        if _is_data(held):
            part[part["type"]] = given.get(at) or held.partition(",")[2]
    if not isinstance(asked, str):  # each load gives a message another id
        asked = [{**message, "id": None} for message in asked]
    said = json.dumps([asked, asks, sorted(sample.get("files") or ())], sort_keys=True)
    return f"sha256:{hashlib.sha256(said.encode()).hexdigest()}"


def _is_data(held: str) -> bool:
    return held.startswith("data:")


def _asks(sample: Any) -> dict[str, Any]:
    """The digest of a sample a task holds, over the data of each image or other medium that is
    in a file, as Inspect reads it when the sample begins; and the ``addresses`` of the others."""
    from inspect_ai._util.json import to_json_str_safe

    held = json.loads(to_json_str_safe(sample))
    media = _media(held["input"])
    for part in media:
        if os.path.isfile(name := part[part["type"]]):
            with open(name, "rb") as file:
                part[part["type"]] = f"data:,{base64.b64encode(file.read()).decode()}"
    named = [part[part["type"]] for part in media]
    return {
        "digest": digest_of(held),
        "addresses": [None if _is_data(name) else name for name in named],
    }


def read(spec: str, arguments: dict[str, Any]) -> dict[str, Any]:
    from inspect_ai._eval.loader import load_tasks
    from inspect_ai.scorer._reducer import reducer_log_names

    tasks = load_tasks([spec], arguments)
    if len(tasks) != 1:
        raise ValueError(f"{spec} names {len(tasks)} tasks; name one, as in file.py@task")
    (task,) = tasks
    samples: dict[str, dict[str, Any]] = {}
    # A sample with no id is numbered from 1 in the order the dataset holds it, as Inspect does.
    for number, sample in enumerate(task.dataset, start=1):
        # The task's sandbox decides over the sample's: inspect_ai's resolve_sandbox.
        sandbox = task.sandbox or sample.sandbox
        samples[str(sample.id if sample.id is not None else number)] = {
            "sandbox": sandbox.type if sandbox else None,
            **_asks(sample),
        }
    return {
        "samples": samples,
        "time_limit": task.time_limit,
        "reducers": reducer_log_names(task.epochs_reducer) or [],
    }


if __name__ == "__main__":
    asked = json.load(sys.stdin)
    found = read(asked["task"], asked["task_args"])
    with open(sys.argv[1], "w", encoding="utf-8") as sink:
        json.dump(found, sink)
