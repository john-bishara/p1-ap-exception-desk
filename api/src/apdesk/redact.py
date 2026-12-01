"""Deterministic PII redaction applied before any LLM request (live or recorded)."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Redaction:
    text: str
    mapping: dict[str, str] = field(default_factory=dict)


class Redactor:
    def __init__(self, person_names: list[str]) -> None:
        self.person_names = person_names

    def redact(self, text: str) -> Redaction:
        raise NotImplementedError
