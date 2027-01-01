import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import anthropic
import fakesnow
import httpx2
import pytest
import snowflake.connector

from eval.questions import QUESTIONS, Question
from q2q.cli import (
    ask_question,
    evaluate,
    practice_questions,
    report,
    run_draft,
    run_drafts,
    run_reviewed,
    save,
)
from q2q.databases.duckdb_file import open_duckdb_file
from q2q.domain import (
    AskDraft,
    AskReview,
    Attempt,
    ModelFailed,
    ModelResult,
    NotRun,
    Observation,
    Observe,
    QueryResult,
    QuestionText,
    Review,
    RunState,
    Sql,
    Usage,
)
from q2q.measure import Tools, no_feedback
from q2q.prompts import SHOP, draft_prompt, review_prompt
from q2q.report import DraftRun, ReviewedRun

COST = Usage(input_tokens=100, output_tokens=10, seconds=1.0)
C1 = QUESTIONS[0]


@pytest.fixture
def observe(shop: Path) -> Observe:
    return open_duckdb_file(shop).run_query


def test_a_right_query_is_correct(observe: Observe) -> None:
    run = run_draft(C1, lambda question: (Sql(C1.reference_sql), COST), observe)
    assert run == DraftRun("C1", "control", "correct", Sql(C1.reference_sql), "", COST)


def test_a_wrong_query_shows_what_it_returned(
    observe: Observe,
) -> None:
    sql = Sql("SELECT count(*) FROM customers")
    run = run_draft(C1, lambda question: (sql, COST), observe)
    assert run.outcome == "wrong"
    assert run.detail == "1 row: ((200,),)"


def test_a_failing_query_shows_the_database_message(
    observe: Observe,
) -> None:
    run = run_draft(C1, lambda question: (Sql("SELECT nope"), COST), observe)
    assert run.outcome == "query_error"
    assert "nope" in run.detail


def test_a_failed_model_call_is_not_run_against_the_database() -> None:
    def never(sql: Sql) -> Observation:
        raise AssertionError("must not run")

    run = run_draft(C1, lambda question: (ModelFailed("refused"), COST), never)
    assert (run.outcome, run.sql, run.detail) == ("model_failed", None, "refused")


def test_the_model_sees_only_the_question_text(
    observe: Observe,
) -> None:
    seen: list[str] = []

    def ask(question: QuestionText) -> ModelResult[Sql]:
        seen.append(question)
        return Sql("SELECT 1"), COST

    run_draft(C1, ask, observe)
    assert seen == [C1.text]


def test_practice_questions_leave_out_the_held_out_ones() -> None:
    practice = practice_questions(QUESTIONS)
    assert len(practice) == 15
    assert not any(question.held_out for question in practice)


def test_each_result_is_saved_before_the_next_call(
    tmp_path: Path, observe: Observe
) -> None:
    path = tmp_path / "runs.json"
    saved_before_call: list[int] = []

    def ask(question: QuestionText) -> ModelResult[Sql]:
        saved = json.loads(path.read_text())["drafts"] if path.exists() else []
        saved_before_call.append(len(saved))
        return Sql("SELECT 192"), COST

    questions: tuple[Question, ...] = QUESTIONS[:3]
    runs = run_drafts(questions, ask, observe, path)
    assert saved_before_call == [0, 1, 2]
    records = json.loads(path.read_text())["drafts"]
    assert [record["question_id"] for record in records] == ["C1", "C2", "C3"]
    assert records[0]["outcome"] == "correct"
    assert records[0]["usage"]["input_tokens"] == 100
    assert len(runs) == 3


