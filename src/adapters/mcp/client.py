"""A thin MCP client for the TruthLens stdio server.

The demo script and the round-trip test both need to talk to the server
the way a real MCP client would: spawn it, handshake, list the tools,
call one, read a resource, render a prompt.

This module is that client and nothing more. It adds no behaviour of
its own, so the round-trip test exercises the same path a third-party
agent would take — spawn the process, speak JSON-RPC over its pipes —
rather than a shortcut through the server's internals.
"""

from __future__ import annotations

import os
import sys
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence, TextIO

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import (
    CallToolResult,
    GetPromptResult,
    Prompt,
    Resource,
    ResourceTemplate,
    Tool,
)

#: The repository root, so the spawned server can import `src`.
PROJECT_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class ServerIdentity:
    """Who answered the handshake."""

    name: str
    version: str
    instructions: str

    def as_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "version": self.version,
            "instructions": self.instructions,
        }


class TruthLensMcpClient:
    """A client for the TruthLens MCP server over stdio.

    Use it as an async context manager; the handshake happens on entry:

        async with TruthLensMcpClient() as client:
            tools = await client.list_tools()
            result = await client.call_tool("search_corpus", {"query": "..."})

    The server is spawned as `python -m src --mcp`, with the repository
    root on `PYTHONPATH` so it imports the same code the tests do.
    """

    def __init__(
        self,
        *,
        command: str | None = None,
        server_args: Sequence[str] = ("-m", "src", "--mcp"),
        env: dict[str, str] | None = None,
        cwd: Path | str | None = None,
        errlog: TextIO | None = None,
    ) -> None:
        self._command = command or sys.executable
        self._server_args = list(server_args)
        self._env = env
        self._cwd = Path(cwd) if cwd is not None else PROJECT_ROOT
        self._errlog = errlog if errlog is not None else sys.stderr
        self._stack = AsyncExitStack()
        self._session: ClientSession | None = None
        self._identity: ServerIdentity | None = None

    # --- lifecycle ---------------------------------------------------------

    async def __aenter__(self) -> TruthLensMcpClient:
        parameters = StdioServerParameters(
            command=self._command,
            args=self._server_args,
            env=self._server_env(),
            cwd=str(self._cwd),
        )
        read, write = await self._stack.enter_async_context(
            stdio_client(parameters, errlog=self._errlog)
        )
        self._session = await self._stack.enter_async_context(
            ClientSession(read, write)
        )
        result = await self._session.initialize()
        self._identity = ServerIdentity(
            name=result.serverInfo.name,
            version=result.serverInfo.version,
            instructions=result.instructions or "",
        )
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self._stack.aclose()
        self._session = None

    def _server_env(self) -> dict[str, str]:
        """The server's environment, with the repository importable."""
        env = dict(self._env) if self._env is not None else dict(os.environ)
        existing = env.get("PYTHONPATH", "")
        parts = [str(self._cwd), *(p for p in existing.split(os.pathsep) if p)]
        env["PYTHONPATH"] = os.pathsep.join(parts)
        return env

    @property
    def identity(self) -> ServerIdentity:
        if self._identity is None:
            raise RuntimeError("The client is not connected; use `async with`.")
        return self._identity

    @property
    def session(self) -> ClientSession:
        if self._session is None:
            raise RuntimeError("The client is not connected; use `async with`.")
        return self._session

    # --- operations --------------------------------------------------------

    async def list_tools(self) -> list[Tool]:
        return list((await self.session.list_tools()).tools)

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> CallToolResult:
        return await self.session.call_tool(name, arguments or {})

    async def list_resources(self) -> list[Resource]:
        return list((await self.session.list_resources()).resources)

    async def list_resource_templates(self) -> list[ResourceTemplate]:
        return list((await self.session.list_resource_templates()).resourceTemplates)

    async def read_resource(self, uri: str) -> list[Any]:
        return list((await self.session.read_resource(uri)).contents)

    async def list_prompts(self) -> list[Prompt]:
        return list((await self.session.list_prompts()).prompts)

    async def get_prompt(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
    ) -> GetPromptResult:
        return await self.session.get_prompt(name, arguments or {})
