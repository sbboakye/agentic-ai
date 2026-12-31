"""Effect: run one untrusted query safely."""

from pathlib import Path
from threading import Timer

import duckdb

from q2q.domain import QueryError, QueryResult, Sql, TextColumn

MAX_ROWS = 1000
MAX_TEXT_VALUES = 20


def create_database(path: Path, seed_sql: str) -> None:
    """Create a new database file from our own seed script."""
    with duckdb.connect(str(path)) as connection:
        connection.execute(seed_sql)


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
    path: Path, sql: Sql, timeout_seconds: float = 5
) -> QueryResult | QueryError:
    """Run one SELECT. A bad query returns a QueryError and never raises.

    A missing or broken database file still raises, because the model did not
    cause it and cannot fix it by rewriting the query.
    """
    with duckdb.connect(
        str(path),
        read_only=True,
        config={
            "enable_external_access": "false",
            "lock_configuration": "true",
            "memory_limit": "1GB",
        },
    ) as connection:
        timer = Timer(timeout_seconds, connection.interrupt)
        timer.start()
        try:
            return _run_select(connection, sql)
        except duckdb.InterruptException:
            return QueryError(
                f"Query stopped: it ran longer than {timeout_seconds:g} seconds."
            )
        # DuckDB raises TypeError when the text is not valid Unicode.
        except (duckdb.Error, TypeError) as error:
            return QueryError(str(error))
        finally:
            # Wait for the timer, so it can never touch a closed connection.
            timer.cancel()
            timer.join()


def _quoted(name: str) -> str:
    """Quote a table or column name, so any name is safe inside a query."""
    return '"' + name.replace('"', '""') + '"'


def read_text_columns(path: Path) -> tuple[TextColumn, ...]:
    """Find each text column with few different values, such as a status code.

    Nulls do not count as a value. A column with more than MAX_TEXT_VALUES
    different values, such as a name, is left out.
    """
    found: list[TextColumn] = []
    with duckdb.connect(str(path), read_only=True) as connection:
        names = connection.execute(
            "SELECT table_name, column_name FROM duckdb_columns() "
            "WHERE NOT internal AND data_type = 'VARCHAR' "
            "ORDER BY table_name, column_index"
        ).fetchall()
        for table, column in names:
            # One value more than the limit is enough to see that there are too many.
            name = _quoted(column)
            rows = connection.execute(
                f"SELECT DISTINCT {name} FROM {_quoted(table)} "
                f"WHERE {name} IS NOT NULL ORDER BY {name} LIMIT {MAX_TEXT_VALUES + 1}"
            ).fetchall()
            if 0 < len(rows) <= MAX_TEXT_VALUES:
                values = tuple(row[0] for row in rows)
                found.append(TextColumn(table, column, values))
    return tuple(found)
