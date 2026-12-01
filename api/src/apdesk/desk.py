"""Service layer: ingest -> validate -> match -> classify -> explain/draft; approvals; outbox; export."""

from __future__ import annotations

import csv
import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from apdesk.approval import Approvals
from apdesk.classify import classify
from apdesk.config import Settings
from apdesk.export.extf import (
    NOTE,
    build_extf,
    export_hold_reason,
    load_client_config,
    load_kontierung,
    parse_month,
)
from apdesk.llm import LlmOutput, Provider, make_provider
from apdesk.matching.po_match import PoLine, load_pos, match
from apdesk.models import Invoice, LineDiff, RuleFailure
from apdesk.parsing import parse_invoice
from apdesk.redact import Redactor, reidentify
from apdesk.store import Store
from apdesk.validation.rules import validate

BATCHES = {"demo": "", "heldout": "heldout"}
ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
UNSAFE_ID_CHARS = re.compile(r"[^A-Za-z0-9_.-]+")


PENDING = "pending"  # ai_source of an exception whose AI step failed; retried on the next ingest


@dataclass(frozen=True)
class _AiResult:
    redacted_prompt: str
    mapping: dict[str, str]
    recipient: str | None
    out: LlmOutput | None
    error: str | None


class NotFound(LookupError):
    pass


class Conflict(RuntimeError):
    pass


@dataclass(frozen=True)
class Supplier:
    supplier_id: str
    name: str
    vat_id: str
    iban: str
    contact_name: str
    contact_email: str
    contact_phone: str


def load_suppliers(path: Path) -> list[Supplier]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        return [Supplier(**{k: (v or "").strip() for k, v in r.items()}) for r in csv.DictReader(fh)]


