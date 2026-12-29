"""What the analysis promises of every design, looked for a breach of over many drawn ones.

A design is drawn with its table: what each trial read, or that the subject or the harness failed
it. One bound is then moved to where its decision only just does not hold (or only just fails), so
the least help from a change shows.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import pytest

from ix.domain.analysis import Analysis, analyze
from ix.domain.design import Design
from ix.domain.run import CALIBRATION, Interaction, Reading, Trial, cell_key, turns

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from ix.domain.analysis import Finding

#: What a trial read, by metric; or who failed it.
type Read = dict[str, Any] | str
#: A turn: its role, subject and block (repeat, cell, probe).
type Turn = tuple[str, str, int, int, int]

CRASHED, LOST = "subject", "harness"
TURNED = {">": "<", ">=": "<=", "<": ">", "<=": ">=", "higher": "lower", "lower": "higher"}


@dataclass(frozen=True)
class Drawn:
    design: Design
    table: dict[Turn, Read]
    #: The order of the tables' rows, and what each subject is called.
    order: tuple[Turn, ...] = ()
    names: dict[str, str] = field(default_factory=dict)

    def analyze(self) -> Analysis:
        shapes = {metric.name: metric.shape for metric in self.design.metrics}
        trials, interactions, readings = [], [], []
        seqs = {turn: seq for seq, turn in enumerate(self.table)}
        for turn in self.order or self.table:
            role, subject, repeat, cell, probe = turn
            read = self.table[turn]
            of: dict[str, Any] = {
                "seq": seqs[turn],
                "role": role,
                "subject": self.names.get(subject, subject),
            }
            block = {"repeat": repeat, "cell": {"size": cell}, "probe": f"p{probe}"}
            trials.append(Trial.model_validate({**of, **block, "seed": 0}))
            owner = read if isinstance(read, str) else None
            failure = {"owner": owner, "reason": "test"} if owner else None
            ran = {**of, "started_ns": 0, "duration_ns": 1, "failure": failure}
            interactions.append(Interaction.model_validate(ran))
            for name, value in ({} if isinstance(read, str) else read).items():
                row = {**of, "sensor": "s", "metric": name, "shape": shapes[name]}
                if isinstance(value, tuple):
                    row["statistics"] = {"events": value[0], "units": value[1]}
                else:
                    row["value"] = value
                readings.append(Reading.model_validate(row))
        return analyze(self.design, trials, interactions, readings)

    def changed(self, **changes: Any) -> Drawn:
        """The same table under a design that differs so."""
        written = self.design.model_dump(by_alias=True) | changes
        return replace(self, design=Design.model_validate(written))

    def having(self, turn: Turn, read: Read) -> Drawn:
        return replace(self, table={**self.table, turn: read})


def _value(rnd: random.Random, shape: str, chance: float) -> Any:
    if shape == "boolean":
        return rnd.random() < chance
    if shape == "count":
        return sum(rnd.random() < chance for _ in range(10)), 10
    return round(10 * chance + rnd.gauss(0, 1), 2) + 20


def _bound(rnd: random.Random, metric: dict[str, Any], margin: bool) -> dict[str, Any]:
    rate = metric["shape"] != "scalar"
    if margin:
        basis = "points" if rate else rnd.choice(["relative", "absolute"])
        return {"margin": {"value": rnd.choice([5, 20, 60]), "basis": basis}}
    value = rnd.choice([0.05, 0.3, 0.7, 0.95]) if rate else rnd.choice([15.0, 22.0, 28.0, 40.0])
    return {"threshold": {"op": rnd.choice([">", ">=", "<", "<="]), "value": value}}


def draw(rnd: random.Random, *, repeats: int | None = None, loses: bool = True) -> Drawn:
    """A design and what its trials read."""
    comparison = rnd.choice(
        ["superiority", "non-inferiority", "non-inferiority", "equivalence", ""]
    )
    compares = bool(comparison)
    metrics = [
        {
            "name": name,
            "shape": rnd.choice(["boolean", "boolean", "boolean", "count", "scalar"]),
            "direction": rnd.choice(["higher", "lower"]),
        }
        for name in ("first", "second")
    ]
    guardrails = [
        {"metric": metric["name"], **_bound(rnd, metric, compares and rnd.random() < 0.5)}
        for metric in rnd.choices(metrics, k=rnd.choice([0, 0, 0, 1, 2]))
    ]
    primary: dict[str, Any] = {"metric": "first"}
    if metrics[0]["shape"] == "scalar":
        primary["estimator"] = rnd.choice(["mean", "median"])
    asked = {} if comparison == "superiority" else _bound(rnd, metrics[0], compares)
    subjects = ["old", "new", "newer"][: rnd.choice([2, 2, 3])] if comparison else ["new"]
    design = Design.model_validate(
        {
            "experiment": "drawn",
            "genre": "ix.v1.genre.drawn",
            "roles": [
                {"subject": s, "role": "control" if s == "old" else "variant", "type": "t"}
                for s in subjects
            ],
            "control": "old" if comparison else None,
            "comparison": comparison or None,
            "primary": primary,
            "guardrails": guardrails,
            "covers": rnd.choice(["these-probes", "probes-like-these"]),
            "metrics": metrics,
            "repeats": repeats or rnd.choice([1, 1, 2, 3]),
            "seed": 0,
            "order": "interleaved",
            "calibration": rnd.choice(["none", "aa"]) if comparison else "none",
            "analysis": {"id": f"ix.v1.analysis.{'compare' if comparison else 'evaluate'}"},
            "verdict_form": "three-way",
            "report": [],
            **asked,
        }
    )
    probes, cells = rnd.choice([3, 5, 8, 12, 20, 40]), rnd.choice([1, 1, 1, 2])
    chances = {s: rnd.choice([0.0, 0.1, 0.5, 0.9, 1.0]) for s in subjects}
    if rnd.random() < 0.7:  # most subjects are alike
        chances = dict.fromkeys(subjects, chances[subjects[0]])
    drifts = rnd.random() < 0.2  # the A/A turn may read as another subject would
    again = rnd.choice([0.0, 0.5, 1.0]) if drifts else chances[subjects[0]]
    crash = {s: rnd.choice([0, 0, 0, 0.05, 0.3]) for s in subjects}
    lose = {s: rnd.choice([0, 0, 0.1, 0.4]) if loses else 0 for s in subjects}
    down, gone = rnd.choice([0, 0, 0.1, 0.4]), rnd.choice([0, 0, 0.3]) if loses else 0
    table: dict[Turn, Read] = {}
    for repeat in range(1, design.repeats + 1):
        for cell in range(cells):
            for probe in range(probes):
                block = rnd.random()  # a block may take every subject down, or the harness
                for subject, role in turns(design):
                    chance = again if role == CALIBRATION else chances[subject]
                    read: Read = {m.name: _value(rnd, m.shape, chance) for m in design.metrics}
                    if block < down or rnd.random() < crash[subject]:
                        read = CRASHED
                    if block > 1 - gone or rnd.random() < lose[subject]:
                        read = LOST
                    table[role, subject, repeat, cell, probe] = read
    return Drawn(design, table)


def on_the_edge(rnd: random.Random, drawn: Drawn, of: str) -> Drawn:
    """``drawn`` with the bound of one decision moved to where it only just does not hold, or
    fails."""
    at = rnd.randrange(1 + len(drawn.design.guardrails))
    decided = [finding.decisions[at] for finding in drawn.analyze().findings]
    ends = next((d.interval for d in decided if d.interval), None)
    if ends is None or decided[0].form == "superiority":
        return drawn
    written = drawn.design.model_dump(by_alias=True)
    asked = written["guardrails"][at - 1] if at else written
    low, high = (ends.low, ends.high) if of == "holds" else (ends.high, ends.low)
    if decided[0].form == "threshold":
        up = asked["threshold"]["op"][0] == ">"
        asked["threshold"]["value"] = low + 1e-6 if up else high - 1e-6
    else:
        if decided[0].better == "lower":
            low, high = -high, -low
        edge = max(-low, high) if decided[0].form == "equivalence" else -low
        if edge < 0.01:
            return drawn
        asked["margin"]["value"] = edge - 1e-6
    return drawn.changed(**written)


def _one(rnd: random.Random, fits: Callable[[Design], bool]) -> Drawn:
    while not fits((drawn := draw(rnd)).design):
        pass
    return drawn


def _some(rnd: random.Random, drawn: Drawn, those: Callable[[Turn, Read], bool]) -> list[Turn]:
    turns = [turn for turn, read in drawn.table.items() if those(turn, read)]
    return rnd.sample(turns, min(5, len(turns)))


def a_crash_never_helps(rnd: random.Random) -> Iterator[str]:
    """One more of a variant's trials crashing turns no finding into ``holds``; nor any decision,
    where the crash is counted in its rate."""
    drawn = on_the_edge(rnd, draw(rnd), "holds")
    before = drawn.analyze().findings
    for turn in _some(rnd, drawn, lambda t, read: t[0] == "variant" and isinstance(read, dict)):
        for was, now in zip(before, drawn.having(turn, CRASHED).analyze().findings, strict=True):
            pairs: list[tuple[Any, Any]] = [(was, now)]
            if "counted as a failure" in now.reason:
                pairs += zip(was.decisions, now.decisions, strict=True)
            for one, other in pairs:
                if one.outcome != "holds" == other.outcome:
                    yield f"{turn} crashes: {one!r} became {other!r}"


def a_loss_never_helps(rnd: random.Random) -> Iterator[str]:
    """The harness losing one more trial turns nothing that fails into ``holds``: no decision, and
    no finding unless what it lost is the subject's crash (``TestWhatOneTrialTurns``)."""
    drawn = on_the_edge(rnd, draw(rnd), "fails")
    before = drawn.analyze().findings
    for turn in _some(rnd, drawn, lambda _, read: read != LOST):
        for was, now in zip(before, drawn.having(turn, LOST).analyze().findings, strict=True):
            pairs: list[tuple[Any, Any]] = [*zip(was.decisions, now.decisions, strict=True)]
            if drawn.table[turn] != CRASHED:
                pairs.append((was, now))
            for one, other in pairs:
                if (one.outcome, other.outcome) == ("fails", "holds"):
                    yield f"{turn} is lost: {one!r} became {other!r}"


