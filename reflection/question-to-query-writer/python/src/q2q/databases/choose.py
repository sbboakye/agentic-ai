"""Effect: turn an address, such as sqlite:shop.sqlite, into a database.

To add a database, write its plug and add one line to OPENERS. Then add it to
OPENERS in tests/test_contract.py.
"""

from collections.abc import Callable
from pathlib import Path

import duckdb

from q2q.databases.duckdb_file import open_duckdb_file
from q2q.databases.gateway import open_sqlite
from q2q.databases.snowflake import open_snowflake
from q2q.domain import Database, OpenFailed

# Gets the part of the address after the kind. Each plug decides what it means.
type Opener = Callable[[str], Database | OpenFailed]


def file_opener(open_file: Callable[[Path], Database]) -> Opener:
    """For a database in one file: check the path, and that the file is readable."""

    def open_location(location: str) -> Database | OpenFailed:
        if not location:
            return OpenFailed("The address needs a path after the colon.")
        path = Path(location).expanduser()
        if not path.is_file():
            return OpenFailed(f"There is no file at {path}.")
        database = open_file(path)
        try:
            database.read_tables()
        except duckdb.Error as error:
            return OpenFailed(f"Cannot open {path}: {error}")
        return database

    return open_location


OPENERS: dict[str, Opener] = {
    "duckdb": file_opener(open_duckdb_file),
    "sqlite": file_opener(open_sqlite),
    "snowflake": open_snowflake,
}


def open_database(address: str) -> Database | OpenFailed:
    """Find the plug for the kind of database, and let it open the rest."""
    kind, _, location = address.partition(":")
    if kind not in OPENERS:
        known = ", ".join(sorted(OPENERS))
        return OpenFailed(f"Start the address with a known kind: {known}.")
    return OPENERS[kind](location)
