"""FastAPI routes (ARCHITECTURE.md, API routes). CORS is off: the UI talks to the API through its own proxy."""

from __future__ import annotations

import hmac
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from functools import wraps
from typing import Any, Literal, ParamSpec, TypeVar

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from apdesk.approval import ACTIONS, TokenError
from apdesk.config import Settings
from apdesk.desk import Conflict, Desk, NotFound, valid_id
from apdesk.export.extf import NOTE

P = ParamSpec("P")
R = TypeVar("R")


class IngestBody(BaseModel):
    batch: Literal["demo", "heldout"]


class TokenBody(BaseModel):
    action: str = Field(max_length=40)
    target_id: str = Field(max_length=80)
    # approve_draft: SHA-256 of the draft text the UI displayed (recipient, subject, body; desk.draft_fingerprint)
    content_sha256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")


class DraftEdit(BaseModel):
    body: str = Field(max_length=20_000)
    subject: str | None = Field(default=None, max_length=300, pattern=r"^[^\r\n]*$")  # no header injection


MAX_BODY = 1_000_000

ROI_DEFAULTS = {
    "formula": "invoices_per_month × exception_rate × minutes_saved_per_exception / 60 × loaded_hourly_cost",
    "inputs": {
        "invoices_per_month": {
            "value": 100,
            "estimate": False,
            "source": "ZDH survey 2026-05-18: ~1,200 invoices/year per firm",
        },
        "exception_rate": {"value": 0.15, "estimate": True, "source": "ESTIMATE, no source"},
        "minutes_saved_per_exception": {"value": 20, "estimate": True, "source": "ESTIMATE, no source"},
        "loaded_hourly_cost": {
            "value": 45,
            "estimate": False,
            "source": "Destatis 2025 labour cost per hour worked (published 2026-04-29)",
        },
    },
    "excluded": "Avoided duplicate payments and late fees are NOT counted.",
}


def _errors(fn: Callable[P, R]) -> Callable[P, R]:
    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return fn(*args, **kwargs)
        except TokenError as exc:
            raise HTTPException(403, f"approval token rejected: {exc}") from exc
        except NotFound as exc:
            raise HTTPException(404, f"not found: {exc}") from exc
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return wrapper


def _check_id(value: str) -> str:
    if not valid_id(value):
        raise HTTPException(422, "invalid id")
    return value


