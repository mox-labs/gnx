"""The projection: components/ → Claude Code plugins (plugins/ + .claude-plugin/marketplace.json).

Projection grain: components are per-unit (D21/D23), plugins are coarser. The regrouping
is declared in components/bundles.yaml, never inferred — see that file's header. plugins/
is generated output: committed, never hand-authored.
"""

from __future__ import annotations

import filecmp
import json
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from gnx.domain.errors import Problem


def _frontmatter(md: str) -> dict[str, object]:
    """Parse the YAML frontmatter of a payload (between the first pair of --- fences)."""
    m = re.match(r"^---\r?\n(.*?)\r?\n---", md, re.S)
    return (yaml.safe_load(m.group(1)) or {}) if m else {}


def _one_line(text: str) -> str:
    """Collapse a (possibly multi-line) description to one tight line."""
    return " ".join((text or "").split())


def _copy_tree(src: Path, dst: Path) -> None:
    """Copy a payload directory whole.

    Skills carry references/, examples/, scripts/ and assets/ — those files ARE the
    payload under progressive disclosure. Copying only SKILL.md ships a skill whose
    own text points at files that are not there.
    """
    shutil.copytree(src, dst, dirs_exist_ok=True)


def build_plugin(
    root: Path, spec: dict[str, Any], defaults: dict[str, Any], out: Path
) -> tuple[dict[str, Any], list[str]]:
    """Write one plugin projection into `out`. Returns (marketplace entry, problems)."""
    problems: list[str] = []
    name = spec.get("name")
    if not name:
        return {}, ["a plugin entry has no name"]

    pdir = out / name
    (pdir / ".claude-plugin").mkdir(parents=True, exist_ok=True)

    # --- agents: components/agents/<slug>/agent.md -> agents/<agent-name>.md
    for slug in spec.get("agents") or []:
        src = root / "components" / "agents" / slug / "agent.md"
        if not src.exists():
            problems.append(f"{name}: agent component {slug!r} has no agent.md")
            continue
        fm = _frontmatter(src.read_text())
        # The CC-facing filename follows the agent's own `name`, which is allowed to
        # differ from the component directory (claim-extraction ships `extract`).
        agent_name = fm.get("name") or slug
        (pdir / "agents").mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, pdir / "agents" / f"{agent_name}.md")

    # --- skills: components/skills/<slug>/ -> skills/<slug>/ (whole tree)
    for slug in spec.get("skills") or []:
        src = root / "components" / "skills" / slug
        if not (src / "SKILL.md").exists():
            problems.append(f"{name}: skill component {slug!r} has no SKILL.md")
            continue
        _copy_tree(src, pdir / "skills" / slug)
        # The manifest is catalog-side metadata and overview.md the component's page on the
        # docsite: neither is part of the installed plugin.
        for catalog_side in ("manifest.yaml", "overview.md"):
            stale = pdir / "skills" / slug / catalog_side
            if stale.exists():
                stale.unlink()

    # --- external skills: a Capability's in-package semantic surface
    for ext in spec.get("external_skills") or []:
        src = root / ext["path"]
        if not (src / "SKILL.md").exists():
            problems.append(f"{name}: external skill path {ext['path']!r} has no SKILL.md")
            continue
        _copy_tree(src, pdir / "skills" / ext["name"])

    manifest = {
        "name": name,
        # Version comes from the declaration. Claude Code uses it as a cache key, so a
        # hardcoded constant means updates are never picked up.
        "version": spec.get("version", "0.0.0"),
        "description": _one_line(spec.get("description", "")),
        "author": spec.get("author", defaults.get("author")),
        "license": spec.get("license", defaults.get("license")),
        "keywords": spec.get("keywords") or [],
    }
    if spec.get("homepage"):
        manifest["homepage"] = spec["homepage"]
    if spec.get("repository"):
        manifest["repository"] = spec["repository"]
    manifest = {k: v for k, v in manifest.items() if v not in (None, [], "")}

    (pdir / ".claude-plugin" / "plugin.json").write_text(json.dumps(manifest, indent=2) + "\n")

    entry = {
        "name": name,
        "source": f"./plugins/{name}",
        "description": manifest.get("description", ""),
        "version": manifest["version"],
    }
    if spec.get("category"):
        entry["category"] = spec["category"]
    if manifest.get("keywords"):
        entry["keywords"] = manifest["keywords"]
    if manifest.get("author"):
        entry["author"] = manifest["author"]
    if manifest.get("license"):
        entry["license"] = manifest["license"]
    return entry, problems


def _strip_code(md: str) -> str:
    """Blank out fenced blocks and inline code spans, preserving line count.

    Markdown inside code is a specimen, not a link: these payloads show
    `![Architecture](./diagrams/architecture.svg)` to teach the syntax, and quote
    `[Benchmark](url)` as an example of a *bad* citation. Reporting those as broken links
    is how a gate teaches people to ignore it.
    """
    out: list[str] = []
    fenced = False
    for line in md.splitlines():
        if re.match(r"^\s*(```|~~~)", line):
            fenced = not fenced
            out.append("")
            continue
        out.append("" if fenced else re.sub(r"`[^`]*`", lambda m: " " * len(m.group(0)), line))
    return "\n".join(out)


