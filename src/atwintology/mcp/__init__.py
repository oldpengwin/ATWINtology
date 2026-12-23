"""Read-only MCP attachment for ATWINtology's lexicon and language grammar."""

from .server import AtwinMcpTools, McpSession, build_server, main

__all__ = ["AtwinMcpTools", "McpSession", "build_server", "main"]
