"""Effect: the plug for Snowflake.

The real protection is a Snowflake role that can only read. The check in
`refusal` is a second layer, because a query comes from a model.
"""

import logging
import os
from collections.abc import Callable
from contextlib import closing
from math import ceil

import snowflake.connector
import sqlglot
from snowflake.connector import SnowflakeConnection
from snowflake.connector.errors import Error, ProgrammingError
from sqlglot import exp
from sqlglot.errors import SqlglotError

from q2q.databases.common import (
    MAX_ROWS,
    MAX_TEXT_VALUES,
    group_columns,
    text_values_query,
)
from q2q.domain import (
    Database,
    OpenFailed,
    QueryError,
    QueryResult,
    Sql,
    Table,
    TextColumn,
)

# Snowflake counts waiting time too, and a sleeping warehouse needs time to start.
TIMEOUT_SECONDS = 60.0
# Snowflake's error numbers for a query that was canceled or ran out of time.
STOPPED = (604, 630)

ACCOUNT, USER, ROLE, WAREHOUSE, TOKEN = SETTINGS = (
    "SNOWFLAKE_ACCOUNT",
    "SNOWFLAKE_USER",
    "SNOWFLAKE_ROLE",
    "SNOWFLAKE_WAREHOUSE",
    "SNOWFLAKE_TOKEN",
)

COLUMNS_QUERY = """
SELECT table_name, column_name, data_type
FROM information_schema.columns
WHERE table_schema = current_schema()
ORDER BY table_name, ordinal_position
"""

type Connect = Callable[[], SnowflakeConnection]

# sqlglot logs a warning for statements that it only partly knows. We refuse those.
logging.getLogger("sqlglot").setLevel(logging.ERROR)


def _calls_system_function(statement: exp.Query) -> bool:
    for call in statement.find_all(exp.Anonymous):
        if call.name.upper().startswith("SYSTEM$"):
            return True
    return False


def refusal(sql: Sql) -> QueryError | None:
    """Say why a query must not run. None means that it may run."""
    try:
        parsed = sqlglot.parse(sql, read="snowflake")
    except SqlglotError as error:
        return QueryError(f"The query could not be read: {error}")
    statements = [statement for statement in parsed if statement is not None]
    if len(statements) != 1:
        return QueryError(f"Send exactly one statement, not {len(statements)}.")
    [statement] = statements
    if not isinstance(statement, exp.Query):
        return QueryError("Only a SELECT is allowed.")
    if _calls_system_function(statement):
        return QueryError("Functions that start with SYSTEM$ are not allowed.")
    return None


def run_query(
    connect: Connect, sql: Sql, timeout_seconds: float
) -> QueryResult | QueryError:
    """Run one SELECT. A bad query returns a QueryError and never raises.

    A lost connection still raises, because the model did not cause it.
    """
    refused = refusal(sql)
    if refused is not None:
        return refused
    with closing(connect()) as connection:
        cursor = connection.cursor()
        try:
            cursor.execute(sql, timeout=ceil(timeout_seconds))
            rows = tuple(tuple(row) for row in cursor.fetchmany(MAX_ROWS))
        except ProgrammingError as error:
            if error.errno in STOPPED:
                return QueryError(
                    f"Query stopped: it ran longer than {timeout_seconds:g} seconds."
                )
            return QueryError(str(error))
        columns = tuple(column.name for column in cursor.description or ())
        return QueryResult(columns=columns, rows=rows)


def read_tables(connect: Connect) -> tuple[Table, ...]:
    with closing(connect()) as connection:
        cursor = connection.cursor().execute(COLUMNS_QUERY)
        assert cursor is not None  # only a cursor in another mode returns None
        return group_columns(cursor.fetchall())


def read_text_columns(
    connect: Connect, timeout_seconds: float
) -> tuple[TextColumn, ...]:
    """Find each text column with few different values.

    This runs one query per text column, and Snowflake charges for each. A column
    that takes too long or cannot be read is left out.
    """
    found: list[TextColumn] = []
    tables = read_tables(connect)
    with closing(connect()) as connection:
        cursor = connection.cursor()
        for table in tables:
            for column in table.columns:
                if column.type != "TEXT":
                    continue
                query = text_values_query(table.name, column.name)
                try:
                    cursor.execute(query, timeout=ceil(timeout_seconds))
                    rows = cursor.fetchall()
                except ProgrammingError:
                    continue
                if 0 < len(rows) <= MAX_TEXT_VALUES:
                    values = tuple(str(row[0]) for row in rows)
                    found.append(TextColumn(table.name, column.name, values))
    return tuple(found)


def snowflake_database(connect: Connect, timeout_seconds: float) -> Database:
    """Build the functions of the contract from one way to connect."""

    def tables() -> tuple[Table, ...]:
        return read_tables(connect)

    def text_columns() -> tuple[TextColumn, ...]:
        return read_text_columns(connect, timeout_seconds)

    def query(sql: Sql) -> QueryResult | QueryError:
        return run_query(connect, sql, timeout_seconds)

    return Database("Snowflake", tables, text_columns, query)


def open_snowflake(
    location: str, timeout_seconds: float = TIMEOUT_SECONDS
) -> Database | OpenFailed:
    """Open DATABASE.SCHEMA with the settings in .env, and read its tables once."""
    parts = location.split(".")
    if len(parts) != 2 or not all(parts):
        return OpenFailed("Write the address as snowflake:DATABASE.SCHEMA.")
    database_name, schema = parts
    settings = {name: os.environ.get(name, "") for name in SETTINGS}
    missing = [name for name in SETTINGS if not settings[name]]
    if missing:
        return OpenFailed(f"Add these settings to .env: {', '.join(missing)}.")

    def connect() -> SnowflakeConnection:
        connection = snowflake.connector.connect(
            account=settings[ACCOUNT],
            user=settings[USER],
            role=settings[ROLE],
            warehouse=settings[WAREHOUSE],
            authenticator="PROGRAMMATIC_ACCESS_TOKEN",
            token=settings[TOKEN],
            database=database_name,
            schema=schema,
        )
        try:
            # Otherwise Snowflake adds the rights of every other role of the user.
            connection.cursor().execute("USE SECONDARY ROLES NONE")
        except BaseException:
            connection.close()
            raise
        return connection

    database = snowflake_database(connect, timeout_seconds)
    try:
        database.read_tables()
    except Error as error:
        message = str(error).replace(settings[TOKEN], "(hidden)")
        return OpenFailed(f"Cannot open Snowflake: {message}")
    return database
