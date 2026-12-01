"""AC5: deterministic redaction before ANY LLM request (live or recorded lookup)."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from apdesk.config import Settings
from apdesk.redact import Redactor
from tests.conftest import FIXTURES

SUPPLIERS = list(csv.DictReader((FIXTURES / "suppliers.csv").open(encoding="utf-8")))
IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def test_redactor_masks_iban_email_phone_names() -> None:
    r = Redactor(["Greta Halbmond"]).redact(
        "Kontakt Greta Halbmond, g.halbmond@fernwald-bau.example, Tel. +49 30 0000 1101, "
        "IBAN DE55000010010001234501 bzw. DE55 0000 1001 0001 2345 01"
    )
    for raw in ("Greta", "Halbmond", "g.halbmond", "+49 30", "DE5500001001", "DE55 0000"):
        assert raw not in r.text, raw
    assert "[NAME_1]" in r.text and "[EMAIL_1]" in r.text and "[PHONE_1]" in r.text and "[IBAN_1]" in r.text
    assert r.mapping["[NAME_1]"] == "Greta Halbmond"


def test_redaction_is_deterministic() -> None:
    t = "Greta Halbmond g.halbmond@fernwald-bau.example"
    assert Redactor(["Greta Halbmond"]).redact(t).text == Redactor(["Greta Halbmond"]).redact(t).text


def test_llm_request_log_has_no_unmasked_pii(ingested: TestClient, settings: Settings) -> None:
    log = Path(settings.data_dir) / "llm_requests.jsonl"
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 7  # one per exception, logged before the recorded lookup
    text = "\n".join(lines)
    assert not IBAN_RE.search(text)
    assert not EMAIL_RE.search(text)
    for s in SUPPLIERS:
        assert s["iban"] not in text and s["contact_email"] not in text and s["contact_name"] not in text
        assert s["contact_phone"] not in text
    rec = json.loads(lines[0])
    assert rec["mode"] == "offline" and "prompt" in rec


def test_redaction_preview_exposed_for_ui(ingested: TestClient) -> None:
    e = ingested.get("/api/exceptions/EXC-RE-2026-1104").json()
    assert "[IBAN_1]" in e["redaction_preview"]
    assert not IBAN_RE.search(e["redaction_preview"])
