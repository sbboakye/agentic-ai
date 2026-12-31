"""Effect: connect the pieces."""

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

import anthropic

from q2q.database import create_database, read_text_columns, run_query
from q2q.domain import (
    AskReview,
    ModelFailed,
    NotRun,
    Observation,
    QueryError,
    Review,
    Rows,
    RunState,
    Usage,
)
from q2q.grade import same_result
from q2q.model import MODEL, ask_draft, ask_review
from q2q.prompts import draft_prompt, review_message, review_prompt
from q2q.reflect import make_step, run_until_stopped, start
from q2q.report import DraftRun, ReviewedRun, summarise, summarise_reviews

if TYPE_CHECKING:
    from eval.questions import Question

type AskDraft = Callable[[str], tuple[str | ModelFailed, Usage]]
type RunQuery = Callable[[str], Observation]

PROJECT = Path(__file__).resolve().parents[2]
RESULTS = PROJECT / "results"
ROWS_SHOWN = 5
MAX_REWRITES = 2
FILE_NAMES = {"A": "drafts", "B": "reviews", "C": "feedback-reviews"}


def practice_questions(questions: Sequence[Question]) -> tuple[Question, ...]:
    return tuple(question for question in questions if not question.held_out)


def grade_query(
    question: Question, sql: str, usage: Usage, observe: RunQuery
) -> DraftRun:
    """Run a query and compare its result with the expected answer."""
    match observe(sql):
        case Rows(rows=rows):
            if same_result(question.expected, rows, question.ordered):
                return DraftRun(question.id, question.kind, "correct", sql, "", usage)
            count = f"{len(rows)} row{'' if len(rows) == 1 else 's'}"
            detail = f"{count}: {rows[:ROWS_SHOWN]}"
            return DraftRun(question.id, question.kind, "wrong", sql, detail, usage)
        case QueryError(message=message):
            return DraftRun(
                question.id, question.kind, "query_error", sql, message, usage
            )
        case other:
            raise TypeError(f"Grading must run the query, but got {other}")


def run_draft(question: Question, ask: AskDraft, observe: RunQuery) -> DraftRun:
    """Version A: the first draft is final."""
    draft, usage = ask(question.text)
    if isinstance(draft, ModelFailed):
        return DraftRun(
            question.id, question.kind, "model_failed", None, draft.reason, usage
        )
    return grade_query(question, draft, usage, observe)


def no_feedback(sql: str) -> Observation:
    """Version B: the model reviews its query without seeing any result."""
    return NotRun()


def run_reviewed(
    question: Question,
    ask: AskDraft,
    ask_for_review: AskReview,
    feedback: RunQuery,
    observe: RunQuery,
) -> ReviewedRun:
    """Draft, then review. The model sees `feedback`. Only the grader uses `observe`."""
    draft = run_draft(question, ask, observe)
    if draft.sql is None:
        return ReviewedRun(draft, draft, "model_failed", ())

    # Start from the cost of the draft, so the total covers every call.
    first = replace(start(question.text, draft.sql, feedback), usage=draft.usage)
    step = make_step(ask_for_review, feedback)
    state = run_until_stopped(step, first, MAX_REWRITES)
    assert state.stop is not None  # run_until_stopped always sets a reason

    final = grade_query(question, state.attempts[-1].sql, state.usage, observe)
    return ReviewedRun(draft, final, state.stop, state.attempts)


def save(path: Path, name: str, runs: Sequence[DraftRun | ReviewedRun]) -> None:
    """Write every result so far as {name: [...]}, laid out for reading.

    The new file replaces the old one in a single move, so a crash while writing
    never damages the results that were already saved.
    """
    records = [asdict(run) for run in runs]
    # Query results can hold dates and decimals, which JSON has no type for.
    text = json.dumps({name: records}, indent=2, ensure_ascii=False, default=str)
    unfinished = path.with_suffix(".tmp")
    unfinished.write_text(text + "\n", encoding="utf-8")
    unfinished.replace(path)


def run_drafts(
    questions: Sequence[Question], ask: AskDraft, observe: RunQuery, path: Path
) -> tuple[DraftRun, ...]:
    """Save each result at once, so a crash never loses a call we paid for."""
    runs: list[DraftRun] = []
    for question in questions:
        run = run_draft(question, ask, observe)
        runs.append(run)
        save(path, "drafts", runs)
        first_line = run.detail.partition("\n")[0]
        print(f"{run.question_id}  {run.outcome:<12}  {first_line}".rstrip())
    return tuple(runs)


def run_reviews(
    questions: Sequence[Question],
    ask: AskDraft,
    ask_for_review: AskReview,
    feedback: RunQuery,
    observe: RunQuery,
    path: Path,
) -> tuple[ReviewedRun, ...]:
    """Like run_drafts, for a version that reviews. Also saves after each question."""
    runs: list[ReviewedRun] = []
    for question in questions:
        run = run_reviewed(question, ask, ask_for_review, feedback, observe)
        runs.append(run)
        save(path, "reviews", runs)
        print(
            f"{question.id}  {run.draft.outcome:<12} -> {run.final.outcome:<12}  "
            f"{run.stop}"
        )
    return tuple(runs)


def evaluate(arguments: Sequence[str] | None = None) -> None:
    """Run one version once on the practice questions. This makes paid calls."""
    parser = argparse.ArgumentParser(description=evaluate.__doc__)
    parser.add_argument(
        "version",
        nargs="?",
        choices=["A", "B", "C"],
        default="A",
        help="A: the first draft is final (default). B: the model reviews it alone. "
        "C: the model reviews it with the result from the database.",
    )
    version: str = parser.parse_args(arguments).version

    # The questions live outside the installed package, next to `src`.
    sys.path.insert(0, str(PROJECT))
    from eval.questions import QUESTIONS

    questions = practice_questions(QUESTIONS)
    client = anthropic.Anthropic()
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{FILE_NAMES[version]}-{datetime.now():%Y-%m-%d-%H%M%S}.json"

    def ask(question: str) -> tuple[str | ModelFailed, Usage]:
        return ask_draft(client, draft_prompt(), question)

    print(f"Version {version}: asking {MODEL} {len(questions)} questions.")
    with TemporaryDirectory() as folder:
        database = Path(folder) / "shop.duckdb"
        create_database(database, (PROJECT / "sql" / "seed.sql").read_text())

        text_columns = read_text_columns(database)

        def observe(sql: str) -> Observation:
            return run_query(database, sql)

        def ask_for_review(state: RunState) -> tuple[Review | ModelFailed, Usage]:
            message = review_message(state, text_columns)
            return ask_review(client, review_prompt(), message)

        if version == "A":
            summary = summarise(run_drafts(questions, ask, observe, path))
        else:
            # The only difference between B and C is what the reviewing model sees.
            feedback = no_feedback if version == "B" else observe
            summary = summarise_reviews(
                run_reviews(questions, ask, ask_for_review, feedback, observe, path)
            )
    print(f"\n{summary}\nSaved: {path}")
