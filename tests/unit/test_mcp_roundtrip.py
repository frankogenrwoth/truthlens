"""End-to-end test of the MCP interface over a real stdio connection.

This is the integration test for task 25: it starts the server exactly
as a third-party agent would — as a child process, spoken to over pipes
— and walks the whole surface. Nothing here reaches into the server's
internals, so what passes here is what a real client gets.

The server is started with the mock LLM and the mock embedding client so
the test is offline and reproducible. The corpus search therefore
exercises the *protocol* rather than the retrieval quality: the index
was built with a real embedding model, so the hits a mock run returns
are not meaningful. The shape of the answer is what is asserted.

Each test opens its own connection. The client holds a cancellation
scope that has to be entered and left in the same task, and `unittest`
gives set-up, the test and tear-down each their own.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from src.adapters.mcp.client import TruthLensMcpClient
from src.adapters.mcp.schemas import (
    MCP_MAX_INPUT_CHARS,
    MCP_MAX_LIST_LIMIT,
    MCP_MAX_TOP_K,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]

EXPECTED_TOOLS = {
    "verify_claim",
    "search_corpus",
    "get_investigation",
    "list_investigations",
}


def _server_env() -> dict[str, str]:
    """The environment the server under test is started with."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PROJECT_ROOT)
    env["LLM_PROVIDER"] = "mock"
    env["EMBEDDING_PROVIDER"] = "mock"
    env["MCP_ALLOWED_MODES"] = "corpus-only"
    # The store the server reads is a throwaway one: the test must not
    # depend on, or disturb, the investigations in the working copy.
    env["DATABASE_URL"] = (
        f"sqlite:///{Path(tempfile.gettempdir()) / 'truthlens-mcp-test.db'}"
    )
    return env


@asynccontextmanager
async def _connected_client() -> AsyncIterator[TruthLensMcpClient]:
    """A live connection to the server under test.

    The server's diagnostics go to a scratch file rather than to the
    test's own output: they are the server's, and the test asserts on
    what it serves, not on what it logs.
    """
    with tempfile.TemporaryFile(mode="w+") as sink:
        async with TruthLensMcpClient(env=_server_env(), errlog=sink) as client:
            yield client


