"""Unit tests for the tool-calling path of `LLMPort`.

Covers both implementations against the same contract: the native
OpenAI-compatible mapping in `GeminiLLMClient` and the scripted replay in
`MockLLMClient`. Nothing here touches the network — the OpenAI client is
constructed with a stubbed transport.
"""

from __future__ import annotations

import json
import unittest
from typing import Any

from src.application.agent import AgentMessage, ModelTurn, ToolCall, ToolSpec
from src.infrastructure.llm_client import (
    GeminiLLMClient,
    MockLLMClient,
    _parse_arguments,
    _strip_fence,
    _to_openai_messages,
    _to_openai_tool,
    _tool_protocol_prompt,
    _tool_turn_from_text,
)

QUERY_CORPUS = ToolSpec(
    name="query_corpus",
    description="Search the controlled corpus.",
    parameters={
        "type": "object",
        "properties": {"query": {"type": "string"}, "top_k": {"type": "integer"}},
        "required": ["query"],
    },
)
CRITIC = ToolSpec(name="critic", description="Judge evidence sufficiency.")


def _client(response: Any) -> GeminiLLMClient:
    """A Gemini client whose wire is replaced by a canned completion."""
    client = GeminiLLMClient(model="test", api_key="key-not-used")
    client._client.chat.completions.create = lambda **_: response  # noqa: SLF001
    return client


def _turn(content: str = "", tool_calls: list[Any] | None = None) -> Any:
    """A canned assistant message shaped like the real provider's.

    The OpenAI SDK returns nested *objects*, not dicts, so the fixtures
    build objects — a dict would silently pass through `getattr` as a
    missing attribute and quietly test the wrong thing.
    """
    message = type("M", (), {"content": content, "tool_calls": tool_calls})()
    return type("R", (), {"choices": [type("C", (), {"message": message})()]})()


def _raw_call(call_id: str, name: str, arguments: str) -> Any:
    function = type("F", (), {"name": name, "arguments": arguments})()
    return type("T", (), {"id": call_id, "function": function})()


# --- native tool calls ----------------------------------------------------


class NativeToolCallTest(unittest.TestCase):
    def test_tool_calls_become_tool_call_objects(self) -> None:
        response = _turn(
            "let me check",
            [_raw_call("call_1", "query_corpus", '{"query": "museveni age"}')],
        )
        turn = _client(response).complete_with_tools(
            [AgentMessage(role="user", content="go")], tools=[QUERY_CORPUS]
        )
        self.assertEqual(turn.content, "let me check")
        self.assertTrue(turn.wants_tools)
        self.assertEqual(turn.tool_calls[0].name, "query_corpus")
        self.assertEqual(turn.tool_calls[0].id, "call_1")
        self.assertEqual(turn.tool_calls[0].arguments, {"query": "museveni age"})

    def test_no_tool_calls_reads_as_the_final_answer(self) -> None:
        turn = _client(_turn("done")).complete_with_tools(
            [AgentMessage(role="user", content="go")], tools=[QUERY_CORPUS]
        )
        self.assertFalse(turn.wants_tools)
        self.assertEqual(turn.content, "done")

    def test_several_calls_in_one_turn_keep_their_ids(self) -> None:
        response = _turn(
            "",
            [
                _raw_call("a", "query_corpus", "{}"),
                _raw_call("b", "query_web", "{}"),
            ],
        )
        turn = _client(response).complete_with_tools(
            [AgentMessage(role="user", content="go")],
            tools=[QUERY_CORPUS, CRITIC],
        )
        self.assertEqual([call.id for call in turn.tool_calls], ["a", "b"])
        self.assertEqual(
            [call.name for call in turn.tool_calls], ["query_corpus", "query_web"]
        )

    def test_malformed_arguments_degrade_to_empty_not_a_crash(self) -> None:
        response = _turn("", [_raw_call("x", "query_corpus", "{not json")])
        turn = _client(response).complete_with_tools(
            [AgentMessage(role="user", content="go")], tools=[QUERY_CORPUS]
        )
        self.assertEqual(turn.tool_calls[0].arguments, {})

    def test_a_call_named_for_an_unknown_tool_is_dropped(self) -> None:
        response = _turn("", [_raw_call("x", "", "{}")])
        turn = _client(response).complete_with_tools(
            [AgentMessage(role="user", content="go")], tools=[QUERY_CORPUS]
        )
        self.assertFalse(turn.wants_tools)

    def test_a_null_tool_calls_attribute_is_tolerated(self) -> None:
        # Some providers omit the attribute entirely on a plain reply.
        response = type(
            "R",
            (),
            {"choices": [type("C", (), {"message": type("M", (), {"content": "hi"})()})()]},
        )()
        turn = _client(response).complete_with_tools(
            [AgentMessage(role="user", content="go")], tools=[QUERY_CORPUS]
        )
        self.assertFalse(turn.wants_tools)
        self.assertEqual(turn.content, "hi")

    def test_no_tools_never_sends_the_tools_parameter(self) -> None:
        seen: dict[str, Any] = {}

        def create(**kwargs: Any) -> Any:
            seen.update(kwargs)
            return _turn("ok")

        client = GeminiLLMClient(model="test", api_key="k")
        client._client.chat.completions.create = create  # noqa: SLF001
        client.complete_with_tools([AgentMessage(role="user", content="go")], tools=[])
        self.assertNotIn("tools", seen)
        self.assertNotIn("tool_choice", seen)


