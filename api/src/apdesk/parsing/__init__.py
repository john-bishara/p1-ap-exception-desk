"""Parse UBL / CII XML and recorded PDF extractions into the canonical Invoice."""

from __future__ import annotations

from pathlib import Path

from apdesk.models import Invoice


def parse_invoice(path: Path) -> Invoice:
    raise NotImplementedError
