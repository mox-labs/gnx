"""Querying an archive: what a table's view holds, and the sandbox its SQL runs in."""

import datetime
import json
import os
import subprocess
import sys
from collections.abc import Generator, Sequence
from importlib.metadata import requires
from pathlib import Path
from typing import Any, NoReturn

import pytest
import yaml
from packaging.requirements import Requirement

from recon.adapters._out.archive_files import StoredTable
from recon.adapters._out.duckdb_query import SQL_DOCS, UNNEST_DOCS, DuckdbQuery
from recon.core.domain.archives import ArchiveRef, Rows
from recon.core.domain.errors import NotFoundError, QueryError
from tests.recon_fakes import FixedClock, files_of, landing

ARCHIVE_ID = "2026-01-01-000000-000000"


def _no_records() -> Generator[dict[str, Any], None, None]:
    yield from ()


def _ref(archive: Path) -> ArchiveRef:
    return ArchiveRef("m", archive.name)


def _query(archive: Path) -> DuckdbQuery:
    """The query over the file adapter of the project ``archive`` is in (its fourth parent)."""
    return DuckdbQuery(files_of(archive.parents[3], FixedClock()))


def run(archive: Path, sql: str, baseline: Path | None = None) -> Rows:
    return _query(archive).run(
        [_ref(archive)], sql, baseline=None if baseline is None else _ref(baseline)
    )


def execute(
    archive: Path, sql: str, baseline: Path | None = None
) -> tuple[list[str], list[tuple[Any, ...]]]:
    rows = run(archive, sql, baseline)
    return rows.columns, rows.rows


def _archive(
    tmp_path: Path,
    tables: dict[str, list[dict[str, Any]]],
    archive_id: str = ARCHIVE_ID,
    *,
    columns: Sequence[str] = (),
) -> Path:
    """An archive of mission ``m`` holding ``tables``, each written as a survey writes it:
    through the landing, a table with no records included; where the file adapter keeps it."""
    store = files_of(tmp_path, FixedClock())
    with landing(tmp_path, store=store, archive_id=archive_id) as (landed, where):
        for name, records in tables.items():
            landed.write(name, (record for record in records), columns=columns)
    return where


