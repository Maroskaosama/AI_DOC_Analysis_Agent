"""Calls MCP tools with a per-call timeout and bounded retries with backoff.

Retries happen only for retryable errors (timeout, internal). Validation and
permission errors are returned immediately: retrying them cannot help.
"""
from __future__ import annotations

import time

import anyio
from mcp import Client

from common.config import get_settings
from common.schemas import ErrorCode, ToolError, ToolResponse
from common.telemetry import mark_error, span, tool_results, tool_retries


async def call_tool(name: str, arguments: dict, server=None) -> ToolResponse:
    """`server` defaults to the MCP URL; tests pass the in-process MCPServer."""
    s = get_settings()
    target = server if server is not None else s.mcp_url
    timeout = s.timeout_for(name)  # tools that call the model get longer
    last: ToolResponse | None = None
    for attempt in range(1, s.tool_max_retries + 2):
        with span("mcp.call_tool", **{"tool.name": name, "tool.attempt": attempt}) as sp:
            started = time.monotonic()
            try:
                with anyio.fail_after(timeout):
                    async with Client(target) as client:
                        result = await client.call_tool(name, arguments)
                if result.is_error or result.structured_content is None:
                    text = " ".join(getattr(c, "text", "") for c in result.content)[:300]
                    last = ToolResponse(ok=False, tool=name, error=ToolError.of(ErrorCode.INTERNAL, text or "tool error"))
                else:
                    payload = result.structured_content
                    payload = payload.get("result", payload) if "ok" not in payload else payload
                    last = ToolResponse.model_validate(payload)
            except TimeoutError:
                last = ToolResponse(ok=False, tool=name, error=ToolError.of(ErrorCode.TIMEOUT, f"no answer in {timeout}s"))
            except Exception as e:  # connection refused, server down
                if _is_timeout(e) or time.monotonic() - started >= timeout:
                    # the deadline fired inside the MCP client's task group, which re-raises it wrapped in an
                    # ExceptionGroup: still a timeout, not a server error
                    last = ToolResponse(ok=False, tool=name, error=ToolError.of(ErrorCode.TIMEOUT, f"no answer in {timeout}s"))
                else:
                    last = ToolResponse(ok=False, tool=name, error=ToolError.of(ErrorCode.INTERNAL, f"{type(e).__name__}: {e}"[:300]))
            last.attempts = attempt
            sp.set_attribute("tool.ok", last.ok)
            if not last.ok:
                sp.set_attribute("tool.error_code", last.error.code.value)
                mark_error(sp, f"{name}: {last.error.code.value}")
        if last.ok or not (last.error and last.error.retryable) or attempt > s.tool_max_retries:
            break
        tool_retries.add(1, {"tool": name})
        await anyio.sleep(0.5 * 2 ** (attempt - 1))
    assert last is not None
    tool_results.add(1, {"tool": name, "status": "ok" if last.ok else last.error.code.value})
    return last


def _is_timeout(e: BaseException) -> bool:
    if isinstance(e, TimeoutError):
        return True
    if isinstance(e, BaseExceptionGroup):
        return any(_is_timeout(x) for x in e.exceptions)
    return False
