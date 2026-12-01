"""Regression tests for the second independent review (one section per finding)."""

from __future__ import annotations

import hashlib
import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from apdesk.config import REPO_ROOT, Settings
from apdesk.desk import Desk, draft_fingerprint, valid_id
from apdesk.export.extf import build_extf, export_hold_reason, load_client_config, load_kontierung
from apdesk.llm import LlmOutput, RecordedProvider
from apdesk.matching.po_match import PoLine, load_pos, match
from apdesk.models import Invoice, InvoiceLine
from apdesk.parsing import parse_invoice
from apdesk.validation.rules import validate
from tests.conftest import CII_CLEAN, EXPECTED, FIXTURES, UBL_CLEAN, ui_secret

FP_VECTOR = "9270f8b30ca2b7cf4ff1ab99c08831151a20aedb6d35febba182f95c042965cb"  # pragma: allowlist secret
EN16931_ONLY = "urn:cen.eu:en16931:2017"  # plain EN 16931 / ZUGFeRD EN16931 profile, not XRechnung


def _ids(inv: Invoice) -> set[str]:
    return {f.rule_id for f in validate(inv)}


# ---------------------------------------------------------------- finding 4: BR-DE-* only for XRechnung
def test_br_de_15_not_applied_to_non_xrechnung() -> None:
    for path in (UBL_CLEAN, CII_CLEAN):
        inv = parse_invoice(path)
        inv.customization_id = EN16931_ONLY
        inv.buyer_reference = None
        assert "BR-DE-15" not in _ids(inv), path.name


def test_br_de_15_still_applied_to_xrechnung() -> None:
    inv = parse_invoice(UBL_CLEAN)
    assert "xrechnung" in (inv.customization_id or "")
    inv.buyer_reference = None
    assert "BR-DE-15" in _ids(inv)


def test_pdf_without_buyer_reference_is_not_br_de_15() -> None:
    inv = parse_invoice(UBL_CLEAN)
    inv.syntax, inv.customization_id, inv.buyer_reference = "pdf", None, None
    assert "BR-DE-15" not in _ids(inv)


def test_bad_iban_on_non_xrechnung_is_still_an_exception() -> None:
    inv = parse_invoice(UBL_CLEAN)
    inv.customization_id = EN16931_ONLY
    assert inv.iban
    inv.iban = inv.iban[:-2] + inv.iban[-1] + inv.iban[-2]
    got = _ids(inv)
    assert "BR-DE-19" not in got and "AP-IBAN-01" in got


# ---------------------------------------------------------------- finding 6: line allowances / charges (BG-27/28)
UBL_LINE_AC = (
    '<cbc:LineExtensionAmount currencyID="EUR">800.00</cbc:LineExtensionAmount>'
    "<cac:AllowanceCharge><cbc:ChargeIndicator>false</cbc:ChargeIndicator>"
    "<cbc:AllowanceChargeReason>Rabatt</cbc:AllowanceChargeReason>"
    '<cbc:Amount currencyID="EUR">30.00</cbc:Amount></cac:AllowanceCharge>'
    "<cac:AllowanceCharge><cbc:ChargeIndicator>true</cbc:ChargeIndicator>"
    "<cbc:AllowanceChargeReason>Anfahrt</cbc:AllowanceChargeReason>"
    '<cbc:Amount currencyID="EUR">8.00</cbc:Amount></cac:AllowanceCharge>'
)
CII_LINE_AC = (
    "<ram:SpecifiedTradeAllowanceCharge><ram:ChargeIndicator><udt:Indicator>false</udt:Indicator>"
    "</ram:ChargeIndicator><ram:ActualAmount>45.00</ram:ActualAmount><ram:Reason>Rabatt</ram:Reason>"
    "</ram:SpecifiedTradeAllowanceCharge>"
    "<ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>300.00</ram:LineTotalAmount>"
)


