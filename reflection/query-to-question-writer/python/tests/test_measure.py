from q2q.domain import (
    ModelFailed,
    ModelResult,
    NotRun,
    QueryResult,
    QuestionText,
    Review,
    RunState,
    Sql,
    Usage,
)
from q2q.measure import Measurement, Tools, measure_question
from q2q.report import Outcome

ONE = Usage(input_tokens=10, output_tokens=1, seconds=1.0)
RESULTS = {"SELECT 0": 0, "SELECT 693": 693}


def observe(sql: Sql) -> QueryResult:
    return QueryResult(("n",), ((RESULTS[sql],),))


def grade(sql: Sql) -> Outcome:
    return "correct" if sql == "SELECT 693" else "wrong"


def review_that_needs_a_result(state: RunState) -> tuple[Review, Usage]:
    """Revise only after seeing a zero, like a model that notices it."""
    last = state.attempts[-1]
    if last.observation == QueryResult(("n",), ((0,),)):
        return Review("Zero is odd", "revise", Sql("SELECT 693")), ONE
    return Review("Fine", "accept", last.sql), ONE


def measure(tools: Tools) -> dict[str, Measurement]:
    done = measure_question("V1", "visible", QuestionText("How many?"), 2, tools, grade, 2)
    return {each.score.version: each for each in done}


def test_a_b_and_c_share_one_first_query_and_d_writes_its_own() -> None:
    asked: list[str] = []

    def ask(question: QuestionText) -> ModelResult[Sql]:
        asked.append(question)
        return Sql("SELECT 0"), ONE

    done = measure(
        Tools(ask, lambda text: (Sql("SELECT 693"), ONE), review_that_needs_a_result, observe)
    )

    assert asked == ["How many?"]
    assert {version: each.score.outcomes for version, each in done.items()} == {
        "A": ("wrong",),
        "B": ("wrong",),
        "C": ("wrong", "correct"),
        "D": ("correct",),
    }
    assert all(each.score.repeat == 2 for each in done.values())


def test_each_version_counts_the_calls_it_needs() -> None:
    done = measure(
        Tools(
            lambda text: (Sql("SELECT 0"), ONE),
            lambda text: (Sql("SELECT 0"), ONE),
            review_that_needs_a_result,
            observe,
        )
    )

    seconds = {version: each.score.usage.seconds for version, each in done.items()}
    assert seconds == {"A": 1.0, "B": 2.0, "C": 3.0, "D": 1.0}


def test_version_b_never_sees_a_result() -> None:
    done = measure(
        Tools(
            lambda text: (Sql("SELECT 0"), ONE),
            lambda text: (Sql("SELECT 0"), ONE),
            review_that_needs_a_result,
            observe,
        )
    )

    assert [attempt.observation for attempt in done["B"].attempts] == [NotRun()]


def test_a_failed_first_query_fails_every_version_that_shares_it() -> None:
    done = measure(
        Tools(
            lambda text: (ModelFailed("refused"), ONE),
            lambda text: (Sql("SELECT 693"), ONE),
            review_that_needs_a_result,
            observe,
        )
    )

    for version in ("A", "B", "C"):
        assert done[version].score.outcomes == ("model_failed",)
        assert done[version].score.stop == "model_failed"
        assert done[version].score.usage == ONE
        assert done[version].attempts == ()
    assert done["D"].score.outcomes == ("correct",)
