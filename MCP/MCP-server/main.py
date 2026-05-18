from fastmcp import FastMCP
from gcp.tools import GCPTools
from loguru import logger

mcp = FastMCP("CloudSense MCP Server")

# ── AWS provider ───────────────────────────────────────────────────────────
try:
    from aws.tools import CloudWatchTools

    aws_tools = CloudWatchTools()
    aws_tools.register(mcp)
    logger.info("AWS tools registered successfully")
except Exception as e:
    logger.error(f"Error initializing AWS tools: {str(e)}")
    raise

# ── GCP provider ──────────────────────────────────────────────────────────
try:
    gcp_tools = GCPTools()
    gcp_tools.register(mcp)
    logger.info("GCP tools registered successfully")
except Exception as e:
    logger.error(f"Error initializing GCP tools: {e}")
    raise

# ── Azure provider ────────────────────────────────────────────────────────
try:
    from azure_provider.tools import AzureTools

    azure_tools = AzureTools()
    azure_tools.register(mcp)
    logger.info("Azure tools registered successfully")
except Exception as e:
    logger.error(f"Error initializing Azure tools: {e}")
    raise


def main():
    """Run the unified AWS + GCP + Azure MCP server."""
    mcp.run(transport="streamable-http", host="0.0.0.0", port=8000)
    logger.info("CloudSense MCP server started")


if __name__ == "__main__":
    main()
