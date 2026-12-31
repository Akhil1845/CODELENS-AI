"""Live stdio subprocess MCP client speaking newline-delimited JSON-RPC 2.0."""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from typing import Any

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


class StdioMcpClient:
    """Manages a real stdio MCP server subprocess with strict env allowlisting and timeouts."""

    def __init__(self, config: McpServerConfig) -> None:
        if config.transport != "stdio":
            raise ValueError("StdioMcpClient requires transport='stdio'.")
        self.config = config
        self._proc: asyncio.subprocess.Process | None = None
        self._next_id = 0
        self._initialized = False
        self._lock = asyncio.Lock()

    async def __aenter__(self) -> StdioMcpClient:
        await self.connect()
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()

    def _allocate_id(self) -> int:
        self._next_id += 1
        return self._next_id

    async def connect(self) -> dict[str, Any]:
        if self._proc is not None and self._initialized:
            return {}
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *self.config.command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.config.cwd,
                env=self.config.build_subprocess_env(),
            )
        except OSError as exc:
            raise McpTransportError(
                f"Failed to start stdio MCP server '{self.config.name}': {exc}"
            ) from exc

        try:
            init_result = await self._request("initialize", build_initialize_params())
            await self._notify("notifications/initialized")
            self._initialized = True
            return init_result if isinstance(init_result, dict) else {}
        except Exception:
            await self.aclose()
            raise

    async def _write_message(self, payload: dict[str, Any]) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise McpTransportError(f"stdio MCP server '{self.config.name}' is not connected.")
        encoded = (json.dumps(payload) + "\n").encode("utf-8")
        try:
            self._proc.stdin.write(encoded)
            await self._proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError, OSError) as exc:
            raise McpTransportError(
                f"Failed writing to stdio MCP server '{self.config.name}': {exc}"
            ) from exc

    async def _read_stderr_tail(self) -> str:
        if self._proc is None or self._proc.stderr is None:
            return ""
        try:
            data = await asyncio.wait_for(self._proc.stderr.read(2048), timeout=0.2)
            return data.decode("utf-8", errors="replace").strip()
        except Exception:
            return ""

    async def _read_response(self, expected_id: int) -> dict[str, Any]:
        if self._proc is None or self._proc.stdout is None:
            raise McpTransportError(f"stdio MCP server '{self.config.name}' is not connected.")
        while True:
            raw = await asyncio.wait_for(
                self._proc.stdout.readline(),
                timeout=self.config.timeout_seconds,
            )
            if not raw:
                stderr = await self._read_stderr_tail()
                raise McpTransportError(
                    f"stdio MCP server '{self.config.name}' closed stdout unexpectedly"
                    + (f": {stderr}" if stderr else ".")
                )
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError as exc:
                raise McpProtocolError(
                    f"stdio MCP server '{self.config.name}' emitted invalid JSON: {line[:200]}"
                ) from exc
            if isinstance(msg, dict) and msg.get("id") == expected_id:
                return msg
            # Ignore unsolicited notifications without matching id.

    async def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        await self._write_message(build_jsonrpc_notification(method, params))

    async def _request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        async with self._lock:
            req_id = self._allocate_id()
            await self._write_message(build_jsonrpc_request(req_id, method, params))
            try:
                msg = await self._read_response(req_id)
            except TimeoutError as exc:
                raise McpTransportError(
                    f"MCP '{method}' on '{self.config.name}' timed out after "
                    f"{self.config.timeout_seconds}s."
                ) from exc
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
        proc = self._proc
        self._proc = None
        self._initialized = False
        if proc is None:
            return
        if proc.stdin is not None:
            with contextlib.suppress(OSError):
                proc.stdin.close()
        if proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except TimeoutError:
                proc.kill()
                await proc.wait()
            except ProcessLookupError:
                pass
