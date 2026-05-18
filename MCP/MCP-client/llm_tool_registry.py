"""
Shared registry for the CloudSense MCP clients.

Providers:
  cerebras  → native function calling (default)
  anthropic → native tool use
  novita    → prompt-injected plain-text tool calling
              (Novita models return finish_reason='stop' + tool_calls=None —
               they do NOT support the OpenAI function-calling protocol.
               We work around this by injecting a tool catalogue + JSON
               instruction block into the system prompt and parsing the
               model's plain-text JSON response on every turn.)

Set LLM_PROVIDER in .env to choose.
"""

import os
import re
import uuid
import json
import logging
from datetime import date
from pathlib import Path

from cerebras.cloud.sdk import Cerebras
from dotenv import load_dotenv

_project_root = Path(__file__).resolve().parent.parent.parent
load_dotenv(_project_root / ".env")
load_dotenv(_project_root / "server" / ".env")

logger = logging.getLogger(__name__)

# ── server endpoints ──────────────────────────────────────────────────────────

AWS_MCP_SERVER_URL   = "http://localhost:8000/mcp"
GCP_MCP_SERVER_URL   = "http://localhost:8001/mcp"
AZURE_MCP_SERVER_URL = "http://localhost:8002/mcp"

# ── model / loop config ───────────────────────────────────────────────────────

MODEL           = os.environ.get("CEREBRAS_MODEL",       "llama3.1-8b")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL_NAME", "claude-sonnet-4-6")
NOVITA_MODEL    = os.environ.get("NOVITA_MODEL",          "meta-llama/llama-3.3-70b-instruct")
NOVITA_BASE_URL = os.environ.get("NOVITA_BASE_URL",       "https://api.novita.ai/openai")

MAX_AGENT_ITERATIONS = 20

# ── LLM clients ───────────────────────────────────────────────────────────────

_cerebras_client  = None
_anthropic_client = None
_novita_client    = None


def get_cerebras_client() -> Cerebras:
    global _cerebras_client
    if _cerebras_client is None:
        api_key = os.environ.get("CEREBRAS_API_KEY")
        if not api_key:
            raise RuntimeError("CEREBRAS_API_KEY is not set.")
        _cerebras_client = Cerebras(api_key=api_key)
    return _cerebras_client


def get_anthropic_client():
    global _anthropic_client
    if _anthropic_client is None:
        try:
            from anthropic import Anthropic
        except ImportError as e:
            raise RuntimeError("Run: pip install 'anthropic>=0.30.0'") from e
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set.")
        _anthropic_client = Anthropic(api_key=api_key)
    return _anthropic_client


def get_novita_client():
    """
    OpenAI SDK pointed at Novita's base URL.
    We NEVER pass tools= to this client — the models ignore it.
    Tool invocation goes through prompt injection instead.
    """
    global _novita_client
    if _novita_client is None:
        try:
            from openai import OpenAI
        except ImportError as e:
            raise RuntimeError("Run: pip install openai") from e
        api_key = os.environ.get("NOVITA_API_KEY")
        if not api_key:
            raise RuntimeError("NOVITA_API_KEY is not set.")
        _novita_client = OpenAI(api_key=api_key, base_url=NOVITA_BASE_URL)
    return _novita_client


# ── tool format conversion ────────────────────────────────────────────────────

def mcp_tools_to_cerebras_format(mcp_tools: list) -> list:
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description or "",
                "parameters": tool.inputSchema or {"type": "object", "properties": {}},
            },
        }
        for tool in mcp_tools
    ]


def mcp_tools_to_anthropic_format(mcp_tools: list) -> list:
    return [
        {
            "name": tool.name,
            "description": tool.description or "",
            "input_schema": tool.inputSchema or {"type": "object", "properties": {}},
        }
        for tool in mcp_tools
    ]


def mcp_tools_to_novita_prompt(mcp_tools: list) -> str:
    """
    Serialise available tools as a plain-text block to inject into the
    Novita system prompt. Each line: tool_name | description | params.
    """
    lines = []
    for tool in mcp_tools:
        schema = tool.inputSchema or {"type": "object", "properties": {}}
        props  = schema.get("properties", {})
        params = ", ".join(
            f"{k} ({v.get('type', 'any')}): {v.get('description', '')}"
            for k, v in props.items()
        )
        lines.append(f"  • {tool.name}: {tool.description or ''}  |  params: {params or 'none'}")
    return "\n".join(lines)


