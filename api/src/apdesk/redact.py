"""Deterministic PII redaction applied before any LLM request (live or recorded).

Masks IBANs, email addresses, phone numbers and person names (from the supplier contact fields).
Placeholders are numbered per type in order of first appearance; the same value always maps to the
same placeholder, so the output is deterministic. `mapping` lets the desk re-insert values locally.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]{4}){2,7}(?:[ -]?[A-Z0-9]{1,4})?\b", re.IGNORECASE)
PHONE_RE = re.compile(
    r"(?:\+\d{1,3}|\b0\d{1,4})(?:[ /]\d{2,6}){1,5}\b"  # +49 30 1234 5678, 030 / 123456
    r"|\(0\d{2,5}\)\s?\d{3,10}\b"  # (0221) 123456
    r"|\b0\d{2,5}-\d{3,10}\b"  # 0221-123456
)


@dataclass
class Redaction:
    text: str
    mapping: dict[str, str] = field(default_factory=dict)


class Redactor:
    def __init__(self, person_names: list[str], literals: dict[str, list[str]] | None = None) -> None:
        # longest first so full names win over single tokens
        names = {n.strip() for n in person_names if n and n.strip()}
        self.person_names = sorted(names, key=len, reverse=True)
        self.literals = {
            kind: sorted({v for v in values if v and len(v) >= 5}, key=len, reverse=True)
            for kind, values in (literals or {}).items()
        }

    def redact(self, text: str) -> Redaction:
        mapping: dict[str, str] = {}
        reverse: dict[tuple[str, str], str] = {}
        counters: dict[str, int] = {}

        def token(kind: str, value: str) -> str:
            key = (kind, value)
            if key not in reverse:
                counters[kind] = counters.get(kind, 0) + 1
                ph = f"[{kind}_{counters[kind]}]"
                reverse[key] = ph
                mapping[ph] = value
            return reverse[key]

        out = text
        for kind, values in self.literals.items():
            for v in values:
                if v in out:
                    out = out.replace(v, token(kind, v))
        out = EMAIL_RE.sub(lambda m: token("EMAIL", m.group(0)), out)
        out = IBAN_RE.sub(lambda m: token("IBAN", m.group(0)), out)
        out = PHONE_RE.sub(lambda m: token("PHONE", m.group(0)), out)
        for name in self.person_names:
            if name in out:
                out = out.replace(name, token("NAME", name))
            for part in name.split():
                if len(part) < 3:
                    continue
                part_re = re.compile(rf"\b{re.escape(part)}\b")
                if part_re.search(out):
                    out = part_re.sub(token("NAME", name), out)
        return Redaction(text=out, mapping=mapping)


def reidentify(text: str, mapping: dict[str, str]) -> str:
    """Re-insert redacted values locally (after the LLM step; never sent anywhere)."""
    for ph, value in mapping.items():
        text = text.replace(ph, value)
    return text
