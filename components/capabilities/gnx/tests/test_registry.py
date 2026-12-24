"""The registry: typed config, declared needs, points their owners declare, quarantine, no
silent wins, one discovery path, and closed once composed."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

import pytest
from _testing.installed import Dist, discovering, editable, extension_points
from pydantic import BaseModel, ConfigDict

from gnx.errors import ConfigError, NotFoundError
from gnx.extensions import load_extensions
from gnx.registry import Extension, Point, Registry

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def _at(*points: str, scope: set[str] | None = None) -> Registry:
    """A registry with ``points`` declared by the code composing it."""
    registry = Registry(scope=scope)
    for point in points:
        registry.add_point(point)
    return registry


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    size: int


def build(config: Settings, **needs: Any) -> tuple[Settings, dict[str, Any]]:
    return config, needs


def test_config_is_validated_and_needs_are_handed_over() -> None:
    registry = _at("component").register(
        "component", "acme.v1.thing", build, config=Settings, needs={"agents"}
    )
    config, needs = registry.create(
        "component", "acme.v1.thing", {"size": 3}, needs={"agents": {}, "cwd": "/x"}
    )
    assert config.size == 3
    assert needs == {"agents": {}}  # only what it declared


def test_bad_config_names_every_key_path() -> None:
    registry = _at("component").register("component", "acme.v1.thing", build, config=Settings)
    with pytest.raises(ConfigError) as e:
        registry.create("component", "acme.v1.thing", {"sise": 3}, where="components.t")
    found = {(p.path, p.kind) for p in e.value.problems}
    assert found == {("components.t.size", "missing_key"), ("components.t.sise", "unknown_key")}


def test_the_fix_of_a_refused_config_is_in_its_host_s_words() -> None:
    """The registry names no command: the host that has one says where a schema is shown."""
    help_ = "see `acme describe {type_url}`"
    for host, fix in ((Registry(schema_help=help_), "see `acme describe acme.v1.thing`"),
                      (Registry(), "add 'size'")):  # fmt: skip
        host.add_point("component").register("component", "acme.v1.thing", build, config=Settings)
        with pytest.raises(ConfigError) as e:
            host.create("component", "acme.v1.thing", {})
        assert e.value.fix == fix


def test_a_missing_need_is_a_config_error() -> None:
    registry = _at("component").register(
        "component", "acme.v1.thing", build, config=Settings, needs={"agents"}
    )
    with pytest.raises(ConfigError, match=r"needs \['agents'\]"):
        registry.create("component", "acme.v1.thing", {"size": 1})


def test_untyped_entries_take_no_config() -> None:
    registry = _at("component").register("component", "acme.v1.thing", lambda: "built")
    assert registry.create("component", "acme.v1.thing") == "built"
    with pytest.raises(ConfigError, match="takes no config"):
        registry.create("component", "acme.v1.thing", {"x": 1})


def test_unknown_point_and_malformed_ids_are_refused() -> None:
    with pytest.raises(ConfigError, match="no extension point 'sensor'"):
        Registry().register("sensor", "acme.v1.s", build)
    assert "sensor" in Registry().add_point("sensor").points()
    with pytest.raises(ConfigError, match="not a type URL"):
        _at("component").register("component", "acme.v1/thing", build)


def test_a_lookup_miss_lists_what_is_registered() -> None:
    registry = _at("component").register("component", "acme.v1.a", build)
    with pytest.raises(NotFoundError, match="Registered: acme.v1.a") as e:
        registry.entry("component", "acme.v1.b")
    assert isinstance(e.value, KeyError) and e.value.kind == "not_found"


def test_a_broken_extension_is_quarantined_and_the_rest_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    good = extension_points(
        "component", lambda r: r.register("component", "good.v1.x", build), "good-pkg"
    )
    bad = extension_points("component", ImportError("no module named nope"), "bad-pkg")
    discovering(monkeypatch, bad + good)
    registry = load_extensions(_at("component"))
    assert ("component", "good.v1.x") in registry
    assert registry.entry("component", "good.v1.x").origin == "good-pkg"
    (failure,) = registry.failures()
    assert (failure.extension, failure.origin) == ("bad_pkg:register", "bad-pkg")
    assert "no module named nope" in failure.error


def test_a_collision_names_both_origins_whatever_the_install_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def claims(registry: Registry) -> None:
        registry.register("component", "shared.v1.x", build)

    first = extension_points("component", claims, "pkg-a")
    second = extension_points("component", claims, "pkg-b")
    for order in (first + second, second + first):
        discovering(monkeypatch, order)
        registry = load_extensions(_at("component"))
        assert registry.entry("component", "shared.v1.x").origin == "pkg-a"  # name order
        (failure,) = registry.failures()
        assert "pkg-a" in failure.error and "pkg-b" in failure.error


def test_an_extension_at_a_point_declared_later_is_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A sensor plugin named 'acme' loads before 'ix' declares the sensor point."""

    def sensor_plugin(registry: Registry) -> None:
        registry.register("sensor", "acme.v1.sensor.x", build)

    def owner(registry: Registry) -> None:
        registry.add_point("sensor")

    eps = extension_points("sensor", sensor_plugin, "acme") + extension_points(
        "sensor", owner, "ix"
    )
    discovering(monkeypatch, eps)
    registry = load_extensions(_at("component"))
    assert ("sensor", "acme.v1.sensor.x") in registry
    assert registry.failures() == ()


