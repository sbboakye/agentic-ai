from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, NewType

# At run time these are plain strings. The type checker keeps them apart.
Sql = NewType("Sql", str)
QuestionText = NewType("QuestionText", str)

type Kind = Literal["control", "loud", "visible", "silent"]

# One row of a query result: one value for each column.
type Row = tuple[object, ...]
type Rows = tuple[Row, ...]


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class QueryResult:
    columns: tuple[str, ...]
    rows: Rows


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


@dataclass(frozen=True, slots=True)
class Column:
    name: str
    type: str


@dataclass(frozen=True, slots=True)
class Table:
    name: str
    columns: tuple[Column, ...]


@dataclass(frozen=True, slots=True)
class Database:
    """What every database must provide.

    The main logic sees only this. tests/test_contract.py checks each promise.
    """

    dialect: str  # the name the prompt uses, such as "DuckDB"
    read_tables: Callable[[], tuple[Table, ...]]
    read_text_columns: Callable[[], tuple[TextColumn, ...]]
    run_query: Callable[[Sql], QueryResult | QueryError]


@dataclass(frozen=True, slots=True)
class OpenFailed:
    """The database could not be opened, for example because of a wrong path."""

    message: str


type Observation = QueryResult | QueryError | NotRun


@dataclass(frozen=True, slots=True)
class Review:
    critique: str
    verdict: Literal["accept", "revise"]
    sql: Sql


@dataclass(frozen=True, slots=True)
class ModelFailed:
    reason: str


@dataclass(frozen=True, slots=True)
class Attempt:
    sql: Sql
    observation: Observation
    critique: str | None = None  # the review of THIS attempt, once it exists


type Stop = Literal["accepted", "round_limit", "repeated_query", "model_failed"]


@dataclass(frozen=True, slots=True)
class RunState:
    question: QuestionText
    attempts: tuple[Attempt, ...]
    usage: Usage = Usage()
    stop: Stop | None = None


# What a call to the model gives back: a value or a failure, and what it cost.
type ModelResult[A] = tuple[A | ModelFailed, Usage]

type Observe = Callable[[Sql], Observation]
type AskDraft = Callable[[QuestionText], ModelResult[Sql]]
type AskReview = Callable[[RunState], ModelResult[Review]]
type Step = Callable[[RunState], RunState]