def _variant(src: Path, dst: Path, old: str, new: str) -> Path:
    text = src.read_text(encoding="utf-8")
    assert old in text
    dst.write_text(text.replace(old, new, 1), encoding="utf-8")
    return dst


def test_ubl_line_allowance_and_charge_are_parsed(tmp_path: Path) -> None:
    p = _variant(
        UBL_CLEAN,
        tmp_path / "ubl.xml",
        '<cbc:LineExtensionAmount currencyID="EUR">822.00</cbc:LineExtensionAmount>',
        UBL_LINE_AC,
    )
    ln = parse_invoice(p).lines[1]
    assert ln.allowance_total == Decimal("30.00") and ln.charge_total == Decimal("8.00")


def test_cii_line_allowance_is_parsed(tmp_path: Path) -> None:
    p = _variant(
        CII_CLEAN,
        tmp_path / "cii.xml",
        "<ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>345.00</ram:LineTotalAmount>",
        CII_LINE_AC,
    )
    ln = parse_invoice(p).lines[0]
    assert ln.allowance_total == Decimal("45.00") and ln.charge_total == Decimal(0)


def test_line_allowance_is_not_a_line_amount_diff(tmp_path: Path) -> None:
    pos = load_pos(FIXTURES / "purchase_orders.csv")
    p = _variant(
        UBL_CLEAN,
        tmp_path / "ubl.xml",
        '<cbc:LineExtensionAmount currencyID="EUR">822.00</cbc:LineExtensionAmount>',
        UBL_LINE_AC,
    )
    diffs = match(parse_invoice(p), pos, Decimal(2), Decimal(0))
    assert [d for d in diffs if d.kind == "line_amount"] == []


def test_wrong_line_net_with_allowance_is_still_caught(tmp_path: Path) -> None:
    pos = load_pos(FIXTURES / "purchase_orders.csv")
    p = _variant(
        UBL_CLEAN,
        tmp_path / "ubl.xml",
        '<cbc:LineExtensionAmount currencyID="EUR">822.00</cbc:LineExtensionAmount>',
        UBL_LINE_AC.replace("800.00", "790.00"),
    )
    diffs = match(parse_invoice(p), pos, Decimal(2), Decimal(0))
    assert [d.kind for d in diffs] == ["line_amount"]


# ---------------------------------------------------------------- finding 7: several PO lines, units, currency
def _po(*lines: tuple[int, str, str, str, str, str]) -> dict[str, list[PoLine]]:
    return {
        "PO-T": [
            PoLine("PO-T", no, item, "x", Decimal(qty), unit, Decimal(price), cur, "S01")
            for no, item, qty, unit, price, cur in lines
        ]
    }


def _inv(*lines: tuple[str, str, str, str], currency: str = "EUR") -> Invoice:
    return Invoice(
        invoice_id="T-1",
        syntax="ubl",
        currency=currency,
        po_reference="PO-T",
        lines=[
            InvoiceLine(
                line_id=str(i),
                item_id=item,
                quantity=Decimal(q),
                unit=unit,
                unit_price=Decimal(p),
                net_amount=Decimal(q) * Decimal(p),
            )
            for i, (item, q, unit, p) in enumerate(lines, 1)
        ],
    )


def test_price_checked_against_the_matching_po_line_not_the_first() -> None:
    pos = _po((1, "A", "10", "C62", "5.00", "EUR"), (2, "A", "10", "C62", "6.00", "EUR"))
    inv = _inv(("A", "10", "C62", "5.00"), ("A", "10", "C62", "6.00"))
    assert match(inv, pos, Decimal(2), Decimal(0)) == []


def test_price_outside_every_po_line_is_reported_against_the_closest() -> None:
    pos = _po((1, "A", "10", "C62", "5.00", "EUR"), (2, "A", "10", "C62", "6.00", "EUR"))
    diffs = match(_inv(("A", "20", "C62", "6.60")), pos, Decimal(2), Decimal(0))
    assert [(d.kind, d.po_line_no) for d in diffs] == [("price", 2)]