def check_links(plugin_dir: Path) -> list[str]:
    """Relative markdown links inside a built plugin must resolve inside that plugin.

    A bundle entry-point skill links to its method skills as ../<sibling>/SKILL.md. That
    is broken relative to components/skills/ but correct once both are projected into the
    same plugin — so this is the only place the question can be answered. It also catches
    the opposite failure: a link to a component that was left out of the bundle.

    Install copies only the plugin subdirectory, so a link resolving outside plugin_dir is
    dead on an installed machine even though it resolves in this repo.
    """
    problems: list[str] = []
    root = plugin_dir.resolve()
    link = re.compile(r"\[[^\]]*\]\(([^)\s#]+)(?:#[^)]*)?\)")
    for md in sorted(plugin_dir.rglob("*.md")):
        for m in link.finditer(_strip_code(md.read_text())):
            target = m.group(1)
            if re.match(r"^(?:[a-z][a-z0-9+.-]*:|//|#|\$\{|\$[A-Z])", target):
                continue  # absolute URL, anchor, or a variable-rooted path
            resolved = (md.parent / target).resolve()
            rel = md.relative_to(plugin_dir)
            if not resolved.exists():
                problems.append(f"{plugin_dir.name}: {rel} -> {target} does not resolve")
            elif root not in resolved.parents and resolved != root:
                problems.append(
                    f"{plugin_dir.name}: {rel} -> {target} escapes the plugin "
                    "(install copies only this plugin's subdirectory)"
                )
    return problems


def _tree_differs(a: Path, b: Path) -> list[str]:
    """Paths differing between two trees. Used by --check to detect real drift."""
    diffs: list[str] = []

    def walk(d: Path) -> set[str]:
        if not d.exists():
            return set()
        return {
            str(p.relative_to(d)) for p in d.rglob("*") if p.is_file() and ".DS_Store" not in p.name
        }

    fa, fb = walk(a), walk(b)
    diffs += [f"only in existing: {p}" for p in sorted(fa - fb)]
    diffs += [f"only in rebuild:  {p}" for p in sorted(fb - fa)]
    for p in sorted(fa & fb):
        if not filecmp.cmp(a / p, b / p, shallow=False):
            diffs.append(f"changed: {p}")
    return diffs


def _git_dir(root: Path) -> Path:
    """The repository's git directory: `.git` itself, or what a worktree's `.git` file names.

    In a linked worktree `.git` is a file holding `gitdir: <path>`, and staging under it
    fails with NotADirectoryError. Staging stays inside the git dir so the final swap is a
    rename on one filesystem and never shows up as an untracked path.
    """
    dot_git = root / ".git"
    if dot_git.is_file():
        text = dot_git.read_text().strip()
        if text.startswith("gitdir:"):
            target = Path(text.removeprefix("gitdir:").strip())
            return target if target.is_absolute() else (root / target).resolve()
    return dot_git


@dataclass
class Projection:
    """What a build found and did. ``layout`` set: nothing was staged. ``problems`` set:
    nothing was written. ``drift`` is None unless the build only checked."""

    layout: list[Problem] = field(default_factory=list)
    entries: list[dict[str, Any]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    link_problems: list[str] = field(default_factory=list)
    drift: list[str] | None = None
    counts: dict[str, list[str]] = field(default_factory=dict)


def project(root: Path, doc: dict[str, Any], check: bool) -> Projection:
    """Build every plugin ``doc`` declares; with ``check``, diff against the committed
    projection, else replace it."""
    defaults = doc.get("defaults") or {}
    mp_meta = doc.get("marketplace") or {}
    result = Projection()

    # Build into a staging directory, then swap. The previous implementation rmtree'd
    # plugins/ up front, so any failure mid-build left the repo with no projection at all.
    staging = Path(tempfile.mkdtemp(prefix="gnx-build-", dir=_git_dir(root)))
    try:
        stage_plugins = staging / "plugins"
        stage_plugins.mkdir(parents=True)

        for spec in doc["plugins"]:
            entry, problems = build_plugin(root, spec, defaults, stage_plugins)
            result.problems += problems
            if entry:
                result.entries.append(entry)

        # Links can only be checked once every member of a bundle is in place.
        for spec in doc["plugins"]:
            pdir = stage_plugins / spec["name"]
            if pdir.exists():
                result.link_problems += check_links(pdir)
        if result.problems:
            return result

        marketplace: dict[str, Any] = {"name": mp_meta.get("name", "gnx")}
        if mp_meta.get("owner"):
            marketplace["owner"] = mp_meta["owner"]
        if mp_meta.get("metadata"):
            md = dict(mp_meta["metadata"])
            if md.get("description"):
                md["description"] = _one_line(md["description"])
            marketplace["metadata"] = md
        marketplace["plugins"] = result.entries
        mp_text = json.dumps(marketplace, indent=2) + "\n"

        live_plugins = root / "plugins"
        live_mp = root / ".claude-plugin" / "marketplace.json"

        if check:
            result.drift = _tree_differs(live_plugins, stage_plugins)
            existing_mp = live_mp.read_text() if live_mp.exists() else None
            if existing_mp != mp_text:
                result.drift.append("changed: .claude-plugin/marketplace.json")
            return result

        if live_plugins.exists():
            shutil.rmtree(live_plugins)
        shutil.move(str(stage_plugins), str(live_plugins))
        live_mp.parent.mkdir(parents=True, exist_ok=True)
        live_mp.write_text(mp_text)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    for e in result.entries:
        counts = []
        pdir = root / "plugins" / e["name"]
        for sub, label in (("agents", "agent"), ("skills", "skill")):
            n = len(list((pdir / sub).glob("*"))) if (pdir / sub).exists() else 0
            if n:
                counts.append(f"{n} {label}{'s' if n != 1 else ''}")
        result.counts[e["name"]] = counts
    return result