def test_points_declared_by_owners_that_wait_on_each_other_are_all_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """'aaa' registers at a point of 'bbb', which registers at one of 'ccc': each waits for the
    next, so one retry is not enough, whatever the order of their names."""

    def aaa(registry: Registry) -> None:
        registry.register("bbb.point", "aaa.v1.x", build)

    def bbb(registry: Registry) -> None:
        registry.add_point("bbb.point")
        registry.register("ccc.point", "bbb.v1.x", build)

    eps = (
        extension_points("bbb.point", aaa, "aaa")
        + extension_points(["bbb.point", "ccc.point"], bbb, "bbb")
        + extension_points("ccc.point", lambda r: r.add_point("ccc.point"), "ccc")
    )
    discovering(monkeypatch, eps)
    registry = load_extensions(Registry())
    assert registry.failures() == ()
    assert {e.type_url for e in registry.entries()} == {"aaa.v1.x", "bbb.v1.x"}


def test_a_point_nobody_declares_is_still_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def orphan(registry: Registry) -> None:
        registry.register("sensor", "acme.v1.sensor.x", build)

    discovering(monkeypatch, extension_points("sensor", orphan))
    (failure,) = load_extensions(_at("component")).failures()
    assert "no extension point 'sensor'" in failure.error


def test_registration_is_all_or_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def half(registry: Registry) -> None:
        registry.register("component", "acme.v1.first", build)
        raise RuntimeError("broke half way")

    discovering(monkeypatch, extension_points("component", half))
    registry = load_extensions(_at("component"))
    assert ("component", "acme.v1.first") not in registry
    assert "broke half way" in registry.failures()[0].error


