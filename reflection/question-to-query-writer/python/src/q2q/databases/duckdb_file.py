"""Effect: the plug for a DuckDB file."""

from pathlib import Path

import duckdb

from q2q.databases.duckdb_shared import TIMEOUT_SECONDS, make_database
from q2q.domain import Database


def create_database(path: Path, seed_sql: str) -> None:
    """Create a new database file from our own seed script."""
    with duckdb.connect(str(path)) as connection:
        connection.execute(seed_sql)


def open_duckdb_file(
    path: Path, timeout_seconds: float = TIMEOUT_SECONDS
) -> Database:
    """Use a DuckDB file. Each call opens its own read-only connection."""

    def connect() -> duckdb.DuckDBPyConnection:
        return duckdb.connect(
            str(path),
            read_only=True,
            config={
                "enable_external_access": "false",
                "lock_configuration": "true",
                "memory_limit": "1GB",
            },
        )

    return make_database(connect, timeout_seconds)