class McpRoundTripTests(unittest.IsolatedAsyncioTestCase):
    """The surface a client actually sees."""

    # --- the handshake -----------------------------------------------------

    async def test_the_handshake_names_the_server_and_its_instructions(self) -> None:
        async with _connected_client() as client:
            self.assertEqual(client.identity.name, "truthlens")
            self.assertTrue(client.identity.version)
            self.assertIn("read-only", client.identity.instructions.lower())

    # --- the tool catalogue ------------------------------------------------

    async def test_the_four_tools_are_advertised(self) -> None:
        async with _connected_client() as client:
            tools = await client.list_tools()

            self.assertEqual({tool.name for tool in tools}, EXPECTED_TOOLS)

    async def test_every_tool_declares_itself_read_only(self) -> None:
        async with _connected_client() as client:
            for tool in await client.list_tools():
                annotations = tool.annotations
                self.assertIsNotNone(annotations, f"{tool.name} has no annotations")
                self.assertTrue(annotations.readOnlyHint, tool.name)
                self.assertFalse(annotations.destructiveHint, tool.name)
                self.assertTrue(annotations.idempotentHint, tool.name)

    async def test_the_advertised_bounds_match_the_documented_ones(self) -> None:
        async with _connected_client() as client:
            tools = {tool.name: tool for tool in await client.list_tools()}

            text = tools["verify_claim"].inputSchema["properties"]["text"]
            self.assertEqual(text["maxLength"], MCP_MAX_INPUT_CHARS)
            self.assertEqual(text["minLength"], 1)

            top_k = tools["search_corpus"].inputSchema["properties"]["top_k"]
            self.assertEqual(top_k["maximum"], MCP_MAX_TOP_K)

            limit = tools["list_investigations"].inputSchema["properties"]["limit"]
            self.assertEqual(limit["maximum"], MCP_MAX_LIST_LIMIT)

    async def test_every_tool_advertises_an_output_schema(self) -> None:
        async with _connected_client() as client:
            for tool in await client.list_tools():
                self.assertIsNotNone(
                    tool.outputSchema, f"{tool.name} has no output schema"
                )

    # --- calling a tool ----------------------------------------------------

    async def test_search_corpus_returns_a_structured_result(self) -> None:
        async with _connected_client() as client:
            result = await client.call_tool(
                "search_corpus", {"query": "presidential term", "top_k": 2}
            )

            self.assertFalse(result.isError)
            self.assertIn("hits", result.structuredContent)
            self.assertIn("note", result.structuredContent)
            self.assertEqual(result.structuredContent["query"], "presidential term")

    async def test_verify_claim_returns_a_verdict_and_saves_nothing(self) -> None:
        async with _connected_client() as client:
            result = await client.call_tool(
                "verify_claim",
                {
                    "text": "The presidential term in Uganda is five years.",
                    "mode": "corpus-only",
                },
            )

            self.assertFalse(result.isError)
            payload = result.structuredContent
            self.assertIn(payload["status"], {"completed", "failed"})
            self.assertEqual(payload["mode"], "corpus-only")
            self.assertFalse(
                payload["persisted"], "the MCP surface must not persist a run"
            )
            self.assertIn("document_verdict", payload)
            self.assertTrue(
                any("not persisted" in note for note in payload["notes"]),
                payload["notes"],
            )

    async def test_a_mode_outside_the_allow_list_is_refused(self) -> None:
        async with _connected_client() as client:
            result = await client.call_tool(
                "verify_claim", {"text": "A claim.", "mode": "grounded"}
            )

            self.assertTrue(result.isError)
            self.assertIn("grounded", result.content[0].text)

    async def test_list_investigations_returns_a_listing(self) -> None:
        async with _connected_client() as client:
            result = await client.call_tool("list_investigations", {"limit": 5})

            self.assertFalse(result.isError)
            self.assertIn("investigations", result.structuredContent)
            self.assertIn("note", result.structuredContent)

    # --- resources and prompts ---------------------------------------------

    async def test_the_corpus_register_is_readable_as_a_resource(self) -> None:
        async with _connected_client() as client:
            resources = await client.list_resources()

            self.assertIn(
                "truthlens://corpus/sources", [str(item.uri) for item in resources]
            )

            contents = await client.read_resource("truthlens://corpus/sources")
            self.assertTrue(contents)
            payload = json.loads(contents[0].text)
            self.assertIsInstance(payload, list)
            for row in payload:
                self.assertIn("source_id", row)
                self.assertIn("title", row)

    async def test_the_investigation_template_is_advertised(self) -> None:
        async with _connected_client() as client:
            templates = await client.list_resource_templates()

            self.assertIn(
                "truthlens://investigations/{investigation_id}",
                [item.uriTemplate for item in templates],
            )

    async def test_the_fact_check_prompt_renders(self) -> None:
        async with _connected_client() as client:
            prompts = await client.list_prompts()

            self.assertIn("fact_check", [item.name for item in prompts])

            rendered = await client.get_prompt(
                "fact_check", {"claim": "The sky is green."}
            )
            self.assertTrue(rendered.messages)
            self.assertIn("The sky is green.", rendered.messages[0].content.text)

    # --- the surface does not grow a write path -----------------------------

    async def test_no_tool_offers_a_write(self) -> None:
        """The read-only boundary is visible in the catalogue.

        A client can see, before calling anything, that there is no tool
        for saving, deleting or consenting to anything.
        """
        async with _connected_client() as client:
            for tool in await client.list_tools():
                name = tool.name.lower()
                for forbidden in (
                    "save",
                    "delete",
                    "store",
                    "write",
                    "consent",
                    "approve",
                ):
                    self.assertNotIn(
                        forbidden,
                        name,
                        f"{tool.name} looks like a write on the read-only surface",
                    )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
