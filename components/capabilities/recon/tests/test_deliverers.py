"""The ``recon.deliverer`` point: a deliverer of another package's is named, planned, built and
run as recon's own are, with no edit to recon, and none of its faults ends a delivery.

``Appending`` is written as an outside package writes one: it imports ``recon.extension`` and
gnx, and nothing else of recon.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from gnx.config import Config
from pydantic import Field

import recon
from recon.composition import load_plugins, root
from recon.core.application.plan import build_plan
from recon.extension import DELIVERER_NEEDS, POINTS, Delivered, Delivery, Uses
from tests.recon_fakes import FixedClock
from tests.test_changes import Inbox

if TYPE_CHECKING:
    from collections.abc import Callable

    from recon.core.application.plan import Plan
    from recon.core.domain.documents import DeliverDocument

APPENDING = "acme.v1.deliverer.append"


class AppendConfig(Config):
    path: str
    stamp: str | None = Field(default=None, description="where the line's stamp is")


class Appending:
    """Appends each delivery to a file of the project, stamped with what ``stamp`` names."""

    def __init__(self, *, project: Path, credentials: Any) -> None:
        self._project = project
        self._credentials = credentials

    def uses(self, settings: AppendConfig) -> Uses:
        named = (settings.stamp or "").removeprefix("env:")
        return Uses(env={named: "stamp"} if named else {})

    def deliver(self, delivery: Delivery, settings: AppendConfig, *, timeout_s: float) -> Delivered:
        stamp = self._credentials.resolve(settings.stamp, "stamp") if settings.stamp else None
        with (self._project / settings.path).open("a") as file:
            file.write(json.dumps([stamp, delivery.key]) + "\n")
        return Delivered(True)


def _registers(build: Any, config: Any = AppendConfig, **said: Any) -> Callable[[Any], None]:
    def register(registry: Any) -> None:
        registry.register(POINTS["deliverer"], APPENDING, build, config=config, **said)

    return register


append = _registers(Appending, needs={"project", "credentials"}, summary="a line of a file")


def _mission(deliver: Any, **top: Any) -> dict[str, Any]:
    return {
        "catalog": [{"name": "mail", "url": "https://mail.test"}],
        "collectors": [{"name": "inbox", "type": "api", "source": "mail", "endpoint": "/m",
                        "extract": "items", "changes": {"key": ["id"]}, "retain": "all"}],
        "subscriptions": [{"name": "new", "output": "inbox", "deliver": deliver}],
        **top,
    }  # fmt: skip


def _delivered(
    project: Path, extension: Callable[[Any], None], deliver: Any, env: dict[str, str] | None = None
) -> DeliverDocument:
    """What delivering one new message gave, through ``deliver`` and ``extension``."""
    (project / ".recon" / "m").mkdir(parents=True)
    (project / ".recon" / "m" / "config.yaml").write_text(yaml.safe_dump(_mission(deliver)))
    inbox = Inbox()
    inbox.messages = [{"id": "m0"}]
    session = root(env or {}, project=project, clock=FixedClock(),
                   plugins=load_plugins([extension]),
                   requester=lambda t, d, r: inbox)  # fmt: skip
    session.observation.survey("m")
    return session.observation.deliver("m")


def _plan(deliver: Any, *extensions: Callable[[Any], None], env: Any = None, **top: Any) -> Plan:
    return build_plan(_mission(deliver, **top), load_plugins(extensions), env or {})


class TestAnotherPackageS:
    def test_it_delivers_with_the_needs_it_names(self, tmp_path: Path) -> None:
        deliver = {"type": APPENDING, "path": "given.txt", "stamp": "env:STAMP"}
        document = _delivered(tmp_path, append, deliver, {"STAMP": "s1"})
        assert (document.deliveries[0].delivered, document.warnings) == (1, [])
        assert json.loads((tmp_path / "given.txt").read_text()) == ["s1", {"id": "m0"}]

    def test_the_plan_holds_it_to_its_own_config_type(self) -> None:
        plan = _plan({"type": APPENDING, "path": "x"}, append)
        assert plan.valid, plan.problems
        said = {v.path: (v.value, v.origin, v.note) for v in plan.provenance}
        at = "subscriptions.0.deliver"
        assert said[f"{at}.type"] == (APPENDING, "mission", "a line of a file")
        assert said[f"{at}.path"][:2] == ("x", "mission")
        assert said[f"{at}.stamp"] == (None, "recon", "where the line's stamp is")

        plan = _plan({"type": APPENDING, "pth": "x"}, append)
        found = {(p.path, p.kind): p for p in plan.problems}
        assert set(found) == {(f"{at}.path", "missing_key"), (f"{at}.pth", "unknown_key")}
        assert {"path", "stamp", "type", "attempts"} <= set(
            found[f"{at}.pth", "unknown_key"].allowed
        )

    def test_a_variable_it_reads_is_warned_of_as_a_source_s_is(self) -> None:
        deliver = {"type": APPENDING, "path": "x", "stamp": "env:STAMP"}
        at = "subscriptions.0.deliver.stamp"
        assert [(w.path, w.kind) for w in _plan(deliver, append).warnings] == [(at, "env_unset")]
        assert _plan(deliver, append, env={"STAMP": "s"}).warnings == []
        scheduled = _plan(deliver, append, env={"STAMP": "s"}, schedule={"every": 600})
        [warning] = [w for w in scheduled.warnings if w.path == at]
        assert warning.kind == "env_unscheduled" and "file:" in warning.fix

    def test_recon_types_lists_it_beside_recon_s_own(self, tmp_path: Path) -> None:
        listed = recon.open(tmp_path, extensions=[append]).collection.types().deliverers
        assert [(d.type, d.origin) for d in listed] == [
            (APPENDING, "in_process"), ("command", "recon"), ("webhook", "recon"),
        ]  # fmt: skip
        assert set(listed[0].config["properties"]) == {"path", "stamp"}


def test_the_guide_s_example_delivers(tmp_path: Path) -> None:
    """The deliverer docs/reference/extending.md writes, as written there."""
    guide = Path(__file__).resolve().parents[1] / "docs" / "reference" / "extending.md"
    if not guide.is_file():
        pytest.skip("not run from the repository")
    blocks = guide.read_text(encoding="utf-8").split("```python\n")
    example: dict[str, Any] = {}
    exec(next(b for b in blocks if "class QueueDeliverer" in b).split("```")[0], example)
    deliver = {"type": "acme.v1.deliverer.queue", "directory": "queue"}
    assert _delivered(tmp_path, example["register"], deliver).deliveries[0].delivered == 1
    [dropped] = (tmp_path / "queue").iterdir()
    given = json.loads(dropped.read_text())
    assert given["schema"] == "recon.v1.delivery" and dropped.stem == given["id"]


class TestOneThatIsAtFault:
    def test_what_it_raises_is_its_row_s_failed_attempt(self, tmp_path: Path) -> None:
        class Raising(Appending):
            def deliver(self, *args: Any, **kw: Any) -> Delivered:
                raise KeyError("boom")

        extension = _registers(Raising, needs={"project", "credentials"})
        [run] = _delivered(tmp_path, extension, {"type": APPENDING, "path": "x"}).deliveries
        assert run.failing is not None and run.failing.attempts == 1
        assert run.failing.error == "KeyError: 'boom'"

    def test_so_is_a_reply_that_says_nothing(self, tmp_path: Path) -> None:
        class Silent(Appending):
            def deliver(self, *args: Any, **kw: Any) -> Any:
                return None

        extension = _registers(Silent, needs={"project", "credentials"})
        [run] = _delivered(tmp_path, extension, {"type": APPENDING, "path": "x"}).deliveries
        assert run.delivered == 0 and run.failing is not None
        assert "not a Delivered" in run.failing.error

    def test_a_variable_it_did_not_say_it_reads_is_refused_not_read_as_unset(
        self, tmp_path: Path
    ) -> None:
        class Quiet(Appending):
            def uses(self, settings: AppendConfig) -> Uses:
                return Uses()

        extension = _registers(Quiet, needs={"project", "credentials"})
        deliver = {"type": APPENDING, "path": "x", "stamp": "env:STAMP"}
        [run] = _delivered(tmp_path, extension, deliver, {"STAMP": "sk-1"}).deliveries
        assert run.failing is not None and "uses() must name STAMP" in run.failing.error
        assert "sk-1" not in run.failing.error and not (tmp_path / "x").exists()

    def test_a_build_that_fails_with_the_real_needs_ends_no_other_delivery(
        self, tmp_path: Path
    ) -> None:
        def build(*, project: Any) -> Appending:
            if isinstance(project, Path):  # not the stand-in recon reads it with
                raise RuntimeError("no such library")
            return Appending(project=project, credentials=None)

        extension = _registers(build, needs={"project"})
        document = _delivered(tmp_path, extension, {"type": APPENDING, "path": "x"})
        assert [w["kind"] for w in document.warnings] == ["delivery_failed"]
        assert "could not be built" in document.warnings[0]["message"]

    @pytest.mark.parametrize(
        ("build", "config", "needs", "why"),
        [
            (Appending, None, (), "no config"),
            (Appending, type("Taking", (Config,), {"__annotations__": {"timeout": int}}),
             ("project", "credentials"), "its config takes timeout"),
            (Appending, AppendConfig, ("project", "shell"), "it needs shell"),
            (lambda: object(), AppendConfig, (), "lacks uses, deliver"),
        ],
    )  # fmt: skip
    def test_one_that_breaks_the_contract_is_left_out_and_said(
        self, build: Any, config: Any, needs: tuple[str, ...], why: str
    ) -> None:
        if config is None:
            needs = ("project", "credentials")
        extension = _registers(build, config, needs=needs)
        plugins = load_plugins([extension])
        [broken] = plugins.broken
        assert why in broken.error and APPENDING not in plugins.deliverers
        [problem] = _plan({"type": APPENDING, "path": "x"}, extension).problems
        assert problem.path == "subscriptions.0.deliver.type" and why in problem.message

    @pytest.mark.parametrize("said", [RuntimeError("no such library"), None, Uses(env=None)])  # type: ignore[arg-type]
    def test_a_uses_that_fails_is_said_and_ends_no_plan_and_no_other_delivery(
        self, tmp_path: Path, said: Any
    ) -> None:
        """Regression: it was called unguarded, so one package's fault was a traceback from the
        plan, and from a tick, for every subscription."""

        class Faulty(Appending):
            def uses(self, settings: AppendConfig) -> Uses:
                if isinstance(said, Exception):
                    raise said
                uses: Uses = said
                return uses

        extension = _registers(Faulty, needs={"project", "credentials"})
        deliver = {"type": APPENDING, "path": "x"}
        plan = _plan(deliver, extension)
        [warning] = plan.warnings
        assert plan.valid and warning.kind == "plugin_broken"
        assert warning.path == "subscriptions.0.deliver.type" and "uses()" in warning.message

        document = _delivered(tmp_path, extension, deliver)
        assert [w["kind"] for w in document.warnings] == ["delivery_failed"]
        assert "uses()" in document.warnings[0]["message"] and not (tmp_path / "x").exists()


def test_every_need_recon_names_is_supplied(tmp_path: Path) -> None:
    given: dict[str, Any] = {}

    def build(**needs: Any) -> Appending:
        given.update(needs)
        return Appending(project=needs["project"], credentials=needs["credentials"])

    extension = _registers(build, needs=set(DELIVERER_NEEDS))
    env = {"HOME": "/home/me", "MAIL_TOKEN": "sk-1", "PATH": "/usr/bin"}
    document = _delivered(tmp_path, extension, {"type": APPENDING, "path": "x"}, env)
    assert document.deliveries[0].delivered == 1 and set(given) == set(DELIVERER_NEEDS)
    assert given["program_env"] == {"HOME": "/home/me", "PATH": "/usr/bin"}


def test_a_deliver_written_before_0_24_is_refused_with_the_form_to_write() -> None:
    [problem] = _plan({"command": "/usr/local/bin/notify-mail"}).problems
    assert (problem.path, problem.kind) == ("subscriptions.0.deliver.type", "missing_key")
    assert "deliver: {type: command, command: " in problem.fix
    assert problem.allowed == ("command", "webhook")


def test_an_unknown_deliverer_is_refused_naming_the_installed_ones() -> None:
    [problem] = _plan({"type": "carrier-pigeon"}).problems
    assert (problem.path, problem.kind) == ("subscriptions.0.deliver.type", "name_unknown")
    assert problem.allowed == ("command", "webhook")


def test_a_deliver_is_judged_though_its_output_is_unknown() -> None:
    """The plan says every problem at once."""
    mission = _mission({"type": "webhook"})
    mission["subscriptions"][0]["output"] = "nowhere"
    paths = {p.path for p in build_plan(mission, load_plugins(), {}).problems}
    assert paths == {"subscriptions.0.output", "subscriptions.0.deliver.url"}
