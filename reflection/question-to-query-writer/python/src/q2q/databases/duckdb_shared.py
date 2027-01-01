"""Effect: run one untrusted query safely, over any DuckDB connection.

Each plug passes in `connect`, which opens a read-only connection with its
settings locked. This module works the same way for all of them.
"""

from collections.abc import Callable
from threading import Timer

import duckdb

from q2q.databases.common import (
    MAX_ROWS,
    MAX_TEXT_VALUES,
    group_columns,
    text_values_query,
)
from q2q.domain import (
    Database,
    QueryError,
    QueryResult,
    Sql,
    Table,
    TextColumn,
)

TIMEOUT_SECONDS = 5.0

# Only the tables of the chosen database, and not DuckDB's own.
COLUMNS_QUERY = """
SELECT table_name, column_name, data_type
FROM duckdb_columns()
WHERE NOT internal
  AND database_name = current_database()
  AND schema_name = current_schema()
ORDER BY table_name, column_index
"""

type Connect = Callable[[], duckdb.DuckDBPyConnection]


def _run_select(
    connection: duckdb.DuckDBPyConnection, sql: Sql
) -> QueryResult | QueryError:
    statements = connection.extract_statements(sql)
    if len(statements) != 1:
        return QueryError(f"Send exactly one statement, not {len(statements)}.")
    statement = statements[0]
    if statement.type != duckdb.StatementType.SELECT:
        return QueryError(f"Only a SELECT is allowed, not {statement.type.name}.")
    cursor = connection.execute(statement)
    rows = tuple(tuple(row) for row in cursor.fetchmany(MAX_ROWS))
    columns = tuple(column[0] for column in cursor.description or ())
    return QueryResult(columns=columns, rows=rows)


def run_query(
    connect: Connect, sql: Sql, timeout_seconds: float
) -> QueryResult | QueryError:
    """Run one SELECT. A bad query returns a QueryError and never raises.

    A missing or broken database still raises, because the model did not
    cause it and cannot fix it by rewriting the query.
    """
    with connect() as connection:
        timer = Timer(timeout_seconds, connection.interrupt)
        timer.start()
        try:
            return _run_select(connection, sql)
        except duckdb.InterruptException:
            return QueryError(
                f"Query stopped: it ran longer than {timeout_seconds:g} seconds."
            )
        # DuckDB raises TypeError when the query is not valid Unicode, and
        # UnicodeDecodeError when the text in the data is not.
        except (duckdb.Error, TypeError, UnicodeDecodeError) as error:
            return QueryError(str(error))
        finally:
            # Wait for the timer, so it can never touch a closed connection.
            timer.cancel()
            timer.join()


def read_tables(connect: Connect) -> tuple[Table, ...]:
    """List every table, with its columns in their own order."""
    with connect() as connection:
        return group_columns(connection.execute(COLUMNS_QUERY).fetchall())


def read_text_columns(connect: Connect) -> tuple[TextColumn, ...]:
    """Find each text column with few different values, such as a status code.

    Nulls do not count as a value. A column with more than MAX_TEXT_VALUES
    different values, such as a name, is left out. So is one that cannot be read.
    """
    found: list[TextColumn] = []
    with connect() as connection:
        for table, column, data_type in connection.execute(COLUMNS_QUERY).fetchall():
            if data_type != "VARCHAR":
                continue
            try:
                rows = connection.execute(text_values_query(table, column)).fetchall()
            except (duckdb.Error, UnicodeDecodeError):
                continue  # One unreadable column must not hide the others.
            if 0 < len(rows) <= MAX_TEXT_VALUES:
                values = tuple(row[0] for row in rows)
                found.append(TextColumn(table, column, values))
    return tuple(found)


def make_database(connect: Connect, timeout_seconds: float) -> Database:
    """Build the functions of the contract from one way to connect."""

    def tables() -> tuple[Table, ...]:
        return read_tables(connect)

    def text_columns() -> tuple[TextColumn, ...]:
        return read_text_columns(connect)

    def query(sql: Sql) -> QueryResult | QueryError:
        return run_query(connect, sql, timeout_seconds)

    return Database("DuckDB", tables, text_columns, query)
