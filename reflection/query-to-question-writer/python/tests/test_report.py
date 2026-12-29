import pytest

from q2q.domain import Stop, Usage
from q2q.report import (
    DraftRun,
    Outcome,
    ReviewedRun,
    cost_in_dollars,
    summarise,
    summarise_reviews,
)


def run(question_id: str, kind: str, outcome: Outcome) -> DraftRun:
    usage = Usage(input_tokens=1_000, output_tokens=2_000, seconds=1.5)
    return DraftRun(question_id, kind, outcome, "SELECT 1", "", usage)


def test_cost_uses_the_input_and_output_prices() -> None:
    usage = Usage(input_tokens=1_000_000, output_tokens=1_000_000)
    assert cost_in_dollars(usage) == pytest.approx(0.60)


def test_summary_counts_by_type_and_in_total() -> None:
    text = summarise(
        [
            run("C1", "control", "correct"),
            run("L1", "loud", "query_error"),
            run("L2", "loud", "correct"),
            run("S1", "silent", "wrong"),
        ]
    )
    assert "control   1 of 1" in text
    assert "loud      1 of 2" in text
    assert "silent    0 of 1" in text
    assert "Correct: 2 of 4 (50%)" in text
    assert "4000 tokens in, 8000 out, $0.0044, 6.0 seconds" in text
    assert "model calls failed" not in text


def test_summary_warns_when_model_calls_failed() -> None:
    text = summarise([run("C1", "control", "model_failed")])
    assert "1 model calls failed" in text


def reviewed(
    question_id: str, draft: Outcome, final: Outcome, stop: Stop
) -> ReviewedRun:
    return ReviewedRun(
        run(question_id, "loud", draft), run(question_id, "loud", final), stop, ()
    )


def test_review_summary_names_what_was_fixed_and_broken() -> None:
    text = summarise_reviews(
        [
            reviewed("L1", "wrong", "correct", "accepted"),
            reviewed("L2", "query_error", "correct", "round_limit"),
            reviewed("L3", "correct", "wrong", "accepted"),
            reviewed("L4", "correct", "correct", "accepted"),
            reviewed("L5", "wrong", "query_error", "model_failed"),
        ]
    )
    assert "Correct: 3 of 5 (60%)" in text  # the final queries
    assert "Drafts correct: 2 of 5" in text
    assert "Fixed by review: 2 (L1, L2)" in text
    assert "Broken by review: 1 (L3)" in text
    assert "Stopped: accepted 3, round_limit 1, model_failed 1" in text


def test_review_summary_when_nothing_changed() -> None:
    text = summarise_reviews([reviewed("L1", "correct", "correct", "accepted")])
    assert "Fixed by review: 0\nBroken by review: 0\n" in text