def the_controls_crash_never_helps(rnd: random.Random) -> Iterator[str]:
    """The control crashing in one more block, alone or with every variant that ran, turns no claim
    of no worse or of the same into ``holds``. Two cases are left out, where the crash is counted
    and that is false for a reason (``TestWhatOneTrialTurns``). A loss is measured from what the
    control did, so where it crashed there is none to see. And for probes like these, the other
    repeats of a probe go on to speak for it."""
    asked = ("non-inferiority", "equivalence")
    drawn = on_the_edge(rnd, _one(rnd, lambda design: design.comparison in asked), "holds")
    design = drawn.design
    speaks = design.covers == "probes-like-these" and design.repeats > 1
    before = drawn.analyze().findings
    for turn in _some(rnd, drawn, lambda t, read: t[0] == "control" and isinstance(read, dict)):
        alone = drawn.having(turn, CRASHED)
        shared = {
            t: CRASHED if t[2:] == turn[2:] and read != LOST else read
            for t, read in alone.table.items()
        }
        for after in (alone, replace(alone, table=shared)):
            for was, now in zip(before, after.analyze().findings, strict=True):
                if "counted as a failure" in now.reason and (
                    speaks or _worse(drawn, was, drawn.table[turn], turn)
                ):
                    continue
                if was.outcome != "holds" == now.outcome:
                    yield f"{turn} crashes: {was!r} became {now!r}"


