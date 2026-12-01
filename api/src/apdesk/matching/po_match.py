"""PO price/quantity matching with tolerances."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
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
    raise NotImplementedError


def match(
    inv: Invoice, pos: dict[str, list[PoLine]], price_tol_pct: Decimal, qty_tol: Decimal
) -> list[LineDiff]:
    raise NotImplementedError
