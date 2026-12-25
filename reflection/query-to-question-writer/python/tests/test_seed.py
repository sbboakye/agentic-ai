from pathlib import Path

import duckdb
import pytest

SEED = Path(__file__).parent.parent / "sql" / "seed.sql"


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        ("customers", 200),
        ("products", 40),
        ("orders", 1200),
        ("order_items", 2400),
        ("payments", 1326),
    ],
)
def test_seed_creates_expected_row_counts(table: str, expected: int) -> None:
    with duckdb.connect(":memory:") as connection:
        connection.execute(SEED.read_text())
        row = connection.execute(f"SELECT count(*) FROM {table}").fetchone()
    assert row == (expected,)
