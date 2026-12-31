import json
from datetime import date
from decimal import Decimal

import json

from db import connect, get_counts, get_history, get_purchase_orders, get_runs, initialize, po_balances, reset, save_run
from models import Decision, FieldSource, Invoice, PipelineRun


def test_initialize_seed_and_reset(tmp_path):
    path = tmp_path / "unit.sqlite3"
    initialize(path)
    assert len(get_purchase_orders(path)) == 3
    assert len(get_history(path)) == 2
    assert sum(get_counts(path).values()) == 0
    run = PipelineRun(filename="ok.pdf", file_hash="abc", invoice=Invoice(vendor="Acme", invoice_number="A1", invoice_date=date(2026,12,1), po_number="PO-1001", currency="USD", subtotal=Decimal("1"), shipping=Decimal("0"), tax=Decimal("0"), total=Decimal("1")), field_sources={"vendor": FieldSource.LOCAL}, decision=Decision.APPROVE)
    save_run(run, path)
    assert len(get_history(path)) == 3
    assert get_counts(path)["Approve"] == 1
    restored = get_runs(path)[0]
    assert restored.run_id == run.run_id
    assert restored.field_sources["vendor"] == FieldSource.LOCAL
    reset(path)
    assert len(get_history(path)) == 2
    assert get_counts(path)["Approve"] == 0


def test_error_run_does_not_create_history(tmp_path):
    path = tmp_path / "unit.sqlite3"
    initialize(path)
    save_run(PipelineRun(filename="bad.pdf", file_hash="", invoice=Invoice(), error="bad file"), path)
    assert len(get_history(path)) == 2
    assert get_runs(path)[0].decision is None


def test_legacy_field_source_enum_name_is_read(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    initialize(path)
    run = PipelineRun(filename="legacy.pdf", file_hash="legacy", invoice=Invoice(), field_sources={"vendor": FieldSource.LOCAL})
    save_run(run, path)
    with connect(path) as conn:
        conn.execute("UPDATE runs SET field_sources_json=? WHERE id=?", (json.dumps({"vendor": "FieldSource.LOCAL"}), run.run_id))
    assert get_runs(path)[0].field_sources["vendor"] == FieldSource.LOCAL


def test_balance_counts_only_approved_history(tmp_path):
    path = tmp_path / "unit.sqlite3"
    initialize(path)
    b = {row["number"]: row for row in po_balances(path)}
    assert b["PO-1002"]["used"] == "12000.00"
    assert b["PO-1002"]["remaining"] == "8000.00"


def test_po_balance_uses_normalized_po_identifiers(tmp_path):
    path = tmp_path / "unit.sqlite3"
    initialize(path)
    invoice = Invoice(vendor="Northwind", invoice_number="N-600", invoice_date=date(2026, 12, 10), po_number="PO 10-02", currency="USD", subtotal=Decimal("100"), shipping=Decimal("0"), tax=Decimal("18"), total=Decimal("118"))
    save_run(PipelineRun(filename="normalized.pdf", file_hash="def", invoice=invoice, decision=Decision.APPROVE), path)
    b = {row["number"]: row for row in po_balances(path)}
    assert b["PO-1002"]["used"] == "12100.00"
    assert b["PO-1002"]["remaining"] == "7900.00"


def test_balance_is_unknown_for_unknown_approved_amount(tmp_path):
    path = tmp_path / "unit.sqlite3"
    initialize(path)
    invoice = Invoice(vendor="Northwind", invoice_number="N-600", po_number="PO-1002", currency="USD", subtotal=None, shipping=None, tax=None, total=None)
    save_run(PipelineRun(filename="unknown.pdf", file_hash="ghi", invoice=invoice, decision=Decision.APPROVE), path)
    b = {row["number"]: row for row in po_balances(path)}
    assert b["PO-1002"]["used"] == "Unknown"
    assert b["PO-1002"]["remaining"] == "Unknown"


def test_old_mistral_run_still_opens(tmp_path):
    path = tmp_path / "old_run.sqlite3"
    initialize(path)
    with connect(path) as conn:
        conn.execute(
            "INSERT INTO runs(timestamp,filename,file_hash,fields_json,field_sources_json,suggestions_json,conflicts_json,checks_json,decision,reasons_json,error,ai_called,ai_status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "2026-12-30T10:00:00+00:00",
                "old.pdf",
                "deadbeef",
                json.dumps({"vendor": "Acme", "total": "100.00"}),
                json.dumps({"vendor": "AI verified", "total": "FieldSource.AI_VERIFIED"}),
                json.dumps({"invoice_number": "A-99"}),
                json.dumps(["vendor"]),
                json.dumps([{"name": "Reading conflicts", "status": "review", "reason": "Legacy check"}]),
                "Review",
                json.dumps(["Legacy reason"]),
                None,
                1,
                "Legacy status",
            ),
        )
    restored = get_runs(path)[0]
    assert restored.filename == "old.pdf"
    assert restored.field_sources["vendor"] == FieldSource.LOCAL
    assert restored.field_sources["total"] == FieldSource.LOCAL
    assert restored.decision == Decision.REVIEW
    assert restored.checks[0].name == "Reading conflicts"
