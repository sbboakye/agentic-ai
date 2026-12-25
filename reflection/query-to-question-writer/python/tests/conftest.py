from pathlib import Path

import duckdb
import pytest

SEED = Path(__file__).parent.parent / "sql" / "seed.sql"


@pytest.fixture(scope="session")
def shop(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A database file holding the practice data."""
    path = tmp_path_factory.mktemp("db") / "shop.duckdb"
    with duckdb.connect(str(path)) as connection:
        connection.execute(SEED.read_text())
    return path
