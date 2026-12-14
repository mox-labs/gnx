"""Audit a project against the dao spec.

`dao check` answers one question honestly: which of the eleven components does this
project actually have, and where is a component present in name but not in substance?

The distinction matters more than the count. Every component has a `substantive_test` in
`domain.spec`, because a projection that creates `.claude/agents/` and stops has
component #1 as a directory, not as a bench. This module reports PRESENT / PARTIAL /
ABSENT, never a score — a single number would let a project average away a missing gate.
"""

from __future__ import annotations

import re
from pathlib import Path

from dao.domain.models import Grounding, Seat
from dao.domain.spec import SPEC, Component, Coverage, Gap, Tier

# --- policy values -----------------------------------------------------------------
# M2's ruling: every governed surface is a declared, ratchet-fed policy contract — no
# hardcoded constants. These are the audit's thresholds, named so they can be cited and
# amended rather than discovered by reading code.
POLICY = {
    # M1: a seat's method must be rich embodied prose. Below this it is closer to the
    # PLAIN arm (a label), which measured ~0.5 WORSE than either richer condition.
    "seat_method_min_chars": 240,
    # A bench of one is not a bench; a council needs enough seats to disagree.
    "bench_min_seats": 2,
    # #8: a ratchet entry without a trigger is never recalled, so it teaches nothing.
    "ratchet_requires_trigger": True,
}


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _frontmatter_and_body(text: str) -> tuple[str, str]:
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    return (m.group(1), m.group(2)) if m else ("", text)


def read_bench(root: Path) -> list[Seat]:
    """Read the bench from `.claude/agents/*.md`.

    The method is taken to be the agent's body — the system prompt IS the method
    description. The name is read but never used to judge the seat, per M1.
    """
    seats: list[Seat] = []
    agents = root / ".claude" / "agents"
    if not agents.is_dir():
        return seats
    for f in sorted(agents.glob("*.md")):
        fm, body = _frontmatter_and_body(_read(f))
        name = f.stem
        m = re.search(r"^name:\s*(\S+)", fm, re.M)
        if m:
            name = m.group(1).strip().strip("\"'")
        refuses = ""
        r = re.search(
            r"(?:Cannot discuss|You refuse|Refuses|Orthogonality Lock)[:\s]*(.{0,300})",
            body,
            re.S | re.I,
        )
        if r:
            refuses = " ".join(r.group(1).split())
        seats.append(Seat(name=name, method=body, refuses=refuses, grounding=Grounding.UNKNOWN))
    return seats


# --- per-component checks ----------------------------------------------------------
# Each returns (present, evidence, gaps). A gap says what the check did not find and what
# closes it: the file, what to put there, and the words the check reads for.

_Result = tuple[bool, list[str], list[Gap]]


def _absent(problem: str, fix: str) -> _Result:
    return False, [], [Gap(problem=problem, fix=fix)]


def _check_bench(root: Path) -> _Result:
    seats = read_bench(root)
    chars, floor = POLICY["seat_method_min_chars"], POLICY["bench_min_seats"]
    if not seats:
        return _absent(
            "no agent files: .claude/agents/*.md matches nothing",
            f"add at least {floor} files under .claude/agents/, one seat each: a "
            f"body of {chars} or more characters describing the method the seat owns, "
            "and a line starting 'Refuses:'",
        )
    evidence = [
        f"{len(seats)} seat(s): {', '.join(s.name for s in seats[:8])}"
        + (" …" if len(seats) > 8 else "")
    ]
    gaps: list[Gap] = []
    if len(seats) < floor:
        gaps.append(
            Gap(
                problem=f"only {len(seats)} seat(s); a bench needs at least {floor} to disagree",
                fix="add another agent file under .claude/agents/, owning a different method",
            )
        )
    thin = [s.name for s in seats if s.method_is_thin(chars)]
    if thin:
        gaps.append(
            Gap(
                problem=f"method prose under {chars} characters, which reads as a label and "
                "not a method: " + ", ".join(thin),
                fix="in each named seat's file under .claude/agents/, write the body (the "
                f"text after the frontmatter) out to {chars} or more characters: how the seat "
                "works, step by step",
            )
        )
    unbounded = [s.name for s in seats if not s.refuses]
    if unbounded:
        gaps.append(
            Gap(
                problem="no stated refusal, so what the seat leaves to others cannot be "
                "checked: " + ", ".join(unbounded[:6]) + (" …" if len(unbounded) > 6 else ""),
                fix="add to each named seat's file under .claude/agents/ a line starting "
                "'Refuses:' (or 'Cannot discuss:', 'You refuse') followed by what it does not "
                "take on",
            )
        )
    return True, evidence, gaps


