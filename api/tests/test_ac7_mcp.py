"""AC7: MCP server read tools + token-gated write tools; invalid token rejected and logged."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apdesk.mcp_server import DeskTools, build_server
from tests.conftest import token


def test_read_tools(ingested: TestClient) -> None:
    tools = DeskTools(ingested)
    exc = tools.list_exceptions()
    assert len(exc) == 7
    one = tools.get_exception(exc[0]["id"])
    assert one["id"] == exc[0]["id"]


def test_approve_without_valid_token_is_rejected_and_logged(ingested: TestClient) -> None:
    tools = DeskTools(ingested)
    with pytest.raises(PermissionError):
        tools.approve_draft("DR-RE-2026-1103", "forged-token")
    assert ingested.get("/api/exceptions/EXC-RE-2026-1103").json()["draft"]["status"] == "draft"
    audit = ingested.get("/api/audit").json()
    assert any(a["event"] == "token_rejected" and a["target_id"] == "DR-RE-2026-1103" for a in audit)


def test_approve_with_human_issued_token(ingested: TestClient) -> None:
    tools = DeskTools(ingested)
    t = token(ingested, "approve_draft", "DR-RE-2026-1103")
    assert tools.approve_draft("DR-RE-2026-1103", t)["status"] == "approved_for_send"


def test_reject_and_export_need_tokens(ingested: TestClient) -> None:
    tools = DeskTools(ingested)
    with pytest.raises(PermissionError):
        tools.reject_draft("DR-RE-2026-1103", "nope")
    with pytest.raises(PermissionError):
        tools.export_extf("2026-11", "nope")
    t = token(ingested, "export_extf", "2026-11")
    out = tools.export_extf("2026-11", t)
    data_rows = [ln for ln in out["content_cp1252"].split("\r\n")[2:] if ln]
    assert out["filename"].startswith("EXTF_") and out["booking_lines"] == len(data_rows) > 8


def test_server_registers_tools() -> None:
    names = set(build_server("http://localhost:8001").tool_names())
    assert names == {"list_exceptions", "get_exception", "approve_draft", "reject_draft", "export_extf"}
