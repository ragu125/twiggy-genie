from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from app.core.logging import redact_value

logger = logging.getLogger(__name__)

# Explicit allowlist for LLM-selectable tools.
# SECURITY INVARIANT: place_order is STRICTLY EXCLUDED from the LLM tool allowlist.
ALLOWED_LLM_TOOLS: frozenset[str] = frozenset(
    {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "track_order",
        "cancel_order",
    }
)
READ_ONLY_TOOLS: frozenset[str] = frozenset(
    {"search_restaurants", "get_menu", "view_cart", "track_order"}
)
AUTHORIZED_ONLY_TOOLS: frozenset[str] = frozenset({"place_order"})


class MCPClientError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True)
class MCPToolResult:
    name: str
    ok: bool
    data: dict[str, Any]
    error_code: str | None = None
    error_message: str | None = None


def _parse_call_result(tool_name: str, result: Any) -> MCPToolResult:
    text = ""
    for block in getattr(result, "content", []) or []:
        if getattr(block, "type", None) == "text":
            text = block.text
            break

    if getattr(result, "is_error", False):
        idx = text.find("{")
        if idx >= 0:
            try:
                parsed = json.loads(text[idx:])
                err = parsed.get("error", {}) if isinstance(parsed, dict) else {}
                return MCPToolResult(
                    name=tool_name,
                    ok=False,
                    data=parsed,
                    error_code=str(err.get("code", "MCP_TOOL_ERROR")),
                    error_message=str(err.get("message", "Tool execution failed.")),
                )
            except json.JSONDecodeError:
                pass
        return MCPToolResult(
            name=tool_name,
            ok=False,
            data={"ok": False, "error": {"code": "MCP_TOOL_ERROR", "message": text[:300]}},
            error_code="MCP_TOOL_ERROR",
            error_message=text[:300] or "Tool execution failed.",
        )

    # Note: Do NOT redact ephemeral preview tokens (confirmation_id / high_value_challenge)
    # from internal server-side MCPToolResult.data; redaction is applied strictly in
    # sanitize_trace_entry(), format_sse() (except explicit confirmation_required payload),
    # logs, and _scrub_state_for_client().
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return MCPToolResult(name=tool_name, ok=True, data=structured)

    try:
        parsed = json.loads(text) if text else {}
        if not isinstance(parsed, dict):
            parsed = {"value": parsed}
        return MCPToolResult(name=tool_name, ok=True, data=parsed)
    except json.JSONDecodeError:
        return MCPToolResult(name=tool_name, ok=True, data={"raw_text": text})


def sanitize_trace_entry(
    *,
    tool_name: str,
    arguments: dict[str, Any],
    result: MCPToolResult,
) -> dict[str, Any]:
    """Produce a readable, secret-free trace entry safe for persistence and SSE."""
    safe_args = redact_value(dict(arguments))
    summary: dict[str, Any] = {
        "tool": tool_name,
        "arguments": safe_args,
        "ok": result.ok,
    }
    if result.ok:
        data = result.data
        if tool_name == "search_restaurants":
            summary["summary"] = {
                "total": data.get("total"),
                "returned_ids": [
                    it.get("restaurant", {}).get("id") for it in (data.get("items") or [])[:10]
                ],
            }
        elif tool_name == "get_menu":
            summary["summary"] = {
                "restaurant_id": data.get("restaurant", {}).get("id"),
                "total_safe_items": data.get("total"),
                "filtered_out_count": data.get("filtered_out_count"),
            }
        elif tool_name in ("add_to_cart", "view_cart"):
            summary["summary"] = {
                "cart_version": data.get("cart_version"),
                "restaurant_id": data.get("restaurant_id"),
                "item_count": len(data.get("items") or []),
                "total_paise": (data.get("pricing") or {}).get("total_paise"),
                "eta_minutes": data.get("eta_minutes"),
            }
        elif tool_name == "preview_order":
            summary["summary"] = {
                "cart_version": data.get("cart_version"),
                "total_paise": (data.get("pricing") or {}).get("total_paise"),
                "eta_minutes": data.get("eta_minutes"),
                "requires_high_value_confirm": data.get("requires_high_value_confirm"),
                "confirmation_id": "[REDACTED]",
                "high_value_challenge": "[REDACTED]" if data.get("high_value_challenge") else None,
            }
        elif tool_name in ("place_order", "track_order", "cancel_order"):
            summary["summary"] = {
                "order_id": str(data.get("id", "")),
                "order_number": data.get("order_number"),
                "status": data.get("status"),
                "total_paise": (data.get("pricing") or {}).get("total_paise"),
            }
    else:
        summary["error"] = {
            "code": result.error_code,
            "message": result.error_message,
        }
    return summary


