"""AC9: Docker by default. Static checks run offline; the compose smoke test is marked docker."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from apdesk.config import REPO_ROOT

API_DF = REPO_ROOT / "api" / "Dockerfile"
UI_DF = REPO_ROOT / "ui" / "Dockerfile"


def test_dockerfiles_use_slim_bases_and_no_secrets() -> None:
    api, ui = API_DF.read_text(), UI_DF.read_text()
    assert "FROM python:3.12-slim" in api
    assert "node:22-alpine" in ui
    for df in (api, ui):
        assert ".env" not in df
        assert "ANTHROPIC_API_KEY" not in df


def test_dockerignore_excludes_env() -> None:
    for p in (REPO_ROOT / ".dockerignore", REPO_ROOT / "ui" / ".dockerignore"):
        lines = {ln.strip() for ln in p.read_text().splitlines()}
        assert ".env" in lines and "**/.env" in lines


def test_compose_has_healthchecks_ports_and_readonly_fixtures() -> None:
    c = (REPO_ROOT / "compose.yaml").read_text()
    assert c.count("healthcheck:") == 2
    assert '"127.0.0.1:8001:8001"' in c and '"127.0.0.1:3001:3001"' in c  # loopback only
    assert "./fixtures:/app/fixtures:ro" in c


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_demo_local_api_health(tmp_path: Path) -> None:
    """Health test for the no-Docker fallback (API part of scripts/demo-local.sh)."""
    port = _free_port()
    env = {**os.environ, "APDESK_DATA_DIR": str(tmp_path / "d"), "APDESK_OUTBOX_DIR": str(tmp_path / "o")}
    env.pop("ANTHROPIC_API_KEY", None)
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "apdesk.api:app", "--port", str(port)], env=env)
    try:
        for _ in range(60):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as r:  # noqa: S310
                    assert json.loads(r.read()) == {"status": "ok", "mode": "offline"}
                    break
            except OSError:
                time.sleep(0.5)
        else:
            pytest.fail("demo-local API did not become healthy")
    finally:
        proc.terminate()
        proc.wait(timeout=10)
    assert "demo-local" in (REPO_ROOT / "scripts" / "demo-local.sh").read_text()


@pytest.mark.docker
def test_compose_smoke_through_ui_proxy() -> None:
    up = ["docker", "compose", "up", "-d", "--build", "--wait", "--wait-timeout", "600"]
    subprocess.run(up, cwd=REPO_ROOT, check=True)  # noqa: S603
    try:
        with urllib.request.urlopen("http://localhost:3001/api/health", timeout=10) as r:  # noqa: S310
            assert json.loads(r.read())["status"] == "ok"
    finally:
        subprocess.run(["docker", "compose", "down"], cwd=REPO_ROOT, check=False)  # noqa: S603