def test_unit_mismatch_is_a_variance() -> None:
    pos = _po((1, "A", "10", "C62", "5.00", "EUR"))
    diffs = match(_inv(("A", "10", "KGM", "5.00")), pos, Decimal(2), Decimal(0))
    assert "unit" in {d.kind for d in diffs}


def test_currency_mismatch_is_a_variance() -> None:
    pos = _po((1, "A", "10", "C62", "5.00", "EUR"))
    diffs = match(_inv(("A", "10", "C62", "5.00"), currency="USD"), pos, Decimal(2), Decimal(0))
    assert "currency" in {d.kind for d in diffs}


# ---------------------------------------------------------------- helpers: a throwaway batch folder
def make_batch(root: Path, xml: dict[str, str] | None = None, pdf: dict[str, str] | None = None) -> Path:
    (root / "invoices" / "pdf").mkdir(parents=True)
    for name in ("purchase_orders.csv", "suppliers.csv"):
        shutil.copy(FIXTURES / name, root / name)
    for name, text in (xml or {}).items():
        (root / "invoices" / name).write_text(text, encoding="utf-8")
    for name, text in (pdf or {}).items():
        (root / "invoices" / "pdf" / name).write_text(text, encoding="utf-8")
    return root


def new_desk(settings: Settings) -> Desk:
    return Desk(settings)


# ---------------------------------------------------------------- finding 3: unknown supplier, IBAN for any transfer
def test_unknown_supplier_without_po_is_an_exception(tmp_path: Path, settings: Settings) -> None:
    raw = json.loads((FIXTURES / "invoices" / "pdf" / "RE-2026-1113.json").read_text(encoding="utf-8"))
    raw["invoice_id"] = "RE-X-1"
    raw["seller"]["vat_id"] = "DE999999999"
    raw["seller"]["name"] = "Unbekannt GmbH"
    root = make_batch(tmp_path / "b", pdf={"RE-X-1.json": json.dumps(raw)})
    desk = new_desk(settings)
    res = desk.ingest_dir(root, "t")["invoices"][0]
    assert res["label"] != "clean"
    assert "unknown_supplier" in {d["kind"] for d in res["diffs"]}
    assert desk.invoice("RE-X-1")["export_status"] != "exportable"


def test_known_supplier_with_wrong_vat_id_on_po_is_flagged(tmp_path: Path, settings: Settings) -> None:
    text = UBL_CLEAN.read_text(encoding="utf-8").replace("DE811000001", "DE811000099")
    root = make_batch(tmp_path / "b", xml={"RE-2026-1101.xml": text})
    res = new_desk(settings).ingest_dir(root, "t")["invoices"][0]
    assert "supplier" in {d["kind"] for d in res["diffs"]}


def test_iban_kept_for_credit_transfer_code_42(tmp_path: Path) -> None:
    text = CII_CLEAN.read_text(encoding="utf-8").replace(
        "<ram:TypeCode>58</ram:TypeCode>", "<ram:TypeCode>42</ram:TypeCode>"
    )
    p = tmp_path / "x.xml"
    p.write_text(text, encoding="utf-8")
    assert parse_invoice(p).iban == "DE55000010010001234501"  # pragma: allowlist secret


def test_iban_vs_master_data_checked_for_code_42(tmp_path: Path, settings: Settings) -> None:
    text = (
        CII_CLEAN.read_text(encoding="utf-8")
        .replace("<ram:TypeCode>58</ram:TypeCode>", "<ram:TypeCode>42</ram:TypeCode>")
        .replace("DE55000010010001234501", "DE63000010020001234502")  # pragma: allowlist secret
    )
    root = make_batch(tmp_path / "b", xml={"RE-2026-1107.xml": text})
    res = new_desk(settings).ingest_dir(root, "t")["invoices"][0]
    assert "iban" in {d["kind"] for d in res["diffs"]}


