"""Effect: call Claude."""

import time
from typing import Literal

import anthropic
import pydantic
from pydantic import BaseModel

from q2q.domain import ModelFailed, Usage, RunState, Review

MODEL = "claude-haiku-5-5"


class DraftReply(BaseModel):
    sql: str


class ReviewReply(BaseModel):
    critique: str
    verdict: Literal["accept", "revise"]
    sql: str


def _ask[Reply: BaseModel](
    client: anthropic.Anthropic, system: str, message: str, shape: type[Reply]
) -> tuple[Reply | ModelFailed, Usage]:
    """Make one call and return a reply of the given shape, plus what it cost.

    This uses `create`, not `parse`. When a reply is cut off, `parse` raises
    before we can read its usage, and those tokens are still billed.
    """
    started = time.perf_counter()
    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": message}],
            output_config={
                "effort": "medium",
                "format": {
                    "type": "json_schema",
                    "schema": anthropic.transform_schema(shape),
                },
            },
        )
    except anthropic.APIError as error:
        seconds = time.perf_counter() - started
        return ModelFailed(f"{type(error).__name__}: {error}"), Usage(seconds=seconds)

    usage = Usage(
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        seconds=time.perf_counter() - started,
    )
    if response.stop_reason != "end_turn":
        return ModelFailed(f"Stopped early: {response.stop_reason}"), usage
    text = "".join(block.text for block in response.content if block.type == "text")
    try:
        return shape.model_validate_json(text), usage
    except pydantic.ValidationError as error:
        return ModelFailed(f"The reply had the wrong shape: {error}"), usage


def ask_draft(
    client: anthropic.Anthropic, system: str, question: str
) -> tuple[str | ModelFailed, Usage]:
    """Ask for a first query."""
    reply, usage = _ask(client, system, question, DraftReply)
    return (reply if isinstance(reply, ModelFailed) else reply.sql), usage

def ask_review(
    client: anthropic.Anthropic, system: str, message: str
) -> tuple[Review | ModelFailed, Usage]:
    """Ask for a review of the last query"""
    reply, usage = _ask(client, system, message, ReviewReply)
    if isinstance(reply, ModelFailed):
        return reply, usage
    return Review(critique=reply.critique, verdict=reply.verdict, sql=reply.sql), usage
