"""What an author writes, read through gnx's loader: an experiment, its probe files, and
the genres, installed or a lab's own.

gnx reads a document (YAML, or markdown with its frontmatter as keys and its text under
``body``) and validates it against the type ix names, reporting every problem with its key
path and file. This module says where to look, by convention, and turns gnx's problems and
errors into ix's:

* **The experiment** is a YAML file, the ``experiment.yaml`` inside a directory, or standard
  input (``-``).
* **Its probes**, when it writes none inline, are the files of the ``probes`` folder beside
  it: one probe a file (:class:`~ix.domain.experiment.ProbeFile`).
* **Genres** are YAML files, one a file. A package registers the file of each of its own at
  ``ix.genre`` (:data:`ix.extension.GENRE`), under the genre's type URL, as ix registers its
  own; a lab's own are the ``genres/`` folder beside its experiments. Each file is read alone,
  so one that cannot be read hides no other.

Files are data: gnx reads them with ``yaml.safe_load``, which runs no code.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from gnx.errors import ConfigError
from gnx.files import load, load_each
from pydantic import BaseModel, ConfigDict

from ix.adapters._out.gnx_errors import problems_of
from ix.domain.errors import NotFoundError
from ix.domain.experiment import PROBE_SUFFIXES, PROBES_FOLDER, Experiment, ProbeFile
from ix.domain.problem import problem
from ix.domain.schema import DeclarationFile

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from importlib.resources.abc import Traversable

    from gnx.problems import Problem

#: The folder beside a lab's experiments that holds its own genres.
GENRES_FOLDER = "genres"

EXPERIMENT_FILE = "experiment.yaml"

#: The path that means standard input, and how an experiment read from it is named.
STDIN = "-"
STDIN_SOURCE = "<stdin>"

# --- the experiment and its probes ---------------------------------------------------------


@dataclass(frozen=True)
class ExperimentRead:
    """An experiment file as read: where it is, and the experiment or why there is none."""

    #: The file's path as messages show it, or ``<stdin>``.
    source: str
    #: The directory the experiment's relative paths resolve against.
    base: str
    experiment: Experiment | None = None
    problems: tuple[Problem, ...] = ()


def experiment_location(path: str) -> Path:
    """The file an experiment path names: the path itself, or the ``experiment.yaml`` in the
    directory it names."""
    file = Path(path)
    return file / EXPERIMENT_FILE if file.is_dir() else file


def read_experiment(path: str) -> ExperimentRead:
    """Read the experiment at ``path``: a file, the ``experiment.yaml`` in a directory, or
    standard input for ``-`` (whose relative paths then resolve against the current
    directory). Raises :class:`NotFoundError` when there is no file."""
    location: Any
    if path == STDIN:
        source, base, location = STDIN_SOURCE, str(Path.cwd()), sys.stdin
    else:
        file = experiment_location(path)
        if not file.is_file():
            raise NotFoundError(
                f"no experiment file at {file}",
                fix="pass the path of an experiment file, or of a directory that holds "
                f"{EXPERIMENT_FILE}",
                details={"path": str(file)},
            )
        source, base, location = str(file), str(file.parent), file
    try:
        experiment = load(Experiment, location)
    except ConfigError as error:
        return ExperimentRead(source=source, base=base, problems=problems_of(error))
    return ExperimentRead(source=source, base=base, experiment=experiment)


@dataclass(frozen=True)
class ProbesRead:
    """The probes folder beside an experiment as read."""

    location: str
    #: None when there is no folder, or when a file in it could not be read.
    probes: tuple[ProbeFile, ...] | None = None
    problems: tuple[Problem, ...] = ()


def read_probes(base: str) -> ProbesRead:
    """The probe files in the ``probes`` folder of the directory ``base``, in name order;
    every problem with any of them, each naming its file."""
    folder = Path(base) / PROBES_FOLDER
    if not folder.is_dir():
        return ProbesRead(location=str(folder))
    try:
        found = load_each(ProbeFile, folder, key="id", name_from_file=True, suffixes=PROBE_SUFFIXES)
    except ConfigError as error:
        problems = problems_of(error)
        # A folder written when a type was a `kind` says so in each of its files: say it once.
        renamed = [one for one in problems if one.path == "kind"]
        if len(renamed) > 1:
            said = f"{renamed[0].message}; so do {len(renamed) - 1} more files here"
            first = renamed[0].model_copy(update={"message": said})
            problems = (first, *(one for one in problems if one.path != "kind"))
        return ProbesRead(location=str(folder), problems=problems)
    return ProbesRead(location=str(folder), probes=found)


# --- genres ------------------------------------------------------------------------------


class _Declaration(BaseModel):
    """Any mapping: a genre's meaning is the domain's to judge, and one that extends another is
    judged only once merged onto its parent."""

    model_config = ConfigDict(extra="allow")


def _refused(origin: str, path: str, message: str, fix: str) -> DeclarationFile:
    wrong = problem(path, kind="genre_invalid", message=message, fix=fix, source=origin)
    return DeclarationFile(origin=origin, problems=(wrong,))


def _declaration(file: Path | Traversable, registered: str = "") -> DeclarationFile:
    """One genre file; ``registered`` is the type URL an installed package registered it under,
    which is the name it must declare."""
    origin = str(file)
    try:
        data = load(_Declaration, file).model_dump()
    except ConfigError as error:
        return DeclarationFile(origin=origin, problems=problems_of(error))
    if registered and data.get("name") != registered:
        return _refused(
            origin,
            "name",
            f"the genre is registered as {registered} and its file names it {data.get('name')!r}",
            f"name: {registered}",
        )
    return DeclarationFile(origin=origin, data=data, owned=bool(registered))


def _registered(name: str, given: Callable[[], Path | Traversable]) -> DeclarationFile:
    """The file an installed package registered as ``name``. Giving it runs the package's own
    code, so what that raises, and a file that is not there, refuse that genre alone."""
    try:
        return _declaration(given(), name)
    except Exception as error:
        return _refused(
            name,
            "",
            f"the package that registered {name} gives no file: {type(error).__name__}: {error}",
            "fix or uninstall that package",
        )


def read_genres(
    registered: Mapping[str, Callable[[], Path | Traversable]], lab: str | None = None
) -> tuple[DeclarationFile, ...]:
    """Each genre file an installed package ``registered``, by its type URL, then those in
    ``<lab>/genres``."""
    found = [_registered(name, given) for name, given in sorted(registered.items())]
    if lab is not None:
        found += [_declaration(file) for file in sorted((Path(lab) / GENRES_FOLDER).glob("*.yaml"))]
    return tuple(found)
