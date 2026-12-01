"""AC6: DATEV EXTF Buchungsstapel export."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from apdesk.export.extf import sanitize_belegfeld
from tests.conftest import token


def export(c: TestClient, month: str = "2026-11") -> tuple[str, bytes]:
    t = token(c, "export_extf", month)
    r = c.get(f"/api/export/extf?month={month}", headers={"X-Approval-Token": t})
    assert r.status_code == 200, r.text
    cd = r.headers["content-disposition"]
    name = re.search(r'filename="?([^";]+)"?', cd).group(1)  # type: ignore[union-attr]
    return name, r.content


def records(raw: bytes) -> list[list[str]]:
    text = raw.decode("cp1252")
    assert "\r\n" in text and "\n" not in text.replace("\r\n", "")
    return [ln.split(";") for ln in text.split("\r\n") if ln]


def test_filename_encoding_and_header(ingested: TestClient) -> None:
    name, raw = export(ingested)
    assert re.fullmatch(r"EXTF_\d+\.csv", name)
    rows = records(raw)
    h = rows[0]
    assert len(h) == 31
    assert h[0] == '"EXTF"' and h[1] == "700" and h[2] == "21" and h[3] == '"Buchungsstapel"' and h[4] == "13"
    assert h[14] == "20261101" and h[15] == "20261130"
    assert h[20] == "0"  # Festschreibung


def test_column_row_and_booking_lines(ingested: TestClient) -> None:
    _, raw = export(ingested)
    rows = records(raw)
    assert rows[1][0].strip('"').startswith("Umsatz")
    assert len(rows[1]) == 125
    data = rows[2:]
    # 8 clean invoices, nothing released yet; one booking row per VAT group, so mixed-rate invoices have 2
    assert len({r[10] for r in data}) == 8
    assert len(data) > 8
    for r in data:
        assert len(r) == 125
        assert re.fullmatch(r"\d{4}", r[9])  # Belegdatum DDMM
        assert r[113] == "0"  # record Festschreibung
        assert re.fullmatch(r'"[A-Za-z0-9$&%*+\-/]{1,36}"', r[10])
        assert re.fullmatch(r"\d+,\d{2}", r[0])


def test_release_adds_variance_invoice(ingested: TestClient) -> None:
    t = token(ingested, "release_invoice", "RE-2026-1111")
    assert (
        ingested.post("/api/invoices/RE-2026-1111/release", headers={"X-Approval-Token": t}).status_code
        == 200
    )
    _, raw = export(ingested)
    assert len({r[10] for r in records(raw)[2:]}) == 9


def test_validation_error_cannot_be_released(ingested: TestClient) -> None:
    t = token(ingested, "release_invoice", "RE-2026-1103")
    assert (
        ingested.post("/api/invoices/RE-2026-1103/release", headers={"X-Approval-Token": t}).status_code
        == 409
    )


def test_accounts_only_from_kontierung(ingested: TestClient) -> None:
    _, raw = export(ingested)
    data = records(raw)[2:]
    kontos = {r[6] for r in data}
    gegen = {r[7] for r in data}
    assert kontos <= {"70001", "70002", "70003", "70004", "70005", "70006", "70099"}
    assert gegen <= {"5900", "6815", "5800", "5400", "6495", "6330", "6300"}


def test_export_requires_token_and_valid_month(ingested: TestClient) -> None:
    assert ingested.get("/api/export/extf?month=2026-11").status_code == 403
    t = token(ingested, "export_extf", "2026-13")
    assert ingested.get("/api/export/extf?month=2026-13", headers={"X-Approval-Token": t}).status_code == 422


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("RE 2026/1101", "RE2026/1101"),
        ("Rechnung Nr. Ä-ü 7", "RechnungNrAe-ue7"),
        ("X" * 50, "X" * 36),
        ("A;B,C:D.E", "ABCDE"),
    ],
)
def test_sanitize_belegfeld(raw: str, clean: str) -> None:
    assert sanitize_belegfeld(raw) == clean