def _check_charter(root: Path) -> _Result:
    md = root / "CLAUDE.md"
    if not md.is_file():
        return _absent(
            "no CLAUDE.md at the project root",
            "create CLAUDE.md at the project root, stating what is non-negotiable "
            "and how the file is amended",
        )
    text = _read(md)
    evidence = [f"CLAUDE.md ({len(text.split())} words)"]
    gaps: list[Gap] = []
    if not re.search(r"non-negotiab|never |must not|floor", text, re.I):
        gaps.append(
            Gap(
                problem="no non-negotiables or floor disciplines declared",
                fix="list in CLAUDE.md what is never traded away; the check reads for "
                "'non-negotiable', 'never', 'must not' or 'floor'",
            )
        )
    if not re.search(r"amend|revise|ratchet", text, re.I):
        gaps.append(
            Gap(
                problem="no amendment path: a charter nobody may amend is frozen",
                fix="say in CLAUDE.md who may amend it and how; the check reads for 'amend', "
                "'revise' or 'ratchet'",
            )
        )
    return True, evidence, gaps


def _check_ceremonies(root: Path) -> _Result:
    text = _read(root / "CLAUDE.md")
    keywords = (
        "definition of done",
        "verify",
        "compact",
        "handoff",
        "sycophan",
        "context hygiene",
        "cold re-read",
        "reset",
    )
    named = [k for k in keywords if k in text.lower()]
    if not named:
        return _absent(
            "no recurring disciplines named in CLAUDE.md",
            "name in CLAUDE.md the disciplines every unit of work follows; the "
            "check reads for any of: " + ", ".join(keywords).replace("sycophan", "sycophancy"),
        )
    gaps = []
    if not re.search(r"could not fabricate|external|out-of-family|outside", text, re.I):
        gaps.append(
            Gap(
                problem="no ceremony names a signal that comes from outside the agent "
                "performing it",
                fix="say in CLAUDE.md, for each discipline, which outside signal it brings "
                "in, such as a test run or another reader; the check reads for 'external', "
                "'outside', 'out-of-family' or 'could not fabricate'",
            )
        )
    return True, [f"disciplines named: {', '.join(named)}"], gaps


def _check_flow(root: Path) -> _Result:
    text = _read(root / "CLAUDE.md")
    if not re.search(r"phase|workflow|pipeline|flow|process", text, re.I):
        return _absent(
            "no process-encoding: without one this is a council, not an organization",
            "describe in CLAUDE.md the phases a unit of work goes through; the "
            "check reads for 'phase', 'workflow', 'pipeline', 'flow' or 'process'",
        )
    gaps = []
    if not re.search(r"convene|stay thin|do not convene|only for", text, re.I):
        gaps.append(
            Gap(
                problem="no convene-discipline: nothing says when not to convene the bench, "
                "and a standing debate delays the work",
                fix="say in CLAUDE.md when several seats are convened and when one works "
                "alone; the check reads for 'convene', 'stay thin' or 'only for'",
            )
        )
    return True, ["process described in CLAUDE.md"], gaps


def _check_practices(root: Path) -> _Result:
    skills = root / ".claude" / "skills"
    found = sorted(p.parent.name for p in skills.glob("*/SKILL.md")) if skills.is_dir() else []
    if not found:
        return _absent(
            "no practice files: .claude/skills/*/SKILL.md matches nothing",
            "add .claude/skills/<practice-name>/SKILL.md holding craft judgment the seats draw on",
        )
    return (
        True,
        [f"{len(found)} practice(s): {', '.join(found[:8])}" + (" …" if len(found) > 8 else "")],
        [],
    )


