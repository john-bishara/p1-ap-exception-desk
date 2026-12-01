"""AC8 (+ KoSIT addition): eval harness writes per-class precision/recall, rule coverage, official-sample rate.

This test runs the harness on the DEMO batch (never on fixtures/heldout, which only the eval command reads).
"""

from __future__ import annotations

from pathlib import Path

from apdesk.eval.run import run_eval, score_variance_lines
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
    vl = rep["variance_lines"]
    assert vl["recall"] == 1.0 and vl["missed"] == []  # demo batch: every marked line is flagged


def test_variance_line_scoring_counts_misses_and_extras() -> None:
    expected = {"A": {"variance_lines": [2]}, "B": {"variance_lines": []}}
    got = {"A": {"diffs": [{"line_id": "1"}, {"line_id": "-"}]}, "B": {"diffs": [{"line_id": "3"}]}}
    s = score_variance_lines(expected, got)
    assert s["recall"] == 0.0 and s["precision"] == 0.0
    assert s["missed"] == ["A:2"] and s["extra"] == ["A:1", "B:3"]
    perfect = score_variance_lines(expected, {"A": {"diffs": [{"line_id": "2"}]}})
    assert perfect["recall"] == 1.0 and perfect["precision"] == 1.0


def test_eval_reports_ai_output_checks() -> None:
    rep = run_eval(FIXTURES, None, None)
    ai = rep["ai_outputs"]
    assert ai["exceptions"] == 7 and len(ai["per_exception"]) == 7
    # Recordings come from a model (claude-code-cli), so every explanation counts as AI-generated.
    assert ai["ai_generated"] == 7 and ai["models"]
