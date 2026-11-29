"""The structured Anthropic client: JSON parsing, one retry and error wrapping."""

from __future__ import annotations

from typing import Any

import anthropic
import httpx
import pytest
from anthropic.types import ContentBlock, Message, TextBlock, ToolUseBlock, Usage

from county_campaign_builder.copy_client import AnthropicCopyClient
from county_campaign_builder.llm import SONNET_MODEL, LlmError, LlmOutputError

VALID_ANSWER = '{"assets": [{"item_id": "hail.headline_1", "text": "Dallas Hail Check"}]}'
COUNTY = "Dallas County, Texas"


def _message(text: str | None, *, include_tool_use: bool = False) -> Message:
    content: list[ContentBlock] = []
    if include_tool_use:
        content.append(ToolUseBlock(id="tool_1", name="noop", input={}, type="tool_use"))
    if text is not None:
        content.append(TextBlock(type="text", text=text))
    return Message(
        id="msg_1",
        type="message",
        role="assistant",
        model=SONNET_MODEL,
        content=content,
        usage=Usage(input_tokens=1, output_tokens=1),
    )


def _client(
    monkeypatch: pytest.MonkeyPatch, *answers: Message
) -> tuple[AnthropicCopyClient, list[dict[str, Any]]]:
    sdk = anthropic.Anthropic(api_key="test-api-key")
    queued = list(answers)
    calls: list[dict[str, Any]] = []

    def fake_create(**kwargs: Any) -> Message:
        calls.append(kwargs)
        return queued.pop(0)

    monkeypatch.setattr(sdk.messages, "create", fake_create)
    return AnthropicCopyClient(client=sdk), calls


@pytest.mark.parametrize(
    "answer",
    [
        VALID_ANSWER,
        f"```json\n{VALID_ANSWER}\n```",
        f"```\n{VALID_ANSWER}\n```",
        f"Here it is: {VALID_ANSWER} Done.",
    ],
)
def test_answers_are_parsed_with_or_without_fences(
    monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    client, calls = _client(monkeypatch, _message(answer, include_tool_use=True))

    result = client.rewrite(COUNTY, [])

    assert result.assets[0].text == "Dallas Hail Check"
    assert "JSON Schema" in calls[0]["system"]
    assert calls[0]["model"] == SONNET_MODEL


@pytest.mark.parametrize("bad", ["{not valid json", '{"wrong_field": 123}', "no braces at all"])
def test_invalid_answer_is_asked_again_and_then_refused(
    monkeypatch: pytest.MonkeyPatch, bad: str
) -> None:
    client, calls = _client(monkeypatch, _message(bad), _message(bad))

    with pytest.raises(LlmOutputError, match="failed validation"):
        client.rewrite(COUNTY, [])
    assert len(calls) == 2


def test_second_attempt_can_succeed(monkeypatch: pytest.MonkeyPatch) -> None:
    client, calls = _client(monkeypatch, _message("{broken"), _message(VALID_ANSWER))

    assert client.rewrite(COUNTY, []).assets[0].item_id == "hail.headline_1"
    assert len(calls) == 2


def test_answer_without_text_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = _client(monkeypatch, _message(None, include_tool_use=True))

    with pytest.raises(LlmOutputError, match="returned no text blocks"):
        client.rewrite(COUNTY, [])


@pytest.mark.parametrize(
    "error",
    [
        anthropic.APIConnectionError(
            message="conn failed",
            request=anthropic.DefaultHttpxClient().build_request(
                "POST", "https://api.anthropic.com/v1/messages"
            ),
        ),
        httpx.ReadTimeout("timed out"),
        OSError("socket error"),
        TimeoutError("timeout"),
    ],
)
def test_api_and_network_errors_are_wrapped(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    sdk = anthropic.Anthropic(api_key="test-api-key")
    client = AnthropicCopyClient(client=sdk)

    def fail(**_kwargs: Any) -> Message:
        raise error

    monkeypatch.setattr(sdk.messages, "create", fail)

    with pytest.raises(LlmError, match="Anthropic API call failed"):
        client.rewrite(COUNTY, [])
