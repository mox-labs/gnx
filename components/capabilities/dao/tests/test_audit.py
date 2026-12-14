"""The audit must distinguish PRESENT from PARTIAL — an artifact is not a component.

These tests exist because the whole failure mode the spec guards against is a projection
that creates eleven files and claims eleven components. A directory named `agents/` with
one thin prompt in it must not read as a bench.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from dao.application.audit import POLICY, audit, read_bench, summarise
from dao.domain.spec import (
    CONDITIONAL,
    COUNCIL_FLOOR,
    ORGANIZATION_DELTA,
    SPEC,
    Tier,
)

if TYPE_CHECKING:
    from pathlib import Path

    from dao.domain.spec import Coverage

RICH = "x" * (POLICY["seat_method_min_chars"] + 50)


def _seat(
    tmp_path: Path, name: str, body: str, refuses: str = "Cannot discuss: everything else."
) -> None:
    d = tmp_path / ".claude" / "agents"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.md").write_text(f"---\nname: {name}\n---\n\n{body}\n\n{refuses}\n")


def _status(coverage: list[Coverage], n: int) -> str:
    return next(c for c in coverage if c.component.n == n).status


def test_empty_project_has_no_council_floor(tmp_path: Path) -> None:
    cov = audit(tmp_path)
    s = summarise(cov)
    assert not s["council_complete"]
    missing = s["council_missing"]
    assert isinstance(missing, list) and set(missing) == set(COUNCIL_FLOOR)


def test_spec_tiers_partition_all_eleven() -> None:
    assert len(SPEC) == 11
    tiers = [set(COUNCIL_FLOOR), set(ORGANIZATION_DELTA), set(CONDITIONAL)]
    assert set().union(*tiers) == {c.n for c in SPEC}
    for a, b in ((0, 1), (0, 2), (1, 2)):
        assert not tiers[a] & tiers[b], "tiers must be disjoint"


def test_council_floor_is_the_five_the_research_named() -> None:
    assert set(COUNCIL_FLOOR) == {1, 5, 6, 7, 10}


def test_organization_delta_is_the_five_the_research_named() -> None:
    assert set(ORGANIZATION_DELTA) == {2, 3, 4, 8, 9}


def test_component_11_is_conditional_not_organization() -> None:
    """The cut names 5 council + 5 organization = ten, then "the domain fills the rest".

    #11 is that rest, and its inter-dao half is explicitly conditional. Filing it under
    ORGANIZATION would claim the research requires something it does not.
    """
    assert set(CONDITIONAL) == {11}


def test_thin_seat_makes_the_bench_partial_not_present(tmp_path: Path) -> None:
    """A seat whose method is a one-line label is a gap, not a bench."""
    _seat(tmp_path, "terse", "Reviews things.")
    _seat(tmp_path, "rich", RICH)
    cov = audit(tmp_path)
    assert _status(cov, 1) == "PARTIAL"
    gaps = next(c for c in cov if c.component.n == 1).gaps
    thin = [g.problem for g in gaps if "reads as a label" in g.problem]
    assert len(thin) == 1 and "terse" in thin[0] and "rich" not in thin[0]


def test_single_rich_seat_is_still_not_a_bench(tmp_path: Path) -> None:
    _seat(tmp_path, "solo", RICH)
    cov = audit(tmp_path)
    assert _status(cov, 1) == "PARTIAL"
    assert any("disagree" in g.problem for g in next(c for c in cov if c.component.n == 1).gaps)


def test_seat_without_a_stated_refusal_is_flagged(tmp_path: Path) -> None:
    _seat(tmp_path, "a", RICH, refuses="")
    _seat(tmp_path, "b", RICH, refuses="")
    gaps = next(c for c in audit(tmp_path) if c.component.n == 1).gaps
    assert any("refusal" in g.problem for g in gaps)


def test_same_family_gate_claiming_independence_is_flagged(tmp_path: Path) -> None:
    """M1-H2's sharpest test: the refuted claim wearing a new hat."""
    _seat(tmp_path, "maker", RICH)
    _seat(tmp_path, "reviewer", RICH + " This seat verifies and reviews the work.")
    (tmp_path / "CLAUDE.md").write_text(
        "# Project\n\nA verification gate reviews every change independently.\n"
    )
    cov = audit(tmp_path)
    gaps = next(c for c in cov if c.component.n == 7).gaps
    assert any("kind of independence" in g.problem for g in gaps)


