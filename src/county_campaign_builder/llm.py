"""Structured Anthropic client: JSON answers validated against Pydantic contracts."""

from __future__ import annotations

import json
import re
from typing import Final

import anthropic
import httpx
from anthropic.types import TextBlock
from pydantic import ValidationError

from county_campaign_builder.models import Contract

HAIKU_MODEL: Final[str] = "claude-haiku-4-5"
SONNET_MODEL: Final[str] = "claude-sonnet-4-5"
DEFAULT_MAX_TOKENS: Final[int] = 2048


class LlmError(RuntimeError):
    """Base error raised when an LLM request fails or cannot be completed."""


class LlmOutputError(LlmError):
    """Raised when an LLM returns empty, malformed, or schema-invalid output."""


class RegeneratedAssetItem(Contract):
    """Single rewritten asset returned by targeted regeneration."""

    item_id: str
    text: str


class RegenerateOutput(Contract):
    """Structured output for targeted asset regeneration."""

    assets: list[RegeneratedAssetItem]


def _extract_json_text(raw_text: str) -> str:
    stripped = raw_text.strip()
    fence_pattern = re.search(
        r"```(?:json)?\s*\n?(.*?)\n?```",
        stripped,
        re.DOTALL | re.IGNORECASE,
    )
    if fence_pattern is not None:
        return fence_pattern.group(1).strip()
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


def _build_json_system_prompt(schema: dict[str, object]) -> str:
    schema_json = json.dumps(schema, ensure_ascii=True)
    return (
        "You must respond with ONLY a single valid JSON object and no surrounding prose or "
        "markdown fences. Never use unescaped double quotes inside string values (use single "
        "quotes or escape them with a backslash). The JSON object MUST conform strictly to this "
        f"JSON Schema:\n{schema_json}"
    )


class AnthropicModelClient:
    """Anthropic Messages API calls whose answers are parsed into Pydantic contracts."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        client: anthropic.Anthropic | None = None,
        haiku_model: str = HAIKU_MODEL,
        sonnet_model: str = SONNET_MODEL,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> None:
        self._client = (
            client if client is not None else anthropic.Anthropic(api_key=api_key, max_retries=4)
        )
        self._haiku_model = haiku_model
        self._sonnet_model = sonnet_model
        self._max_tokens = max_tokens

    def _invoke_structured[OutputT: Contract](
        self,
        *,
        model: str,
        prompt: str,
        response_model: type[OutputT],
    ) -> OutputT:
        system_prompt = _build_json_system_prompt(response_model.model_json_schema())
        last_error: Exception | None = None
        for _ in range(2):
            try:
                message = self._client.messages.create(
                    model=model,
                    max_tokens=self._max_tokens,
                    system=system_prompt,
                    messages=[{"role": "user", "content": prompt}],
                )
            except (anthropic.APIError, httpx.HTTPError, OSError, TimeoutError) as exc:
                raise LlmError(f"Anthropic API call failed for model '{model}': {exc}") from exc

            text_chunks = [block.text for block in message.content if isinstance(block, TextBlock)]
            if not text_chunks:
                name = response_model.__name__
                raise LlmOutputError(
                    f"Anthropic model '{model}' returned no text blocks for {name}."
                )

            raw_json = _extract_json_text("\n".join(text_chunks))
            try:
                return response_model.model_validate_json(raw_json)
            except ValidationError as exc:
                last_error = exc
                continue

        raise LlmOutputError(
            f"Anthropic output failed validation for {response_model.__name__}: {last_error}"
        ) from last_error
