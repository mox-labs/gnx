"""The file source: YAML and markdown files, folders of them, and text streams; and loading
through it.

A location is a path (``str`` or ``os.PathLike``), a folder or file inside an installed
package (an ``importlib.resources`` ``Traversable``), or an open text stream such as
``sys.stdin``, which is read as YAML. A markdown file (``.md``, ``.markdown``) is its
frontmatter, the YAML mapping between a first line ``---`` and the next ``---`` line, with
the text after it under ``body``, exactly as written; a markdown file with no frontmatter is
all body.

:func:`load` reads one document as the type its caller names, :func:`load_each` every one in a
folder; :mod:`gnx.config` says how each is validated.

Files are data: YAML is read by its safe loader, which builds no objects and runs no code, and
a key a mapping holds twice is refused.
"""

from __future__ import annotations

import os
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, TypeVar

import yaml
from pydantic import BaseModel

from gnx.config import BODY, DOCUMENT_SUFFIXES, Document, Loader
from gnx.errors import ConfigError
from gnx.problems import problem

if TYPE_CHECKING:
    from collections.abc import Collection

M = TypeVar("M", bound=BaseModel)

#: What the file source reads: a path, a folder or file in an installed package, or an open
#: text stream (``sys.stdin``), which is read as YAML.
Location = str | os.PathLike[str] | Traversable | IO[str]

_MARKDOWN = (".md", ".markdown")


class _SafeLoader(yaml.SafeLoader):
    """Safe YAML that holds a mapping's keys to be written once, as YAML asks and PyYAML does
    not: it keeps the last. Held as the text is read, before a merge key (``<<``) adds any."""

    def compose_mapping_node(self, anchor: Any) -> yaml.MappingNode:
        node = super().compose_mapping_node(anchor)
        written: set[tuple[str, str]] = set()
        for key, _ in node.value:
            if isinstance(key, yaml.ScalarNode):
                if (key.tag, key.value) in written:
                    raise yaml.MarkedYAMLError(
                        problem=f"a mapping has the key {key.value!r} twice",
                        problem_mark=key.start_mark,
                    )
                written.add((key.tag, key.value))
        return node


def _flat(error: Exception) -> str:
    return " ".join(str(error).split())


def _mapping(text: str, source: str, *, what: str) -> tuple[dict[str, Any] | None, Any]:
    """``text`` parsed as a YAML mapping, or None and the problem that says why not."""
    try:
        data = yaml.load(text, _SafeLoader)  # noqa: S506 - a SafeLoader
    except yaml.YAMLError as e:
        return None, problem(
            "",
            "yaml_syntax",
            f"{what} is not valid YAML: {_flat(e)}",
            fix="correct the YAML at the line and column the message gives",
            source=source,
        )
    if data is None:
        return {}, None
    if not isinstance(data, dict):
        return None, problem(
            "",
            "wrong_shape",
            f"{what} must be a mapping of keys to values, not a {type(data).__name__}",
            fix="write `key: value` lines at the top level",
            source=source,
        )
    return data, None


def parse(text: str, source: str, *, markdown: bool) -> tuple[dict[str, Any] | None, Any]:
    """A document's text as its data, or None and the problem that says why it has none."""
    if not markdown:
        return _mapping(text, source, what="the file")
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        return {BODY: text}, None
    for index, line in enumerate(lines[1:], start=1):
        if line.rstrip("\r\n") == "---":
            head = "".join(lines[1:index])
            data, found = _mapping(head, source, what="the frontmatter")
            if data is None:
                return None, found
            if BODY in data:
                return None, problem(
                    BODY,
                    "name_taken",
                    f"the frontmatter has the key {BODY!r}, which the text after it is",
                    fix=f"write it as the text after the frontmatter, and remove {BODY!r}",
                    source=source,
                )
            return {**data, BODY: "".join(lines[index + 1 :])}, None
    return None, problem(
        "",
        "yaml_syntax",
        "the frontmatter opens with '---' but never closes",
        fix="end the frontmatter with a line holding only ---",
        source=source,
    )


