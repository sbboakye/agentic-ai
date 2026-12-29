from q2q.domain import Attempt, NotRun, RunState
from q2q.prompts import SCHEMA_NOTES, review_message, review_prompt


def test_review_prompt_asks_for_the_critique_first() -> None:
    prompt = review_prompt()

    assert prompt.index("1. critique") < prompt.index("2. verdict") < prompt.index("3. sql")
    assert SCHEMA_NOTES in prompt


def test_review_message_shows_the_question_and_every_attempt_in_order() -> None:
    state = RunState(
        "How many?",
        (
            Attempt("SELECT 1", NotRun(), "Wrong table"),
            Attempt("SELECT 2", NotRun()),
        ),
    )

    assert review_message(state) == (
        "Question: How many?\n\n"
        "Query 1:\nSELECT 1\n\n"
        "Critique of query 1:\nWrong table\n\n"
        "Query 2:\nSELECT 2"
    )
