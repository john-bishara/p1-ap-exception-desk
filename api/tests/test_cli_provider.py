"""APDESK_MODE=claude-cli: the Claude Code CLI provider, tested with a fake subprocess (no CLI call)."""

from __future__ import annotations

import json
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from apdesk.config import Settings
from apdesk.desk import Desk
from apdesk.llm import SYSTEM_PROMPT, ClaudeCodeCLIProvider, ProviderError, SpendCapReached, make_provider

GOOD = {
    "explanation_de": "Erklärung mit Umlauten: Prüfung, Größe.",
    "draft_subject": "Betreff",
    "draft_body": "Text",
}


def cli_result(result: str, **over: Any) -> str:
    base: dict[str, Any] = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "stop_reason": "end_turn",
        "result": result,
        "total_cost_usd": 0.0123,
        "modelUsage": {"claude-sonnet-5-5": {"inputTokens": 10, "outputTokens": 20}},
    }
    return json.dumps(base | over, ensure_ascii=False)


class FakeRun:
    def __init__(self, stdout: str = "", returncode: int = 0, exc: Exception | None = None) -> None:
        self.stdout, self.returncode, self.exc = stdout, returncode, exc
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append((cmd, kw))
        if self.exc:
            raise self.exc
        return subprocess.CompletedProcess(
            cmd, self.returncode, self.stdout, "boom" if self.returncode else ""
        )


def provider(settings: Settings, run: FakeRun) -> ClaudeCodeCLIProvider:
    return ClaudeCodeCLIProvider(settings, runner=run, binary="claude")


def test_cli_call_is_non_interactive_without_tools_and_uses_stdin(settings: Settings) -> None:
    run = FakeRun(cli_result(json.dumps(GOOD)))
    out = provider(settings, run).generate("EXC-1", "Prompt mit Ümlaut")
    cmd, kw = run.calls[0]
    assert cmd[0] == "claude" and "-p" in cmd
    assert cmd[cmd.index("--output-format") + 1] == "json"
    assert cmd[cmd.index("--model") + 1] == settings.cli_model
    assert cmd[cmd.index("--system-prompt") + 1] == SYSTEM_PROMPT
    assert cmd[cmd.index("--tools") + 1] == ""  # no built-in tools
    assert {
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--safe-mode",
    } <= set(cmd)
    assert "Prompt mit Ümlaut" not in cmd  # the (redacted) prompt goes on stdin, not on the command line
    assert kw["input"] == "Prompt mit Ümlaut" and kw["encoding"] == "utf-8"
    assert kw["timeout"] == settings.cli_timeout_s and kw["shell"] is False
    assert Path(kw["cwd"]).name.startswith("apdesk-cli-")  # empty temp folder: no project files, no CLAUDE.md
    assert (out.explanation_de, out.source, out.ai_generated) == (
        GOOD["explanation_de"],
        "claude-code-cli",
        True,
    )
    assert out.model == "claude-sonnet-5-5"  # the model the CLI reports, not the alias asked for


@pytest.mark.parametrize(
    ("run", "match"),
    [
        (FakeRun(exc=subprocess.TimeoutExpired("claude", 1)), "timed out"),
        (FakeRun(exc=FileNotFoundError("claude")), "could not be started"),
        (FakeRun("", returncode=1), "exit code 1"),
        (FakeRun("not json"), "not JSON"),
        (FakeRun(cli_result("x", is_error=True, subtype="error_during_execution")), "reported an error"),
        (FakeRun(cli_result(json.dumps(GOOD), stop_reason="refusal")), "refusal"),
        (FakeRun(cli_result(json.dumps(GOOD), stop_reason="max_tokens")), "max_tokens"),
        (FakeRun(cli_result("Ich kann das nicht im JSON-Format beantworten.")), "expected JSON"),
    ],
    ids=[
        "timeout",
        "missing-binary",
        "exit-code",
        "bad-stdout",
        "is-error",
        "refusal",
        "max-tokens",
        "no-json",
    ],
)
def test_cli_failures_raise_provider_error(settings: Settings, run: FakeRun, match: str) -> None:
    with pytest.raises(ProviderError, match=match):
        provider(settings, run).generate("EXC-1", "p")


def test_cli_spend_is_tracked_and_capped(settings: Settings) -> None:
    settings.live_spend_cap_usd = Decimal("0.02")
    run = FakeRun(cli_result(json.dumps(GOOD)))
    p = provider(settings, run)
    p.generate("EXC-1", "p")
    p.generate("EXC-2", "p")
    assert p.spend.spent() == Decimal("0.0246")
    with pytest.raises(SpendCapReached):
        p.generate("EXC-3", "p")
    assert len(run.calls) == 2


def test_cli_failure_leaves_a_pending_explanation_not_a_template(settings: Settings) -> None:
    desk = Desk(settings, provider=provider(settings, FakeRun(exc=subprocess.TimeoutExpired("claude", 1))))
    desk.ingest("demo")
    e = desk.exception("EXC-RE-2026-1105")
    assert e["ai_status"] == "pending" and e["ai_generated"] is False and e["draft"] is None


def test_mode_falls_back_to_offline_without_the_cli(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.mode = "claude-cli"
    monkeypatch.setattr("apdesk.config.shutil.which", lambda name: None)
    assert settings.effective_mode == "offline"
    monkeypatch.setattr("apdesk.config.shutil.which", lambda name: "/usr/bin/claude")
    assert settings.effective_mode == "claude-cli"
    assert isinstance(make_provider(settings), ClaudeCodeCLIProvider)
