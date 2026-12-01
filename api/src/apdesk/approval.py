"""Short-lived, single-use approval tokens bound to (action, target_id).

Issued only by POST /api/approval-tokens (called by the UI on a human click). Stored as SHA-256 hashes.
Every rejected token is written to the audit log.
"""

from __future__ import annotations

import hashlib
import secrets
import time

from apdesk.store import Store

ACTIONS = {"approve_draft", "reject_draft", "release_invoice", "export_extf"}


class TokenError(PermissionError):
    pass


def _h(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Approvals:
    def __init__(self, store: Store, ttl_s: int) -> None:
        self.store = store
        self.ttl_s = ttl_s

    def issue(self, action: str, target_id: str) -> str:
        if action not in ACTIONS:
            raise ValueError(f"unknown action {action!r}")
        token = secrets.token_urlsafe(32)
        self.store.execute(
            "INSERT INTO tokens (token_hash, action, target_id, expires_at) VALUES (?,?,?,?)",
            (_h(token), action, target_id, time.time() + self.ttl_s),
        )
        self.store.audit("token_issued", action, target_id)
        return token

    def consume(self, token: str | None, action: str, target_id: str) -> None:
        """Validate and burn a token, or raise TokenError (and log it)."""
        reason = None
        row = self.store.one("SELECT * FROM tokens WHERE token_hash = ?", (_h(token),)) if token else None
        if row is None:
            reason = "missing or unknown token"
        elif row["used"]:
            reason = "token already used"
        elif row["expires_at"] < time.time():
            reason = "token expired"
        elif row["action"] != action or row["target_id"] != target_id:
            reason = "token bound to a different action/target"
        if reason:
            self.store.audit("token_rejected", action, target_id, reason)
            raise TokenError(reason)
        cur = self.store.execute(
            "UPDATE tokens SET used = 1 WHERE token_hash = ? AND used = 0", (_h(token or ""),)
        )
        if cur.rowcount != 1:
            self.store.audit("token_rejected", action, target_id, "race: token already used")
            raise TokenError("token already used")
        self.store.audit("token_accepted", action, target_id)
