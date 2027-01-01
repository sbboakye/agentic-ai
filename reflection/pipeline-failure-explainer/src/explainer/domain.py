"""The types that the rest of the program shares. Types only, no behaviour."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

type Source = Literal["log", "code", "settings", "notes"]


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class Quote:
    source: Source
    text: str


@dataclass(frozen=True, slots=True)
class Claim:
    statement: str
    quotes: tuple[Quote, ...]


@dataclass(frozen=True, slots=True)
class Explanation:
    claims: tuple[Claim, ...]
    culprit: str  # the one thing to fix, or "unknown"
    fix: str


# What the evidence checker can find wrong.


@dataclass(frozen=True, slots=True)
class NoQuote:
    claim: Claim


@dataclass(frozen=True, slots=True)
class QuoteNotFound:
    quote: Quote


@dataclass(frozen=True, slots=True)
class NumberNotQuoted:
    claim: Claim
    number: str


@dataclass(frozen=True, slots=True)
class WarningIgnored:
    line: str


@dataclass(frozen=True, slots=True)
class CulpritNotSeen:
    culprit: str


type Problem = NoQuote | QuoteNotFound | NumberNotQuoted | WarningIgnored | CulpritNotSeen


@dataclass(frozen=True, slots=True)
class Checked:
    problems: tuple[Problem, ...]


@dataclass(frozen=True, slots=True)
class NotChecked:
    """Version B: the model gets no feedback from the checker."""


type Observation = Checked | NotChecked


@dataclass(frozen=True, slots=True)
class Review:
    critique: str
    verdict: Literal["accept", "revise"]
    explanation: Explanation


@dataclass(frozen=True, slots=True)
class ModelFailed:
    reason: str


@dataclass(frozen=True, slots=True)
class Attempt:
    explanation: Explanation
    observation: Observation
    critique: str | None = None  # the review of THIS attempt, once it exists


type Stop = Literal["accepted", "round_limit", "repeated_answer", "model_failed"]


@dataclass(frozen=True, slots=True)
class RunState:
    evidence: dict[Source, str]  # treat as read-only
    attempts: tuple[Attempt, ...]
    usage: Usage = Usage()
    stop: Stop | None = None


type Observe = Callable[[Explanation], Observation]
type AskReview = Callable[[RunState], tuple[Review | ModelFailed, Usage]]
type Step = Callable[[RunState], RunState]
