import json
from collections.abc import Callable
from pathlib import Path

import anthropic
import httpx2
import pytest

from eval.questions import QUESTIONS, Question
from q2q.cli import evaluate, practice_questions, run_draft, run_drafts
from q2q.database import run_query
from q2q.domain import ModelFailed, Observation, Usage
from q2q.report import DraftRun

COST = Usage(input_tokens=100, output_tokens=10, seconds=1.0)
C1 = QUESTIONS[0]


@pytest.fixture
def observe(shop: Path) -> Callable[[str], Observation]:
    return lambda sql: run_query(shop, sql)


def test_a_right_query_is_correct(observe: Callable[[str], Observation]) -> None:
    run = run_draft(C1, lambda question: (C1.reference_sql, COST), observe)
    assert run == DraftRun("C1", "control", "correct", C1.reference_sql, "", COST)


def test_a_wrong_query_shows_what_it_returned(
    observe: Callable[[str], Observation],
) -> None:
    sql = "SELECT count(*) FROM customers"
    run = run_draft(C1, lambda question: (sql, COST), observe)
    assert run.outcome == "wrong"
    assert run.detail == "1 row: ((200,),)"


def test_a_failing_query_shows_the_database_message(
    observe: Callable[[str], Observation],
) -> None:
    run = run_draft(C1, lambda question: ("SELECT nope", COST), observe)
    assert run.outcome == "query_error"
    assert "nope" in run.detail


def test_a_failed_model_call_is_not_run_against_the_database() -> None:
    def never(sql: str) -> Observation:
        raise AssertionError("must not run")

    run = run_draft(C1, lambda question: (ModelFailed("refused"), COST), never)
    assert (run.outcome, run.sql, run.detail) == ("model_failed", None, "refused")


def test_the_model_sees_only_the_question_text(
    observe: Callable[[str], Observation],
) -> None:
    seen: list[str] = []

    def ask(question: str) -> tuple[str, Usage]:
        seen.append(question)
        return "SELECT 1", COST

    run_draft(C1, ask, observe)
    assert seen == [C1.text]


def test_practice_questions_leave_out_the_held_out_ones() -> None:
    practice = practice_questions(QUESTIONS)
    assert len(practice) == 15
    assert not any(question.held_out for question in practice)


def test_each_result_is_saved_before_the_next_call(
    tmp_path: Path, observe: Callable[[str], Observation]
) -> None:
    path = tmp_path / "runs.jsonl"
    saved_before_call: list[int] = []

    def ask(question: str) -> tuple[str, Usage]:
        lines = path.read_text().splitlines() if path.exists() else []
        saved_before_call.append(len(lines))
        return "SELECT 192", COST

    questions: tuple[Question, ...] = QUESTIONS[:3]
    runs = run_drafts(questions, ask, observe, path)
    assert saved_before_call == [0, 1, 2]
    records = [json.loads(line) for line in path.read_text().splitlines()]
    assert [record["question_id"] for record in records] == ["C1", "C2", "C3"]
    assert records[0]["outcome"] == "correct"
    assert records[0]["usage"]["input_tokens"] == 100
    assert len(runs) == 3


def test_evaluate_asks_each_practice_question_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked: list[str] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        asked.append(json.loads(request.content)["messages"][0]["content"])
        body = {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "fake",
            "content": [{"type": "text", "text": '{"sql": "SELECT 192"}'}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 100, "output_tokens": 10},
        }
        return httpx2.Response(200, json=body)

    fake = anthropic.Anthropic(
        api_key="fake",
        http_client=anthropic.DefaultHttpxClient(
            transport=httpx2.MockTransport(answer)
        ),
    )
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", lambda: fake)
    monkeypatch.setattr("q2q.cli.RESULTS", tmp_path)

    evaluate()

    assert asked == [question.text for question in practice_questions(QUESTIONS)]
    [saved] = tmp_path.glob("drafts-*.jsonl")
    assert len(saved.read_text().splitlines()) == 15
    assert "Correct: 1 of 15 (7%)" in capsys.readouterr().out
