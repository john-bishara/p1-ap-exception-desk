"""Held-out evaluation. Run: uv run --project api python -m apdesk.eval.run"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def run_eval(batch_dir: Path, kosit_dir: Path | None, out_path: Path | None) -> dict[str, Any]:
    raise NotImplementedError
