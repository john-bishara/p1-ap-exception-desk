"""Held-out evaluation. Run: uv run --project api python -m apdesk.eval.run

Scores the held-out set (fixtures/heldout, written by a separate subagent) through the same ingest code
as the API, plus the official KoSIT samples (false-error rate). Writes docs/eval/baseline.json.
This is a mechanism demo on synthetic fixtures, not a real-world accuracy claim.
"""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from apdesk.config import REPO_ROOT, Settings
from apdesk.desk import Desk
from apdesk.parsing import parse_invoice
from apdesk.validation.rules import RULES, validate

LABELS = ("clean", "validation_error", "po_variance")
HONESTY = "mechanism demo on synthetic fixtures, not a real-world accuracy claim"


def _per_class(pairs: list[tuple[str, str]]) -> dict[str, dict[str, float | int]]:
    out: dict[str, dict[str, float | int]] = {}
    for c in LABELS:
        tp = sum(1 for e, p in pairs if e == c and p == c)
        fp = sum(1 for e, p in pairs if e != c and p == c)
        fn = sum(1 for e, p in pairs if e == c and p != c)
        out[c] = {
            "precision": round(tp / (tp + fp), 4) if tp + fp else 0.0,
            "recall": round(tp / (tp + fn), 4) if tp + fn else 0.0,
            "support": tp + fn,
        }
    return out


def official_samples(kosit_dir: Path) -> dict[str, Any]:
    files = sorted(kosit_dir.glob("*-INVOICE_*.xml"))
    with_errors: dict[str, list[str]] = {}
    parse_errors: dict[str, str] = {}
    for f in files:
        try:
            fails = validate(parse_invoice(f))
        except Exception as exc:  # noqa: BLE001 - any failure to parse counts against us
            parse_errors[f.name] = str(exc)
            continue
        if fails:
            with_errors[f.name] = sorted({x.rule_id for x in fails})
    bad = len(with_errors) + len(parse_errors)
    return {
        "source": "KoSIT xrechnung-testsuite v2026-08-31, src/test/business-cases/standard",
        "files": len(files),
        "false_error_rate": round(bad / len(files), 4) if files else 0.0,
        "files_with_rule_errors": with_errors,
        "parse_errors": parse_errors,
    }


def run_eval(batch_dir: Path, kosit_dir: Path | None, out_path: Path | None) -> dict[str, Any]:
    expected: dict[str, dict[str, Any]] = json.loads(
        (batch_dir / "expected.json").read_text(encoding="utf-8")
    )
    with tempfile.TemporaryDirectory() as tmp:
        s = Settings()
        s.mode = "offline"
        s.data_dir = Path(tmp) / "data"
        s.outbox_dir = Path(tmp) / "outbox"
        desk = Desk(s)
        result = desk.ingest_dir(batch_dir, "eval")
        desk.store.db.close()
    got = {r["invoice_id"]: r for r in result["invoices"]}
    pairs = [(exp["label"], got.get(iid, {}).get("label", "missing")) for iid, exp in expected.items()]
    exp_rules = [(iid, r) for iid, exp in expected.items() for r in exp.get("rules", [])]
    hit = [
        (iid, r) for iid, r in exp_rules if r in {f["rule_id"] for f in got.get(iid, {}).get("failures", [])}
    ]
    report: dict[str, Any] = {
        "label": HONESTY,
        "mode": "offline (recorded AI outputs; classification is deterministic, no LLM involved)",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "batch": str(batch_dir.relative_to(REPO_ROOT))
        if batch_dir.is_relative_to(REPO_ROOT)
        else str(batch_dir),
        "n_invoices": len(expected),
        "accuracy": round(sum(1 for e, p in pairs if e == p) / len(pairs), 4) if pairs else 0.0,
        "per_class": _per_class(pairs),
        "confusion": {f"{e}->{p}": sum(1 for x in pairs if x == (e, p)) for e, p in sorted(set(pairs))},
        "rule_coverage": {
            "expected_rule_failures": len(exp_rules),
            "detected_with_same_rule_id": len(hit),
            "ratio": round(len(hit) / len(exp_rules), 4) if exp_rules else 1.0,
            "missed": sorted(f"{i}:{r}" for i, r in set(exp_rules) - set(hit)),
            "rules_implemented": len(RULES),
        },
        "per_invoice": {
            iid: {"expected": exp["label"], "predicted": got.get(iid, {}).get("label", "missing")}
            for iid, exp in expected.items()
        },
    }
    if kosit_dir is not None:
        report["official_samples"] = official_samples(kosit_dir)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


def main() -> int:
    fx = REPO_ROOT / "fixtures"
    rep = run_eval(fx / "heldout", fx / "kosit" / "standard", REPO_ROOT / "docs" / "eval" / "baseline.json")
    print(json.dumps({k: rep[k] for k in ("label", "accuracy", "per_class", "rule_coverage")}, indent=2))
    print("official-sample false-error rate:", rep["official_samples"]["false_error_rate"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