def _worse(drawn: Drawn, finding: Finding, theirs: Any, turn: Turn) -> bool:
    """Whether the variant did worse than the control in the block of ``turn``."""
    ours: Any = drawn.table["variant", finding.subject, *turn[2:]]
    better = {d.metric: d.better for d in finding.decisions if d.form == "non-inferiority"}
    return ours != LOST and any(
        theirs[metric] == (way == "higher") and (ours == CRASHED or ours[metric] != theirs[metric])
        for metric, way in better.items()
    )


def a_worse_reading_never_helps(rnd: random.Random) -> Iterator[str]:
    """One reading of a variant's made worse turns no decision on it into ``holds``, and one made
    better turns none into ``fails``. Two kinds are left out, where that is false for a reason: a
    mean and a pooled count, whose interval narrows when an outlier comes nearer the rest; and
    the same, which better by too much is not."""
    worse = rnd.random() < 0.5
    drawn = on_the_edge(rnd, _one(rnd, _moves_one_way), "holds" if worse else "fails")
    before = drawn.analyze().findings
    up = (_wanted(drawn.design) == {"higher"}) != worse
    for turn in _some(rnd, drawn, lambda t, read: t[0] == "variant" and isinstance(read, dict)):
        read: Any = drawn.table[turn]
        moved = drawn.having(turn, {**read, "first": _moved(rnd, read["first"], up)})
        for was, now in zip(before, moved.analyze().findings, strict=True):
            for one, other in zip(was.decisions, now.decisions, strict=True):
                if one.outcome != other.outcome == ("holds" if worse else "fails"):
                    yield f"{turn} reads {'worse' if worse else 'better'}: {one!r} became {other!r}"