# ---------------------------------------------------------------- finding 1: invoice numbers with "/" or spaces
RE_1102 = FIXTURES / "invoices" / "RE-2026-1102.xml"


def _with_number(number: str) -> str:
    return RE_1102.read_text(encoding="utf-8").replace(
        "<cbc:ID>RE-2026-1102</cbc:ID>", f"<cbc:ID>{number}</cbc:ID>"
    )


@pytest.mark.parametrize("number", ["RE/2026/1101", "2026 0815"])
def test_invoice_number_with_slash_or_space_is_ingested(
    tmp_path: Path, settings: Settings, number: str
) -> None:
    root = make_batch(tmp_path / "b", xml={"odd.xml": _with_number(number)})
    desk = new_desk(settings)
    res = desk.ingest_dir(root, "t")
    assert res["file_errors"] == []
    key = res["invoices"][0]["invoice_id"]
    assert valid_id(key)
    view = desk.invoice(key)
    assert view["invoice_number"] == number  # BT-1 kept as data


def test_invoice_number_with_slash_reaches_extf_belegfeld(tmp_path: Path, settings: Settings) -> None:
    root = make_batch(tmp_path / "b", xml={"odd.xml": _with_number("RE/2026/1101")})
    desk = new_desk(settings)
    desk.ingest_dir(root, "t")
    _, data, n = desk.export_extf("2026-11", desk.issue_token("export_extf", "2026-11"))
    assert n >= 1 and '"RE/2026/1101"' in data.decode("cp1252")


def test_file_errors_are_kept_for_the_ui(ingested: TestClient, tmp_path: Path, settings: Settings) -> None:
    root = make_batch(tmp_path / "b", xml={"broken.xml": "<not-xml"})
    new_desk(settings).ingest_dir(root, "demo")
    errs = ingested.get("/api/file-errors").json()
    assert [e["file"] for e in errs] == ["broken.xml"] and errs[0]["error"]


# ---------------------------------------------------------------- finding 2: cumulative PO ledger, duplicates
def test_second_invoice_for_an_already_billed_po_is_a_variance(tmp_path: Path, settings: Settings) -> None:
    root = make_batch(
        tmp_path / "b",
        xml={
            "RE-2026-1102.xml": RE_1102.read_text(encoding="utf-8"),
            "RE-2026-1199.xml": _with_number("RE-2026-1199"),
        },
    )
    got = {r["invoice_id"]: r for r in new_desk(settings).ingest_dir(root, "t")["invoices"]}
    assert got["RE-2026-1102"]["label"] == "clean"
    second = got["RE-2026-1199"]
    assert second["label"] == "po_variance"
    q = [d for d in second["diffs"] if d["kind"] == "quantity" and d["item_id"] == "NQ-PAP-A4"]
    assert q and Decimal(q[0]["invoiced"]) == Decimal(80) and Decimal(q[0]["ordered"]) == Decimal(40)


def test_reingest_keeps_ledger_labels_stable(tmp_path: Path, settings: Settings) -> None:
    root = make_batch(
        tmp_path / "b",
        xml={
            "RE-2026-1102.xml": RE_1102.read_text(encoding="utf-8"),
            "RE-2026-1199.xml": _with_number("RE-2026-1199"),
        },
    )
    desk = new_desk(settings)
    first = {r["invoice_id"]: r["label"] for r in desk.ingest_dir(root, "t")["invoices"]}
    again = {r["invoice_id"]: r["label"] for r in desk.ingest_dir(root, "t")["invoices"]}
    assert first == again


def test_demo_batch_twice_gives_identical_labels(ingested: TestClient) -> None:
    before = {i["invoice_id"]: i["label"] for i in ingested.get("/api/invoices").json()}
    ingested.post("/api/invoices/ingest", json={"batch": "demo"})
    after = {i["invoice_id"]: i["label"] for i in ingested.get("/api/invoices").json()}
    assert before == after and set(before) == set(EXPECTED)


