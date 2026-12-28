"""Conformance suites: what every implementation of one of gnx's ports must do, as tests a
package runs against its own implementation.

Mix a suite into a test class and say how to build what it checks::

    from gnx.testing import DocumentSourceConformance

    class TestMySource(DocumentSourceConformance):
        def source(self):
            return MySource(...)

pytest collects the suite's tests in that class; each failure is an ``AssertionError`` saying
what was promised. A protocol check proves names alone; these check behaviour: what the port
promises when it is called.
"""

from __future__ import annotations

from typing import Any, ClassVar

from gnx.config import Document, DocumentSource
from gnx.problems import Problem

__all__ = ["DocumentSourceConformance"]


def _expect(holds: bool, promise: str) -> None:
    if not holds:
        raise AssertionError(promise)


class DocumentSourceConformance:
    """What every document source does. Define :meth:`source`, :meth:`present` (a location
    holding at least one readable document) and :meth:`absent` (one with nothing there)."""

    #: The suffixes asked for when a location is read as a folder.
    suffixes: ClassVar[tuple[str, ...]] = (".yaml", ".md")

    def source(self) -> DocumentSource:
        raise NotImplementedError("define source() to return the document source to check")

    def present(self) -> Any:
        raise NotImplementedError("define present() to return a location holding a document")

    def absent(self) -> Any:
        raise NotImplementedError("define absent() to return a location with nothing there")

    def test_it_keeps_the_document_source_port(self) -> None:
        _expect(isinstance(self.source(), DocumentSource), "it has document, documents, beside")

    def test_nothing_there_is_none(self) -> None:
        source, absent = self.source(), self.absent()
        _expect(source.document(absent) is None, "document of nothing is None")
        _expect(source.documents(absent, self.suffixes) is None, "documents of nothing is None")

    def test_a_document_is_plain_data_and_where_it_came_from(self) -> None:
        found = self.source().document(self.present())
        _expect(isinstance(found, Document), "a location with a document gives a Document")
        assert isinstance(found, Document)
        _expect(isinstance(found.source, str) and bool(found.source), "it says where it is from")
        _expect(isinstance(found.stem, str), "its stem is a string")
        _expect(
            isinstance(found.data, dict) and found.problem is None,
            "a readable document is its mapping, with no problem",
        )

    def test_the_documents_at_a_location_are_each_a_document(self) -> None:
        found = self.source().documents(self.present(), self.suffixes)
        _expect(isinstance(found, tuple) and bool(found), "a location gives its documents")
        assert found is not None
        _expect(all(isinstance(d, Document) for d in found), "each is a Document")
        _expect(
            all((d.data is None) == isinstance(d.problem, Problem) for d in found),
            "each is its data, or None with the problem that kept it from being read",
        )

    def test_a_path_beside_a_document_is_a_string(self) -> None:
        source = self.source()
        found = source.document(self.present())
        assert found is not None
        _expect(isinstance(source.beside(found, "other.yaml"), str), "beside gives a string")
