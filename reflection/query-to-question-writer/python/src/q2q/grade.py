from collections.abc import Sequence
from decimal import Decimal

type Row = tuple[object, ...]

TOLERANCE = 0.01


def same_cell(expected: object, actual: object) -> bool:
    if isinstance(expected, (int, float, Decimal)) and isinstance(actual, (int, float, Decimal)):
        expected_float = float(expected)
        actual_float = float(actual)
        return round(abs(expected_float - actual_float), 6) <= TOLERANCE
    return expected == actual

def same_row(expected: Row, actual: Row) -> bool:
    if len(expected) != len(actual):
        return False
    return all(same_cell(x, y) for x, y in zip(expected, actual))

def same_result(
    expected: Sequence[Row], actual: Sequence[Row], ordered: bool
) -> bool:
    if len(expected) != len(actual):
        return False
    if ordered:
        return all(same_row(x, y) for x, y in zip(expected, actual))

    remaining = list(actual)
    for row in expected:
        for index, candidate in enumerate(remaining):
            if same_row(row, candidate):
                remaining.pop(index)
                break
        else:
            return False
    return True
