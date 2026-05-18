"""Standalone Azure MCP server entry point (port 8002).

Run with:
    cd MCP-server
    python azure_provider/azure_main.py
"""

import sys
from pathlib import Path

# Allow imports from the MCP-server root when run directly.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastmcp import FastMCP
from loguru import logger

from azure_provider.tools import AzureTools

mcp = FastMCP("CloudSense Azure MCP Server")

try:
    azure_tools = AzureTools()
    azure_tools.register(mcp)
    logger.info("Azure tools registered successfully")
except Exception as e:
    logger.error(f"Error initializing Azure tools: {e}")
    raise


def main() -> None:
    """Run the Azure-only MCP server on port 8002."""
    logger.info("Starting CloudSense Azure MCP server on port 8002")
    mcp.run(transport="streamable-http", host="0.0.0.0", port=8002)


if __name__ == "__main__":
    main()
