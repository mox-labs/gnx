"""A small program that keeps libFuzzer's protocol, in place of one built with libFuzzer: its
flags, its corpus, its artifact file, its closing statistics and its exit codes. No real fuzzer
is run by the tests that use it.

The first argument says how it behaves: ``crash`` breaks on an input that starts with ``!``, and
``talks`` too, after it wrote a great deal; ``clean`` never breaks; ``once`` breaks while searching
and not when given the input again; ``leftovers`` breaks only where a search was run before;
``starts-once`` finds an input and then starts no more; ``dies`` exits with an error and no input;
``silent`` says nothing of what it tried.
"""

import hashlib
import json
import os
import sys
from pathlib import Path

how, *rest = sys.argv[1:]
flags = dict(a.lstrip("-").split("=", 1) for a in rest if a.startswith("-") and "=" in a)
paths = [Path(a) for a in rest if not a.startswith("-")]
LEFT = [Path("left"), Path(os.environ.get("TMPDIR", "."), "left")]


def broken() -> None:
    print("==7==ERROR: AddressSanitizer: heap-buffer-overflow", file=sys.stderr)
    print("SUMMARY: AddressSanitizer: heap-buffer-overflow parse.c:7:3 in parse", file=sys.stderr)
    sys.exit(77)


for path in paths:
    if path.is_file():  # one input, run once
        if how == "starts-once":
            print("cannot open shared object", file=sys.stderr)
            sys.exit(1)
        print(f"Running: {path}", file=sys.stderr)
        data = path.read_bytes()
        if how == "talks":
            print("parsing\n" * 20_000, file=sys.stderr)
        if how in ("crash", "talks") and data.startswith(b"!"):
            broken()
        if how == "leftovers" and any(left.exists() for left in LEFT):
            broken()
        print(f"Executed {path} in 0 ms", file=sys.stderr)
        sys.exit(0)

corpus = paths[0]
runs = int(flags["runs"])
seen = {"seed": flags["seed"], "corpus": sorted(p.name for p in corpus.iterdir())}
(corpus / "found-by-this-campaign").write_text("grown")
if log := os.environ.get("FUZZ_TARGET_LOG"):
    with open(log, "a") as sink:
        sink.write(json.dumps({**seen, "cwd": os.getcwd(), "tmp": os.environ["TMPDIR"]}) + "\n")
if how == "dies":
    print("cannot open shared object", file=sys.stderr)
    sys.exit(1)
if how == "silent":
    sys.exit(0)
print(f"INFO: Seed: {flags['seed']}\nstat::number_of_executed_units: {runs}", file=sys.stderr)
if how == "leftovers":
    for left in LEFT:
        left.write_text("")
if how in ("crash", "once", "leftovers", "starts-once", "talks"):
    data = b"!\x00\xff"
    name = f"crash-{hashlib.sha1(data).hexdigest()}"
    Path(flags["artifact_prefix"] + name).write_bytes(data)
    broken()
