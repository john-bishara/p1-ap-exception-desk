"""EN 16931 / XRechnung business rules implemented in Python.

Rule IDs were checked against the official schematron (see ARCHITECTURE.md, Decisions D4).
`AP-` IDs are local checks with no official equivalent.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from apdesk.models import Invoice, RuleFailure

CENT = Decimal("0.01")
ONE = Decimal("1.00")  # schematron tolerance for BR-S-08 / BR-S-09
ZERO = Decimal(0)


@dataclass(frozen=True)
class Rule:
    rule_id: str
    description: str
    check: Callable[[Invoice], list[RuleFailure]]


def _fail(rule_id: str, message: str, field: str | None = None) -> list[RuleFailure]:
    return [RuleFailure(rule_id=rule_id, message=message, field=field)]


def _z(x: Decimal | None) -> Decimal:
    return x if x is not None else ZERO


def _neq(a: Decimal, b: Decimal, tol: Decimal = CENT) -> bool:
    return abs(a - b) >= tol if tol == ONE else abs(a - b) > tol / 2


def _fmt(x: Decimal) -> str:
    return f"{x.quantize(CENT, rounding=ROUND_HALF_UP)}"


def _present(rule_id: str, field: str, label: str) -> Callable[[Invoice], list[RuleFailure]]:
    def check(inv: Invoice) -> list[RuleFailure]:
        value = inv
        for part in field.split("."):
            value = getattr(value, part)
        return [] if value not in (None, "") else _fail(rule_id, f"{label} fehlt.", field)

    return check


def br_01(inv: Invoice) -> list[RuleFailure]:
    if inv.syntax == "pdf":  # no specification identifier on a PDF; not applicable
        return []
    return [] if inv.customization_id else _fail("BR-01", "Spezifikationskennung (BT-24) fehlt.", "BT-24")


def br_16(inv: Invoice) -> list[RuleFailure]:
    return [] if inv.lines else _fail("BR-16", "Die Rechnung hat keine Rechnungsposition.", "BG-25")


def br_co_10(inv: Invoice) -> list[RuleFailure]:
    s = sum((_z(ln.net_amount) for ln in inv.lines), ZERO)
    if inv.line_total is None or _neq(inv.line_total, s):
        return _fail(
            "BR-CO-10",
            f"Summe der Positionen netto (BT-106) {_fmt(_z(inv.line_total))} entspricht nicht "
            f"der Summe der Positionsbeträge {_fmt(s)}.",
            "BT-106",
        )
    return []


def br_co_13(inv: Invoice) -> list[RuleFailure]:
    expected = _z(inv.line_total) - _z(inv.allowance_total) + _z(inv.charge_total)
    if inv.tax_exclusive is None or _neq(inv.tax_exclusive, expected):
        return _fail(
            "BR-CO-13",
            f"Nettobetrag (BT-109) {_fmt(_z(inv.tax_exclusive))} ≠ Positionssumme − Abschläge "
            f"+ Zuschläge = {_fmt(expected)}.",
            "BT-109",
        )
    return []


def br_co_14(inv: Invoice) -> list[RuleFailure]:
    s = sum((_z(v.tax_amount) for v in inv.vat_breakdown), ZERO)
    if _neq(_z(inv.tax_total), s):
        return _fail(
            "BR-CO-14",
            f"Umsatzsteuer gesamt (BT-110) {_fmt(_z(inv.tax_total))} ≠ Summe der "
            f"Steueraufschlüsselung {_fmt(s)}.",
            "BT-110",
        )
    return []


def br_co_15(inv: Invoice) -> list[RuleFailure]:
    expected = _z(inv.tax_exclusive) + _z(inv.tax_total)
    if inv.tax_inclusive is None or _neq(inv.tax_inclusive, expected):
        return _fail(
            "BR-CO-15",
            f"Bruttobetrag (BT-112) {_fmt(_z(inv.tax_inclusive))} ≠ Netto + USt = {_fmt(expected)}.",
            "BT-112",
        )
    return []


def br_co_16(inv: Invoice) -> list[RuleFailure]:
    """Amount due (BT-115) = total with VAT (BT-112) - paid amount (BT-113) + rounding (BT-114)."""
    if inv.payable is None:
        return []
    expected = _z(inv.tax_inclusive) - _z(inv.prepaid) + _z(inv.rounding)
    if _neq(inv.payable, expected):
        return _fail(
            "BR-CO-16",
            f"Zahlbetrag (BT-115) {_fmt(inv.payable)} ≠ Brutto − Vorauszahlung + Rundung = {_fmt(expected)}.",
            "BT-115",
        )
    return []


def _standard_groups(inv: Invoice) -> dict[Decimal, Decimal]:
    groups: dict[Decimal, Decimal] = {}
    for ln in inv.lines:
        if ln.vat_category == "S" and ln.vat_rate is not None:
            groups[ln.vat_rate] = groups.get(ln.vat_rate, ZERO) + _z(ln.net_amount)
    for ac in inv.allowances_charges:
        if ac.vat_category == "S" and ac.vat_rate is not None:
            groups[ac.vat_rate] = groups.get(ac.vat_rate, ZERO) + (ac.amount if ac.is_charge else -ac.amount)
    return groups


def br_s_08(inv: Invoice) -> list[RuleFailure]:
    out: list[RuleFailure] = []
    groups = _standard_groups(inv)
    for v in inv.vat_breakdown:
        if v.category == "S" and v.rate is not None:
            exp = groups.get(v.rate, ZERO)
            if _neq(_z(v.taxable_amount), exp, ONE):
                out += _fail(
                    "BR-S-08",
                    f"Bemessungsgrundlage {v.rate} % ({_fmt(_z(v.taxable_amount))}) ≠ Summe "
                    f"der Positionen dieses Satzes ({_fmt(exp)}).",
                    "BT-116",
                )
    return out


def br_s_09(inv: Invoice) -> list[RuleFailure]:
    out: list[RuleFailure] = []
    for v in inv.vat_breakdown:
        if v.category == "S" and v.rate is not None:
            exp = (_z(v.taxable_amount) * v.rate / 100).quantize(CENT, rounding=ROUND_HALF_UP)
            if _neq(_z(v.tax_amount), exp, ONE):
                out += _fail(
                    "BR-S-09",
                    f"Steuerbetrag {v.rate} % ({_fmt(_z(v.tax_amount))}) ≠ Bemessungsgrundlage "
                    f"× Satz ({_fmt(exp)}).",
                    "BT-117",
                )
    return out


def _rate_rule(rule_id: str, category: str, positive: bool) -> Callable[[Invoice], list[RuleFailure]]:
    def check(inv: Invoice) -> list[RuleFailure]:
        for ln in inv.lines:
            if ln.vat_category != category:
                continue
            rate = ln.vat_rate
            ok = (rate is not None and rate > 0) if positive else (rate is None or rate == 0)
            if not ok:
                need = "größer 0" if positive else "0"
                return _fail(
                    rule_id,
                    f"Position {ln.line_id}: Steuerkategorie {category} verlangt einen Satz "
                    f"{need} (angegeben: {rate}).",
                    "BT-152",
                )
        return []

    return check


def br_s_02(inv: Invoice) -> list[RuleFailure]:
    if any(ln.vat_category == "S" for ln in inv.lines):
        if not (inv.seller.vat_id or inv.seller.tax_registration_id or inv.tax_representative_vat_id):
            return _fail(
                "BR-S-02",
                "Umsatzsteuerpflichtige Positionen, aber keine USt-IdNr./Steuernummer des "
                "Verkäufers (BT-31/BT-32).",
                "BT-31",
            )
    return []


IBAN_RE = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$")


def iban_is_valid(iban: str) -> bool:
    s = iban.replace(" ", "").upper()
    if not IBAN_RE.match(s):
        return False
    num = "".join(str(int(ch, 36)) for ch in s[4:] + s[:4])
    return int(num) % 97 == 1


# UNTDID 4461 codes under which the payee account (BT-84) receives a transfer.
CREDIT_TRANSFER_CODES = frozenset({"30", "42", "58"})
IBAN_SHAPE_RE = re.compile(r"^[A-Z]{2}\d{2}")


def is_xrechnung(inv: Invoice) -> bool:
    """BR-DE-* rules belong to the German CIUS only: BT-24 must name XRechnung."""
    return "xrechnung" in (inv.customization_id or "").lower()


def _xrechnung_only(check: Callable[[Invoice], list[RuleFailure]]) -> Callable[[Invoice], list[RuleFailure]]:
    def wrapped(inv: Invoice) -> list[RuleFailure]:
        return check(inv) if is_xrechnung(inv) else []

    return wrapped


def br_de_19(inv: Invoice) -> list[RuleFailure]:
    if "58" in inv.payment_means_codes and inv.iban and not iban_is_valid(inv.iban):
        return _fail(
            "BR-DE-19", "Die IBAN des Zahlungsempfängers (BT-84) ist ungültig (Prüfziffer).", "BT-84"
        )
    return []


def ap_iban_01(inv: Invoice) -> list[RuleFailure]:
    """Local: IBAN checksum for every credit transfer that BR-DE-19 does not already cover."""
    if not inv.iban or not CREDIT_TRANSFER_CODES.intersection(inv.payment_means_codes):
        return []
    if is_xrechnung(inv) and "58" in inv.payment_means_codes:
        return []  # BR-DE-19 reports it
    acct = inv.iban.replace(" ", "").upper()
    if IBAN_SHAPE_RE.match(acct) and not iban_is_valid(acct):
        return _fail(
            "AP-IBAN-01",
            "Die IBAN des Zahlungsempfängers (BT-84) ist ungültig (Prüfziffer). Lokale Prüfung.",
            "BT-84",
        )
    return []


def ap_due_01(inv: Invoice) -> list[RuleFailure]:
    if inv.due_date and inv.issue_date and inv.due_date < inv.issue_date:
        return _fail(
            "AP-DUE-01",
            f"Fälligkeitsdatum {inv.due_date} liegt vor dem Rechnungsdatum {inv.issue_date}.",
            "BT-9",
        )
    return []


RULES: list[Rule] = [
    Rule("BR-01", "Specification identifier (BT-24) present", br_01),
    Rule("BR-02", "Invoice number (BT-1) present", _present("BR-02", "invoice_id", "Rechnungsnummer (BT-1)")),
    Rule("BR-03", "Issue date (BT-2) present", _present("BR-03", "issue_date", "Rechnungsdatum (BT-2)")),
    Rule("BR-05", "Currency code (BT-5) present", _present("BR-05", "currency", "Währungscode (BT-5)")),
    Rule(
        "BR-06",
        "Seller name (BT-27) present",
        _present("BR-06", "seller.name", "Name des Verkäufers (BT-27)"),
    ),
    Rule("BR-07", "Buyer name (BT-44) present", _present("BR-07", "buyer.name", "Name des Käufers (BT-44)")),
    Rule("BR-16", "At least one invoice line", br_16),
    Rule("BR-CO-10", "Sum of line net amounts = BT-106", br_co_10),
    Rule("BR-CO-13", "BT-109 = BT-106 - allowances + charges", br_co_13),
    Rule("BR-CO-14", "BT-110 = sum of VAT category tax amounts", br_co_14),
    Rule("BR-CO-15", "BT-112 = BT-109 + BT-110", br_co_15),
    Rule("BR-CO-16", "BT-115 = BT-112 - BT-113 + BT-114", br_co_16),
    Rule("BR-S-08", "Standard-rated taxable amount per rate matches lines/allowances/charges", br_s_08),
    Rule("BR-S-09", "Standard-rated category tax = taxable amount x rate", br_s_09),
    Rule("BR-S-05", "Standard-rated line VAT rate > 0", _rate_rule("BR-S-05", "S", positive=True)),
    Rule("BR-Z-05", "Zero-rated line VAT rate = 0", _rate_rule("BR-Z-05", "Z", positive=False)),
    Rule("BR-E-05", "Exempt line VAT rate = 0", _rate_rule("BR-E-05", "E", positive=False)),
    Rule("BR-S-02", "Seller VAT identifier when standard-rated", br_s_02),
    Rule(
        "BR-DE-15",
        "Buyer reference (BT-10) present",
        _xrechnung_only(_present("BR-DE-15", "buyer_reference", "Käuferreferenz / Leitweg-ID (BT-10)")),
    ),
    Rule(
        "BR-DE-19",
        "IBAN (BT-84) checksum valid for payment means 58 (XRechnung warning, enforced here)",
        _xrechnung_only(br_de_19),
    ),
    Rule(
        "AP-IBAN-01",
        "IBAN (BT-84) checksum for any credit transfer not covered by BR-DE-19 [local rule]",
        ap_iban_01,
    ),
    Rule("AP-DUE-01", "Due date (BT-9) not before issue date (BT-2) [local rule]", ap_due_01),
]


def validate(inv: Invoice) -> list[RuleFailure]:
    out: list[RuleFailure] = []
    for rule in RULES:
        out.extend(rule.check(inv))
    return out
