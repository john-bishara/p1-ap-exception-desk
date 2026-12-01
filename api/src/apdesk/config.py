"""Settings from environment variables (see ARCHITECTURE.md, Config flags)."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def _p(name: str, default: Path) -> Path:
    v = os.environ.get(name)
    return Path(v) if v else default


@dataclass
class Settings:
    mode: str = field(default_factory=lambda: os.environ.get("APDESK_MODE", "offline"))
    price_tolerance_pct: Decimal = field(
        default_factory=lambda: Decimal(os.environ.get("APDESK_PRICE_TOLERANCE_PCT", "2"))
    )
    qty_tolerance: Decimal = field(
        default_factory=lambda: Decimal(os.environ.get("APDESK_QTY_TOLERANCE", "0"))
    )
    data_dir: Path = field(default_factory=lambda: _p("APDESK_DATA_DIR", REPO_ROOT / "data"))
    outbox_dir: Path = field(default_factory=lambda: _p("APDESK_OUTBOX_DIR", REPO_ROOT / "outbox"))
    fixtures_dir: Path = field(default_factory=lambda: _p("APDESK_FIXTURES_DIR", REPO_ROOT / "fixtures"))
    config_dir: Path = field(default_factory=lambda: _p("APDESK_CONFIG_DIR", REPO_ROOT / "config"))
    extra_allowed_hosts: list[str] = field(
        default_factory=list
    )  # tests add "testserver"; never in production
    token_ttl_s: int = field(default_factory=lambda: int(os.environ.get("APDESK_TOKEN_TTL_S", "300")))
    live_spend_cap_usd: Decimal = field(
        default_factory=lambda: Decimal(os.environ.get("APDESK_LIVE_SPEND_CAP_USD", "5"))
    )
    # APDESK_MODE=claude-cli: local Claude Code CLI on the developer's own subscription (testing only).
    cli_model: str = field(default_factory=lambda: os.environ.get("APDESK_CLI_MODEL", "claude-sonnet-5-5"))
    cli_timeout_s: int = field(default_factory=lambda: int(os.environ.get("APDESK_CLI_TIMEOUT_S", "180")))
    cli_max_budget_usd: Decimal = field(
        default_factory=lambda: Decimal(os.environ.get("APDESK_CLI_MAX_BUDGET_USD", "0.50"))
    )

    @property
    def effective_mode(self) -> str:
        """live: requested AND a key is present. claude-cli: requested AND the CLI is on PATH. Else offline."""
        if self.mode == "live" and os.environ.get("ANTHROPIC_API_KEY"):
            return "live"
        if self.mode == "claude-cli" and shutil.which("claude"):
            return "claude-cli"
        return "offline"
