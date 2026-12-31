from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class Rows:
    columns: tuple[str, ...]
    rows: tuple[tuple[object, ...], ...]


@dataclass(frozen=True, slots=True)
class QueryError:
    message: str


@dataclass(frozen=True, slots=True)
class NotRun:
    """Version B: the model gets no feedback from the database."""


@dataclass(frozen=True, slots=True)
class TextColumn:
    """A text column of a table, with every different value it holds."""

    table: str
    column: str
    values: tuple[str, ...]


type Observation = Rows | QueryError | NotRun


@dataclass(frozen=True, slots=True)
class Review:
    critique: str
    verdict: Literal["accept", "revise"]
    sql: str


@dataclass(frozen=True, slots=True)
class ModelFailed:
    reason: str


@dataclass(frozen=True, slots=True)
class Attempt:
    sql: str
    observation: Observation
    critique: str | None = None  # the review of THIS attempt, once it exists


type Stop = Literal["accepted", "round_limit", "repeated_query", "model_failed"]


@dataclass(frozen=True, slots=True)
class RunState:
    question: str
    attempts: tuple[Attempt, ...]
    usage: Usage = Usage()
    stop: Stop | None = None


type Observe = Callable[[str], Observation]
type AskReview = Callable[[RunState], tuple[Review | ModelFailed, Usage]]
type Step = Callable[[RunState], RunState]
