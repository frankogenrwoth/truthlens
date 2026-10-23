"""Drive the TruthLens MCP server over stdio and record the session.

The script starts the server the way a real MCP client would — as a
child process speaking JSON-RPC over pipes — and then walks the surface
end to end:

    initialize -> tools/list -> resources/list -> prompts/list
               -> tools/call (search_corpus)
               -> tools/call (verify_claim)
               -> tools/call (list_investigations)
               -> tools/call (get_investigation)

Every step is appended to a JSONL transcript under `evidence/traces/`,
so the session can be reviewed later without re-running it.

Usage:

    python scripts/mcp_demo.py                 # use the configured providers
    python scripts/mcp_demo.py --mock          # fully offline, mock providers
    python scripts/mcp_demo.py --claim "..."   # verify a different claim

`--mock` forces the mock LLM and the mock embedding client, which makes
the run reproducible without a network connection. The corpus search in a
mock run returns the mock embedding's nearest neighbours, which are
*not* semantically meaningful: the index was built with a real
embedding model. The verdict run is unaffected.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.adapters.mcp.client import TruthLensMcpClient

TRANSCRIPT_DIR = PROJECT_ROOT / "evidence" / "traces"

DEFAULT_CLAIM = (
    "The President of Uganda is elected for a five-year term and may be "
    "re-elected once."
)


class Transcript:
    """A JSONL transcript of the session, written as it happens."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lines: list[str] = []

    def record(self, step: str, **fields: Any) -> None:
        entry = {"step": step, **fields}
        self._lines.append(json.dumps(entry, default=str))

    def write(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("\n".join(self._lines) + "\n", encoding="utf-8")
        return self.path


def _server_env(mock: bool) -> dict[str, str]:
    """The environment the server is started with."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PROJECT_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    if mock:
        env["LLM_PROVIDER"] = "mock"
        env["EMBEDDING_PROVIDER"] = "mock"
    return env


def _result_payload(result: Any) -> dict[str, Any]:
    """The interesting parts of a tool result."""
    return {
        "is_error": bool(result.isError),
        "structured": result.structuredContent,
        "text": "\n".join(
            block.text for block in result.content if getattr(block, "type", "") == "text"
        )[:4000],
    }


async def run(claim: str, mock: bool, transcript: Transcript) -> int:
    """Drive the server and record every step."""
    async with TruthLensMcpClient(env=_server_env(mock)) as client:
        transcript.record(
            "initialize",
            server=client.identity.as_dict(),
            mode="mock" if mock else "configured",
        )
        print(f"server: {client.identity.name} {client.identity.version}")

        tools = await client.list_tools()
        transcript.record(
            "tools/list",
            tools=[
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.inputSchema,
                    "output_schema": tool.outputSchema,
                    "annotations": tool.annotations.model_dump(exclude_none=True)
                    if tool.annotations
                    else None,
                }
                for tool in tools
            ],
        )
        print(f"tools: {', '.join(tool.name for tool in tools)}")

        resources = await client.list_resources()
        templates = await client.list_resource_templates()
        prompts = await client.list_prompts()
        transcript.record(
            "resources/list",
            resources=[str(item.uri) for item in resources],
            templates=[item.uriTemplate for item in templates],
        )
        transcript.record(
            "prompts/list",
            prompts=[
                {"name": item.name, "arguments": [arg.name for arg in item.arguments or []]}
                for item in prompts
            ],
        )
        print(f"resources: {len(resources)} + {len(templates)} template(s); "
              f"prompts: {len(prompts)}")

        search = await client.call_tool(
            "search_corpus",
            {"query": "presidential term and re-election", "top_k": 3},
        )
        transcript.record(
            "tools/call",
            tool="search_corpus",
            arguments={"query": "presidential term and re-election", "top_k": 3},
            result=_result_payload(search),
        )
        print(f"search_corpus: is_error={search.isError}")

        verification = await client.call_tool(
            "verify_claim",
            {"text": claim, "mode": "corpus-only"},
        )
        transcript.record(
            "tools/call",
            tool="verify_claim",
            arguments={"text": claim, "mode": "corpus-only"},
            result=_result_payload(verification),
        )
        print(f"verify_claim: is_error={verification.isError}")

        listing = await client.call_tool("list_investigations", {"limit": 5})
        transcript.record(
            "tools/call",
            tool="list_investigations",
            arguments={"limit": 5},
            result=_result_payload(listing),
        )
        print(f"list_investigations: is_error={listing.isError}")

        stored = (listing.structuredContent or {}).get("investigations") or []
        if stored:
            identifier = stored[0].get("id", "")
            detail = await client.call_tool("get_investigation", {"investigation_id": identifier})
            transcript.record(
                "tools/call",
                tool="get_investigation",
                arguments={"investigation_id": identifier},
                result=_result_payload(detail),
            )
            print(f"get_investigation({identifier}): is_error={detail.isError}")

        if resources:
            contents = await client.read_resource(str(resources[0].uri))
            transcript.record(
                "resources/read",
                uri=str(resources[0].uri),
                contents=[
                    getattr(item, "text", "")[:2000] for item in contents
                ],
            )
            print(f"read {resources[0].uri}")

        if prompts:
            rendered = await client.get_prompt("fact_check", {"claim": claim})
            transcript.record(
                "prompts/get",
                name="fact_check",
                messages=[
                    {"role": message.role, "content": getattr(message.content, "text", "")}
                    for message in rendered.messages
                ],
            )
            print("rendered prompt: fact_check")

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claim", default=DEFAULT_CLAIM, help="the claim to verify")
    parser.add_argument(
        "--mock",
        action="store_true",
        help="force the mock LLM and embedding clients (offline, reproducible)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="where to write the transcript (default: evidence/traces/mcp-session-*.jsonl)",
    )
    args = parser.parse_args(argv)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = args.out or TRANSCRIPT_DIR / f"mcp-session-{stamp}.jsonl"
    transcript = Transcript(out)

    code = asyncio.run(run(args.claim, args.mock, transcript))
    path = transcript.write()
    print(f"transcript: {path}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
