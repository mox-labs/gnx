"""The projection: components/ → Claude Code plugins (plugins/ + .claude-plugin/marketplace.json),
and the index of them that gnx carries.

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

from gnx.domain.plugins import Bundles, Defaults, Index, Plugin
from gnx.problems import Problem

MARKETPLACE = ".claude-plugin/marketplace.json"
#: Where the index goes: this package's own source, so its wheel carries it.
INDEX = "components/capabilities/gnx/src/gnx/assets/plugins.json"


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


def missing_components(root: Path, bundles: Bundles) -> list[Problem]:
    """Every agent and skill a plugin names that is not where it would be copied from."""
    found: list[Problem] = []
    for i, plugin in enumerate(bundles.plugins):
        payloads = [
            *((f"agents.{j}", _agent(slug)) for j, slug in enumerate(plugin.agents)),
            *((f"skills.{j}", f"{_skill(slug)}/SKILL.md") for j, slug in enumerate(plugin.skills)),
            *(
                (f"external_skills.{j}.path", f"{skill.path}/SKILL.md")
                for j, skill in enumerate(plugin.external_skills)
            ),
        ]
        found += [
            Problem(
                path=f"plugins.{i}.{at}",
                kind="name_unknown",
                message=f"{plugin.name} names a component with no {payload}",
                fix="correct the name, or add the component",
            )
            for at, payload in payloads
            if not (root / payload).is_file()
        ]
    return found


def _agent(slug: str) -> str:
    return f"components/agents/{slug}/agent.md"


def _skill(slug: str) -> str:
    return f"components/skills/{slug}"


def build_plugin(root: Path, plugin: Plugin, defaults: Defaults, out: Path) -> dict[str, Any]:
    """Write one plugin projection into `out`, and return its marketplace entry."""
    pdir = out / plugin.name
    (pdir / ".claude-plugin").mkdir(parents=True, exist_ok=True)

    # --- agents: components/agents/<slug>/agent.md -> agents/<agent-name>.md
    for slug in plugin.agents:
        src = root / _agent(slug)
        fm = _frontmatter(src.read_text())
        # The CC-facing filename follows the agent's own `name`, which is allowed to
        # differ from the component directory (claim-extraction ships `extract`).
        agent_name = fm.get("name") or slug
        (pdir / "agents").mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, pdir / "agents" / f"{agent_name}.md")

    # --- skills: components/skills/<slug>/ -> skills/<slug>/ (whole tree)
    for slug in plugin.skills:
        _copy_tree(root / _skill(slug), pdir / "skills" / slug)
        # The manifest is catalog-side metadata and overview.md the component's page on the
        # docsite: neither is part of the installed plugin.
        for catalog_side in ("manifest.yaml", "overview.md"):
            stale = pdir / "skills" / slug / catalog_side
            if stale.exists():
                stale.unlink()

    # --- external skills: a Capability's in-package semantic surface
    for skill in plugin.external_skills:
        _copy_tree(root / skill.path, pdir / "skills" / skill.name)

    author = plugin.author or defaults.author
    said = {
        "description": _one_line(plugin.description),
        "author": author.model_dump(exclude_none=True) if author else None,
        "license": plugin.license or defaults.license,
        "keywords": list(plugin.keywords),
    }
    # `needs` has no key here: a manifest declares no program, and `claude plugin validate
    # --strict` refuses a key it does not know. The index carries them.
    manifest = {
        "name": plugin.name,
        # Claude Code's cache key: an update is picked up only when it changes.
        "version": plugin.version,
        **said,
        "homepage": plugin.homepage,
        "repository": plugin.repository,
        "dependencies": list(plugin.requires),
    }
    (pdir / ".claude-plugin" / "plugin.json").write_text(_json(manifest))
    return _said(
        {
            "name": plugin.name,
            "source": f"./plugins/{plugin.name}",
            "description": said["description"],
            "version": plugin.version,
            "category": plugin.category,
            "keywords": said["keywords"],
            "author": said["author"],
            "license": said["license"],
        }
    )


def _said(data: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if v not in (None, [], "")}


def _json(data: dict[str, Any]) -> str:
    return json.dumps(_said(data), indent=2) + "\n"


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
    """What a build found and did. ``layout`` set: nothing was staged. ``drift`` is None unless
    the build only checked."""

    layout: list[Problem] = field(default_factory=list)
    entries: list[dict[str, Any]] = field(default_factory=list)
    link_problems: list[str] = field(default_factory=list)
    drift: list[str] | None = None
    counts: dict[str, list[str]] = field(default_factory=dict)


def project(root: Path, bundles: Bundles, distribution: str, check: bool) -> Projection:
    """Build every plugin ``bundles`` declares, and their index; with ``check``, diff against
    what is committed, else replace it."""
    market = bundles.marketplace
    result = Projection()

    # Build into a staging directory, then swap. The previous implementation rmtree'd
    # plugins/ up front, so any failure mid-build left the repo with no projection at all.
    staging = Path(tempfile.mkdtemp(prefix="gnx-build-", dir=_git_dir(root)))
    try:
        stage_plugins = staging / "plugins"
        stage_plugins.mkdir(parents=True)

        for plugin in bundles.plugins:
            entry = build_plugin(root, plugin, bundles.defaults, stage_plugins)
            result.entries.append(entry)
            result.link_problems += check_links(stage_plugins / plugin.name)

        about = {"description": _one_line(market.metadata.description)} if market.metadata else None
        index = Index(
            marketplace=market.name,
            source=market.source,
            distribution=distribution,
            plugins=bundles.plugins,
        )
        written = {
            MARKETPLACE: _json(
                {
                    "name": market.name,
                    "owner": market.owner.model_dump(exclude_none=True) if market.owner else None,
                    "metadata": about,
                    "plugins": result.entries,
                }
            ),
            INDEX: _json(
                {"schema": index.schema_, **index.model_dump(mode="json", exclude_defaults=True)}
            ),
        }

        live_plugins = root / "plugins"
        if check:
            result.drift = _tree_differs(live_plugins, stage_plugins)
            for name, text in written.items():
                live = root / name
                if not live.exists() or live.read_text() != text:
                    result.drift.append(f"changed: {name}")
            return result

        if live_plugins.exists():
            shutil.rmtree(live_plugins)
        shutil.move(str(stage_plugins), str(live_plugins))
        for name, text in written.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    for plugin in bundles.plugins:
        pdir = root / "plugins" / plugin.name
        for sub, label in (("agents", "agent"), ("skills", "skill")):
            n = len(list((pdir / sub).glob("*"))) if (pdir / sub).exists() else 0
            counts = result.counts.setdefault(plugin.name, [])
            if n:
                counts.append(f"{n} {label}{'s' if n != 1 else ''}")
    return result
