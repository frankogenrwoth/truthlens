"""Concrete LLMPort implementations.

- `GeminiLLMClient` — uses the official OpenAI SDK against the Google
  Gemini OpenAI-compatibility endpoint, so the provider is swappable
  without touching application code.
- `MockLLMClient` — fully offline, deterministic client for development
  and tests (used when no API key is configured).

Both implement `src.application.interfaces.LLMPort`.
"""

from __future__ import annotations

import json
from typing import Any, TypeVar

from src.application.agent import (
    AgentMessage,
    ModelTurn,
    ToolCall,
    ToolSpec,
)
from src.application.interfaces import LLMPort, Message, PromptStore

T = TypeVar("T")

DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


class GeminiLLMClient:
    """LLMPort built on the OpenAI SDK pointed at Gemini's OpenAI-compat host.

    Example wire-up:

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
            raise ValueError("api_key is required to initialise GeminiLLMClient")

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

    def complete_with_tools(
        self,
        messages: list[AgentMessage],
        *,
        tools: list[ToolSpec],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> ModelTurn:
        """Bind `tools` and return one turn, native tool calls preferred.

        Falls back to a single JSON turn when the provider rejects the
        `tools` parameter (or has no native support): the same tools are
        described in the system message and the model is asked to reply
        with `{"tool": ..., "arguments": {...}}` or a final answer. The
        agent loop cannot tell the difference — it only ever reads
        `ModelTurn`.
        """
        if not tools:
            return self._plain_tool_turn(
                messages, temperature=temperature, max_tokens=max_tokens
            )
        try:
            return self._native_tool_turn(
                messages, tools, temperature=temperature, max_tokens=max_tokens
            )
        except Exception:  # noqa: BLE001 — provider may not support `tools`
            return self._plain_tool_turn(
                messages, tools, temperature=temperature, max_tokens=max_tokens
            )

    def _native_tool_turn(
        self,
        messages: list[AgentMessage],
        tools: list[ToolSpec],
        *,
        temperature: float | None,
        max_tokens: int | None,
    ) -> ModelTurn:
        response = self._client.chat.completions.create(
            model=self.model,
            messages=_to_openai_messages(messages),
            tools=[_to_openai_tool(spec) for spec in tools],
            tool_choice="auto",
            temperature=self._temperature if temperature is None else temperature,
            max_tokens=self._max_tokens if max_tokens is None else max_tokens,
        )
        message = response.choices[0].message
        calls: list[ToolCall] = []
        for raw in getattr(message, "tool_calls", None) or []:
            name = getattr(getattr(raw, "function", None), "name", "") or ""
            if not name:
                continue
            calls.append(
                ToolCall(
                    id=str(getattr(raw, "id", "") or name),
                    name=name,
                    arguments=_parse_arguments(
                        getattr(getattr(raw, "function", None), "arguments", None)
                    ),
                )
            )
        return ModelTurn(content=message.content or "", tool_calls=calls)

    def _plain_tool_turn(
        self,
        messages: list[AgentMessage],
        tools: list[ToolSpec] | None = None,
        *,
        temperature: float | None,
        max_tokens: int | None,
    ) -> ModelTurn:
        """Tool protocol expressed in prose, for providers without native calls."""
        system = "\n\n".join(item.content for item in messages if item.role == "system")
        if tools:
            system = f"{system}\n\n{_tool_protocol_prompt(tools)}" if system else (
                _tool_protocol_prompt(tools)
            )
        payload: list[dict[str, object]] = [{"role": "system", "content": system}]
        for message in messages:
            if message.role == "system":
                continue
            if message.role == "tool":
                payload.append(
                    {"role": "user", "content": f"TOOL RESULT\n{message.content}"}
                )
            else:
                payload.append({"role": message.role, "content": message.content})
        response = self._client.chat.completions.create(
            model=self.model,
            messages=payload,
            temperature=self._temperature if temperature is None else temperature,
            max_tokens=self._max_tokens if max_tokens is None else max_tokens,
        )
        return _tool_turn_from_text(response.choices[0].message.content or "")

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

    `complete_text` returns a marker string. `complete_structured` answers
    from the prompt-keyed `structured` table when one is registered, and
    otherwise honours a JSON payload embedded in the final user message; with
    neither it returns the closest constructible model instance (all-optional
    models only).

    `script` drives `complete_with_tools`. Each entry is either a `ModelTurn`,
    replayed one turn per call, or a `(match, ModelTurn)` pair returned
    whenever `match` appears anywhere in the conversation — the longest match
    wins. The pair form exists because `analyze_claim` runs as one concurrent
    task per claim against a *shared* client: a single replay cursor would
    hand each claim whichever turn happened to be next, so a multi-claim test
    could not say which claim gets which trajectory. Matching on a phrase in
    the conversation gives each claim its own.

    Past the end of the script (and with no script at all) it returns an empty
    final turn, so an unconfigured mock settles rather than spinning.
    """

    @staticmethod
    def _echo(messages: list[AgentMessage]) -> str:
        for message in reversed(messages):
            if message.role == "user":
                return message.content[:60]
        return ""

    def __init__(
        self,
        *,
        model: str = "mock-llm",
        temperature: float = 0.0,
        max_tokens: int = 512,
        script: list[ModelTurn | tuple[str, ModelTurn]] | None = None,
        prompts: PromptStore | None = None,
        structured: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.model = model
        self._temperature = temperature
        self._max_tokens = max_tokens
        self.script: list[ModelTurn | tuple[str, ModelTurn]] = list(script or [])
        self.calls = 0
        self.structured: dict[str, dict[str, Any]] = dict(structured or {})
        self._prompt_names = _index_prompt_bodies(prompts, self.structured)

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
        """Answer from the scripted table, else from JSON in the last message.

        The table is keyed by prompt name, resolved by matching the system
        message against the prompt registry. It exists because a
        structured reply is normally requested by *sending* the source
        material as a user message, and the pipeline's newer steps send
        plain prose instead — so with only the last-message convention
        they would have no offline answer at all and every run would
        degrade to "no claims" and "unverified".

        Nothing is registered by default, so a mock built the old way
        behaves exactly as before.
        """
        name = self._prompt_name(messages)
        if name is not None:
            try:
                return response_model.model_validate(self.structured[name])
            except Exception:  # noqa: BLE001 — a bad script falls through
                pass
        last_content = messages[-1].get("content", "") if messages else ""
        try:
            payload = json.loads(last_content)
        except json.JSONDecodeError:
            payload = {}
        return response_model.model_validate(payload)

    def _prompt_name(self, messages: list[Message]) -> str | None:
        """The registered prompt this call is answering, if any."""
        if not self._prompt_names:
            return None
        for message in messages:
            if message.get("role") != "system":
                continue
            name = self._prompt_names.get(_prompt_key(str(message.get("content", ""))))
            if name is not None:
                return name
        return None

    def complete_with_tools(
        self,
        messages: list[AgentMessage],
        *,
        tools: list[ToolSpec],
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> ModelTurn:
        """Replay a scripted turn for this conversation.

        A `(match, turn)` entry anywhere in the script wins over the ordered
        replay, and the longest match wins over a shorter one, so a specific
        claim's trajectory can be declared alongside a general fallback.
        """
        conversation = "\n".join(message.content for message in messages)
        matched = self._match(conversation)
        if matched is not None:
            return matched
        self.calls += 1
        ordered = [
            entry
            for entry in self.script
            if isinstance(entry, ModelTurn)
        ]
        index = self.calls - 1
        if index < len(ordered):
            return ordered[index]
        return ModelTurn(content=f"[mock:{self.model}] {self._echo(messages)}")

    def _match(self, conversation: str) -> ModelTurn | None:
        """The longest `match` present in `conversation`, if any."""
        best: tuple[int, ModelTurn] | None = None
        for entry in self.script:
            if isinstance(entry, ModelTurn) or len(entry) != 2:
                continue
            match, turn = entry
            if match in conversation and (best is None or len(match) > best[0]):
                best = (len(match), turn)
        return best[1] if best is not None else None


# --- tool-calling translation helpers ------------------------------------


def _prompt_key(text: str) -> str:
    """A stable identity for a prompt body.

    Leading whitespace differs between a YAML block scalar and the string
    a node puts on the wire, so both sides are normalised to the first
    non-blank characters before comparison.
    """
    return "\n".join(line.rstrip() for line in text.strip().splitlines())


def _index_prompt_bodies(
    prompts: PromptStore | None, structured: dict[str, dict[str, Any]]
) -> dict[str, str]:
    """Map normalised prompt body -> prompt name, for the scripted table."""
    if prompts is None or not structured:
        return {}
    index: dict[str, str] = {}
    for name in structured:
        try:
            index[_prompt_key(prompts.get(name))] = name
        except Exception:  # noqa: BLE001 — an unregistered name is a no-op
            continue
    return index


def _to_openai_messages(messages: list[AgentMessage]) -> list[dict[str, object]]:
    """Render the conversation in the OpenAI chat-completions shape."""
    payload: list[dict[str, object]] = []
    for message in messages:
        if message.role == "tool":
            payload.append(
                {
                    "role": "tool",
                    "content": message.content,
                    "tool_call_id": message.tool_call_id or "",
                }
            )
            continue
        entry: dict[str, object] = {"role": message.role, "content": message.content}
        if message.role == "assistant" and message.tool_calls:
            entry["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments),
                    },
                }
                for call in message.tool_calls
            ]
        payload.append(entry)
    return payload


