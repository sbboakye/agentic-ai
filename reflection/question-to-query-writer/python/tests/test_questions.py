from collections import Counter
from pathlib import Path

import pytest

from eval.questions import QUESTIONS, Question
from q2q.databases.duckdb_file import open_duckdb_file
from q2q.domain import QueryResult, Sql
from q2q.grade import same_result


@pytest.mark.parametrize("question", QUESTIONS, ids=lambda question: question.id)
def test_reference_query_gives_the_expected_answer(
    shop: Path, question: Question
) -> None:
    result = open_duckdb_file(shop).run_query(Sql(question.reference_sql))
    assert isinstance(result, QueryResult), result
    assert same_result(question.expected, result.rows, question.ordered), result.rows


def test_there_are_20_questions_with_unique_ids() -> None:
    assert len({question.id for question in QUESTIONS}) == len(QUESTIONS) == 20


def test_question_types_match_the_plan() -> None:
    assert Counter(question.kind for question in QUESTIONS) == {
        "control": 4,
        "loud": 5,
        "visible": 5,
        "silent": 6,
    }


def test_five_questions_are_held_out() -> None:
    held_out = {question.id for question in QUESTIONS if question.held_out}
    assert held_out == {"C4", "L5", "V5", "S3", "S6"}