class TestConfinement:
    """SQL is written by whoever read the tables, and the tables are collected text. A query
    reads the archives it names and nothing else: no other archive, no other file, no
    extension, no network.

    Before this, `SELECT * FROM read_text('/etc/hosts')` returned the file; and before 0.17 a
    query read any archive of its mission by its path, so the archive layout was a contract
    the skill taught (owner ruling R8): an earlier archive is now named, as a baseline.
    """

    EARLIER = "2025-12-31-000000-000000"

    @pytest.fixture
    def archive(self, tmp_path: Path) -> Path:
        archive = _archive(tmp_path, {"t": [{"a": 1}]})
        _archive(tmp_path, {"t": [{"a": 0}]}, self.EARLIER)
        (tmp_path / ".recon" / "m" / "config.yaml").write_text("collectors: []  # mission-secret\n")
        (tmp_path / "private.txt").write_text("hunter2\n")
        return archive

    def _refused(self, archive: Path, sql: str) -> QueryError:
        with pytest.raises(QueryError) as excinfo:
            execute(archive, sql)
        assert excinfo.value.kind == "query"
        assert "hunter2" not in str(excinfo.value) and "mission-secret" not in str(excinfo.value)
        return excinfo.value

    def test_the_archive_s_own_tables_are_readable(self, archive: Path) -> None:
        assert execute(archive, "SELECT a FROM t")[1] == [(1,)]

    def test_an_earlier_archive_is_read_by_name_as_the_baseline(self, archive: Path) -> None:
        """The documented diff across archives, with no path in it."""
        earlier = archive.parent / self.EARLIER
        sql = "SELECT curr.a, prev.a FROM t curr, baseline.t prev"
        assert execute(archive, sql, baseline=earlier)[1] == [(1, 0)]
        new = "SELECT a FROM t EXCEPT SELECT a FROM baseline.t"
        assert execute(archive, new, baseline=earlier)[1] == [(1,)], "what is new since it"

    def test_another_archive_s_file_is_not_readable_by_its_path(self, archive: Path) -> None:
        earlier = archive.parent / self.EARLIER / "t.jsonl"
        error = self._refused(archive, f"SELECT a FROM read_json_auto('{earlier}')")
        assert "--baseline" in (error.fix or "")

    def test_a_baseline_named_without_baseline_says_how_to_name_it(self, archive: Path) -> None:
        error = self._refused(archive, "SELECT a FROM baseline.t")
        assert "--baseline <archive id>" in (error.fix or "")

    @pytest.mark.parametrize("reader", ["read_text", "read_blob", "read_csv"])
    def test_a_file_outside_the_archive_is_refused(
        self, archive: Path, tmp_path: Path, reader: str
    ) -> None:
        error = self._refused(archive, f"SELECT * FROM {reader}('{tmp_path / 'private.txt'}')")
        assert str(tmp_path) not in (error.fix or ""), "the fix names no location"

    def test_the_mission_s_own_config_is_outside_its_archives(
        self, archive: Path, tmp_path: Path
    ) -> None:
        config = tmp_path / ".recon" / "m" / "config.yaml"
        self._refused(archive, f"SELECT * FROM read_text('{config}')")

    def test_duckdb_s_spill_directory_is_not_readable(
        self, archive: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Regression: DuckDB adds its temp directory (``.tmp/`` under the working directory)
        to ``allowed_directories``, so ``read_text('.tmp/note.txt')`` returned a file outside
        the archive. Nothing spills now, so the archive is all a query can read."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".tmp").mkdir()
        (tmp_path / ".tmp" / "note.txt").write_text("hunter2\n")
        self._refused(archive, "SELECT content FROM read_text('.tmp/note.txt')")
        sql = "SELECT current_setting('allowed_paths') AS d"
        assert execute(archive, sql)[1] == [([str(archive / "t.jsonl")],)], "its table alone"

    def test_the_archive_s_own_other_files_are_not_readable(self, archive: Path) -> None:
        """Its meta, event log and told index are the adapter's, not tables: SQL reads its
        tables' files and no other, in the archive or out of it."""
        (archive / "meta.yaml").write_text("tables: []\n")
        self._refused(archive, f"SELECT * FROM read_text('{archive / 'meta.yaml'}')")
        self._refused(archive, f"SELECT * FROM glob('{archive}/*')")

    def test_a_query_too_large_for_memory_says_it_does_not_spill(self, tmp_path: Path) -> None:
        import duckdb

        from recon.adapters._out.duckdb_query import _fix

        fix = _fix(duckdb.OutOfMemoryException("could not allocate"), ["t"], "", False)
        assert "never spills to disk" in fix

    def test_dot_dot_does_not_escape(self, archive: Path) -> None:
        self._refused(archive, f"SELECT * FROM read_text('{archive}/../../../private.txt')")

    def test_listing_a_directory_outside_is_refused(self, archive: Path, tmp_path: Path) -> None:
        self._refused(archive, f"SELECT * FROM glob('{tmp_path}/*')")

    def test_writing_outside_is_refused(self, archive: Path, tmp_path: Path) -> None:
        self._refused(archive, f"COPY (SELECT 1) TO '{tmp_path / 'written.csv'}'")
        assert not (tmp_path / "written.csv").exists()

    @pytest.mark.parametrize(
        "sql",
        [
            "SET enable_external_access=true",
            "SET allowed_directories=['/']",
            "RESET allowed_directories",
            "SET autoload_known_extensions=true",
            "SET autoinstall_known_extensions=true",
        ],
    )
    def test_the_restrictions_cannot_be_lifted_from_sql(self, archive: Path, sql: str) -> None:
        self._refused(archive, sql)

    @pytest.mark.parametrize("sql", ["INSTALL httpfs", "LOAD httpfs"])
    def test_no_extension_is_installed_or_loaded(self, archive: Path, sql: str) -> None:
        self._refused(archive, sql)

    def test_a_url_is_not_fetched(self, archive: Path) -> None:
        self._refused(archive, "SELECT * FROM read_csv('http://127.0.0.1:9/x.csv')")
        self._refused(archive, "SELECT * FROM read_json_auto('https://127.0.0.1:9/x.json')")


class TestOnlyReads:
    """Regression: the confinement let SQL write wherever it may read, so ``COPY ... TO`` and
    ``ATTACH`` wrote files into the mission's archives, ``meta.yaml`` included, and a planted
    file became a table of the next query. A query runs SELECT statements and nothing else."""

    @pytest.fixture
    def archive(self, tmp_path: Path) -> Path:
        archive = _archive(tmp_path, {"t": [{"a": 1}]})
        (archive / "meta.yaml").write_text("status: ok\n")
        return archive

    @pytest.mark.parametrize(
        ("sql", "statement"),
        [
            ("COPY (SELECT 99 AS a) TO '{archive}/planted.jsonl'", "COPY"),
            ("COPY (SELECT 1 AS status) TO '{archive}/meta.yaml' (FORMAT csv)", "COPY"),
            ("ATTACH '{archive}/x.duckdb' AS x", "ATTACH"),
            ("CREATE TABLE planted AS SELECT 1 AS a", "CREATE"),
            ("CREATE VIEW t2 AS SELECT * FROM t", "CREATE"),
            ("EXPORT DATABASE '{archive}/dump'", "EXPORT"),
            ("SELECT a FROM t; COPY t TO '{archive}/planted.jsonl'", "COPY"),
        ],
    )
    def test_a_statement_that_is_not_a_select_is_refused_and_writes_nothing(
        self, archive: Path, sql: str, statement: str
    ) -> None:
        before = sorted(p.name for p in archive.iterdir())
        with pytest.raises(QueryError) as excinfo:
            execute(archive, sql.format(archive=archive))
        error = excinfo.value
        assert error.kind == "query"
        assert error.details == {"statements": [statement]}
        assert statement in str(error) and "SELECT" in (error.fix or "")
        assert sorted(p.name for p in archive.iterdir()) == before
        assert (archive / "meta.yaml").read_text() == "status: ok\n"

    @pytest.mark.parametrize(
        "sql",
        [
            "SELECT a FROM t",
            "WITH x AS (SELECT a FROM t) SELECT a FROM x",
            "FROM t",
            "SELECT a FROM t UNION ALL SELECT a FROM t",
            "SELECT a FROM t EXCEPT SELECT 2",
            "DESCRIBE t",
            "SUMMARIZE t",
            "SELECT 1; SELECT a FROM t",
        ],
    )
    def test_a_select_in_any_of_its_forms_runs(self, archive: Path, sql: str) -> None:
        assert execute(archive, sql)[1]

    def test_sql_that_does_not_parse_is_still_told_what_duckdb_said(self, archive: Path) -> None:
        with pytest.raises(QueryError) as excinfo:
            execute(archive, "SELEC 1")
        assert 'syntax error at or near "SELEC"' in (excinfo.value.fix or "")
        assert "statements" not in excinfo.value.details


class TestTimestamps:
    """Regression: recon never declared ``pytz``, which DuckDB needs to return a TIMESTAMP
    WITH TIME ZONE, and only the workspace's dev group supplied it. Installed on its own,
    recon failed every such query as ``unknown``, "report this as a bug"."""

    @pytest.fixture
    def archive(self, tmp_path: Path) -> Path:
        # GitHub's published_at shape, as docs/how-to/first-survey.md collects it.
        return _archive(tmp_path, {"releases": [{"published": "2026-03-15T18:42:31Z"}]})

    def test_a_timestamp_table_can_be_queried(self, archive: Path) -> None:
        sql = "SELECT published, published::TIMESTAMPTZ AS zoned FROM releases"
        [(published, zoned)] = execute(archive, sql)[1]
        assert published == datetime.datetime(2026, 3, 15, 18, 42, 31)
        assert zoned.tzinfo is not None

    def test_a_utc_timestamp_keeps_its_time_whatever_the_machine_s_zone(
        self, tmp_path: Path
    ) -> None:
        """Regression: DuckDB reads ``…Z`` as a timestamp with no zone, and a cast to
        TIMESTAMPTZ took the machine's zone for it, so 18:42Z came back as 18:42-05:00 in
        Chicago. Run in a process of its own whose zone is Chicago, so the bug shows on any
        machine. An explicit offset is still honoured, in the record and in the SQL."""
        archive = _archive(
            tmp_path,
            {
                "releases": [
                    {"published": "2026-03-15T18:42:31Z", "edited": "2026-03-15T18:42:31+02:00"}
                ]
            },
        )
        script = (
            "import sys\n"
            "from pathlib import Path\n"
            "from recon.adapters._out.archive_files import ArchiveFiles\n"
            "from recon.adapters._out.duckdb_query import DuckdbQuery\n"
            "from recon.adapters._out.system_clock import SystemClock\n"
            "from recon.core.domain.archives import ArchiveRef\n"
            "query = DuckdbQuery(ArchiveFiles(Path(sys.argv[1]) / '.recon', SystemClock()))\n"
            "rows = query.run([ArchiveRef('m', sys.argv[3])], sys.argv[2])\n"
            "print(*(value.isoformat() for value in rows.rows[0]), sep='\\n')\n"
        )
        sql = (
            "SELECT published::TIMESTAMPTZ, edited::TIMESTAMPTZ, "
            "'2026-03-15T18:42:31+02:00'::TIMESTAMPTZ FROM releases"
        )
        result = subprocess.run(
            [sys.executable, "-c", script, str(tmp_path), sql, archive.name],
            capture_output=True,
            text=True,
            timeout=60,
            env={**os.environ, "TZ": "America/Chicago"},
        )
        assert result.returncode == 0, result.stderr
        published, in_record, in_sql = map(datetime.datetime.fromisoformat, result.stdout.split())
        assert published == datetime.datetime(2026, 3, 15, 18, 42, 31, tzinfo=datetime.UTC)
        at_plus_two = datetime.datetime(2026, 3, 15, 16, 42, 31, tzinfo=datetime.UTC)
        assert in_record == at_plus_two
        assert in_sql == at_plus_two

    def test_recon_declares_what_duckdb_needs_and_the_duckdb_it_is_tested_with(self) -> None:
        declared = {r.name: r for r in map(Requirement, requires("recon") or []) if not r.marker}
        assert "pytz" in declared
        assert "1.5.5" in declared["duckdb"].specifier
        assert "2.0.0" not in declared["duckdb"].specifier

    def test_without_pytz_a_zoned_timestamp_is_a_query_error_that_says_so(
        self, archive: Path, tmp_path: Path
    ) -> None:
        """In a process of its own, where ``import pytz`` fails as it does when the package
        is missing: the error names it, and the cast that needs no time zone."""
        script = (
            "import sys; sys.modules['pytz'] = None\n"
            "from pathlib import Path\n"
            "from recon.adapters._out.archive_files import ArchiveFiles\n"
            "from recon.adapters._out.duckdb_query import DuckdbQuery\n"
            "from recon.adapters._out.system_clock import SystemClock\n"
            "from recon.core.domain.archives import ArchiveRef\n"
            "from recon.core.domain.errors import NotFoundError, QueryError\n"
            "store = ArchiveFiles(Path(sys.argv[1]) / '.recon', SystemClock())\n"
            "try:\n"
            "    DuckdbQuery(store).run([ArchiveRef('m', sys.argv[3])], sys.argv[2])\n"
            "except QueryError as error:\n"
            "    print(error.kind, error.fix, sep='\\n')\n"
        )
        sql = "SELECT published::TIMESTAMPTZ AS zoned FROM releases"
        result = subprocess.run(
            [sys.executable, "-c", script, str(tmp_path), sql, archive.name],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        kind, fix = result.stdout.split("\n", 1)
        assert kind == "query"
        assert "pytz" in fix and "::TIMESTAMP" in fix

    def test_an_import_error_raised_as_itself_is_a_query_error_that_says_so(
        self, archive: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """DuckDB can also let the import error through rather than wrap it."""
        import duckdb

        class Result:
            def __init__(self, real: Any) -> None:
                self.description = real.description

            def fetchall(self) -> NoReturn:
                raise ModuleNotFoundError("No module named 'pytz'", name="pytz")

        class Connection:
            def __init__(self, real: Any) -> None:
                self._real = real

            def __getattr__(self, name: str) -> Any:
                return getattr(self._real, name)

            def execute(self, sql: str) -> Any:
                result = self._real.execute(sql)
                return Result(result) if "zoned" in sql else result

        connect = duckdb.connect
        monkeypatch.setattr(duckdb, "connect", lambda: Connection(connect()))
        with pytest.raises(QueryError) as excinfo:
            execute(archive, "SELECT published AS zoned FROM releases")
        assert excinfo.value.kind == "query"
        assert "pytz" in (excinfo.value.fix or "") and "::TIMESTAMP" in (excinfo.value.fix or "")


class TestEmptyTable:
    """A table that collected nothing is a view with no rows: `count(*)` on it is 0."""

    def test_count_is_zero(self, tmp_path: Path) -> None:
        archive = _archive(tmp_path, {"nothing": [], "two": [{"a": 1}, {"a": 2}]})

        assert execute(archive, "SELECT count(*) FROM nothing")[1] == [(0,)]
        assert execute(archive, "SELECT * FROM nothing")[1] == []
        assert execute(archive, "SELECT count(*) FROM two")[1] == [(2,)]

    def test_the_documented_filter_still_runs(self, tmp_path: Path) -> None:
        """Queries written against the sentinel keep working."""
        archive = _archive(tmp_path, {"nothing": []})
        sql = "SELECT count(*) FROM nothing WHERE NOT coalesce(_empty, false)"
        assert execute(archive, sql)[1] == [(0,)]

    def test_a_record_that_merely_has_the_field_is_kept(self, tmp_path: Path) -> None:
        archive = _archive(tmp_path, {"t": [{"_empty": True, "a": 1}, {"_empty": True, "a": 2}]})
        assert execute(archive, "SELECT count(*) FROM t")[1] == [(2,)]

    def test_an_empty_table_keeps_the_columns_its_spec_names(self, tmp_path: Path) -> None:
        """Regression: an empty table's view had only ``_empty``, so a query that works on a
        full archive (``SELECT title FROM papers``) failed with a Binder Error on one whose
        source returned nothing. The store keeps the columns the collector's spec names."""
        archive = _archive(tmp_path, {"papers": []}, columns=["title", "year"])

        assert execute(archive, "SELECT title, year FROM papers WHERE year > 2020")[1] == []
        assert execute(archive, "SELECT count(*) FROM papers")[1] == [(0,)]
        columns, _ = execute(archive, "SELECT * FROM papers")
        assert columns[:2] == ["title", "year"]
        sql = "SELECT count(*) FROM papers WHERE NOT coalesce(_empty, false)"
        assert execute(archive, sql)[1] == [(0,)], "the sentinel's filter still runs"


class TestOneUnreadableTable:
    """Regression: a table DuckDB could not make a view of (an OpenAlex record keeps its
    ``abstract_inverted_index``, keyed by word, where "the" and "The" are one struct field)
    failed every query on every table, as ``unknown`` "report a bug in recon"."""

    WORD_KEYED = {"id": 1, "abstract_inverted_index": {"the": [0], "The": [3], "cat": [1]}}

    @pytest.fixture
    def archive(self, tmp_path: Path) -> Path:
        return _archive(tmp_path, {"oa-works": [self.WORD_KEYED], "good": [{"a": 1}, {"a": 2}]})

    def test_a_query_of_another_table_runs_and_warns_naming_the_table_why_and_the_fix(
        self, archive: Path
    ) -> None:
        rows = run(archive, "SELECT a FROM good ORDER BY a")

        assert rows.rows == [(1,), (2,)]
        [warning] = rows.warnings
        assert warning.kind == "table_unreadable" and warning.got == "oa_works"
        assert "Duplicate name" in warning.message
        assert "ignore_errors" not in warning.message, "DuckDB's hint, which a view cannot take"
        assert "$inverted_index" in warning.fix and "abstract_inverted_index" in warning.fix
        assert "json.oa_works" in warning.fix and str(archive) not in warning.fix

    def test_a_query_of_the_table_is_a_query_error_with_the_fix_not_an_unknown_one(
        self, archive: Path
    ) -> None:
        with pytest.raises(QueryError) as excinfo:
            execute(archive, "SELECT id FROM OA_Works")

        error = excinfo.value
        assert error.kind == "query"
        assert "oa_works cannot be queried" in error.message
        assert "$inverted_index" in (error.fix or "")
        assert error.details == {"table": "oa_works"}

    def test_the_fix_s_raw_reading_works_inside_the_sandbox(self, archive: Path) -> None:
        """The way round the fix names reads the records as JSON text, by the table's name."""
        assert execute(archive, "SELECT json->>'id' FROM json.oa_works")[1] == [("1",)]

    def test_another_error_still_names_only_the_tables_that_can_be_queried(
        self, archive: Path
    ) -> None:
        with pytest.raises(QueryError) as excinfo:
            execute(archive, "SELECT * FROM nope")
        assert excinfo.value.fix == "query one of these tables: good"

    def test_a_readable_archive_has_no_warning(self, tmp_path: Path) -> None:
        archive = _archive(tmp_path, {"t": [{"a": 1}]})
        assert run(archive, "SELECT a FROM t").warnings == []

    def test_the_survey_s_check_names_the_table_with_the_query_s_fix(self, archive: Path) -> None:
        """Regression: a survey exited 0 with no warning; the first sign was a failed query.
        The survey asks this of its archive."""
        [warning] = _query(archive).unreadable(_ref(archive))

        assert warning.kind == "table_unreadable" and warning.got == "oa_works"
        assert warning.message.startswith("table oa_works cannot be queried: ")
        assert warning.fix == run(archive, "SELECT 1").warnings[0].fix

    def test_a_readable_archive_or_one_with_no_tables_has_nothing_unreadable(
        self, tmp_path: Path
    ) -> None:
        readable = _archive(tmp_path, {"t": [{"a": 1}]})
        assert _query(readable).unreadable(_ref(readable)) == []
        empty = _archive(tmp_path, {}, "2026-01-02-000000-000000")
        assert _query(empty).unreadable(_ref(empty)) == []


def test_an_archive_with_no_tables_says_where_to_read_why(tmp_path: Path) -> None:
    """Regression: a query of an archive whose every table failed (the skill's first example,
    run outside a git repository) was ``not_found`` with no fix, though exit 4's next step is
    "run the command the error's fix names"."""
    empty = _archive(tmp_path, {})
    with pytest.raises(NotFoundError) as caught:
        run(empty, "SELECT 1")
    assert caught.value.fix is not None and "recon status m --json" in caught.value.fix


class TestTheFixIsAboutWhatFailed:
    """Regression: every SQL error's fix was "query one of these tables", so ``UNNEST not
    supported here`` sent an agent to look for another table."""

    @pytest.fixture
    def archive(self, tmp_path: Path) -> Path:
        papers = [{"title": "p", "authors": ["a", "b"]}, {"title": "q", "authors": ["a"]}]
        return _archive(tmp_path, {"papers": papers})

    def _fix(self, archive: Path, sql: str) -> str:
        with pytest.raises(QueryError) as excinfo:
            execute(archive, sql)
        assert excinfo.value.kind == "query"
        return excinfo.value.fix or ""

    def test_unnest_beside_an_aggregate_is_given_the_subquery_that_works(
        self, archive: Path
    ) -> None:
        fix = self._fix(archive, "SELECT unnest(authors) au, count(*) FROM papers GROUP BY au")

        assert "UNNEST not supported here" in fix and UNNEST_DOCS in fix
        assert "query one of these tables" not in fix
        pattern = (
            "SELECT item, count(*) AS n FROM (SELECT unnest(<list column>) AS item FROM "
            "<table>) GROUP BY item ORDER BY n DESC"
        )
        assert pattern in fix
        filled = pattern.replace("<list column>", "authors").replace("<table>", "papers")
        assert execute(archive, filled)[1] == [("a", 2), ("b", 1)]

    @pytest.mark.parametrize(
        ("sql", "says"),
        [
            ("SELEC 1", 'syntax error at or near "SELEC"'),
            ("SELECT nope FROM papers", 'Referenced column "nope" not found'),
            ("SELECT no_such_function(title) FROM papers", "no_such_function"),
        ],
    )
    def test_another_sql_error_quotes_duckdb_and_points_at_its_sql(
        self, archive: Path, sql: str, says: str
    ) -> None:
        fix = self._fix(archive, sql)

        assert fix.startswith("correct the SQL, which DuckDB refused (")
        assert says in fix and SQL_DOCS in fix
        assert "query one of these tables" not in fix

    def test_only_a_missing_table_is_told_the_tables_there_are(self, archive: Path) -> None:
        assert self._fix(archive, "SELECT * FROM paper") == "query one of these tables: papers"

    def test_a_glob_across_archives_is_refused_and_the_fix_names_the_baseline(
        self, tmp_path: Path
    ) -> None:
        """Changed requirement (R8): ``.recon/<m>/archive/*/gh-repos.jsonl`` read every
        archive's file, whose columns could differ; no query reads a file by its path now, so
        the glob is refused, and the fix says how to read an earlier archive by name."""
        raw = _archive(tmp_path, {"gh-repos": [{"full_name": "o/r", "stargazers_count": 3}]})
        normalized = _archive(
            tmp_path, {"gh-repos": [{"name": "o/r", "stars": 3}]}, "2026-01-02-000000-000000"
        )
        glob = f"{raw.parent}/*/gh-repos.jsonl"

        fix = self._fix(normalized, f"SELECT owner FROM read_json_auto('{glob}')")

        assert "--baseline" in fix and "baseline.<table>" in fix and str(raw.parent) not in fix
        sql = "SELECT name FROM gh_repos UNION ALL SELECT full_name FROM baseline.gh_repos"
        assert execute(normalized, sql, baseline=raw)[1] == [("o/r",), ("o/r",)]


class TestRowCitation:
    """The documented way to cite a row: its archive, its table and its line, read from
    ``lines.<table>``, counted from 1 in the order the records were landed, before any
    ``WHERE``. Each record is one line of its table, so it is the line number."""

    def test_the_line_is_the_record_s_place_in_its_table(self, tmp_path: Path) -> None:
        archive = _archive(tmp_path, {"t": [{"a": "x"}, {"a": "y"}, {"a": "z"}]})
        assert execute(archive, "SELECT line, a FROM lines.t WHERE a = 'y'")[1] == [(2, "y")]
        lines = (archive / "t.jsonl").read_text().splitlines()
        assert json.loads(lines[2 - 1]) == {"a": "y"}, "the line of the table as kept"

    def test_a_record_s_own_line_field_is_kept_beside_it(self, tmp_path: Path) -> None:
        archive = _archive(tmp_path, {"t": [{"line": "own", "a": 1}]})
        columns, rows = execute(archive, "SELECT * FROM lines.t")
        assert columns[0] == "line" and rows == [(1, "own", 1)]

    def test_an_empty_table_has_its_lines_view_too(self, tmp_path: Path) -> None:
        archive = _archive(tmp_path, {"papers": []}, columns=["title"])
        columns, rows = execute(archive, "SELECT * FROM lines.papers")
        assert columns[:2] == ["line", "title"] and rows == []

    def test_each_record_s_json_text_is_one_view_per_table(self, tmp_path: Path) -> None:
        archive = _archive(tmp_path, {"t": [{"a": 1}, {"a": 2}], "nothing": []})
        assert execute(archive, "SELECT json->>'a' FROM json.t")[1] == [("1",), ("2",)]
        assert execute(archive, "SELECT count(*) FROM json.nothing")[1] == [(0,)]


class TestTheStoreSaysWhatTheTablesAre:
    """Regression: the query adapter read the store's files itself (every ``*.jsonl`` but the
    logs, and the empty table's sentinel line), so how an archive is stored was known to two
    adapters and changing it meant changing both. The query asks the archive adapter it is
    built with (``TableFiles``, met structurally), and no location leaves the two."""

    class _Files:
        """The one thing a query asks of the archive adapter: each archive's tables."""

        def __init__(self, tables: list[StoredTable]) -> None:
            self._tables = tables

        def tables(self, ref: ArchiveRef) -> list[StoredTable]:
            return self._tables

    def test_a_table_is_read_where_its_adapter_keeps_it(self, tmp_path: Path) -> None:
        home = tmp_path / "anywhere"
        (home / "data").mkdir(parents=True)
        (home / "data" / "p.ndjson").write_text(json.dumps({"title": "x"}) + "\n")
        files = self._Files([StoredTable("papers", home / "data" / "p.ndjson")])
        rows = DuckdbQuery(files).run([ArchiveRef("m", ARCHIVE_ID)], "SELECT title FROM papers")
        assert rows.rows == [("x",)]

    def test_a_table_the_adapter_says_is_empty_has_its_columns_and_no_rows(
        self, tmp_path: Path
    ) -> None:
        home = tmp_path / "anywhere"
        home.mkdir()
        never_read = home / "absent.ndjson"
        files = self._Files([StoredTable("t", never_read, empty=True, columns=("title",))])
        rows = DuckdbQuery(files).run([ArchiveRef("m", ARCHIVE_ID)], "SELECT title FROM t")
        assert rows.columns == ["title"] and rows.rows == []

    def test_the_adapter_lists_what_a_survey_wrote(self, tmp_path: Path) -> None:
        store = files_of(tmp_path, FixedClock())
        with landing(tmp_path, store=store) as (landed, archive):
            landed.write("oa-works", (r for r in [{"a": 1}]))
            landed.write("nothing", _no_records())
            landed.captures()  # a capture log and the event log are not tables
            (archive / "telemetry.jsonl").write_text("{}\n")
        assert store.tables(landed.ref) == [
            StoredTable("nothing", archive / "nothing.jsonl", empty=True),
            StoredTable("oa-works", archive / "oa-works.jsonl"),
        ]


class TestTheTableLayoutIsVersioned:
    """``meta.yaml`` names the layout of the archive's tables, as it names its own format, so
    recon itself can tell a layout it does not read."""

    def test_meta_names_the_table_layout(self, tmp_path: Path) -> None:
        with landing(tmp_path) as (landed, archive):
            landed.record({"format_version": 2, "tables": []})
        meta = yaml.safe_load((archive / "meta.yaml").read_text())
        assert meta["table_layout"] == 1

    def test_an_archive_in_a_layout_this_recon_does_not_know_is_refused_by_name(
        self, tmp_path: Path
    ) -> None:
        archive = _archive(tmp_path, {"t": [{"a": 1}]})
        (archive / "meta.yaml").write_text(yaml.safe_dump({"format_version": 2,
                                                           "table_layout": 2}))  # fmt: skip
        with pytest.raises(QueryError) as excinfo:
            execute(archive, "SELECT a FROM t")
        assert "table layout 2" in str(excinfo.value) and "upgrade recon" in (
            excinfo.value.fix or ""
        )
