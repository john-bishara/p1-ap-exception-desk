"""MCP server: read tools + token-gated write tools. Writes go through the HTTP API."""

from __future__ import annotations

from typing import Any

import httpx


class DeskTools:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def list_exceptions(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def get_exception(self, exception_id: str) -> dict[str, Any]:
        raise NotImplementedError

    def approve_draft(self, draft_id: str, token: str) -> dict[str, Any]:
        raise NotImplementedError

    def reject_draft(self, draft_id: str, token: str) -> dict[str, Any]:
        raise NotImplementedError

    def export_extf(self, month: str, token: str) -> dict[str, Any]:
        raise NotImplementedError



def build_server(api_url: str) -> Any:
    raise NotImplementedError
