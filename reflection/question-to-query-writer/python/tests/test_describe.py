from datetime import date
from decimal import Decimal

import pytest

from q2q.describe import describe, describe_cell
from q2q.domain import NotRun, Observation, QueryError, QueryResult, Rows, TextColumn

TEXT_COLUMNS = (
    TextColumn("orders", "status", ("CMP", "SHP")),
    TextColumn("payments", "method", ("card",)),
)
LISTED = (
    "\n\nText columns with few different values:\n"
    "orders.status: 'CMP', 'SHP'\n"
    "payments.method: 'card'"
)


def test_no_feedback_gives_no_text() -> None:
    assert describe(NotRun()) == ""


def test_an_error_keeps_the_message_of_the_database_unchanged() -> None:
    message = 'Binder Error: Column "state" not found\n\nLINE 1: SELECT state'

    assert describe(QueryError(message)) == f"Error:\n{message}"


def test_a_single_zero_is_stated_without_a_judgement() -> None:
    assert describe(QueryResult(("orders",), ((0,),))) == "Columns: orders\nRows returned: 1\n0"


def test_an_empty_result_still_shows_the_columns() -> None:
    assert describe(QueryResult(("month", "orders"), ())) == (
        "Columns: month | orders\nRows returned: 0"
    )


def test_rows_keep_their_order_and_their_columns() -> None:
    result = QueryResult(("category", "units"), (("Toys", 7), ("Books", None)))

    assert describe(result) == (
        "Columns: category | units\nRows returned: 2\n'Toys' | 7\n'Books' | NULL"
    )


def test_ten_rows_are_all_shown() -> None:
    lines = describe(QueryResult(("n",), tuple((n,) for n in range(10)))).split("\n")

    assert lines == ["Columns: n", "Rows returned: 10", *[str(n) for n in range(10)]]


def test_a_long_result_shows_ten_rows_and_the_full_count() -> None:
    lines = describe(QueryResult(("n",), tuple((n,) for n in range(11)))).split("\n")

    assert lines == [
        "Columns: n",
        "Rows returned: 11",
        "First 10 rows:",
        *[str(n) for n in range(10)],
    ]


@pytest.mark.parametrize(
    ("cell", "text"),
    [
        (None, "NULL"),
        ("NULL", "'NULL'"),
        ("", "''"),
        ("2025-01-01", "'2025-01-01'"),
        (date(2025, 1, 1), "2025-01-01"),
        (Decimal("12.50"), "12.50"),
        (True, "True"),
    ],
)
def test_cells(cell: object, text: str) -> None:
    assert describe_cell(cell) == text


@pytest.mark.parametrize(
    "rows",
    [
        (),
        ((0,),),
        ((None,),),
        ((0, None), (Decimal("0.00"), 0.0)),
    ],
)
def test_a_result_that_found_nothing_lists_the_text_columns(
    rows: Rows,
) -> None:
    result = QueryResult(("n",), rows)

    assert describe(result, TEXT_COLUMNS) == describe(result) + LISTED


@pytest.mark.parametrize(
    "observation",
    [
        NotRun(),
        QueryError("Binder Error"),
        QueryResult(("n",), ((693,),)),
        QueryResult(("category", "units"), (("Toys", 0),)),
        QueryResult(("n",), ((0,), (3,))),
        QueryResult(("any_left",), ((False,),)),
        QueryResult(("name",), (("",),)),
    ],
)
def test_any_other_result_does_not_list_them(observation: Observation) -> None:
    assert describe(observation, TEXT_COLUMNS) == describe(observation)
