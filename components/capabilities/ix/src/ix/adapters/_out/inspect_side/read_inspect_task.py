"""What an Inspect task holds, read in the task's own environment before any sample runs: its
samples, each with the sandbox it would run in and a digest of what it asks, and what the task
computes over more than one run of a sample.

Run by the task's Python as a program: the task and its arguments come as JSON on standard
input, and what was read goes as JSON to the file the one argument names, so nothing the task
prints is taken for it. ix imports :func:`digest_of` from here, so that a sample read now and
the same sample in a log are digested by one function; Inspect is imported only when the file
is run.

Loading a task by its name is ``inspect_ai._eval.loader``'s: Inspect publishes no other way,
and it is the function ``inspect eval`` calls.
"""

from __future__ import annotations

import hashlib
import json
import sys
from typing import Any


def _text(content: Any) -> str:
    """The text of an input, a target or a message's content, as a log writes it."""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        return str(content["text"]) if "text" in content else _text(content.get("content", ""))
    if isinstance(content, (list, tuple)):
        return "\n".join(_text(item) for item in content)
    return str(content)


def digest_of(asked: Any, target: Any) -> str:
    """The digest of what a sample asks: the text of its input and of its target."""
    said = json.dumps([_text(asked), _text(target)], ensure_ascii=False)
    return f"sha256:{hashlib.sha256(said.encode('utf-8')).hexdigest()}"


def _plain(asked: Any) -> Any:
    """An input as a log writes it: text, or its messages as mappings."""
    return asked if isinstance(asked, str) else [message.model_dump() for message in asked]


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
            "digest": digest_of(_plain(sample.input), sample.target),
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
