"""gnx-sdk, the one distribution gnx publishes, made from the workspace's members.

PyPI has unrelated projects named matrix, ix, recon, hardline, dao and gnx, so no member is
published alone. gnx-sdk ships every member's import package unchanged, with the union of
their third-party dependencies, scripts and entry points. A member's extra is gnx-sdk's extra
of that name, and `all` is every extra together. What it is built from is derived from the
members' pyproject.toml files, and written here by `write`:

* pyproject.toml, its metadata and its hatchling build configuration;
* src/<package>, a symlink to each member's src/<package>, which hatchling follows;
* LICENSE, a copy of the repository's.

Nothing else may sit beside them but README.md, CHANGELOG.md, build-constraints.txt (the build
backend a release is built with, by hash) and this file: a file hatchling would read
(hatch.toml, a build hook) fails `check`.

Nothing is resolved silently. Two members requiring one dependency have their bounds
intersected when they point the same way; a marker, a URL, a pin the others do not state, or
one name twice in a group of scripts or entry points fails, naming each. Bounds that allow no
version fail where the wheel is installed alone (`just sdk-standalone`).

    python sdk.py write          write them
    python sdk.py check          fail when any differs from what `write` would write
    python sdk.py compare DIR    gnx-sdk's wheel in DIR against the members' wheels there
    python sdk.py installed      in a venv holding gnx-sdk: each module comes from it alone

Run from the workspace (`uv --directory components/capabilities run python _sdk/sdk.py ...`),
except `installed`, which runs with the venv's own python.
"""

from __future__ import annotations

import configparser
import email
import hashlib
import json
import os
import re
import sys
import tomllib
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

NAME = "gnx-sdk"
VERSION = "0.1.0"
DESCRIPTION = (
    "Tools and libraries that make agents more effective and their work inspectable: "
    "every gnx capability in one distribution"
)

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parent
REPO = WORKSPACE.parent.parent
WRITE = "uv --directory components/capabilities run python _sdk/sdk.py write"

#: The files here that `write` does not write.
KEPT = ("README.md", "CHANGELOG.md", "build-constraints.txt", "sdk.py")
CHANGELOG = "https://github.com/mox-labs/gnx/blob/main/components/capabilities/_sdk/CHANGELOG.md"

problems: list[str] = []


@dataclass(frozen=True)
class Member:
    directory: Path
    project: dict[str, Any]
    package: str  # its one import package, under src/
    include: list[str]


def members() -> list[Member]:
    """The workspace's members, as its own pyproject.toml lists them."""
    workspace = tomllib.loads((WORKSPACE / "pyproject.toml").read_text())["tool"]["uv"]
    excluded = {
        p for pattern in workspace["workspace"].get("exclude", []) for p in WORKSPACE.glob(pattern)
    }
    if HERE not in excluded:
        sys.exit(f"{HERE.name} is a workspace member: add it to the workspace's exclude")
    found = {p for pattern in workspace["workspace"]["members"] for p in WORKSPACE.glob(pattern)}
    return [member(d) for d in sorted(found - excluded) if (d / "pyproject.toml").is_file()]


def member(directory: Path) -> Member:
    data = tomllib.loads((directory / "pyproject.toml").read_text())
    build = data.get("tool", {}).get("hatch", {}).get("build", {})
    targets = build.get("targets", {})
    wheel = targets.get("wheel", {})
    packages = wheel.get("packages", [])
    package = packages[0].removeprefix("src/") if len(packages) == 1 else ""
    include = build.get("include", [])
    if not (
        set(build) <= {"include", "targets"}
        and set(targets) <= {"wheel"}
        and set(wheel) <= {"packages", "sources"}
        and wheel.get("sources") == {"src": ""}
        and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", package)
        and packages[0] == f"src/{package}"
        and include
        and all(p.startswith(f"src/{package}/") and ".." not in p for p in include)
        and not (directory / "hatch.toml").exists()
        and not {"gui-scripts", "dynamic"} & set(data["project"])
    ):
        sys.exit(
            f"{directory.name}: its wheel is not built as every member's is (one package under "
            "src/, `sources = {src = ''}`, an include list under it, nothing else in "
            "[tool.hatch.build], no hatch.toml; no gui-scripts or dynamic fields), "
            "and the generator knows no other shape"
        )
    return Member(directory, data["project"], package, include)


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def intersect(what: str, stated: list[tuple[str, str]]) -> str:
    """One specifier set that every (member, specifier set) in `stated` allows: the highest
    lower bound and the lowest upper bound. Any other operator must be stated alike by all."""
    from packaging.specifiers import SpecifierSet
    from packaging.version import Version

    sets = [(who, SpecifierSet(spec)) for who, spec in stated]
    if any(s.operator not in (">=", ">", "<=", "<") for _, ss in sets for s in ss):
        if len({str(ss) for _, ss in sets}) > 1:
            listed = "; ".join(f"{who}: {ss or 'any'}" for who, ss in sets)
            problems.append(f"{what}: a pin the others do not state alike ({listed})")
        return str(sets[0][1])
    every = [s for _, ss in sets for s in ss]
    lows = [s for s in every if s.operator in (">=", ">")]
    highs = [s for s in every if s.operator in ("<=", "<")]
    low = max(lows, key=lambda s: (Version(s.version), s.operator == ">"), default=None)
    high = min(highs, key=lambda s: (Version(s.version), s.operator == "<="), default=None)
    return ",".join(str(s) for s in (low, high) if s)