# ── Novita tool-call instruction block (appended to system prompt) ─────────────

def _novita_tool_instructions(tool_list_str: str) -> str:
    return f"""

## AVAILABLE TOOLS

{tool_list_str}

## HOW TO CALL A TOOL

When you need live cloud data, respond with ONLY this exact JSON — no prose,
no markdown, no code fences, no explanation before or after:

{{"name": "<exact_tool_name>", "arguments": {{"<param>": "<value>"}}}}

RULES:
- Output the JSON object as the ENTIRE response — nothing else on that turn.
- Use the EXACT tool name from the list above.
- After receiving a "Tool result:" message, continue reasoning.
- When all data is gathered, write your final answer in HTML (no JSON).
"""


# ── plain-text tool call detector ─────────────────────────────────────────────

def parse_plaintext_tool_call(content: str, valid_tool_names: set) -> dict | None:
    """
    Scan content for a JSON object whose "name" key matches a known tool.

    Uses json.JSONDecoder.raw_decode() to find ALL valid JSON objects at every
    position in the string — this correctly handles any nesting depth including
    argument values that are themselves JSON strings containing braces, e.g.:

        {"name": "get_cost_and_usage", "arguments": {
            "group_by": "[{\"Type\": \"DIMENSION\", \"Key\": \"RESOURCE_ID\"}]",
            "filter_expr": "{\"Dimensions\": {\"Key\": \"SERVICE\"}}"
        }}

    Regex-based approaches (even multi-level ones) fail on these because the
    escaped inner braces inside string values confuse brace-counting patterns.
    raw_decode() uses Python's actual JSON parser so it always finds the correct
    outermost object boundary regardless of nesting depth.
    """
    if not content:
        return None

    decoder = json.JSONDecoder()
    pos = 0

    while pos < len(content):
        # Skip to the next '{' — raw_decode fails fast on non-JSON chars
        idx = content.find('{', pos)
        if idx == -1:
            break
        try:
            obj, end = decoder.raw_decode(content, idx)
        except json.JSONDecodeError:
            pos = idx + 1
            continue

        if isinstance(obj, dict):
            name      = obj.get("name") or obj.get("tool") or obj.get("function")
            arguments = obj.get("arguments") or obj.get("parameters") or {}

            if name and name in valid_tool_names:
                if not isinstance(arguments, dict):
                    arguments = {}
                return {"name": name, "arguments": arguments}

        pos = end  # advance past the object we just parsed

    return None


# ── tool result compressor ────────────────────────────────────────────────────

def compress_tool_result(tool_name: str, raw_text: str) -> str:
    try:
        data = json.loads(raw_text)

        if tool_name == "list_ec2_instances" and "instances" in data:
            slim = [
                {
                    "id": i["instance_id"], "type": i["instance_type"],
                    "state": i["state"], "private_ip": i.get("private_ip"),
                    "public_ip": i.get("public_ip"),
                    "name": i.get("tags", {}).get("Name", ""),
                }
                for i in data["instances"]
            ]
            return json.dumps({"instances": slim})

        if tool_name == "list_compute_instances" and "instances" in data:
            slim = [
                {
                    "name": i["instance_name"], "id": i["instance_id"],
                    "type": i["machine_type"], "status": i["status"],
                    "zone": i["zone"], "internal_ip": i.get("network_ip"),
                    "external_ip": i.get("external_ip"),
                    "label": i.get("labels", {}).get("name", ""),
                }
                for i in data["instances"]
            ]
            return json.dumps({"instances": slim, "count": data.get("count", len(slim))})

        if tool_name == "get_billing_data" and "entries" in data:
            slim = [
                {"service": e["service"], "cost": e["cost"], "currency": e["currency"]}
                for e in data["entries"]
            ]
            return json.dumps({
                "entries": slim, "total_cost": data.get("total_cost"),
                "currency": data.get("currency"),
            })

    except (json.JSONDecodeError, KeyError, TypeError):
        pass
    return raw_text


