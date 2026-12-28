"""Configuration: one convention for every tool, and one file shape they share.

A tool that reads config (matrix's own CLI, or a client such as ``acme``) names itself;
matrix finds its config files and merges them, later tiers winning, before validating
anything:

====  ==============================  ==================================================
tier  file                            what it is for
====  ==============================  ==================================================
1     ``~/.matrix/config.yaml``       your runtimes, models and agents, for every tool
2     ``~/.<tool>/config.yaml``       your defaults for this tool
3     ``./matrix.yaml``               the project's shared runtimes and agents
4     ``./<tool>.yaml``               the project's settings for this tool
5     ``$MATRIX_CONFIG``              an explicit shared file (must exist)
6     ``$<TOOL>_CONFIG``              an explicit tool file (must exist)
====  ==============================  ==================================================

Any file may hold a ``matrix:`` section (runtimes, agents, components, store, limits, ...)
and one section per tool (``acme:``). Schema defaults sit below tier 1; a file the command
line names (``matrix run CONFIG``) and its flags sit above tier 6. Absent files read as
empty. ``Config.sources`` lists every file consulted, so ``matrix config --sources`` shows
which one set a value, and every problem names the file that set the value it is about.

Two merge rules differ from "later wins", both declared on the field by a marker
(:class:`~gnx.config.Accumulate`, :class:`~gnx.config.BesideFile`):
``matrix.definitions`` directories **accumulate** across tiers (your agents plus the
project's), and each relative directory resolves against the file that declared it. Other
lists replace; mappings merge key by key.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from gnx.errors import ConfigError
from gnx.files import default_loader
from pydantic import BaseModel

from matrix.domain.config import Config, MatrixConfig

if TYPE_CHECKING:
    from collections.abc import Sequence

    from gnx.config import Loader
    from gnx.files import Location

M = TypeVar("M", bound=BaseModel)


class _Empty(BaseModel):
    """The client section of a config that only matrix reads."""


def _config_env_var(tool: str) -> str:
    """The variable naming an explicit config file: ``acme`` → ``ACME_CONFIG``."""
    return tool.upper().replace("-", "_").replace(".", "_") + "_CONFIG"


def discover_sources(tool: str, project_root: Path | None = None) -> list[Path]:
    """The config files for ``tool``, lowest priority first (see the module docstring)."""
    root = project_root or Path.cwd()
    home = Path.home()
    paths = [
        home / ".matrix" / "config.yaml",
        home / f".{tool}" / "config.yaml",
        root / "matrix.yaml",
        root / f"{tool}.yaml",
    ]
    for variable in dict.fromkeys(("MATRIX_CONFIG", _config_env_var(tool))):
        explicit = os.environ.get(variable)
        if explicit:
            path = Path(explicit).expanduser()
            if not path.exists():
                raise ConfigError(
                    f"${variable} points at {path}, which does not exist",
                    fix=f"create the file or unset {variable}",
                    path=variable,
                    value=str(path),
                )
            paths.append(path)
    return list(dict.fromkeys(paths))  # a tool named "matrix" must not read files twice


def load_config(  # noqa: UP047
    client_type: type[M] | None = None,
    client_key: str = "matrix",
    sources: Sequence[Location] | None = None,
    *,
    loader: Loader | None = None,
) -> Config[Any]:
    """Load, merge and validate the config for ``client_key``.

    Returns ``Config[client_type]``: the shared ``matrix`` section plus the tool's section.
    ``sources`` replaces the discovered tiers (paths, package files or streams, lowest
    priority first); ``loader`` replaces the file source. Raises ConfigError listing every
    problem in both sections, each with its key path and the file that set it.
    """
    locations: Sequence[Location] = discover_sources(client_key) if sources is None else sources
    sections: dict[str, type[BaseModel]] = {"matrix": MatrixConfig}
    if client_key != "matrix":
        sections[client_key] = client_type or _Empty
    merged = (loader or default_loader()).merge(
        sections,
        locations,
        fix="fix each problem listed; `matrix config --sources` shows which file set a value",
    )
    matrix = merged.sections["matrix"]
    assert isinstance(matrix, MatrixConfig)
    client = merged.sections.get(client_key) if client_key != "matrix" else _Empty()
    return Config[Any](matrix=matrix, client=client, sources=merged.sources, origins=merged.origins)
