from q2q.domain import (
    Attempt,
    NotRun,
    QueryError,
    QueryResult,
    QuestionText,
    RunState,
    Sql,
    TextColumn,
)
from q2q.prompts import SCHEMA_NOTES, draft_prompt, review_message, review_prompt


def test_review_prompt_asks_for_the_critique_first() -> None:
    prompt = review_prompt()

    assert prompt.index("1. critique") < prompt.index("2. verdict") < prompt.index("3. sql")
    assert SCHEMA_NOTES in prompt


def test_review_message_shows_the_question_and_every_attempt_in_order() -> None:
    state = RunState(
        QuestionText("How many?"),
        (
            Attempt(Sql("SELECT 1"), NotRun(), "Wrong table"),
            Attempt(Sql("SELECT 2"), NotRun()),
        ),
    )

    assert review_message(state) == (
        "Question: How many?\n\n"
        "Query 1:\nSELECT 1\n\n"
        "Critique of query 1:\nWrong table\n\n"
        "Query 2:\nSELECT 2"
    )


def test_review_message_shows_each_result_between_its_query_and_its_critique() -> None:
    state = RunState(
        QuestionText("How many?"),
        (
            Attempt(Sql("SELECT x"), QueryError("x not found"), "Wrong column"),
            Attempt(Sql("SELECT 0 AS n"), QueryResult(("n",), ((0,),))),
        ),
    )
    text_columns = (TextColumn("orders", "status", ("CMP", "SHP")),)

    assert review_message(state, text_columns) == (
        "Question: How many?\n\n"
        "Query 1:\nSELECT x\n\n"
        "Result of query 1:\nError:\nx not found\n\n"
        "Critique of query 1:\nWrong column\n\n"
        "Query 2:\nSELECT 0 AS n\n\n"
        "Result of query 2:\nColumns: n\nRows returned: 1\n0\n\n"
        "Text columns with few different values:\norders.status: 'CMP', 'SHP'"
    )


def test_text_columns_do_not_change_the_message_of_version_b() -> None:
    state = RunState(QuestionText("How many?"), (Attempt(Sql("SELECT 1"), NotRun()),))
    text_columns = (TextColumn("orders", "status", ("CMP",)),)

    assert review_message(state, text_columns) == review_message(state)


def test_only_version_d_lists_the_values_in_the_first_prompt() -> None:
    text_columns = (TextColumn("orders", "status", ("CMP", "SHP")),)

    assert "CMP" not in draft_prompt()
    assert draft_prompt(text_columns) == (
        f"{draft_prompt()}\nText columns with few different values:\n"
        "orders.status: 'CMP', 'SHP'\n"
    )