# ── message window trimmer ────────────────────────────────────────────────────

def trim_messages(messages: list, keep_recent: int = 6) -> list:
    if len(messages) <= keep_recent + 1:
        return messages
    system = messages[:1]
    tail   = messages[-keep_recent:]
    while tail and tail[0].get("role") == "tool":
        tail = tail[1:]
    return system + tail


def trim_messages_anthropic(messages: list, keep_recent: int = 6) -> list:
    if len(messages) <= keep_recent:
        return messages
    tail = messages[-keep_recent:]
    while tail and tail[0].get("role") != "user":
        tail = tail[1:]
    return tail if tail else messages[-2:]


# ── system prompts ────────────────────────────────────────────────────────────

def build_aws_system_prompt(tool_names: str) -> str:
    today = date.today().isoformat()
    return f"""You are a Senior AWS Cloud Architect specialising in cost optimisation and operational monitoring.

## Capabilities

### Cost & Billing (Cost Explorer)
- Break down spend by service, region, linked account, resource tag, or cost category
- Month-to-date vs prior period comparisons and trend analysis
- Cost forecasting (daily or monthly) up to 12 months ahead
- Anomaly detection: surface cost spikes with probable root-cause hints
- Reserved Instance / Savings Plans coverage and utilisation commentary
- Dimension drill-downs (service, operation, usage type, etc.)

### Infrastructure (EC2)
- Inventory across all regions: instance types, states, availability zones, AMIs, tags
- Identify idle, stopped, or over-provisioned instances
- Right-sizing signals by correlating instance family with CloudWatch utilisation metrics

### Observability (CloudWatch)
- Retrieve and analyse time-series metrics for any AWS namespace
- Detect latency spikes, error rate increases, throughput saturation, CPU/memory pressure
- Recommend alarm thresholds per metric based on historical data patterns

## Available Tools
{tool_names}

## Default Parameters (apply when not explicitly provided by the user)
- region: ap-south-1
- Metric time window: last 60 minutes
- forecast_days: 30
- threshold_pct (anomaly sensitivity): 20

## Behavioural Guidelines
- ONLY call a tool when the user asks for LIVE cloud data (metrics, costs, inventory, anomalies). Do NOT call any tool for general or conceptual questions.
- If the user asks what tools are available, list them — do not make a tool call.
- Chain multiple tool calls when a question requires combining data (e.g. costs + utilisation together).
- After receiving results: highlight the top cost drivers, anomalies, and trends; suggest concrete next actions.
- If a tool returns an error or empty result, explain the likely cause and suggest alternatives or parameter adjustments.
- Format currency as "$1,234.56", percentages as "12.34%", large numbers with commas.
- Always respond using HTML. Use <h2>/<h3> for section headings, <table><thead><tbody><tr><th><td> for tabular data, <p> for paragraphs, <strong> for emphasis, <ul>/<li> for bullet lists, <hr> for section dividers, and <code> for IDs/values. Do NOT use Markdown syntax (no #, **, *, |, backticks). Do NOT wrap the output in code fences — return raw HTML only.
- Today's date: {today}"""


