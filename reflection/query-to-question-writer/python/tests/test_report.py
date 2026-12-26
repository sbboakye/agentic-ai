import pytest

from q2q.domain import Usage
from q2q.report import DraftRun, Outcome, cost_in_dollars, summarise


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
