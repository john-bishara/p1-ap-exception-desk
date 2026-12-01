"""Record real AI outputs for the offline mode. Run: uv run --project api python -m apdesk.eval.record

Ingests the demo batch and the held-out batch with the Claude Code CLI provider (APDESK_MODE=claude-cli
semantics: the developer's own, logged-in CLI and subscription, local testing only) and writes every
explanation/draft to fixtures/llm_recordings/<exception_id>.json with {"model", "source", "recorded_at"}.

- Only invoices that need an explanation are sent (exceptions); clean invoices never reach a model.
- Prompts are redacted and logged exactly as in the desk (Desk._generate).
- Existing claude-code-cli recordings are kept and not re-requested, so a rerun only fills gaps.
- A hard cap on the number of CLI calls (default 20) bounds the run.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import date
from pathlib import Path

from apdesk.config import REPO_ROOT, Settings
from apdesk.desk import Desk
from apdesk.llm import ClaudeCodeCLIProvider, LlmOutput, Provider, RecordedProvider


class RecordingProvider:
    """Reuses model recordings that exist, asks the CLI for the rest and saves each answer as it arrives."""

    def __init__(self, inner: Provider, out_dir: Path, max_calls: int) -> None:
        self.inner, self.out_dir, self.max_calls = inner, out_dir, max_calls
        self.calls = 0
        self.recorded: list[str] = []

    def generate(self, exception_id: str, prompt: str) -> LlmOutput:
        existing = self.out_dir / f"{exception_id}.json"
        if (
            existing.is_file()
            and json.loads(existing.read_text(encoding="utf-8")).get("source") == "claude-code-cli"
        ):
            return RecordedProvider(self.out_dir).generate(exception_id, prompt)
        if self.calls >= self.max_calls:
            raise RuntimeError(f"recording cap of {self.max_calls} CLI calls reached")
        self.calls += 1
        out = self.inner.generate(exception_id, prompt)
        rec = {
            "exception_id": exception_id,
            "model": out.model,
            "source": "claude-code-cli",
            "recorded_at": date.today().isoformat(),
            "explanation_de": out.explanation_de,
            "draft_subject": out.draft_subject,
            "draft_body": out.draft_body,
        }
        self.out_dir.mkdir(parents=True, exist_ok=True)
        existing.write_text(
            json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        self.recorded.append(exception_id)
        return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--max-calls", type=int, default=20)
    args = ap.parse_args()
    fx = REPO_ROOT / "fixtures"
    with tempfile.TemporaryDirectory() as tmp:
        s = Settings()
        s.mode = "claude-cli"
        if s.effective_mode != "claude-cli":
            print("Claude Code CLI not found on PATH; nothing recorded.", file=sys.stderr)
            return 2
        s.data_dir = Path(tmp) / "data"
        s.outbox_dir = Path(tmp) / "outbox"
        rec = RecordingProvider(ClaudeCodeCLIProvider(s), fx / "llm_recordings", args.max_calls)
        desk = Desk(s, provider=rec)
        pending: list[str] = []
        for root, batch in ((fx, "demo"), (fx / "heldout", "heldout")):
            res = desk.ingest_dir(root, batch)
            pending += [r["invoice_id"] for r in res["invoices"] if r.get("ai_status") == "pending"]
            for e in res["file_errors"]:
                print(f"file error {e['file']}: {e['error']}", file=sys.stderr)
        desk.store.db.close()
    print(json.dumps({"cli_calls": rec.calls, "recorded": rec.recorded, "pending": pending}, indent=2))
    return 1 if pending else 0


if __name__ == "__main__":
    sys.exit(main())
