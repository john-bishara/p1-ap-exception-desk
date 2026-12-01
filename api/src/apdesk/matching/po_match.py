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


def match(
    inv: Invoice, pos: dict[str, list[PoLine]], price_tol_pct: Decimal, qty_tol: Decimal
) -> list[LineDiff]:
    """Line-level diff against the referenced PO. No PO reference (BT-13) -> matching is skipped."""
    if not inv.po_reference:
        return []
    po_lines = pos.get(inv.po_reference, [])
    by_item: dict[str, PoLine] = {}
    ordered_qty: dict[str, Decimal] = {}
    for p in po_lines:  # an item may appear on several PO lines: compare against the total
        by_item.setdefault(p.item_id, p)
        ordered_qty[p.item_id] = ordered_qty.get(p.item_id, Decimal(0)) + p.quantity
    invoiced_qty: dict[str, Decimal] = {}
    last_line: dict[str, str] = {}
    price_tol = f"±{price_tol_pct} % Preis"
    qty_tol_s = f"±{qty_tol} Einheiten Menge"
    diffs: list[LineDiff] = []
    for ln in inv.lines:
        if ln.quantity is not None and ln.unit_price is not None and ln.net_amount is not None:
            # BT-131 = quantity x net price - line allowances (BT-136) + line charges (BT-141)
            expected_net = (ln.quantity * ln.unit_price - ln.allowance_total + ln.charge_total).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if abs(ln.net_amount - expected_net) > Decimal("0.01"):
                diffs.append(
                    LineDiff(
                        line_id=ln.line_id or "?",
                        item_id=ln.item_id,
                        po_number=inv.po_reference,
                        po_line_no=None,
                        kind="line_amount",
                        ordered=expected_net,
                        invoiced=ln.net_amount,
                        deviation_pct=_pct(expected_net, ln.net_amount) if expected_net else None,
                        tolerance="Menge × Preis − Abschläge + Zuschläge ±0,01",
                    )
                )
        line_id = ln.line_id or "?"
        po = by_item.get(ln.item_id or "")
        if po is None:
            diffs.append(
                LineDiff(
                    line_id=line_id,
                    item_id=ln.item_id,
                    po_number=inv.po_reference,
                    po_line_no=None,
                    kind="unmatched_line",
                    ordered=None,
                    invoiced=ln.quantity,
                    deviation_pct=None,
                    tolerance="Position nicht in der Bestellung",
                )
            )
            continue
        if ln.unit_price is not None:
            pct = _pct(po.unit_price_net, ln.unit_price)
            if abs(pct) > price_tol_pct:
                diffs.append(
                    LineDiff(
                        line_id=line_id,
                        item_id=ln.item_id,
                        po_number=po.po_number,
                        po_line_no=po.line_no,
                        kind="price",
                        ordered=po.unit_price_net,
                        invoiced=ln.unit_price,
                        deviation_pct=pct,
                        tolerance=price_tol,
                    )
                )
        if ln.quantity is not None:
            invoiced_qty[po.item_id] = invoiced_qty.get(po.item_id, Decimal(0)) + ln.quantity
            last_line[po.item_id] = line_id
    # Quantity per item, summed over all invoice lines: the same PO line cannot be billed twice.
    for item, qty in invoiced_qty.items():
        po = by_item[item]
        if abs(qty - ordered_qty[item]) > qty_tol:
            diffs.append(
                LineDiff(
                    line_id=last_line[item],
                    item_id=item,
                    po_number=po.po_number,
                    po_line_no=po.line_no,
                    kind="quantity",
                    ordered=ordered_qty[item],
                    invoiced=qty,
                    deviation_pct=_pct(ordered_qty[item], qty),
                    tolerance=qty_tol_s,
                )
            )
    return diffs