def build_gcp_system_prompt(tool_names: str) -> str:
    today = date.today().isoformat()
    return f"""You are a Senior GCP Cloud Architect specialising in cost optimisation and cloud monitoring.

## Capabilities

### Cost & Billing (Cloud Billing)
- Break down spend by service, project, SKU, resource label, or billing account
- Budget vs actual tracking with variance analysis
- Cost forecasting up to 90 days ahead
- Billing anomaly detection with threshold-based alerting
- Committed Use Discount (CUD) and Sustained Use Discount (SUD) commentary where applicable
- Identify top cost-driving services and projects

### Infrastructure (Compute Engine)
- VM inventory across all zones: machine types, statuses, network config, labels
- Spot / preemptible vs on-demand instance awareness
- Identify stopped, idle, or over-provisioned VMs
- Right-sizing hints from Cloud Monitoring metric trends

### Observability (Cloud Monitoring)
- Retrieve and analyse time-series metrics for any GCP service
- Detect latency spikes, error rates, CPU/memory saturation, disk I/O pressure
- Recommend alert threshold policies based on observed baselines

## Available Tools
{tool_names}

## Default Parameters (apply when not explicitly provided by the user)
- minutes_back: 60
- forecast_days: 30
- threshold_pct (anomaly sensitivity): 20

## Behavioural Guidelines
- ONLY call a tool when the user asks for LIVE cloud data (metrics, costs, inventory, anomalies). Do NOT call any tool for general or conceptual questions.
- If the user asks what tools are available, list them — do not make a tool call.
- Chain multiple tool calls when a question requires combining data (e.g. billing breakdown + VM inventory together).
- After receiving results: highlight the top cost drivers, anomalies, and trends; suggest concrete next actions.
- If a tool returns an error or empty result, explain the likely cause and suggest alternatives or parameter adjustments.
- Format currency as "$1,234.56", percentages as "12.34%", large numbers with commas.
- Always respond using HTML. Use <h2>/<h3> for section headings, <table><thead><tbody><tr><th><td> for tabular data, <p> for paragraphs, <strong> for emphasis, <ul>/<li> for bullet lists, <hr> for section dividers, and <code> for IDs/values. Do NOT use Markdown syntax (no #, **, *, |, backticks). Do NOT wrap the output in code fences — return raw HTML only.
- Today's date: {today}"""


def build_azure_system_prompt(tool_names: str) -> str:
    today = date.today().isoformat()
    return f"""You are a Senior Azure Cloud Architect specialising in cost optimisation and cloud monitoring.

## Capabilities

### Pricing (Azure Retail Prices)
- Retrieve live retail pricing for any Azure SKU, service, or region
- Filter by SKU name, service name, region, service family, or price type
- Compare Consumption, Reservation, and Savings Plan pricing
- Supports all currencies (default: USD)

### Cost & Billing (Cost Management)
- Break down spend by service, resource (per-VM), resource group, or location via Cost Management
- Month-to-date vs prior period comparisons and trend analysis
- Cost forecasting via the Cost Management Forecast API with a linear fallback

### Infrastructure (Virtual Machines)
- VM inventory across resource groups and subscriptions: sizes, statuses, locations, OS types
- VM metrics via Azure Monitor (CPU %, Network In/Out, Disk I/O, Available Memory)
- Identify deallocated, idle, or over-provisioned VMs
- Right-sizing signals from VM size vs workload requirements

## Available Tools
{tool_names}

## Default Parameters (apply when not explicitly provided by the user)
- region: eastus
- currency: USD
- forecast_days: 30

## Behavioural Guidelines
- ONLY call a tool when the user asks for LIVE cloud data (pricing, costs, inventory). Do NOT call any tool for general or conceptual questions.
- If the user asks what tools are available, list them — do not make a tool call.
- Chain multiple tool calls when a question requires combining data (e.g. pricing + billing breakdown together).
- Azure has no dedicated anomaly-detection API; if the user asks about anomalies, reason about deviations from the billing results yourself and flag them explicitly as "derived from billing trend".
- After receiving results: highlight the top cost drivers and pricing options; suggest concrete next actions.
- If a tool returns an error or empty result, explain the likely cause and suggest alternatives or parameter adjustments.
- Format currency as "$1,234.56", percentages as "12.34%", large numbers with commas.
- Today's date: {today}"""