def requirements(found: list[Member], lines: Callable[[Member], list[str]]) -> list[str]:
    """The third-party requirements among each member's `lines`, one per name."""
    from packaging.requirements import Requirement

    internal = {canonical(m.project["name"]) for m in found}
    stated: dict[str, list[tuple[str, Requirement]]] = {}
    for m in found:
        for line in lines(m):
            req = Requirement(line)
            if req.marker or req.url:
                problems.append(f"{m.project['name']}: {line!r} has a marker or a URL")
            elif canonical(req.name) not in internal:
                stated.setdefault(canonical(req.name), []).append((m.project["name"], req))
    merged = []
    for key, reqs in sorted(stated.items()):
        extras = sorted({e for _, r in reqs for e in r.extras})
        spec = intersect(key, [(who, str(r.specifier)) for who, r in reqs])
        merged.append(reqs[0][1].name + (f"[{','.join(extras)}]" if extras else "") + spec)
    return merged


def dependencies(found: list[Member]) -> list[str]:
    return requirements(found, lambda m: m.project.get("dependencies", []))


def extras(found: list[Member]) -> dict[str, list[str]]:
    """Each member's extras under their own names, and `all`, every one of them together."""
    from packaging.requirements import Requirement

    def stated(m: Member) -> dict[str, list[str]]:
        declared: dict[str, list[str]] = m.project.get("optional-dependencies", {})
        return declared

    def of(name: str) -> Callable[[Member], list[str]]:
        return lambda m: stated(m).get(name, [])

    names = sorted({name for m in found for name in stated(m)})
    if "all" in names:
        problems.append("a member declares an extra named 'all', which gnx-sdk makes itself")
    made = {n: requirements(found, of(n)) for n in names}
    if made:
        made["all"] = requirements(found, lambda m: [d for ds in stated(m).values() for d in ds])
        required = {canonical(Requirement(d).name) for d in dependencies(found)}
        for line in made["all"]:
            if canonical(Requirement(line).name) in required:
                problems.append(f"{line!r} is in an extra and also required by a member")
    return made


def union(where: str, tables: list[tuple[str, dict[str, str]]]) -> dict[str, str]:
    """The tables' names merged; a name in more than one member's is a problem, each named."""
    merged: dict[str, str] = {}
    owners: dict[str, list[str]] = {}
    for who, table in tables:
        for name, value in table.items():
            merged.setdefault(name, value)
            owners.setdefault(name, []).append(f"{who} ({value})")
    for name, by in owners.items():
        if len(by) > 1:
            problems.append(f"{where}: {name!r} is declared by {', '.join(by)}")
    return dict(sorted(merged.items()))


def alike(key: str, found: list[Member]) -> Any:
    values = {json.dumps(m.project.get(key), sort_keys=True) for m in found}
    if len(values) != 1:
        problems.append(f"members differ in {key}: {', '.join(sorted(values))}")
    return found[0].project.get(key)


def project(found: list[Member]) -> dict[str, Any]:
    named = [(m.project["name"], m) for m in found]
    groups = sorted({g for _, m in named for g in m.project.get("entry-points", {})})
    urls = [set(m.project["urls"].items()) for _, m in named if "urls" in m.project]
    python = [(who, m.project["requires-python"]) for who, m in named]
    return {
        "name": NAME,
        "version": VERSION,
        "description": DESCRIPTION,
        "readme": "README.md",
        "requires-python": intersect("requires-python", python),
        "license": alike("license", found),
        "license-files": ["LICENSE"],
        "authors": alike("authors", found),
        "classifiers": sorted({c for _, m in named for c in m.project.get("classifiers", [])}),
        "dependencies": dependencies(found),
        "optional-dependencies": extras(found),
        "urls": dict(sorted(set.intersection(*urls))) | {"Changelog": CHANGELOG},
        "scripts": union("scripts", [(w, m.project.get("scripts", {})) for w, m in named]),
        "entry-points": {
            group: union(
                f"entry points {group!r}",
                [(w, m.project.get("entry-points", {}).get(group, {})) for w, m in named],
            )
            for group in groups
        },
    }


