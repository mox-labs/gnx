"""The extension contract is one public module, and an adapter can be written against it alone.

Review D2's falsifiers: a built-in adapter that still imports a need's Protocol from another
adapter module, or a third party's adapter that cannot be written against ``ix.extension``
alone. The third party here registers a subject that opens a
:class:`~ix.extension.Respondent` in the shared :class:`~ix.extension.Sessions`, and a sensor
whose config names a file; both import nothing of ix but ``ix.extension``. A
built-in probe puts its prompt to the subject's respondent, and an exploratory run reads it.
"""

from __future__ import annotations

import ast
import re
import textwrap
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any

import matrix
import yaml
from gnx.config import Config
from pydantic import Field

import ix
import ix.extension
from ix.composition import Root
from ix.composition.entry_point import register
from ix.composition.settings import IxSettings
from ix.extension import (
    JUDGE_MODELS,
    LAUNCHER,
    POINTS,
    RUNTIMES,
    SESSIONS,
    Asked,
    Interaction,
    Metric,
    Response,
    Sensed,
    SensorSpec,
    Sessions,
    SubjectSpec,
    Target,
    Usage,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Mapping

    from gnx.registry import Registry

SRC = Path(ix.__file__).parent

#: What the root supplies an adapter, by need, and the Protocol of each.
NEED_PROTOCOLS = {"Launcher", "Runtimes", "Respondent", "Sessions", "JudgeModels"}


class Shouted:
    """A third party's respondent: it answers every prompt in capitals."""

    simulated = False

    async def answer(self, asked: Asked) -> dict[str, Any]:
        said = Response(prompt=asked.prompt, text=asked.prompt.upper())
        return {"response": said, "usage": Usage()}


class ShoutingSubject:
    """A third party's subject: each trial opens a :class:`Shouted` under a handle."""

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    @asynccontextmanager
    async def reach(self, name: str, *, base: str) -> AsyncIterator[Target]:
        handle = self._sessions.open(Shouted())
        try:
            yield Target(subject=name, facets={"respondent": handle})
        finally:
            self._sessions.close(handle)


class CapitalsConfig(Config):
    """The options of a third party's sensor."""

    at_least: int = Field(default=1, ge=1, description="how many letters are enough to judge")


class CapitalsSensor:
    """A third party's sensor: whether the reply is in capitals."""

    def __init__(self, config: CapitalsConfig) -> None:
        self._config = config

    def watch(self, target: Target) -> None:
        return None

    async def sense(self, interaction: Interaction, *, truth: Mapping[str, Any]) -> Sensed:
        text = Response.of(interaction).text
        if len(text) < self._config.at_least:
            raise ValueError(f"{len(text)} letters are too few to judge")
        return Sensed(values={"in_capitals": text.isupper()}, detail={"length": len(text)})


class NeedsEverything:
    """An adapter that declares every need: the root supplies each."""

    def __init__(
        self, launcher: object, runtimes: object, sessions: object, judge_models: object
    ) -> None:
        self.given = (launcher, runtimes, sessions, judge_models)

    def watch(self, target: Target) -> None:
        return None

    async def sense(self, interaction: Interaction, *, truth: Mapping[str, Any]) -> Sensed:
        return Sensed(values={})


def _registry() -> Registry:
    registry = matrix.default_registry(discover=False)
    register(registry)
    registry.register(
        POINTS["subject"],
        "acme.v1.subject.shouting",
        ShoutingSubject,
        needs={SESSIONS},
        summary="Answers every prompt in capitals.",
        declares=SubjectSpec(overlap="allowed", offers=("respondent",)),
    )
    registry.register(
        POINTS["sensor"],
        "acme.v1.sensor.capitals",
        CapitalsSensor,
        config=CapitalsConfig,
        summary="Whether the reply is in capitals.",
        declares=SensorSpec(
            overlap="allowed",
            needs=("response",),
            metrics=(Metric(name="in_capitals", direction="higher", shape="boolean"),),
        ),
    )
    registry.register(
        POINTS["sensor"],
        "acme.v1.sensor.everything",
        NeedsEverything,
        needs={LAUNCHER, RUNTIMES, SESSIONS, JUDGE_MODELS},
        declares=SensorSpec(
            needs=("response",),
            metrics=(Metric(name="nothing_read", direction="higher", shape="boolean"),),
        ),
    )
    return registry


def _settings() -> matrix.Config[IxSettings]:
    return matrix.Config[IxSettings](client=IxSettings(), matrix=matrix.MatrixConfig())


def _root() -> Root:
    return Root(registry=_registry(), settings=_settings())


def _lab(tmp_path: Path, **changes: Any) -> Path:
    experiment = {
        "name": "shouts",
        "question": "Does the subject answer in capitals?",
        "genre": "evaluate",
        "subjects": {"it": {"type": "acme.v1.subject.shouting"}},
        "probes": [{"id": "hello", "type": "prompt", "prompt": "hello"}],
        "primary": {"metric": "in_capitals"},
        "threshold": {"op": ">=", "value": 0.5},
        "repeats": 5,
        **changes,
    }
    (tmp_path / "experiment.yaml").write_text(yaml.safe_dump(experiment))
    return tmp_path


class TestTheContractIsOneModule:
    def test_it_exports_what_an_adapter_author_needs(self) -> None:
        exported = set(ix.extension.__all__)
        assert {"SpanReader", "Recorded", "Attribution"} <= exported
        assert exported >= NEED_PROTOCOLS
        assert {"LAUNCHER", "RUNTIMES", "SESSIONS", "JUDGE_MODELS", "POINTS", "PORTS"} <= exported
        assert {"Subject", "Probe", "Sensor", "Environment", "Target", "SubjectError"} <= exported
        assert sorted(exported) == sorted(set(ix.extension.__all__))
        for name in exported:
            assert getattr(ix.extension, name) is not None, name

    def test_the_root_supplies_every_need_it_names(self) -> None:
        assert "acme.v1.sensor.everything" not in _root().types().unusable

    def test_the_sensor_its_docstring_shows_is_one(self, tmp_path: Path) -> None:
        """The example an author copies: it registers, validates and reads."""
        example = re.search(r"::\n\n((?:    .*\n|\n)+)", ix.extension.__doc__ or "")
        assert example is not None
        written: dict[str, Any] = {}
        source = textwrap.dedent(example.group(1))
        exec(compile(source, "glossary", "exec", dont_inherit=True), written)
        registry = _registry()
        written["register"](registry)
        root = Root(registry=registry, settings=_settings())
        assert root.types().unusable == {}
        (tmp_path / "terms.txt").write_text("HELLO\nWORLD\n")
        lab = _lab(
            tmp_path,
            primary={"metric": "terms_used"},
            sensors=[{"type": "acme.v1.sensor.glossary", "terms": "terms.txt"}],
        )
        report = root.run(lab, exploratory=True)
        (estimate,) = [e for e in report.analysis.estimates if e.metric == "terms_used"]
        assert estimate.value == 1.0

    def test_no_adapter_takes_a_need_from_another_adapter(self) -> None:
        """Each need's Protocol is declared once, in ``ix.extension``; an adapter module
        neither declares one nor imports one from a fellow adapter."""
        for file in sorted((SRC / "adapters").rglob("*.py")):
            tree = ast.parse(file.read_text(encoding="utf-8"))
            declared = {node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
            assert not declared & NEED_PROTOCOLS, (file.name, declared & NEED_PROTOCOLS)
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                    "ix.adapters"
                ):
                    named = {alias.name for alias in node.names}
                    assert not named & NEED_PROTOCOLS, (file.name, node.module, named)

    def test_ix_domain_names_no_port(self) -> None:
        """What an extension implements has one public name, in ``ix.extension``."""
        import ix.domain

        ports = {"Subject", "Probe", "Sensor", "Environment", "Preflight", "Review", "Target"}
        assert not ports & set(ix.domain.__all__)


class TestAThirdPartyAdapter:
    def test_one_written_against_the_contract_alone_runs(self, tmp_path: Path) -> None:
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        adapters = [
            node
            for node in tree.body
            if isinstance(node, ast.ClassDef)
            and node.name in {"Shouted", "ShoutingSubject", "CapitalsConfig", "CapitalsSensor"}
        ]
        assert len(adapters) == 4
        names = {
            name.id for cls in adapters for name in ast.walk(cls) if isinstance(name, ast.Name)
        }
        from_ix = {
            alias.asname or alias.name
            for node in tree.body
            if isinstance(node, ast.ImportFrom) and node.module == "ix.extension"
            for alias in node.names
        }
        others = {
            alias.asname or alias.name
            for node in tree.body
            if isinstance(node, ast.ImportFrom)
            and (node.module or "").split(".")[0] == "ix"
            and node.module != "ix.extension"
            for alias in node.names
        }
        assert names & from_ix and not names & others, names & others

        lab = _lab(tmp_path)
        report = _root().run(lab, exploratory=True)
        assert report.status == "completed", report.errors
        (estimate,) = [e for e in report.analysis.estimates if e.metric == "in_capitals"]
        assert (estimate.value, estimate.n) == (1.0, 5)
        assert report.indication == "holds"