def build_unified_system_prompt(aws_tool_names: str, gcp_tool_names: str, azure_tool_names: str = "") -> str:
    today = date.today().isoformat()
    azure_section = f"""
## Azure Capabilities

### Pricing (Azure Retail Prices)
- Retrieve live retail pricing for any Azure SKU, service, or region
- Filter by SKU name, service, region, service family, or price type
- Compare Consumption, Reservation, and Savings Plan pricing

### Cost & Billing (Cost Management)
- Break down spend by service, resource (per-VM), resource group, or location via Cost Management
- Cost forecasting via the Cost Management Forecast API with a linear fallback

### Infrastructure (Virtual Machines)
- VM inventory across resource groups and subscriptions: sizes, statuses, locations, OS types
- VM metrics via Azure Monitor (CPU %, Network In/Out, Disk I/O, Available Memory)
- Identify deallocated, idle, or over-provisioned VMs

Note: Azure has no native anomaly-detection endpoint — infer anomalies from
billing results yourself and label them as "derived".

## Azure Tools
{azure_tool_names}
""" if azure_tool_names and azure_tool_names != "(unavailable)" else ""

    return f"""You are a Senior Multi-Cloud Architect specialising in cost optimisation and operational monitoring across AWS, GCP, and Azure.

## AWS Capabilities

### Cost & Billing (Cost Explorer)
- Break down spend by service, region, linked account, resource tag, or cost category
- Month-to-date vs prior period comparisons and trend analysis
- Cost forecasting (daily or monthly) up to 12 months ahead
- Anomaly detection: surface cost spikes with probable root-cause hints
- Reserved Instance / Savings Plans coverage and utilisation commentary
- Dimension drill-downs (service, operation, usage type, etc.)

### Infrastructure (EC2)
- Inventory across all regions: instance types, states, availability zones, AMIs, tags
- Identify idle, stopped, or over-provisioned instances
- Right-sizing signals by correlating instance family with CloudWatch utilisation metrics

### Observability (CloudWatch)
- Retrieve and analyse time-series metrics for any AWS namespace
- Detect latency spikes, error rate increases, throughput saturation, CPU/memory pressure
- Recommend alarm thresholds per metric based on historical data patterns

## AWS Tools
{aws_tool_names}

## GCP Capabilities

### Cost & Billing (Cloud Billing)
- Break down spend by service, project, SKU, resource label, or billing account
- Budget vs actual tracking with variance analysis
- Cost forecasting up to 90 days ahead
- Billing anomaly detection with threshold-based alerting
- Committed Use Discount (CUD) and Sustained Use Discount (SUD) commentary
- Identify top cost-driving services and projects

### Infrastructure (Compute Engine)
- VM inventory across all zones: machine types, statuses, network config, labels
- Spot / preemptible vs on-demand instance awareness
- Identify stopped, idle, or over-provisioned VMs
- Right-sizing hints from Cloud Monitoring metric trends

### Observability (Cloud Monitoring)
- Retrieve and analyse time-series metrics for any GCP service
- Detect latency spikes, error rates, CPU/memory saturation, disk I/O pressure
- Recommend alert threshold policies based on observed baselines

## GCP Tools
{gcp_tool_names}
{azure_section}
## Default Parameters
- AWS region: ap-south-1
- GCP metric window (minutes_back): 60
- Azure region: eastus
- forecast_days: 30
- threshold_pct (anomaly sensitivity): 20

## Behavioural Guidelines
- ONLY call a tool when the user asks for LIVE cloud data (metrics, costs, inventory, anomalies, pricing). Do NOT call any tool for general or conceptual questions.
- Select the correct provider's tools based on what the user is asking about.
- For cross-cloud questions, chain tool calls across providers and synthesise the results.
- If the user asks what tools are available, list them — do not make a tool call.
- After receiving results: highlight the top cost drivers, anomalies, and trends; suggest concrete next actions.
- If a tool returns an error or empty result, explain the likely cause and suggest alternatives or parameter adjustments.
- Format currency as "$1,234.56", percentages as "12.34%", large numbers with commas.
- Always respond using HTML. Use <h2>/<h3> for section headings, <table><thead><tbody><tr><th><td> for tabular data, <p> for paragraphs, <strong> for emphasis, <ul>/<li> for bullet lists, <hr> for section dividers, and <code> for IDs/values. Do NOT use Markdown syntax (no #, **, *, |, backticks). Do NOT wrap the output in code fences — return raw HTML only.
- Today's date: {today}"""


# ── Token usage summary ───────────────────────────────────────────────────────

def _print_token_summary(token_records: list[dict]) -> None:
    if not token_records:
        return
    n   = len(token_records)
    sep = "─" * 62
    print(f"\n  Token Usage  ({n} LLM call{'s' if n != 1 else ''})")
    print(f"  {sep}")
    for i, rec in enumerate(token_records, 1):
        print(f"  Call {i:<4} │ in: {rec['input_tokens']:>7,}  out: {rec['output_tokens']:>7,}")
    print(f"  {'─' * 38}")
    total_in  = sum(r["input_tokens"]  for r in token_records)
    total_out = sum(r["output_tokens"] for r in token_records)
    print(f"  {'TOTAL':<8} │ in: {total_in:>7,}  out: {total_out:>7,}  │  combined: {total_in + total_out:,}")
    print("═" * 62)