# --- the JSON fallback ---------------------------------------------------


class ToolProtocolFallbackTest(unittest.TestCase):
    def test_json_tool_request_becomes_a_tool_call(self) -> None:
        turn = _tool_turn_from_text('{"tool": "query_corpus", "arguments": {"query": "x"}}')
        self.assertTrue(turn.wants_tools)
        self.assertEqual(turn.tool_calls[0].name, "query_corpus")
        self.assertEqual(turn.tool_calls[0].arguments, {"query": "x"})

    def test_fenced_json_is_still_read_as_a_tool_request(self) -> None:
        turn = _tool_turn_from_text(
            '```json\n{"tool": "critic", "arguments": {}}\n```'
        )
        self.assertEqual(turn.tool_calls[0].name, "critic")

    def test_prose_is_read_as_the_final_answer(self) -> None:
        turn = _tool_turn_from_text("The evidence supports the claim.")
        self.assertFalse(turn.wants_tools)
        self.assertEqual(turn.content, "The evidence supports the claim.")

    def test_json_without_a_tool_name_is_read_as_the_final_answer(self) -> None:
        turn = _tool_turn_from_text('{"category": "supported", "confidence": 0.9}')
        self.assertFalse(turn.wants_tools)

    def test_non_dict_json_is_read_as_the_final_answer(self) -> None:
        self.assertFalse(_tool_turn_from_text("[1, 2, 3]").wants_tools)

    def test_missing_or_wrong_typed_arguments_degrade_to_empty(self) -> None:
        turn = _tool_turn_from_text('{"tool": "query_web", "arguments": "nope"}')
        self.assertEqual(turn.tool_calls[0].arguments, {})

    def test_the_fallback_injects_the_protocol_into_the_system_message(self) -> None:
        seen: dict[str, Any] = {}

        def create(**kwargs: Any) -> Any:
            seen.update(kwargs)
            return _turn("done")

        client = GeminiLLMClient(model="test", api_key="k")
        client._client.chat.completions.create = create  # noqa: SLF001
        client._plain_tool_turn(  # noqa: SLF001
            [AgentMessage(role="user", content="go")],
            [QUERY_CORPUS],
            temperature=None,
            max_tokens=None,
        )
        system = seen["messages"][0]["content"]
        self.assertIn("TOOL CALLING", system)
        self.assertIn("query_corpus", system)

    def test_tool_results_are_fed_back_as_readable_context(self) -> None:
        seen: dict[str, Any] = {}

        def create(**kwargs: Any) -> Any:
            seen.update(kwargs)
            return _turn("done")

        client = GeminiLLMClient(model="test", api_key="k")
        client._client.chat.completions.create = create  # noqa: SLF001
        client._plain_tool_turn(  # noqa: SLF001
            [
                AgentMessage(role="user", content="go"),
                AgentMessage(role="tool", content='{"hits": []}'),
            ],
            [QUERY_CORPUS],
            temperature=None,
            max_tokens=None,
        )
        rendered = " ".join(str(entry["content"]) for entry in seen["messages"])
        self.assertIn("TOOL RESULT", rendered)
        self.assertIn('{"hits": []}', rendered)


# --- wire-shape helpers --------------------------------------------------


