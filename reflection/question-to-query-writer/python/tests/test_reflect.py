import pytest
from hypothesis import given
from hypothesis import strategies as st

from q2q.domain import (
    Attempt,
    ModelFailed,
    NotRun,
    Observation,
    QueryError,
    QueryResult,
    QuestionText,
    Review,
    RunState,
    Sql,
    Step,
    Usage,
)
from q2q.reflect import decide, make_step, run_until_stopped, start

ONE = QueryResult(columns=("n",), rows=((1,),))
TWO = QueryResult(columns=("n",), rows=((2,),))
ERROR = QueryError("no such column")
SPENT = Usage(input_tokens=10, output_tokens=5, seconds=1.0)


def state_after(*attempts: Attempt) -> RunState:
    return RunState(QuestionText("How many?"), attempts, SPENT)


def must_not_run(sql: str) -> Observation:
    raise AssertionError(f"This query should not run: {sql}")


@pytest.mark.parametrize(
    "observation",
    [
        pytest.param(ONE, id="rows"),
        pytest.param(QueryError("no such column"), id="failed query"),
        pytest.param(NotRun(), id="version B, no feedback"),
    ],
)
def test_start_records_the_draft_and_its_result(observation: Observation) -> None:
    observe = {"SELECT 1": observation}.__getitem__

    state = start(QuestionText("How many?"), Sql("SELECT 1"), observe)

    # No critique yet, nothing spent, and not stopped, even if the query failed.
    assert state == RunState(QuestionText("How many?"), (Attempt(Sql("SELECT 1"), observation),))
    assert state.stop is None


def test_start_runs_the_draft_exactly_once() -> None:
    queries: list[str] = []

    def observe(sql: str) -> Observation:
        queries.append(sql)
        return ONE

    start(QuestionText("How many?"), Sql("SELECT 1"), observe)

    assert queries == ["SELECT 1"]


# decide, rule 1: the model call failed.


def test_a_failed_model_call_stops_and_keeps_the_last_query() -> None:
    before = state_after(Attempt(Sql("SELECT 1"), ONE))

    after = decide(before, ModelFailed("refused"), must_not_run)

    assert after.stop == "model_failed"
    assert after.attempts == before.attempts


# decide, rule 2: accept, unless the last query failed.


@pytest.mark.parametrize(
    "observation",
    [
        pytest.param(ONE, id="rows"),
        pytest.param(NotRun(), id="version B, no feedback"),
    ],
)
def test_accept_stops_and_records_the_critique(observation: Observation) -> None:
    before = state_after(Attempt(Sql("SELECT 1"), observation))

    after = decide(before, Review("Looks right", "accept", Sql("SELECT 1")), must_not_run)

    assert after.stop == "accepted"
    assert after.attempts == (Attempt(Sql("SELECT 1"), observation, "Looks right"),)


def test_accept_keeps_the_query_that_was_reviewed() -> None:
    before = state_after(Attempt(Sql("SELECT 1"), ONE))

    after = decide(before, Review("Fine", "accept", Sql("SELECT 2")), must_not_run)

    assert after.stop == "accepted"
    assert [attempt.sql for attempt in after.attempts] == ["SELECT 1"]


def test_accepting_a_failed_query_unchanged_is_a_repeat() -> None:
    before = state_after(Attempt(Sql("SELECT nope"), ERROR))

    after = decide(before, Review("Fine", "accept", Sql("SELECT nope")), must_not_run)

    assert after.stop == "repeated_query"


def test_accepting_a_failed_query_with_a_new_one_tries_the_new_one() -> None:
    before = state_after(Attempt(Sql("SELECT nope"), ERROR))
    observe = {"SELECT 1": ONE}.__getitem__

    after = decide(before, Review("Fixed", "accept", Sql("SELECT 1")), observe)

    assert after.stop is None
    assert after.attempts[-1] == Attempt(Sql("SELECT 1"), ONE)


# decide, rule 3: the new query was already tried.


