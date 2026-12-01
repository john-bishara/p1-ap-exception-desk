"""One-off helper (Step 2): write behaviour-free stubs so red tests fail on behaviour, not imports."""

from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "api" / "src" / "apdesk"
NI = "    raise NotImplementedError\n"

STUBS = {
    "parsing/__init__.py": (
        '"""Parse UBL / CII XML and recorded PDF extractions into the canonical Invoice."""\n\n'
        "from __future__ import annotations\n\nfrom pathlib import Path\n\nfrom apdesk.models import Invoice\n\n\n"
        "def parse_invoice(path: Path) -> Invoice:\n" + NI
    ),
    "validation/rules.py": (
        '"""EN 16931 / XRechnung business rules implemented in Python."""\n\n'
        "from __future__ import annotations\n\nfrom collections.abc import Callable\nfrom dataclasses import dataclass\n\n"
        "from apdesk.models import Invoice, RuleFailure\n\n\n@dataclass(frozen=True)\nclass Rule:\n"
        "    rule_id: str\n    description: str\n    check: Callable[[Invoice], list[RuleFailure]]\n\n\n"
        "RULES: list[Rule] = []\n\n\ndef validate(inv: Invoice) -> list[RuleFailure]:\n" + NI
        + "\n\ndef iban_is_valid(iban: str) -> bool:\n" + NI
    ),
    "matching/po_match.py": (
        '"""PO price/quantity matching with tolerances."""\n\nfrom __future__ import annotations\n\n'
        "from dataclasses import dataclass\nfrom decimal import Decimal\nfrom pathlib import Path\n\n"
        "from apdesk.models import Invoice, LineDiff\n\n\n@dataclass(frozen=True)\nclass PoLine:\n"
        "    po_number: str\n    line_no: int\n    item_id: str\n    description: str\n    quantity: Decimal\n"
        "    unit: str\n    unit_price_net: Decimal\n    currency: str\n    supplier_id: str\n\n\n"
        "def load_pos(path: Path) -> dict[str, list[PoLine]]:\n" + NI
        + "\n\ndef match(\n    inv: Invoice, pos: dict[str, list[PoLine]], price_tol_pct: Decimal, qty_tol: Decimal\n"
        ") -> list[LineDiff]:\n" + NI
    ),
    "classify.py": (
        "from __future__ import annotations\n\nfrom apdesk.models import Label, LineDiff, RuleFailure\n\n\n"
        "def classify(failures: list[RuleFailure], diffs: list[LineDiff]) -> Label:\n" + NI
    ),
    "redact.py": (
        '"""Deterministic PII redaction applied before any LLM request (live or recorded)."""\n\n'
        "from __future__ import annotations\n\nfrom dataclasses import dataclass, field\n\n\n@dataclass\n"
        "class Redaction:\n    text: str\n    mapping: dict[str, str] = field(default_factory=dict)\n\n\n"
        "class Redactor:\n    def __init__(self, person_names: list[str]) -> None:\n"
        "        self.person_names = person_names\n\n    def redact(self, text: str) -> Redaction:\n    " + NI
    ),
    "export/extf.py": (
        '"""DATEV EXTF Buchungsstapel writer (built from DATEV public specification)."""\n\n'
        "from __future__ import annotations\n\n\ndef sanitize_belegfeld(value: str) -> str:\n" + NI
    ),
    "api.py": (
        "from __future__ import annotations\n\nfrom fastapi import FastAPI\n\nfrom apdesk.config import Settings\n\n\n"
        "def create_app(settings: Settings | None = None) -> FastAPI:\n" + NI
    ),
    "mcp_server.py": (
        '"""MCP server: read tools + token-gated write tools. Writes go through the HTTP API."""\n\n'
        "from __future__ import annotations\n\nfrom typing import Any\n\nimport httpx\n\n\nclass DeskTools:\n"
        "    def __init__(self, client: httpx.Client) -> None:\n        self.client = client\n\n"
        + "".join(
            f"    def {n}(self{a}) -> {r}:\n    " + NI + "\n"
            for n, a, r in [
                ("list_exceptions", "", "list[dict[str, Any]]"),
                ("get_exception", ", exception_id: str", "dict[str, Any]"),
                ("approve_draft", ", draft_id: str, token: str", "dict[str, Any]"),
                ("reject_draft", ", draft_id: str, token: str", "dict[str, Any]"),
                ("export_extf", ", month: str, token: str", "dict[str, Any]"),
            ]
        )
        + "\n\ndef build_server(api_url: str) -> Any:\n" + NI
    ),
    "eval/run.py": (
        '"""Held-out evaluation. Run: uv run --project api python -m apdesk.eval.run"""\n\n'
        "from __future__ import annotations\n\nfrom pathlib import Path\nfrom typing import Any\n\n\n"
        "def run_eval(batch_dir: Path, kosit_dir: Path | None, out_path: Path | None) -> dict[str, Any]:\n" + NI
    ),
}

for rel, body in STUBS.items():
    p = SRC / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8", newline="\n")
print("stubs written:", len(STUBS))
