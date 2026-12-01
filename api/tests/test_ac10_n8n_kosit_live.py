"""AC10 n8n export, KoSIT official samples (user scope addition), live smoke test."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from apdesk.config import REPO_ROOT, Settings
from apdesk.parsing import parse_invoice
from apdesk.validation.rules import validate

N8N = REPO_ROOT / "integrations" / "n8n" / "ap_exception_desk.workflow.json"
KOSIT = sorted((REPO_ROOT / "fixtures" / "kosit" / "standard").glob("*-INVOICE_*.xml"))


def test_n8n_workflow_structure() -> None:
    wf = json.loads(N8N.read_text(encoding="utf-8"))
    nodes = wf["nodes"]
    names = {n["name"] for n in nodes}
    assert isinstance(wf["connections"], dict)
    for src, outs in wf["connections"].items():
        assert src in names
        for branch in outs["main"]:
            for edge in branch:
                assert edge["node"] in names
    types = [n["type"] for n in nodes]
    http = [n for n in nodes if n["type"] == "n8n-nodes-base.httpRequest"]
    urls = " ".join(n["parameters"]["url"] for n in http)
    assert "/api/invoices/ingest" in urls and "/api/export/extf" in urls
    assert "n8n-nodes-base.wait" in types
    for t in types:
        assert not any(x in t.lower() for x in ("email", "gmail", "smtp", "outlook", "sendgrid", "mailjet"))


def test_kosit_suite_present() -> None:
    assert len(KOSIT) == 66


@pytest.mark.parametrize("path", KOSIT, ids=[p.name for p in KOSIT])
def test_kosit_official_sample_parses_with_zero_rule_errors(path: Path) -> None:
    inv = parse_invoice(path)
    assert inv.invoice_id
    assert [f.rule_id + ": " + f.message for f in validate(inv)] == []


@pytest.mark.live
def test_live_smoke(settings: Settings) -> None:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("live smoke skipped: ANTHROPIC_API_KEY not set (logged in docs/BUDGET.md)")
    from apdesk.llm import AnthropicProvider

    out = AnthropicProvider(settings).generate("EXC-LIVE-SMOKE", "Antworte mit einem kurzen deutschen Satz.")
    assert out.explanation_de
