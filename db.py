from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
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


def _vendor_name_key(value: str | None) -> str | None:
    """Comparison key used by invoice vendor matching, including legal endings."""
    from rules import normalize_vendor_name
    return normalize_vendor_name(value)


def _identifier_key(value: str | None) -> str | None:
    return normalize_identifier(value)


def _aliases_list(aliases: list[str] | tuple[str, ...] | str | None) -> list[str]:
    if aliases is None:
        return []
    if isinstance(aliases, str):
        values = aliases.replace("\r", "\n").replace(",", "\n").split("\n")
    elif isinstance(aliases, (list, tuple)):
        values = list(aliases)
    else:
        raise ValueError("Aliases must be a list of names or comma-separated text.")
    result: list[str] = []
    seen: set[str] = set()
    for item in values:
        if not isinstance(item, str):
            raise ValueError("Each vendor alias must be text.")
        alias = item.strip()
        if not alias:
            continue
        key = _vendor_name_key(alias)
        if not key:
            raise ValueError("Vendor aliases must contain letters or numbers.")
        if key not in seen:
            seen.add(key)
            result.append(alias)
    return result


def _ensure_vendor_keys_available(conn: sqlite3.Connection, keys: set[str], exclude_id: int | None = None) -> None:
    if not keys:
        raise ValueError("Vendor name must contain letters or numbers.")
    for row in conn.execute("SELECT id,name,aliases FROM vendors"):
        if row["id"] == exclude_id:
            continue
        other_keys = {_vendor_name_key(row["name"])}
        other_keys.update(_vendor_name_key(x) for x in json.loads(row["aliases"]))
        other_keys.discard(None)
        if keys & other_keys:
            raise ValueError(f"That vendor name or alias already matches {row['name']}.")


