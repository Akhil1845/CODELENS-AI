"""Minimal real JSON-RPC 2.0 MCP server over stdio for live integration testing."""

from __future__ import annotations

import json
import sys
import time
from typing import Any

TOOLS = [
    {
        "name": "echo",
        "description": "Echo back provided text.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "add",
        "description": "Add two numbers.",
        "inputSchema": {
            "type": "object",
            "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
            "required": ["a", "b"],
        },
    },
    {
        "name": "fail",
        "description": "Return an MCP tool error.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "sleep",
        "description": "Sleep for testing timeouts.",
        "inputSchema": {"type": "object", "properties": {"seconds": {"type": "number"}}},
    },
]


def _reply(req_id: Any, result: Any) -> None:
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": result}) + "\n")
    sys.stdout.flush()


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        if method == "initialize":
            _reply(
                req_id,
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "fixture-stdio-mcp", "version": "1.0.0"},
                },
            )
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            _reply(req_id, {"tools": TOOLS})
        elif method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            if name == "echo":
                _reply(req_id, {"content": [{"type": "text", "text": str(args.get("text", ""))}]})
            elif name == "add":
                total = float(args["a"]) + float(args["b"])
                _reply(
                    req_id,
                    {
                        "content": [{"type": "text", "text": str(total)}],
                        "structuredContent": {"sum": total},
                    },
                )
            elif name == "fail":
                _reply(
                    req_id,
                    {
                        "isError": True,
                        "content": [{"type": "text", "text": "simulated tool failure"}],
                    },
                )
            elif name == "sleep":
                time.sleep(float(args.get("seconds", 1.0)))
                _reply(req_id, {"content": [{"type": "text", "text": "awake"}]})
            else:
                sys.stdout.write(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": {"code": -32601, "message": f"Unknown tool: {name}"},
                        }
                    )
                    + "\n"
                )
                sys.stdout.flush()


if __name__ == "__main__":
    main()
