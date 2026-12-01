"""Service layer: ingest -> validate -> match -> classify -> explain/draft; approvals; outbox; export."""

from __future__ import annotations

import csv
import json
import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from apdesk.approval import Approvals
from apdesk.classify import classify
from apdesk.config import Settings
from apdesk.export.extf import NOTE, build_extf, load_client_config, load_kontierung, parse_month
from apdesk.llm import Provider, make_provider
from apdesk.matching.po_match import PoLine, load_pos, match
from apdesk.models import Invoice, LineDiff, RuleFailure
from apdesk.parsing import parse_invoice
from apdesk.redact import Redactor, reidentify
from apdesk.store import Store
from apdesk.validation.rules import validate

BATCHES = {"demo": "", "heldout": "heldout"}
ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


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
            p.chmod(0o644)  # readable by the UI container user via the private data volume
        return p.read_text(encoding="utf-8").strip()

    # ------------------------------------------------------------ ingest
    def batch_dir(self, batch: str) -> Path:
        if batch not in BATCHES:
            raise ValueError("unknown batch")
        return self.s.fixtures_dir / BATCHES[batch] if BATCHES[batch] else self.s.fixtures_dir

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
                inv = parse_invoice(f)
            except (ValueError, OSError) as exc:  # one bad file must not abort the batch
                errors.append({"file": f.name, "error": str(exc)[:300]})
                continue
            iid = inv.invoice_id or f.stem
            if not valid_id(iid):
                errors.append({"file": f.name, "error": "invoice number not usable as an id (A-Z, 0-9, . _ -)"})
                continue
            failures = validate(inv)
            diffs = [] if failures else match(inv, pos, self.s.price_tolerance_pct, self.s.qty_tolerance)
            label = classify(failures, diffs)
            sup = self._supplier_for(inv, suppliers, pos)
            new_json = inv.model_dump_json()
            old = self.store.one("SELECT invoice_json FROM invoices WHERE invoice_id = ?", (iid,))
            if old and old["invoice_json"] != new_json:
                # Content changed: any earlier human release no longer applies, and unapproved AI drafts are stale.
                self.store.audit("invoice_changed_on_reingest", None, iid, "release revoked")
                stale = self.store.all(
                    "SELECT d.id FROM drafts d JOIN exceptions e ON d.exception_id = e.id"
                    " WHERE e.invoice_id = ? AND d.status = 'draft'",
                    (iid,),
                )
                for d in stale:
                    self.store.execute("DELETE FROM drafts WHERE id = ?", (d["id"],))
                if stale:
                    self.store.execute("DELETE FROM exceptions WHERE invoice_id = ?", (iid,))
            self.store.execute(
                "INSERT INTO invoices (invoice_id, batch, label, supplier_id, invoice_json, failures_json, diffs_json)"
                " VALUES (?,?,?,?,?,?,?) ON CONFLICT(invoice_id) DO UPDATE SET batch=excluded.batch,"
                " label=excluded.label, supplier_id=excluded.supplier_id,"
                " released=CASE WHEN invoices.invoice_json = excluded.invoice_json THEN invoices.released ELSE 0 END,"
                " invoice_json=excluded.invoice_json,"
                " failures_json=excluded.failures_json, diffs_json=excluded.diffs_json",
                (
                    iid,
                    batch,
                    label,
                    sup.supplier_id if sup else "*",
                    new_json,
                    Store.dumps([x.model_dump() for x in failures]),
                    Store.dumps([x.model_dump() for x in diffs]),
                ),
            )
            if label != "clean":
                self._explain(iid, inv, failures, diffs, sup, suppliers)
            results.append(
                {
                    "invoice_id": iid,
                    "label": label,
                    "syntax": inv.syntax,
                    "failures": [x.model_dump(mode="json") for x in failures],
                    "diffs": [x.model_dump(mode="json") for x in diffs],
                }
            )
        counts = {"total": len(results)}
        for lab in ("clean", "validation_error", "po_variance"):
            counts[lab] = sum(1 for r in results if r["label"] == lab)
        self.store.audit("ingest", None, batch, Store.dumps({**counts, "file_errors": len(errors)}))
        return {"batch": batch, "counts": counts, "invoices": results, "file_errors": errors}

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
    def _explain(
        self,
        iid: str,
        inv: Invoice,
        failures: list[RuleFailure],
        diffs: list[LineDiff],
        sup: Supplier | None,
        suppliers: list[Supplier],
    ) -> None:
        exc_id, draft_id = f"EXC-{iid}", f"DR-{iid}"
        if self.store.one("SELECT id FROM exceptions WHERE id = ?", (exc_id,)):
            return  # idempotent: never regenerate or overwrite a human-edited / approved draft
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
        out = self.provider.generate(exc_id, red.text)
        mapping = dict(red.mapping)
        if sup:  # local re-identification only; values never leave the machine
            mapping.setdefault("[NAME_1]", sup.contact_name)
        # Recipient only from the client's own supplier master, never from the (supplier-controlled) invoice.
        recipient = sup.contact_email if sup else None
        self.store.execute(
            "INSERT INTO exceptions (id, invoice_id, explanation_de, redaction_preview, ai_source)"
            " VALUES (?,?,?,?,?)",
            (exc_id, iid, reidentify(out.explanation_de, mapping), red.text, out.source),
        )
        self.store.execute(
            "INSERT INTO drafts (id, exception_id, status, recipient, subject, body, updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (
                draft_id,
                exc_id,
                "draft",
                recipient,
                out.draft_subject,
                reidentify(out.draft_body, mapping),
                time.time(),
            ),
        )

    @staticmethod
    def _prompt(inv: Invoice, failures: list[RuleFailure], diffs: list[LineDiff]) -> str:
        """Facts from our own checks first; every supplier-controlled value goes inside an escaped data block."""

        def esc(v: object) -> str:
            return str(v if v is not None else "-").replace("<", "‹").replace(">", "›")

        facts = [
            f"Rechnung {esc(inv.invoice_id)}.",
            "Regelverstöße: " + (esc("; ".join(f"{f.rule_id}: {f.message}" for f in failures)) or "keine"),
            "Bestellabweichungen: "
            + (
                esc(
                    "; ".join(
                        f"Position {d.line_id} {d.kind}: bestellt {d.ordered}, berechnet {d.invoiced}, "
                        f"Abweichung {d.deviation_pct} %, Toleranz {d.tolerance}"
                        for d in diffs
                    )
                )
                or "keine"
            ),
        ]
        data = [
            f"Lieferant: {esc(inv.seller.name)}",
            f"Ansprechpartner: {esc(inv.seller.contact_name)}, E-Mail {esc(inv.seller.contact_email)}, "
            f"Telefon {esc(inv.seller.contact_phone)}",
            f"IBAN: {esc(inv.iban)}",
            f"Bestellung: {esc(inv.po_reference)}",
            f"Hinweis: {esc(inv.note)}",
            *(f"Position {esc(ln.line_id)} ({esc(ln.item_id)}): {esc(ln.description)}" for ln in inv.lines),
        ]
        nl = chr(10)
        return nl.join(facts) + nl + "<rechnungsdaten>" + nl + nl.join(data) + nl + "</rechnungsdaten>"

    # ------------------------------------------------------------ reads
    def invoices(self) -> list[dict[str, Any]]:
        return [self._invoice_view(r) for r in self.store.all("SELECT * FROM invoices ORDER BY invoice_id")]

    def invoice(self, iid: str) -> dict[str, Any]:
        row = self.store.one("SELECT * FROM invoices WHERE invoice_id = ?", (iid,))
        if not row:
            raise NotFound(iid)
        return self._invoice_view(row)

    @staticmethod
    def _invoice_view(r: dict[str, Any]) -> dict[str, Any]:
        inv = json.loads(r["invoice_json"])
        exportable = r["label"] == "clean" or bool(r["released"])
        return {
            "invoice_id": r["invoice_id"],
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
            "exception_id": None if r["label"] == "clean" else f"EXC-{r['invoice_id']}",
        }

    def exceptions(self) -> list[dict[str, Any]]:
        return [self.exception(r["id"]) for r in self.store.all("SELECT id FROM exceptions ORDER BY id")]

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
            "ai_generated": True,
            "ai_label": "KI-generiert",
            "ai_source": e["ai_source"],
            "draft": self._draft_view(d) if d else None,
        }

    @staticmethod
    def _draft_view(d: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": d["id"],
            "status": d["status"],
            "recipient": d["recipient"],
            "subject": d["subject"],
            "body": d["body"],
            "ai_generated": True,
            "ai_label": "KI-generiert",
        }

    def draft(self, draft_id: str) -> dict[str, Any]:
        d = self.store.one("SELECT * FROM drafts WHERE id = ?", (draft_id,))
        if not d:
            raise NotFound(draft_id)
        return self._draft_view(d)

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

    def approve_draft(self, draft_id: str, token: str | None) -> dict[str, Any]:
        """The ONLY transition to approved_for_send. Writes the outbox file; never sends anything."""
        d = self.draft(draft_id)
        self.approvals.consume(token, "approve_draft", draft_id)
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
            "X-AP-Desk-Content: KI-generiert, von einem Menschen geprüft und freigegeben\n"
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
        rows = self.store.all("SELECT * FROM invoices WHERE label = 'clean' OR (released = 1 AND label = 'po_variance')")
        items = [(Invoice.model_validate_json(r["invoice_json"]), r["supplier_id"]) for r in rows]
        client = load_client_config(self.s.config_dir / "extf.toml")
        kont = load_kontierung(self.s.config_dir / "kontierung.csv")
        name, data, n = build_extf(items, month, client, kont)
        self.store.audit("extf_exported", "export_extf", month, f"{name} ({n} lines; {NOTE})")
        return name, data, n


def valid_id(value: str) -> bool:
    return bool(ID_RE.match(value))


def _one_line(value: str) -> str:
    """Header values in outbox files: no CR/LF, so nothing can inject extra headers (e.g. Bcc)."""
    return " ".join(str(value).split())