def test_out_of_family_gate_satisfies_the_test(tmp_path: Path) -> None:
    _seat(tmp_path, "maker", RICH)
    _seat(tmp_path, "gatekeeper", RICH + " This seat verifies the work and may refuse it.")
    (tmp_path / "CLAUDE.md").write_text(
        "# Project\n\nThe verification gate runs out-of-family via mlx-lm — a different\n"
        "model distribution, per M1-H2.\n"
    )
    cov = audit(tmp_path)
    assert not next(c for c in cov if c.component.n == 7).gaps


def test_honest_cold_reread_label_also_satisfies_it(tmp_path: Path) -> None:
    """The cheap floor is acceptable — as long as it is labelled, not oversold."""
    _seat(tmp_path, "maker", RICH)
    _seat(tmp_path, "checker", RICH + " This seat reviews and may refuse.")
    (tmp_path / "CLAUDE.md").write_text(
        "# Project\n\nGate: a mandated cold re-read pass. This is the cheap floor, not an\n"
        "out-of-family anchor, and is labelled as such.\n"
    )
    cov = audit(tmp_path)
    assert not next(c for c in cov if c.component.n == 7).gaps


def test_ratchet_without_trigger_is_partial(tmp_path: Path) -> None:
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "ratchet.md").write_text("# Ratchet\n\nWe learned a thing.\n")
    cov = audit(tmp_path)
    assert _status(cov, 8) == "PARTIAL"
    assert any("trigger" in g.problem for g in next(c for c in cov if c.component.n == 8).gaps)


def test_ratchet_with_trigger_is_present(tmp_path: Path) -> None:
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "ratchet.md").write_text(
        "# Ratchet\n\n## Learning\n\n### Future Triggers\n- On any intake, re-read this.\n"
    )
    assert _status(audit(tmp_path), 8) == "PRESENT"


def test_charter_without_amendment_path_is_partial(tmp_path: Path) -> None:
    (tmp_path / "CLAUDE.md").write_text("# Project\n\nNon-negotiable: never ship unverified.\n")
    cov = audit(tmp_path)
    assert _status(cov, 2) == "PARTIAL"
    assert any("amendment" in g.problem for g in next(c for c in cov if c.component.n == 2).gaps)


def test_direction_without_reversibility_floors_is_partial(tmp_path: Path) -> None:
    (tmp_path / "CLAUDE.md").write_text(
        "# Project\n\nThe human is the non-delegable direction inlet and accountable arbiter.\n"
    )
    cov = audit(tmp_path)
    assert _status(cov, 10) == "PARTIAL"
    assert any(
        "irreversible" in g.problem for g in next(c for c in cov if c.component.n == 10).gaps
    )


def test_read_bench_prefers_frontmatter_name(tmp_path: Path) -> None:
    d = tmp_path / ".claude" / "agents"
    d.mkdir(parents=True)
    (d / "file-name.md").write_text("---\nname: real-name\n---\n\nbody\n")
    assert read_bench(tmp_path)[0].name == "real-name"


def test_every_component_declares_a_substantive_test() -> None:
    """A component with no substantive test cannot be audited beyond file-existence."""
    missing = [c.n for c in SPEC if not c.substantive_test]
    assert not missing, f"components lacking a substantive test: {missing}"


def test_council_components_all_carry_a_check() -> None:
    from dao.application.audit import _CHECKS

    assert set(_CHECKS) == {c.n for c in SPEC}


def test_tier_membership_matches_spec_objects() -> None:
    for c in SPEC:
        assert (c.n in COUNCIL_FLOOR) == (c.tier is Tier.COUNCIL)
        assert (c.n in CONDITIONAL) == (c.tier is Tier.CONDITIONAL)


def test_every_gap_names_the_file_to_change(tmp_path: Path) -> None:
    """A gap a reader cannot act on is a verdict, not an audit: each fix says where to write."""
    empty = tmp_path / "empty"
    empty.mkdir()
    thin = tmp_path / "thin"
    _seat(thin, "solo", "Reviews things.", refuses="")
    (thin / "CLAUDE.md").write_text(
        "# Project\n\nRouting: the gate verifies. Our process uses peers. A human owns it.\n"
    )
    (thin / ".claude" / "ratchet.md").write_text("# Ratchet\n\nWe learned a thing.\n")
    gaps = [g for root in (empty, thin) for c in audit(root) for g in c.gaps]
    assert len(gaps) > 20
    for g in gaps:
        assert "CLAUDE.md" in g.fix or ".claude/" in g.fix, g