def _wanted(design: Design) -> set[str]:
    """Which way the decisions on the first metric want it to go."""
    bounds = [design.threshold, *(g.threshold for g in design.guardrails if g.metric == "first")]
    named = {">": "higher", "<": "lower"}
    found = {named[bound.op[0]] for bound in bounds if bound}
    if design.control or None in bounds[1:]:
        found.add(design.metrics[0].direction)
    return found


def _moves_one_way(design: Design) -> bool:
    shape, estimator = design.metrics[0].shape, design.primary and design.primary.estimator
    spreads = shape == "count" and design.covers == "these-probes" or estimator == "mean"
    refs = {g.estimator for g in design.guardrails if g.metric == "first" and shape == "scalar"}
    same = design.comparison == "equivalence"
    return not (spreads or refs or same) and len(_wanted(design)) == 1


def _moved(rnd: random.Random, value: Any, up: bool) -> Any:
    if isinstance(value, bool):
        return up
    if isinstance(value, tuple):
        return rnd.randint(value[0], value[1]) if up else rnd.randint(0, value[0]), value[1]
    return value + (1 if up else -1) * rnd.expovariate(1)


def half_the_blocks_must_be_read(rnd: random.Random) -> Iterator[str]:
    """Where fewer than half the planned blocks gave a value on every side, no decision holds or
    fails and no A/A check is stable; and no worse holds only where half did without counting the
    control's crashes."""
    drawn = on_the_edge(rnd, draw(rnd), rnd.choice(["holds", "fails"]))
    compares = drawn.design.control is not None
    found = drawn.analyze()

    def short(cell: int, sides: list[tuple[str, str]], valued: set[str]) -> bool:
        blocks = {turn[2:] for turn in drawn.table if turn[3] == cell}
        reads = [[drawn.table[*side, *block] for side in sides] for block in blocks]
        given = [all(isinstance(r, dict) or r in valued for r in read) for read in reads]
        return sum(given) < len(given) / 2

    for f in found.findings:
        cell = int(f.cell["size"])
        valued = {CRASHED} if "counted as a failure" in f.reason else set()
        for d in f.decisions:
            sides = [("variant", f.subject)]
            if d.form != "threshold":
                sides.append(("control", "old"))
            if d.outcome != "inconclusive" and short(cell, sides, valued):
                yield f"half was not read: {d!r}"
            if (
                d.form == "non-inferiority"
                and d.outcome == "holds"
                and short(cell, sides[1:], set())
            ):
                yield f"the control failed over half: {d!r}"
        twice = [("control", "old"), (CALIBRATION, "old")]
        for c in found.calibration if compares else ():
            if c.cell == f.cell and c.stable is not None and short(cell, twice, valued):
                yield f"half was not read: {c!r}"


def all_must_hold(rnd: random.Random) -> Iterator[str]:
    """A finding holds only if its every decision does, and the run only if every finding does and
    every A/A check is stable."""
    found = on_the_edge(rnd, draw(rnd), rnd.choice(["holds", "fails"])).analyze()
    for f in found.findings:
        if f.outcome == "holds" and {d.outcome for d in f.decisions} != {"holds"}:
            yield f"{f!r}"
    stable = all(check.stable for check in found.calibration)
    if found.outcome == "holds" and not (
        stable and {f.outcome for f in found.findings} == {"holds"}
    ):
        yield f"{found!r}"


