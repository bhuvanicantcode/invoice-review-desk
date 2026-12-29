from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Iterator

from models import Decision, FieldSource, HistoryRecord, Invoice, PipelineRun, PurchaseOrder, RuleCheck, Vendor
from rules import normalize_identifier

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "data" / "invoice_demo.sqlite3"
SEED_PATH = ROOT / "data" / "seed.json"


def _db_path(path: str | Path | None = None) -> Path:
    p = Path(path or os.environ.get("INVOICE_DB_PATH", DEFAULT_DB))
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


@contextmanager
def connect(path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(_db_path(path), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript('''
    CREATE TABLE IF NOT EXISTS vendors (id INTEGER PRIMARY KEY, name TEXT NOT NULL, aliases TEXT NOT NULL, approved INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS purchase_orders (id INTEGER PRIMARY KEY, number TEXT NOT NULL, vendor TEXT NOT NULL, currency TEXT NOT NULL, value TEXT NOT NULL, shipping_allowance TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY, vendor TEXT, invoice_number TEXT, invoice_date TEXT, po_number TEXT, currency TEXT, subtotal TEXT, shipping TEXT, tax TEXT, total TEXT, decision TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, filename TEXT NOT NULL, file_hash TEXT NOT NULL, fields_json TEXT NOT NULL, field_sources_json TEXT NOT NULL, suggestions_json TEXT NOT NULL, conflicts_json TEXT NOT NULL, checks_json TEXT NOT NULL, decision TEXT, reasons_json TEXT NOT NULL, error TEXT, ai_called INTEGER NOT NULL DEFAULT 0, ai_status TEXT);
    CREATE INDEX IF NOT EXISTS idx_history_vendor_number ON history(vendor, invoice_number);
    CREATE INDEX IF NOT EXISTS idx_history_po ON history(po_number);
    CREATE INDEX IF NOT EXISTS idx_runs_timestamp ON runs(timestamp DESC);
    ''')


def _decimal(value: str | None) -> Decimal | None:
    return Decimal(value) if value is not None else None


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _invoice_dict(invoice: Invoice) -> dict:
    d = invoice.model_dump(mode="json")
    return d


def _history_data(invoice: Invoice) -> tuple:
    return (invoice.vendor, invoice.invoice_number, invoice.invoice_date.isoformat() if invoice.invoice_date else None, invoice.po_number, invoice.currency, str(invoice.subtotal) if invoice.subtotal is not None else None, str(invoice.shipping) if invoice.shipping is not None else None, str(invoice.tax) if invoice.tax is not None else None, str(invoice.total) if invoice.total is not None else None)


def seed(conn: sqlite3.Connection, seed_path: str | Path = SEED_PATH) -> None:
    data = json.loads(Path(seed_path).read_text(encoding="utf-8"))
    conn.executemany("INSERT INTO vendors(name,aliases,approved) VALUES(?,?,?)", [(v["name"], json.dumps(v.get("aliases", [])), int(v.get("approved", True))) for v in data["vendors"]])
    conn.executemany("INSERT INTO purchase_orders(number,vendor,currency,value,shipping_allowance) VALUES(?,?,?,?,?)", [(p["number"], p["vendor"], p["currency"], str(p["value"]), str(p["shipping_allowance"])) for p in data["purchase_orders"]])
    for h in data.get("history", []):
        vals = (h.get("vendor"), h.get("invoice_number"), h.get("invoice_date"), h.get("po_number"), h.get("currency"), h.get("subtotal"), h.get("shipping"), h.get("tax"), h.get("total"), h["decision"])
        conn.execute("INSERT INTO history(vendor,invoice_number,invoice_date,po_number,currency,subtotal,shipping,tax,total,decision) VALUES(?,?,?,?,?,?,?,?,?,?)", vals)


def initialize(path: str | Path | None = None) -> None:
    with connect(path) as conn:
        create_schema(conn)
        if conn.execute("SELECT COUNT(*) FROM vendors").fetchone()[0] == 0:
            seed(conn)


def reset(path: str | Path | None = None) -> None:
    with connect(path) as conn:
        conn.executescript("DROP TABLE IF EXISTS runs; DROP TABLE IF EXISTS history; DROP TABLE IF EXISTS purchase_orders; DROP TABLE IF EXISTS vendors;")
        create_schema(conn)
        seed(conn)


def get_vendors(path: str | Path | None = None) -> list[Vendor]:
    initialize(path)
    with connect(path) as conn:
        return [Vendor(name=r["name"], aliases=json.loads(r["aliases"]), approved=bool(r["approved"])) for r in conn.execute("SELECT * FROM vendors ORDER BY name")]


def get_purchase_orders(path: str | Path | None = None) -> list[PurchaseOrder]:
    initialize(path)
    with connect(path) as conn:
        return [PurchaseOrder(number=r["number"], vendor=r["vendor"], currency=r["currency"], value=Decimal(r["value"]), shipping_allowance=Decimal(r["shipping_allowance"])) for r in conn.execute("SELECT * FROM purchase_orders ORDER BY number")]


def get_history(path: str | Path | None = None, include_decisions: set[str] | None = None) -> list[HistoryRecord]:
    initialize(path)
    with connect(path) as conn:
        rows = conn.execute("SELECT * FROM history ORDER BY id").fetchall()
    result = [HistoryRecord(vendor=r["vendor"], invoice_number=r["invoice_number"], invoice_date=_date(r["invoice_date"]), po_number=r["po_number"], currency=r["currency"], subtotal=_decimal(r["subtotal"]), shipping=_decimal(r["shipping"]), tax=_decimal(r["tax"]), total=_decimal(r["total"]), decision=Decision(r["decision"])) for r in rows]
    return [h for h in result if h.decision.value in include_decisions] if include_decisions else result


def save_run(run: PipelineRun, path: str | Path | None = None) -> PipelineRun:
    """Save a run and, when decided, its history atomically."""
    with connect(path) as conn:
        create_schema(conn)
        cursor = conn.execute("INSERT INTO runs(timestamp,filename,file_hash,fields_json,field_sources_json,suggestions_json,conflicts_json,checks_json,decision,reasons_json,error,ai_called,ai_status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (run.timestamp.isoformat(), run.filename, run.file_hash, json.dumps(_invoice_dict(run.invoice)), json.dumps({k: (v.value if hasattr(v, "value") else str(v)) for k, v in run.field_sources.items()}), json.dumps(run.suggestions, default=str), json.dumps(run.conflicts), json.dumps([c.model_dump(mode="json") for c in run.checks]), run.decision.value if run.decision else None, json.dumps(run.reasons), run.error, int(run.ai_called), run.ai_status))
        run_id = int(cursor.lastrowid)
        if run.error is None and run.decision is not None:
            conn.execute("INSERT INTO history(vendor,invoice_number,invoice_date,po_number,currency,subtotal,shipping,tax,total,decision) VALUES(?,?,?,?,?,?,?,?,?,?)", (*_history_data(run.invoice), run.decision.value))
    run.run_id = run_id
    return run


def _invoice_from_json(raw: str) -> Invoice:
    return Invoice.model_validate(json.loads(raw))


def _run_from_row(r: sqlite3.Row) -> PipelineRun:
    checks = [RuleCheck.model_validate(c) for c in json.loads(r["checks_json"])]
    field_sources = {}
    for key, raw in json.loads(r["field_sources_json"]).items():
        if isinstance(raw, str) and raw.startswith("FieldSource."):
            field_sources[key] = FieldSource[raw.removeprefix("FieldSource.")]
        else:
            field_sources[key] = FieldSource(raw)
    return PipelineRun(run_id=r["id"], timestamp=datetime.fromisoformat(r["timestamp"]), filename=r["filename"], file_hash=r["file_hash"], invoice=_invoice_from_json(r["fields_json"]), field_sources=field_sources, suggestions=json.loads(r["suggestions_json"]), conflicts=json.loads(r["conflicts_json"]), checks=checks, decision=Decision(r["decision"]) if r["decision"] else None, reasons=json.loads(r["reasons_json"]), error=r["error"], ai_called=bool(r["ai_called"]), ai_status=r["ai_status"])


def get_runs(path: str | Path | None = None, decision: str | None = None, limit: int | None = None) -> list[PipelineRun]:
    initialize(path)
    query = "SELECT * FROM runs"
    args = []
    if decision and decision != "All":
        query += " WHERE decision=?"; args.append(decision)
    query += " ORDER BY timestamp DESC"
    if limit:
        query += " LIMIT ?"; args.append(limit)
    with connect(path) as conn:
        return [_run_from_row(r) for r in conn.execute(query, args)]


def get_counts(path: str | Path | None = None) -> dict[str, int]:
    initialize(path)
    counts = {d.value: 0 for d in Decision}
    with connect(path) as conn:
        for r in conn.execute("SELECT decision,COUNT(*) AS n FROM runs GROUP BY decision"):
            if r["decision"] in counts: counts[r["decision"]] = r["n"]
    return counts


def po_balances(path: str | Path | None = None) -> list[dict[str, str]]:
    pos, hist = get_purchase_orders(path), get_history(path, {Decision.APPROVE.value})
    balances = []
    for po in pos:
        po_history = [h for h in hist if normalize_identifier(h.po_number) == normalize_identifier(po.number)]
        goods_unknown = any(h.subtotal is None or not h.currency or h.currency.casefold() != po.currency.casefold() for h in po_history)
        shipping_unknown = any(h.shipping is None or not h.currency or h.currency.casefold() != po.currency.casefold() for h in po_history)
        goods_rows = [h for h in po_history if h.subtotal is not None and h.currency and h.currency.casefold() == po.currency.casefold()]
        shipping_rows = [h for h in po_history if h.shipping is not None and h.currency and h.currency.casefold() == po.currency.casefold()]
        used = sum((h.subtotal or Decimal("0")) for h in goods_rows)
        ship = sum((h.shipping or Decimal("0")) for h in shipping_rows)
        balances.append({"number": po.number, "vendor": po.vendor, "currency": po.currency, "value": str(po.value), "used": "Unknown" if goods_unknown else str(used), "remaining": "Unknown" if goods_unknown else str(po.value-used), "shipping_allowance": str(po.shipping_allowance), "shipping_used": "Unknown" if shipping_unknown else str(ship), "shipping_remaining": "Unknown" if shipping_unknown else str(po.shipping_allowance-ship)})
    return balances
