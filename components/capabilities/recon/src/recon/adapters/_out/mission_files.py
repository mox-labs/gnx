"""Missions as YAML files under the project root.

::

    <project root>/.recon/<name>/
      config.yaml
      captures/captures.jsonl, captures/raw/    the external capture log (`recon capture`)
      archive/<archive id>/                     one per survey
      changes.key                               the key change detection hashes with, mode
                                                0600, made by the first survey that needs it

The project root is the one the caller names, or else the nearest ancestor of the working
directory holding ``.git`` (a directory, or a worktree's file); outside a repository it is
the working directory. A config path of ``-`` is standard input. The built-in templates
are the YAML files of the ``recon.configs`` package.
"""

from __future__ import annotations

import importlib.resources
import os
import secrets
import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import yaml
from gnx.problems import Problem

from recon.adapters._out.capture_files import FilesystemCaptureLog
from recon.adapters._out.mission_layout import STATE, mission_dir
from recon.adapters._out.private_files import make_dirs, open_file, write_file
from recon.core.domain.capture import CAPTURE_LOG_NAME
from recon.core.domain.errors import ConfigError, NotFoundError, ReconError
from recon.core.domain.missions import ConfigFile, Exposed, Template

if TYPE_CHECKING:
    from recon.core.domain.clock import Clock

#: The mission's change-detection key (``MissionStore.change_key``), mode 0600, and its size.
CHANGE_KEY = "changes.key"
CHANGE_KEY_BYTES = 32


def find_project(start: Path) -> tuple[Path, str]:
    """The project root for ``start``, and how it was found: ``repository`` (the nearest
    ancestor holding ``.git``) or ``working_directory`` (``start`` itself, outside one)."""
    for directory in (start, *start.parents):
        if (directory / ".git").exists():
            return directory, "repository"
    return start, "working_directory"


#: The config path that means standard input.
STDIN = "-"


class MissionFiles:
    """The missions of ``project``, each in its directory under ``project/.recon``."""

    def __init__(self, project: Path, clock: Clock) -> None:
        self._project = project
        self._root = project / STATE
        self._clock = clock

    @property
    def project(self) -> Path:
        return self._project

    @property
    def root(self) -> Path:
        """The ``.recon`` directory every mission's files are under: for the composition
        root, which builds the other file adapters over it."""
        return self._root

    def _config_path(self, name: str) -> Path:
        return mission_dir(self._root, name) / "config.yaml"

    def where(self, name: str) -> str:
        return str(self._config_path(name))

    def config_text(self, name: str) -> bytes | None:
        try:
            return self._config_path(name).read_bytes()
        except FileNotFoundError:
            return None

    def config(self, name: str) -> ConfigFile:
        return self._parsed(self._config_path(name))

    def read_config(self, path: Path) -> ConfigFile:
        return self._parsed(path)

    def _parsed(self, path: Path) -> ConfigFile:
        try:
            text = sys.stdin.buffer.read() if str(path) == STDIN else path.read_bytes()
        except FileNotFoundError as exc:
            raise NotFoundError(f"no config at {path}") from exc
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            problem = Problem(
                path="",
                message=" ".join(str(exc).split()),
                kind="yaml_syntax",
                fix="correct the YAML syntax",
            )
            raise ConfigError(
                f"{path}: not valid YAML",
                [problem],
                fix=f"correct the YAML in {path}",
                complete=False,
            ) from exc
        return ConfigFile(origin=str(path), text=text, data=data)

    def write_config(self, name: str, text: bytes) -> None:
        path = self._config_path(name)
        make_dirs(path.parent)
        write_file(path, text)

    def missions(self) -> list[str]:
        if not self._root.is_dir():
            return []
        return sorted(
            d.name for d in self._root.iterdir() if d.is_dir() and (d / "config.yaml").exists()
        )

    def capture_log(self, name: str) -> FilesystemCaptureLog:
        return FilesystemCaptureLog(mission_dir(self._root, name) / "captures", self._clock)

    def capture_count(self, name: str) -> int:
        try:
            with open(mission_dir(self._root, name) / "captures" / CAPTURE_LOG_NAME, "rb") as f:
                return sum(1 for line in f if line.strip())
        except OSError:
            return 0

    def exposed(self, name: str) -> Exposed | None:
        top = mission_dir(self._root, name)
        found = _first_reachable(top)
        return None if found is None else Exposed(str(found), f"chmod -R go-rwx '{top}'")

    def change_key(self, name: str) -> bytes:
        path = mission_dir(self._root, name) / CHANGE_KEY
        try:
            return _whole_key(path, path.read_bytes())
        except FileNotFoundError:
            pass
        make_dirs(path.parent)
        # Made whole under another name and linked into place, which fails when another
        # process linked its key first: the key is one, and never read half written.
        made = path.with_name(f".{CHANGE_KEY}.{os.getpid()}")
        descriptor = open_file(made, os.O_WRONLY | os.O_TRUNC)
        try:
            os.write(descriptor, secrets.token_bytes(CHANGE_KEY_BYTES))
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        try:
            os.link(made, path)
        except FileExistsError:
            pass
        finally:
            made.unlink(missing_ok=True)
        return _whole_key(path, path.read_bytes())

    def is_directory(self, path: Path) -> bool:
        return path.is_dir()

    def templates(self) -> list[Template]:
        files = importlib.resources.files("recon.configs")
        found = []
        for file in files.iterdir():
            if file.name.endswith(".yaml"):
                text = file.read_text(encoding="utf-8")
                found.append(Template(file.name.removesuffix(".yaml"), _description(text), text))
        return sorted(found, key=lambda t: t.name)


def _whole_key(path: Path, held: bytes) -> bytes:
    """``held``, the key ``path`` holds, when it is a whole key; else refused, the file left as
    it is: an empty key would unkey every hash, a short one weaken it, and a key made again
    behind the owner's back would hide that the file was changed (Vector, round-4 review S4)."""
    if len(held) == CHANGE_KEY_BYTES:
        return held
    raise ReconError(
        f"{path} holds {len(held)} bytes, and a mission's change key is {CHANGE_KEY_BYTES}: it "
        "was cut short, emptied or replaced, so recon does not hash with it",
        kind="config",
        fix=f"put back the key it held, if you kept a copy; or remove {path}, and the next survey "
        "makes a new one and computes every told index again from the archives kept (no change "
        "is told twice)",
        details={"path": str(path), "got": len(held), "allowed": [CHANGE_KEY_BYTES]},
    )


def _first_reachable(top: Path) -> Path | None:
    """The first path at or under ``top``, in sorted order, another user can reach."""
    if _reachable(top):
        return top
    for directory, subdirectories, files in os.walk(top):
        subdirectories.sort()
        here = Path(directory)
        for entry in subdirectories + sorted(files):
            if _reachable(here / entry):
                return here / entry
    return None


def _reachable(path: Path) -> bool:
    """Whether a user other than the owner has any permission on ``path``; a link is not
    followed (its own bits mean nothing)."""
    try:
        mode = path.lstat().st_mode
    except OSError:
        return False
    return not stat.S_ISLNK(mode) and bool(mode & (stat.S_IRWXG | stat.S_IRWXO))


def _description(text: str) -> str:
    """A template's first comment line."""
    for line in text.splitlines():
        if line.startswith("#") and not line.startswith("##"):
            return line.lstrip("# ").strip()
    return ""