@pytest.mark.parametrize(
    "repeated",
    [
        pytest.param("SELECT 2", id="the last query"),
        pytest.param("SELECT 1", id="an earlier query"),
    ],
)
def test_a_query_that_was_already_tried_stops(repeated: str) -> None:
    first = Attempt(Sql("SELECT 1"), ONE, "Wrong table")
    before = state_after(first, Attempt(Sql("SELECT 2"), TWO))

    after = decide(before, Review("Try this", "revise", Sql(repeated)), must_not_run)

    assert after.stop == "repeated_query"
    assert after.attempts == (first, Attempt(Sql("SELECT 2"), TWO, "Try this"))


# decide, otherwise: run the new query and carry on.


@pytest.mark.parametrize("observation", [TWO, ERROR, NotRun()])
def test_a_new_query_becomes_the_next_attempt(observation: Observation) -> None:
    before = state_after(Attempt(Sql("SELECT 1"), ONE))
    observe = {"SELECT 2": observation}.__getitem__

    after = decide(before, Review("Wrong table", "revise", Sql("SELECT 2")), observe)

    # The critique belongs to the query it is about, not to the new one.
    assert after.attempts == (
        Attempt(Sql("SELECT 1"), ONE, "Wrong table"),
        Attempt(Sql("SELECT 2"), observation),
    )
    assert after.stop is None


# decide, always.


@pytest.mark.parametrize(
    "review",
    [
        ModelFailed("refused"),
        Review("Fine", "accept", Sql("SELECT 1")),
        Review("Same", "revise", Sql("SELECT 1")),
        Review("New", "revise", Sql("SELECT 2")),
    ],
)
def test_decide_keeps_the_question_and_the_usage(review: Review | ModelFailed) -> None:
    before = state_after(Attempt(Sql("SELECT 1"), ONE))

    after = decide(before, review, lambda sql: TWO)

    assert (after.question, after.usage) == ("How many?", SPENT)


# make_step: ask for one review, let decide act on it, add up the usage.


def test_step_asks_about_the_current_state_and_applies_the_review() -> None:
    before = state_after(Attempt(Sql("SELECT 1"), ONE))
    seen: list[RunState] = []

    def ask_review(state: RunState) -> tuple[Review | ModelFailed, Usage]:
        seen.append(state)
        return Review("Wrong table", "revise", Sql("SELECT 2")), Usage()

    after = make_step(ask_review, {"SELECT 2": TWO}.__getitem__)(before)

    assert seen == [before]
    assert after.attempts == (
        Attempt(Sql("SELECT 1"), ONE, "Wrong table"),
        Attempt(Sql("SELECT 2"), TWO),
    )
    assert after.stop is None


@pytest.mark.parametrize(
    ("review", "stop"),
    [
        pytest.param(ModelFailed("refused"), "model_failed", id="model failed"),
        pytest.param(Review("Fine", "accept", Sql("SELECT 1")), "accepted", id="accepted"),
        pytest.param(Review("Same", "revise", Sql("SELECT 1")), "repeated_query", id="repeated"),
        pytest.param(Review("New", "revise", Sql("SELECT 2")), None, id="carries on"),
    ],
)
def test_step_adds_the_usage_whatever_the_review_says(
    review: Review | ModelFailed, stop: str | None
) -> None:
    before = state_after(Attempt(Sql("SELECT 1"), ONE))  # has already spent SPENT
    step = make_step(lambda state: (review, Usage(100, 20, 0.5)), lambda sql: TWO)

    after = step(before)

    assert after.stop == stop
    assert after.usage == Usage(input_tokens=110, output_tokens=25, seconds=1.5)


def test_the_same_step_can_run_twice() -> None:
    reviews = iter(
        [
            (Review("Wrong table", "revise", Sql("SELECT 2")), Usage(100, 20, 0.5)),
            (Review("Looks right", "accept", Sql("SELECT 2")), Usage(200, 30, 0.25)),
        ]
    )
    step = make_step(lambda state: next(reviews), lambda sql: TWO)

    after = step(step(state_after(Attempt(Sql("SELECT 1"), ONE))))

    assert after.stop == "accepted"
    assert after.attempts == (
        Attempt(Sql("SELECT 1"), ONE, "Wrong table"),
        Attempt(Sql("SELECT 2"), TWO, "Looks right"),
    )
    assert after.usage == Usage(input_tokens=310, output_tokens=55, seconds=1.75)


