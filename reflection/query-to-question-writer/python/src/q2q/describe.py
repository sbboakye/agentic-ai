"""Pure: turn the result of a query into feedback text for the model.

State facts only. Never say that a result is wrong, and never put an expected
answer here. In real use, nobody knows the right answer in advance.
"""

from q2q.domain import (
    NotRun,
    Observation,
    QueryError,
    QueryResult,
    Row,
    Rows,
    TextColumn,
)

ROWS_SHOWN = 10


def describe_cell(cell: object) -> str:
    """Quote text, so the model can tell the text '2025-01-01' from a real date."""
    if cell is None:
        return "NULL"
    if isinstance(cell, str):
        return repr(cell)
    return str(cell)


def describe_row(row: Row) -> str:
    return " | ".join(describe_cell(cell) for cell in row)


def is_zero_or_null(cell: object) -> bool:
    # False equals 0 in Python, but it is a real answer and not a count of nothing.
    return cell is None or (cell == 0 and not isinstance(cell, bool))


def found_nothing(rows: Rows) -> bool:
    """True if there are no rows, or if every cell is zero or null."""
    return all(is_zero_or_null(cell) for row in rows for cell in row)


def describe_text_column(text_column: TextColumn) -> str:
    values = ", ".join(repr(value) for value in text_column.values)
    return f"{text_column.table}.{text_column.column}: {values}"


def describe_text_columns(text_columns: tuple[TextColumn, ...]) -> str:
    lines = ["Text columns with few different values:"]
    for text_column in text_columns:
        lines.append(describe_text_column(text_column))
    return "\n".join(lines)


def describe(
    observation: Observation,
    text_columns: tuple[TextColumn, ...] = (),
    rows_shown: int = ROWS_SHOWN,
) -> str:
    """Describe a result. If it found nothing, also list the values in the data."""
    match observation:
        case NotRun():
            return ""
        case QueryError(message=message):
            return f"Error:\n{message}"
        case QueryResult(columns=columns, rows=rows):
            lines = [f"Columns: {' | '.join(columns)}", f"Rows returned: {len(rows)}"]
            if len(rows) > rows_shown:
                lines.append(f"First {rows_shown} rows:")
            for row in rows[:rows_shown]:
                lines.append(describe_row(row))
            if text_columns and found_nothing(rows):
                lines.append("")
                lines.append(describe_text_columns(text_columns))
            return "\n".join(lines)
