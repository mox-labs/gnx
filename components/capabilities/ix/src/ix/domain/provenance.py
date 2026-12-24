"""What a verdict rests on beyond the experiment's own document.

The experiment's digest covers the file, which names a subject's skills, plugins, fixtures
and agent definition, a sensor's graders or rubric, and the script a probe's command runs, by
**path**. What is at those paths
is what was tested, so its digest is frozen at registration and recorded with each run
(:class:`Content`): a skill edited after registration is a deviation, as an edited probe
file is. An option holds files when its field says so (:class:`~ix.domain.config.Files`), at any
depth; :func:`named_files` lists them, and the composition root reads and digests them.

A ``command`` (a program and its arguments) names files too, though not every item is one:
``[python3, server.py, --port, "80"]`` runs the file ``server.py`` with the program
``python3`` from PATH. Each item is relative to the directory the option is
:class:`~ix.domain.config.Within` (a process's ``cwd``), and is digested when it names a file there:
the program, when it is the experiment's (``./proxy``), and each file an argument names. A program
found on PATH and an argument that names no file are not the experiment's. So it is with a file
that is relative to such a directory (``task.py@name``): the option may name something else.

**The digest of a file** is the sha256 of its bytes. **The digest of a folder** is the
sha256 of the sorted lines ``<path relative to the folder>\\0<digest of the file>\\n``,
one for each file under it, links followed. Its contents and their relative paths count;
modification times, permissions and empty folders do not, and neither do ``.git``,
``__pycache__`` and ``.DS_Store``, which change without what the folder says changing.
Nothing at the path digests as empty.

Where a run ran from is :class:`Provenance`: the commit and whether the work tree differed
from it, and the versions of what ran it. It is recorded, never compared: a new commit is
not a new experiment.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ix.domain.config import PROBE_PREFIX, Files, Within, inside, marked, together, walk
from ix.domain.placeholders import placeholders
from ix.domain.schema import Stored

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from pydantic import BaseModel

    from ix.domain.design import Entry

#: Names left out of a folder's digest.
UNDIGESTED = frozenset({".git", "__pycache__", ".DS_Store"})


@dataclass(frozen=True)
class Named:
    """A file or folder an option names: where the option is written (``subjects.agent``),
    the option (``skills``, ``services.api.command``), the path as written (each
    ``{placeholder}`` filled for a cell), and what one of the option's items is called
    (``skill``). An ``argument``, such as an item of a ``command``, is digested only when it names
    a file, and never expanded."""

    entry: str
    option: str
    path: str
    noun: str
    argument: bool = False


class Content(Stored):
    """What one file or folder an option names held: where the option is written, the
    option, the path (relative to the experiment as written; a ``*`` expanded to what it
    matched), what a reader calls it (``skill review``) and its digest, empty when nothing
    is there. Never the content itself."""

    entry: str
    option: str
    path: str
    label: str = ""
    digest: str = ""

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.entry, self.option, self.path)

    @property
    def field(self) -> str:
        """Where it is, as a deviation names it: ``subjects.agent.skills[skills/review]``."""
        return f"{self.entry}.{self.option}[{self.path}]"


def label(noun: str, path: str) -> str:
    """``skill review``: the noun, and the last segment of the path."""
    return f"{noun} {path.rstrip('/').rsplit('/', 1)[-1]}"


def _noun(name: str, many: bool) -> str:
    """What one item of an option is called: ``skills`` gives ``skill``, ``rubric_file``
    gives ``rubric file``."""
    words = name.replace("_", " ")
    return words[:-1] if many and words.endswith("s") else words


def _joined(directory: Any, item: str) -> str:
    """``item`` relative to ``directory``, itself relative to the experiment; an absolute
    item, or one in the experiment's own directory, as written."""
    if item.startswith("/") or not isinstance(directory, str) or directory in ("", "."):
        return item
    return f"{directory.rstrip('/')}/{item.removeprefix('./')}"


def paths(value: Any, by: Callable[[str], str], upto: str = "") -> Any:
    """``value`` with ``by`` applied to every path it names: itself, up to ``upto``, or, of a
    list, each item that is one or is a mapping with a ``path`` (a plugin written ``{type: local,
    path}``)."""
    if isinstance(value, str) and value:
        named, end, rest = value.partition(upto) if upto else (value, "", "")
        return f"{by(named)}{end}{rest}"
    if isinstance(value, Mapping) and isinstance(value.get("path"), str):
        return {**value, "path": paths(value["path"], by)}
    if isinstance(value, list | tuple):
        return [paths(item, by, upto) for item in value]
    return value