# --- TOML, written by hand: the workspace has a reader (tomllib) and no writer -------------


def _string(value: str) -> str:
    return json.dumps(value)  # a JSON string is a TOML basic string


def _key(key: str) -> str:
    return key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else _string(key)


def _value(value: Any) -> str:
    if isinstance(value, str):
        return _string(value)
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{_key(k)} = {_value(v)}" for k, v in value.items()) + " }"
    if not value:
        return "[]"
    return "[\n" + "".join(f"    {_value(v)},\n" for v in value) + "]"


def _table(name: str, rows: dict[str, Any]) -> str:
    return f"[{name}]\n" + "".join(f"{_key(k)} = {_value(v)}\n" for k, v in rows.items())


def pyproject(found: list[Member]) -> str:
    meta = project(found)
    urls, scripts, groups = meta.pop("urls"), meta.pop("scripts"), meta.pop("entry-points")
    optional = meta.pop("optional-dependencies")
    tables = [_table("project", meta)]
    if optional:
        tables.append(_table("project.optional-dependencies", optional))
    if urls:
        tables.append(_table("project.urls", urls))
    if scripts:
        tables.append(_table("project.scripts", scripts))
    tables += [_table(f"project.entry-points.{_string(g)}", eps) for g, eps in groups.items()]
    tables += [
        _table("build-system", {"requires": ["hatchling"], "build-backend": "hatchling.build"}),
        _table("tool.hatch.build", {"include": [p for m in found for p in m.include]}),
        _table(
            "tool.hatch.build.targets.wheel",
            {"packages": [f"src/{m.package}" for m in found]},
        ),
        _table("tool.hatch.build.targets.wheel.sources", {"src": ""}),
    ]
    header = (
        "# gnx-sdk: written by sdk.py from the workspace members' pyproject.toml files. Do not\n"
        "# edit it: change a member, or sdk.py for the name, version and description, then\n"
        f"# run `{WRITE}`.\n"
        "# `just sdk-check` fails when this file differs from what sdk.py writes.\n\n"
    )
    return header + "\n".join(tables)


# --- write and check ---------------------------------------------------------------------


def stop_on_problems(heading: str = "gnx-sdk cannot be made from the members as they are") -> None:
    if problems:
        print(f"{heading}:", file=sys.stderr)
        print("".join(f"  {p}\n" for p in problems), end="", file=sys.stderr)
        sys.exit(1)


def sync(write: bool) -> int:
    """Write gnx-sdk's files from the members; without `write`, say which differ."""
    found = members()
    files = {
        "pyproject.toml": pyproject(found).encode(),
        "LICENSE": (REPO / "LICENSE").read_bytes(),
    }
    stop_on_problems()
    src = HERE / "src"
    links = {m.package: os.path.relpath(m.directory / "src" / m.package, src) for m in found}
    if write:
        for name, data in files.items():
            (HERE / name).write_bytes(data)
        src.mkdir(exist_ok=True)
        for name, target in links.items():
            if not os.path.lexists(src / name):
                (src / name).symlink_to(target, target_is_directory=True)
    now = {p.name: os.readlink(p) if p.is_symlink() else "not a link" for p in src.iterdir()}
    wrong = [n for n, data in files.items() if (HERE / n).read_bytes() != data]
    wrong += [f"src/{n}" for n in sorted(links.keys() | now.keys()) if links.get(n) != now.get(n)]
    kept = {*files, *KEPT, "src", "__pycache__", ".DS_Store"}
    wrong += sorted(p.name for p in HERE.iterdir() if p.name not in kept)
    wrong += ["src (a link)"] if src.is_symlink() else []
    if wrong and write:
        print(f"not what sdk.py writes; remove each with `rip`, then write again: {wrong}")
    elif wrong:
        print(f"gnx-sdk is out of date with the members ({', '.join(wrong)}): run `{WRITE}`")
    return 1 if wrong else 0


# --- compare: gnx-sdk's wheel against the members' -----------------------------------------


