"""Effect: the plug for databases that DuckDB can attach.

DuckDB attaches the other database as read-only, so the model always writes
DuckDB's SQL. Only SQLite is connected so far.
"""

from pathlib import Path

import duckdb

from q2q.databases.duckdb_shared import TIMEOUT_SECONDS, make_database
from q2q.domain import Database


def _attach_sqlite(connection: duckdb.DuckDBPyConnection, path: Path) -> None:
    """Attach the file, then lock the connection. The order matters.

    An attach fails once external access is blocked.
    """
    escaped = str(path).replace("'", "''")
    connection.execute("INSTALL sqlite")  # downloads it the first time only
    connection.execute("LOAD sqlite")
    connection.execute(f"ATTACH '{escaped}' AS source (TYPE sqlite, READ_ONLY)")
    connection.execute("USE source")
    connection.execute("SET enable_external_access = false")
    connection.execute("SET lock_configuration = true")


def open_sqlite(path: Path, timeout_seconds: float = TIMEOUT_SECONDS) -> Database:
    """Use a SQLite file. Each call opens its own read-only connection."""

    def connect() -> duckdb.DuckDBPyConnection:
        connection = duckdb.connect(config={"memory_limit": "1GB"})
        try:
            _attach_sqlite(connection, path)
        except BaseException:
            connection.close()
            raise
        return connection

    return make_database(connect, timeout_seconds)