class Desk:
    def __init__(self, settings: Settings, provider: Provider | None = None) -> None:
        self.s = settings
        self.store = Store(settings.data_dir / "apdesk.db")
        self.approvals = Approvals(self.store, settings.token_ttl_s)
        self.provider = provider or make_provider(settings)
        self.ui_secret = self._ui_secret()

    def _ui_secret(self) -> str:
        """Per-install secret shared only with the UI proxy (file in the private data dir, never in git/images)."""
        p = self.s.data_dir / "ui_secret"
        if not p.is_file():
            p.write_text(secrets.token_urlsafe(32), encoding="utf-8")
            p.chmod(0o600)  # owner only; in compose the UI container runs as the same uid (10001)
        return p.read_text(encoding="utf-8").strip()

    # ------------------------------------------------------------ ingest
    def batch_dir(self, batch: str) -> Path:
        if batch not in BATCHES:
            raise ValueError("unknown batch")
        return self.s.fixtures_dir / BATCHES[batch]  # "" keeps the fixtures root itself

    def ingest(self, batch: str) -> dict[str, Any]:
        return self.ingest_dir(self.batch_dir(batch), batch)

    def ingest_dir(self, root: Path, batch: str) -> dict[str, Any]:
        """Ingest a fixture-layout folder (invoices/, purchase_orders.csv, suppliers.csv)."""
        pos = load_pos(root / "purchase_orders.csv")
        suppliers = load_suppliers(root / "suppliers.csv")
        files = sorted((root / "invoices").glob("*.xml")) + sorted((root / "invoices" / "pdf").glob("*.json"))
        results = []
        errors: list[dict[str, str]] = []
        for f in files:
            try:
                results.append(self._ingest_one(f, batch, pos, suppliers))
            except Exception as exc:  # noqa: BLE001 - one bad file (parse, rules, AI step) must not abort the batch
                errors.append({"file": f.name, "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
        labels = ("clean", "validation_error", "po_variance")
        counts = {"total": len(results)} | {
            lab: sum(1 for r in results if r["label"] == lab) for lab in labels
        }
        self.store.audit("ingest", None, batch, Store.dumps({**counts, "file_errors": len(errors)}))
        # Kept for the UI: these files have no invoice row, so they would otherwise be invisible.
        self.store.execute("DELETE FROM file_errors WHERE batch = ?", (batch,))
        for e in errors:
            self.store.execute(
                "INSERT INTO file_errors (batch, file, error, ts) VALUES (?,?,?,?)",
                (batch, e["file"], e["error"], time.time()),
            )
        return {"batch": batch, "counts": counts, "invoices": results, "file_errors": errors}

    def file_errors(self) -> list[dict[str, Any]]:
        return self.store.all("SELECT batch, file, error, ts FROM file_errors ORDER BY batch, file")

    def _ingest_one(
        self, f: Path, batch: str, pos: dict[str, list[PoLine]], suppliers: list[Supplier]
    ) -> dict[str, Any]:
        inv = parse_invoice(f)
        number = inv.invoice_id or f.stem  # BT-1 is data; the row key below is a surrogate
        failures = validate(inv)
        sup = self._supplier_for(inv, suppliers, pos)
        supplier_key = sup.supplier_id if sup else "*"
        iid = self._key_for(number, inv, f.name, supplier_key)
        old = self.store.one("SELECT rowid AS seq, invoice_json FROM invoices WHERE invoice_id = ?", (iid,))
        before_seq = old["seq"] if old else None  # "earlier" = rows first ingested before this one
        gross = str(inv.tax_inclusive) if inv.tax_inclusive is not None else None
        diffs: list[LineDiff] = []
        if not failures:
            prior = self._po_ledger(inv.po_reference, iid, before_seq)
            diffs = match(inv, pos, self.s.price_tolerance_pct, self.s.qty_tolerance, prior)
            diffs += self._identity_checks(inv, sup, pos)
            diffs += self._duplicate_check(iid, number, supplier_key, inv, gross, before_seq)
        label = classify(failures, diffs)
        new_json = inv.model_dump_json()
        changed = bool(old and old["invoice_json"] != new_json)
        exc_id = f"EXC-{iid}"
        ai: _AiResult | None = None
        if label != "clean":
            existing = (
                None
                if changed
                else self.store.one("SELECT ai_source FROM exceptions WHERE id = ?", (exc_id,))
            )
            # Idempotent: never regenerate a stored explanation (the draft may be human-edited or approved);
            # a pending one (earlier AI failure) is retried.
            if existing is None or existing["ai_source"] == PENDING:
                ai = self._generate(exc_id, inv, failures, diffs, sup, suppliers)
        # The AI call is done; all writes for this invoice now commit together or not at all.
        with self.store.transaction():
            if changed:
                self._retire_exception(iid)
            self.store.execute(
                "INSERT INTO invoices (invoice_id, batch, label, supplier_id, invoice_json, failures_json,"
                " diffs_json, invoice_number, po_reference, gross)"
                " VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(invoice_id) DO UPDATE SET batch=excluded.batch,"
                " label=excluded.label, supplier_id=excluded.supplier_id,"
                " released=CASE WHEN invoices.invoice_json = excluded.invoice_json THEN invoices.released ELSE 0 END,"
                " invoice_json=excluded.invoice_json,"
                " failures_json=excluded.failures_json, diffs_json=excluded.diffs_json,"
                " invoice_number=excluded.invoice_number, po_reference=excluded.po_reference, gross=excluded.gross",
                (
                    iid,
                    batch,
                    label,
                    supplier_key,
                    new_json,
                    Store.dumps([x.model_dump() for x in failures]),
                    Store.dumps([x.model_dump() for x in diffs]),
                    number,
                    inv.po_reference,
                    gross,
                ),
            )
            if ai is not None:
                self._write_ai(iid, ai)
        ai_status = None
        if label != "clean":
            row = self.store.one("SELECT ai_source FROM exceptions WHERE id = ?", (exc_id,))
            ai_status = "pending" if row and row["ai_source"] == PENDING else "done"
        return {
            "invoice_id": iid,
            "invoice_number": number,
            "label": label,
            "ai_status": ai_status,
            "syntax": inv.syntax,
            "failures": [x.model_dump(mode="json") for x in failures],
            "diffs": [x.model_dump(mode="json") for x in diffs],
        }

    def _key_for(self, number: str, inv: Invoice, source_file: str, supplier_key: str) -> str:
        """Surrogate row key. BT-1 itself when it is URL/file safe and not taken by another document.

        Numbers like "RE/2026/1101" or "2026 0815" become a safe slug plus a short hash. A second document
        with the same number (another file, or another supplier) gets its own row, so the duplicate
        check can see both. The same file always maps to the same key (idempotent re-ingest).
        """
        ident = supplier_key if supplier_key != "*" else (inv.seller.vat_id or inv.seller.name or "?")
        suffix = hashlib.sha256(f"{ident}|{number}|{source_file}".encode()).hexdigest()[:8]
        base = UNSAFE_ID_CHARS.sub("-", number).strip("-.")[:50] or "INV"
        if base != number:
            return f"{base}-{suffix}"
        row = self.store.one("SELECT invoice_json FROM invoices WHERE invoice_id = ?", (base,))
        if row is None or json.loads(row["invoice_json"]).get("source_file") == source_file:
            return base
        return f"{base}-{suffix}"

    def _earlier_rows(
        self, column: str, value: str, key: str, before_seq: int | None
    ) -> list[dict[str, Any]]:
        assert column in ("po_reference", "invoice_number")
        rows = self.store.all(
            f"SELECT rowid AS seq, * FROM invoices WHERE {column} = ? AND invoice_id <> ?",  # noqa: S608
            (value, key),
        )
        return [r for r in rows if before_seq is None or r["seq"] < before_seq]

    def _po_ledger(self, po_ref: str | None, key: str, before_seq: int | None) -> dict[str, Decimal]:
        """Quantity per item already billed on this PO by earlier invoices (the PO ledger).

        Counted: earlier commercial invoices (380) that passed validation and are not flagged as duplicates.
        """
        if not po_ref:
            return {}
        out: dict[str, Decimal] = {}
        for r in self._earlier_rows("po_reference", po_ref, key, before_seq):
            if r["label"] == "validation_error":
                continue
            if any(d["kind"] == "duplicate" for d in json.loads(r["diffs_json"])):
                continue
            other = Invoice.model_validate_json(r["invoice_json"])
            if other.type_code not in (None, "380"):
                continue
            for ln in other.lines:
                if ln.item_id and ln.quantity is not None:
                    out[ln.item_id] = out.get(ln.item_id, Decimal(0)) + ln.quantity
        return out

    def _duplicate_check(
        self,
        key: str,
        number: str,
        supplier_key: str,
        inv: Invoice,
        gross: str | None,
        before_seq: int | None,
    ) -> list[LineDiff]:
        """Same supplier, same invoice number (BT-1) and same gross amount (BT-112) as an earlier document."""
        for r in self._earlier_rows("invoice_number", number, key, before_seq):
            if r["supplier_id"] != supplier_key or r["gross"] != gross:
                continue
            if supplier_key == "*":  # unknown supplier: compare the seller as written on the invoice
                seller = json.loads(r["invoice_json"])["seller"]
                if (seller.get("vat_id"), seller.get("name")) != (inv.seller.vat_id, inv.seller.name):
                    continue
            return [
                LineDiff(
                    line_id="-",
                    item_id=None,
                    po_number=inv.po_reference or "-",
                    po_line_no=None,
                    kind="duplicate",
                    ordered=None,
                    invoiced=inv.tax_inclusive,
                    deviation_pct=None,
                    tolerance="Mögliche Doppelrechnung: gleiche Nummer, gleicher Lieferant und Betrag "
                    f"wie {r['invoice_id']}",
                )
            ]
        return []

    def _identity_checks(
        self, inv: Invoice, sup: Supplier | None, pos: dict[str, list[PoLine]]
    ) -> list[LineDiff]:
        """Who is billing and where the money goes, against the supplier master data.

        - the seller must be in the supplier master (else nothing is known about payee or account);
        - the seller VAT ID must be the master's VAT ID;
        - the PO must belong to that supplier;
        - the payee IBAN must be the master-data IBAN.
        """
        po_ref = inv.po_reference or "-"

        def diff(kind: str, text: str) -> LineDiff:
            return LineDiff(
                line_id="-",
                item_id=None,
                po_number=po_ref,
                po_line_no=None,
                kind=kind,  # type: ignore[arg-type]
                ordered=None,
                invoiced=None,
                deviation_pct=None,
                tolerance=text,
            )

        if sup is None:
            return [
                diff(
                    "unknown_supplier",
                    "Lieferant nicht in den Stammdaten (USt-IdNr. und Bestellung unbekannt)",
                )
            ]
        out: list[LineDiff] = []
        norm = lambda s: s.replace(" ", "").upper()  # noqa: E731
        if inv.seller.vat_id and sup.vat_id and norm(inv.seller.vat_id) != norm(sup.vat_id):
            out.append(
                diff("supplier", f"USt-IdNr. der Rechnung weicht von den Stammdaten von {sup.supplier_id} ab")
            )
        if inv.po_reference and pos.get(inv.po_reference):
            po_sup = pos[inv.po_reference][0].supplier_id
            if po_sup != sup.supplier_id:
                out.append(diff("supplier", f"Bestellung gehört zu {po_sup}, Rechnung von {sup.supplier_id}"))
        if sup.iban and inv.iban and norm(inv.iban) != norm(sup.iban):
            out.append(diff("iban", "IBAN weicht von den Lieferanten-Stammdaten ab"))
        return out

    def _retire_exception(self, iid: str) -> None:
        """Content changed on re-ingest: the earlier release no longer applies; old AI output is retired.

        Approved drafts stay in the outbox history under a versioned id; open or rejected ones are deleted,
        so a fresh explanation and draft are generated for the new content.
        """
        self.store.audit("invoice_changed_on_reingest", None, iid, "release revoked, exception retired")
        suffix = f"-v{int(time.time() * 1000)}"
        for d in self.store.all(
            "SELECT d.id, d.status FROM drafts d JOIN exceptions e ON d.exception_id = e.id WHERE e.invoice_id = ?",
            (iid,),
        ):
            if d["status"] == "approved_for_send":
                self.store.execute(
                    "UPDATE drafts SET id = ?, exception_id = exception_id || ? WHERE id = ?",
                    (d["id"] + suffix, suffix, d["id"]),
                )
            else:
                self.store.execute("DELETE FROM drafts WHERE id = ?", (d["id"],))
        self.store.execute(
            "UPDATE exceptions SET id = id || ?, retired = 1 WHERE invoice_id = ? AND retired = 0",
            (suffix, iid),
        )

    @staticmethod
    def _supplier_for(
        inv: Invoice, suppliers: list[Supplier], pos: dict[str, list[PoLine]]
    ) -> Supplier | None:
        for s in suppliers:
            if inv.seller.vat_id and s.vat_id == inv.seller.vat_id:
                return s
        if inv.po_reference and pos.get(inv.po_reference):
            sid = pos[inv.po_reference][0].supplier_id
            return next((s for s in suppliers if s.supplier_id == sid), None)
        return None

    # ------------------------------------------------------------ AI explanation + draft
    def _generate(
        self,
        exc_id: str,
        inv: Invoice,
        failures: list[RuleFailure],
        diffs: list[LineDiff],
        sup: Supplier | None,
        suppliers: list[Supplier],
    ) -> _AiResult:
        """Redact, log, call the provider. Never raises: a failed AI step becomes a pending explanation."""
        prompt = self._prompt(inv, failures, diffs)
        names = [s.contact_name for s in suppliers] + [x for x in (inv.seller.contact_name,) if x]
        # Known values are masked literally whatever their format (e.g. non-IBAN account ids, odd phone styles).
        literals = {
            "IBAN": [x for x in [inv.iban, *(s.iban for s in suppliers)] if x],
            "EMAIL": [x for x in [inv.seller.contact_email, *(s.contact_email for s in suppliers)] if x],
            "PHONE": [x for x in [inv.seller.contact_phone, *(s.contact_phone for s in suppliers)] if x],
        }
        red = Redactor(names, literals).redact(prompt)
        # Log the REDACTED request before any lookup or API call (offline and live alike).
        self.s.data_dir.mkdir(parents=True, exist_ok=True)
        with (self.s.data_dir / "llm_requests.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(
                json.dumps(
                    {
                        "ts": time.time(),
                        "mode": self.s.effective_mode,
                        "exception_id": exc_id,
                        "prompt": red.text,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
        mapping = dict(red.mapping)
        if sup:  # local re-identification only; values never leave the machine
            mapping.setdefault("[NAME_1]", sup.contact_name)
        # Recipient only from the client's own supplier master, never from the (supplier-controlled) invoice.
        recipient = sup.contact_email if sup else None
        try:
            out: LlmOutput | None = self.provider.generate(exc_id, red.text)
            error = None
        except Exception as exc:  # noqa: BLE001 - provider, CLI, network or parsing failure
            out, error = None, f"{type(exc).__name__}: {str(exc)[:200]}"
            self.store.audit("ai_step_failed", None, exc_id, error)
        return _AiResult(red.text, mapping, recipient, out, error)

    def _write_ai(self, iid: str, ai: _AiResult) -> None:
        """Store the explanation and draft, or a pending marker that the next ingest retries."""
        exc_id, draft_id = f"EXC-{iid}", f"DR-{iid}"
        self.store.execute("DELETE FROM exceptions WHERE id = ? AND ai_source = ?", (exc_id, PENDING))
        out = ai.out
        if out is None:
            self.store.execute(
                "INSERT INTO exceptions (id, invoice_id, explanation_de, redaction_preview, ai_source)"
                " VALUES (?,?,?,?,?)",
                (
                    exc_id,
                    iid,
                    "Erklärung ausstehend: der KI-Schritt ist fehlgeschlagen "
                    f"({ai.error}). Er wird beim nächsten Einlesen wiederholt. "
                    "Die Prüfergebnisse oben gelten unabhängig davon.",
                    ai.redacted_prompt,
                    PENDING,
                ),
            )
            return
        self.store.execute(
            "INSERT INTO exceptions (id, invoice_id, explanation_de, redaction_preview, ai_source, ai_generated,"
            " model) VALUES (?,?,?,?,?,?,?)",
            (
                exc_id,
                iid,
                reidentify(out.explanation_de, ai.mapping),
                ai.redacted_prompt,
                out.source,
                int(out.ai_generated),
                out.model,
            ),
        )
        self.store.execute(
            "INSERT INTO drafts (id, exception_id, status, recipient, subject, body, updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (
                draft_id,
                exc_id,
                "draft",
                ai.recipient,
                _one_line(reidentify(out.draft_subject, ai.mapping)),
                reidentify(out.draft_body, ai.mapping),
                time.time(),
            ),
        )

    @staticmethod
    def _prompt(inv: Invoice, failures: list[RuleFailure], diffs: list[LineDiff]) -> str:
        """Facts from our own checks first; every supplier-controlled value goes inside an escaped data block."""

        def esc(v: object) -> str:
            return str(v if v is not None else "-").replace("<", "‹").replace(">", "›")

        # Outside the block: only values this desk controls (rule IDs from RULES, diff kinds, counts).
        facts = [
            f"Rechnung {esc(inv.invoice_id)}.",
            "Regelverstöße: " + (", ".join(sorted({f.rule_id for f in failures})) or "keine"),
            "Bestellabweichungen: " + (", ".join(sorted({d.kind for d in diffs})) or "keine"),
            "Details zu Regeln und Abweichungen stehen im Datenblock.",
        ]
        data = [
            *(f"Regel {f.rule_id}: {esc(f.message)}" for f in failures),
            *(
                f"Abweichung Position {esc(d.line_id)} {d.kind}: bestellt {esc(d.ordered)}, berechnet "
                f"{esc(d.invoiced)}, Abweichung {esc(d.deviation_pct)} %, Toleranz {esc(d.tolerance)}"
                for d in diffs
            ),
            f"Lieferant: {esc(inv.seller.name)}",
            f"Ansprechpartner: {esc(inv.seller.contact_name)}, E-Mail {esc(inv.seller.contact_email)}, "
            f"Telefon {esc(inv.seller.contact_phone)}",
            f"IBAN: {esc(inv.iban)}",
            f"Bestellung: {esc(inv.po_reference)}",
            f"Hinweis: {esc(inv.note)}",
            *(f"Position {esc(ln.line_id)} ({esc(ln.item_id)}): {esc(ln.description)}" for ln in inv.lines),
        ]
        return "\n".join([*facts, "<rechnungsdaten>", *data, "</rechnungsdaten>"])

    # ------------------------------------------------------------ reads
    def invoices(self) -> list[dict[str, Any]]:
        return [self._invoice_view(r) for r in self.store.all("SELECT * FROM invoices ORDER BY invoice_id")]

    def invoice(self, iid: str) -> dict[str, Any]:
        row = self.store.one("SELECT * FROM invoices WHERE invoice_id = ?", (iid,))
        if not row:
            raise NotFound(iid)
        return self._invoice_view(row)

    def _invoice_view(self, r: dict[str, Any]) -> dict[str, Any]:
        inv = json.loads(r["invoice_json"])
        hold = self._hold_reason(r)
        exportable = hold is None
        return {
            "invoice_id": r["invoice_id"],
            "invoice_number": r.get("invoice_number") or inv["invoice_id"],
            "batch": r["batch"],
            "label": r["label"],
            "supplier_id": r["supplier_id"],
            "syntax": inv["syntax"],
            "seller_name": inv["seller"]["name"],
            "issue_date": inv["issue_date"],
            "due_date": inv["due_date"],
            "po_reference": inv["po_reference"],
            "currency": inv["currency"],
            "tax_exclusive": inv["tax_exclusive"],
            "tax_total": inv["tax_total"],
            "payable": inv["payable"],
            "lines": inv["lines"],
            "failures": json.loads(r["failures_json"]),
            "diffs": json.loads(r["diffs_json"]),
            "released": bool(r["released"]),
            "export_status": "exportable" if exportable else "held: not exported",
            "export_hold_reason": hold,
            "exception_id": None if r["label"] == "clean" else f"EXC-{r['invoice_id']}",
        }

    def _hold_reason(self, r: dict[str, Any]) -> str | None:
        """One rule for the view and the export: label/release first, then what the EXTF writer can book."""
        if r["label"] == "validation_error":
            return "Formfehler: korrigierte Rechnung anfordern"
        if r["label"] == "po_variance" and not r["released"]:
            return "Abweichung: erst nach Klärung oder Freigabe"
        client = load_client_config(self.s.config_dir / "extf.toml")
        return export_hold_reason(Invoice.model_validate_json(r["invoice_json"]), client)

    def exceptions(self) -> list[dict[str, Any]]:
        rows = self.store.all("SELECT id FROM exceptions WHERE retired = 0 ORDER BY id")
        return [self.exception(r["id"]) for r in rows]

    def exception(self, exc_id: str) -> dict[str, Any]:
        e = self.store.one("SELECT * FROM exceptions WHERE id = ?", (exc_id,))
        if not e:
            raise NotFound(exc_id)
        d = self.store.one("SELECT * FROM drafts WHERE exception_id = ?", (exc_id,))
        inv = self.invoice(e["invoice_id"])
        return {
            "id": e["id"],
            "invoice_id": e["invoice_id"],
            "label": inv["label"],
            "seller_name": inv["seller_name"],
            "failures": inv["failures"],
            "diffs": inv["diffs"],
            "export_status": inv["export_status"],
            "explanation_de": e["explanation_de"],
            "redaction_preview": e["redaction_preview"],
            "ai_generated": bool(e["ai_generated"]),
            "ai_label": ai_label(bool(e["ai_generated"]), e["ai_source"]),
            "ai_source": e["ai_source"],
            "ai_model": e["model"],
            "ai_status": "pending" if e["ai_source"] == PENDING else "done",
            "draft": self._draft_view(d, bool(e["ai_generated"]), e["ai_source"]) if d else None,
        }

    @staticmethod
    def _draft_view(d: dict[str, Any], ai_generated: bool, ai_source: str) -> dict[str, Any]:
        return {
            "id": d["id"],
            "status": d["status"],
            "recipient": d["recipient"],
            "subject": d["subject"],
            "body": d["body"],
            "ai_generated": ai_generated,
            "ai_label": ai_label(ai_generated, ai_source),
        }

    def draft(self, draft_id: str) -> dict[str, Any]:
        d = self.store.one(
            "SELECT d.*, e.ai_generated AS e_ai, e.ai_source AS e_src FROM drafts d"
            " LEFT JOIN exceptions e ON e.id = d.exception_id WHERE d.id = ?",
            (draft_id,),
        )
        if not d:
            raise NotFound(draft_id)
        return self._draft_view(d, bool(d["e_ai"]), d["e_src"] or "")

    # ------------------------------------------------------------ human actions
    def edit_draft(self, draft_id: str, body: str, subject: str | None) -> dict[str, Any]:
        d = self.draft(draft_id)
        if d["status"] != "draft":
            raise Conflict("only drafts in status 'draft' can be edited")
        self.store.execute(
            "UPDATE drafts SET body = ?, subject = COALESCE(?, subject), updated_at = ? WHERE id = ?",
            (body, subject, time.time(), draft_id),
        )
        self.store.audit("draft_edited", None, draft_id)
        return self.draft(draft_id)

    @staticmethod
    def _draft_fingerprint(d: dict[str, Any]) -> str:
        return draft_fingerprint(d["recipient"], d["subject"], d["body"])

    def issue_token(self, action: str, target_id: str, content_sha256: str | None = None) -> str:
        """Issue a human-approval token.

        An approve token needs `content_sha256`: the hash of the recipient, subject and body the UI DISPLAYED
        when the human clicked (see draft_fingerprint). If the stored draft differs (edited by anything else
        in between), no token is issued; the token is then bound to that text, so a later edit voids it too.
        """
        fingerprint = ""
        if action == "approve_draft":
            if not content_sha256:
                raise ValueError("content_sha256 of the displayed draft is required for approve_draft")
            fingerprint = self._draft_fingerprint(self.draft(target_id))
            if not hmac.compare_digest(fingerprint, content_sha256.lower()):
                self.store.audit(
                    "token_issue_denied", action, target_id, "draft differs from the displayed text"
                )
                raise Conflict("the draft changed after it was displayed; reload it and review again")
        return self.approvals.issue(action, target_id, fingerprint)

    def approve_draft(self, draft_id: str, token: str | None) -> dict[str, Any]:
        """The ONLY transition to approved_for_send. Writes the outbox file; never sends anything."""
        d = self.draft(draft_id)
        self.approvals.consume(token, "approve_draft", draft_id, self._draft_fingerprint(d))
        if d["status"] != "draft":
            raise Conflict(f"draft is {d['status']}")
        self.store.execute(
            "UPDATE drafts SET status = 'approved_for_send', updated_at = ? WHERE id = ?",
            (time.time(), draft_id),
        )
        self.s.outbox_dir.mkdir(parents=True, exist_ok=True)
        out = self.s.outbox_dir / f"{draft_id}.eml.txt"
        out.write_text(
            "X-AP-Desk-Status: approved_for_send - NOT SENT. A human must send this from their own mail client.\n"
            f"X-AP-Desk-Content: {d['ai_label']}, von einem Menschen geprüft und freigegeben\n"
            f"To: {_one_line(d['recipient'] or '(Empfänger manuell eintragen)')}\n"
            f"Subject: {_one_line(d['subject'])}\n\n{d['body']}\n",
            encoding="utf-8",
        )
        self.store.audit("draft_approved", "approve_draft", draft_id, out.name)
        return self.draft(draft_id)

    def reject_draft(self, draft_id: str, token: str | None) -> dict[str, Any]:
        d = self.draft(draft_id)
        self.approvals.consume(token, "reject_draft", draft_id)
        if d["status"] != "draft":
            raise Conflict(f"draft is {d['status']}")
        self.store.execute(
            "UPDATE drafts SET status = 'rejected', updated_at = ? WHERE id = ?", (time.time(), draft_id)
        )
        self.store.audit("draft_rejected", "reject_draft", draft_id)
        return self.draft(draft_id)

    def release_invoice(self, iid: str, token: str | None) -> dict[str, Any]:
        inv = self.invoice(iid)
        self.approvals.consume(token, "release_invoice", iid)
        if inv["label"] != "po_variance":
            raise Conflict(
                "only PO-variance invoices can be released; validation errors need a corrected invoice"
            )
        self.store.execute("UPDATE invoices SET released = 1 WHERE invoice_id = ?", (iid,))
        self.store.audit("invoice_released", "release_invoice", iid)
        return self.invoice(iid)

    def outbox(self) -> list[dict[str, Any]]:
        rows = self.store.all("SELECT * FROM drafts WHERE status = 'approved_for_send' ORDER BY updated_at")
        return [
            {
                "draft_id": r["id"],
                "file": f"{r['id']}.eml.txt",
                "recipient": r["recipient"],
                "subject": r["subject"],
                "sent": False,
                "note": "nothing was sent",
            }
            for r in rows
        ]

    def audit_log(self) -> list[dict[str, Any]]:
        return self.store.all("SELECT * FROM audit ORDER BY id")

    def export_extf(self, month: str, token: str | None) -> tuple[str, bytes, int]:
        parse_month(month)
        self.approvals.consume(token, "export_extf", month)
        # Same rule as the view's export_status (finding: the view must not promise what the export skips).
        rows = [r for r in self.store.all("SELECT * FROM invoices") if self._hold_reason(r) is None]
        items = [(Invoice.model_validate_json(r["invoice_json"]), r["supplier_id"]) for r in rows]
        client = load_client_config(self.s.config_dir / "extf.toml")
        kont = load_kontierung(self.s.config_dir / "kontierung.csv")
        name, data, n = build_extf(items, month, client, kont)
        self.store.audit("extf_exported", "export_extf", month, f"{name} ({n} lines; {NOTE})")
        return name, data, n


def draft_fingerprint(recipient: str | None, subject: str, body: str) -> str:
    """SHA-256 over "<recipient or ''>\n<subject>\n<body>" (UTF-8). ui/lib/fingerprint.ts computes the same."""
    return hashlib.sha256(f"{recipient or ''}\n{subject}\n{body}".encode()).hexdigest()


def ai_label(ai_generated: bool, ai_source: str) -> str:
    """EU AI Act Art. 50 label: only text a model produced is called KI-generiert."""
    if ai_generated:
        return "KI-generiert"
    if ai_source == PENDING:
        return "KI-Erklärung ausstehend"
    return "Textvorlage (nicht KI-generiert)"


def valid_id(value: str) -> bool:
    return bool(ID_RE.match(value))


def _one_line(value: str) -> str:
    """Header values in outbox files: no CR/LF, so nothing can inject extra headers (e.g. Bcc)."""
    return " ".join(str(value).split())
