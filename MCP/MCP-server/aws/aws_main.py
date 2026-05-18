from fastmcp import FastMCP
from loguru import logger

mcp = FastMCP("CloudSense AWS MCP Server")

try:
    from aws.tools import CloudWatchTools

    aws_tools = CloudWatchTools()
    aws_tools.register(mcp)
    logger.info("AWS tools registered successfully")
except Exception as e:
    logger.error(f"Error initializing AWS tools: {str(e)}")
    raise


def main():
    """Run the AWS-only MCP server on port 8000."""
    logger.info("Starting CloudSense AWS MCP server on port 8000")
    mcp.run(transport="streamable-http", host="0.0.0.0", port=8000)


if __name__ == "__main__":
    main()
