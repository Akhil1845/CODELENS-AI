"""Live HTTP+SSE MCP client implementing the standard MCP SSE transport."""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from agent_engine.mcp.models import (
    McpCallResult,
    McpProtocolError,
    McpServerConfig,
    McpToolInfo,
    McpTransportError,
)
from agent_engine.mcp.protocol import (
    build_initialize_params,
    build_jsonrpc_notification,
    build_jsonrpc_request,
    parse_jsonrpc_result,
    parse_tools_list,
)


def _same_origin(base_url: str, target_url: str) -> bool:
    base = urlparse(base_url)
    target = urlparse(target_url)
    return (base.scheme, base.netloc) == (target.scheme, target.netloc)


class SseMcpClient:
    """Connects to a remote/local MCP HTTP+SSE server with same-origin SSRF protection."""

    def __init__(self, config: McpServerConfig) -> None:
        if config.transport != "sse" or not config.url:
            raise ValueError("SseMcpClient requires transport='sse' and url.")
        self.config = config
        self._base_url = config.url
        self._client: httpx.AsyncClient | None = None
        self._stream_task: asyncio.Task[None] | None = None
        self._endpoint_ready = asyncio.Event()
        self._endpoint_url: str | None = None
        self._stream_error: Exception | None = None
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 0
        self._initialized = False

    async def __aenter__(self) -> SseMcpClient:
        await self.connect()
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()

    def _allocate_id(self) -> int:
        self._next_id += 1
        return self._next_id

    async def _listen_sse(self) -> None:
        assert self._client is not None
        headers = {**self.config.build_headers(), "Accept": "text/event-stream"}
        try:
            async with self._client.stream("GET", self._base_url, headers=headers) as resp:
                if resp.status_code >= 400:
                    raise McpTransportError(
                        f"SSE MCP server '{self.config.name}' returned HTTP {resp.status_code}."
                    )
                event_name = "message"
                data_lines: list[str] = []
                async for line in resp.aiter_lines():
                    if line == "":
                        self._dispatch_sse_event(event_name, "\n".join(data_lines))
                        event_name = "message"
                        data_lines = []
                    elif line.startswith("event:"):
                        event_name = line[6:].strip()
                    elif line.startswith("data:"):
                        data_lines.append(line[5:].lstrip())
                if data_lines:
                    self._dispatch_sse_event(event_name, "\n".join(data_lines))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._stream_error = exc
            self._endpoint_ready.set()
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(exc)

    def _dispatch_sse_event(self, event_name: str, data: str) -> None:
        if not data:
            return
        if event_name == "endpoint":
            candidate = urljoin(self._base_url, data.strip())
            if not _same_origin(self._base_url, candidate):
                self._stream_error = McpTransportError(
                    f"Rejected cross-origin MCP message endpoint '{candidate}'."
                )
            else:
                self._endpoint_url = candidate
            self._endpoint_ready.set()
            return
        if event_name == "message":
            try:
                msg = json.loads(data)
            except ValueError as exc:
                self._stream_error = McpProtocolError(
                    f"SSE MCP server '{self.config.name}' sent invalid JSON: {exc}"
                )
                return
            if isinstance(msg, dict) and isinstance(msg.get("id"), int):
                future = self._pending.pop(msg["id"], None)
                if future is not None and not future.done():
                    future.set_result(msg)

    async def connect(self) -> dict[str, Any]:
        if self._initialized and self._endpoint_url is not None:
            return {}
        timeout = httpx.Timeout(self.config.timeout_seconds, read=None)
        self._client = httpx.AsyncClient(timeout=timeout)
        self._endpoint_ready.clear()
        self._stream_error = None
        self._stream_task = asyncio.create_task(self._listen_sse())

        try:
            await asyncio.wait_for(
                self._endpoint_ready.wait(),
                timeout=self.config.timeout_seconds,
            )
            if self._stream_error is not None:
                raise McpTransportError(str(self._stream_error)) from self._stream_error
            if not self._endpoint_url:
                raise McpTransportError(
                    f"SSE MCP server '{self.config.name}' did not advertise a message endpoint."
                )
            init_result = await self._request("initialize", build_initialize_params())
            await self._post(build_jsonrpc_notification("notifications/initialized"))
            self._initialized = True
            return init_result if isinstance(init_result, dict) else {}
        except Exception:
            await self.aclose()
            raise

    async def _post(self, payload: dict[str, Any]) -> None:
        if self._client is None or not self._endpoint_url:
            raise McpTransportError(f"SSE MCP server '{self.config.name}' is not connected.")
        headers = {**self.config.build_headers(), "Content-Type": "application/json"}
        try:
            resp = await asyncio.wait_for(
                self._client.post(self._endpoint_url, headers=headers, json=payload),
                timeout=self.config.timeout_seconds,
            )
        except TimeoutError as exc:
            raise McpTransportError(
                f"SSE POST to '{self.config.name}' timed out after {self.config.timeout_seconds}s."
            ) from exc
        except httpx.HTTPError as exc:
            raise McpTransportError(
                f"SSE POST to '{self.config.name}' failed: {exc}"
            ) from exc
        if resp.status_code >= 400:
            raise McpTransportError(
                f"SSE MCP server '{self.config.name}' rejected POST with HTTP {resp.status_code}."
            )

    async def _request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        req_id = self._allocate_id()
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[req_id] = future
        try:
            await self._post(build_jsonrpc_request(req_id, method, params))
            msg = await asyncio.wait_for(future, timeout=self.config.timeout_seconds)
        except TimeoutError as exc:
            self._pending.pop(req_id, None)
            raise McpTransportError(
                f"MCP '{method}' on '{self.config.name}' timed out after "
                f"{self.config.timeout_seconds}s."
            ) from exc
        except Exception:
            self._pending.pop(req_id, None)
            raise
        return parse_jsonrpc_result(msg, expected_id=req_id)

    async def list_tools(self) -> list[McpToolInfo]:
        if not self._initialized:
            await self.connect()
        result = await self._request("tools/list")
        return parse_tools_list(self.config.name, result)

    async def call_tool(
        self, tool_name: str, arguments: dict[str, Any] | None = None
    ) -> McpCallResult:
        if not self._initialized:
            await self.connect()
        start = time.perf_counter()
        result = await self._request(
            "tools/call",
            {"name": tool_name, "arguments": arguments or {}},
        )
        duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
        if not isinstance(result, dict):
            raise McpProtocolError("tools/call result must be an object.")
        content = result.get("content")
        content_list = content if isinstance(content, list) else []
        is_error = bool(result.get("isError", False))
        error_text: str | None = None
        if is_error:
            error_text = "; ".join(
                str(item.get("text") or item)
                for item in content_list
                if isinstance(item, dict)
            ) or "MCP tool returned isError=true."
        return McpCallResult(
            ok=not is_error,
            server=self.config.name,
            tool=tool_name,
            content=[c for c in content_list if isinstance(c, dict)],
            structured_content=result.get("structuredContent"),
            is_error=is_error,
            error=error_text,
            duration_ms=duration_ms,
        )

    async def aclose(self) -> None:
        self._initialized = False
        task = self._stream_task
        self._stream_task = None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        client = self._client
        self._client = None
        if client is not None:
            await client.aclose()
        for future in self._pending.values():
            if not future.done():
                future.cancel()
        self._pending.clear()
