import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from q2q.databases.choose import open_database
from q2q.databases.duckdb_file import create_database
from q2q.domain import Database, OpenFailed

SEED = "CREATE TABLE a (n INTEGER)"


def test_opens_each_kind(tmp_path: Path) -> None:
    create_database(tmp_path / "a.duckdb", SEED)
    with closing(sqlite3.connect(tmp_path / "a.sqlite")) as connection:
        connection.executescript(SEED)

    for kind in ("duckdb", "sqlite"):
        database = open_database(f"{kind}:{tmp_path / 'a'}.{kind}")
        assert isinstance(database, Database), database
        assert [table.name for table in database.read_tables()] == ["a"]


@pytest.mark.parametrize("address", ["oracle:x", "shop.sqlite", ""])
def test_an_unknown_kind_lists_the_known_ones(address: str) -> None:
    result = open_database(address)
    assert isinstance(result, OpenFailed)
    assert "duckdb, snowflake, sqlite" in result.message


def test_a_path_is_needed() -> None:
    result = open_database("sqlite:")
    assert isinstance(result, OpenFailed)
    assert "path" in result.message


@pytest.mark.parametrize("kind", ["duckdb", "sqlite"])
def test_a_missing_file_is_a_value_and_is_not_created(
    kind: str, tmp_path: Path
) -> None:
    path = tmp_path / f"missing.{kind}"
    result = open_database(f"{kind}:{path}")
    assert isinstance(result, OpenFailed)
    assert path.name in result.message
    assert not path.exists()


@pytest.mark.parametrize("kind", ["duckdb", "sqlite"])
def test_a_file_that_is_not_a_database_is_a_value(kind: str, tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("just some notes " * 500)
    result = open_database(f"{kind}:{path}")
    assert isinstance(result, OpenFailed)
    assert "not a" in result.message
