"""
MCP Dispatcher.

Sits between the LLM brain (llm_tool_registry.run_unified_agent) and the
individual MCP executor clients (AWSMCPClient, GCPMCPClient).

Responsibilities:
  - Register one or more MCP executor clients with their credentials.
  - Expose a merged tool list so the LLM sees all available tools at once.
  - Route every tool call the LLM requests to the correct client.
  - Close all client connections on cleanup.

The LLM loop in run_unified_agent has zero knowledge of which provider owns
which tool, what server URLs exist, or how credentials are structured — all of
that is encapsulated here.

Adding a new provider (e.g. Azure):
  1. Implement AzureMCPClient in azure_client/client.py following the same interface.
  2. In run_unified_agent, instantiate it and call dispatcher.register().
  No other changes needed.
"""

import json
import logging
from typing import Any

logger = logging.getLogger(__name__)


class MCPDispatcher:
    """
    Registry and router for MCP executor clients.

    Usage:
        dispatcher = MCPDispatcher()
        await dispatcher.register(AWSMCPClient(), credentials=aws_creds)
        await dispatcher.register(GCPMCPClient(), credentials=gcp_creds)

        all_tools  = await dispatcher.list_all_tools()
        tool_str   = dispatcher.get_tool_names_str("aws")
        result_str = await dispatcher.dispatch("list_ec2_instances", args)

        await dispatcher.close_all()
    """

    def __init__(self):
        # List of connected client entries:
        # {"client": <MCPClient>, "credentials": <dict|None>, "tool_names": set[str]}
        self._entries: list[dict] = []

    # ── registration ─────────────────────────────────────────────────────────

    async def register(self, client, *, credentials: dict | None = None) -> None:
        """
        Connect a client to its MCP server, discover its tools, and register it.

        If the server is unreachable the client is skipped with a warning so the
        dispatcher continues to serve tools from any remaining healthy clients.
        """
        try:
            await client.connect()
            tools = await client.list_tools()
            tool_names = {t.name for t in tools}
            self._entries.append({
                "client": client,
                "credentials": credentials,
                "tool_names": tool_names,
                "tools": tools,
            })
            logger.info(
                "MCPDispatcher: registered %s with %d tools: %s",
                client.provider, len(tool_names), sorted(tool_names),
            )
        except Exception as exc:
            logger.warning(
                "MCPDispatcher: could not register %s — server unreachable: %s",
                getattr(client, "provider", "unknown"), exc,
            )

    # ── tool discovery ────────────────────────────────────────────────────────

    async def list_all_tools(self) -> list:
        """Return the merged tool list from all registered clients."""
        merged = []
        for entry in self._entries:
            merged.extend(entry["tools"])
        return merged

    def get_tool_names_str(self, provider: str) -> str:
        """
        Return a comma-separated string of tool names for the given provider.
        Used to inject live tool names into the LLM system prompt.
        Returns "(unavailable)" if the provider has no registered entry.
        """
        for entry in self._entries:
            if entry["client"].provider == provider:
                return ", ".join(sorted(entry["tool_names"]))
        return "(unavailable)"

    def all_tool_names(self) -> set[str]:
        """Return the union of all tool names across all registered clients."""
        names: set[str] = set()
        for entry in self._entries:
            names |= entry["tool_names"]
        return names

    # ── tool execution ────────────────────────────────────────────────────────

    async def dispatch(self, tool_name: str, args: dict[str, Any]) -> str:
        """
        Find the client that owns *tool_name*, inject its credentials, and
        execute the tool call. Returns the result as a plain string.

        Returns an error string (never raises) so the LLM always gets a
        message it can reason about and relay to the user.
        """
        for entry in self._entries:
            if tool_name in entry["tool_names"]:
                call_args = dict(args)
                if entry["credentials"]:
                    call_args["credentials"] = entry["credentials"]
                try:
                    result = await entry["client"].call_tool(tool_name, call_args)
                    return result
                except Exception as exc:
                    logger.error(
                        "MCPDispatcher: tool '%s' raised %s: %s",
                        tool_name, type(exc).__name__, exc,
                    )
                    return f"Error calling tool '{tool_name}': {exc}"

        return (
            f"Tool '{tool_name}' is unavailable — "
            "its MCP server may not be running."
        )

    # ── cleanup ───────────────────────────────────────────────────────────────

    async def close_all(self) -> None:
        """Disconnect all registered clients."""
        for entry in self._entries:
            try:
                await entry["client"].disconnect()
            except Exception as exc:
                logger.debug(
                    "MCPDispatcher: error closing %s: %s",
                    entry["client"].provider, exc,
                )
        self._entries.clear()