class WireShapeTest(unittest.TestCase):
    def test_assistant_tool_calls_render_in_the_openai_shape(self) -> None:
        payload = _to_openai_messages(
            [
                AgentMessage(role="system", content="sys"),
                AgentMessage(role="user", content="go"),
                AgentMessage(
                    role="assistant",
                    content="",
                    tool_calls=[ToolCall(id="a", name="query_web", arguments={"q": "x"})],
                ),
                AgentMessage(role="tool", content="{}", tool_call_id="a", name="query_web"),
            ]
        )
        self.assertEqual([entry["role"] for entry in payload], ["system", "user", "assistant", "tool"])
        call = payload[2]["tool_calls"][0]  # type: ignore[index]
        self.assertEqual(call["type"], "function")
        self.assertEqual(json.loads(call["function"]["arguments"]), {"q": "x"})  # type: ignore[index]
        self.assertEqual(payload[3]["tool_call_id"], "a")

    def test_a_tool_spec_renders_as_a_function_definition(self) -> None:
        rendered = _to_openai_tool(QUERY_CORPUS)
        self.assertEqual(rendered["type"], "function")
        self.assertEqual(rendered["function"]["name"], "query_corpus")  # type: ignore[index]
        self.assertEqual(
            rendered["function"]["parameters"]["required"], ["query"]  # type: ignore[index]
        )

    def test_a_spec_without_parameters_still_renders_valid_json_schema(self) -> None:
        rendered = _to_openai_tool(CRITIC)
        self.assertEqual(
            rendered["function"]["parameters"], {"type": "object", "properties": {}}  # type: ignore[index]
        )

    def test_the_protocol_prompt_names_every_tool(self) -> None:
        text = _tool_protocol_prompt([QUERY_CORPUS, CRITIC])
        self.assertIn("query_corpus", text)
        self.assertIn("critic", text)

    def test_arguments_helper_coerces_every_shape_without_raising(self) -> None:
        self.assertEqual(_parse_arguments({"a": 1}), {"a": 1})
        self.assertEqual(_parse_arguments('{"a": 1}'), {"a": 1})
        self.assertEqual(_parse_arguments(None), {})
        self.assertEqual(_parse_arguments(""), {})
        self.assertEqual(_parse_arguments("{broken"), {})
        self.assertEqual(_parse_arguments("[1,2]"), {})

    def test_fence_stripping_tolerates_plain_text(self) -> None:
        self.assertEqual(_strip_fence("plain"), "plain")
        self.assertEqual(_strip_fence("```json\n{}\n```"), "{}")


# --- the mock's script ---------------------------------------------------


class MockScriptTest(unittest.TestCase):
    def test_the_script_is_replayed_one_turn_per_call(self) -> None:
        mock = MockLLMClient(
            script=[
                ModelTurn(tool_calls=[ToolCall(id="a", name="query_corpus", arguments={})]),
                ModelTurn(content="final"),
            ]
        )
        first = mock.complete_with_tools([AgentMessage(role="user", content="go")], tools=[])
        self.assertTrue(first.wants_tools)
        second = mock.complete_with_tools([AgentMessage(role="user", content="go")], tools=[])
        self.assertEqual(second.content, "final")

    def test_past_the_script_every_call_settles(self) -> None:
        mock = MockLLMClient(script=[ModelTurn(content="only")])
        mock.complete_with_tools([AgentMessage(role="user", content="go")], tools=[])
        for _ in range(3):
            turn = mock.complete_with_tools([AgentMessage(role="user", content="go")], tools=[])
            self.assertFalse(turn.wants_tools)

    def test_no_script_settles_on_the_first_turn(self) -> None:
        # The default must not spin: an unconfigured mock answers at once.
        mock = MockLLMClient()
        turn = mock.complete_with_tools([AgentMessage(role="user", content="hello")], tools=[])
        self.assertFalse(turn.wants_tools)
        self.assertIn("hello", turn.content)

    def test_the_call_counter_tracks_trajectory_length(self) -> None:
        mock = MockLLMClient(script=[ModelTurn(content="a"), ModelTurn(content="b")])
        mock.complete_with_tools([AgentMessage(role="user", content="x")], tools=[])
        mock.complete_with_tools([AgentMessage(role="user", content="x")], tools=[])
        self.assertEqual(mock.calls, 2)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
