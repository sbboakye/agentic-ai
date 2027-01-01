import time
from pathlib import Path

import duckdb
import pytest

from q2q.databases.duckdb_file import create_database, open_duckdb_file
from q2q.databases.duckdb_shared import MAX_ROWS, MAX_TEXT_VALUES
from q2q.domain import Column, QueryError, QueryResult, Sql, TextColumn

ENDLESS = "SELECT count(*) FROM range(100000000000) a, range(1000000) b"


def error_message(path: Path, sql: str) -> str:
    result = open_duckdb_file(path).run_query(Sql(sql))
    assert isinstance(result, QueryError), result
    return result.message


def test_returns_columns_and_rows(shop: Path) -> None:
    sql = "SELECT order_id, status FROM orders ORDER BY order_id LIMIT 2"
    assert open_duckdb_file(shop).run_query(Sql(sql)) == QueryResult(
        columns=("order_id", "status"), rows=((1, "CMP"), (2, "SHP"))
    )


def test_empty_result_keeps_its_columns(shop: Path) -> None:
    sql = "SELECT order_id FROM orders WHERE status = 'completed'"
    assert open_duckdb_file(shop).run_query(Sql(sql)) == QueryResult(columns=("order_id",), rows=())


@pytest.mark.parametrize(
    "sql",
    ["SELECT 1;", "WITH t AS (SELECT 1 AS n) SELECT n FROM t", "-- note\nSELECT 1"],
)
def test_accepts_one_select_however_it_is_written(shop: Path, sql: str) -> None:
    result = open_duckdb_file(shop).run_query(Sql(sql))
    assert isinstance(result, QueryResult)
    assert result.rows == ((1,),)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders",
        "CREATE TEMP TABLE t AS SELECT 1",
        "SET memory_limit = '9GB'",
        "ATTACH ':memory:' AS other",
    ],
)
def test_rejects_anything_but_select(shop: Path, sql: str) -> None:
    assert "Only a SELECT" in error_message(shop, sql)


@pytest.mark.parametrize("sql", ["", "-- only a comment", "SELECT 1; SELECT 2"])
def test_rejects_anything_but_one_statement(shop: Path, sql: str) -> None:
    assert "exactly one statement" in error_message(shop, sql)


@pytest.mark.parametrize(
    "sql", ["SELECT * FROM read_csv('/etc/passwd')", "SELECT * FROM glob('/etc/*')"]
)
def test_cannot_reach_files(shop: Path, sql: str) -> None:
    assert "disabled by configuration" in error_message(shop, sql)


def test_misspelled_column_keeps_the_database_message(shop: Path) -> None:
    message = error_message(shop, "SELECT statuz FROM orders")
    assert "statuz" in message
    assert "Candidate bindings" in message


def test_syntax_error_is_a_value(shop: Path) -> None:
    assert "syntax error" in error_message(shop, "SELEC 1")


def test_malformed_text_is_a_value(shop: Path) -> None:
    assert error_message(shop, "SELECT '\ud800'")


def test_stops_a_query_that_never_finishes(shop: Path) -> None:
    started = time.monotonic()
    result = open_duckdb_file(shop, timeout_seconds=0.3).run_query(Sql(ENDLESS))
    assert result == QueryError("Query stopped: it ran longer than 0.3 seconds.")
    assert time.monotonic() - started < 3


def test_default_time_limit_is_five_seconds(shop: Path) -> None:
    started = time.monotonic()
    assert "longer than 5 seconds" in error_message(shop, ENDLESS)
    assert 4.5 < time.monotonic() - started < 8


def test_keeps_at_most_1000_rows(shop: Path) -> None:
    result = open_duckdb_file(shop).run_query(Sql("SELECT * FROM range(5000)"))
    assert isinstance(result, QueryResult)
    assert len(result.rows) == MAX_ROWS == 1000


def test_missing_database_is_our_fault_so_it_raises(tmp_path: Path) -> None:
    with pytest.raises(duckdb.IOException):
        open_duckdb_file(tmp_path / "missing.duckdb").run_query(Sql("SELECT 1"))


def test_text_columns_show_the_real_status_codes(shop: Path) -> None:
    found = open_duckdb_file(shop).read_text_columns()

    assert TextColumn("orders", "status", ("CMP", "CXL", "RTN", "SHP")) in found


def test_text_columns_leave_out_columns_with_many_values(shop: Path) -> None:
    names = [(found.table, found.column) for found in open_duckdb_file(shop).read_text_columns()]

    assert ("customers", "full_name") not in names
    assert ("customers", "signed_up_on") not in names


def test_text_columns_keep_exactly_the_limit_and_skip_nulls(tmp_path: Path) -> None:
    path = tmp_path / "limit.duckdb"
    create_database(
        path,
        f"""
        CREATE TABLE a AS SELECT 'v' || range AS fits FROM range({MAX_TEXT_VALUES});
        INSERT INTO a VALUES (NULL);
        CREATE TABLE b AS SELECT 'v' || range AS too_many
            FROM range({MAX_TEXT_VALUES + 1});
        CREATE TABLE c (only_nulls VARCHAR);
        INSERT INTO c VALUES (NULL);
        CREATE TABLE d AS SELECT 5 AS number;
        """,
    )

    found = open_duckdb_file(path).read_text_columns()

    assert [(each.table, each.column) for each in found] == [("a", "fits")]
    assert len(found[0].values) == MAX_TEXT_VALUES


def test_text_columns_accept_unusual_names(tmp_path: Path) -> None:
    path = tmp_path / "names.duckdb"
    create_database(path, 'CREATE TABLE "my ""order" AS SELECT \'x\' AS "group"')

    assert open_duckdb_file(path).read_text_columns() == (TextColumn('my "order', "group", ("x",)),)


def test_lists_tables_with_their_columns_in_order(shop: Path) -> None:
    tables = open_duckdb_file(shop).read_tables()

    names = [table.name for table in tables]
    assert names == ["customers", "order_items", "orders", "payments", "products"]
    assert tables[2].columns == (
        Column("order_id", "BIGINT"),
        Column("customer_id", "BIGINT"),
        Column("ordered_at", "TIMESTAMP"),
        Column("status", "VARCHAR"),
    )