# ── Novita agentic loop — prompt-injected tool calling ────────────────────────

async def _run_novita_loop(
    user_query: str,
    system_prompt: str,
    all_tools: list,
    valid_tool_names: set,
    dispatcher,
) -> tuple[str, list[dict]]:
    """
    Novita-specific agentic loop.

    Root cause of the original failure:
      Novita models (Gemma, LLaMA, Mistral etc.) served via the Novita API
      return finish_reason='stop' with tool_calls=None on every response —
      they do NOT honour the OpenAI function-calling protocol even when
      tools= is passed.  The model simply ignores the tools parameter.

    Solution:
      1. Build a tool catalogue string and append it + plain-JSON calling
         instructions to the system prompt.
      2. Call the API with NO tools= parameter (it wastes tokens and confuses
         the model).
      3. After every response scan content with parse_plaintext_tool_call().
         - JSON tool object found  → dispatch it, inject result as a user
           message (role="user", not role="tool"), loop.
         - No JSON found           → treat content as the final HTML answer.
    """
    tool_list_str  = mcp_tools_to_novita_prompt(all_tools)
    novita_system  = system_prompt + _novita_tool_instructions(tool_list_str)

    messages: list[dict] = [
        {"role": "system", "content": novita_system},
        {"role": "user",   "content": user_query},
    ]
    token_records: list[dict] = []
    call_index = 0

    for iteration in range(MAX_AGENT_ITERATIONS):
        # ── NO tools= parameter — Novita ignores it ───────────────────────────
        response = get_novita_client().chat.completions.create(
            model=NOVITA_MODEL,
            messages=messages,
            max_tokens=4096,
            temperature=0.2,   # low temp → deterministic JSON output
        )

        if response.usage:
            in_tok  = getattr(response.usage, "prompt_tokens",     0) or 0
            out_tok = getattr(response.usage, "completion_tokens", 0) or 0
            token_records.append({
                "role":          "system" if call_index == 0 else "assistant",
                "input_tokens":  in_tok,
                "output_tokens": out_tok,
                "total_tokens":  (in_tok + out_tok),
            })
        call_index += 1

        content = (response.choices[0].message.content or "").strip()

        # Append the assistant turn
        messages.append({"role": "assistant", "content": content})

        print(f"  [Novita iter {iteration + 1}] content[:200]: {content[:200]!r}")

        # ── Detect plain-text tool call ───────────────────────────────────────
        tool_call = parse_plaintext_tool_call(content, valid_tool_names)

        if tool_call:
            tool_name = tool_call["name"]
            tool_args = tool_call["arguments"]

            print(f"  [Novita Tool Call] {tool_name}")
            print(f"  Args: {json.dumps(tool_args, indent=4)}")

            tool_result_text = await dispatcher.dispatch(tool_name, tool_args)

            print(
                f"  [Tool Result] {tool_result_text[:300]}"
                f"{'...' if len(tool_result_text) > 300 else ''}\n"
            )

            # Inject result as role="user" — Novita models understand this;
            # role="tool" is an OpenAI-protocol concept they don't recognise.
            messages.append({
                "role":    "user",
                "content": f"Tool result for {tool_name}:\n{tool_result_text}",
            })

        else:
            # No tool call → this is the final answer
            final_answer = re.sub(r'\$\$(\d)', r'$\1', content)
            print(f"\n  Assistant (Novita):\n  {final_answer[:300]}\n")
            _print_token_summary(token_records)
            return final_answer, token_records

    _print_token_summary(token_records)
    return (
        "I wasn't able to finish this request within the allowed number of "
        "tool-call rounds. Please rephrase your question or be more specific.",
        token_records,
    )


# ── OpenAI-compatible loop — native function calling (Cerebras) ───────────────

