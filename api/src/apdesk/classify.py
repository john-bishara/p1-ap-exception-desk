from __future__ import annotations

from apdesk.models import Label, LineDiff, RuleFailure


def classify(failures: list[RuleFailure], diffs: list[LineDiff]) -> Label:
    raise NotImplementedError
