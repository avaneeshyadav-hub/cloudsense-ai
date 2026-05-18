from fastmcp import FastMCP
from loguru import logger

mcp = FastMCP("CloudSense GCP MCP Server")

try:
    from gcp.tools import GCPTools

    gcp_tools = GCPTools()
    gcp_tools.register(mcp)
    logger.info("GCP tools registered successfully")
except Exception as e:
    logger.error(f"Error initializing GCP tools: {str(e)}")
    raise


def main():
    """Run the GCP-only MCP server on port 8001."""
    logger.info("Starting CloudSense GCP MCP server on port 8001")
    mcp.run(transport="streamable-http", host="0.0.0.0", port=8001)


if __name__ == "__main__":
    main()
