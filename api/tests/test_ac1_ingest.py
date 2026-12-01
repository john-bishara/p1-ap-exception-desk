"""AC1: ingest + classify the demo batch; result exactly matches fixtures/expected.json."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import EXPECTED


def test_ingest_matches_expected_exactly(client: TestClient) -> None:
    r = client.post("/api/invoices/ingest", json={"batch": "demo"})
    assert r.status_code == 200, r.text
    body = r.json()
    got = {i["invoice_id"]: i for i in body["invoices"]}
    assert set(got) == set(EXPECTED)
    for iid, exp in EXPECTED.items():
        assert got[iid]["label"] == exp["label"], iid
        assert sorted(f["rule_id"] for f in got[iid]["failures"]) == sorted(exp["rules"]), iid
        assert sorted({int(d["line_id"]) for d in got[iid]["diffs"]}) == sorted(exp["variance_lines"]), iid
    assert body["counts"] == {"total": 15, "clean": 8, "validation_error": 4, "po_variance": 3}


def test_ingest_is_deterministic_and_idempotent(client: TestClient) -> None:
    a = client.post("/api/invoices/ingest", json={"batch": "demo"}).json()
    b = client.post("/api/invoices/ingest", json={"batch": "demo"}).json()
    assert a == b
    assert len(client.get("/api/invoices").json()) == 15


def test_ingest_rejects_unknown_batch(client: TestClient) -> None:
    assert client.post("/api/invoices/ingest", json={"batch": "../../etc"}).status_code == 422


def test_variance_invoice_is_held(ingested: TestClient) -> None:
    inv = ingested.get("/api/invoices/RE-2026-1105").json()
    assert inv["label"] == "po_variance"
    assert inv["export_status"] == "held: not exported"
    clean = ingested.get("/api/invoices/RE-2026-1101").json()
    assert clean["export_status"] == "exportable"
