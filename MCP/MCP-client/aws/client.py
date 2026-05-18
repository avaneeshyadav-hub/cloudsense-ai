"""
AWS MCP Executor Client.

Pure MCP connection and tool execution for the CloudSense AWS MCP server
(port 8000). Contains no LLM logic — that lives in llm_tool_registry.py.

Interface expected by MCPDispatcher:
    client.provider          → "aws"
    await client.connect()   → open fastmcp.Client connection
    await client.disconnect()→ close connection
    await client.list_tools()→ return raw MCP tool list
    await client.call_tool(name, args) → execute tool, return result str

For a standalone test that includes the full agentic LLM loop, run:
    python aws/test.py
"""

import sys
import json
import logging
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastmcp import Client
from llm_tool_registry import AWS_MCP_SERVER_URL, compress_tool_result

logger = logging.getLogger(__name__)


class AWSMCPClient:
    """
    Executor for the AWS MCP server.

    Manages the fastmcp.Client connection lifecycle and exposes a single
    call_tool() method that the MCPDispatcher calls after the LLM has decided
    which tool to invoke and with what arguments.
    """

    provider = "aws"

    def __init__(self, server_url: str = AWS_MCP_SERVER_URL):
        self.server_url = server_url
        self._client: Client | None = None

    # ── lifecycle ─────────────────────────────────────────────────────────────

    async def connect(self) -> None:
        """Open a streaming HTTP connection to the AWS MCP server."""
        self._client = Client(self.server_url)
        await self._client.__aenter__()
        logger.info("AWSMCPClient: connected to %s", self.server_url)

    async def disconnect(self) -> None:
        """Close the connection."""
        if self._client is not None:
            try:
                await self._client.__aexit__(None, None, None)
            except Exception as exc:
                logger.debug("AWSMCPClient: disconnect error: %s", exc)
            self._client = None

    # ── tool discovery ────────────────────────────────────────────────────────

    async def list_tools(self) -> list:
        """Return the tool list exposed by the AWS MCP server."""
        self._ensure_connected()
        return await self._client.list_tools()

    # ── tool execution ────────────────────────────────────────────────────────

    async def call_tool(self, tool_name: str, args: dict) -> str:
        """
        Execute a single tool call on the AWS MCP server and return the result
        as a plain string, compressed to reduce token usage.
        """
        self._ensure_connected()

        result = await self._client.call_tool(tool_name, args)

        if result.content:
            raw = result.content[0].text
        elif hasattr(result, "data"):
            raw = json.dumps(result.data)
        else:
            raw = str(result)

        compressed = compress_tool_result(tool_name, raw)
        if len(compressed) > 1500:
            compressed = compressed[:1500] + "\n... [truncated]"

        return compressed

    # ── internal ──────────────────────────────────────────────────────────────

    def _ensure_connected(self) -> None:
        if self._client is None:
            raise RuntimeError(
                "AWSMCPClient is not connected. Call await client.connect() first."
            )
