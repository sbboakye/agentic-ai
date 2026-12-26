"""Effect: connect the pieces."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

import anthropic

from q2q.database import create_database, run_query
from q2q.domain import ModelFailed, Observation, QueryError, Rows, Usage
from q2q.grade import same_result
from q2q.model import MODEL, ask_draft
from q2q.prompts import draft_prompt
from q2q.report import DraftRun, summarise

if TYPE_CHECKING:
    from eval.questions import Question

type AskDraft = Callable[[str], tuple[str | ModelFailed, Usage]]
type RunQuery = Callable[[str], Observation]

PROJECT = Path(__file__).resolve().parents[2]
RESULTS = PROJECT / "results"
ROWS_SHOWN = 5


def practice_questions(questions: Sequence[Question]) -> tuple[Question, ...]:
    return tuple(question for question in questions if not question.held_out)


def run_draft(question: Question, ask: AskDraft, observe: RunQuery) -> DraftRun:
    """Version A: the first draft is final."""
    draft, usage = ask(question.text)
    if isinstance(draft, ModelFailed):
        return DraftRun(
            question.id, question.kind, "model_failed", None, draft.reason, usage
        )
    match observe(draft):
        case Rows(rows=rows):
            if same_result(question.expected, rows, question.ordered):
                return DraftRun(question.id, question.kind, "correct", draft, "", usage)
            count = f"{len(rows)} row{'' if len(rows) == 1 else 's'}"
            detail = f"{count}: {rows[:ROWS_SHOWN]}"
            return DraftRun(question.id, question.kind, "wrong", draft, detail, usage)
        case QueryError(message=message):
            return DraftRun(
                question.id, question.kind, "query_error", draft, message, usage
            )
        case other:
            raise TypeError(f"Version A must run its query, but got {other}")


def run_drafts(
    questions: Sequence[Question], ask: AskDraft, observe: RunQuery, path: Path
) -> tuple[DraftRun, ...]:
    """Save each result at once, so a crash never loses a call we paid for."""
    runs: list[DraftRun] = []
    for question in questions:
        run = run_draft(question, ask, observe)
        with path.open("a") as file:
            file.write(json.dumps(asdict(run)) + "\n")
        first_line = run.detail.partition("\n")[0]
        print(f"{run.question_id}  {run.outcome:<12}  {first_line}".rstrip())
        runs.append(run)
    return tuple(runs)


def evaluate() -> None:
    """Run version A once on the practice questions. This makes paid calls."""
    # The questions live outside the installed package, next to `src`.
    sys.path.insert(0, str(PROJECT))
    from eval.questions import QUESTIONS

    questions = practice_questions(QUESTIONS)
    client = anthropic.Anthropic()
    system = draft_prompt()
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"drafts-{datetime.now():%Y-%m-%d-%H%M%S}.jsonl"

    print(f"Asking {MODEL} {len(questions)} questions.")
    with TemporaryDirectory() as folder:
        database = Path(folder) / "shop.duckdb"
        create_database(database, (PROJECT / "sql" / "seed.sql").read_text())
        runs = run_drafts(
            questions,
            lambda question: ask_draft(client, system, question),
            lambda sql: run_query(database, sql),
            path,
        )
    print(f"\n{summarise(runs)}\nSaved: {path}")
