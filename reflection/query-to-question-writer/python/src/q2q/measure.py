"""Pure: run every version on one question. The effects are passed in as functions."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from q2q.domain import (
    AskDraft,
    AskReview,
    Attempt,
    Kind,
    ModelFailed,
    NotRun,
    Observation,
    Observe,
    QuestionText,
    RunState,
    Sql,
    Usage,
)
from q2q.reflect import make_step, run_until_stopped, start
from q2q.report import Outcome, Score, Version

type Grade = Callable[[Sql], Outcome]


@dataclass(frozen=True, slots=True)
class Measurement:
    """The score for the report, and every attempt for reading by hand."""

    score: Score
    attempts: tuple[Attempt, ...]


@dataclass(frozen=True, slots=True)
class Tools:
    """The functions that reach the model and the database."""

    ask: AskDraft
    ask_with_values: AskDraft  # version D: the first prompt lists the values
    ask_for_review: AskReview
    observe: Observe


def no_feedback(sql: Sql) -> Observation:
    """Version B: the model reviews its query without seeing any result."""
    return NotRun()


def run_loop(
    question: QuestionText,
    draft: Sql,
    draft_usage: Usage,
    ask_for_review: AskReview,
    feedback: Observe,
    max_rewrites: int,
) -> RunState:
    """Review a first query until a stop rule applies. The model sees `feedback`."""
    # Start from the cost of the draft, so the total covers every call.
    first = replace(start(question, draft, feedback), usage=draft_usage)
    return run_until_stopped(make_step(ask_for_review, feedback), first, max_rewrites)


def measure_question(
    question_id: str,
    kind: Kind,
    text: QuestionText,
    repeat: int,
    tools: Tools,
    grade: Grade,
    max_rewrites: int,
) -> tuple[Measurement, ...]:
    """Run all four versions once. A, B and C share one first query."""

    def run_version(
        version: Version,
        draft: Sql | ModelFailed,
        usage: Usage,
        feedback: Observe,
        rewrites: int,
    ) -> Measurement:
        if isinstance(draft, ModelFailed):
            failed = Score(
                question_id, kind, repeat, version, ("model_failed",), "model_failed", usage
            )
            return Measurement(failed, ())
        state = run_loop(text, draft, usage, tools.ask_for_review, feedback, rewrites)
        assert state.stop is not None  # run_until_stopped always sets a reason
        outcomes = tuple(grade(attempt.sql) for attempt in state.attempts)
        score = Score(
            question_id, kind, repeat, version, outcomes, state.stop, state.usage
        )
        return Measurement(score, state.attempts)

    # The versions are one loop with different arguments.
    shared, shared_usage = tools.ask(text)
    informed, informed_usage = tools.ask_with_values(text)
    return (
        run_version("A", shared, shared_usage, tools.observe, 0),
        run_version("B", shared, shared_usage, no_feedback, max_rewrites),
        run_version("C", shared, shared_usage, tools.observe, max_rewrites),
        run_version("D", informed, informed_usage, tools.observe, 0),
    )
