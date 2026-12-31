"""Effect: connect the pieces."""

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

import anthropic
from pydantic import TypeAdapter

from q2q.database import create_database, read_text_columns, run_query
from q2q.domain import (
    AskReview,
    ModelFailed,
    Observation,
    QueryError,
    Review,
    Rows,
    RunState,
    Usage,
)
from q2q.grade import same_result
from q2q.measure import AskDraft, Measurement, Tools, measure_question, no_feedback
from q2q.model import MODEL, ask_draft, ask_review
from q2q.prompts import draft_prompt, review_message, review_prompt
from q2q.reflect import make_step, run_until_stopped, start
from q2q.report import (
    DraftRun,
    Outcome,
    ReviewedRun,
    Score,
    answer_report,
    full_report,
    has_answer,
    summarise,
    summarise_reviews,
)

if TYPE_CHECKING:
    from eval.questions import Question

type RunQuery = Callable[[str], Observation]

PROJECT = Path(__file__).resolve().parents[2]
RESULTS = PROJECT / "results"
ROWS_SHOWN = 5
MAX_REWRITES = 2
FILE_NAMES = {"A": "drafts", "B": "reviews", "C": "feedback-reviews", "all": "measure"}
REPEATS = 3
QUESTIONS_AT_ONCE = 5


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


def save(
    path: Path, name: str, runs: Sequence[DraftRun | ReviewedRun | Measurement]
) -> None:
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


def run_measurement(
    questions: Sequence[Question], tools: Tools, repeats: int, path: Path
) -> tuple[Measurement, ...]:
    """Run every version on every question, several questions at the same time."""

    def measure(job: tuple[int, Question]) -> tuple[Measurement, ...]:
        repeat, question = job

        def grade(sql: str) -> Outcome:
            return grade_query(question, sql, Usage(), tools.observe).outcome

        return measure_question(
            question.id, question.kind, question.text, repeat, tools, grade, MAX_REWRITES
        )

    jobs: list[tuple[int, Question]] = []
    for repeat in range(1, repeats + 1):
        for question in questions:
            jobs.append((repeat, question))

    done: list[Measurement] = []
    with ThreadPoolExecutor(QUESTIONS_AT_ONCE) as pool:
        # `map` gives the results in the order of the jobs.
        for group in pool.map(measure, jobs):
            done.extend(group)
            save(path, "measurements", done)
            first = group[0].score
            finals = [f"{each.score.version} {each.score.outcomes[-1]}" for each in group]
            print(f"{first.repeat}  {first.question_id}  {', '.join(finals)}")
    return tuple(done)


def write_report(path: Path, scores: Sequence[Score]) -> Path:
    """Write the report next to its results file."""
    report_path = path.with_suffix(".md")
    report_path.write_text(full_report(scores), encoding="utf-8")
    return report_path


def report(arguments: Sequence[str] | None = None) -> None:
    """Write the report again from a saved measurement. This costs nothing."""
    parser = argparse.ArgumentParser(description=report.__doc__)
    parser.add_argument("path", type=Path, help="a results/measure-*.json file")
    path: Path = parser.parse_args(arguments).path
    records = json.loads(path.read_text(encoding="utf-8"))["measurements"]
    scores = TypeAdapter(tuple[Score, ...]).validate_python(
        [record["score"] for record in records]
    )
    print(f"Saved: {write_report(path, scores)}")


def make_tools(client: anthropic.Anthropic, database: Path) -> Tools:
    """Build the functions that reach the model and the database."""
    text_columns = read_text_columns(database)

    def ask(question: str) -> tuple[str | ModelFailed, Usage]:
        return ask_draft(client, draft_prompt(), question)

    def ask_with_values(question: str) -> tuple[str | ModelFailed, Usage]:
        return ask_draft(client, draft_prompt(text_columns), question)

    def ask_for_review(state: RunState) -> tuple[Review | ModelFailed, Usage]:
        message = review_message(state, text_columns)
        return ask_review(client, review_prompt(), message)

    def observe(sql: str) -> Observation:
        return run_query(database, sql)

    return Tools(ask, ask_with_values, ask_for_review, observe)


def create_shop(folder: str) -> Path:
    """Create the practice database in a folder."""
    database = Path(folder) / "shop.duckdb"
    create_database(database, (PROJECT / "sql" / "seed.sql").read_text())
    return database


def ask_question(arguments: Sequence[str] | None = None) -> int:
    """Answer one question about the practice shop. This makes paid calls."""
    parser = argparse.ArgumentParser(prog="ask", description=ask_question.__doc__)
    parser.add_argument("question", help="the question, inside quotes")
    question: str = parser.parse_args(arguments).question.strip()
    if not question:
        parser.error("the question is empty")

    client = anthropic.Anthropic()
    with TemporaryDirectory() as folder:
        tools = make_tools(client, create_shop(folder))
        draft, usage = tools.ask(question)
        if isinstance(draft, ModelFailed):
            print(f"No answer. The model call failed: {draft.reason}", file=sys.stderr)
            return 1
        # This is version C: the model reviews its query with the real result.
        first = replace(start(question, draft, tools.observe), usage=usage)
        step = make_step(tools.ask_for_review, tools.observe)
        state = run_until_stopped(step, first, MAX_REWRITES)
    print(answer_report(state))
    return 0 if has_answer(state) else 1


def evaluate(arguments: Sequence[str] | None = None) -> None:
    """Run the practice questions once, or `all` for step 7. This makes paid calls."""
    parser = argparse.ArgumentParser(description=evaluate.__doc__)
    parser.add_argument(
        "version",
        nargs="?",
        choices=["A", "B", "C", "all"],
        default="A",
        help="A: the first draft is final (default). B: the model reviews it alone. "
        "C: the model reviews it with the result from the database. "
        f"all: every version, {REPEATS} times, with a report.",
    )
    parser.add_argument(
        "--held-out",
        action="store_true",
        help="only with all: use the held-out questions. Do this once, at the end.",
    )
    options = parser.parse_args(arguments)
    version: str = options.version
    held_out: bool = options.held_out
    if held_out and version != "all":
        parser.error("--held-out works only with all")

    # The questions live outside the installed package, next to `src`.
    sys.path.insert(0, str(PROJECT))
    from eval.questions import QUESTIONS

    questions = practice_questions(QUESTIONS)
    if held_out:
        questions = tuple(question for question in QUESTIONS if question.held_out)
    client = anthropic.Anthropic()
    RESULTS.mkdir(exist_ok=True)
    name = "held-out" if held_out else FILE_NAMES[version]
    path = RESULTS / f"{name}-{datetime.now():%Y-%m-%d-%H%M%S}.json"

    print(f"Version {version}: asking {MODEL} {len(questions)} questions.")
    with TemporaryDirectory() as folder:
        tools = make_tools(client, create_shop(folder))
        if version == "all":
            done = run_measurement(questions, tools, REPEATS, path)
            report_path = write_report(path, [each.score for each in done])
            summary = f"{report_path.read_text(encoding='utf-8')}\nReport: {report_path}"
        elif version == "A":
            summary = summarise(run_drafts(questions, tools.ask, tools.observe, path))
        else:
            # The only difference between B and C is what the reviewing model sees.
            feedback = no_feedback if version == "B" else tools.observe
            summary = summarise_reviews(
                run_reviews(
                    questions,
                    tools.ask,
                    tools.ask_for_review,
                    feedback,
                    tools.observe,
                    path,
                )
            )
    print(f"\n{summary}\nSaved: {path}")
