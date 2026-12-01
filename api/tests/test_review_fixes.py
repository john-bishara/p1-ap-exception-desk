"""Regression tests for the Step-8 code-review and final security-audit findings (ARCHITECTURE.md D26-D28)."""

from __future__ import annotations

import shutil
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from apdesk.api import create_app
from apdesk.config import Settings
from apdesk.matching.po_match import PoLine, match
from apdesk.parsing import parse_invoice
from apdesk.validation.rules import validate
from tests.conftest import DEMO_INVOICES, FIXTURES, token


def _fx(tmp_path: Path) -> Path:
    dst = tmp_path / "fx"
    shutil.copytree(FIXTURES, dst, ignore=shutil.ignore_patterns("kosit", "heldout"))
    return dst


def test_extf_column_row_has_real_umlauts(ingested: TestClient) -> None:
    t = token(ingested, "export_extf", "2026-11")
    raw = ingested.get("/api/export/extf?month=2026-11", headers={"X-Approval-Token": t}).content
    line2 = raw.split(b"\r\n")[1]
    assert "BU-Schlüssel".encode("cp1252") in line2
    assert b"\xc3" not in line2  # no UTF-8 mojibake


def test_br_co_16_amount_due() -> None:
    inv = parse_invoice(DEMO_INVOICES / "RE-2026-1101.xml")
    inv.payable = (inv.payable or Decimal(0)) * 10
    assert "BR-CO-16" in {f.rule_id for f in validate(inv)}


def _po(item: str, qty: str, price: str, line: int = 1) -> PoLine:
    return PoLine("PO-T", line, item, "x", Decimal(qty), "C62", Decimal(price), "EUR", "S01")


def test_line_amount_must_equal_quantity_times_price() -> None:
    inv = parse_invoice(DEMO_INVOICES / "RE-2026-1107.xml")  # 20 x 17.25 = 345.00
    inv.po_reference = "PO-T"
    inv.lines[0].net_amount = Decimal("3450.00")
    kinds = {d.kind for d in match(inv, {"PO-T": [_po("FB-330", "20", "17.25")]}, Decimal(2), Decimal(0))}
    assert "line_amount" in kinds


def test_same_po_line_cannot_be_billed_twice() -> None:
    inv = parse_invoice(DEMO_INVOICES / "RE-2026-1107.xml")
    inv.po_reference = "PO-T"
    inv.lines = [inv.lines[0], inv.lines[0].model_copy(update={"line_id": "2"})]
    d = match(inv, {"PO-T": [_po("FB-330", "20", "17.25")]}, Decimal(2), Decimal(0))
    assert [(x.kind, x.ordered, x.invoiced) for x in d] == [("quantity", Decimal(20), Decimal(40))]


def test_changed_iban_is_flagged(settings: Settings, tmp_path: Path) -> None:
    settings.fixtures_dir = _fx(tmp_path)
    f = settings.fixtures_dir / "invoices" / "RE-2026-1101.xml"
    # a different but checksum-valid IBAN (classic payment-diversion pattern)
    f.write_text(
        f.read_text(encoding="utf-8").replace(
            "DE55000010010001234501",
            "DE89370400440532013000",  # pragma: allowlist secret
        ),
        encoding="utf-8",
    )
    with TestClient(create_app(settings)) as c:
        c.post("/api/invoices/ingest", json={"batch": "demo"})
        inv = c.get("/api/invoices/RE-2026-1101").json()
    assert inv["label"] == "po_variance" and {d["kind"] for d in inv["diffs"]} == {"iban"}


def test_approve_token_bound_to_draft_text(ingested: TestClient) -> None:
    t = token(ingested, "approve_draft", "DR-RE-2026-1103")
    ingested.put("/api/drafts/DR-RE-2026-1103", json={"body": "Text that no human reviewed."})
    r = ingested.post("/api/drafts/DR-RE-2026-1103/approve", headers={"X-Approval-Token": t})
    assert r.status_code == 403 and "content changed" in r.json()["detail"]


def test_prompt_facts_hold_only_desk_controlled_values(ingested: TestClient) -> None:
    prev = ingested.get("/api/exceptions/EXC-RE-2026-1105").json()["redaction_preview"]
    head = prev.split("<rechnungsdaten>")[0]
    assert "price" in head and "13.65" not in head  # numbers echoed from the invoice live inside the block


def test_exception_list_survives_reingest_of_changed_invoice(settings: Settings, tmp_path: Path) -> None:
    settings.fixtures_dir = _fx(tmp_path)
    with TestClient(create_app(settings)) as c:
        c.post("/api/invoices/ingest", json={"batch": "demo"})
        t = token(c, "approve_draft", "DR-RE-2026-1109")
        assert (
            c.post("/api/drafts/DR-RE-2026-1109/approve", headers={"X-Approval-Token": t}).status_code == 200
        )
        f = settings.fixtures_dir / "invoices" / "RE-2026-1109.xml"
        f.write_text(f.read_text(encoding="utf-8").replace("Leipzig", "Halle"), encoding="utf-8")
        c.post("/api/invoices/ingest", json={"batch": "demo"})
        r = c.get("/api/exceptions")
        assert r.status_code == 200 and len(r.json()) == 7
        fresh = c.get("/api/exceptions/EXC-RE-2026-1109").json()
        assert fresh["draft"]["status"] == "draft"  # new AI output for the new content
        assert len(c.get("/api/outbox").json()) == 1  # the earlier approved draft stays in the history
