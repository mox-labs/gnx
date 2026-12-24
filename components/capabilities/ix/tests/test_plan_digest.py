"""The plan digest is a contract: computed over a declared, versioned form, and pinned here.

A registration persists for the life of an experiment, and its ``plan_digest`` gates every
run of it (review D4, F4). The digest is over the design in the form a registration freezes
(``ix.v2.registered-design``, :func:`~ix.domain.registration.design_form`), built key by key,
so a rename inside the design's records moves nothing. The literals below are the digests of
every checked-in example and of the built-in genres' examples in ``--skill``.

**When one of these fails,** something changed what a plan digest is over. If that was
meant, update the literal and add a line to the changelog saying which registrations must be
amended (``ix register <path> --amend --reason "..."``): every registered run of a moved
digest is otherwise ungated. If it was not meant, the change leaked into the digest.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import ix
from ix.application.experiments import Vocabulary, examine, register
from ix.application.skill import EXAMPLES
from ix.domain import schema
from ix.domain.plan import plan_digest
from ix.domain.registration import design_form

PACKAGE = Path(ix.__file__).resolve().parents[2]

#: The plan digest of each checked-in example, version 1 of the form.
EXAMPLE_DIGESTS = {
    "examples/delay-server/identical.yaml": (
        "210bc7a08948efa2cd8a6caf667262c109ca3a3452fbb9799d7d8026b20c1935"
    ),
    "examples/delay-server/slower.yaml": (
        "57c1630a6e6405dc2c28ad79f7007b0156197963589f86bcaa91f2b8534bf455"
    ),
    "examples/fuzz-function": "332d5d5bb4cc0ce625c3fc7b4341cacbceaf7d0a1acbd5401c45456bb8aeacab",
    "examples/harness-integrity": (
        "29513f7473033df3edb9483cc4d5436f49f8807c4624a71c43dc7af38becf836"
    ),
    "examples/inspect-solvers": (
        "76d070bf2af6f82ba668dfb96139083d86c0393f7e95a549d1086c0177e8c9f7"
    ),
    "examples/proxy-streaming": (
        "a0bec4fc751de2091854cf079cd6204e9f2b680e27fd5f32c60f2edab97afb70"
    ),
    "examples/trials-in-flight/experiment.yaml": (
        "41d3c9fbad2c34fb8766067c11f8cc2eab85686fa103b09badb66e5baac4c3d2"
    ),
    "examples/trials-in-flight/k6-control.yaml": (
        "9494658c5a295f43cb8b81ebf247f739aee1cfbe5d3d4a31c93586346c54f942"
    ),
}

#: The plan digest of the ``--skill`` example of each built-in genre.
GENRE_EXAMPLE_DIGESTS = {
    "evaluate": "ec9da12f5e4b9015cd7577329aa4ff5a1a831291a6857af8fef5c9caa34b50fd",
    "compare": "93b122614ab722c25ffa7ab7389f357d005b47862f44b7b0d6dd93feae888da4",
    "characterize": "770279a7e335ec7807d38da4a76daac280e20bcfbd583c382874181cfcb07cd7",
    "regress": "fd2e8b29a9f0057c3cb0152ef691a5026ad4f5fccafcc74e43d56973976db5f0",
    "check": "36a7793c9aca0e734c3aee4bc3201e82abee050dd4d392875f997f5fe9fc1bb2",
    "mutation-score": "ea2ec175ba3bbc34ce01f2bdd6aaa50f944f74654b83363dbed26cc10ae3b57d",
    "mutation-regress": "e38c7c956e7991bc43ab3e01329787323b281a7f61022b4eeedd1ef818de0069",
    "fuzz": "6e52c790e100924d894c06fe653c3188d6ac56449411153f6bc019a83a82715f",
}

#: The registered form of examples/delay-server/slower.yaml, whole: every key the form
#: declares that this design uses, under its declared name.
SLOWER_FORM: dict[str, Any] = {
    "schema": "ix.v2.registered-design",
    "experiment": "delay-slower",
    "genre": "ix.v1.genre.compare",
    "roles": [
        {"subject": "baseline", "role": "control", "type": "process"},
        {"subject": "candidate", "role": "variant", "type": "process"},
    ],
    "control": "baseline",
    "primary": {"metric": "latency", "statistic": "p50", "estimator": "mean"},
    "comparison": "superiority",
    "guardrails": [],
    "metrics": [
        {
            "name": "latency",
            "unit": "ms",
            "direction": "lower",
            "shape": "histogram",
            "judged": False,
            "flag": "",
        }
    ],
    "sensors": [
        {"type": "ix.v1.sensor.timing", "metrics": ["latency"], "options": {}, "origin": "ix"}
    ],
    "defaults": {
        "subjects.baseline": {"cwd": ".", "startup_timeout": "30s"},
        "subjects.candidate": {"cwd": ".", "startup_timeout": "30s"},
        "probes.get": {"timeout": "60s", "method": "GET"},
    },
    "repeats": 10,
    "seed": 4237755122,
    "trials_in_flight": 1,
    "order": "interleaved",
    "calibration": "aa",
    "analysis": {"id": "ix.v1.analysis.compare", "params": {}},
    "verdict_form": "three-way",
    "report": ["question", "design", "estimates", "calibration", "failures", "warrant", "raw"],
}


@pytest.mark.parametrize("example", sorted(EXAMPLE_DIGESTS))
def test_each_example_plans_to_its_pinned_digest(example: str) -> None:
    assert ix.plan(PACKAGE / example).digest == EXAMPLE_DIGESTS[example]


@pytest.mark.parametrize("genre", sorted(EXAMPLES))
def test_each_genres_skill_example_plans_to_its_pinned_digest(genre: str, tmp_path: Path) -> None:
    (tmp_path / "experiment.yaml").write_text(EXAMPLES[genre])
    assert ix.plan(tmp_path).digest == GENRE_EXAMPLE_DIGESTS[genre]


def test_the_form_is_declared_key_by_key() -> None:
    assert design_form(ix.resolve(PACKAGE / "examples/delay-server/slower.yaml")) == SLOWER_FORM


def test_the_digest_is_over_the_form_a_registration_freezes(
    compare_data: dict[str, Any], vocabulary: Vocabulary
) -> None:
    """One form, for both: the registration's design is the form, and the plan digest is the
    digest of that form with the experiment's, the probes' and the schedule's."""
    examined = examine(compare_data, vocabulary)
    assert examined.experiment and examined.design and examined.probes
    registration = register(
        examined, vocabulary, None, location="r", now="", version=""
    ).registration
    assert registration.design == design_form(examined.design)
    assert registration.design["schema"] == schema.REGISTERED_DESIGN
    made = ix.plan(ix.Experiment.model_validate(compare_data))
    assert registration.plan_digest == made.digest
    rebuilt = schema.digest(
        {
            "experiment": examined.experiment.digest(operative=True),
            "design": registration.design,
            "probes": examined.probes.digest,
            "trials": made.trials.total,
            "schedule": made.schedule_digest,
        }
    )
    assert rebuilt == made.digest


def test_what_the_form_leaves_out_moves_no_digest(
    compare_data: dict[str, Any], vocabulary: Vocabulary
) -> None:
    """The hypothesis sentences and the provenance are derived and outside the form; a value
    in it moves the digest."""
    examined = examine(compare_data, vocabulary)
    experiment, design, probes = examined.experiment, examined.design, examined.probes
    assert experiment and design and probes

    def digest(changed: ix.Design) -> str:
        return plan_digest(experiment, changed, probes, 30, "s")

    reworded = design.model_copy(update={"hypotheses": ("another sentence",), "provenance": ()})
    assert digest(reworded) == digest(design)
    assert digest(design.model_copy(update={"repeats": 11})) != digest(design)
    defaults = {**design.defaults, "probes.download": {"timeout": "61s"}}
    assert digest(design.model_copy(update={"defaults": defaults})) != digest(design)
