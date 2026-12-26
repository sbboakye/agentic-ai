"""Pure: turn results into text."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from q2q.domain import Usage

type Outcome = Literal["correct", "wrong", "query_error", "model_failed"]

# Claude Haiku 5.5, for prompts up to 100,000 tokens. Change with model.MODEL.
DOLLARS_PER_MILLION_INPUT = 0.10
DOLLARS_PER_MILLION_OUTPUT = 0.50


@dataclass(frozen=True, slots=True)
class DraftRun:
    """One question answered by version A."""

    question_id: str
    kind: str
    outcome: Outcome
    sql: str | None
    detail: str  # what went wrong; empty when correct
    usage: Usage


def cost_in_dollars(usage: Usage) -> float:
    return (
        usage.input_tokens * DOLLARS_PER_MILLION_INPUT
        + usage.output_tokens * DOLLARS_PER_MILLION_OUTPUT
    ) / 1_000_000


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


def _score(runs: Sequence[DraftRun]) -> str:
    return f"{sum(run.outcome == 'correct' for run in runs)} of {len(runs)}"
