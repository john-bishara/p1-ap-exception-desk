"""Finding 11: the code relies on MCP 2.x (MCPServer) and the anthropic 2.x SDK; the pins must say so."""

from __future__ import annotations

import tomllib

from packaging.requirements import Requirement
from packaging.version import Version

from apdesk.config import REPO_ROOT


def _reqs() -> dict[str, Requirement]:
    data = tomllib.loads((REPO_ROOT / "api" / "pyproject.toml").read_text(encoding="utf-8"))
    return {Requirement(r).name: Requirement(r) for r in data["project"]["dependencies"]}


def test_mcp_pin_excludes_1x() -> None:
    spec = _reqs()["mcp"].specifier
    assert not spec.contains(Version("1.9.0")) and spec.contains(Version("2.3.0"))


def test_anthropic_pin_excludes_old_sdk() -> None:
    spec = _reqs()["anthropic"].specifier
    assert not spec.contains(Version("0.40.0")) and spec.contains(Version("2.15.0"))