class GenieMCPClient:
    """Official Python MCP SDK Streamable HTTP client bound to one user's bearer token.

    Forwards the bearer JWT solely in HTTP Authorization headers — never into prompts,
    logs, traces, or database records.
    """

    def __init__(
        self,
        *,
        mcp_url: str,
        bearer_token: str,
        timeout_seconds: float = 15.0,
    ) -> None:
        self._mcp_url = mcp_url
        self._bearer_token = bearer_token
        self._timeout_seconds = timeout_seconds

    async def discover_tools(self) -> list[dict[str, Any]]:
        """Discover actual tool schemas dynamically from /mcp and strip unauthorized tools."""
        try:
            async with asyncio.timeout(self._timeout_seconds):
                async with create_mcp_http_client(
                    headers={"Authorization": f"Bearer {self._bearer_token}"}
                ) as http_client:
                    async with streamable_http_client(
                        self._mcp_url, http_client=http_client
                    ) as (read, write):
                        async with ClientSession(read, write) as session:
                            await session.initialize()
                            resp = await session.list_tools()
                            schemas: list[dict[str, Any]] = []
                            for tool in resp.tools:
                                if tool.name in ALLOWED_LLM_TOOLS:
                                    schemas.append(
                                        {
                                            "name": tool.name,
                                            "description": tool.description or "",
                                            "input_schema": tool.input_schema,
                                        }
                                    )
                            return schemas
        except TimeoutError as exc:
            raise MCPClientError("MCP_TIMEOUT", "Timed out connecting to MCP server.") from exc
        except Exception as exc:
            logger.warning("MCP tool discovery failed: %s", type(exc).__name__)
            raise MCPClientError(
                "MCP_UNAVAILABLE", "Unable to reach the ordering service right now."
            ) from exc

    async def call_tool(
        self,
        *,
        name: str,
        arguments: dict[str, Any],
        allow_authorized_placement: bool = False,
    ) -> MCPToolResult:
        if name not in ALLOWED_LLM_TOOLS:
            if not (allow_authorized_placement and name in AUTHORIZED_ONLY_TOOLS):
                raise MCPClientError(
                    "TOOL_NOT_ALLOWED",
                    f"Tool '{name}' is not permitted in this execution context.",
                )

        # Controlled retry: 1 retry for read-only tools ONLY; never auto-retry mutating/placement calls.
        max_attempts = 2 if name in READ_ONLY_TOOLS else 1
        last_exc: Exception | None = None

        for attempt in range(max_attempts):
            try:
                async with asyncio.timeout(self._timeout_seconds):
                    async with create_mcp_http_client(
                        headers={"Authorization": f"Bearer {self._bearer_token}"}
                    ) as http_client:
                        async with streamable_http_client(
                            self._mcp_url, http_client=http_client
                        ) as (read, write):
                            async with ClientSession(read, write) as session:
                                await session.initialize()
                                raw_result = await session.call_tool(name, arguments)
                                return _parse_call_result(name, raw_result)
            except TimeoutError as exc:
                last_exc = exc
                if attempt + 1 < max_attempts:
                    await asyncio.sleep(0.25)
                    continue
                raise MCPClientError("MCP_TIMEOUT", f"Tool '{name}' timed out.") from exc
            except Exception as exc:
                last_exc = exc
                logger.warning("MCP tool '%s' error: %s", name, type(exc).__name__)
                if attempt + 1 < max_attempts:
                    await asyncio.sleep(0.25)
                    continue
                raise MCPClientError(
                    "MCP_UNAVAILABLE",
                    "Ordering service encountered a connection error.",
                ) from exc

        raise MCPClientError("MCP_UNAVAILABLE", f"Tool '{name}' failed: {type(last_exc).__name__}")
