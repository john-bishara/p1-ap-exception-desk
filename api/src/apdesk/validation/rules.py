"""EN 16931 / XRechnung business rules implemented in Python."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from apdesk.models import Invoice, RuleFailure


@dataclass(frozen=True)
class Rule:
    rule_id: str
    description: str
    check: Callable[[Invoice], list[RuleFailure]]


RULES: list[Rule] = []


def validate(inv: Invoice) -> list[RuleFailure]:
    raise NotImplementedError


def iban_is_valid(iban: str) -> bool:
    raise NotImplementedError