class FileSource:
    """Reads documents from files, package folders and streams."""

    def document(self, location: Any) -> Document | None:
        if hasattr(location, "read") and not isinstance(location, Traversable):
            return self._stream(location)
        entry = _entry(location)
        if entry.is_dir():
            return Document(
                source=str(entry),
                stem=_stem(entry.name),
                data=None,
                problem=problem(
                    "",
                    "wrong_shape",
                    f"{entry} is a folder; a file was expected",
                    fix="name one file inside it",
                    source=str(entry),
                ),
            )
        if not entry.is_file():
            return None
        return self._file(entry)

    def documents(self, location: Any, suffixes: Collection[str]) -> tuple[Document, ...] | None:
        if hasattr(location, "read") and not isinstance(location, Traversable):
            return (self._stream(location),)
        entry = _entry(location)
        if entry.is_file():
            return (self._file(entry),)
        if not entry.is_dir():
            return None
        wanted = {suffix.lower() for suffix in suffixes}
        files = sorted(
            (
                item
                for item in entry.iterdir()
                if item.is_file() and os.path.splitext(item.name)[1].lower() in wanted
            ),
            key=lambda item: item.name,
        )
        return tuple(self._file(item) for item in files)

    def beside(self, document: Document, path: str) -> str:
        expanded = Path(path).expanduser()
        if expanded.is_absolute():
            return str(expanded)
        if document.folder is None:
            return path
        return str((Path(document.folder) / path).resolve())

    def _file(self, entry: Traversable) -> Document:
        source = str(entry)
        try:
            text = entry.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            raise ConfigError(
                f"{source} cannot be read: {type(e).__name__}: {e}",
                fix="check the file's permissions and that it is UTF-8 text",
                path=source,
            ) from e
        markdown = os.path.splitext(entry.name)[1].lower() in _MARKDOWN
        data, found = parse(text, source, markdown=markdown)
        folder = str(Path(source).resolve().parent) if isinstance(entry, Path) else None
        return Document(
            source=source, stem=_stem(entry.name), data=data, problem=found, folder=folder
        )

    def _stream(self, stream: Any) -> Document:
        name = str(getattr(stream, "name", "") or "<stream>")
        source = name if name.startswith("<") else f"<{name}>"
        data, found = parse(stream.read(), source, markdown=False)
        return Document(source=source, stem="", data=data, problem=found)


def _entry(location: Any) -> Traversable:
    if isinstance(location, Traversable):
        return location
    if isinstance(location, str | os.PathLike):
        return Path(location).expanduser()
    raise ConfigError(
        f"{location!r} is not a location the file source reads",
        fix="pass a path, a package folder (importlib.resources.files(...)), or a text stream",
    )


def _stem(name: str) -> str:
    return os.path.splitext(name)[0]


def default_loader() -> Loader:
    """A :class:`~gnx.config.Loader` over files, package folders and streams."""
    return Loader(FileSource())


def load(model: type[M], location: Location) -> M:  # noqa: UP047
    """The one document at ``location`` (a YAML file, a markdown file, or a stream of YAML)
    as a ``model``.

    A markdown file is its frontmatter, with the text after it under the key ``body``; a
    field takes it by name or alias. Raises NotFoundError when nothing is there, and
    ConfigError listing every problem (``error.problems``: key path, kind, fix, file).
    """
    return default_loader().one(model, location)


def load_each(  # noqa: UP047
    model: type[M],
    *locations: Location,
    key: str | None = "name",
    name_from_file: bool = False,
    suffixes: Collection[str] = DOCUMENT_SUFFIXES,
) -> tuple[M, ...]:
    """Every document in the folders ``locations`` (a file is a folder of one) as a
    ``model``, in location order and then file-name order.

    ``key`` is the field two documents may not share (None: none); ``name_from_file`` fills
    it from the file's stem where a document leaves it out; ``suffixes`` are the files read.
    Raises NotFoundError for a location with nothing there, and ConfigError listing every
    problem in every document.
    """
    return default_loader().each(
        model, *locations, key=key, name_from_file=name_from_file, suffixes=suffixes
    )
