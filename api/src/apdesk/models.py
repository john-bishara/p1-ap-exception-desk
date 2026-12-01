"""Canonical data model shared by parsers, rules, matching, export and API."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

Label = Literal["clean", "validation_error", "po_variance"]


class Party(BaseModel):
    name: str | None = None
    vat_id: str | None = None
    tax_registration_id: str | None = None
    street: str | None = None
    city: str | None = None
    postcode: str | None = None
    country: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None


class InvoiceLine(BaseModel):
    line_id: str | None = None
    item_id: str | None = None
    description: str | None = None
    quantity: Decimal | None = None
    unit: str | None = None
    unit_price: Decimal | None = None
    net_amount: Decimal | None = None
    vat_category: str | None = None
    vat_rate: Decimal | None = None
    # BG-27 / BG-28: line-level allowances and charges (BT-136 / BT-141), already inside BT-131.
    allowance_total: Decimal = Decimal(0)
    charge_total: Decimal = Decimal(0)


class VatBreakdown(BaseModel):
    category: str | None = None
    rate: Decimal | None = None
    taxable_amount: Decimal | None = None
    tax_amount: Decimal | None = None


class AllowanceCharge(BaseModel):
    is_charge: bool
    amount: Decimal
    vat_category: str | None = None
    vat_rate: Decimal | None = None


class Invoice(BaseModel):
    invoice_id: str | None = None
    syntax: Literal["ubl", "cii", "pdf"]
    customization_id: str | None = None
    type_code: str | None = None
    issue_date: date | None = None
    due_date: date | None = None
    currency: str | None = None
    buyer_reference: str | None = None
    po_reference: str | None = None
    note: str = ""
    seller: Party = Field(default_factory=Party)
    buyer: Party = Field(default_factory=Party)
    tax_representative_vat_id: str | None = None
    payment_means_codes: list[str] = Field(default_factory=list)
    iban: str | None = None
    lines: list[InvoiceLine] = Field(default_factory=list)
    allowances_charges: list[AllowanceCharge] = Field(default_factory=list)
    allowance_total: Decimal | None = None
    charge_total: Decimal | None = None
    vat_breakdown: list[VatBreakdown] = Field(default_factory=list)
    line_total: Decimal | None = None
    tax_exclusive: Decimal | None = None
    tax_total: Decimal | None = None
    tax_inclusive: Decimal | None = None
    prepaid: Decimal | None = None
    rounding: Decimal | None = None
    payable: Decimal | None = None
    source_file: str | None = None


class RuleFailure(BaseModel):
    rule_id: str
    message: str
    field: str | None = None


class LineDiff(BaseModel):
    line_id: str
    item_id: str | None
    po_number: str
    po_line_no: int | None
    # price/quantity: against the PO line; line_amount: net amount != quantity x price;
    # supplier: PO belongs to another supplier; iban: payee IBAN differs from the supplier master;
    # unit / currency: invoice unit (BT-130) or currency (BT-5) differs from the PO.
    kind: Literal[
        "price",
        "quantity",
        "unmatched_line",
        "line_amount",
        "supplier",
        "iban",
        "unit",
        "currency",
        "unknown_supplier",  # seller not in the supplier master data
        "duplicate",  # same supplier, invoice number (BT-1) and gross amount as an earlier invoice
    ]
    ordered: Decimal | None
    invoiced: Decimal | None
    deviation_pct: Decimal | None
    tolerance: str
