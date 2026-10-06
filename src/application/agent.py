"""Provider-agnostic tool-calling contracts for a model-driven agent loop.

`LLMPort.complete_text` / `complete_structured` cover one-shot calls. An
agent that decides *for itself* which tool to call next needs a third
shape: a turn that carries both prose and zero or more structured tool
requests. These are those types.

They are deliberately plain dataclasses rather than LangChain messages or
OpenAI wire objects. The agent loop in
`src/infrastructure/pipeline/nodes.py` should read the same whether the
model behind the port is Gemini, a mock, or something added later — the
provider-specific translation lives entirely inside the `LLMPort`
implementation (`src/infrastructure/llm_client.py`).

The types:

- `ToolSpec`   — what a tool is and how to call it, in JSON-Schema form.
                 Declared by the pipeline, derived from `ToolPermissions`.
- `ToolCall`   — one request the model made.
- `AgentMessage` — one entry in the conversation, including the `tool`
                 role that carries a tool's result back to the model.
- `ModelTurn`  — one model response: prose, tool calls, or both.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class ToolSpec:
    """A tool the model may call, described for the provider.

    `parameters` is a JSON Schema object for the tool's arguments
    (`{"type": "object", "properties": {...}, "required": [...]}`). Keeping
    it as a plain dict rather than a pydantic model is what lets any
    provider's own schema dialect be filled in by the port implementation
    without this layer knowing about it.
    """

    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolCall:
    """One tool invocation requested by the model.

    `id` is the provider's correlation handle: the result the agent feeds
    back must carry the same id, or the model cannot tell which of several
    parallel calls it is answering.
    """

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AgentMessage:
    """One turn of the agent conversation.

    Only `content` is required. An assistant message that requested tools
    carries `tool_calls`; the `tool` role messages answering them carry
    `tool_call_id` (and usually `name`).
    """

    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None


@dataclass(frozen=True)
class ModelTurn:
    """One response from the model.

    An empty `tool_calls` is the signal that the model considers its work
    done: the agent loop reads a turn with no tool calls as the final
    answer rather than as a request for more input.
    """

    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)

    @property
    def wants_tools(self) -> bool:
        """Whether the model asked for at least one tool."""
        return bool(self.tool_calls)
