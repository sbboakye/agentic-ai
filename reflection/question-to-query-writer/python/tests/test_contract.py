"""The promises that every database must keep.

To test a new plug, add one function to OPENERS. It creates the practice data
below in a folder, and opens it with a time limit in seconds.
"""

import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

from q2q.databases.duckdb_file import create_database, open_duckdb_file
from q2q.databases.gateway import open_sqlite
from q2q.domain import Database, QueryError, QueryResult, Sql, TextColumn

SEED = """
CREATE TABLE orders (order_id INTEGER, status VARCHAR, note VARCHAR);
INSERT INTO orders VALUES (1, 'CMP', NULL), (2, 'SHP', NULL), (3, 'CMP', NULL);
"""

# A query that counts upwards works in more databases than range() does.
COUNT = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < {})"
BIG = COUNT.format(1500) + " SELECT i FROM n"
SLOW = COUNT.format(1_000_000_000) + " SELECT count(*) FROM n"


def open_duckdb(folder: Path, timeout_seconds: float) -> Database:
    path = folder / "small.duckdb"
    create_database(path, SEED)
    return open_duckdb_file(path, timeout_seconds)


def open_sqlite_file(folder: Path, timeout_seconds: float) -> Database:
    path = folder / "small.sqlite"
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(SEED)
    return open_sqlite(path, timeout_seconds)


type Opener = Callable[[Path, float], Database]

OPENERS: dict[str, Opener] = {"duckdb": open_duckdb, "sqlite": open_sqlite_file}


@pytest.fixture(params=sorted(OPENERS))
def opener(request: pytest.FixtureRequest) -> Opener:
    name: str = request.param
    return OPENERS[name]


@pytest.fixture
def database(opener: Opener, tmp_path: Path) -> Database:
    return opener(tmp_path, 5)


def test_answers_a_select(database: Database) -> None:
    result = database.run_query(Sql("SELECT order_id FROM orders ORDER BY order_id"))
    assert result == QueryResult(("order_id",), ((1,), (2,), (3,)))


def test_lists_its_tables(database: Database) -> None:
    [table] = database.read_tables()
    assert table.name == "orders"
    assert [column.name for column in table.columns] == ["order_id", "status", "note"]
    assert all(column.type for column in table.columns)


def test_lists_text_values(database: Database) -> None:
    found = database.read_text_columns()
    assert found == (TextColumn("orders", "status", ("CMP", "SHP")),)


def test_refuses_to_change_data(database: Database) -> None:
    for sql in (
        "INSERT INTO orders VALUES (4, 'CMP', NULL)",
        "UPDATE orders SET status = 'X'",
        "DELETE FROM orders",
        "DROP TABLE orders",
    ):
        assert isinstance(database.run_query(Sql(sql)), QueryError), sql

    unchanged = database.run_query(
        Sql("SELECT order_id, status FROM orders ORDER BY order_id")
    )
    assert isinstance(unchanged, QueryResult)
    assert unchanged.rows == ((1, "CMP"), (2, "SHP"), (3, "CMP"))


def test_refuses_two_statements(database: Database) -> None:
    assert isinstance(database.run_query(Sql("SELECT 1; SELECT 2")), QueryError)


def test_a_wrong_column_is_a_value(database: Database) -> None:
    result = database.run_query(Sql("SELECT statuz FROM orders"))
    assert isinstance(result, QueryError)
    assert "statuz" in result.message


def test_returns_at_most_1000_rows(database: Database) -> None:
    result = database.run_query(Sql(BIG))
    assert isinstance(result, QueryResult)
    assert len(result.rows) == 1000


def test_stops_a_slow_query(opener: Opener, tmp_path: Path) -> None:
    database = opener(tmp_path, 0.3)
    started = time.monotonic()
    result = database.run_query(Sql(SLOW))
    assert isinstance(result, QueryError), result
    assert "longer than 0.3 seconds" in result.message
    assert time.monotonic() - started < 3
