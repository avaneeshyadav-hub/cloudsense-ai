"""
AWS MCP Client — standalone test script for the AWS MCP server (port 8000).

Run directly to test the AWS MCP server in isolation without the full backend:
    python aws/test.py

This is a preserved copy of the original full agentic loop (aws/client.py before
the LLM/MCP separation refactor). aws/client.py now contains only the
AWSMCPClient executor class; the LLM loop lives in llm_tool_registry.py.
"""

import sys
import uuid
import json
import asyncio
import logging
from pathlib import Path

# Allow `import llm_tool_registry` from the MCP-client root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastmcp import Client
from llm_tool_registry import (
    AWS_MCP_SERVER_URL,
    MAX_AGENT_ITERATIONS,
    get_cerebras_client,
    mcp_tools_to_cerebras_format,
    parse_plaintext_tool_call,
    compress_tool_result,
    trim_messages,
    build_aws_system_prompt,
)

logger = logging.getLogger(__name__)


async def run_agent(user_query: str, *, credentials: dict | None = None) -> str:
    """
    Run an agentic loop against the AWS MCP server:
      1. Fetch available tools from the server.
      2. Send the user query + tool schemas to the LLM.
      3. Execute any tool calls the LLM requests via the MCP client.
      4. Feed results back and repeat until a final answer is produced.

    If *credentials* is provided (dict with accessKeyId, secretAccessKey,
    sessionToken) it is injected into every tool call so the server uses
    pre-assumed temporary credentials instead of its own .env keys.
    """
    async with Client(AWS_MCP_SERVER_URL) as mcp_client:

        mcp_tools = await mcp_client.list_tools()
        cerebras_tools = mcp_tools_to_cerebras_format(mcp_tools)
        valid_tool_names = {t.name for t in mcp_tools}

        print(f"\n{'═' * 60}")
        print(f"  User [AWS]: {user_query}")
        print(f"{'═' * 60}")
        print(f"  Available tools: {[t.name for t in mcp_tools]}\n")

        tool_names = ", ".join(t.name for t in mcp_tools)
        system_prompt = build_aws_system_prompt(tool_names)

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_query},
        ]

        for _ in range(MAX_AGENT_ITERATIONS):
            messages = trim_messages(messages, keep_recent=6)

            needs_tools = messages[-1]["role"] != "tool"
            response = get_cerebras_client().chat.completions.create(
                model="llama3.1-8b",
                messages=messages,
                tools=cerebras_tools if needs_tools else None,
                tool_choice="auto" if needs_tools else None,
            )

            choice = response.choices[0]
            assistant_message = choice.message

            assistant_dict = {"role": "assistant", "content": assistant_message.content}
            if assistant_message.tool_calls:
                assistant_dict["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in assistant_message.tool_calls
                ]
            messages.append(assistant_dict)

            resolved_tool_calls = []

            if choice.finish_reason == "tool_calls" and assistant_message.tool_calls:
                for tc in assistant_message.tool_calls:
                    resolved_tool_calls.append({
                        "id": tc.id,
                        "name": tc.function.name,
                        "arguments": json.loads(tc.function.arguments),
                    })
            else:
                plaintext = parse_plaintext_tool_call(
                    assistant_message.content, valid_tool_names
                )
                if plaintext:
                    resolved_tool_calls.append({
                        "id": str(uuid.uuid4()),
                        "name": plaintext["name"],
                        "arguments": plaintext["arguments"],
                    })

            if resolved_tool_calls:
                for tool_call in resolved_tool_calls:
                    tool_name = tool_call["name"]
                    tool_args = tool_call["arguments"]

                    print(f"  [Tool Call] {tool_name}")
                    print(f"  Args: {json.dumps(tool_args, indent=4)}")

                    try:
                        call_args = dict(tool_args)
                        if credentials:
                            call_args["credentials"] = credentials
                        result = await mcp_client.call_tool(tool_name, call_args)

                        if result.content:
                            tool_result_text = result.content[0].text
                        elif hasattr(result, "data"):
                            tool_result_text = json.dumps(result.data)
                        else:
                            tool_result_text = str(result)

                        tool_result_text = compress_tool_result(tool_name, tool_result_text)
                        if len(tool_result_text) > 1500:
                            tool_result_text = tool_result_text[:1500] + "\n... [truncated]"

                    except Exception as exc:
                        tool_result_text = f"Error calling tool '{tool_name}': {exc}"

                    print(
                        f"  [Tool Result] "
                        f"{tool_result_text[:300]}"
                        f"{'...' if len(tool_result_text) > 300 else ''}\n"
                    )

                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call["id"],
                        "content": tool_result_text,
                    })

            else:
                final_answer = assistant_message.content or "(no response)"
                print(f"\n  Assistant:\n  {final_answer}\n")
                print("═" * 60)
                return final_answer

        logger.warning(
            "run_agent hit MAX_AGENT_ITERATIONS=%d without a final answer; aborting",
            MAX_AGENT_ITERATIONS,
        )
        return (
            "I wasn't able to finish this request within the allowed number of "
            "tool-call rounds. Please rephrase your question or be more specific."
        )


async def main():
    queries = [
        "List all running EC2 instances in ap-south-1",
        "What is my AWS cost for the current month broken down by service?",
        "Show me any cost anomalies detected in the last 30 days",
    ]
    for query in queries:
        await run_agent(query)


if __name__ == "__main__":
    asyncio.run(main())