# run_until_stopped: repeat the step until something says stop.


def scripted_step(*reviews: Review | ModelFailed) -> Step:
    """A step whose model gives these reviews in order. One call too many fails."""
    script = iter(reviews)

    def ask_review(state: RunState) -> tuple[Review | ModelFailed, Usage]:
        review = next(script, None)
        assert review is not None, "The model was asked for one review too many"
        return review, Usage(100, 20, 0.5)

    return make_step(ask_review, lambda sql: TWO)


@pytest.mark.parametrize(
    ("review", "stop"),
    [
        pytest.param(ModelFailed("refused"), "model_failed", id="model failed"),
        pytest.param(Review("Fine", "accept", Sql("SELECT 1")), "accepted", id="accepted"),
        pytest.param(Review("Same", "revise", Sql("SELECT 1")), "repeated_query", id="repeated"),
    ],
)
def test_run_ends_as_soon_as_a_step_stops(
    review: Review | ModelFailed, stop: str
) -> None:
    # The script holds one review, so asking for a second one fails the test.
    step = scripted_step(review)

    after = run_until_stopped(step, state_after(Attempt(Sql("SELECT 1"), ONE)), 2)

    assert after.stop == stop


def test_run_stops_at_the_round_limit_without_another_review() -> None:
    step = scripted_step(
        Review("Wrong table", "revise", Sql("SELECT 2")),
        Review("Wrong column", "revise", Sql("SELECT 3")),
    )

    after = run_until_stopped(step, state_after(Attempt(Sql("SELECT 1"), ONE)), 2)

    # Every attempt is kept. The last one has no critique: nobody reviewed it.
    assert after == RunState(
        QuestionText("How many?"),
        (
            Attempt(Sql("SELECT 1"), ONE, "Wrong table"),
            Attempt(Sql("SELECT 2"), TWO, "Wrong column"),
            Attempt(Sql("SELECT 3"), TWO),
        ),
        Usage(input_tokens=210, output_tokens=45, seconds=2.0),
        "round_limit",
    )


def test_accepting_in_the_last_round_is_not_the_round_limit() -> None:
    step = scripted_step(
        Review("Wrong table", "revise", Sql("SELECT 2")),
        Review("Looks right", "accept", Sql("SELECT 2")),
    )

    after = run_until_stopped(step, state_after(Attempt(Sql("SELECT 1"), ONE)), 2)

    assert after.stop == "accepted"


def test_version_a_never_asks_for_a_review() -> None:
    before = state_after(Attempt(Sql("SELECT 1"), ONE))

    after = run_until_stopped(scripted_step(), before, 0)

    assert after.stop == "round_limit"
    assert after.attempts == before.attempts


# A few queries only, so that repeats and failed queries come up often.
RESULTS: dict[str, Observation] = {
    "SELECT 1": ONE,
    "SELECT 2": TWO,
    "SELECT 3": NotRun(),
    "SELECT nope": ERROR,
    "SELECT nada": ERROR,
}
queries = st.sampled_from(sorted(RESULTS))
any_review = st.one_of(
    st.builds(ModelFailed, st.just("refused")),
    st.builds(Review, st.just("Hm"), st.sampled_from(["accept", "revise"]), queries),
)


@given(draft=queries, script=st.lists(any_review, min_size=5, max_size=5))
def test_no_script_causes_more_than_two_rewrites(
    draft: str, script: list[Review | ModelFailed]
) -> None:
    calls = 0

    def ask_review(state: RunState) -> tuple[Review | ModelFailed, Usage]:
        nonlocal calls
        calls += 1
        return script[calls - 1], Usage()

    observe = RESULTS.__getitem__
    first = start(QuestionText("How many?"), Sql(draft), observe)
    after = run_until_stopped(make_step(ask_review, observe), first, 2)

    assert calls <= 2
    assert len(after.attempts) <= 3  # the draft and at most two rewrites
    assert after.stop is not None
    if after.stop == "accepted":
        assert not isinstance(after.attempts[-1].observation, QueryError)
