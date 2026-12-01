"""PO price/quantity matching with tolerances (default: price 2 %, quantity 0 units)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from apdesk.models import Invoice, LineDiff


@dataclass(frozen=True)
class PoLine:
    po_number: str
    line_no: int
    item_id: str
    description: str
    quantity: Decimal
    unit: str
    unit_price_net: Decimal
    currency: str
    supplier_id: str


def load_pos(path: Path) -> dict[str, list[PoLine]]:
    pos: dict[str, list[PoLine]] = {}
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            line = PoLine(
                po_number=row["po_number"].strip(),
                line_no=int(row["line_no"]),
                item_id=row["item_id"].strip(),
                description=row["description"],
                quantity=Decimal(row["quantity"]),
                unit=row["unit"],
                unit_price_net=Decimal(row["unit_price_net"]),
                currency=row["currency"],
                supplier_id=row["supplier_id"],
            )
            pos.setdefault(line.po_number, []).append(line)
    return pos


def _pct(ordered: Decimal, invoiced: Decimal) -> Decimal:
    if ordered == 0:
        return Decimal("100.00")
    return ((invoiced - ordered) / ordered * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _diff(
    ln_id: str,
    item: str | None,
    po: str,
    po_line: int | None,
    kind: str,
    tolerance: str,
    **kw: Decimal | None,
) -> LineDiff:
    return LineDiff(
        line_id=ln_id,
        item_id=item,
        po_number=po,
        po_line_no=po_line,
        kind=kind,  # type: ignore[arg-type]
        ordered=kw.get("ordered"),
        invoiced=kw.get("invoiced"),
        deviation_pct=kw.get("deviation_pct"),
        tolerance=tolerance,
    )


def match(
    inv: Invoice,
    pos: dict[str, list[PoLine]],
    price_tol_pct: Decimal,
    qty_tol: Decimal,
    already_invoiced: dict[str, Decimal] | None = None,
) -> list[LineDiff]:
    """Line-level diff against the referenced PO. No PO reference (BT-13) -> matching is skipped.

    `already_invoiced` is the PO ledger: quantity per item billed on this PO by earlier invoices. The
    quantity check compares earlier + this invoice with the ordered quantity, so two invoices that each
    bill the full PO cannot both pass.
    """
    prior = already_invoiced or {}
    if not inv.po_reference:
        return []
    po_ref = inv.po_reference
    po_lines = pos.get(po_ref, [])
    by_item: dict[str, list[PoLine]] = {}
    for p in po_lines:  # an item may appear on several PO lines (e.g. at different prices)
        by_item.setdefault(p.item_id, []).append(p)
    diffs: list[LineDiff] = []
    po_currencies = {p.currency for p in po_lines if p.currency}
    currency_ok = not inv.currency or not po_currencies or inv.currency in po_currencies
    if not currency_ok:
        diffs.append(
            _diff(
                "-",
                None,
                po_ref,
                None,
                "currency",
                f"Währung: bestellt {', '.join(sorted(po_currencies))}, berechnet {inv.currency}",
            )
        )
    invoiced_qty: dict[str, Decimal] = {}
    last_line: dict[str, str] = {}
    price_tol = f"±{price_tol_pct} % Preis"
    qty_tol_s = f"±{qty_tol} Einheiten Menge"
    for ln in inv.lines:
        line_id = ln.line_id or "?"
        if ln.quantity is not None and ln.unit_price is not None and ln.net_amount is not None:
            # BT-131 = quantity x net price - line allowances (BT-136) + line charges (BT-141)
            expected_net = (ln.quantity * ln.unit_price - ln.allowance_total + ln.charge_total).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if abs(ln.net_amount - expected_net) > Decimal("0.01"):
                diffs.append(
                    _diff(
                        line_id,
                        ln.item_id,
                        po_ref,
                        None,
                        "line_amount",
                        "Menge × Preis − Abschläge + Zuschläge ±0,01",
                        ordered=expected_net,
                        invoiced=ln.net_amount,
                        deviation_pct=_pct(expected_net, ln.net_amount) if expected_net else None,
                    )
                )
        candidates = by_item.get(ln.item_id or "", [])
        if not candidates:
            diffs.append(
                _diff(
                    line_id,
                    ln.item_id,
                    po_ref,
                    None,
                    "unmatched_line",
                    "Position nicht in der Bestellung",
                    invoiced=ln.quantity,
                )
            )
            continue
        po_units = {p.unit for p in candidates}
        if ln.unit and ln.unit not in po_units:
            # Quantities and unit prices in another unit are not comparable: report the unit only.
            diffs.append(
                _diff(
                    line_id,
                    ln.item_id,
                    po_ref,
                    candidates[0].line_no,
                    "unit",
                    f"Einheit: bestellt {', '.join(sorted(po_units))}, berechnet {ln.unit}",
                )
            )
            continue
        if ln.unit_price is not None and currency_ok:
            unit_price = ln.unit_price
            best = min(candidates, key=lambda p: abs(_pct(p.unit_price_net, unit_price)))
            pct = _pct(best.unit_price_net, unit_price)
            if abs(pct) > price_tol_pct:
                diffs.append(
                    _diff(
                        line_id,
                        ln.item_id,
                        po_ref,
                        best.line_no,
                        "price",
                        price_tol,
                        ordered=best.unit_price_net,
                        invoiced=unit_price,
                        deviation_pct=pct,
                    )
                )
        if ln.quantity is not None:
            item = candidates[0].item_id
            invoiced_qty[item] = invoiced_qty.get(item, Decimal(0)) + ln.quantity
            last_line[item] = line_id
    # Quantity per item: earlier invoices on this PO + all lines of this invoice vs all PO lines of the item.
    for item, qty in invoiced_qty.items():
        ordered = sum((p.quantity for p in by_item[item]), Decimal(0))
        before = prior.get(item, Decimal(0))
        total = before + qty
        if abs(total - ordered) > qty_tol:
            note = f"{qty_tol_s}; davon früher berechnet {before}" if before else qty_tol_s
            diffs.append(
                _diff(
                    last_line[item],
                    item,
                    po_ref,
                    by_item[item][0].line_no,
                    "quantity",
                    note,
                    ordered=ordered,
                    invoiced=total,
                    deviation_pct=_pct(ordered, total),
                )
            )
    return diffs