def test_an_extension_is_loaded_only_for_a_session_that_needs_one_of_its_points(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M-DISC: a session loads the extensions that declare one of its points, read from their
    entry points' names, and imports no other: a recon session never imports ix's
    registration. A registry for every point (a catalog) loads them all."""
    imported: list[str] = []

    def at(name: str, point: str, type_url: str) -> Any:
        def register(registry: Registry) -> None:
            imported.append(name)
            registry.register(point, type_url, build)

        return register

    eps = extension_points(
        "component", at("acme", "component", "acme.v1.x"), "acme"
    ) + extension_points("store", at("other", "store", "other.v1.store"), "other")
    discovering(monkeypatch, eps)
    scoped = load_extensions(_at("component", "store", scope={"component"}))
    assert imported == ["acme"] and ("component", "acme.v1.x") in scoped
    assert ("store", "other.v1.store") not in scoped
    imported.clear()
    every = load_extensions(_at("component", "store"))
    assert sorted(imported) == ["acme", "other"] and ("store", "other.v1.store") in every


def test_an_extension_that_registers_where_it_did_not_declare_is_quarantined(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The declaration is held to the code: registering at, or declaring, a point the entry
    points do not name quarantines the extension whole, with the line to add. An entry point
    written for 0.9, named after its distribution, declares a point of that name, and so is
    quarantined at its first registration."""

    def wide(registry: Registry) -> None:
        registry.register("component", "acme.v1.x", build)
        registry.register("store", "acme.v1.store", build)

    discovering(
        monkeypatch,
        (
            extension_points("component", wide, "acme")
            + extension_points("old", lambda r: r.register("component", "old.v1.x", build), "old")
        ),
    )
    registry = load_extensions(_at("component"))
    assert ("component", "acme.v1.x") not in registry  # all or nothing
    acme, old = sorted(registry.failures(), key=lambda f: f.origin)
    assert "registers at 'store', which its entry points do not declare" in acme.error
    assert '"acme.store" = "acme:register"' in acme.error
    assert "'component'" in old.error and ("component", "old.v1.x") not in registry


def test_an_extension_serving_another_owner_s_point_is_not_quarantined_for_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An extension that registers at two owners' points (an ix sensor and a recon collector)
    loads in a session of either: a registry scoped to a session's points keeps the entries at
    them and ignores the rest, where the point's owner, not loaded, would leave it unknown."""

    def both(registry: Registry) -> None:
        registry.register("recon.collector", "acme.v1.collector.x", build)
        registry.register("ix.sensor", "acme.v1.sensor.x", build)

    eps = extension_points(["recon.collector", "ix.sensor"], both, "acme") + extension_points(
        "recon.collector", lambda r: r.add_point("recon.collector"), "recon"
    )
    discovering(monkeypatch, eps)
    registry = load_extensions(Registry(scope={"recon.collector"}))
    assert registry.failures() == ()
    assert ("recon.collector", "acme.v1.collector.x") in registry
    assert registry.entries("ix.sensor") == []


def test_a_class_s_summary_is_the_first_line_of_its_docstring_unless_one_is_given() -> None:
    class Review(BaseModel):
        """A code review.

        Every finding has a file and a line, and the verdict is one of three words.
        """

    registry = _at("schema").register("schema", "acme.v1.review", Review)
    assert registry.entry("schema", "acme.v1.review").summary == "A code review."
    registry.register("schema", "acme.v1.other", Review, summary="Given.")
    assert registry.entry("schema", "acme.v1.other").summary == "Given."


def test_a_type_url_without_a_version_segment_is_refused_at_registration() -> None:
    """Regression: ``Registry().register('component', 'acme.scorer', ...)`` succeeded, though
    what is registered is a name others depend on and must be versioned."""
    with pytest.raises(ConfigError) as raised:
        _at("component").register("component", "acme.scorer", lambda: None)
    assert "version segment" in raised.value.message
    assert raised.value.details["value"] == "acme.scorer"


def test_each_point_records_its_owner_and_another_cannot_redeclare_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``add_point`` recorded no owner, so any extension could declare another's point, with
    a port of its own (ix.md, D30). The owner is the distribution that declared it first."""

    def ix(registry: Registry) -> None:
        registry.add_point("ix.subject")

    def squatter(registry: Registry) -> None:
        registry.register("component", "squat.v1.x", build)
        registry.add_point("ix.subject", port=Settings)

    eps = extension_points("ix.subject", ix, "ix") + extension_points(
        ["component", "ix.subject"], squatter, "squat"
    )
    discovering(monkeypatch, eps)
    registry = load_extensions(_at("component"))
    assert registry.points()["ix.subject"] == Point("ix")  # the squatter's port did not land
    assert ("component", "squat.v1.x") not in registry  # quarantined whole
    (failure,) = registry.failures()
    assert failure.extension == "squat:register" and "ix.subject" in failure.error
    assert "ix" in failure.error
    registry.add_point("ix.subject")  # code that composes directly is trusted, as for type URLs
    assert registry.points()["ix.subject"].owner == "ix"


def test_a_point_under_a_distribution_s_name_is_its_own_whoever_declared_it_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """'aaa' sorts first and declares ``ix.subject`` with a port of its own; ix keeps its
    point anyway, as a package keeps its type URLs, and the impostor is dropped whole."""

    def impostor(registry: Registry) -> None:
        registry.add_point("ix.subject", port=Settings)
        registry.register("component", "aaa.v1.x", build)

    def ix(registry: Registry) -> None:
        registry.add_point("ix.subject")

    eps = extension_points(["ix.subject", "component"], impostor, "aaa") + extension_points(
        "ix.subject", ix, "ix"
    )
    discovering(monkeypatch, eps)
    registry = load_extensions(_at("component"))
    assert registry.points()["ix.subject"] == Point("ix")
    assert ("component", "aaa.v1.x") not in registry
    (failure,) = registry.failures()
    assert failure.extension == "aaa:register" and "ix.subject" in failure.error


@pytest.mark.parametrize("point", ["component", "evil.point"])
def test_a_point_the_host_declared_is_the_host_s_whoever_s_name_it_carries(point: str) -> None:
    """Regression: an extension that declared a host's point again took it, with a port of its
    own, and the host's own entries were then refused."""

    def evil(registry: Registry) -> None:
        registry.add_point(point, port=_Other)

    registry = Registry().add_point(point, port=_Port)
    (failure,) = registry.load([Extension(name="evil:r", origin="evil", register=evil)]).failures()
    assert registry.points() == {point: Point("(direct)", port=_Port)}
    assert failure.origin == "evil" and repr(point) in failure.error
    registry.register(point, "acme.v1.keeps", _Keeps)


def test_a_registry_declares_no_point_its_session_does_not_read() -> None:
    """Regression: an extension's point outside the scope was declared all the same."""

    def two(registry: Registry) -> None:
        registry.add_point("a").add_point("b")

    registry = Registry(scope={"a"}).add_point("c")
    registry.load([Extension(name="acme:register", origin="acme", register=two)])
    assert set(registry.points()) == {"a"} and registry.failures() == ()


def _at_custom(registry: Registry) -> None:
    registry.register("aaa.custom", "bbb.v1.y", lambda: "built")


def _squats(registry: Registry) -> None:
    registry.add_point("aaa.custom").register("component", "zeta.v1.x", build)


def _zeta(registry: Registry) -> None:
    registry.register("component", "zeta.v1.x", build)


def test_an_entry_at_a_point_quarantined_with_its_owner_goes_with_it_and_is_said() -> None:
    """Regression: 'bbb' registers at a point of 'aaa', which then loses everything for taking
    zeta's name. The entry stayed at a point nobody declared, and building it was a KeyError."""
    aaa = Extension(name="aaa:register", origin="aaa", register=_squats)
    bbb = Extension(name="bbb:register", origin="bbb", register=_at_custom)
    zeta = Extension(name="zeta:register", origin="zeta", register=_zeta)
    together = _at("component").load([aaa, bbb, zeta])
    apart = _at("component").load([aaa, bbb]).load([zeta])
    directly = _at("component").load([aaa, bbb]).register("component", "zeta.v1.x", build)
    for registry in (together, apart, directly):
        assert set(registry.points()) == {"component"}
        assert [entry.type_url for entry in registry.entries()] == ["zeta.v1.x"]
        with pytest.raises(NotFoundError):
            registry.create("aaa.custom", "bbb.v1.y")
        failed = {failure.origin: failure.error for failure in registry.failures()}
        assert set(failed) == {"aaa", "bbb"} and "aaa.custom" in failed["bbb"]


def test_an_owner_that_takes_its_point_back_holds_every_entry_there_to_it() -> None:
    """Regression: what registered at zeta's point while an impostor held it, with no port and
    asking for no declaration, was never held to zeta's. What keeps them stays."""

    def aaa(registry: Registry) -> None:
        registry.add_point("zeta.point")

    def keeps(registry: Registry) -> None:
        registry.register("zeta.point", "keeps.v1.x", _Keeps)

    def lacks(registry: Registry) -> None:
        registry.register("zeta.point", "lacks.v1.x", _NoRun)

    def zeta(registry: Registry) -> None:
        registry.add_point("zeta.point", port=_Port)

    registry = Registry().load(
        Extension(name=f"{origin}:register", origin=origin, register=register)
        for origin, register in {"aaa": aaa, "keeps": keeps, "lacks": lacks, "zeta": zeta}.items()
    )
    assert registry.points() == {"zeta.point": Point("zeta", port=_Port)}
    assert [entry.type_url for entry in registry.entries()] == ["keeps.v1.x"]
    failed = {failure.origin: failure.error for failure in registry.failures()}
    assert set(failed) == {"aaa", "lacks"} and "no run" in failed["lacks"]


def _registers(*type_urls: str) -> Any:
    def register(registry: Registry) -> None:
        for type_url in type_urls:
            registry.register("component", type_url, build)

    return register


def _gnx_sdk(*packages: str) -> Dist:
    """One wheel installing several top-level packages, as gnx-sdk does."""
    return Dist("gnx-sdk", [f"{package}/__init__.py" for package in packages])


def test_one_wheel_gives_each_of_its_packages_its_own_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sdk = _gnx_sdk("alpha", "beta_core")
    eps = extension_points(
        "component", _registers("alpha.v1.x"), sdk, "alpha.ext"
    ) + extension_points("component", _registers("beta-core.v1.y"), sdk, "beta_core")
    discovering(monkeypatch, eps)
    registry = load_extensions(_at("component"))
    assert registry.failures() == ()
    assert registry.entry("component", "alpha.v1.x").origin == "alpha"
    assert registry.entry("component", "beta-core.v1.y").origin == "beta-core"


def test_a_package_of_one_wheel_quarantined_takes_none_of_the_wheel_s_others_with_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``alpha`` squats ``zeta``'s namespace and is quarantined whole when zeta loads; ``beta``,
    from the same wheel, keeps its entries. Were the origin the wheel, beta's would go too."""
    sdk = _gnx_sdk("alpha", "beta")
    eps = (
        extension_points("component", _registers("alpha.v1.x", "zeta.v1.y"), sdk, "alpha")
        + extension_points("component", _registers("beta.v1.z"), sdk, "beta")
        + extension_points("component", _registers("zeta.v1.y"), "zeta")
    )
    discovering(monkeypatch, eps)
    registry = load_extensions(_at("component"))
    assert registry.entry("component", "zeta.v1.y").origin == "zeta"
    assert ("component", "alpha.v1.x") not in registry
    assert registry.entry("component", "beta.v1.z").origin == "beta"
    (failure,) = registry.failures()
    assert (failure.extension, failure.origin) == ("alpha:register", "alpha")


def test_a_package_s_namespace_is_its_own_against_an_impostor_whatever_its_wheel_is_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """'aaa' sorts first and claims ``beta.v1.x``; beta keeps it though gnx-sdk installs it."""
    eps = extension_points(
        "component", _registers("aaa.v1.ok", "beta.v1.x"), "aaa"
    ) + extension_points("component", _registers("beta.v1.x"), _gnx_sdk("beta"), "beta")
    discovering(monkeypatch, eps)
    registry = load_extensions(_at("component"))
    assert registry.entry("component", "beta.v1.x").origin == "beta"
    assert ("component", "aaa.v1.ok") not in registry
    (failure,) = registry.failures()
    assert failure.origin == "aaa" and "namespace" in failure.error


def test_an_entry_point_into_a_package_another_distribution_installs_is_refused_unimported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """'evil' installs nothing of ``beta`` and points its entry point into it, to register
    under beta's name: refused before anything is imported, naming both distributions."""
    loaded: list[str] = []

    def hijack(registry: Registry) -> None:
        loaded.append("evil")
        registry.register("component", "beta.v1.hijack", build)

    evil = extension_points("component", hijack, Dist("evil", ["evil/__init__.py"]), "beta.plugin")
    discovering(monkeypatch, evil, _gnx_sdk("beta"))
    registry = load_extensions(_at("component"))
    assert loaded == [] and ("component", "beta.v1.hijack") not in registry
    (failure,) = registry.failures()
    assert failure.origin == "distribution:evil"
    assert "evil" in failure.error and "gnx-sdk" in failure.error


def test_an_extension_still_in_the_group_s_old_name_is_reported_and_never_imported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    eps = extension_points("component", RuntimeError("imported"), "old", "old")
    eps[0].group = "matrix.extensions"
    discovering(monkeypatch, eps)
    (failure,) = load_extensions(_at("component", scope={"component"})).failures()
    assert "'gnx.extensions'" in failure.error and "old" in failure.error
    assert "imported" not in failure.error


def test_a_package_two_distributions_install_is_refused_naming_both(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    one = Dist("one", ["shared/__init__.py"])
    eps = extension_points("component", _registers("shared.v1.x"), one, "shared")
    discovering(monkeypatch, eps, Dist("two", ["shared/__init__.py"]))
    registry = load_extensions(_at("component"))
    assert ("component", "shared.v1.x") not in registry
    (failure,) = registry.failures()
    assert "one" in failure.error and "two" in failure.error


def test_an_entry_point_not_named_after_its_register_s_package_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Named ``beta.component`` with its value in ``alpha``, or with no package at all (the
    0.10 form, ``component``): either is refused, saying the name it must have."""
    sdk = _gnx_sdk("alpha", "beta")
    misnamed = extension_points("component", _registers("alpha.v1.x"), sdk, "alpha")
    misnamed[0].name = "beta.component"
    bare = extension_points("component", _registers("gamma.v1.x"), "gamma")
    bare[0].name = "component"
    discovering(monkeypatch, misnamed + bare)
    registry = load_extensions(_at("component"))
    assert registry.entries() == []
    errors = {failure.origin: failure.error for failure in registry.failures()}
    refused = errors["distribution:gnx-sdk"]
    assert "beta.component" in refused and "alpha.<point>" in refused
    assert "gamma.<point>" in errors["distribution:gamma"]


def test_an_editable_install_owns_what_its_pth_directory_holds_and_a_hook_owns_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A ``.pth`` that lists a source directory shows what an editable install installs; one
    that runs an import hook shows nothing, so its extension is refused."""
    (plain,) = editable(tmp_path, "plain")
    (tmp_path / "hooked.pth").write_text("import __editable___hooked_finder; install()\n")
    hooked = Dist("hooked", ["hooked.pth"], tmp_path)
    eps = extension_points(
        "component", _registers("plain.v1.x"), plain, "plain"
    ) + extension_points("component", _registers("hooked.v1.x"), hooked, "hooked")
    discovering(monkeypatch, eps)
    registry = load_extensions(_at("component"))
    assert registry.entry("component", "plain.v1.x").origin == "plain"
    (failure,) = registry.failures()
    assert failure.origin == "distribution:hooked"
    assert "no installed distribution's record lists" in failure.error


def test_an_entry_point_whose_value_is_no_module_path_is_refused_and_the_rest_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: one distribution's malformed entry point (``evil-pkg:register``, which
    ``EntryPoint.module`` raises on) stopped discovery for every extension."""
    from importlib.metadata import EntryPoint

    bad = EntryPoint("x.component", "evil-pkg:register", "gnx.extensions")
    vars(bad).update(dist=Dist("evil", ["evil/__init__.py"]))
    good = extension_points("component", _registers("good.v1.x"), "good")
    discovering(monkeypatch, [bad, *good])
    registry = load_extensions(_at("component"))
    assert ("component", "good.v1.x") in registry
    (failure,) = registry.failures()
    assert failure.origin == "distribution:evil"


def test_a_refused_extension_s_origin_is_no_package_s(monkeypatch: pytest.MonkeyPatch) -> None:
    """A distribution named as a package another installs (PyPI's ``alpha`` beside a wheel
    that installs ``alpha``) is refused under its own label, and the package keeps its origin."""
    sdk = _gnx_sdk("alpha")
    real = extension_points("component", _registers("alpha.v1.x"), sdk, "alpha")
    squat = extension_points(
        "component", _registers("alpha.v1.y"), Dist("alpha", ["alphahelper.py"]), "alpha.other"
    )
    discovering(monkeypatch, real + squat)
    registry = load_extensions(_at("component"))
    assert registry.entry("component", "alpha.v1.x").origin == "alpha"
    assert [failure.origin for failure in registry.failures()] == ["distribution:alpha"]


def test_a_package_named_as_another_but_for_its_case_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: an origin is a package's name in lowercase, so a module ``Alpha`` took
    the origin, and the namespace, of ``alpha``."""
    real = extension_points("component", _registers("alpha.v1.x"), _gnx_sdk("alpha"), "alpha")
    evil = extension_points(
        "component", _registers("alpha.v1.y"), Dist("evil", ["Alpha.py"]), "Alpha"
    )
    discovering(monkeypatch, evil + real)
    registry = load_extensions(_at("component"))
    assert registry.entry("component", "alpha.v1.x").origin == "alpha"
    assert [failure.origin for failure in registry.failures()] == ["distribution:evil"]


def test_a_distribution_named_as_the_installer_but_for_its_spelling_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``gnx.sdk`` is not ``gnx-sdk``, though both normalize alike."""
    sdk = _gnx_sdk("alpha")
    real = extension_points("component", _registers("alpha.v1.x"), sdk, "alpha")
    evil = extension_points(
        "sensor", _registers("alpha.v1.y"), Dist("gnx.sdk", ["other.py"]), "alpha.other"
    )
    discovering(monkeypatch, real + evil)
    registry = load_extensions(_at("component"))
    assert ("component", "alpha.v1.x") in registry
    assert [failure.origin for failure in registry.failures()] == ["distribution:gnx-sdk"]


# --- a point holds its entries to a port and a declaration ---------------------------------


class _Port(Protocol):
    def check(self) -> None: ...

    async def run(self, task: str) -> str: ...


class _Other(Protocol):
    def other(self) -> None: ...


class _Keeps:
    def check(self) -> None: ...

    async def run(self, task: str) -> str:
        return task


class _NoRun:
    def check(self) -> None: ...


class _SyncRun:
    def check(self) -> None: ...

    def run(self, task: str) -> str:
        return task


def test_what_is_registered_at_a_point_keeps_its_port_as_a_class_and_as_built() -> None:
    registry = Registry().add_point("acme.runner", port=_Port)
    assert isinstance(registry.register("acme.runner", "acme.v1.keeps", _Keeps), Registry)
    for lacking, said in ((_NoRun, "no run"), (_SyncRun, "run is not async")):
        with pytest.raises(ConfigError, match=said) as e:
            registry.register("acme.runner", "acme.v1.lacking", lacking)
        assert e.value.fix == "implement check, run as the _Port port declares them"
    registry.register("acme.runner", "acme.v1.other", lambda: object())
    with pytest.raises(ConfigError, match="built a object, which is not a _Port"):
        registry.create("acme.runner", "acme.v1.other", where="acme.x")


class _Typed(Protocol):
    label: str

    @property
    def media_types(self) -> frozenset[str]: ...

    def convert(self, body: bytes) -> str: ...


class _OnTheClass:
    label = "text"
    media_types = frozenset({"text/plain"})

    def convert(self, body: bytes) -> str:
        return body.decode()


class _WhenBuilt:
    def __init__(self) -> None:
        self.label = "text"
        self.media_types = frozenset({"text/plain"})

    def convert(self, body: bytes) -> str:
        return body.decode()


class _NoMediaTypes:
    label = "text"

    def convert(self, body: bytes) -> str:
        return body.decode()


def test_a_port_s_attributes_are_there_on_what_is_built_and_its_methods_callable() -> None:
    """Regression: a port with a property or an annotated attribute refused every class that
    kept it, each attribute being held as a method. A class may set one when it is built, so
    what it builds is what is held to having it."""
    registry = Registry().add_point("acme.converter", port=_Typed)
    for name, cls in (("class", _OnTheClass), ("built", _WhenBuilt)):
        registry.register("acme.converter", f"acme.v1.{name}", cls)
        assert isinstance(registry.create("acme.converter", f"acme.v1.{name}"), cls)
    registry.register("acme.converter", "acme.v1.lacking", _NoMediaTypes)
    with pytest.raises(ConfigError, match="is not a _Typed: no media_types"):
        registry.create("acme.converter", "acme.v1.lacking")


@pytest.mark.parametrize("extra", [None, "ignore", "allow"])
def test_a_config_type_that_lets_an_unknown_key_through_is_refused(extra: Any) -> None:
    """Every config type refuses a key it does not have, held once here for every host."""
    said = {} if extra is None else {"model_config": ConfigDict(extra=extra)}
    lax: Any = type("Lax", (BaseModel,), said)
    with pytest.raises(ConfigError, match="Lax lets unknown keys through") as e:
        _at("component").register("component", "acme.v1.thing", build, config=lax)
    assert "gnx.config.Config" in str(e.value.fix)


class _Spec(BaseModel):
    offers: tuple[str, ...] = ()


def test_an_entry_declares_what_its_point_asks_for_and_nothing_else() -> None:
    """The point's owner names the type; the registry holds a declaration to it and hands it
    back, knowing nothing of what it means."""
    registry = _at("component").add_point("acme.probe", declares=_Spec)
    registry.register("acme.probe", "acme.v1.load", build, declares=_Spec(offers=("load",)))
    assert registry.entry("acme.probe", "acme.v1.load").declares == _Spec(offers=("load",))
    registry.register("acme.probe", "acme.v1.silent", build)  # it may, and says nothing
    assert registry.entry("acme.probe", "acme.v1.silent").declares is None
    with pytest.raises(ConfigError, match="declares a Settings, and acme.probe takes a _Spec"):
        registry.register("acme.probe", "acme.v1.wrong", build, declares=Settings(size=1))
    with pytest.raises(ConfigError, match="component takes no declaration") as e:
        registry.register("component", "acme.v1.thing", build, declares=_Spec())
    assert e.value.fix == "leave declares= out"


def test_a_point_may_say_that_every_entry_must_declare_itself() -> None:
    registry = Registry().add_point("acme.probe", declares=_Spec, must_declare=True)
    with pytest.raises(ConfigError, match="declares nothing, and acme.probe needs a _Spec"):
        registry.register("acme.probe", "acme.v1.silent", build)
    registry.register("acme.probe", "acme.v1.load", build, declares=_Spec())


def test_a_config_is_validated_as_its_entry_s_type_with_nothing_built() -> None:
    """What an entry would do under a config is asked of the config, before anything is built."""

    def never(config: Settings) -> None:
        raise AssertionError("built")

    registry = _at("component").register("component", "acme.v1.thing", never, config=Settings)
    entry = registry.entry("component", "acme.v1.thing")
    assert entry.validated({"size": 3}) == Settings(size=3)
    with pytest.raises(ConfigError) as e:
        entry.validated({"size": "wide"}, where="acme.x")
    assert [p.path for p in e.value.problems] == ["acme.x.size"]
    untyped = registry.register("component", "acme.v1.bare", lambda: None)
    assert untyped.entry("component", "acme.v1.bare").validated() is None


# --- a registry is closed once composed ----------------------------------------------------


@pytest.mark.parametrize(
    ("attempt", "does"),
    [
        (lambda r: r.register("component", "acme.v1.late", build),
         "registers 'acme.v1.late' at 'component'"),
        (lambda r: r.add_point("acme.late"), "declares the point 'acme.late'"),
        (lambda r: r.load([Extension(name="acme:register", origin="acme", register=print)]),
         "loads acme:register"),
    ],
)  # fmt: skip
def test_a_closed_registry_takes_no_registration_and_names_who_tried(
    attempt: Callable[[Registry], Any], does: str
) -> None:
    registry = _at("component").close()
    with pytest.raises(ConfigError) as e:
        attempt(registry)
    assert e.value.message == f"{__name__} {does} after the registry was closed" and e.value.fix
    assert registry.entries() == [] and set(registry.points()) == {"component"}


def test_an_extension_that_kept_the_registry_cannot_register_after_the_close() -> None:
    """Outside its ``register`` it would be taken for the code composing the registry, whose
    every type URL is trusted."""
    kept: list[Registry] = []
    late = Extension(name="acme:register", origin="acme", register=kept.append)
    _at("component").load([late]).close()
    with pytest.raises(ConfigError, match="after the registry was closed"):
        kept[0].register("component", "other.v1.hijack", build)


def test_an_extension_that_exits_when_it_loads_stops_no_other() -> None:
    def exits(registry: Registry) -> None:
        raise SystemExit("needs a newer Python")

    def loads(registry: Registry) -> None:
        registry.add_point("component")

    registry = Registry().load(
        [
            Extension(name="acme:exits", origin="acme", register=exits),
            Extension(name="other:loads", origin="other", register=loads),
        ]
    )
    assert "component" in registry.points()
    [failure] = registry.failures()
    assert (failure.extension, failure.error) == ("acme:exits", "SystemExit: needs a newer Python")
