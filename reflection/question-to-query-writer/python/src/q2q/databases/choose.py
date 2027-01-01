"""Effect: turn an address, such as sqlite:shop.sqlite, into a database.

To add a database, write its plug and add one line to OPENERS. Then add it to
OPENERS in tests/test_contract.py.
"""

from collections.abc import Callable
from pathlib import Path

import duckdb

from q2q.databases.duckdb_file import open_duckdb_file
from q2q.databases.gateway import open_sqlite
from q2q.domain import Database, OpenFailed

OPENERS: dict[str, Callable[[Path], Database]] = {
    "duckdb": open_duckdb_file,
    "sqlite": open_sqlite,
}


def open_database(address: str) -> Database | OpenFailed:
    """Open a database, and read its tables once to prove that it works."""
    kind, _, location = address.partition(":")
    if kind not in OPENERS or ":" not in address:
        known = ", ".join(sorted(OPENERS))
        return OpenFailed(f"Start the address with a known kind: {known}.")
    if not location:
        return OpenFailed(f"The address needs a path, such as {kind}:my-file.")
    path = Path(location).expanduser()
    if not path.is_file():
        return OpenFailed(f"There is no file at {path}.")
    database = OPENERS[kind](path)
    try:
        database.read_tables()
    except duckdb.Error as error:
        return OpenFailed(f"Cannot open {path}: {error}")
    return database