def save_vendor(name: str, aliases: list[str] | tuple[str, ...] | str | None, approved: bool, original_name: str | None = None, path: str | Path | None = None) -> Vendor:
    """Create or update a vendor record used immediately by invoice review."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Vendor name is required.")
    clean_name = name.strip()
    name_key = _vendor_name_key(clean_name)
    if not name_key:
        raise ValueError("Vendor name must contain letters or numbers.")
    if not isinstance(approved, bool):
        raise ValueError("Vendor approval must be true or false.")
    clean_aliases = _aliases_list(aliases)
    alias_keys = {_vendor_name_key(alias) for alias in clean_aliases}
    if name_key in alias_keys:
        clean_aliases = [a for a in clean_aliases if _vendor_name_key(a) != name_key]
        alias_keys.discard(name_key)
    all_keys = {name_key} | {x for x in alias_keys if x}
    initialize(path)
    with connect(path) as conn:
        current = None
        if original_name is not None:
            current = conn.execute("SELECT * FROM vendors WHERE name=? COLLATE NOCASE", (original_name.strip(),)).fetchone()
            if current is None:
                raise ValueError("The vendor being edited no longer exists. Refresh the page and try again.")
            # Keep names that appear in saved history mapped to this vendor even
            # when an admin removes an alias or renames the canonical record.
            old_match_keys = {_vendor_name_key(current["name"])}
            old_match_keys.update(_vendor_name_key(x) for x in json.loads(current["aliases"]))
            old_match_keys.discard(None)
            for history_row in conn.execute("SELECT DISTINCT vendor FROM history WHERE vendor IS NOT NULL"):
                historical_name = history_row["vendor"]
                historical_key = _vendor_name_key(historical_name)
                if historical_key in old_match_keys and historical_key != name_key and historical_key not in alias_keys:
                    clean_aliases.append(historical_name)
                    alias_keys.add(historical_key)
            all_keys = {name_key} | {x for x in alias_keys if x}
        _ensure_vendor_keys_available(conn, all_keys, current["id"] if current else None)
        if current:
            old_name = current["name"]
            old_key = _vendor_name_key(old_name)
            # Keep existing PO and history vendor names resolvable after a rename.
            if old_key != name_key and old_key and old_key not in all_keys:
                clean_aliases.append(old_name)
                all_keys.add(old_key)
                _ensure_vendor_keys_available(conn, {old_key}, current["id"])
            conn.execute("UPDATE vendors SET name=?,aliases=?,approved=? WHERE id=?", (clean_name, json.dumps(clean_aliases, ensure_ascii=False), int(approved), current["id"]))
            for po_row in conn.execute("SELECT id,vendor FROM purchase_orders").fetchall():
                if _vendor_name_key(po_row["vendor"]) == old_key:
                    conn.execute("UPDATE purchase_orders SET vendor=? WHERE id=?", (clean_name, po_row["id"]))
        else:
            conn.execute("INSERT INTO vendors(name,aliases,approved) VALUES(?,?,?)", (clean_name, json.dumps(clean_aliases, ensure_ascii=False), int(approved)))
    return Vendor(name=clean_name, aliases=clean_aliases, approved=approved)


def delete_vendor(name: str, path: str | Path | None = None) -> None:
    """Delete a vendor only when no PO or saved invoice history refers to it."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Select a vendor to delete.")
    initialize(path)
    with connect(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM vendors WHERE name=? COLLATE NOCASE", (name.strip(),)).fetchone()
        if row is None:
            raise ValueError("That vendor no longer exists. Refresh the page and try again.")
        key = _vendor_name_key(row["name"])
        if conn.execute("SELECT 1 FROM purchase_orders WHERE vendor=? COLLATE NOCASE LIMIT 1", (row["name"],)).fetchone():
            raise ValueError("This vendor is assigned to one or more purchase orders. Reassign or delete those POs first.")
        keys = {key, *(_vendor_name_key(x) for x in json.loads(row["aliases"]))}
        keys.discard(None)
        for history_row in conn.execute("SELECT vendor FROM history WHERE vendor IS NOT NULL"):
            if _vendor_name_key(history_row["vendor"]) in keys:
                raise ValueError("Saved invoice history refers to this vendor, so it cannot be deleted.")
        conn.execute("DELETE FROM vendors WHERE id=?", (row["id"],))


def _money_decimal(value: Decimal | str | int | float, label: str, *, positive: bool) -> Decimal:
    try:
        amount = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError, AttributeError):
        raise ValueError(f"{label} must be a valid amount.") from None
    if not amount.is_finite():
        raise ValueError(f"{label} must be a finite amount.")
    if amount < 0 or (positive and amount == 0):
        raise ValueError(f"{label} must be {'greater than zero' if positive else 'zero or greater'}.")
    try:
        return amount.quantize(Decimal("0.01"))
    except InvalidOperation:
        raise ValueError(f"{label} is outside the supported amount range.") from None


