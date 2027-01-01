"""The promises that every database must keep.

To test a new plug, add one function to OPENERS. It creates the practice data
below in a folder, and opens it with a time limit in seconds.

Databases may change names to capital letters, so the tests compare names in
small letters.

"snowflake" is fakesnow, an imitation. To test a real account too, run
sql/snowflake-setup.sql there, then set Q2Q_SNOWFLAKE_TEST=snowflake:Q2Q.PUBLIC.
"""

import os
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from pathlib import Path

import fakesnow
import pytest
import snowflake.connector

from q2q.databases.duckdb_file import create_database, open_duckdb_file
from q2q.databases.gateway import open_sqlite
from q2q.databases.snowflake import open_snowflake, snowflake_database
from q2q.domain import Database, QueryError, QueryResult, Sql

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


def connect_fake() -> snowflake.connector.SnowflakeConnection:
    return snowflake.connector.connect(database="Q2Q", schema="PUBLIC")


def open_fake_snowflake(folder: Path, timeout_seconds: float) -> Database:
    with closing(connect_fake()) as connection:
        for statement in SEED.strip().split(";\n"):
            connection.cursor().execute(statement)
    return snowflake_database(connect_fake, timeout_seconds)


def open_real_snowflake(folder: Path, timeout_seconds: float) -> Database:
    """The setup script already created the data. Our user can only read."""
    location = os.environ["Q2Q_SNOWFLAKE_TEST"].removeprefix("snowflake:")
    database = open_snowflake(location, timeout_seconds)
    assert isinstance(database, Database), database
    return database


type Opener = Callable[[Path, float], Database]

OPENERS: dict[str, Opener] = {
    "duckdb": open_duckdb,
    "sqlite": open_sqlite_file,
    "snowflake": open_fake_snowflake,
}
if "Q2Q_SNOWFLAKE_TEST" in os.environ:
    OPENERS["real-snowflake"] = open_real_snowflake


@pytest.fixture(params=sorted(OPENERS))
def opener(request: pytest.FixtureRequest) -> Iterator[Opener]:
    name: str = request.param
    if name == "snowflake":
        with fakesnow.patch():
            yield OPENERS[name]
    else:
        yield OPENERS[name]


@pytest.fixture
def database(opener: Opener, tmp_path: Path) -> Database:
    return opener(tmp_path, 60)


def test_answers_a_select(database: Database) -> None:
    result = database.run_query(Sql("SELECT order_id FROM orders ORDER BY order_id"))
    assert isinstance(result, QueryResult), result
    assert [column.lower() for column in result.columns] == ["order_id"]
    assert result.rows == ((1,), (2,), (3,))


def test_lists_its_tables(database: Database) -> None:
    [table] = database.read_tables()
    names = [column.name.lower() for column in table.columns]
    assert table.name.lower() == "orders"
    assert names == ["order_id", "status", "note"]
    assert all(column.type for column in table.columns)


def test_lists_text_values(database: Database) -> None:
    [found] = database.read_text_columns()
    assert (found.table.lower(), found.column.lower()) == ("orders", "status")
    assert found.values == ("CMP", "SHP")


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
    assert "statuz" in result.message.lower()


def test_returns_at_most_1000_rows(database: Database) -> None:
    result = database.run_query(Sql(BIG))
    assert isinstance(result, QueryResult)
    assert len(result.rows) == 1000


def test_stops_a_slow_query(opener: Opener, tmp_path: Path) -> None:
    if opener is open_fake_snowflake:
        pytest.skip("fakesnow ignores time limits; test_snowflake.py checks ours")
    # Snowflake counts whole seconds, and a sleeping warehouse needs time to start.
    limit, most = (5, 30) if opener is open_real_snowflake else (0.3, 3)
    database = opener(tmp_path, limit)
    started = time.monotonic()
    result = database.run_query(Sql(SLOW))
    assert isinstance(result, QueryError), result
    assert f"longer than {limit:g} seconds" in result.message
    assert time.monotonic() - started < most
