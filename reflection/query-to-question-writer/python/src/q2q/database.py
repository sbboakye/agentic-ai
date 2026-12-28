"""Effect: run one untrusted query safely."""

from pathlib import Path
from threading import Timer

import duckdb

from q2q.domain import QueryError, Rows

MAX_ROWS = 1000


def create_database(path: Path, seed_sql: str) -> None:
    """Create a new database file from our own seed script."""
    with duckdb.connect(str(path)) as connection:
        connection.execute(seed_sql)


def _run_select(
    connection: duckdb.DuckDBPyConnection, sql: str
) -> Rows | QueryError:
    statements = connection.extract_statements(sql)
    if len(statements) != 1:
        return QueryError(f"Send exactly one statement, not {len(statements)}.")
    statement = statements[0]
    if statement.type != duckdb.StatementType.SELECT:
        return QueryError(f"Only a SELECT is allowed, not {statement.type.name}.")
    cursor = connection.execute(statement)
    rows = tuple(tuple(row) for row in cursor.fetchmany(MAX_ROWS))
    return Rows(columns=tuple(column[0] for column in cursor.description or ()), rows=rows)


def run_query(path: Path, sql: str, timeout_seconds: float = 5) -> Rows | QueryError:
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