def _to_openai_tool(spec: ToolSpec) -> dict[str, object]:
    """Render one `ToolSpec` as an OpenAI function-tool definition."""
    return {
        "type": "function",
        "function": {
            "name": spec.name,
            "description": spec.description,
            "parameters": spec.parameters
            or {"type": "object", "properties": {}},
        },
    }


def _tool_protocol_prompt(tools: list[ToolSpec]) -> str:
    """Describe the JSON tool protocol for providers without native calls."""
    catalogue = "\n".join(
        f"- {spec.name}: {spec.description} "
        f"arguments {json.dumps(spec.parameters or {})}"
        for spec in tools
    )
    return (
        "TOOL CALLING\n"
        f"You may call these tools:\n{catalogue}\n\n"
        "To call one, reply with a single JSON object and nothing else:\n"
        '{"tool": "<tool name>", "arguments": {...}}\n\n'
        "When you have enough evidence, reply with your final answer as plain "
        "prose and do not request a tool."
    )


def _tool_turn_from_text(text: str) -> ModelTurn:
    """Read a JSON tool request out of a plain-text response.

    Anything that is not a recognisable tool request is treated as the
    model's final answer, which is the same thing the native path does
    when it returns no tool calls.
    """
    stripped = _strip_fence(text)
    try:
        payload = json.loads(stripped)
    except (json.JSONDecodeError, TypeError):
        return ModelTurn(content=text.strip())
    if not isinstance(payload, dict):
        return ModelTurn(content=text.strip())
    name = str(payload.get("tool") or payload.get("name") or "").strip()
    if not name:
        return ModelTurn(content=text.strip())
    raw_arguments = payload.get("arguments")
    if not isinstance(raw_arguments, dict):
        raw_arguments = {}
    return ModelTurn(
        content=str(payload.get("content") or ""),
        tool_calls=[ToolCall(id=f"call_{name}", name=name, arguments=raw_arguments)],
    )


def _strip_fence(text: str) -> str:
    """Strip a markdown code fence, as `complete_structured` already does."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`").strip()
        if stripped.lower().startswith("json"):
            stripped = stripped[4:]
        return stripped.strip()
    return stripped


def _parse_arguments(raw: Any) -> dict[str, Any]:
    """Coerce a provider's tool arguments into a dict, never raising."""
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}