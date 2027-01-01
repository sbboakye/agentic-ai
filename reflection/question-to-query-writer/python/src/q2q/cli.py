"""Effect: connect the pieces."""

import argparse
import json
import sys
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

import anthropic
from pydantic import TypeAdapter

from q2q.databases.choose import open_database
from q2q.databases.duckdb_file import create_database, open_duckdb_file
from q2q.domain import (
    AskDraft,
    Database,
    ModelFailed,
    ModelResult,
    Observe,
    OpenFailed,
    QueryError,
    QueryResult,
    QuestionText,
    Review,
    RunState,
    Sql,
    Usage,
)
from q2q.grade import same_result
from q2q.measure import Measurement, Tools, measure_question, no_feedback, run_loop
from q2q.model import MODEL, ask_draft, ask_review
from q2q.prompts import (
    SHOP,
    Briefing,
    brief,
    draft_prompt,
    review_message,
    review_prompt,
)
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
    question: Question, sql: Sql, usage: Usage, observe: Observe
) -> DraftRun:
    """Run a query and compare its result with the expected answer."""
    match observe(sql):
        case QueryResult(rows=rows):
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


def run_draft(question: Question, ask: AskDraft, observe: Observe) -> DraftRun:
    """Version A: the first draft is final."""
    draft, usage = ask(QuestionText(question.text))
    if isinstance(draft, ModelFailed):
        return DraftRun(
            question.id, question.kind, "model_failed", None, draft.reason, usage
        )
    return grade_query(question, draft, usage, observe)


def run_reviewed(question: Question, tools: Tools, feedback: Observe) -> ReviewedRun:
    """Draft, then review. The model sees `feedback`. The grader uses `tools.observe`."""
    draft = run_draft(question, tools.ask, tools.observe)
    if draft.sql is None:
        return ReviewedRun(draft, draft, "model_failed", ())

    state = run_loop(
        QuestionText(question.text),
        draft.sql,
        draft.usage,
        tools.ask_for_review,
        feedback,
        MAX_REWRITES,
    )
    assert state.stop is not None  # run_until_stopped always sets a reason

    final = grade_query(question, state.attempts[-1].sql, state.usage, tools.observe)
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
    questions: Sequence[Question], ask: AskDraft, observe: Observe, path: Path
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
    questions: Sequence[Question], tools: Tools, feedback: Observe, path: Path
) -> tuple[ReviewedRun, ...]:
    """Like run_drafts, for a version that reviews. Also saves after each question."""
    runs: list[ReviewedRun] = []
    for question in questions:
        run = run_reviewed(question, tools, feedback)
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

        def grade(sql: Sql) -> Outcome:
            return grade_query(question, sql, Usage(), tools.observe).outcome

        return measure_question(
            question.id,
            question.kind,
            QuestionText(question.text),
            repeat,
            tools,
            grade,
            MAX_REWRITES,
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


def make_tools(
    client: anthropic.Anthropic, database: Database, briefing: Briefing
) -> Tools:
    """Build the functions that reach the model and the database."""
    text_columns = database.read_text_columns()

    def ask(question: QuestionText) -> ModelResult[Sql]:
        return ask_draft(client, draft_prompt(briefing), question)

    def ask_with_values(question: QuestionText) -> ModelResult[Sql]:
        return ask_draft(client, draft_prompt(briefing, text_columns), question)

    def ask_for_review(state: RunState) -> ModelResult[Review]:
        message = review_message(state, text_columns)
        return ask_review(client, review_prompt(briefing), message)

    return Tools(ask, ask_with_values, ask_for_review, database.run_query)


def create_shop(folder: str) -> Database:
    """Create the practice database in a folder."""
    path = Path(folder) / "shop.duckdb"
    create_database(path, (PROJECT / "sql" / "seed.sql").read_text())
    return open_duckdb_file(path)


def open_chosen(address: str, rules: str) -> tuple[Database, Briefing] | OpenFailed:
    """Open the database at an address, and describe it for the model."""
    database = open_database(address)
    if isinstance(database, OpenFailed):
        return database
    tables = database.read_tables()
    if not tables:
        return OpenFailed(f"There are no tables in {address}.")
    return database, brief(database.dialect, tables, rules)


def ask_question(arguments: Sequence[str] | None = None) -> int:
    """Answer one question about a database. This makes paid calls."""
    parser = argparse.ArgumentParser(prog="ask", description=ask_question.__doc__)
    parser.add_argument("question", help="the question, inside quotes")
    parser.add_argument(
        "--database",
        metavar="ADDRESS",
        help="such as sqlite:my.sqlite, duckdb:my.duckdb or "
        "snowflake:DATABASE.SCHEMA. Without it, ask uses the practice shop. Result rows and text values from this database are sent to "
        "the model.",
    )
    parser.add_argument(
        "--notes",
        metavar="FILE",
        type=Path,
        help="only with --database: a text file with the business rules",
    )
    options = parser.parse_args(arguments)
    question = QuestionText(options.question.strip())
    address: str | None = options.database
    notes: Path | None = options.notes
    if not question:
        parser.error("the question is empty")
    if notes is not None and address is None:
        parser.error("--notes works only with --database")
    rules = ""
    if notes is not None:
        try:
            rules = notes.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            parser.error(f"cannot read the notes in {notes}: {error}")

    with TemporaryDirectory() as folder:
        if address is None:
            database, briefing = create_shop(folder), SHOP
        else:
            chosen = open_chosen(address, rules)
            if isinstance(chosen, OpenFailed):
                print(f"No answer. {chosen.message}", file=sys.stderr)
                return 1
            database, briefing = chosen
        tools = make_tools(anthropic.Anthropic(), database, briefing)
        draft, usage = tools.ask(question)
        if isinstance(draft, ModelFailed):
            print(f"No answer. The model call failed: {draft.reason}", file=sys.stderr)
            return 1
        # This is version C: the model reviews its query with the real result.
        state = run_loop(
            question, draft, usage, tools.ask_for_review, tools.observe, MAX_REWRITES
        )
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
        tools = make_tools(client, create_shop(folder), SHOP)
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
                run_reviews(questions, tools, feedback, path)
            )
    print(f"\n{summary}\nSaved: {path}")