def _items(value: Any, upto: str) -> list[str]:
    """Every path ``value`` names."""
    found: list[str] = []

    def note(path: str) -> str:
        found.append(path)
        return path

    paths(value, note, upto)
    return found


def placed(model: type[BaseModel], options: Mapping[str, Any], base: str) -> dict[str, Any]:
    """``options`` with every path :class:`~ix.domain.config.Files` marks, and each directory
    another option is :class:`~ix.domain.config.Within`, resolved against the directory ``base``;
    an absolute one stands, and so does one that is relative to such a directory."""

    def based(path: str) -> str:
        return path if path.startswith("/") else f"{base.rstrip('/')}/{path}"

    fields, found = model.model_fields, dict(options)
    directories = {within.directory for f in fields.values() if (within := marked(f, Within))}
    for name in found.keys() & fields.keys():
        field, files = fields[name], marked(fields[name], Files)
        if name in directories or (files is not None and marked(field, Within) is None):
            found[name] = paths(found[name], based, files.upto if files is not None else "")
        elif models := inside(field, found[name]):
            each = {key: placed(of, one, base) for key, (of, one) in models.items()}
            found[name] = together(field, each)
    return found


def _named(
    entry: Entry, options: Mapping[str, Any], probes: list[Mapping[str, Any]]
) -> list[Named]:
    found: list[Named] = []
    for option in walk(entry.of.config, options):
        files, within = marked(option.field, Files), marked(option.field, Within)
        many = isinstance(option.value, list | tuple)
        if files is None and (within is None or not many):
            continue
        noun = _noun(option.name, many) if files is not None else ""
        beside, name = [option.beside], within.directory if within is not None else ""
        if name.startswith(PROBE_PREFIX):
            beside, name = probes, name.removeprefix(PROBE_PREFIX)
        items = _items(option.value, files.upto if files is not None else "")
        found += [
            Named(entry.key, option.path, _joined(directory, item),
                  noun or ("file" if at else "program"), within is not None)
            for directory in dict.fromkeys(held.get(name) for held in beside)
            for at, item in enumerate(items)
            if not placeholders(item)
        ]  # fmt: skip
    return found


def named_files(entries: Sequence[Entry]) -> tuple[Named, ...]:
    """Every file or folder the ``entries`` of an experiment name in an option whose field
    marks it :class:`~ix.domain.config.Files`, or a command :class:`~ix.domain.config.Within`
    a directory (a compose file is one; a check's script is a command's program), each once, in
    the order written, as every trial has it: a factor that picks a skill names each skill it
    can pick."""
    read = [(entry, one.read.options) for entry in entries for one in entry.configured
            if one.read.config is not None]  # fmt: skip
    probes = [options for entry, options in read if entry.of.port == "probe"]
    return tuple(dict.fromkeys(n for entry, held in read for n in _named(entry, held, probes)))


class RuntimeOrigin(Stored):
    """A runtime installed at one of matrix's two runtime points: its type URL, the
    distribution that registered it with that distribution's version, and each distribution
    it drives (``claude-agent-sdk`` for ``claude-sdk``) with its installed version, ``not
    installed`` for one that is not."""

    type_url: str
    distribution: str = ""
    version: str = ""
    drives: dict[str, str] = {}


class Provenance(Stored):
    """Where a run ran from. Recorded with the run and shown in its report; never compared
    with a registration."""

    #: The commit checked out in the git work tree the experiment sits in.
    commit: str = ""
    #: True when a tracked file differs from that commit (as ``git describe --dirty`` says);
    #: an untracked file does not count.
    dirty: bool = False
    #: Why there is no commit: ``not a repository``, ``no commit yet``, ``git is not
    #: installed``, or what git said.
    no_commit: str = ""
    #: The installed versions of ix, matrix and each distribution an installed runtime drives,
    #: by distribution; ``not installed`` for one that is not.
    versions: dict[str, str] = {}
    #: Every runtime installed at matrix's agent-runtime and model-runtime points.
    runtimes: tuple[RuntimeOrigin, ...] = ()
    #: Each setting the run read (``ix.runs``, ``matrix.observers``, ``matrix.model_runtimes``) and
    #: the rung that set it: the config file (several, comma-separated, when tiers merged a
    #: mapping), ``default`` when no tier set it, or ``given in code`` when the caller passed
    #: the settings. Never the value.
    settings: dict[str, str] = {}

    def checkout(self) -> str:
        """The commit in words: ``commit 1a2b3c4d5e6f (dirty)``, or why there is none."""
        if not self.commit:
            return self.no_commit or "unknown"
        return f"commit {self.commit[:12]}" + (" (dirty)" if self.dirty else "")
