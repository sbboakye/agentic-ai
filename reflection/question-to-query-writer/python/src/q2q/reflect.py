import dataclasses

from q2q.domain import Observe, QuestionText, RunState, Sql, Review, ModelFailed, AskReview, Step, Attempt, QueryError, Usage


def start(question: QuestionText, draft_sql: Sql, observe: Observe) -> RunState:
    return RunState(
        question,
        (Attempt(draft_sql, observe(draft_sql)),),
    )

def decide(state: RunState, review: Review | ModelFailed, observe: Observe) -> RunState:
    match review:
        case ModelFailed():
            return dataclasses.replace(state, stop="model_failed")
        case Review(critique=critique, verdict=verdict, sql=sql):
            last = state.attempts[-1]
            reviewed = dataclasses.replace(last, critique=critique)
            attempts = (*state.attempts[:-1], reviewed)
            if verdict == "accept" and not isinstance(last.observation, QueryError):
                return dataclasses.replace(state, stop="accepted", attempts=attempts)
            if any(sql == attempt.sql for attempt in state.attempts):
                return dataclasses.replace(state, stop="repeated_query", attempts=attempts)
            new_observation = observe(sql)
            new_attempt = Attempt(sql, new_observation)
            attempts = (*attempts, new_attempt)
            return dataclasses.replace(state, attempts=attempts)

def make_step(ask_review: AskReview, observe: Observe) -> Step:
    def step(state: RunState) -> RunState:
        review, usage = ask_review(state)
        next_state = decide(state, review, observe)
        return dataclasses.replace(
            next_state,
            usage=Usage(
                next_state.usage.input_tokens + usage.input_tokens,
                next_state.usage.output_tokens + usage.output_tokens,
                next_state.usage.seconds + usage.seconds,
            )
        )
    return step

def run_until_stopped(step: Step, initial: RunState, max_rewrites: int) -> RunState:
    state = initial
    for _ in range(max_rewrites):
        state = step(state)
        if state.stop:
            return state
    return dataclasses.replace(state, stop="round_limit")