def test_a_crash_while_saving_keeps_the_earlier_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "runs.json"
    run = DraftRun("C1", "control", "correct", Sql("SELECT 1"), "", COST)
    save(path, "drafts", [run])

    def half_written(self: Path, text: str, encoding: str) -> int:
        with self.open("w", encoding=encoding) as file:
            file.write(text[: len(text) // 2])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", half_written)
    with pytest.raises(OSError, match="disk full"):
        save(path, "drafts", [run, run])

    assert len(json.loads(path.read_text())["drafts"]) == 1


def test_saved_results_are_laid_out_for_reading(tmp_path: Path) -> None:
    path = tmp_path / "runs.json"
    save(path, "drafts", [DraftRun("C1", "control", "wrong", Sql("SELECT 1"), "é", COST)])
    text = path.read_text(encoding="utf-8")
    assert text.startswith('{\n  "drafts": [\n    {\n      "question_id": "C1",\n')
    assert '"detail": "é"' in text


def test_results_with_dates_and_decimals_can_be_saved(tmp_path: Path) -> None:
    path = tmp_path / "runs.json"
    draft = DraftRun("C1", "control", "correct", Sql("SELECT 1"), "", COST)
    rows = QueryResult(("day", "amount"), ((date(2025, 1, 31), Decimal("12.50")),))
    save(
        path,
        "reviews",
        [ReviewedRun(draft, draft, "accepted", (Attempt(Sql("SELECT 1"), rows),))],
    )

    [record] = json.loads(path.read_text())["reviews"]
    assert record["attempts"][0]["observation"]["rows"] == [["2025-01-31", "12.50"]]


WRONG = Sql("SELECT count(*) FROM customers")


def tools_with(ask: AskDraft, ask_for_review: AskReview, observe: Observe) -> Tools:
    """Tools for one version. Only the full measurement uses `ask_with_values`."""
    return Tools(ask, ask, ask_for_review, observe)


def test_version_b_reviews_without_feedback_and_grades_draft_and_final(
    observe: Observe,
) -> None:
    seen: list[RunState] = []
    reviews = iter(
        [
            Review("Counts test customers", "revise", Sql(C1.reference_sql)),
            Review("Looks right", "accept", Sql(C1.reference_sql)),
        ]
    )

    def ask_for_review(state: RunState) -> tuple[Review, Usage]:
        seen.append(state)
        return next(reviews), COST

    tools = tools_with(lambda question: (WRONG, COST), ask_for_review, observe)
    run = run_reviewed(C1, tools, no_feedback)

    assert (run.draft.outcome, run.final.outcome) == ("wrong", "correct")
    assert run.stop == "accepted"
    assert [attempt.critique for attempt in run.attempts] == [
        "Counts test customers",
        "Looks right",
    ]
    # One draft and two reviews.
    assert run.draft.usage == COST
    assert run.final.usage == Usage(input_tokens=300, output_tokens=30, seconds=3.0)
    # The model never sees a result, even though the grader ran both queries.
    for state in seen:
        assert all(attempt.observation == NotRun() for attempt in state.attempts)


def test_a_failed_review_keeps_the_draft(
    observe: Observe,
) -> None:
    tools = tools_with(
        lambda question: (Sql(C1.reference_sql), COST),
        lambda state: (ModelFailed("refused"), COST),
        observe,
    )
    run = run_reviewed(C1, tools, no_feedback)
    assert run.stop == "model_failed"
    assert run.final.outcome == "correct"


def test_a_failed_draft_is_not_reviewed() -> None:
    def never(value: object) -> tuple[Review, Usage]:
        raise AssertionError("must not run")

    def never_run(sql: Sql) -> Observation:
        raise AssertionError("must not run")

    tools = tools_with(
        lambda question: (ModelFailed("refused"), COST), never, never_run
    )
    run = run_reviewed(C1, tools, never_run)
    assert (run.final.outcome, run.stop) == ("model_failed", "model_failed")
    assert run.final.usage == COST


type Answer = Callable[[dict[str, Any]], dict[str, str]]


def fake_client(answer: Answer) -> anthropic.Anthropic:
    """A real client on a fake network. `answer` turns a request into a reply."""

    def respond(request: httpx2.Request) -> httpx2.Response:
        text = json.dumps(answer(json.loads(request.content)))
        body = {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "fake",
            "content": [{"type": "text", "text": text}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 100, "output_tokens": 10},
        }
        return httpx2.Response(200, json=body)

    return anthropic.Anthropic(
        api_key="fake",
        http_client=anthropic.DefaultHttpxClient(
            transport=httpx2.MockTransport(respond)
        ),
    )


def test_evaluate_asks_each_practice_question_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked: list[str] = []

    def answer(request: dict[str, Any]) -> dict[str, str]:
        asked.append(request["messages"][0]["content"])
        return {"sql": "SELECT 192"}

    client = fake_client(answer)
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", lambda: client)
    monkeypatch.setattr("q2q.cli.RESULTS", tmp_path)

    evaluate([])

    assert asked == [question.text for question in practice_questions(QUESTIONS)]
    [saved] = tmp_path.iterdir()  # and no unfinished file left behind
    assert saved.match("drafts-*.json")
    assert len(json.loads(saved.read_text())["drafts"]) == 15
    assert "Correct: 1 of 15 (7%)" in capsys.readouterr().out


def test_evaluate_b_reviews_every_draft_and_saves_the_critiques(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    review_messages: list[str] = []

    def answer(request: dict[str, Any]) -> dict[str, str]:
        if request["system"] == draft_prompt(SHOP):
            return {"sql": "SELECT 191"}
        assert request["system"] == review_prompt(SHOP)
        review_messages.append(request["messages"][0]["content"])
        return {"critique": "Off by one", "verdict": "revise", "sql": "SELECT 192"}

    client = fake_client(answer)
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", lambda: client)
    monkeypatch.setattr("q2q.cli.RESULTS", tmp_path)

    evaluate(["B"])

    # Each question: one rewrite, then the same query again, which stops the run.
    assert len(review_messages) == 30
    assert review_messages[0] == f"Question: {C1.text}\n\nQuery 1:\nSELECT 191"
    [saved] = tmp_path.iterdir()
    assert saved.match("reviews-*.json")
    records = json.loads(saved.read_text())["reviews"]
    assert len(records) == 15
    assert records[0]["attempts"][0]["critique"] == "Off by one"
    assert records[0]["stop"] == "repeated_query"
    printed = capsys.readouterr().out
    assert "Fixed by review: 1 (C1)" in printed
    assert "Stopped: repeated_query 15" in printed


def test_evaluate_c_shows_the_result_and_finds_the_real_status_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    [v1] = [question for question in QUESTIONS if question.id == "V1"]
    guess = "SELECT count(*) AS orders FROM orders WHERE status = 'completed'"
    review_messages: list[str] = []

    def answer(request: dict[str, Any]) -> dict[str, str]:
        if request["system"] == draft_prompt(SHOP):
            return {"sql": guess}
        assert request["system"] == review_prompt(SHOP)  # the same prompt as version B
        message = request["messages"][0]["content"]
        review_messages.append(message)
        if "Query 2:" in message:
            return {"critique": "Fine", "verdict": "accept", "sql": v1.reference_sql}
        return {"critique": "Use CMP", "verdict": "revise", "sql": v1.reference_sql}

    client = fake_client(answer)
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", lambda: client)
    monkeypatch.setattr("q2q.cli.RESULTS", tmp_path)

    evaluate(["C"])

    assert review_messages[0].startswith(
        f"Question: {C1.text}\n\nQuery 1:\n{guess}\n\n"
        "Result of query 1:\nColumns: orders\nRows returned: 1\n0\n"
    )
    assert "orders.status: 'CMP', 'CXL', 'RTN', 'SHP'" in review_messages[0]
    [saved] = tmp_path.iterdir()
    assert saved.match("feedback-reviews-*.json")
    records = json.loads(saved.read_text())["reviews"]
    assert records[0]["attempts"][0]["observation"]["rows"] == [[0]]
    printed = capsys.readouterr().out
    assert "Fixed by review: 1 (V1)" in printed
    assert "Stopped: accepted 15" in printed


GUESS = "SELECT count(*) FROM orders WHERE status = 'completed'"


def careful_model(request: dict[str, Any]) -> dict[str, str]:
    """Always guess first. Correct V1 only after seeing the real codes."""
    [v1] = [question for question in QUESTIONS if question.id == "V1"]
    message = request["messages"][0]["content"]
    if message == v1.text and "'CMP'" in request["system"]:
        return {"sql": v1.reference_sql}  # version D
    if not message.startswith("Question: "):
        return {"sql": GUESS}
    if v1.text in message and "'CMP'" in message and "Query 2:" not in message:
        return {"critique": "Use CMP", "verdict": "revise", "sql": v1.reference_sql}
    return {"critique": "Fine", "verdict": "accept", "sql": GUESS}


def test_evaluate_all_measures_every_version_and_writes_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = fake_client(careful_model)
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", lambda: client)
    monkeypatch.setattr("q2q.cli.RESULTS", tmp_path)

    evaluate(["all"])

    [results] = tmp_path.glob("measure-*.json")
    records = json.loads(results.read_text())["measurements"]
    assert len(records) == 15 * 3 * 4
    order = [(each["score"]["repeat"], each["score"]["question_id"]) for each in records]
    expected = [
        (repeat, question.id)
        for repeat in (1, 2, 3)
        for question in practice_questions(QUESTIONS)
        for _ in "ABCD"
    ]
    assert order == expected

    text = results.with_suffix(".md").read_text()
    assert "| visible | 0 of 12 | 0 of 12 | 3 of 12 | 3 of 12 |" in text
    assert "| B | 0 | none | 0 | none |" in text
    assert "| C | 3 | V1 x3 | 0 | none |" in text
    assert text in capsys.readouterr().out

    # The report can be made again from the file, without any call.
    results.with_suffix(".md").unlink()
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", None)
    report([str(results)])
    assert results.with_suffix(".md").read_text() == text


def test_evaluate_all_uses_the_held_out_questions_only_when_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = fake_client(careful_model)
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", lambda: client)
    monkeypatch.setattr("q2q.cli.RESULTS", tmp_path)

    evaluate(["all", "--held-out"])

    [results] = tmp_path.glob("held-out-*.json")
    records = json.loads(results.read_text())["measurements"]
    held_out = {question.id for question in QUESTIONS if question.held_out}
    assert {each["score"]["question_id"] for each in records} == held_out


def test_held_out_questions_need_the_full_measurement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def never() -> anthropic.Anthropic:
        raise AssertionError("must not create a client")

    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", never)
    with pytest.raises(SystemExit):
        evaluate(["C", "--held-out"])


def test_evaluate_rejects_an_unknown_version_before_any_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def never() -> anthropic.Anthropic:
        raise AssertionError("must not create a client")

    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", never)
    with pytest.raises(SystemExit):
        evaluate(["Z"])


def test_ask_prints_the_corrected_answer_and_every_step(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    [v1] = [question for question in QUESTIONS if question.id == "V1"]
    client = fake_client(careful_model)
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", lambda: client)

    # The fake accepts with the text of another query. Accepting never changes ours.
    code = ask_question([v1.text])

    printed = capsys.readouterr().out
    assert code == 0
    answer, steps = printed.split("--- Attempt 1 ---")
    assert answer.startswith("Answer\n") and "\n693\n" in answer
    assert v1.reference_sql.strip() in answer
    assert "Warning" not in answer
    assert GUESS in steps
    assert "Critique\nUse CMP" in steps
    assert "--- Attempt 2 ---" in steps


def test_ask_reports_a_failed_model_call(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client = fake_client(lambda request: {"wrong": "shape"})
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", lambda: client)

    assert ask_question(["How many customers are there?"]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "The model call failed" in captured.err


def test_ask_fails_when_the_last_query_has_an_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def answer(request: dict[str, Any]) -> dict[str, str]:
        if request["system"] == draft_prompt(SHOP):
            return {"sql": "SELECT nope"}
        return {"critique": "Fine", "verdict": "accept", "sql": "SELECT nope"}

    client = fake_client(answer)
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", lambda: client)

    assert ask_question(["How many customers are there?"]) == 1

    printed = capsys.readouterr().out
    assert printed.startswith("No answer. The last query failed:\n")
    assert "Warning: the model sent a query that it had already tried." in printed


def test_ask_rejects_an_empty_question_before_any_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def never() -> anthropic.Anthropic:
        raise AssertionError("must not create a client")

    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", never)
    with pytest.raises(SystemExit):
        ask_question(["  "])


def never_a_client() -> anthropic.Anthropic:
    raise AssertionError("must not create a client")


@pytest.fixture
def visits(tmp_path: Path) -> Path:
    """A SQLite file that has nothing to do with the shop."""
    path = tmp_path / "visits.sqlite"
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(
            "CREATE TABLE visits (id INTEGER, place TEXT);"
            "INSERT INTO visits VALUES (1, 'museum'), (2, 'park'), (3, 'museum');"
        )
    return path


def test_ask_uses_the_chosen_database_and_its_notes(
    visits: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    notes = tmp_path / "notes.md"
    notes.write_text("A visit to a café counts twice.\n", encoding="utf-8")
    sql = "SELECT count(*) AS n FROM visits WHERE place = 'museum'"
    prompts: list[str] = []

    def answer(request: dict[str, Any]) -> dict[str, str]:
        prompts.append(request["system"])
        if request["messages"][0]["content"] == "How many museum visits?":
            return {"sql": sql}
        return {"critique": "Fine", "verdict": "accept", "sql": sql}

    client = fake_client(answer)
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", lambda: client)

    code = ask_question(
        ["--database", f"sqlite:{visits}", "--notes", str(notes), "How many museum visits?"]
    )

    assert code == 0
    assert "\n2\n" in capsys.readouterr().out.split("--- Attempt 1 ---")[0]
    assert len(prompts) == 2  # the first query, then one review
    for prompt in prompts:
        assert "visits(id BIGINT, place VARCHAR)" in prompt
        assert "A visit to a café counts twice." in prompt
        assert "customers" not in prompt


def test_ask_without_a_database_uses_the_shop(monkeypatch: pytest.MonkeyPatch) -> None:
    prompts: list[str] = []

    def answer(request: dict[str, Any]) -> dict[str, str]:
        prompts.append(request["system"])
        return {"critique": "Fine", "verdict": "accept", "sql": "SELECT 1"}

    client = fake_client(answer)
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", lambda: client)
    ask_question(["How many customers are there?"])

    assert prompts[0] == draft_prompt(SHOP)


def test_ask_reports_a_missing_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", never_a_client)

    assert ask_question(["--database", f"sqlite:{tmp_path}/typo.sqlite", "How many?"]) == 1

    assert "typo.sqlite" in capsys.readouterr().err


def test_ask_reports_a_database_without_tables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", never_a_client)
    (tmp_path / "empty.sqlite").touch()  # SQLite reads an empty file as a database

    assert ask_question(["--database", f"sqlite:{tmp_path}/empty.sqlite", "How many?"]) == 1

    assert "no tables" in capsys.readouterr().err


def test_ask_reports_missing_notes(
    visits: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", never_a_client)

    with pytest.raises(SystemExit) as stopped:
        ask_question(["--database", f"sqlite:{visits}", "--notes", "no-notes.md", "How many?"])

    assert stopped.value.code == 2
    assert "no-notes.md" in capsys.readouterr().err


def test_notes_need_a_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", never_a_client)

    with pytest.raises(SystemExit) as stopped:
        ask_question(["--notes", "notes.md", "How many?"])

    assert stopped.value.code == 2
    assert "--notes works only with --database" in capsys.readouterr().err


def test_ask_works_on_the_snowflake_imitation(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("ACCOUNT", "USER", "ROLE", "WAREHOUSE", "TOKEN"):
        monkeypatch.setenv(f"SNOWFLAKE_{name}", "fake")
    sql = "SELECT count(*) AS n FROM visits WHERE place = 'museum'"
    requests: list[dict[str, Any]] = []

    def answer(request: dict[str, Any]) -> dict[str, str]:
        requests.append(request)
        if len(requests) == 1:
            return {"sql": "SELECT count(*) AS n FROM visits WHERE place = 'Museum'"}
        verdict = "revise" if len(requests) == 2 else "accept"
        return {"critique": "Use small letters", "verdict": verdict, "sql": sql}

    client = fake_client(answer)
    monkeypatch.setattr("q2q.cli.anthropic.Anthropic", lambda: client)

    with fakesnow.patch():
        with closing(
            snowflake.connector.connect(database="TRIPS", schema="PUBLIC")
        ) as connection:
            cursor = connection.cursor()
            cursor.execute("CREATE TABLE visits (id INTEGER, place VARCHAR)")
            cursor.execute("INSERT INTO visits VALUES (1, 'museum'), (2, 'park')")
        code = ask_question(["--database", "snowflake:TRIPS.PUBLIC", "How many?"])

    assert code == 0
    assert "\n1\n" in capsys.readouterr().out.split("--- Attempt 1 ---")[0]
    assert "Write a Snowflake SQL query" in requests[0]["system"]
    assert "VISITS(ID NUMBER, PLACE TEXT)" in requests[0]["system"]
    assert "VISITS.PLACE: 'museum', 'park'" in requests[1]["messages"][0]["content"]
