"""AC8 (+ KoSIT addition): eval harness writes per-class precision/recall, rule coverage, official-sample rate.

This test runs the harness on the DEMO batch (never on fixtures/heldout, which only the eval command reads).
"""

from __future__ import annotations

from pathlib import Path

from apdesk.eval.run import run_eval
from tests.conftest import FIXTURES


def test_eval_report_structure(tmp_path: Path) -> None:
    out = tmp_path / "baseline.json"
    rep = run_eval(FIXTURES, FIXTURES / "kosit" / "standard", out)
    assert out.exists()
    assert rep["label"] == "mechanism demo on synthetic fixtures, not a real-world accuracy claim"
    for cls in ("clean", "validation_error", "po_variance"):
        assert set(rep["per_class"][cls]) >= {"precision", "recall", "support"}
    assert rep["per_class"]["clean"]["recall"] == 1.0  # demo batch is fully known
    assert 0 <= rep["rule_coverage"]["ratio"] <= 1
    assert rep["official_samples"]["false_error_rate"] == 0.0
    assert rep["official_samples"]["files"] == 66
