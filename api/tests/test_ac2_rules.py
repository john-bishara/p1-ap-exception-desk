"""AC2: >=12 EN 16931 rules with IDs; required rules present; both syntaxes parse; one test per rule."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from apdesk.models import AllowanceCharge, Invoice
from apdesk.parsing import parse_invoice
from apdesk.validation.rules import RULES, iban_is_valid, validate
from tests.conftest import CII_CLEAN, UBL_CLEAN

REQUIRED = {"BR-CO-10", "BR-CO-13", "BR-CO-14", "BR-CO-15", "BR-S-05", "BR-S-02", "BR-DE-19", "AP-DUE-01",
            "BR-DE-15"}


def ids(inv: Invoice) -> set[str]:
    return {f.rule_id for f in validate(inv)}


@pytest.fixture(params=[UBL_CLEAN, CII_CLEAN], ids=["ubl", "cii"])
def clean(request: pytest.FixtureRequest) -> Invoice:
    return parse_invoice(request.param)


def test_at_least_12_rules_with_unique_ids() -> None:
    rule_ids = [r.rule_id for r in RULES]
    assert len(rule_ids) >= 12
    assert len(set(rule_ids)) == len(rule_ids)
    assert REQUIRED <= set(rule_ids)


def test_both_syntaxes_parse_to_same_shape() -> None:
    u, c = parse_invoice(UBL_CLEAN), parse_invoice(CII_CLEAN)
    assert u.syntax == "ubl" and c.syntax == "cii"
    for inv in (u, c):
        assert inv.invoice_id and inv.issue_date and inv.lines and inv.iban and inv.seller.vat_id
        assert inv.po_reference and inv.buyer_reference and inv.tax_inclusive is not None


def test_clean_invoice_has_no_failures(clean: Invoice) -> None:
    assert validate(clean) == []


def test_br_co_10_line_sum(clean: Invoice) -> None:
    clean.line_total = (clean.line_total or Decimal(0)) + Decimal("1.00")
    assert "BR-CO-10" in ids(clean)


def test_br_co_13_tax_exclusive(clean: Invoice) -> None:
    clean.tax_exclusive = (clean.tax_exclusive or Decimal(0)) + Decimal("3.00")
    assert "BR-CO-13" in ids(clean)


def test_br_co_13_respects_allowances(clean: Invoice) -> None:
    clean.allowances_charges.append(AllowanceCharge(is_charge=False, amount=Decimal("10.00"), vat_category="S",
                                                    vat_rate=Decimal("19")))
    clean.allowance_total = Decimal("10.00")
    assert "BR-CO-13" in ids(clean)  # BT-109 no longer equals BT-106 - allowances


def test_br_co_14_vat_total(clean: Invoice) -> None:
    clean.tax_total = (clean.tax_total or Decimal(0)) + Decimal("0.50")
    assert "BR-CO-14" in ids(clean)


def test_br_co_15_grand_total(clean: Invoice) -> None:
    clean.tax_inclusive = (clean.tax_inclusive or Decimal(0)) + Decimal("5.00")
    assert "BR-CO-15" in ids(clean)


def test_br_s_08_taxable_amount(clean: Invoice) -> None:
    clean.vat_breakdown[0].taxable_amount = (clean.vat_breakdown[0].taxable_amount or Decimal(0)) + Decimal("25")
    assert "BR-S-08" in ids(clean)


def test_br_s_09_category_tax(clean: Invoice) -> None:
    clean.vat_breakdown[0].tax_amount = (clean.vat_breakdown[0].tax_amount or Decimal(0)) + Decimal("7")
    assert "BR-S-09" in ids(clean)


def test_br_s_05_standard_rate_positive(clean: Invoice) -> None:
    clean.lines[0].vat_rate = Decimal("0")
    assert "BR-S-05" in ids(clean)


def test_br_z_05_zero_rated_rate_is_zero(clean: Invoice) -> None:
    clean.lines[0].vat_category = "Z"
    clean.lines[0].vat_rate = Decimal("19")
    assert "BR-Z-05" in ids(clean)


def test_br_e_05_exempt_rate_is_zero(clean: Invoice) -> None:
    clean.lines[0].vat_category = "E"
    clean.lines[0].vat_rate = Decimal("7")
    assert "BR-E-05" in ids(clean)


def test_br_s_02_seller_vat_id(clean: Invoice) -> None:
    clean.seller.vat_id = None
    clean.seller.tax_registration_id = None
    assert "BR-S-02" in ids(clean)


def test_br_de_19_iban_checksum(clean: Invoice) -> None:
    assert clean.iban
    clean.iban = clean.iban[:-2] + clean.iban[-1] + clean.iban[-2]
    assert "BR-DE-19" in ids(clean)


def test_ap_due_01_due_after_issue(clean: Invoice) -> None:
    clean.due_date = date(2026, 10, 1)
    assert "AP-DUE-01" in ids(clean)


def test_br_de_15_buyer_reference(clean: Invoice) -> None:
    clean.buyer_reference = None
    assert "BR-DE-15" in ids(clean)


@pytest.mark.parametrize(("field", "rule"), [("invoice_id", "BR-02"), ("issue_date", "BR-03"),
                                              ("currency", "BR-05")])
def test_mandatory_header_fields(clean: Invoice, field: str, rule: str) -> None:
    setattr(clean, field, None)
    assert rule in ids(clean)


def test_br_06_seller_name(clean: Invoice) -> None:
    clean.seller.name = None
    assert "BR-06" in ids(clean)


def test_br_16_at_least_one_line(clean: Invoice) -> None:
    clean.lines = []
    assert "BR-16" in ids(clean)


def test_iban_helper() -> None:
    assert iban_is_valid("DE89 3704 0044 0532 0130 00")  # well-known documentation example
    assert not iban_is_valid("DE89370400440532013001")  # pragma: allowlist secret
    assert not iban_is_valid("not-an-iban")


def test_failure_reports_rule_id_and_message(clean: Invoice) -> None:
    clean.tax_inclusive = Decimal("1")
    f = [x for x in validate(clean) if x.rule_id == "BR-CO-15"][0]
    assert f.message
