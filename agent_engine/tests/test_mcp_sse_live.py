"""Live local HTTP+SSE MCP tests using a real asyncio TCP/HTTP server."""

from __future__ import annotations

import asyncio
import json

import pytest

from agent_engine.mcp.models import McpServerConfig, McpTransportError
from agent_engine.mcp.sse_client import SseMcpClient


class _LocalSseMcpServer:
    """Minimal real HTTP+SSE MCP server bound to 127.0.0.1:0."""

    def __init__(self, *, advertise_endpoint: str = "/messages") -> None:
        self._advertise_endpoint = advertise_endpoint
        self._server: asyncio.AbstractServer | None = None
        self._sse_writer: asyncio.StreamWriter | None = None
        self.port = 0

    async def start(self) -> str:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        sock = self._server.sockets[0]
        self.port = int(sock.getsockname()[1])
        return f"http://127.0.0.1:{self.port}/sse"

    async def stop(self) -> None:
        if self._sse_writer is not None:
            self._sse_writer.close()
            self._sse_writer = None
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _send_sse(self, event: str, data: str) -> None:
        if self._sse_writer is None:
            return
        frame = f"event: {event}\ndata: {data}\n\n".encode()
        self._sse_writer.write(frame)
        await self._sse_writer.drain()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        request_line = (await reader.readline()).decode("utf-8", errors="replace").strip()
        if not request_line:
            writer.close()
            return
        method, path, _ = request_line.split(" ", 2)
        headers: dict[str, str] = {}
        while True:
            hdr = (await reader.readline()).decode("utf-8", errors="replace")
            if hdr in ("\r\n", "\n", ""):
                break
            k, _, v = hdr.partition(":")
            headers[k.strip().lower()] = v.strip()

        if method == "GET" and path == "/sse":
            self._sse_writer = writer
            writer.write(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: text/event-stream\r\n"
                b"Cache-Control: no-cache\r\n"
                b"Connection: keep-alive\r\n\r\n"
            )
            await writer.drain()
            await self._send_sse("endpoint", self._advertise_endpoint)
            try:
                while not reader.at_eof():
                    await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                pass
            return

        if method == "POST" and path == "/messages":
            length = int(headers.get("content-length", "0"))
            body = await reader.readexactly(length) if length > 0 else b"{}"
            msg = json.loads(body.decode("utf-8"))
            rpc_method = msg.get("method")
            req_id = msg.get("id")
            params = msg.get("params") or {}

            writer.write(b"HTTP/1.1 202 Accepted\r\nContent-Length: 0\r\n\r\n")
            await writer.drain()
            writer.close()

            if rpc_method == "initialize":
                await self._send_sse(
                    "message",
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "protocolVersion": "2024-11-05",
                                "capabilities": {"tools": {}},
                                "serverInfo": {"name": "local-sse-mcp", "version": "1.0.0"},
                            },
                        }
                    ),
                )
            elif rpc_method == "tools/list":
                await self._send_sse(
                    "message",
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {
                                "tools": [
                                    {"name": "greet", "description": "Say hello"},
                                ]
                            },
                        }
                    ),
                )
            elif rpc_method == "tools/call":
                who = (params.get("arguments") or {}).get("name", "world")
                await self._send_sse(
                    "message",
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {"content": [{"type": "text", "text": f"hello {who}"}]},
                        }
                    ),
                )


async def test_live_sse_mcp_handshake_list_and_call() -> None:
    server = _LocalSseMcpServer()
    url = await server.start()
    try:
        cfg = McpServerConfig(name="sse_local", transport="sse", url=url, timeout_seconds=5.0)
        async with SseMcpClient(cfg) as client:
            tools = await client.list_tools()
            assert [t.name for t in tools] == ["greet"]

            res = await client.call_tool("greet", {"name": "codelens"})
            assert res.ok is True
            assert res.content[0]["text"] == "hello codelens"
    finally:
        await server.stop()


async def test_sse_mcp_rejects_cross_origin_endpoint() -> None:
    server = _LocalSseMcpServer(advertise_endpoint="http://evil.example.com/messages")
    url = await server.start()
    try:
        cfg = McpServerConfig(name="sse_ssrf", transport="sse", url=url, timeout_seconds=3.0)
        with pytest.raises(McpTransportError, match="cross-origin"):
            async with SseMcpClient(cfg):
                pass
    finally:
        await server.stop()
