"""Label precedence: any rule failure -> validation_error; else any PO diff -> po_variance; else clean."""

from __future__ import annotations

from apdesk.models import Label, LineDiff, RuleFailure


def classify(failures: list[RuleFailure], diffs: list[LineDiff]) -> Label:
    if failures:
        return "validation_error"
    if diffs:
        return "po_variance"
    return "clean"
