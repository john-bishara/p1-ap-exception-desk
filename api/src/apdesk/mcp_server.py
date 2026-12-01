"""MCP server (Python MCP SDK 2.x MCPServer, stdio): read tools + token-gated write tools.

Write tools never touch the database or outbox themselves: they call the HTTP API, so
POST /api/drafts/{id}/approve stays the only path to `approved_for_send`. A write tool needs a short-lived
approval token that the API issues only after a human action in the UI.
Run: uv run --project api python -m apdesk.mcp_server   (APDESK_API_URL, default http://localhost:8001)
"""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import urlparse

import httpx

ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


def _safe_id(value: str) -> str:
    if not ID_RE.match(value):
        raise ValueError("invalid id")
    return value


class DeskTools:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def _json(self, r: httpx.Response) -> Any:
        if r.status_code == 403:
            raise PermissionError(r.json().get("detail", "approval token rejected"))
        r.raise_for_status()
        return r.json()

    def list_exceptions(self) -> list[dict[str, Any]]:
        return list(self._json(self.client.get("/api/exceptions")))

    def get_exception(self, exception_id: str) -> dict[str, Any]:
        return dict(self._json(self.client.get(f"/api/exceptions/{_safe_id(exception_id)}")))

    def approve_draft(self, draft_id: str, token: str) -> dict[str, Any]:
        r = self.client.post(f"/api/drafts/{_safe_id(draft_id)}/approve", headers={"X-Approval-Token": token})
        return dict(self._json(r))

    def reject_draft(self, draft_id: str, token: str) -> dict[str, Any]:
        r = self.client.post(f"/api/drafts/{_safe_id(draft_id)}/reject", headers={"X-Approval-Token": token})
        return dict(self._json(r))

    def export_extf(self, month: str, token: str) -> dict[str, Any]:
        r = self.client.get("/api/export/extf", params={"month": month}, headers={"X-Approval-Token": token})
        if r.status_code == 403:
            raise PermissionError(r.json().get("detail", "approval token rejected"))
        r.raise_for_status()
        name = re.search(r'filename="([^"]+)"', r.headers.get("content-disposition", ""))
        return {
            "filename": name.group(1) if name else None,
            "booking_lines": int(r.headers["x-booking-lines"]),
            "note": r.headers.get("x-format-note"),
            "content_cp1252": r.content.decode("cp1252"),
        }


def _local_only(api_url: str) -> str:
    host = urlparse(api_url).hostname
    if host not in {"localhost", "127.0.0.1", "::1", "api"}:
        raise ValueError("APDESK_API_URL must point at the local desk API")
    return api_url


class _Server:
    def __init__(self, api_url: str) -> None:
        from mcp.server.mcpserver import MCPServer

        self.tools = DeskTools(httpx.Client(base_url=_local_only(api_url), timeout=30))
        self.mcp = MCPServer("ap-exception-desk")
        t = self.tools

        @self.mcp.tool()
        def list_exceptions() -> list[dict[str, Any]]:
            """List open AP exceptions (validation errors and PO variances). Read-only."""
            return t.list_exceptions()

        @self.mcp.tool()
        def get_exception(exception_id: str) -> dict[str, Any]:
            """Get one exception with its explanation and draft (ai_label says whether a model wrote it). Read-only."""
            return t.get_exception(exception_id)

        @self.mcp.tool()
        def approve_draft(draft_id: str, token: str) -> dict[str, Any]:
            """Approve a supplier draft. Needs a human-issued approval token. Writes to outbox; sends nothing."""
            return t.approve_draft(draft_id, token)

        @self.mcp.tool()
        def reject_draft(draft_id: str, token: str) -> dict[str, Any]:
            """Reject a supplier draft. Needs a human-issued approval token."""
            return t.reject_draft(draft_id, token)

        @self.mcp.tool()
        def export_extf(month: str, token: str) -> dict[str, Any]:
            """Export clean + released invoices of YYYY-MM as an EXTF CSV. Needs a human-issued approval token."""
            return t.export_extf(month, token)

    def tool_names(self) -> list[str]:
        """Names as registered with the MCP SDK (what a client sees in tools/list)."""
        import asyncio

        return [tool.name for tool in asyncio.run(self.mcp.list_tools())]

    def run(self) -> None:
        self.mcp.run()


def build_server(api_url: str) -> _Server:
    return _Server(api_url)


if __name__ == "__main__":
    build_server(os.environ.get("APDESK_API_URL", "http://localhost:8001")).run()
