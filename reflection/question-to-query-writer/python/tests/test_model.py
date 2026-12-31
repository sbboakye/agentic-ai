"""These tests use the real library with a fake network, so they cost nothing."""

import json
from collections.abc import Callable
from typing import Any

import anthropic
import httpx2
import pytest

from q2q.domain import ModelFailed, QuestionText, Review, Sql
from q2q.model import MODEL, ask_draft, ask_review

type Handler = Callable[[httpx2.Request], httpx2.Response]


def client_with(handler: Handler) -> anthropic.Anthropic:
    return anthropic.Anthropic(
        api_key="fake",
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(
            transport=httpx2.MockTransport(handler)
        ),
    )


def reply(text: str, stop_reason: str = "end_turn") -> Handler:
    body = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": [{"type": "text", "text": text}] if text else [],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 120, "output_tokens": 30},
    }
    return lambda request: httpx2.Response(200, json=body)


def test_returns_the_query_and_what_it_cost() -> None:
    client = client_with(reply('{"sql": "SELECT 1"}'))
    result, usage = ask_draft(client, "notes", QuestionText("question"))
    assert result == "SELECT 1"
    assert (usage.input_tokens, usage.output_tokens) == (120, 30)
    assert usage.seconds > 0


def test_sends_the_prompt_the_question_and_the_reply_shape() -> None:
    sent: list[dict[str, object]] = []

    def record(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return reply('{"sql": "SELECT 1"}')(request)

    ask_draft(client_with(record), "notes", QuestionText("question"))
    [body] = sent
    assert body["model"] == MODEL
    assert body["system"] == "notes"
    assert body["messages"] == [{"role": "user", "content": "question"}]
    assert body["output_config"] == {
        "effort": "medium",
        "format": {
            "type": "json_schema",
            "schema": {
                "type": "object",
                "title": "DraftReply",
                "properties": {"sql": {"type": "string", "title": "Sql"}},
                "required": ["sql"],
                "additionalProperties": False,
            },
        },
    }


@pytest.mark.parametrize(
    ("text", "stop_reason"),
    [
        pytest.param('{"sql": "SELEC', "max_tokens", id="cut off"),
        pytest.param("", "refusal", id="refused"),
        pytest.param('{"sql": "SELECT 1"}', "max_tokens", id="complete but cut off"),
    ],
)
def test_stopping_early_is_a_failure_that_still_counts_its_tokens(
    text: str, stop_reason: str
) -> None:
    result, usage = ask_draft(client_with(reply(text, stop_reason)), "s", QuestionText("q"))
    assert result == ModelFailed(f"Stopped early: {stop_reason}")
    assert (usage.input_tokens, usage.output_tokens) == (120, 30)


@pytest.mark.parametrize("text", ["", "not json", '{"query": "SELECT 1"}'])
def test_a_reply_of_the_wrong_shape_is_a_failure(text: str) -> None:
    result, usage = ask_draft(client_with(reply(text)), "s", QuestionText("q"))
    assert isinstance(result, ModelFailed)
    assert "wrong shape" in result.reason
    assert usage.output_tokens == 30


def test_an_api_error_is_a_failure() -> None:
    error = {"type": "error", "error": {"type": "api_error", "message": "broken"}}
    client = client_with(lambda request: httpx2.Response(500, json=error))
    result, usage = ask_draft(client, "s", QuestionText("q"))
    assert isinstance(result, ModelFailed)
    assert "InternalServerError" in result.reason
    assert (usage.input_tokens, usage.output_tokens) == (0, 0)


def test_a_lost_connection_is_a_failure() -> None:
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("no network")

    result, _ = ask_draft(client_with(fail), "s", QuestionText("q"))
    assert isinstance(result, ModelFailed)
    assert "APIConnectionError" in result.reason


# ask_review. It shares _ask with ask_draft, so these cover only what differs.


REVIEW = '{"critique": "Wrong table", "verdict": "revise", "sql": "SELECT 2"}'


@pytest.mark.parametrize("verdict", ["accept", "revise"])
def test_returns_the_review_and_what_it_cost(verdict: str) -> None:
    text = json.dumps({"critique": "Hm", "verdict": verdict, "sql": "SELECT 2"})
    result, usage = ask_review(client_with(reply(text)), "s", "m")
    assert isinstance(result, Review)
    assert (result.critique, result.verdict, result.sql) == ("Hm", verdict, "SELECT 2")
    assert (usage.input_tokens, usage.output_tokens) == (120, 30)


def test_asks_for_the_critique_before_the_verdict_and_the_query() -> None:
    sent: list[dict[str, Any]] = []

    def record(request: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(request.content))
        return reply(REVIEW)(request)

    ask_review(client_with(record), "review prompt", "question and queries")
    [body] = sent
    assert body["system"] == "review prompt"
    assert body["messages"] == [{"role": "user", "content": "question and queries"}]
    schema = body["output_config"]["format"]["schema"]
    # The model writes the fields in this order, so it reasons before it decides.
    assert list(schema["properties"]) == ["critique", "verdict", "sql"]
    assert schema["required"] == ["critique", "verdict", "sql"]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(REVIEW.replace("revise", "maybe"), id="unknown verdict"),
        pytest.param('{"verdict": "accept", "sql": "SELECT 1"}', id="no critique"),
    ],
)
def test_a_review_of_the_wrong_shape_is_a_failure(text: str) -> None:
    result, usage = ask_review(client_with(reply(text)), "s", "m")
    assert isinstance(result, ModelFailed)
    assert "wrong shape" in result.reason
    assert usage.output_tokens == 30


def test_a_refused_review_is_a_failure_that_still_counts_its_tokens() -> None:
    result, usage = ask_review(client_with(reply("", "refusal")), "s", "m")
    assert result == ModelFailed("Stopped early: refusal")
    assert (usage.input_tokens, usage.output_tokens) == (120, 30)
