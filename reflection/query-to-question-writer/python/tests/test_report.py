import pytest

from q2q.domain import (
    Attempt,
    Kind,
    QueryResult,
    QuestionText,
    RunState,
    Sql,
    Stop,
    Usage,
)
from q2q.report import (
    DraftRun,
    Outcome,
    ReviewedRun,
    Score,
    Version,
    answer_report,
    changes_table,
    correct_table,
    cost_in_dollars,
    cost_table,
    full_report,
    rewrites_table,
    summarise,
    summarise_reviews,
)


def run(question_id: str, kind: Kind, outcome: Outcome) -> DraftRun:
    usage = Usage(input_tokens=1_000, output_tokens=2_000, seconds=1.5)
    return DraftRun(question_id, kind, outcome, Sql("SELECT 1"), "", usage)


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


def score(
    question_id: str,
    version: Version,
    *outcomes: Outcome,
    repeat: int = 1,
    kind: Kind = "loud",
    output_tokens: int = 2_000,  # costs $0.001
    stop: Stop = "accepted",
) -> Score:
    usage = Usage(output_tokens=output_tokens, seconds=2.0)
    return Score(question_id, kind, repeat, version, outcomes, stop, usage)


# L1: fixed by B's second rewrite, by C's first, and by D.
# C1: broken by B only.
SCORES = [
    score("L1", "A", "wrong"),
    score("L1", "B", "wrong", "query_error", "correct", output_tokens=6_000),
    score("L1", "C", "wrong", "correct", output_tokens=6_000),
    score("L1", "D", "correct"),
    score("C1", "A", "correct", kind="control"),
    score("C1", "B", "correct", "wrong", kind="control", output_tokens=6_000),
    score("C1", "C", "correct", kind="control", output_tokens=4_000),
    score("C1", "D", "correct", kind="control"),
]


def test_correct_table_counts_final_answers_by_type_and_version() -> None:
    assert correct_table(SCORES).splitlines() == [
        "| Question type | A | B | C | D |",
        "|---|---|---|---|---|",
        "| loud | 0 of 1 | 1 of 1 | 1 of 1 | 1 of 1 |",
        "| control | 1 of 1 | 0 of 1 | 1 of 1 | 1 of 1 |",
        "| all | 1 of 2 | 1 of 2 | 2 of 2 | 2 of 2 |",
    ]


def test_changes_table_shows_what_an_average_hides() -> None:
    # A and B both score 1 of 2, but B fixed one answer and broke another.
    assert changes_table(SCORES).splitlines()[2:] == [
        "| B | 1 | L1 x1 | 1 | C1 x1 |",
        "| C | 1 | L1 x1 | 0 | none |",
        "| D | 1 | L1 x1 | 0 | none |",
    ]


def test_changes_are_compared_within_the_same_repeat() -> None:
    scores = [
        score("L1", "A", "wrong", repeat=1),
        score("L1", "A", "correct", repeat=2),
        score("L1", "C", "correct", repeat=1),
        score("L1", "C", "wrong", repeat=2),
        score("L2", "A", "wrong", repeat=1),
        score("L2", "A", "wrong", repeat=2),
        score("L2", "C", "correct", repeat=1),
        score("L2", "C", "correct", repeat=2),
    ]
    assert "| C | 3 | L1 x1, L2 x2 | 1 | L1 x1 |" in changes_table(scores)


def test_cost_table_gives_the_price_of_each_extra_correct_answer() -> None:
    assert cost_table(SCORES).splitlines()[2:] == [
        "| A | $0.00100 | 2.0 | n/a |",
        "| B | $0.00300 | 2.0 | no extra correct answers |",
        "| C | $0.00250 | 2.0 | $0.00300 |",
        "| D | $0.00100 | 2.0 | $0.00000 |",
    ]


def test_cost_table_shows_a_saving_as_a_negative_amount() -> None:
    scores = [
        score("L1", "A", "wrong", output_tokens=4_000),
        score("L1", "B", "wrong"),
        score("L1", "C", "wrong"),
        score("L1", "D", "correct"),
    ]
    assert cost_table(scores).splitlines()[-1].endswith("| -$0.00100 |")


def test_rewrites_table_separates_the_first_from_the_second() -> None:
    assert rewrites_table(SCORES).splitlines()[2:] == [
        "| B | first | 2 | 0 | 1 |",
        "| B | second | 1 | 1 | 0 |",
        "| C | first | 1 | 1 | 0 |",
        "| C | second | 0 | 0 | 0 |",
    ]


def test_full_report_has_all_four_tables_and_no_warning() -> None:
    text = full_report(SCORES)
    tables = (correct_table, changes_table, cost_table, rewrites_table)
    for table in tables:
        assert table(SCORES) in text
    assert "2 questions, each run 1 times per version." in text
    assert "Warning" not in text


def test_full_report_warns_about_failed_model_calls() -> None:
    failed = score("L1", "A", "model_failed", stop="model_failed")
    text = full_report([failed, *SCORES[1:]])
    assert "the model call failed in 1 of 8 runs" in text


def test_full_report_without_results() -> None:
    assert "no results" in full_report([])


def test_answer_shows_every_row_but_each_step_shows_only_ten() -> None:
    rows = QueryResult(("n",), tuple((number,) for number in range(12)))
    state = RunState(QuestionText("Which?"), (Attempt(Sql("SELECT n"), rows, "Fine"),), stop="accepted")

    answer, steps = answer_report(state).split("--- Attempt 1 ---")

    assert "\n11\n" in answer
    assert "First 10 rows:" not in answer
    assert "First 10 rows:" in steps


def test_answer_warns_when_nobody_reviewed_the_last_query() -> None:
    attempt = Attempt(Sql("SELECT 1"), QueryResult(("n",), ((1,),)))
    text = answer_report(RunState(QuestionText("Which?"), (attempt,), stop="round_limit"))

    assert "nobody reviewed the last query" in text
    assert "Critique\nnone" in text