def create_app(settings: Settings | None = None) -> FastAPI:
    s = settings or Settings()
    holder: dict[str, Desk] = {}

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        holder["desk"] = Desk(s)
        yield

    app = FastAPI(title="AP Exception Desk API", version="0.1.0", lifespan=lifespan)
    app.state.settings = s
    # DNS-rebinding guard: only local / compose host names are served.
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["localhost", "127.0.0.1", "[::1]", "api", *s.extra_allowed_hosts],
    )

    @app.middleware("http")
    async def body_limit(request: Request, call_next: Any) -> Any:
        if request.method in ("POST", "PUT"):
            length = request.headers.get("content-length")
            if length is None:  # chunked uploads would bypass the size check
                return JSONResponse({"detail": "Content-Length required"}, status_code=411)
            if not length.isdigit():
                return JSONResponse({"detail": "invalid Content-Length"}, status_code=400)
            if int(length) > MAX_BODY:
                return JSONResponse({"detail": "request body too large"}, status_code=413)
        return await call_next(request)

    def desk() -> Desk:
        if "desk" not in holder:
            holder["desk"] = Desk(s)
        return holder["desk"]

    @app.exception_handler(TokenError)
    async def _tok(_: Request, exc: TokenError) -> JSONResponse:
        return JSONResponse({"detail": f"approval token rejected: {exc}"}, status_code=403)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "mode": s.effective_mode}

    @app.post("/api/invoices/ingest")
    @_errors
    def ingest(body: IngestBody) -> dict[str, Any]:
        return desk().ingest(body.batch)

    @app.get("/api/file-errors")
    def file_errors() -> list[dict[str, Any]]:
        """Files from the last ingest of each batch that could not be processed (they have no invoice row)."""
        return desk().file_errors()

    @app.get("/api/invoices")
    def invoices() -> list[dict[str, Any]]:
        return desk().invoices()

    @app.get("/api/invoices/{invoice_id}")
    @_errors
    def invoice(invoice_id: str) -> dict[str, Any]:
        return desk().invoice(_check_id(invoice_id))

    @app.post("/api/invoices/{invoice_id}/release")
    @_errors
    def release(invoice_id: str, x_approval_token: str | None = Header(default=None)) -> dict[str, Any]:
        return desk().release_invoice(_check_id(invoice_id), x_approval_token)

    @app.get("/api/exceptions")
    def exceptions() -> list[dict[str, Any]]:
        return desk().exceptions()

    @app.get("/api/exceptions/{exception_id}")
    @_errors
    def exception(exception_id: str) -> dict[str, Any]:
        return desk().exception(_check_id(exception_id))

    def require_ui_secret(secret: str | None, action: str, target_id: str) -> Desk:
        """Local-demo guard, not authentication: the UI proxy adds the per-install secret for requests that
        look like same-origin browser clicks. Any process running as the same OS user can read the secret
        file or forge those headers (docs/SECURITY.md, residual risk 1)."""
        d = desk()
        if not secret or not hmac.compare_digest(secret, d.ui_secret):
            d.store.audit("ui_secret_denied", action, target_id, "missing/invalid UI secret")
            raise HTTPException(403, "only the desk UI may do this")
        return d

    @app.put("/api/drafts/{draft_id}")
    @_errors
    def edit(
        draft_id: str, body: DraftEdit, x_desk_ui_secret: str | None = Header(default=None)
    ) -> dict[str, Any]:
        d = require_ui_secret(x_desk_ui_secret, "edit_draft", draft_id)
        return d.edit_draft(_check_id(draft_id), body.body, body.subject)

    @app.post("/api/approval-tokens")
    @_errors
    def issue_token(body: TokenBody, x_desk_ui_secret: str | None = Header(default=None)) -> dict[str, Any]:
        # MCP clients and n8n do not get the secret, so they cannot mint tokens through the proxy. This keeps
        # automations behind a human click in a local demo; it does not stop a process of the same OS user.
        d = desk()
        if not x_desk_ui_secret or not hmac.compare_digest(x_desk_ui_secret, d.ui_secret):
            d.store.audit("token_issue_denied", body.action, body.target_id, "missing/invalid UI secret")
            raise HTTPException(403, "approval tokens are issued only to the desk UI")
        if body.action not in ACTIONS:
            raise ValueError("unknown action")
        _check_id(body.target_id)
        token = d.issue_token(body.action, body.target_id, body.content_sha256)
        return {"token": token, "ttl_s": s.token_ttl_s}

    @app.post("/api/drafts/{draft_id}/approve")
    @_errors
    def approve(draft_id: str, x_approval_token: str | None = Header(default=None)) -> dict[str, Any]:
        return desk().approve_draft(_check_id(draft_id), x_approval_token)

    @app.post("/api/drafts/{draft_id}/reject")
    @_errors
    def reject(draft_id: str, x_approval_token: str | None = Header(default=None)) -> dict[str, Any]:
        return desk().reject_draft(_check_id(draft_id), x_approval_token)

    @app.get("/api/outbox")
    def outbox() -> list[dict[str, Any]]:
        return desk().outbox()

    @app.get("/api/audit")
    def audit() -> list[dict[str, Any]]:
        return desk().audit_log()

    @app.get("/api/export/extf")
    @_errors
    def export(
        month: str = Query(max_length=7), x_approval_token: str | None = Header(default=None)
    ) -> Response:
        name, data, n = desk().export_extf(month, x_approval_token)
        return Response(
            content=data,
            media_type="text/csv; charset=windows-1252",
            headers={
                "Content-Disposition": f'attachment; filename="{name}"',
                "X-Booking-Lines": str(n),
                "X-Format-Note": NOTE,
            },
        )

    @app.get("/api/roi")
    def roi() -> dict[str, Any]:
        return ROI_DEFAULTS

    return app


app = create_app()