def save_purchase_order(number: str, vendor: str, currency: str, value: Decimal | str | int | float, shipping_allowance: Decimal | str | int | float, original_number: str | None = None, path: str | Path | None = None) -> PurchaseOrder:
    """Create or update a PO and its limits used by subsequent invoice reviews."""
    if not isinstance(number, str) or not number.strip() or not _identifier_key(number):
        raise ValueError("Purchase order number must contain letters or numbers.")
    if not isinstance(vendor, str) or not vendor.strip():
        raise ValueError("Choose a vendor for this purchase order.")
    if not isinstance(currency, str) or len(currency.strip()) != 3 or not currency.strip().isalpha():
        raise ValueError("Currency must be a three-letter code such as USD.")
    clean_number = number.strip()
    clean_currency = currency.strip().upper()
    clean_value = _money_decimal(value, "Goods value", positive=True)
    clean_shipping = _money_decimal(shipping_allowance, "Shipping allowance", positive=False)
    initialize(path)
    with connect(path) as conn:
        vendors = conn.execute("SELECT name FROM vendors").fetchall()
        vendor_key = _vendor_name_key(vendor.strip())
        canonical_vendor = next((v["name"] for v in vendors if _vendor_name_key(v["name"]) == vendor_key), None)
        if canonical_vendor is None:
            raise ValueError("Choose a vendor from the current vendor list.")
        current = None
        if original_number is not None:
            current = conn.execute("SELECT * FROM purchase_orders WHERE number=? COLLATE NOCASE", (original_number.strip(),)).fetchone()
            if current is None:
                raise ValueError("The purchase order being edited no longer exists. Refresh the page and try again.")
        number_key = _identifier_key(clean_number)
        for row in conn.execute("SELECT id,number FROM purchase_orders"):
            if current and row["id"] == current["id"]:
                continue
            if _identifier_key(row["number"]) == number_key:
                raise ValueError(f"Purchase order number already exists: {row['number']}.")
        if current and _vendor_name_key(current["vendor"]) != _vendor_name_key(canonical_vendor):
            old_po_key = _identifier_key(current["number"])
            if any(_identifier_key(h["po_number"]) == old_po_key for h in conn.execute("SELECT po_number FROM history WHERE po_number IS NOT NULL")):
                raise ValueError("This PO is referenced by saved invoice history, so its vendor cannot be changed.")
        if current and _identifier_key(current["number"]) != number_key:
            old_key = _identifier_key(current["number"])
            if any(_identifier_key(h["po_number"]) == old_key for h in conn.execute("SELECT po_number FROM history WHERE po_number IS NOT NULL")):
                raise ValueError("This PO number appears in saved history and cannot be changed. Create a new PO instead.")
        if current:
            conn.execute("UPDATE purchase_orders SET number=?,vendor=?,currency=?,value=?,shipping_allowance=? WHERE id=?", (clean_number, canonical_vendor, clean_currency, str(clean_value), str(clean_shipping), current["id"]))
        else:
            conn.execute("INSERT INTO purchase_orders(number,vendor,currency,value,shipping_allowance) VALUES(?,?,?,?,?)", (clean_number, canonical_vendor, clean_currency, str(clean_value), str(clean_shipping)))
    return PurchaseOrder(number=clean_number, vendor=canonical_vendor, currency=clean_currency, value=clean_value, shipping_allowance=clean_shipping)


def delete_purchase_order(number: str, path: str | Path | None = None) -> None:
    """Delete a PO only if no saved invoice history refers to its identifier."""
    if not isinstance(number, str) or not number.strip():
        raise ValueError("Select a purchase order to delete.")
    initialize(path)
    with connect(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT id,number FROM purchase_orders WHERE number=? COLLATE NOCASE", (number.strip(),)).fetchone()
        if row is None:
            raise ValueError("That purchase order no longer exists. Refresh the page and try again.")
        key = _identifier_key(row["number"])
        if any(_identifier_key(h["po_number"]) == key for h in conn.execute("SELECT po_number FROM history WHERE po_number IS NOT NULL")):
            raise ValueError("Saved invoice history refers to this PO, so it cannot be deleted.")
        conn.execute("DELETE FROM purchase_orders WHERE id=?", (row["id"],))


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
        cursor = conn.execute("INSERT INTO runs(timestamp,filename,file_hash,fields_json,field_sources_json,suggestions_json,conflicts_json,checks_json,decision,reasons_json,error,ai_called,ai_status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (run.timestamp.isoformat(), run.filename, run.file_hash, json.dumps(_invoice_dict(run.invoice)), json.dumps({k: (v.value if hasattr(v, "value") else str(v)) for k, v in run.field_sources.items()}), "{}", "[]", json.dumps([c.model_dump(mode="json") for c in run.checks]), run.decision.value if run.decision else None, json.dumps(run.reasons), run.error, 0, None))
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
            name = raw.removeprefix("FieldSource.")
            field_sources[key] = FieldSource[name] if name in FieldSource.__members__ else FieldSource.LOCAL
        elif raw in {item.value for item in FieldSource}:
            field_sources[key] = FieldSource(raw)
        else:
            # Keep older saved runs readable (e.g. legacy "AI verified" sources).
            field_sources[key] = FieldSource.LOCAL
    return PipelineRun(run_id=r["id"], timestamp=datetime.fromisoformat(r["timestamp"]), filename=r["filename"], file_hash=r["file_hash"], invoice=_invoice_from_json(r["fields_json"]), field_sources=field_sources, checks=checks, decision=Decision(r["decision"]) if r["decision"] else None, reasons=json.loads(r["reasons_json"]), error=r["error"])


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
