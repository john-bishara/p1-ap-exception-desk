"""DATEV EXTF Buchungsstapel writer (format built from DATEV's public specification; not DATEV-certified).

Conventions to confirm with the Steuerberater (ARCHITECTURE.md, EXTF export):
- Umsatz = gross amount, S/H = "H" relative to Konto (Konto = creditor, Gegenkonto = expense account).
- Konto / Gegenkonto / BU-Schlüssel come ONLY from config/kontierung.csv (never from the LLM).
- Festschreibung = 0 in header field 21 and record field 114, so the advisor can still correct postings.
"""

from __future__ import annotations

import calendar
import csv
import re
import tomllib
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from apdesk.export.datev_columns import COLUMN_ROW, COLUMNS
from apdesk.models import Invoice

TRANSLIT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})
MONTH_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
NOTE = "follows DATEV's published format; not DATEV-certified"


def sanitize_belegfeld(value: str) -> str:
    """Belegfeld 1: letters/digits and $ & % * + - / only, umlauts transliterated, max 36 chars."""
    s = value.translate(TRANSLIT)
    s = re.sub(r"[^A-Za-z0-9$&%*+\-/]", "", s)
    return s[:36]


def _q(text: str) -> str:
    return '"' + text.replace('"', '""').replace("\r", " ").replace("\n", " ") + '"'


def _amount(x: Decimal) -> str:
    return f"{abs(x).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}".replace(".", ",")


@dataclass(frozen=True)
class Kontierung:
    kreditor_konto: str
    gegenkonto: str
    bu_schluessel: str
    buchungstext_prefix: str


def load_kontierung(path: Path) -> dict[str, Kontierung]:
    rows = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln and not ln.startswith("#")]
    out: dict[str, Kontierung] = {}
    for r in csv.DictReader(rows):
        out[r["supplier_id"]] = Kontierung(
            r["kreditor_konto"], r["gegenkonto"], r["bu_schluessel"], r["buchungstext_prefix"]
        )
    return out


def load_client_config(path: Path) -> dict[str, object]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def parse_month(month: str) -> tuple[int, int]:
    m = MONTH_RE.match(month)
    if not m:
        raise ValueError("month must be YYYY-MM")
    return int(m.group(1)), int(m.group(2))


def build_extf(
    items: list[tuple[Invoice, str]],
    month: str,
    client: dict[str, object],
    kontierung: dict[str, Kontierung],
    now: datetime | None = None,
) -> tuple[str, bytes, int]:
    """Return (filename, cp1252 bytes, number of booking lines) for the invoices of `month`."""
    year, mon = parse_month(month)
    last = calendar.monthrange(year, mon)[1]
    now = now or datetime.now()
    ts = now.strftime("%Y%m%d%H%M%S") + f"{now.microsecond // 1000:03d}"
    header = [
        _q("EXTF"),
        "700",
        "21",
        _q("Buchungsstapel"),
        "13",
        ts,
        "",
        _q("RE"),
        _q(str(client.get("exportiert_von", ""))[:25]),
        _q(""),
        str(client["beraternummer"]),
        str(client["mandantennummer"]),
        str(client["wj_beginn"]),
        str(client["sachkontenlaenge"]),
        f"{year}{mon:02d}01",
        f"{year}{mon:02d}{last:02d}",
        _q(f"Eingangsrechnungen {mon:02d}/{year}"),
        _q(str(client.get("diktatkuerzel", ""))[:2]),
        "1",
        "0",
        "0",
        _q("EUR"),
        "",
        _q(""),
        "",
        "",
        _q(str(client["skr"])),
        "",
        "",
        _q(""),
        _q(""),
    ]
    assert len(header) == 31
    lines = [";".join(header), COLUMN_ROW]
    count = 0
    for inv, supplier_id in sorted(
        items, key=lambda t: (t[0].issue_date or datetime.min.date(), t[0].invoice_id or "")
    ):
        if inv.issue_date is None or (inv.issue_date.year, inv.issue_date.month) != (year, mon):
            continue
        k = kontierung.get(supplier_id) or kontierung["*"]
        row = [""] * len(COLUMNS)
        gross = inv.payable if inv.payable is not None else inv.tax_inclusive
        row[0] = _amount(gross or Decimal(0))
        row[1] = _q("H")
        row[6] = k.kreditor_konto
        row[7] = k.gegenkonto
        row[8] = _q(k.bu_schluessel)
        row[9] = inv.issue_date.strftime("%d%m")
        row[10] = _q(sanitize_belegfeld(inv.invoice_id or ""))
        row[11] = _q(inv.due_date.strftime("%d%m%y") if inv.due_date else "")
        row[13] = _q(f"{k.buchungstext_prefix} {inv.seller.name or ''}".strip()[:60])
        row[113] = "0"
        lines.append(";".join(row))
        count += 1
    text = "\r\n".join(lines) + "\r\n"
    name = f"EXTF_{year}{mon:02d}{ts}.csv"
    return name, text.encode("cp1252", errors="replace"), count
