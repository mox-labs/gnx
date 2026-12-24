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
        "021ffee0b9c8175a65c26d6c9a3f2a65f0520ec82ddb4959f3cbc07aea928ca6"
    ),
    "examples/delay-server/slower.yaml": (
        "d4a6acc41d00f483bfe43223c4ca36c2bdcbb3529fb75e08234767948f7703be"
    ),
    "examples/fuzz-function": "b1005e9b1d68ccb8190bb2a56e17a178f60aff883574ecdb6e397c2205f2163f",
    "examples/harness-integrity": (
        "2d65f52d17bddaac7c4065a1c1fa00f9a08d713d2b7b8fc59387550b4f428b15"
    ),
    "examples/inspect-solvers": (
        "afbd51c2085782599ac30962bb77a48ce3d5a2137f3b3359d62a2df40963e814"
    ),
    "examples/proxy-streaming": (
        "e30f8e34e36b927407a21416b8fc7da9ac201ae89bf8de674f00b6ddcb9d8960"
    ),
    "examples/trials-in-flight/experiment.yaml": (
        "785eecfaacf51a81f535d30a2b6d16837273c847cdd542601c255c7107b525af"
    ),
    "examples/trials-in-flight/k6-control.yaml": (
        "7ba6ab569b3cef5c1a6705a90d7d3153d0eced7be4fbd045d3ea5a923a4f1eef"
    ),
}

#: The plan digest of the ``--skill`` example of each built-in genre.
GENRE_EXAMPLE_DIGESTS = {
    "evaluate": "cb1ce6594e0086c1a48670b9b5853b05471c2a72e4f3fe03d2c779e9000ed06b",
    "compare": "9b10f4b5b792db7ecf39f7e40d1db8111babbd4e71fb77188c14e24c5eb88cfd",
    "characterize": "20583abf3bdbebf4f4c9f19d284df96a577f1e02c07a9ab77fce60982a621d6e",
    "regress": "2f8998d3bd08649c512ce083e1249cef48bbee06c41f176d33bbe962b05802ce",
    "check": "876b8d21102f6c8ced06d37a512321cb9553156acd9744765994311563d9ff3f",
    "mutation-score": "b86cbee7970fba229666f3e7d9c060547296c96122f46429443fe435586cd32e",
    "mutation-regress": "148350b1a250c14c57c93bc8c3b104ddd617784a699b59fdcd4ef13490e96da5",
    "fuzz": "a5506c6f65664afd98e1193fa5ab7cf2be1b6091f937e350970f029bfc342b58",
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
    "shared": [],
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
