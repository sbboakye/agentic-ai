from pathlib import Path

from q2q.domain import (
    Attempt,
    Column,
    NotRun,
    QueryError,
    QueryResult,
    QuestionText,
    RunState,
    Sql,
    Table,
    TextColumn,
)
from q2q.prompts import (
    SCHEMA_NOTES,
    SHOP,
    brief,
    draft_prompt,
    review_message,
    review_prompt,
)

# The prompts that the experiment used. FINDINGS.md depends on them.
GOLDEN = Path(__file__).parent / "golden"


def test_review_prompt_asks_for_the_critique_first() -> None:
    prompt = review_prompt(SHOP)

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

    assert "CMP" not in draft_prompt(SHOP)
    assert draft_prompt(SHOP, text_columns) == (
        f"{draft_prompt(SHOP)}\nText columns with few different values:\n"
        "orders.status: 'CMP', 'SHP'\n"
    )


def test_the_shop_prompts_never_change() -> None:
    text_columns = (TextColumn("orders", "status", ("CMP", "SHP")),)

    for name, prompt in (
        ("draft", draft_prompt(SHOP)),
        ("draft_with_values", draft_prompt(SHOP, text_columns)),
        ("review", review_prompt(SHOP)),
    ):
        assert prompt == (GOLDEN / f"{name}.txt").read_text(encoding="utf-8")


def test_a_briefing_lists_the_tables_and_the_rules() -> None:
    tables = (Table("visits", (Column("id", "BIGINT"), Column("day", "DATE"))),)

    assert brief("DuckDB", tables, "\nCount each visit once.\n\n").notes == (
        "Database: DuckDB.\n\n"
        "visits(id BIGINT, day DATE)\n\n"
        "Rules:\nCount each visit once.\n"
    )


def test_a_briefing_without_rules_has_no_rules_heading() -> None:
    tables = (Table("visits", (Column("id", "BIGINT"),)),)

    for rules in ("", " \n"):
        notes = brief("DuckDB", tables, rules).notes
        assert notes == "Database: DuckDB.\n\nvisits(id BIGINT)\n"


def test_other_databases_hear_nothing_about_the_shop() -> None:
    briefing = brief("Snowflake", (Table("visits", (Column("id", "INT"),)),), "")

    for prompt in (draft_prompt(briefing), review_prompt(briefing)):
        assert "Snowflake" in prompt
        assert "visits(id INT)" in prompt
        for word in ("DuckDB", "customer", "orders"):
            assert word not in prompt
