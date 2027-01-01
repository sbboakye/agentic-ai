"""Pure: the limits and helpers that every plug shares."""

from collections.abc import Iterable

from q2q.domain import Column, Table

MAX_ROWS = 1000
MAX_TEXT_VALUES = 20


def quoted(name: str) -> str:
    """Quote a table or column name, so any name is safe inside a query."""
    return '"' + name.replace('"', '""') + '"'


def text_values_query(table: str, column: str) -> str:
    """Ask for one value more than the limit, which shows that there are too many."""
    name = quoted(column)
    return (
        f"SELECT DISTINCT {name} FROM {quoted(table)} WHERE {name} IS NOT NULL "
        f"ORDER BY {name} LIMIT {MAX_TEXT_VALUES + 1}"
    )


def group_columns(rows: Iterable[tuple[str, str, str]]) -> tuple[Table, ...]:
    """Turn rows of table, column and type into tables. The order stays the same."""
    columns: dict[str, list[Column]] = {}
    for table, name, data_type in rows:
        columns.setdefault(table, []).append(Column(name, data_type))
    return tuple(Table(table, tuple(found)) for table, found in columns.items())