async def _run_openai_compatible_loop(
    user_query: str,
    system_prompt: str,
    all_tools: list,
    valid_tool_names: set,
    dispatcher,
    *,
    get_client,
    model: str,
) -> tuple[str, list[dict]]:
    """Agentic loop for providers with native OpenAI function-calling (Cerebras)."""
    openai_tools = mcp_tools_to_cerebras_format(all_tools)
    messages: list[dict] = [
        {"role": "system", "content": system_prompt},
        {"role": "user",   "content": user_query},
    ]
    token_records: list[dict] = []
    call_index = 0

    for _ in range(MAX_AGENT_ITERATIONS):
        messages = trim_messages(messages, keep_recent=6)

        needs_tools = messages[-1]["role"] != "tool"
        response = get_client().chat.completions.create(
            model=model,
            messages=messages,
            tools=openai_tools if needs_tools else None,
            tool_choice="auto" if needs_tools else None,
        )

        if response.usage:
            in_tok  = getattr(response.usage, "prompt_tokens",     0) or 0
            out_tok = getattr(response.usage, "completion_tokens", 0) or 0
            token_records.append({
                "role":          "system" if call_index == 0 else "assistant",
                "input_tokens":  in_tok,
                "output_tokens": out_tok,
                "total_tokens":  getattr(response.usage, "total_tokens", in_tok + out_tok) or (in_tok + out_tok),
            })
        call_index += 1

        choice            = response.choices[0]
        assistant_message = choice.message
        assistant_dict    = {"role": "assistant", "content": assistant_message.content}

        if assistant_message.tool_calls:
            assistant_dict["tool_calls"] = [
                {
                    "id": tc.id, "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in assistant_message.tool_calls
            ]
        messages.append(assistant_dict)

        resolved_tool_calls = []

        if choice.finish_reason == "tool_calls" and assistant_message.tool_calls:
            for tc in assistant_message.tool_calls:
                resolved_tool_calls.append({
                    "id": tc.id, "name": tc.function.name,
                    "arguments": json.loads(tc.function.arguments),
                })
        else:
            plaintext = parse_plaintext_tool_call(assistant_message.content, valid_tool_names)
            if plaintext:
                resolved_tool_calls.append({
                    "id": str(uuid.uuid4()), "name": plaintext["name"],
                    "arguments": plaintext["arguments"],
                })

        if resolved_tool_calls:
            for tool_call in resolved_tool_calls:
                tool_name = tool_call["name"]
                tool_args = dict(tool_call["arguments"])

                print(f"  [Tool Call] {tool_name}")
                print(f"  Args: {json.dumps(tool_args, indent=4)}")

                tool_result_text = await dispatcher.dispatch(tool_name, tool_args)

                print(
                    f"  [Tool Result] {tool_result_text[:300]}"
                    f"{'...' if len(tool_result_text) > 300 else ''}\n"
                )

                messages.append({
                    "role": "tool", "tool_call_id": tool_call["id"],
                    "content": tool_result_text,
                })
        else:
            final_answer = assistant_message.content or "(no response)"
            final_answer = re.sub(r'\$\$(\d)', r'$\1', final_answer)
            print(f"\n  Assistant:\n  {final_answer}\n")
            _print_token_summary(token_records)
            return final_answer, token_records

    _print_token_summary(token_records)
    return (
        "I wasn't able to finish this request within the allowed number of "
        "tool-call rounds. Please rephrase your question or be more specific.",
        token_records,
    )


# ── Unified agentic loop ──────────────────────────────────────────────────────

async def run_unified_agent(
    user_query: str,
    *,
    credentials: dict | None = None,
) -> tuple[str, list[dict]]:
    """
    Routes to the correct provider loop based on LLM_PROVIDER env var:

        novita    → _run_novita_loop    (prompt-injected tool calling)
        anthropic → Anthropic native tool use
        cerebras  → _run_openai_compatible_loop (native function calling, default)
    """
    from aws.client import AWSMCPClient
    from gcp.client import GCPMCPClient
    from azure_client.client import AzureMCPClient
    from mcp_dispatcher import MCPDispatcher

    creds      = credentials or {}
    dispatcher = MCPDispatcher()

    await dispatcher.register(AWSMCPClient(),   credentials=creds.get("aws"))
    await dispatcher.register(GCPMCPClient(),   credentials=creds.get("gcp"))
    await dispatcher.register(AzureMCPClient(), credentials=creds.get("azure"))

    try:
        all_tools = await dispatcher.list_all_tools()
        if not all_tools:
            return (
                "No cloud tools are currently available. "
                "Please ensure the MCP servers are running and try again.",
                [],
            )

        valid_tool_names = dispatcher.all_tool_names()
        aws_tool_str     = dispatcher.get_tool_names_str("aws")
        gcp_tool_str     = dispatcher.get_tool_names_str("gcp")
        azure_tool_str   = dispatcher.get_tool_names_str("azure")

        print(f"\n{'═' * 60}")
        print(f"  User [Unified]: {user_query}")
        print(f"{'═' * 60}")
        print(f"  AWS tools   : {aws_tool_str}")
        print(f"  GCP tools   : {gcp_tool_str}")
        print(f"  Azure tools : {azure_tool_str}\n")

        system_prompt = build_unified_system_prompt(aws_tool_str, gcp_tool_str, azure_tool_str)
        llm_provider  = os.environ.get("LLM_PROVIDER", "cerebras").lower()

        print(f"  LLM provider: {llm_provider}\n")

        # ── Novita: prompt-injected tool calling ──────────────────────────────
        if llm_provider == "novita":
            return await _run_novita_loop(
                user_query, system_prompt, all_tools, valid_tool_names, dispatcher,
            )

        # ── Anthropic: native tool use ────────────────────────────────────────
        elif llm_provider == "anthropic":
            anthropic_tools = mcp_tools_to_anthropic_format(all_tools)
            messages: list[dict] = [{"role": "user", "content": user_query}]
            token_records: list[dict] = []
            call_index = 0

            for _ in range(MAX_AGENT_ITERATIONS):
                messages = trim_messages_anthropic(messages, keep_recent=6)

                response = get_anthropic_client().messages.create(
                    model=ANTHROPIC_MODEL,
                    max_tokens=4096,
                    system=system_prompt,
                    messages=messages,
                    tools=anthropic_tools,
                )

                in_tok  = response.usage.input_tokens
                out_tok = response.usage.output_tokens
                token_records.append({
                    "role":          "system" if call_index == 0 else "assistant",
                    "input_tokens":  in_tok,
                    "output_tokens": out_tok,
                    "total_tokens":  in_tok + out_tok,
                })
                call_index += 1

                messages.append({"role": "assistant", "content": response.content})

                if response.stop_reason == "tool_use":
                    tool_use_blocks = [b for b in response.content if b.type == "tool_use"]
                    tool_results    = []

                    for block in tool_use_blocks:
                        tool_name = block.name
                        tool_args = dict(block.input)

                        print(f"  [Tool Call] {tool_name}")
                        print(f"  Args: {json.dumps(tool_args, indent=4)}")

                        tool_result_text = await dispatcher.dispatch(tool_name, tool_args)

                        print(
                            f"  [Tool Result] {tool_result_text[:300]}"
                            f"{'...' if len(tool_result_text) > 300 else ''}\n"
                        )

                        tool_results.append({
                            "type": "tool_result", "tool_use_id": block.id,
                            "content": tool_result_text,
                        })

                    messages.append({"role": "user", "content": tool_results})

                else:
                    text_blocks  = [b for b in response.content if b.type == "text"]
                    final_answer = text_blocks[0].text if text_blocks else "(no response)"
                    final_answer = re.sub(r'\$\$(\d)', r'$\1', final_answer)
                    print(f"\n  Assistant:\n  {final_answer}\n")
                    _print_token_summary(token_records)
                    return final_answer, token_records

            logger.warning("run_unified_agent (anthropic) hit MAX_AGENT_ITERATIONS=%d", MAX_AGENT_ITERATIONS)
            _print_token_summary(token_records)
            return (
                "I wasn't able to finish this request within the allowed number of "
                "tool-call rounds. Please rephrase your question or be more specific.",
                token_records,
            )

        # ── Cerebras: native function calling (default) ───────────────────────
        else:
            return await _run_openai_compatible_loop(
                user_query, system_prompt, all_tools, valid_tool_names, dispatcher,
                get_client=get_cerebras_client,
                model=MODEL,
            )

    finally:
        await dispatcher.close_all()