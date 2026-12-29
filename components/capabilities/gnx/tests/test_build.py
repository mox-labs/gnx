"""`gnx build` projects a skill's payload and leaves its catalog-side files behind."""

from __future__ import annotations

from pathlib import Path

from gnx.adapters._out.projection import Catalog, build_plugin
from gnx.domain.plugins import Defaults, Plugin


def _skill(root: Path, slug: str) -> None:
    d = root / "components" / "skills" / slug
    (d / "references").mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {slug}\ndescription: A skill.\n---\n\nBody.\n")
    (d / "references" / "more.md").write_text("More.\n")
    (d / "manifest.yaml").write_text(f"type_url: gnx.dev.v1.{slug}\nkind: Skill\n")
    (d / "overview.md").write_text(f"---\ntitle: {slug}\n---\n\n# {slug}\n")


def test_a_skills_manifest_and_overview_stay_out_of_its_plugin(tmp_path: Path) -> None:
    _skill(tmp_path, "demo")
    catalog = Catalog(tmp_path / "components", lambda name: None)
    out = tmp_path / "plugins"
    out.mkdir()

    plugin = Plugin(name="demo", version="0.1.0", description="A demo.", skills=("demo",))
    entry = build_plugin(catalog, plugin, Defaults(), out)

    assert entry["name"] == "demo"
    shipped = out / "demo" / "skills" / "demo"
    assert (shipped / "SKILL.md").exists()
    assert (shipped / "references" / "more.md").exists()
    assert not (shipped / "manifest.yaml").exists()
    assert not (shipped / "overview.md").exists()