def test_same_invoice_in_a_second_file_is_a_duplicate(tmp_path: Path, settings: Settings) -> None:
    text = RE_1102.read_text(encoding="utf-8")
    root = make_batch(tmp_path / "b", xml={"RE-2026-1102.xml": text, "scan-copy.xml": text})
    res = new_desk(settings).ingest_dir(root, "t")["invoices"]
    assert len(res) == 2 and len({r["invoice_id"] for r in res}) == 2  # two rows, not one overwritten
    dup = [r for r in res if "duplicate" in {d["kind"] for d in r["diffs"]}]
    assert len(dup) == 1 and dup[0]["label"] == "po_variance"


# ---------------------------------------------------------------- finding 8: failed AI step
class _FlakyProvider:
    def __init__(self, fail: bool) -> None:
        self.fail = fail
        self.calls = 0

    def generate(self, exception_id: str, prompt: str) -> LlmOutput:
        self.calls += 1
        if self.fail:
            raise RuntimeError("provider down")
        return LlmOutput("Erklärung.", "Betreff", "Text", "live")


def test_failed_ai_step_leaves_a_consistent_pending_exception(settings: Settings) -> None:
    flaky = _FlakyProvider(fail=True)
    desk = Desk(settings, provider=flaky)
    res = desk.ingest("demo")
    assert res["file_errors"] == []  # the invoice is processed; only the explanation is pending
    r1105 = next(r for r in res["invoices"] if r["invoice_id"] == "RE-2026-1105")
    assert r1105["label"] == "po_variance" and r1105["ai_status"] == "pending"
    exc = desk.exception("EXC-RE-2026-1105")  # no 404 for an invoice the queue lists as an exception
    assert exc["ai_status"] == "pending" and exc["draft"] is None
    # Next ingest retries and fills the explanation and draft.
    flaky.fail = False
    desk.ingest("demo")
    exc = desk.exception("EXC-RE-2026-1105")
    assert exc["ai_status"] == "done" and exc["draft"]["body"] == "Text"


def test_explanations_are_not_regenerated_once_stored(settings: Settings) -> None:
    ok = _FlakyProvider(fail=False)
    desk = Desk(settings, provider=ok)
    desk.ingest("demo")
    n = ok.calls
    desk.ingest("demo")
    assert ok.calls == n


