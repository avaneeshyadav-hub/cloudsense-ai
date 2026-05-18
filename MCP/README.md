# CloudSense MCP — Server & Client

The MCP (Model Context Protocol) layer provides a tool-calling interface to AWS services. An **MCP server** exposes cloud tools via FastMCP over HTTP, and an **MCP client** runs an agentic loop that connects a Cerebras-hosted LLM to those tools.

## Architecture

```
┌──────────────────────┐     HTTP (port 8000)     ┌──────────────────────────┐
│    MCP Client         │ ◄──────────────────────► │     MCP Server            │
│  (agentic loop)       │       /mcp               │   (FastMCP + boto3)       │
│  - Cerebras LLM       │                          │   - aws/ tools            │
│  - tool call routing   │                          │   - gcp/ (future)         │
│                        │                          │   - azure/ (future)       │
└──────────────────────┘                          └──────────────────────────┘

> **Note:** GCP is currently exposed **only through the dashboard collector**
> (see `server/app/providers/gcp/`). MCP-based chat tools are AWS-only today;
> a GCP tool surface is planned but not yet implemented.
         ▲                                                    ▲
         │                                                    │
  FastAPI backend calls                              Credentials passed as
  run_agent() directly                               tool arguments (or
  (in-process import)                                fallback to .env)
```

### Credential Flow

1. The **FastAPI backend** (`chat_service.py`) imports `run_agent()` from `MCP-client/client.py`.
2. Before calling `run_agent()`, the backend fetches the current user's AWS credentials from the `cloud_configurations` database table and decrypts them.
3. The credentials dict (`{accessKeyId, secretAccessKey, sessionToken}`) is passed to `run_agent(query, credentials=...)`.
4. The MCP client injects `credentials` into every MCP tool call's arguments.
5. On the MCP server side, each tool passes `credentials` to `get_aws_client_with_role()`, which creates a boto3 session directly from the temporary credentials — **no STS call needed**.
6. If `credentials` is `None` (standalone/dev usage), the MCP server falls back to its `.env`-based STS AssumeRole flow.

## Project Structure

```
MCP/
├── README.md                  # This file
├── MCP-server/
│   ├── main.py                # Entrypoint — registers provider tools with FastMCP
│   ├── core/                  # Shared, provider-agnostic utilities
│   │   ├── __init__.py
│   │   ├── aws_auth.py        # get_aws_client_with_role() — credential handling
│   │   ├── logging_utils.py   # Loguru logger factory
│   │   ├── sql_utils.py       # SQLite session DB for large API responses
│   │   └── models.py          # Shared Pydantic models (Dimension, MetricData, etc.)
│   ├── aws/                   # AWS provider tools
│   │   ├── __init__.py
│   │   ├── tools.py           # CloudWatchTools class — all 9 registered tools
│   │   ├── permissions.py     # AWS_REQUIRED_PERMISSIONS constant
│   │   ├── constants.py       # Analysis and threshold constants
│   │   ├── aws_service_base.py# Response formatting, date ranges, pagination
│   │   ├── metric_analyzer.py # Statistical metric analysis
│   │   ├── metric_data_decomposer.py  # Seasonality / trend detection
│   │   ├── cloudformation_template_generator.py
│   │   └── data/
│   │       └── dummy_data.json# Alarm recommendation metadata
│   ├── gcp/                   # Future — placeholder
│   │   └── __init__.py
│   └── azure/                 # Future — placeholder
│       └── __init__.py
└── MCP-client/
    └── client.py              # Agentic loop: Cerebras LLM ↔ MCP tool calls
```

## Registered Tools

All tools are registered in `aws/tools.py` via `CloudWatchTools.register(mcp)`:

| Tool | AWS Service | Description |
|------|-------------|-------------|
| `get_metric_data` | CloudWatch | Retrieve metric data (standard or Metrics Insights mode) |
| `analyze_metric` | CloudWatch | Analyse metric for seasonality, trend, and statistics |
| `get_recommended_metric_alarms` | CloudWatch | Recommend alarm configurations for a metric |
| `list_ec2_instances` | EC2 | List all EC2 instances in a region |
| `get_cost_and_usage` | Cost Explorer | Retrieve cost and usage data with grouping/filtering |
| `get_cost_forecast` | Cost Explorer | Forecast future AWS costs |
| `get_dimension_values` | Cost Explorer | List available dimension values (services, regions, etc.) |
| `get_cost_categories` | Cost Explorer | List or query cost categories |
| `get_anomalies` | Cost Explorer | Retrieve cost anomalies with root causes |

Every tool accepts an optional `credentials: dict` parameter. When provided, the tool uses those pre-assumed temporary credentials directly. When `None`, it falls back to STS AssumeRole via `.env` variables.

## Required AWS Permissions

See `aws/permissions.py` for the canonical list:

```
ec2:DescribeRegions
ec2:DescribeInstances
cloudwatch:GetMetricData
cloudwatch:DescribeAlarms
ce:GetCostAndUsage
ce:GetCostForecast
ce:GetDimensionValues
ce:GetCostCategories
ce:GetAnomalies
```

## Running the MCP Server

```bash
cd MCP/MCP-server
pip install -r requirements.txt
python main.py
```

The server starts on `http://0.0.0.0:8000` with the `/mcp` endpoint for tool calls.

## Adding a New Provider

1. Create a new directory under `MCP/MCP-server/` (e.g. `gcp/`).
2. Implement a tools class with a `register(mcp)` method.
3. Import and register it in `main.py`.
4. Add any shared utilities to `core/`.
5. Update `aws/permissions.py` (or create a provider-specific permissions file) as needed.