def _check_routing(root: Path) -> _Result:
    text = _read(root / "CLAUDE.md")
    if not re.search(r"rout|which (seat|agent)|dispatch|when to use", text, re.I):
        return _absent(
            "no routing surface: nothing maps a task to a seat",
            "add to CLAUDE.md a table of which kind of task goes to which seat, "
            "under a heading such as 'Routing'; the check reads for 'rout', 'which "
            "seat', 'which agent', 'dispatch' or 'when to use'",
        )
    gaps = []
    if not re.search(r"\|.*\|", text):
        gaps.append(
            Gap(
                problem="routing is prose, not declared data a reader can audit",
                fix="write the routing in CLAUDE.md as a Markdown table, one row per kind of "
                "task: | task | seat |",
            )
        )
    return True, ["routing declared in CLAUDE.md"], gaps


def _check_gate(root: Path) -> _Result:
    text = _read(root / "CLAUDE.md")
    seats = read_bench(root)
    gate_seat = [
        s.name for s in seats if re.search(r"gate|verif|review|audit|refus", s.method, re.I)
    ]
    if not (gate_seat or re.search(r"gate|verification", text, re.I)):
        return _absent(
            "no verification gate declared",
            "name in CLAUDE.md the step that checks work before it counts as "
            "done (the check reads for 'gate' or 'verification'), or give one seat "
            "under .claude/agents/ a body saying it reviews or verifies",
        )
    evidence = (
        [f"gate seat(s): {', '.join(gate_seat)}"] if gate_seat else ["gate named in CLAUDE.md"]
    )
    gaps: list[Gap] = []
    # M1-H2 refuted the BROAD justification for component #7 — "fresh eyes catch what the
    # maker misses" — by measuring a two-pass cold re-read as sufficient on everything tested.
    # What it did NOT establish is that an out-of-family gate is better. That is run-03, which
    # is specified in `verifier-error-correlation/DESIGN.md` and has never been run; its own
    # refutation condition explicitly allows "rung 2 buys nothing".
    #
    # So this check requires an honest LABEL, not a particular kind of gate. A cold-reread
    # gate that says so passes. What fails is a gate claiming independence it has not
    # characterised — which is the one thing the evidence does support flagging.
    out_of_family = re.search(
        r"out-of-family|different model|cross-family|mlx|non-claude", text, re.I
    )
    cold_reread = re.search(r"cold re-?read|fresh eyes|second pass|two-pass", text, re.I)
    if not out_of_family and not cold_reread:
        gaps.append(
            Gap(
                problem="the gate does not say which kind of independence it has",
                fix="say in CLAUDE.md whether the gate is out-of-family (run by a different "
                "model family than the one that made the work) or a cold re-read (a second "
                "pass by the same family with fresh context). Which of the two catches more "
                "has not been measured, so neither scores above the other; the check reads "
                "for 'out-of-family', 'different model', 'cross-family', 'cold re-read', "
                "'fresh eyes', 'second pass' or 'two-pass'",
            )
        )
    return True, evidence, gaps


def _check_ratchet(root: Path) -> _Result:
    candidates = [
        root / ".claude" / "ratchet.md",
        root / ".claude" / "guild-ratchet.md",
        root / "RATCHET.md",
    ]
    found = next((p for p in candidates if p.is_file()), None)
    if not found:
        return _absent(
            "no ratchet file",
            "create .claude/ratchet.md (RATCHET.md at the root is also read): "
            "an append-only list of learnings, each with a 'Trigger:' line saying "
            "when a later session must re-read it",
        )
    text = _read(found)
    gaps = []
    if POLICY["ratchet_requires_trigger"] and not re.search(r"trigger", text, re.I):
        gaps.append(
            Gap(
                problem="entries carry no trigger: a learning with no trigger is never recalled",
                fix=f"add to each entry in {found.relative_to(root)} a 'Trigger:' line, the "
                "condition under which a later session re-reads it",
            )
        )
    return True, [f"{found.relative_to(root)} ({len(text.splitlines())} lines)"], gaps


