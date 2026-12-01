"""Regression tests for the second independent review (one section per finding)."""

from __future__ import annotations

from apdesk.models import Invoice
from apdesk.parsing import parse_invoice
from apdesk.validation.rules import validate
from tests.conftest import CII_CLEAN, UBL_CLEAN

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
