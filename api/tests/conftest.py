from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apdesk.config import REPO_ROOT, Settings

FIXTURES = REPO_ROOT / "fixtures"
DEMO_INVOICES = FIXTURES / "invoices"
EXPECTED: dict[str, dict[str, Any]] = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))
UBL_CLEAN = DEMO_INVOICES / "RE-2026-1101.xml"
CII_CLEAN = DEMO_INVOICES / "RE-2026-1107.xml"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    s = Settings()
    s.mode = "offline"
    s.data_dir = tmp_path / "data"
    s.outbox_dir = tmp_path / "outbox"
    s.fixtures_dir = FIXTURES
    s.config_dir = REPO_ROOT / "config"
    s.extra_allowed_hosts = ["testserver"]  # TestClient default host; production never allows it
    return s


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    from apdesk.api import create_app

    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture
def ingested(client: TestClient) -> TestClient:
    r = client.post("/api/invoices/ingest", json={"batch": "demo"})
    assert r.status_code == 200, r.text
    return client


def ui_secret(client: TestClient) -> str:
    return (Path(client.app.state.settings.data_dir) / "ui_secret").read_text(encoding="utf-8").strip()  # type: ignore[attr-defined]


def token(client: TestClient, action: str, target_id: str) -> str:
    """Simulates the UI proxy: the human click path, which carries the per-install UI secret."""
    r = client.post(
        "/api/approval-tokens",
        json={"action": action, "target_id": target_id},
        headers={"X-Desk-UI-Secret": ui_secret(client)},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["token"])


def copy_tree(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst)
    return dst
