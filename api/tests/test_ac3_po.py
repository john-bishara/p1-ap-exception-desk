"""AC3: price/quantity deviations beyond tolerance -> line-level diff; within tolerance -> clean."""

from __future__ import annotations

from decimal import Decimal

from apdesk.classify import classify
from apdesk.matching.po_match import load_pos, match
from apdesk.parsing import parse_invoice
from tests.conftest import DEMO_INVOICES, FIXTURES

POS = FIXTURES / "purchase_orders.csv"


def diffs(iid: str, price: str = "2", qty: str = "0"):  # type: ignore[no-untyped-def]
    return match(parse_invoice(DEMO_INVOICES / f"{iid}.xml"), load_pos(POS), Decimal(price), Decimal(qty))


def test_price_variance_line_diff() -> None:
    d = diffs("RE-2026-1105")
    assert len(d) == 1
    x = d[0]
    assert (x.line_id, x.kind, x.po_number) == ("2", "price", "PO-4505")
    assert x.ordered == Decimal("13.00") and x.invoiced == Decimal("13.65")
    assert x.deviation_pct == Decimal("5.00")
    assert "2" in x.tolerance


def test_quantity_variance_line_diff() -> None:
    d = diffs("RE-2026-1111")
    assert [(x.line_id, x.kind, x.ordered, x.invoiced) for x in d] == [("1", "quantity", Decimal("50"),
                                                                       Decimal("60"))]


def test_price_and_quantity_on_different_lines() -> None:
    kinds = {(x.line_id, x.kind) for x in diffs("RE-2026-1112")}
    assert kinds == {("1", "price"), ("2", "quantity")}


def test_within_tolerance_is_clean() -> None:
    assert diffs("RE-2026-1102") == []  # +0.84 % on line 1
    assert classify([], diffs("RE-2026-1102")) == "clean"


def test_tolerance_is_configurable() -> None:
    assert diffs("RE-2026-1105", price="6") == []
    assert len(diffs("RE-2026-1102", price="0.5")) == 1
    assert diffs("RE-2026-1111", qty="10") == []


def test_no_po_reference_skips_matching() -> None:
    inv = parse_invoice(DEMO_INVOICES / "pdf" / "RE-2026-1113.json")
    assert inv.po_reference is None
    assert match(inv, load_pos(POS), Decimal("2"), Decimal("0")) == []


def test_unknown_po_is_flagged() -> None:
    inv = parse_invoice(DEMO_INVOICES / "RE-2026-1101.xml")
    inv.po_reference = "PO-DOES-NOT-EXIST"
    d = match(inv, load_pos(POS), Decimal("2"), Decimal("0"))
    assert d and all(x.kind == "unmatched_line" for x in d)
