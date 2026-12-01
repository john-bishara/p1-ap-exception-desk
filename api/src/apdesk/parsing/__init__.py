"""Parse UBL / CII XML and recorded PDF extractions into the canonical Invoice.

XML is parsed with a hardened lxml parser: no DTD loading, no entity resolution, no network access,
and any document carrying a DOCTYPE is rejected.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from lxml import etree

from apdesk.models import AllowanceCharge, Invoice, InvoiceLine, Party, VatBreakdown

UBL_NS = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
CII_NS = "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
MAX_BYTES = 5 * 1024 * 1024
# UNTDID 4461 direct-debit codes: the account then belongs to the buyer, not the payee.
DIRECT_DEBIT_CODES = frozenset({"49", "59"})


class InvoiceParseError(ValueError):
    pass


def _parser() -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, remove_comments=True
    )


def parse_invoice(path: Path) -> Invoice:
    if path.suffix.lower() == ".json":
        return _from_extraction_json(path)
    data = path.read_bytes()
    if len(data) > MAX_BYTES:
        raise InvoiceParseError(f"{path.name}: file too large")
    try:
        tree = etree.fromstring(data, _parser())
    except etree.XMLSyntaxError as exc:
        raise InvoiceParseError(f"{path.name}: invalid XML: {exc}") from exc
    if getattr(tree.getroottree().docinfo, "doctype", ""):
        raise InvoiceParseError(f"{path.name}: DOCTYPE not allowed")
    ns = etree.QName(tree).namespace
    if ns == UBL_NS:
        inv = _ubl(tree)
    elif ns == CII_NS:
        inv = _cii(tree)
    else:
        raise InvoiceParseError(f"{path.name}: unsupported root {tree.tag}")
    inv.source_file = path.name
    return inv


# ---------------------------------------------------------------- helpers
def _t(el: etree._Element | None, path: str) -> str | None:
    if el is None:
        return None
    found = el.find(path)
    if found is None or found.text is None:
        return None
    return found.text.strip() or None


def _d(text: str | None) -> Decimal | None:
    if text is None:
        return None
    try:
        return Decimal(text.strip())
    except InvalidOperation:
        return None


def _date(text: str | None) -> date | None:
    if not text:
        return None
    s = text.strip().replace("-", "")
    try:
        return date(int(s[0:4]), int(s[4:6]), int(s[6:8]))
    except (ValueError, IndexError):
        return None


def _line_ac(entries: list[tuple[bool, Decimal | None]]) -> dict[str, Decimal]:
    """Sum line allowances (BG-27) and charges (BG-28)."""
    allow = sum((amt or Decimal(0) for charge, amt in entries if not charge), Decimal(0))
    charge = sum((amt or Decimal(0) for is_c, amt in entries if is_c), Decimal(0))
    return {"allowance_total": allow, "charge_total": charge}


# ---------------------------------------------------------------- UBL
def _ubl_party(p: etree._Element | None) -> Party:
    if p is None:
        return Party()
    vat_id = tax_reg = None
    for pts in p.findall("{*}PartyTaxScheme"):
        cid = _t(pts, "{*}CompanyID")
        if _t(pts, "{*}TaxScheme/{*}ID") == "VAT":
            vat_id = cid
        else:
            tax_reg = cid
    addr = p.find("{*}PostalAddress")
    return Party(
        name=_t(p, "{*}PartyLegalEntity/{*}RegistrationName") or _t(p, "{*}PartyName/{*}Name"),
        vat_id=vat_id,
        tax_registration_id=tax_reg,
        street=_t(addr, "{*}StreetName"),
        city=_t(addr, "{*}CityName"),
        postcode=_t(addr, "{*}PostalZone"),
        country=_t(addr, "{*}Country/{*}IdentificationCode"),
        contact_name=_t(p, "{*}Contact/{*}Name"),
        contact_email=_t(p, "{*}Contact/{*}ElectronicMail"),
        contact_phone=_t(p, "{*}Contact/{*}Telephone"),
    )


def _ubl(r: etree._Element) -> Invoice:
    currency = _t(r, "{*}DocumentCurrencyCode")
    seller = _ubl_party(r.find("{*}AccountingSupplierParty/{*}Party"))
    buyer = _ubl_party(r.find("{*}AccountingCustomerParty/{*}Party"))
    codes: list[str] = []
    iban = None
    for pm in r.findall("{*}PaymentMeans"):
        code = _t(pm, "{*}PaymentMeansCode")
        if code:
            codes.append(code)
        acct = _t(pm, "{*}PayeeFinancialAccount/{*}ID")
        if acct and iban is None and code not in DIRECT_DEBIT_CODES:  # payee account (BT-84), any transfer
            iban = acct
    acs = [
        AllowanceCharge(
            is_charge=_t(ac, "{*}ChargeIndicator") == "true",
            amount=_d(_t(ac, "{*}Amount")) or Decimal(0),
            vat_category=_t(ac, "{*}TaxCategory/{*}ID"),
            vat_rate=_d(_t(ac, "{*}TaxCategory/{*}Percent")),
        )
        for ac in r.findall("{*}AllowanceCharge")
    ]
    tax_total = None
    breakdown: list[VatBreakdown] = []
    for tt in r.findall("{*}TaxTotal"):
        amt = tt.find("{*}TaxAmount")
        if amt is not None and (amt.get("currencyID") in (None, currency)) and tax_total is None:
            tax_total = _d(amt.text)
            breakdown = [
                VatBreakdown(
                    category=_t(st, "{*}TaxCategory/{*}ID"),
                    rate=_d(_t(st, "{*}TaxCategory/{*}Percent")),
                    taxable_amount=_d(_t(st, "{*}TaxableAmount")),
                    tax_amount=_d(_t(st, "{*}TaxAmount")),
                )
                for st in tt.findall("{*}TaxSubtotal")
            ]
    lines = []
    for ln in r.findall("{*}InvoiceLine"):
        price = _d(_t(ln, "{*}Price/{*}PriceAmount"))
        base_q = _d(_t(ln, "{*}Price/{*}BaseQuantity"))
        if price is not None and base_q:
            price = price / base_q
        qty_el = ln.find("{*}InvoicedQuantity")
        lines.append(
            InvoiceLine(
                line_id=_t(ln, "{*}ID"),
                item_id=_t(ln, "{*}Item/{*}SellersItemIdentification/{*}ID"),
                description=_t(ln, "{*}Item/{*}Name"),
                quantity=_d(qty_el.text if qty_el is not None else None),
                unit=qty_el.get("unitCode") if qty_el is not None else None,
                unit_price=price,
                net_amount=_d(_t(ln, "{*}LineExtensionAmount")),
                vat_category=_t(ln, "{*}Item/{*}ClassifiedTaxCategory/{*}ID"),
                vat_rate=_d(_t(ln, "{*}Item/{*}ClassifiedTaxCategory/{*}Percent")),
                # direct children only: Price/AllowanceCharge is a price discount already in BT-146
                **_line_ac(
                    [
                        (_t(ac, "{*}ChargeIndicator") == "true", _d(_t(ac, "{*}Amount")))
                        for ac in ln.findall("{*}AllowanceCharge")
                    ]
                ),
            )
        )
    lmt = r.find("{*}LegalMonetaryTotal")
    return Invoice(
        invoice_id=_t(r, "{*}ID"),
        syntax="ubl",
        customization_id=_t(r, "{*}CustomizationID"),
        type_code=_t(r, "{*}InvoiceTypeCode"),
        issue_date=_date(_t(r, "{*}IssueDate")),
        due_date=_date(_t(r, "{*}DueDate")),
        currency=currency,
        buyer_reference=_t(r, "{*}BuyerReference"),
        po_reference=_t(r, "{*}OrderReference/{*}ID"),
        note="\n".join(n.text.strip() for n in r.findall("{*}Note") if n.text),
        seller=seller,
        buyer=buyer,
        tax_representative_vat_id=_t(r, "{*}TaxRepresentativeParty/{*}PartyTaxScheme/{*}CompanyID"),
        payment_means_codes=codes,
        iban=iban,
        lines=lines,
        allowances_charges=acs,
        allowance_total=_d(_t(lmt, "{*}AllowanceTotalAmount")),
        charge_total=_d(_t(lmt, "{*}ChargeTotalAmount")),
        vat_breakdown=breakdown,
        line_total=_d(_t(lmt, "{*}LineExtensionAmount")),
        tax_exclusive=_d(_t(lmt, "{*}TaxExclusiveAmount")),
        tax_total=tax_total,
        tax_inclusive=_d(_t(lmt, "{*}TaxInclusiveAmount")),
        prepaid=_d(_t(lmt, "{*}PrepaidAmount")),
        rounding=_d(_t(lmt, "{*}PayableRoundingAmount")),
        payable=_d(_t(lmt, "{*}PayableAmount")),
    )


# ---------------------------------------------------------------- CII
def _cii_party(p: etree._Element | None) -> Party:
    if p is None:
        return Party()
    vat_id = tax_reg = None
    for reg in p.findall("{*}SpecifiedTaxRegistration/{*}ID"):
        if reg.get("schemeID") == "VA":
            vat_id = (reg.text or "").strip() or None
        elif reg.get("schemeID") == "FC":
            tax_reg = (reg.text or "").strip() or None
    addr = p.find("{*}PostalTradeAddress")
    contact = p.find("{*}DefinedTradeContact")
    return Party(
        name=_t(p, "{*}Name"),
        vat_id=vat_id,
        tax_registration_id=tax_reg,
        street=_t(addr, "{*}LineOne"),
        city=_t(addr, "{*}CityName"),
        postcode=_t(addr, "{*}PostcodeCode"),
        country=_t(addr, "{*}CountryID"),
        contact_name=_t(contact, "{*}PersonName"),
        contact_email=_t(contact, "{*}EmailURIUniversalCommunication/{*}URIID"),
        contact_phone=_t(contact, "{*}TelephoneUniversalCommunication/{*}CompleteNumber"),
    )


def _cii(r: etree._Element) -> Invoice:
    doc = r.find("{*}ExchangedDocument")
    tx = r.find("{*}SupplyChainTradeTransaction")
    agr = tx.find("{*}ApplicableHeaderTradeAgreement") if tx is not None else None
    stl = tx.find("{*}ApplicableHeaderTradeSettlement") if tx is not None else None
    currency = _t(stl, "{*}InvoiceCurrencyCode")
    codes: list[str] = []
    iban = None
    for pm in stl.findall("{*}SpecifiedTradeSettlementPaymentMeans") if stl is not None else []:
        code = _t(pm, "{*}TypeCode")
        if code:
            codes.append(code)
        acct = _t(pm, "{*}PayeePartyCreditorFinancialAccount/{*}IBANID") or _t(
            pm, "{*}PayeePartyCreditorFinancialAccount/{*}ProprietaryID"
        )
        if acct and iban is None and code not in DIRECT_DEBIT_CODES:  # payee account (BT-84), any transfer
            iban = acct
    acs = []
    for ac in stl.findall("{*}SpecifiedTradeAllowanceCharge") if stl is not None else []:
        acs.append(
            AllowanceCharge(
                is_charge=_t(ac, "{*}ChargeIndicator/{*}Indicator") == "true",
                amount=_d(_t(ac, "{*}ActualAmount")) or Decimal(0),
                vat_category=_t(ac, "{*}CategoryTradeTax/{*}CategoryCode"),
                vat_rate=_d(_t(ac, "{*}CategoryTradeTax/{*}RateApplicablePercent")),
            )
        )
    breakdown = [
        VatBreakdown(
            category=_t(t, "{*}CategoryCode"),
            rate=_d(_t(t, "{*}RateApplicablePercent")),
            taxable_amount=_d(_t(t, "{*}BasisAmount")),
            tax_amount=_d(_t(t, "{*}CalculatedAmount")),
        )
        for t in (stl.findall("{*}ApplicableTradeTax") if stl is not None else [])
    ]
    ms = stl.find("{*}SpecifiedTradeSettlementHeaderMonetarySummation") if stl is not None else None
    tax_total = None
    for tt in ms.findall("{*}TaxTotalAmount") if ms is not None else []:
        if tt.get("currencyID") in (None, currency) and tax_total is None:
            tax_total = _d(tt.text)
    lines = []
    for li in tx.findall("{*}IncludedSupplyChainTradeLineItem") if tx is not None else []:
        price = _d(_t(li, "{*}SpecifiedLineTradeAgreement/{*}NetPriceProductTradePrice/{*}ChargeAmount"))
        basis = _d(_t(li, "{*}SpecifiedLineTradeAgreement/{*}NetPriceProductTradePrice/{*}BasisQuantity"))
        if price is not None and basis:
            price = price / basis
        q = li.find("{*}SpecifiedLineTradeDelivery/{*}BilledQuantity")
        lines.append(
            InvoiceLine(
                line_id=_t(li, "{*}AssociatedDocumentLineDocument/{*}LineID"),
                item_id=_t(li, "{*}SpecifiedTradeProduct/{*}SellerAssignedID"),
                description=_t(li, "{*}SpecifiedTradeProduct/{*}Name"),
                quantity=_d(q.text if q is not None else None),
                unit=q.get("unitCode") if q is not None else None,
                unit_price=price,
                net_amount=_d(
                    _t(
                        li,
                        "{*}SpecifiedLineTradeSettlement/{*}SpecifiedTradeSettlementLineMonetarySummation"
                        "/{*}LineTotalAmount",
                    )
                ),
                vat_category=_t(li, "{*}SpecifiedLineTradeSettlement/{*}ApplicableTradeTax/{*}CategoryCode"),
                vat_rate=_d(
                    _t(li, "{*}SpecifiedLineTradeSettlement/{*}ApplicableTradeTax/{*}RateApplicablePercent")
                ),
                **_line_ac(
                    [
                        (_t(ac, "{*}ChargeIndicator/{*}Indicator") == "true", _d(_t(ac, "{*}ActualAmount")))
                        for ac in li.findall(
                            "{*}SpecifiedLineTradeSettlement/{*}SpecifiedTradeAllowanceCharge"
                        )
                    ]
                ),
            )
        )
    seller = _cii_party(agr.find("{*}SellerTradeParty") if agr is not None else None)
    buyer = _cii_party(agr.find("{*}BuyerTradeParty") if agr is not None else None)
    return Invoice(
        invoice_id=_t(doc, "{*}ID"),
        syntax="cii",
        customization_id=_t(
            r, "{*}ExchangedDocumentContext/{*}GuidelineSpecifiedDocumentContextParameter/{*}ID"
        ),
        type_code=_t(doc, "{*}TypeCode"),
        issue_date=_date(_t(doc, "{*}IssueDateTime/{*}DateTimeString")),
        due_date=_date(_t(stl, "{*}SpecifiedTradePaymentTerms/{*}DueDateDateTime/{*}DateTimeString")),
        currency=currency,
        buyer_reference=_t(agr, "{*}BuyerReference"),
        po_reference=_t(agr, "{*}BuyerOrderReferencedDocument/{*}IssuerAssignedID"),
        note="\n".join(n.text.strip() for n in doc.findall("{*}IncludedNote/{*}Content") if n.text)
        if doc is not None
        else "",
        seller=seller,
        buyer=buyer,
        tax_representative_vat_id=_t(
            agr, "{*}SellerTaxRepresentativeTradeParty/{*}SpecifiedTaxRegistration/{*}ID"
        ),
        payment_means_codes=codes,
        iban=iban,
        lines=lines,
        allowances_charges=acs,
        allowance_total=_d(_t(ms, "{*}AllowanceTotalAmount")),
        charge_total=_d(_t(ms, "{*}ChargeTotalAmount")),
        vat_breakdown=breakdown,
        line_total=_d(_t(ms, "{*}LineTotalAmount")),
        tax_exclusive=_d(_t(ms, "{*}TaxBasisTotalAmount")),
        tax_total=tax_total,
        tax_inclusive=_d(_t(ms, "{*}GrandTotalAmount")),
        prepaid=_d(_t(ms, "{*}TotalPrepaidAmount")),
        rounding=_d(_t(ms, "{*}RoundingAmount")),
        payable=_d(_t(ms, "{*}DuePayableAmount")),
    )


# ---------------------------------------------------------------- PDF (recorded extraction)
def _from_extraction_json(path: Path) -> Invoice:
    """Recorded extraction of a PDF invoice's text (offline). The JSON mirrors the Invoice fields."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    code = raw.pop("payment_means_code", None)
    raw["payment_means_codes"] = [code] if code else []
    raw["syntax"] = "pdf"
    raw["source_file"] = path.name
    return Invoice.model_validate(raw)
