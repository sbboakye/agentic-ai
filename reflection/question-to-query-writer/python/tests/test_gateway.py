"""SQLite files that are awkward to read through DuckDB."""

import sqlite3
from contextlib import closing
from pathlib import Path

from q2q.databases.gateway import open_sqlite
from q2q.domain import QueryError, Sql, TextColumn


def create_sqlite(path: Path, script: str) -> Path:
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(script)
    return path


def test_cannot_read_another_file(tmp_path: Path) -> None:
    path = create_sqlite(tmp_path / "ours.sqlite", "CREATE TABLE a (n INTEGER)")
    other = create_sqlite(tmp_path / "other.sqlite", "CREATE TABLE secret (x TEXT)")
    table = tmp_path / "secret.csv"
    table.write_text("x\n1\n")
    database = open_sqlite(path)

    for sql in (
        f"SELECT * FROM sqlite_scan('{other}', 'secret')",
        f"SELECT * FROM read_csv('{table}')",
    ):
        result = database.run_query(Sql(sql))
        assert isinstance(result, QueryError), sql
        assert "disabled by configuration" in result.message


def test_words_in_a_number_column_are_a_value(tmp_path: Path) -> None:
    script = "CREATE TABLE a (n INTEGER); INSERT INTO a VALUES ('oops')"
    database = open_sqlite(create_sqlite(tmp_path / "a.sqlite", script))

    result = database.run_query(Sql("SELECT n FROM a"))

    assert isinstance(result, QueryError)
    assert "oops" in result.message


def test_invalid_text_is_a_value_and_its_column_is_left_out(tmp_path: Path) -> None:
    script = """
    CREATE TABLE a (bad TEXT, good TEXT);
    INSERT INTO a VALUES (CAST(x'ff' AS TEXT), 'fine');
    """
    database = open_sqlite(create_sqlite(tmp_path / "a.sqlite", script))

    assert isinstance(database.run_query(Sql("SELECT bad FROM a")), QueryError)
    assert database.read_text_columns() == (TextColumn("a", "good", ("fine",)),)


def test_opens_a_path_with_an_apostrophe(tmp_path: Path) -> None:
    path = create_sqlite(tmp_path / "it's.sqlite", "CREATE TABLE a (n INTEGER)")

    assert [table.name for table in open_sqlite(path).read_tables()] == ["a"]


def test_raw_sqlite_statements_cannot_write_or_attach(tmp_path: Path) -> None:
    script = "CREATE TABLE a (n INTEGER); INSERT INTO a VALUES (7)"
    path = create_sqlite(tmp_path / "ours.sqlite", script)
    other = create_sqlite(tmp_path / "other.sqlite", script)
    database = open_sqlite(path)

    for raw in (
        "DELETE FROM a RETURNING n",
        "INSERT INTO a VALUES (9) RETURNING n",
        f"ATTACH ''{other}'' AS other",
        f"VACUUM INTO ''{tmp_path / 'copy.sqlite'}''",
    ):
        sql = f"SELECT * FROM sqlite_query('source', '{raw}')"
        result = database.run_query(Sql(sql))
        assert isinstance(result, QueryError), raw
        assert "read-only" in result.message

    assert not (tmp_path / "copy.sqlite").exists()
    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("SELECT n FROM a").fetchall() == [(7,)]
