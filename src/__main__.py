"""Allows `python -m src` to invoke the CLI, HTTP API (`--serve`), or MCP
server (`--mcp`, with `--mcp-transport` for stdio or Streamable HTTP)."""
import sys

from src.main import main

main(sys.argv[1:])