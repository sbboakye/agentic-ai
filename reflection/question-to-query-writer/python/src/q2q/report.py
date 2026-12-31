"""Pure: turn results into text."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from q2q.describe import describe
from q2q.domain import (
    Attempt,
    Kind,
    QueryError,
    QueryResult,
    RunState,
    Sql,
    Stop,
    Usage,
)

type Outcome = Literal["correct", "wrong", "query_error", "model_failed"]
type Version = Literal["A", "B", "C", "D"]

VERSIONS: tuple[Version, ...] = ("A", "B", "C", "D")

# Claude Haiku 5.5, for prompts up to 100,000 tokens. Change with model.MODEL.
DOLLARS_PER_MILLION_INPUT = 0.10
DOLLARS_PER_MILLION_OUTPUT = 0.50


@dataclass(frozen=True, slots=True)
class DraftRun:
    """One graded query. Version A has one per question, version B has two."""

    question_id: str
    kind: Kind
    outcome: Outcome
    sql: Sql | None
    detail: str  # what went wrong; empty when correct
    usage: Usage


@dataclass(frozen=True, slots=True)
class ReviewedRun:
    """One question answered by a version that reviews its own query."""

    draft: DraftRun
    final: DraftRun  # its usage covers the draft and every review
    stop: Stop
    attempts: tuple[Attempt, ...]


def cost_in_dollars(usage: Usage) -> float:
    return (
        usage.input_tokens * DOLLARS_PER_MILLION_INPUT
        + usage.output_tokens * DOLLARS_PER_MILLION_OUTPUT
    ) / 1_000_000


def _score(runs: Sequence[DraftRun]) -> str:
    return f"{sum(run.outcome == 'correct' for run in runs)} of {len(runs)}"


def summarise(runs: Sequence[DraftRun]) -> str:
    kinds: list[str] = []
    for run in runs:
        if run.kind not in kinds:
            kinds.append(run.kind)

    by_kind: list[str] = []
    for kind in kinds:
        matching: list[DraftRun] = []
        for run in runs:
            if run.kind == kind:
                matching.append(run)
        by_kind.append(f"{kind:<9} {_score(matching)}")

    correct = sum(run.outcome == "correct" for run in runs)
    percent = 100 * correct / len(runs) if runs else 0
    total = Usage(
        input_tokens=sum(run.usage.input_tokens for run in runs),
        output_tokens=sum(run.usage.output_tokens for run in runs),
        seconds=sum(run.usage.seconds for run in runs),
    )
    failed = sum(run.outcome == "model_failed" for run in runs)
    warning = [f"Warning: {failed} model calls failed, so the score is too low."]
    return "\n".join(
        [
            *by_kind,
            f"Correct: {_score(runs)} ({percent:.0f}%)",
            f"Used: {total.input_tokens} tokens in, {total.output_tokens} out, "
            f"${cost_in_dollars(total):.4f}, {total.seconds:.1f} seconds",
            *(warning if failed else []),
        ]
    )


def _names(question_ids: Sequence[str]) -> str:
    return f"{len(question_ids)} ({', '.join(question_ids)})" if question_ids else "0"


def summarise_reviews(runs: Sequence[ReviewedRun]) -> str:
    """The usual summary of the final queries, then what the reviews changed."""
    fixed: list[str] = []
    broken: list[str] = []
    stops: dict[str, int] = {}
    for run in runs:
        draft_correct = run.draft.outcome == "correct"
        final_correct = run.final.outcome == "correct"
        if final_correct and not draft_correct:
            fixed.append(run.final.question_id)
        if draft_correct and not final_correct:
            broken.append(run.final.question_id)
        stops[run.stop] = stops.get(run.stop, 0) + 1

    return "\n".join(
        [
            summarise([run.final for run in runs]),
            f"Drafts correct: {_score([run.draft for run in runs])}",
            f"Fixed by review: {_names(fixed)}",
            f"Broken by review: {_names(broken)}",
            "Stopped: " + ", ".join(f"{stop} {count}" for stop, count in stops.items()),
        ]
    )


# The full measurement: every version, several times. The tables are Markdown.


@dataclass(frozen=True, slots=True)
class Score:
    """How one version did on one question, in one repeat."""

    question_id: str
    kind: Kind
    repeat: int
    version: Version
    outcomes: tuple[Outcome, ...]  # the first query, then each rewrite
    stop: Stop
    usage: Usage  # every call this version needs, with the first query


def _is_correct(outcome: Outcome) -> bool:
    return outcome == "correct"


def _final_correct(score: Score) -> bool:
    return _is_correct(score.outcomes[-1])


def _of_version(scores: Sequence[Score], version: Version) -> list[Score]:
    return [score for score in scores if score.version == version]


def _count_correct(scores: Sequence[Score]) -> int:
    return sum(_final_correct(score) for score in scores)


def _total_cost(scores: Sequence[Score]) -> float:
    return sum(cost_in_dollars(score.usage) for score in scores)


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [f"| {' | '.join(header)} |", "|" + "---|" * len(header)]
    for row in rows:
        lines.append(f"| {' | '.join(row)} |")
    return "\n".join(lines)


def _tally(question_ids: Sequence[str]) -> str:
    """Name each question once, with how often it occurs: 'L1 x3, V2 x1'."""
    counts: dict[str, int] = {}
    for question_id in question_ids:
        counts[question_id] = counts.get(question_id, 0) + 1
    names = [f"{question_id} x{count}" for question_id, count in counts.items()]
    return ", ".join(names) or "none"


def correct_table(scores: Sequence[Score]) -> str:
    kinds: list[str] = []
    for score in scores:
        if score.kind not in kinds:
            kinds.append(score.kind)

    def row(name: str, matching: Sequence[Score]) -> list[str]:
        cells = [name]
        for version in VERSIONS:
            runs = _of_version(matching, version)
            cells.append(f"{_count_correct(runs)} of {len(runs)}")
        return cells

    rows: list[list[str]] = []
    for kind in kinds:
        rows.append(row(kind, [score for score in scores if score.kind == kind]))
    rows.append(row("all", scores))
    return _table(["Question type", *VERSIONS], rows)


def changes_table(scores: Sequence[Score]) -> str:
    """Compare each version with A, which is the shared first query."""
    first: dict[tuple[str, int], bool] = {}
    for score in _of_version(scores, "A"):
        first[score.question_id, score.repeat] = _final_correct(score)

    rows: list[list[str]] = []
    for version in VERSIONS[1:]:
        fixed: list[str] = []
        broken: list[str] = []
        for score in _of_version(scores, version):
            before = first[score.question_id, score.repeat]
            after = _final_correct(score)
            if after and not before:
                fixed.append(score.question_id)
            if before and not after:
                broken.append(score.question_id)
        rows.append(
            [version, str(len(fixed)), _tally(fixed), str(len(broken)), _tally(broken)]
        )
    return _table(
        ["Version", "Fixed", "Which were fixed", "Broken", "Which were broken"], rows
    )


def cost_table(scores: Sequence[Score]) -> str:
    base = _of_version(scores, "A")
    rows: list[list[str]] = []
    for version in VERSIONS:
        runs = _of_version(scores, version)
        extra_correct = _count_correct(runs) - _count_correct(base)
        extra_cost = _total_cost(runs) - _total_cost(base)
        if version == "A":
            per_extra = "n/a"
        elif extra_correct <= 0:
            per_extra = "no extra correct answers"
        else:
            sign = "-" if extra_cost < 0 else ""
            per_extra = f"{sign}${abs(extra_cost) / extra_correct:.5f}"
        seconds = sum(score.usage.seconds for score in runs) / len(runs)
        rows.append(
            [version, f"${_total_cost(runs) / len(runs):.5f}", f"{seconds:.1f}", per_extra]
        )
    return _table(
        [
            "Version",
            "Cost per question",
            "Seconds per question",
            "Cost per extra correct answer",
        ],
        rows,
    )


def rewrites_table(scores: Sequence[Score]) -> str:
    """For each rewrite: how often it was used, and what it fixed and broke."""
    rows: list[list[str]] = []
    versions: tuple[Version, ...] = ("B", "C")
    for version in versions:
        for number, name in ((1, "first"), (2, "second")):
            used, fixed, broken = 0, 0, 0
            for score in _of_version(scores, version):
                if len(score.outcomes) <= number:
                    continue
                before = _is_correct(score.outcomes[number - 1])
                after = _is_correct(score.outcomes[number])
                used += 1
                fixed += after and not before
                broken += before and not after
            rows.append([version, name, str(used), str(fixed), str(broken)])
    return _table(["Version", "Rewrite", "Used", "Fixed", "Broken"], rows)


def full_report(scores: Sequence[Score]) -> str:
    """The four tables of step 7. It states numbers and draws no conclusion."""
    if not scores:
        return "# Report\n\nThere are no results.\n"
    questions = len({score.question_id for score in scores})
    repeats = len({score.repeat for score in scores})
    failed = sum(score.stop == "model_failed" for score in scores)
    parts = [
        "# Report",
        f"{questions} questions, each run {repeats} times per version.",
        "The versions are:",
        "- **A:** no reflection. The first query is final.\n"
        "- **B:** the model reviews its query alone.\n"
        "- **C:** the model reviews its query with the result from the database.\n"
        "- **D:** no reflection, but the first prompt lists the values that the text "
        "columns hold.",
        "A, B and C share the same first query. D has to write its own, so a "
        "difference between D and the others can also be chance.",
    ]
    if failed:
        parts.append(
            f"**Warning:** the model call failed in {failed} of {len(scores)} runs. "
            "These runs keep their last query, or count as not correct if they have none."
        )
    parts += [
        "## Correct answers",
        "This table counts correct final answers by question type:",
        correct_table(scores),
        "## Fixed and broken",
        "This table compares each version with the shared first query. Fixed means "
        "wrong to right, and broken means right to wrong:",
        changes_table(scores),
        "## Cost and time",
        "The numbers for B and C include the first query. The last column compares "
        "each version with A:",
        cost_table(scores),
        "## First and second rewrite",
        "This table compares each rewrite with the query just before it:",
        rewrites_table(scores),
    ]
    return "\n\n".join(parts) + "\n"


# The `ask` command: one question, with every step the model took.

STOP_WARNINGS: dict[Stop, str] = {
    "round_limit": "the model used all its rewrites, and nobody reviewed the last query",
    "repeated_query": "the model sent a query that it had already tried",
    "model_failed": "the review call failed",
}


def has_answer(state: RunState) -> bool:
    return isinstance(state.attempts[-1].observation, QueryResult)


def answer_report(state: RunState) -> str:
    """The answer, the final query, then each attempt with its critique."""
    last = state.attempts[-1]
    if isinstance(last.observation, QueryError):
        parts = [f"No answer. The last query failed:\n{last.observation.message}"]
    else:
        # The user gets every row. The model sees only the first few.
        shown = 0
        if isinstance(last.observation, QueryResult):
            shown = len(last.observation.rows)
        parts = [f"Answer\n{describe(last.observation, rows_shown=shown)}"]
    if state.stop in STOP_WARNINGS:
        parts.append(f"Warning: {STOP_WARNINGS[state.stop]}.")
    parts.append(f"Final query\n{last.sql}")

    for number, attempt in enumerate(state.attempts, start=1):
        parts.append(f"--- Attempt {number} ---\n{attempt.sql}")
        parts.append(f"Result\n{describe(attempt.observation)}")
        parts.append(f"Critique\n{attempt.critique or 'none'}")

    cost = cost_in_dollars(state.usage)
    parts.append(f"Used: ${cost:.4f}, {state.usage.seconds:.1f} seconds")
    return "\n\n".join(parts)
