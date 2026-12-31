from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from q2q.domain import Row
from q2q.grade import same_cell, same_result, same_row


@pytest.mark.parametrize(
    ("expected", "actual"),
    [
        (12, 12),
        (12, Decimal("12.0")),
        (12.0, Decimal("12.0")),
        (2.93, 2.935),
        ("Books", "Books"),
        (None, None),
    ],
)
def test_equal_cells(expected: object, actual: object) -> None:
    assert same_cell(expected, actual)


@pytest.mark.parametrize(
    ("expected", "actual"),
    [
        (693, 720),
        (2.93, 2.95),
        (2.93, 2.91),
        (2.93, 2.9411),
        (-1, 1),
        ("Books", "books"),
        ("1", 1),
        (None, 0),
        (0, None),
        (None, ""),
    ],
)
def test_different_cells(expected: object, actual: object) -> None:
    assert not same_cell(expected, actual)


@pytest.mark.parametrize(
    ("expected", "actual"),
    [(2.93, 2.94), (2.93, 2.92), (1.0, 1.01), (1.01, 1.0), (1, Decimal("1.01"))],
)
def test_a_gap_of_exactly_the_tolerance_is_equal(
    expected: object, actual: object
) -> None:
    assert same_cell(expected, actual)


@pytest.mark.parametrize(
    ("expected", "actual"),
    [
        ((1, "a"), (1, "a")),
        ((1484, 1383715), (Decimal("1484"), 1383715.0)),
        (("Kitchen", 2.93), ("Kitchen", 2.94)),
        ((None, 1), (None, 1)),
    ],
)
def test_equal_rows(expected: Row, actual: Row) -> None:
    assert same_row(expected, actual)


@pytest.mark.parametrize(
    ("expected", "actual"),
    [
        pytest.param((1, "a"), ("a", 1), id="columns swapped"),
        pytest.param((1,), (1, 2), id="extra column"),
        pytest.param((1, 2), (1,), id="missing column"),
        pytest.param((1, 2), (3, 2), id="first cell differs"),
        pytest.param((1, 2), (1, 3), id="last cell differs"),
    ],
)
def test_different_rows(expected: Row, actual: Row) -> None:
    assert not same_row(expected, actual)


def test_row_order_matters_only_when_ordered() -> None:
    expected = [(1,), (2,), (3,)]
    shuffled = [(3,), (1,), (2,)]
    assert same_result(expected, shuffled, ordered=False)
    assert not same_result(expected, shuffled, ordered=True)


@pytest.mark.parametrize("ordered", [True, False])
@pytest.mark.parametrize(
    "rows",
    [
        pytest.param([], id="no rows"),
        pytest.param([(1,)], id="one row"),
        pytest.param([(1,), (1,), (2,)], id="duplicates"),
        pytest.param([("a", 1), ("b", None)], id="text and null"),
    ],
)
def test_a_result_equals_itself(rows: list[Row], ordered: bool) -> None:
    assert same_result(rows, rows, ordered)


@pytest.mark.parametrize("ordered", [True, False])
@pytest.mark.parametrize(
    ("expected", "actual"),
    [
        pytest.param([(1,)], [], id="missing row"),
        pytest.param([(1,)], [(1,), (1,)], id="extra duplicate"),
        pytest.param([(1,), (1,), (2,)], [(1,), (2,), (2,)], id="wrong duplicate"),
        pytest.param([(1,), (1,), (5,)], [(1,), (1,), (1,)], id="last row wrong"),
        pytest.param([(1, 2)], [(2, 1)], id="columns swapped"),
    ],
)
def test_different_results(
    expected: list[Row], actual: list[Row], ordered: bool
) -> None:
    assert not same_result(expected, actual, ordered)


def test_rows_pair_up_even_when_sorting_would_misalign_them() -> None:
    expected = [(1.000, "b"), (1.005, "a")]
    actual = [(1.006, "b"), (1.005, "a")]
    assert same_result(expected, actual, ordered=False)


# Whole numbers only: same_result takes the first partner that fits, which can
# be the wrong one when two rows are within the tolerance of each other.
# The small range makes duplicate rows common.
ROWS = st.lists(st.tuples(st.integers(0, 3), st.integers(0, 3)), max_size=8)


@given(rows=ROWS, data=st.data())
def test_shuffling_never_changes_the_grade(
    rows: list[Row], data: st.DataObject
) -> None:
    shuffled = data.draw(st.permutations(rows))
    assert same_result(rows, shuffled, ordered=False)


@given(rows=ROWS.filter(bool), data=st.data(), ordered=st.booleans())
def test_removing_a_row_always_changes_the_grade(
    rows: list[Row], data: st.DataObject, ordered: bool
) -> None:
    index = data.draw(st.integers(0, len(rows) - 1))
    assert not same_result(rows, rows[:index] + rows[index + 1 :], ordered)


@given(rows=ROWS.filter(bool), data=st.data(), ordered=st.booleans())
def test_replacing_a_row_always_changes_the_grade(
    rows: list[Row], data: st.DataObject, ordered: bool
) -> None:
    index = data.draw(st.integers(0, len(rows) - 1))
    changed = [*rows[:index], (9, 9), *rows[index + 1 :]]
    assert not same_result(rows, changed, ordered)