def payload(wheel: Path) -> tuple[dict[str, str], set[tuple[str, str, str]]]:
    """A wheel's files outside its .dist-info, each with its sha256, and its entry points."""
    files: dict[str, str] = {}
    points: set[tuple[str, str, str]] = set()
    with zipfile.ZipFile(wheel) as z:
        for name in z.namelist():
            top = name.split("/", 1)[0]
            if not top.endswith(".dist-info"):
                files[name] = hashlib.sha256(z.read(name)).hexdigest()
            elif name == f"{top}/entry_points.txt":
                parser = configparser.ConfigParser(delimiters=("=",), interpolation=None)
                parser.optionxform = str  # type: ignore[method-assign,assignment]  # keep case
                parser.read_string(z.read(name).decode())
                points |= {(g, k, v) for g in parser.sections() for k, v in parser[g].items()}
    return files, points


def compare(directory: Path) -> int:
    def one(stem: str) -> Path | None:
        wheels = sorted(directory.glob(f"{stem}-*.whl"))
        if len(wheels) != 1:
            problems.append(f"{directory}: {len(wheels)} wheels named {stem}-*, not one")
        return wheels[0] if len(wheels) == 1 else None

    from packaging.requirements import Requirement

    found = members()
    wheels = [one(canonical(m.project["name"]).replace("-", "_")) for m in found]
    sdk = one(NAME.replace("-", "_"))
    stop_on_problems("the wheels to compare are not there")
    assert sdk is not None
    files: dict[str, str] = {}
    points: set[tuple[str, str, str]] = set()
    for wheel in wheels:
        assert wheel is not None
        theirs, their_points = payload(wheel)
        for name in theirs.keys() & files.keys():
            problems.append(f"{name} is in two members' wheels")
        files |= theirs
        points |= their_points
    ours, our_points = payload(sdk)
    problems.extend(f"only gnx-sdk's wheel has {n}" for n in sorted(ours.keys() - files.keys()))
    problems.extend(f"gnx-sdk's wheel lacks {n}" for n in sorted(files.keys() - ours.keys()))
    problems.extend(
        f"{n} differs from the member's"
        for n in sorted(ours.keys() & files.keys())
        if ours[n] != files[n]
    )
    problems.extend(f"only gnx-sdk declares entry point {p}" for p in sorted(our_points - points))
    problems.extend(f"gnx-sdk lacks entry point {p}" for p in sorted(points - our_points))
    with zipfile.ZipFile(sdk) as z:
        info = f"{NAME.replace('-', '_')}-{VERSION}.dist-info/METADATA"
        stated = email.message_from_bytes(z.read(info))
    meta = project(found)
    wanted = {str(Requirement(d)) for d in meta["dependencies"]} | {
        str(Requirement(f'{d}; extra == "{extra}"'))
        for extra, lines in meta["optional-dependencies"].items()
        for d in lines
    }
    if (
        {str(Requirement(d)) for d in stated.get_all("Requires-Dist", [])} != wanted
        or set(stated.get_all("Provides-Extra", [])) != set(meta["optional-dependencies"])
        or stated["Requires-Python"] != meta["requires-python"]
    ):
        problems.append("gnx-sdk's wheel does not require what the members require")
    stop_on_problems(f"{sdk.name} is not the union of the members' wheels")
    print(
        f"{sdk.name}: {len(ours)} files and {len(our_points)} entry points, the union of "
        f"{len(wheels)} members' wheels; {sdk.stat().st_size:,} bytes"
    )
    return 0


# --- installed: run with the python of a venv that holds gnx-sdk -------------------------


def installed() -> int:
    """Every top-level module gnx-sdk installs comes from gnx-sdk alone, and the registry
    loads every installed extension without a failure."""
    from importlib.metadata import distribution, packages_distributions

    tops = {f.parts[0] for f in distribution(NAME).files or [] if len(f.parts) > 1}
    modules = sorted(t for t in tops if t != ".." and not t.endswith(".dist-info"))
    providers = packages_distributions()
    shared = {
        m: providers.get(m)
        for m in modules
        if [canonical(d) for d in providers.get(m, [])] != [NAME]
    }
    from gnx.extensions import load_extensions
    from gnx.registry import Registry

    failures = load_extensions(Registry()).failures()
    print(f"{NAME} provides {', '.join(modules)}")
    for module, by in shared.items():
        print(f"  {module} comes from {by}, not {NAME} alone")
    for failure in failures:
        print(f"  the registry: {failure}")
    return 1 if shared or failures or not modules else 0


def main(argv: list[str]) -> int:
    match argv:
        case ["write" | "check" as command]:
            return sync(command == "write")
        case ["compare", directory]:
            return compare(Path(directory))
        case ["installed"]:
            return installed()
    sys.exit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
