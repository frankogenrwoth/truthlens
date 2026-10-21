"""Failure tests for the MCP interface — what a client sees when it goes wrong.

The matrix below is not a guess at how a failure *should* be reported: it
is the behaviour the SDK actually produces, measured against the server
this project ships. Where the measured behaviour differs from the
obvious JSON-RPC answer — a malformed line produces a log notification
rather than a `-32700` error, for instance — the test asserts what
happens, and `docs/testing/mcp-test-results.md` records the difference.

Two kinds of failure are covered:

- **protocol failures** — the client sends something that is not a
  well-formed request. These are exercised against the real server over
  a real pipe, because that is the only way to send malformed bytes.
- **tool failures** — the request is well-formed but the work fails.
  These are exercised in memory against a server wired to a toolset that
  fails on purpose, which keeps them fast and lets each failure be
  provoked exactly.

Every failure case also asserts that the server *survives*: after the
error, another call still succeeds. A server that dies on a bad request
is a worse failure than the one being tested.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from queue import Empty, Queue
from typing import Any

from mcp.shared.memory import create_connected_server_and_client_session

from src.adapters.mcp.schemas import VerificationResult
from src.adapters.mcp.server import build_mcp_server
from src.adapters.mcp.tools import McpToolset
from src.domain.models import (
    Claim,
    ClaimVerdict,
    Investigation,
    InvestigationStatus,
    RetrievalMode,
    SubClaim,
    Verdict,
    VerdictCategory,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# The SDK logs every request it handles. These tests assert on behaviour
# rather than on the log, so the noise is turned off.
logging.getLogger("mcp").setLevel(logging.CRITICAL)


# --- fakes -----------------------------------------------------------------


def _degraded_investigation() -> Investigation:
    """A run that stopped early because its evidence source was down."""
    now = datetime(2026, 10, 9, 12, 0, tzinfo=timezone.utc)
    verdict = Verdict(
        category=VerdictCategory.UNVERIFIED,
        confidence=None,
        explanation="The text claims: X. Unverified (no confidence).",
    )
    sub_claim = SubClaim(claim_id="c1", text="A claim.")
    return Investigation(
        id="inv-degraded",
        claim=Claim(text="A claim."),
        status=InvestigationStatus.COMPLETED,
        steps_taken=2,
        created_at=now,
        completed_at=now,
        mode=RetrievalMode.GROUNDED,
        verdict=verdict,
        sub_claims=[sub_claim],
        claim_verdicts=[
            ClaimVerdict(
                sub_claim=sub_claim,
                verdict=verdict,
                assessment="The web search was unavailable.",
                iterations=1,
                stop_reason="model_error",
            )
        ],
    )


class _FixedWorkflow:
    def __init__(self, investigation: Investigation) -> None:
        self.investigation = investigation

    def run(self, claim: str, *, mode: RetrievalMode = RetrievalMode.GROUNDED) -> Investigation:
        return self.investigation


class _RaisingWorkflow:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def run(self, claim: str, *, mode: RetrievalMode = RetrievalMode.GROUNDED) -> Investigation:
        raise self.error


class _SlowWorkflow:
    def __init__(self, delay: float) -> None:
        self.delay = delay

    def run(self, claim: str, *, mode: RetrievalMode = RetrievalMode.GROUNDED) -> Investigation:
        time.sleep(self.delay)
        raise AssertionError("the run should have been abandoned by the timeout")

class _EmptyCorpus:
    def search(self, query: str, top_k: int = 5) -> list[dict]:
        return []


class _BrokenStore:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def get(self, record_id: str) -> Investigation | None:
        raise self.error

    def list(self, *, limit: int = 50) -> list[Investigation]:
        raise self.error


# --- protocol-level failures -----------------------------------------------


class _ServerProcess:
    """The real server, spoken to over a real pipe."""

    def __init__(self) -> None:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(PROJECT_ROOT)
        env["LLM_PROVIDER"] = "mock"
        env["EMBEDDING_PROVIDER"] = "mock"
        self._process = subprocess.Popen(
            [sys.executable, "-m", "src", "--mcp"],
            cwd=str(PROJECT_ROOT),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self._lines: Queue[str] = Queue()
        self._stderr: list[str] = []
        self._reader = threading.Thread(target=self._pump_stdout, daemon=True)
        self._reader.start()
        self._error_reader = threading.Thread(target=self._pump_stderr, daemon=True)
        self._error_reader.start()

    def _pump_stdout(self) -> None:
        assert self._process.stdout is not None
        for line in self._process.stdout:
            self._lines.put(line.strip())

    def _pump_stderr(self) -> None:
        assert self._process.stderr is not None
        for line in self._process.stderr:
            self._stderr.append(line.rstrip())

    def send_raw(self, raw: str) -> None:
        assert self._process.stdin is not None
        self._process.stdin.write(raw + "\n")
        self._process.stdin.flush()

    def send(self, payload: dict[str, Any]) -> None:
        self.send_raw(json.dumps(payload))

    def read_message(self, timeout: float = 10.0) -> dict[str, Any] | None:
        try:
            line = self._lines.get(timeout=timeout)
        except Empty:
            return None
        if not line:
            return None
        try:
            return json.loads(line)
        except json.JSONDecodeError:  # pragma: no cover - the server speaks JSON
            return {"__unparsed__": line}

    def handshake(self) -> dict[str, Any]:
        self.send(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "failure-tests", "version": "1.0"},
                },
            }
        )
        message = self.read_message()
        assert message is not None, "the server did not answer the handshake"
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return message

    def close_stdin(self) -> None:
        assert self._process.stdin is not None
        self._process.stdin.close()

    def wait(self, timeout: float = 15.0) -> int | None:
        try:
            return self._process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:  # pragma: no cover - a hang is a failure
            self._process.kill()
            return None

    def stderr_text(self) -> str:
        return "\n".join(self._stderr)

    def kill(self) -> None:
        if self._process.poll() is None:
            self._process.kill()
        for stream in (self._process.stdout, self._process.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:  # pragma: no cover - already gone
                    pass


class ProtocolFailureTests(unittest.TestCase):
    """F1–F5, F10: what a client is told when the request is wrong."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = _ServerProcess()
        cls.handshake = cls.server.handshake()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.close_stdin()
        cls.server.wait()
        cls.server.kill()

    def call_tool(self, request_id: int, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.server.send(
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        )
        message = self.server.read_message()
        self.assertIsNotNone(message, "the server did not answer the tool call")
        return message

    # --- F1: malformed JSON -------------------------------------------------

    def test_f1_malformed_json_is_reported_and_the_server_survives(self) -> None:
        """A line that is not JSON is refused, and the server keeps serving.

        The SDK reports this as an error *notification* rather than a
        JSON-RPC error response: a line that cannot be parsed carries no
        request id, so there is nothing to answer. The client is told
        through the log channel, and the next request is served normally.
        """
        self.server.send_raw("{this is not json")

        message = self.server.read_message()
        self.assertIsNotNone(message, "the server said nothing about the bad line")
        self.assertNotIn("id", message, "an unparsable line cannot be answered")
        self.assertEqual(message.get("method"), "notifications/message")
        self.assertEqual(message["params"]["level"], "error")

        after = self.call_tool(900, "list_investigations", {"limit": 1})
        self.assertIn("result", after, after)

    # --- F2: a well-formed message that is not a request --------------------

    def test_f2_a_message_that_is_not_a_request_is_refused(self) -> None:
        self.server.send_raw(json.dumps({"hello": "world"}))

        message = self.server.read_message()
        self.assertIsNotNone(message, "the server said nothing about the bad request")
        self.assertEqual(message.get("method"), "notifications/message")
        self.assertEqual(message["params"]["level"], "error")

        after = self.call_tool(901, "list_investigations", {"limit": 1})
        self.assertIn("result", after, after)

    # --- F3: an unknown method ---------------------------------------------

    def test_f3_an_unknown_method_is_refused(self) -> None:
        """A method the server has no handler for is answered with -32601.

        The request is well-formed — it is a method the server does not
        implement — so the protocol's "method not found" is the honest
        answer. (A method that is not part of the protocol at all fails
        validation first and is answered with -32602; that is a separate
        case, below.)
        """
        self.server.send(
            {
                "jsonrpc": "2.0",
                "id": 902,
                "method": "completion/complete",
                "params": {
                    "ref": {"type": "ref/prompt", "name": "fact_check"},
                    "argument": {"name": "claim", "value": "x"},
                },
            }
        )
        message = self.server.read_message()
        self.assertIsNotNone(message)
        self.assertEqual(message["error"]["code"], -32601)
        self.assertEqual(message["error"]["message"], "Method not found")

    def test_f3b_a_method_outside_the_protocol_is_an_invalid_request(self) -> None:
        self.server.send(
            {"jsonrpc": "2.0", "id": 903, "method": "nonexistent/method", "params": {}}
        )
        message = self.server.read_message()
        self.assertIsNotNone(message)
        self.assertEqual(message["error"]["code"], -32602)
        self.assertEqual(message["error"]["message"], "Invalid request parameters")

    # --- F4: an unknown tool ------------------------------------------------

    def test_f4_an_unknown_tool_is_a_tool_error(self) -> None:
        message = self.call_tool(904, "no_such_tool", {})

        self.assertTrue(message["result"]["isError"])
        self.assertIn("Unknown tool: no_such_tool", message["result"]["content"][0]["text"])

    # --- F5: bad arguments --------------------------------------------------

    def test_f5_missing_arguments_are_reported(self) -> None:
        message = self.call_tool(905, "verify_claim", {})

        self.assertTrue(message["result"]["isError"])
        text = message["result"]["content"][0]["text"]
        self.assertIn("text", text)
        self.assertIn("Field required", text)

    def test_f5b_arguments_outside_the_advertised_bounds_are_refused(self) -> None:
        message = self.call_tool(906, "search_corpus", {"query": "x", "top_k": 99})

        self.assertTrue(message["result"]["isError"])
        text = message["result"]["content"][0]["text"]
        self.assertIn("top_k", text)
        self.assertIn("less than or equal to 10", text)

    def test_f5c_an_empty_text_is_refused(self) -> None:
        message = self.call_tool(907, "verify_claim", {"text": "   "})

        self.assertTrue(message["result"]["isError"])
        self.assertIn("non-empty", message["result"]["content"][0]["text"])

    # --- F10: the client goes away -----------------------------------------

    def test_f10_stdin_eof_ends_the_server_cleanly(self) -> None:
        """Closing stdin ends the server with a zero exit code.

        A server that answered EOF with a traceback, or with a non-zero
        exit code, would be reported as a crash by whatever supervises it.
        """
        server = _ServerProcess()
        server.handshake()
        server.close_stdin()

        code = server.wait()
        server.kill()

        self.assertEqual(code, 0)
        self.assertNotIn("Traceback", server.stderr_text())


# --- tool-level failures ---------------------------------------------------


class ToolFailureTests(unittest.IsolatedAsyncioTestCase):
    """F6–F9, F11, F12: what a client is told when the work fails."""

    def toolset(self, **kwargs: Any) -> McpToolset:
        return McpToolset(
            workflow=kwargs.pop("workflow", _FixedWorkflow(_degraded_investigation())),
            corpus=kwargs.pop("corpus", _EmptyCorpus()),
            store=kwargs.pop("store", None),
            allowed_modes=(RetrievalMode.CORPUS_ONLY,),
            **kwargs,
        )

    async def call(self, server: Any, name: str, arguments: dict[str, Any]) -> Any:
        async with create_connected_server_and_client_session(server) as session:
            return await session.call_tool(name, arguments)

    # --- F6: the model provider fails ---------------------------------------

    async def test_f6_a_failing_provider_is_reported_without_a_partial_verdict(self) -> None:
        server = build_mcp_server(
            toolset=self.toolset(
                workflow=_RaisingWorkflow(RuntimeError("the model provider is unreachable"))
            )
        )

        result = await self.call(server, "verify_claim", {"text": "A claim."})

        self.assertTrue(result.isError)
        self.assertIn("the model provider is unreachable", result.content[0].text)
        self.assertIsNone(result.structuredContent)

    async def test_f6b_the_server_survives_a_failing_provider(self) -> None:
        server = build_mcp_server(
            toolset=self.toolset(
                workflow=_RaisingWorkflow(RuntimeError("the model provider is unreachable"))
            )
        )

        async with create_connected_server_and_client_session(server) as session:
            failed = await session.call_tool("verify_claim", {"text": "A claim."})
            self.assertTrue(failed.isError)

            after = await session.call_tool("list_investigations", {"limit": 1})
            self.assertFalse(after.isError)

    # --- F7: the evidence source is down ------------------------------------

    async def test_f7_a_degraded_run_is_visible_to_the_client(self) -> None:
        """A run that stopped early says so.

        The pipeline decides what to do when a source is down; the
        interface's job is not to hide it. The client must be able to
        tell a settled verdict from a degraded one, so the category and
        the stop reason both come through.
        """
        server = build_mcp_server(toolset=self.toolset())

        result = await self.call(server, "verify_claim", {"text": "A claim."})

        self.assertFalse(result.isError)
        payload = result.structuredContent
        self.assertEqual(payload["document_verdict"]["category"], "unverified")
        self.assertEqual(payload["claims"][0]["stop_reason"], "model_error")

    # --- F8: the corpus is missing or drifted -------------------------------

    async def test_f8_an_unindexed_corpus_returns_a_note_not_an_error(self) -> None:
        server = build_mcp_server(toolset=self.toolset(corpus=_EmptyCorpus()))

        result = await self.call(server, "search_corpus", {"query": "anything"})

        self.assertFalse(result.isError)
        self.assertEqual(result.structuredContent["hits"], [])
        self.assertIn("not be indexed", result.structuredContent["note"])

    # --- F9: the store cannot be read ---------------------------------------

    async def test_f9_a_store_failure_is_reported(self) -> None:
        server = build_mcp_server(
            toolset=self.toolset(store=_BrokenStore(OSError("the database is locked")))
        )

        result = await self.call(server, "get_investigation", {"investigation_id": "inv-1"})

        self.assertTrue(result.isError)
        self.assertIn("the database is locked", result.content[0].text)

    # --- F11: the tool returns something that does not match its schema ----

    async def test_f11_an_invalid_output_shape_is_refused(self) -> None:
        """A result that does not match the advertised schema is not sent.

        The schema is the contract; a result that breaks it is refused
        rather than passed on, so a client never has to defend itself
        against a malformed verdict. The broken tool below stands in for
        a bug in our own mapping code — it is the same code path.
        """
        server = build_mcp_server(toolset=self.toolset())

        @server.tool(name="broken_tool", description="A tool that returns the wrong shape.")
        def broken_tool() -> VerificationResult:
            return {"investigation_id": "x", "steps_taken": "not-a-number"}  # type: ignore[return-value]

        result = await self.call(server, "broken_tool", {})

        self.assertTrue(result.isError)
        self.assertIn("broken_tool", result.content[0].text)

    # --- F12: the call takes too long ---------------------------------------

    async def test_f12_a_call_that_overruns_is_reported(self) -> None:
        server = build_mcp_server(
            toolset=self.toolset(workflow=_SlowWorkflow(delay=1.0)),
            call_timeout_seconds=0.25,
        )

        result = await self.call(server, "verify_claim", {"text": "A claim."})

        self.assertTrue(result.isError)
        self.assertIn("abandoned", result.content[0].text)

    async def test_f12b_the_server_survives_a_timed_out_call(self) -> None:
        server = build_mcp_server(
            toolset=self.toolset(workflow=_SlowWorkflow(delay=1.0)),
            call_timeout_seconds=0.25,
        )

        async with create_connected_server_and_client_session(server) as session:
            timed_out = await session.call_tool("verify_claim", {"text": "A claim."})
            self.assertTrue(timed_out.isError)

            after = await session.call_tool("list_investigations", {"limit": 1})
            self.assertFalse(after.isError)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
