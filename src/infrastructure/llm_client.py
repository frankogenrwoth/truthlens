"""Concrete LLMPort implementations.

- `OpenAICompatibleLLMClient` — uses the official OpenAI SDK against any
  OpenAI-compatible endpoint. The default endpoint is Google Gemini, served
  through its OpenAI-compatibility layer, so the provider is swappable
  without touching application code.
- `MockLLMClient` — fully offline, deterministic client for development
  and tests (used when no API key is configured).

Both implement `src.application.interfaces.LLMPort`.
"""

from __future__ import annotations

import json
from typing import TypeVar

from src.application.interfaces import LLMPort, Message

T = TypeVar("T")

DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


class OpenAICompatibleLLMClient:
    """LLMPort built on the OpenAI SDK pointed at an OpenAI-compatible host.

    Example wire-up (Gemini under the hood):

        client = OpenAI(api_key="<GEMINI key>",
                        base_url=DEFAULT_GEMINI_BASE_URL)
    """

    def __init__(
        self,
        *,
        model: str,
        api_key: str,
        base_url: str = DEFAULT_GEMINI_BASE_URL,
        temperature: float = 0.1,
        max_tokens: int = 1024,
        timeout: float = 60.0,
    ) -> None:
        from openai import OpenAI

        if not api_key:
            raise ValueError("api_key is required to initialise OpenAICompatibleLLMClient")

        self.model = model
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=2,
        )

    def complete_text(
        self,
        messages: list[Message],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        response = self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=self._temperature if temperature is None else temperature,
            max_tokens=self._max_tokens if max_tokens is None else max_tokens,
        )
        content = response.choices[0].message.content
        return content or ""

    def complete_structured(
        self,
        messages: list[Message],
        response_model: type[T],
        *,
        temperature: float | None = None,
    ) -> T:
        # Gemini requires the word "JSON" in the prompt when JSON mode is on.
        system_instruction = (
            "You must respond with a single JSON object that matches the requested "
            "schema. Do not include markdown, commentary, or extra keys."
        )
        response = self._client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system_instruction}, *messages],
            temperature=self._temperature if temperature is None else temperature,
            response_format={"type": "json_object"},
        )
        content = (response.choices[0].message.content or "").strip()
        if content.startswith("```"):  # be defensive about markdown fenced output
            content = content.strip("`")
            if content.lower().startswith("json"):
                content = content[4:]
            content = content.strip()
        return response_model.model_validate_json(content)


class MockLLMClient:
    """Offline deterministic LLMPort for development and tests.

    `complete_text` returns a marker string. `complete_structured` honours a
    JSON payload embedded in the final user message; otherwise it returns the
    closest constructible model instance (all-optional models only).
    """

    def __init__(
        self,
        *,
        model: str = "mock-llm",
        temperature: float = 0.0,
        max_tokens: int = 512,
    ) -> None:
        self.model = model
        self._temperature = temperature
        self._max_tokens = max_tokens

    def complete_text(
        self,
        messages: list[Message],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> str:
        last_content = messages[-1].get("content", "") if messages else ""
        return f"[mock:{self.model}] {last_content[:60]}"

    def complete_structured(
        self,
        messages: list[Message],
        response_model: type[T],
        *,
        temperature: float | None = None,
    ) -> T:
        last_content = messages[-1].get("content", "") if messages else ""
        try:
            payload = json.loads(last_content)
        except json.JSONDecodeError:
            payload = {}
        return response_model.model_validate(payload)