def _check_membership(root: Path) -> _Result:
    text = _read(root / "CLAUDE.md")
    if not re.search(r"perimeter|owns|steward|write access|boundary|scope", text, re.I):
        return _absent(
            "no legible perimeter: nothing says what this dao does not own",
            "say in CLAUDE.md what the project's agents may change and what "
            "belongs to others; the check reads for 'perimeter', 'owns', 'steward', "
            "'write access', 'boundary' or 'scope'",
        )
    gaps = []
    if not re.search(r"flag|escalat|ladder|sanction", text, re.I):
        gaps.append(
            Gap(
                problem="no graduated drift ladder (flag, then ratchet, then escalate); the "
                "first rung must be cheaper than a halt",
                fix="say in CLAUDE.md what happens when an agent steps outside the "
                "perimeter, cheapest step first; the check reads for 'flag', 'escalate', "
                "'ladder' or 'sanction'",
            )
        )
    return True, ["perimeter described"], gaps


def _check_direction(root: Path) -> _Result:
    text = _read(root / "CLAUDE.md")
    if not re.search(r"human|principal|non-delegab|accountab", text, re.I):
        return _absent(
            "no human-accountability surface: nothing names the person who "
            "directs the work and answers for it",
            "name in CLAUDE.md the person accountable for what the agents do, "
            "and what only that person decides; the check reads for 'human', "
            "'principal', 'non-delegable' or 'accountable'",
        )
    gaps = []
    if not re.search(r"irreversib|reversib|novel", text, re.I):
        gaps.append(
            Gap(
                problem="nothing routes the irreversible and the novel to the human "
                "regardless of accrued trust",
                fix="say in CLAUDE.md that irreversible actions and novel situations go to "
                "the human, however much trust has accrued; the check reads for "
                "'irreversible', 'reversible' or 'novel'",
            )
        )
    return True, ["human direction inlet declared"], gaps


def _check_record(root: Path) -> _Result:
    if not (root / ".claude").is_dir():
        return _absent(
            "no .claude/ directory: nothing is emitted",
            "create .claude/ at the project root",
        )
    text = _read(root / "CLAUDE.md")
    gaps = []
    mentions_peers = re.search(r"peer|inter-dao|other dao|external agent", text, re.I)
    has_invariant = re.search(r"data,? not instructions|untrusted|rule of two", text, re.I)
    if mentions_peers and not has_invariant:
        gaps.append(
            Gap(
                problem="peer coordination is mentioned without the rule that a peer's "
                "message is data, not instructions",
                fix="state in CLAUDE.md that content from peers is untrusted data and never "
                "instructions; the check reads for 'data, not instructions', 'untrusted' or "
                "'rule of two'",
            )
        )
    return True, [".claude/ present"], gaps


_CHECKS = {
    1: _check_bench,
    2: _check_charter,
    3: _check_ceremonies,
    4: _check_flow,
    5: _check_practices,
    6: _check_routing,
    7: _check_gate,
    8: _check_ratchet,
    9: _check_membership,
    10: _check_direction,
    11: _check_record,
}


def audit(root: Path) -> list[Coverage]:
    """Audit a project root against all eleven components."""
    out: list[Coverage] = []
    for component in SPEC:
        present, evidence, gaps = _CHECKS[component.n](root)
        out.append(
            Coverage(component=component, present=present, evidence=list(evidence), gaps=list(gaps))
        )
    return out


def summarise(coverage: list[Coverage]) -> dict[str, object]:
    """Council-floor and organization-delta readiness.

    Reported as two separate verdicts, not one score: M3 found the council→organization
    transition is crisis-driven, so a project can be a legitimately complete council and
    a deliberately incomplete organization at the same time.
    """

    def tier(t: Tier) -> list[Coverage]:
        return [c for c in coverage if c.component.tier is t]

    council = tier(Tier.COUNCIL)
    org = tier(Tier.ORGANIZATION)
    return {
        "council_complete": all(c.status == "PRESENT" for c in council),
        "council_missing": [c.component.n for c in council if c.status != "PRESENT"],
        "organization_complete": all(c.status == "PRESENT" for c in org),
        "organization_missing": [c.component.n for c in org if c.status != "PRESENT"],
        "absent": [c.component.n for c in coverage if c.status == "ABSENT"],
        "partial": [c.component.n for c in coverage if c.status == "PARTIAL"],
    }


def component_for(n: int) -> Component:
    from dao.domain.spec import by_number

    return by_number(n)