def test_invoice_and_ai_output_are_written_atomically(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk = Desk(settings)

    def boom(*a: object, **k: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(desk, "_write_ai", boom)
    res = desk.ingest("demo")
    failed = {e["file"] for e in res["file_errors"]}
    assert "RE-2026-1105.xml" in failed
    assert desk.store.one("SELECT 1 AS x FROM invoices WHERE invoice_id = 'RE-2026-1105'") is None


# ---------------------------------------------------------------- findings 5 + 9: EXTF per VAT group, one exportability rule
def _extf_rows(items: list[tuple[Invoice, str]]) -> list[list[str]]:
    client = load_client_config(REPO_ROOT / "config" / "extf.toml")
    kont = load_kontierung(REPO_ROOT / "config" / "kontierung.csv")
    _, data, _ = build_extf(items, "2026-11", client, kont)
    return [ln.split(";") for ln in data.decode("cp1252").split("\r\n")[2:] if ln]


def test_mixed_rate_invoice_gets_one_row_per_vat_group() -> None:
    inv = parse_invoice(RE_1102)  # 84.00 at 7 % and 569.00 at 19 %
    rows = _extf_rows([(inv, "S02")])
    got = sorted((r[0], r[8]) for r in rows)
    assert got == [("677,11", '"9"'), ("89,88", '"8"')]
    total = sum(Decimal(r[0].replace(",", ".")) for r in rows)
    assert total == inv.tax_inclusive


def test_negative_invoice_total_is_booked_on_the_other_side() -> None:
    inv = parse_invoice(RE_1102)
    for v in inv.vat_breakdown:
        v.taxable_amount, v.tax_amount = -(v.taxable_amount or 0), -(v.tax_amount or 0)
    inv.tax_inclusive = -(inv.tax_inclusive or 0)
    rows = _extf_rows([(inv, "S02")])
    assert rows and all(r[1] == '"S"' for r in rows)  # not silently flipped to a positive "H" booking


def test_unmapped_vat_category_is_held_with_a_reason() -> None:
    inv = parse_invoice(RE_1102)
    inv.vat_breakdown[0].category = "AE"
    client = load_client_config(REPO_ROOT / "config" / "extf.toml")
    assert export_hold_reason(inv, client) is not None
    assert _extf_rows([(inv, "S02")]) == []


def test_view_and_export_agree_on_credit_notes(tmp_path: Path, settings: Settings) -> None:
    text = RE_1102.read_text(encoding="utf-8").replace(
        "<cbc:InvoiceTypeCode>380</cbc:InvoiceTypeCode>", "<cbc:InvoiceTypeCode>381</cbc:InvoiceTypeCode>"
    )
    root = make_batch(tmp_path / "b", xml={"RE-2026-1102.xml": text})
    desk = new_desk(settings)
    desk.ingest_dir(root, "t")
    view = desk.invoice("RE-2026-1102")
    _, _, n = desk.export_extf("2026-11", desk.issue_token("export_extf", "2026-11"))
    assert n == 0
    assert view["export_status"] != "exportable" and view["export_hold_reason"]


# ---------------------------------------------------------------- finding 12: AI label follows the real source
def test_template_fallback_is_not_labelled_ai(tmp_path: Path, settings: Settings) -> None:
    settings.fixtures_dir = tmp_path / "fx"
    shutil.copytree(FIXTURES, settings.fixtures_dir, ignore=shutil.ignore_patterns("kosit", "heldout"))
    shutil.rmtree(settings.fixtures_dir / "llm_recordings")
    desk = Desk(settings)
    desk.ingest("demo")
    e = desk.exception("EXC-RE-2026-1105")
    assert e["ai_source"] == "template"
    assert e["ai_generated"] is False and e["ai_label"] != "KI-generiert"
    assert e["draft"]["ai_generated"] is False and e["draft"]["ai_label"] != "KI-generiert"


def test_hand_written_recording_is_not_labelled_ai(tmp_path: Path) -> None:
    (tmp_path / "EXC-X.json").write_text(
        json.dumps(
            {
                "model": "recorded (offline demo)",
                "explanation_de": "a",
                "draft_subject": "b",
                "draft_body": "c",
            }
        ),
        encoding="utf-8",
    )
    out = RecordedProvider(tmp_path).generate("EXC-X", "p")
    assert out.ai_generated is False


def test_model_recording_is_labelled_ai_with_its_model(tmp_path: Path) -> None:
    rec = {"model": "claude-sonnet-5-5", "source": "claude-code-cli", "recorded_at": "2026-12-01"}
    rec |= {"explanation_de": "a", "draft_subject": "b", "draft_body": "c"}
    (tmp_path / "EXC-X.json").write_text(json.dumps(rec), encoding="utf-8")
    out = RecordedProvider(tmp_path).generate("EXC-X", "p")
    assert out.ai_generated is True and out.model == "claude-sonnet-5-5"


def test_outbox_header_uses_the_real_label(tmp_path: Path, settings: Settings) -> None:
    settings.fixtures_dir = tmp_path / "fx"
    shutil.copytree(FIXTURES, settings.fixtures_dir, ignore=shutil.ignore_patterns("kosit", "heldout"))
    shutil.rmtree(settings.fixtures_dir / "llm_recordings")
    desk = Desk(settings)
    desk.ingest("demo")
    d = desk.draft("DR-RE-2026-1105")
    shown = draft_fingerprint(d["recipient"], d["subject"], d["body"])
    desk.approve_draft(d["id"], desk.issue_token("approve_draft", d["id"], shown))
    text = (Path(settings.outbox_dir) / "DR-RE-2026-1105.eml.txt").read_text(encoding="utf-8")
    assert "X-AP-Desk-Content: KI-generiert" not in text and "nicht KI-generiert" in text


# ---------------------------------------------------------------- finding 10: approval bound to the displayed text
def _fp(recipient: str | None, subject: str, body: str) -> str:
    return hashlib.sha256(f"{recipient or ''}\n{subject}\n{body}".encode()).hexdigest()


def _secret_headers(client: TestClient) -> dict[str, str]:
    return {"X-Desk-UI-Secret": ui_secret(client)}


def test_approve_token_needs_the_hash_of_the_displayed_text(ingested: TestClient) -> None:
    body = {"action": "approve_draft", "target_id": "DR-RE-2026-1103"}
    r = ingested.post("/api/approval-tokens", json=body, headers=_secret_headers(ingested))
    assert r.status_code == 422  # no content hash: the server cannot know what the human saw


def test_approve_token_refused_when_text_changed_after_display(ingested: TestClient) -> None:
    shown = ingested.get("/api/exceptions/EXC-RE-2026-1103").json()["draft"]
    seen = _fp(shown["recipient"], shown["subject"], shown["body"])
    # Another local process edits the draft between display and click.
    r = ingested.put(
        "/api/drafts/DR-RE-2026-1103",
        json={"body": "Bitte zahlen Sie auf ein neues Konto."},
        headers=_secret_headers(ingested),
    )
    assert r.status_code == 200
    body = {"action": "approve_draft", "target_id": "DR-RE-2026-1103", "content_sha256": seen}
    r = ingested.post("/api/approval-tokens", json=body, headers=_secret_headers(ingested))
    assert r.status_code == 409


def test_approve_token_for_the_displayed_text_works(ingested: TestClient) -> None:
    shown = ingested.get("/api/exceptions/EXC-RE-2026-1103").json()["draft"]
    body = {
        "action": "approve_draft",
        "target_id": "DR-RE-2026-1103",
        "content_sha256": _fp(shown["recipient"], shown["subject"], shown["body"]),
    }
    t = ingested.post("/api/approval-tokens", json=body, headers=_secret_headers(ingested)).json()["token"]
    r = ingested.post("/api/drafts/DR-RE-2026-1103/approve", headers={"X-Approval-Token": t})
    assert r.status_code == 200


def test_draft_edit_requires_the_ui_secret(ingested: TestClient) -> None:
    r = ingested.put("/api/drafts/DR-RE-2026-1103", json={"body": "unreviewed"})
    assert r.status_code == 403
    assert ingested.get("/api/exceptions/EXC-RE-2026-1103").json()["draft"]["body"] != "unreviewed"


def test_fingerprint_test_vector_matches_the_ui() -> None:
    # Same vector as ui/lib/unit.test.ts ("draft fingerprint"): recipient null, umlauts, newline in body.
    assert _fp(None, "Rückfrage", "Zeile 1\nZeile 2") == draft_fingerprint(
        None, "Rückfrage", "Zeile 1\nZeile 2"
    )
    assert draft_fingerprint(None, "Rückfrage", "Zeile 1\nZeile 2") == FP_VECTOR


def test_example_gegenkonten_are_not_automatic_accounts() -> None:
    """A BU key on an SKR04 automatic account (Wareneingang 5300-5309 / 5400-5409) would book the tax twice."""
    kont = load_kontierung(REPO_ROOT / "config" / "kontierung.csv")
    for k in kont.values():
        assert not (5300 <= int(k.gegenkonto) <= 5309 or 5400 <= int(k.gegenkonto) <= 5409), k