def _differ(
    one: Analysis, other: Analysis, *, names: dict[str, str] | None = None, more: bool = False
) -> str:
    """What the two do not say alike. With ``more`` blocks of the same probes in the other, the
    range for these probes narrows, and the A/A check, which reads blocks, may be made at last."""

    def said(found: Analysis) -> dict[Any, tuple[Any, ...]]:
        rows: dict[Any, tuple[Any, ...]] = {
            "verdict": (None if more else found.outcome, found.family)
        }
        levels = [d.decided_at for f in found.findings for d in f.decisions]
        for f in found.findings:
            who = ((names or {}).get(f.subject, f.subject), cell_key(f.cell))
            rows[who] = (f.outcome,)
            for i, d in enumerate(f.decisions):
                wide = [
                    e.high - e.low if e else -1.0 for e in (d.interval, None if more else d.other)
                ]
                level, allowed = d.decided_at or 0.0, d.allowed or 0.0
                # Holm gives tied decisions their steps in any order, and which of them gets
                # which moves no outcome.
                if sum(pytest.approx(level, rel=1e-6) == other for other in levels) > 1:
                    allowed = 0.0
                if d.decided_at is None or level > 0.99:  # on the bound: rounding picks the side
                    level = allowed = 1.0
                rows[who, i] = (d.outcome, d.n, level, allowed, *wide)
        for c in () if more else found.calibration:
            rows["check", c.metric, c.estimator, c.unit, cell_key(c.cell)] = (str(c.stable), c.n)
        return rows

    ours, theirs = said(one), said(other)
    assert ours.keys() == theirs.keys()
    return "; ".join(
        f"{key}: {ours[key]} is not {theirs[key]}"
        for key in ours
        if any(
            a != b if isinstance(a, str) or a is None else a != pytest.approx(b, abs=1e-4)
            for a, b in zip(ours[key], theirs[key], strict=True)
        )
    )


def names_and_order_say_nothing(rnd: random.Random) -> Iterator[str]:
    drawn = on_the_edge(rnd, draw(rnd), rnd.choice(["holds", "fails"]))
    order = tuple(rnd.sample(list(drawn.table), len(drawn.table)))
    names = {"old": "z", "new": "y", "newer": "a"}
    roles = [r.model_dump() | {"subject": names[r.subject]} for r in drawn.design.roles]
    control = drawn.design.control and names[drawn.design.control]
    renamed = drawn.changed(roles=rnd.sample(roles, len(roles)), control=control)
    if said := _differ(
        drawn.analyze(),
        replace(renamed, order=order, names=names).analyze(),
        names={v: k for k, v in names.items()} | {k: k for k in names},
    ):
        yield said


def _turned(drawn: Drawn) -> Drawn:
    """The same trials, their first metric read the other way round."""
    design = drawn.design.model_dump(by_alias=True)
    metric = design["metrics"][0]
    metric["direction"] = TURNED[metric["direction"]]
    one = 0 if metric["shape"] == "scalar" else 1
    for holder in (design, *design["guardrails"]):
        if holder.get("metric", "first") == "first" and (bound := holder["threshold"]):
            bound |= {"op": TURNED[bound["op"]], "value": one - bound["value"]}

    def turn(value: Any) -> Any:
        if isinstance(value, bool):
            return not value
        return (value[1] - value[0], value[1]) if isinstance(value, tuple) else -value

    table = {
        at: read if isinstance(read, str) else {**read, "first": turn(read["first"])}
        for at, read in drawn.table.items()
    }
    return Drawn(Design.model_validate(design), table)


def the_way_round_says_nothing(rnd: random.Random) -> Iterator[str]:
    drawn = on_the_edge(rnd, draw(rnd), rnd.choice(["holds", "fails"]))
    if said := _differ(drawn.analyze(), _turned(drawn).analyze()):
        yield said


def repeating_what_never_varies_says_nothing(rnd: random.Random) -> Iterator[str]:
    """Under a claim about probes like these. The A/A turn reads what the control does."""
    once = draw(rnd, repeats=1, loses=False).changed(covers="probes-like-these")
    table = {
        turn: once.table["control", *turn[1:]] if turn[0] == CALIBRATION else read
        for turn, read in once.table.items()
    }
    once = on_the_edge(rnd, replace(once, table=table), rnd.choice(["holds", "fails"]))
    k = rnd.choice([2, 3, 5])
    again = {
        (role, subject, repeat, cell, probe): read
        for repeat in range(1, k + 1)
        for (role, subject, _, cell, probe), read in once.table.items()
    }
    if said := _differ(
        once.analyze(), replace(once.changed(repeats=k), table=again).analyze(), more=True
    ):
        yield said


PROMISES = (
    a_crash_never_helps,
    a_loss_never_helps,
    the_controls_crash_never_helps,
    a_worse_reading_never_helps,
    half_the_blocks_must_be_read,
    all_must_hold,
    names_and_order_say_nothing,
    the_way_round_says_nothing,
    repeating_what_never_varies_says_nothing,
)


@pytest.mark.parametrize("promise", PROMISES, ids=lambda promise: promise.__name__)
def test_no_drawn_design_breaks_it(promise: Callable[[random.Random], Iterator[str]]) -> None:
    assert [said for seed in range(60) for said in promise(random.Random(seed))] == []
