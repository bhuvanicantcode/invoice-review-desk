from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Callable

from db import get_history, get_purchase_orders, get_vendors, save_run
from extract import extract_pdf
from models import Decision, Invoice, PipelineRun, ProgressCallback
from rules import evaluate_invoice, normalize_identifier, suggest_purchase_orders


class PipelineError(Exception):
    """A file or infrastructure error that must not receive a decision."""


def process_pdf(
    path: str | Path,
    filename: str | None = None,
    progress: ProgressCallback | None = None,
    db_path: str | Path | None = None,
) -> PipelineRun:
    """Run extraction, deterministic checks, decision, and atomic persistence."""
    file_path = Path(path)
    display_name = filename or file_path.name
    callback = progress or (lambda _stage, _detail: None)
    try:
        callback("Read", "Opening the PDF and reading its pages.")
        if not file_path.exists() or not file_path.is_file():
            raise PipelineError("The selected file could not be found.")
        if file_path.suffix.casefold() != ".pdf":
            raise PipelineError("This file is not a PDF. Choose a PDF invoice.")
        if file_path.stat().st_size > 20 * 1024 * 1024:
            raise PipelineError("This PDF is larger than the 20 MB limit.")
        content = file_path.read_bytes()
        if not content.startswith(b"%PDF-"):
            raise PipelineError("The file does not appear to be a readable PDF.")
        digest = hashlib.sha256(content).hexdigest()
        extracted = extract_pdf(file_path, callback)
        invoice = extracted.invoice
        callback("Validate", "Checking which required invoice fields were read.")
        callback("Match PO", "Looking up the purchase order and invoice history.")
        vendors = get_vendors(db_path)
        pos = get_purchase_orders(db_path)
        history = get_history(db_path)
        callback("Check rules", "Running all supported business checks.")
        checks, decision, reasons = evaluate_invoice(invoice, vendors, pos, history, extracted.conflicts)
        if not normalize_identifier(invoice.po_number):
            suggestions = suggest_purchase_orders(invoice, pos, history, vendors)
            if suggestions:
                reasons.append("Possible purchase orders with enough remaining balance: " + ", ".join(f"{s['number']} ({s['currency']} {s['remaining']} available)" for s in suggestions) + ".")
        callback("Decide", f"Decision: {decision.value}.")
        run = PipelineRun(filename=display_name, file_hash=digest, invoice=invoice, field_sources=extracted.field_sources, suggestions=extracted.suggestions, conflicts=extracted.conflicts, checks=checks, decision=decision, reasons=reasons, ai_called=bool(getattr(extracted, "ai_called", False)), ai_status=getattr(extracted, "ai_status", None))
        return save_run(run, db_path)
    except Exception as exc:
        # Errors have no business decision and never create history.
        message = exc.user_message if isinstance(exc, PipelineError) and hasattr(exc, "user_message") else str(exc)
        if isinstance(exc, PipelineError):
            message = str(exc)
        callback("Error", message)
        try:
            raw = file_path.read_bytes() if file_path.exists() else b""
            digest = hashlib.sha256(raw).hexdigest()
        except OSError:
            digest = ""
        run = PipelineRun(filename=display_name, file_hash=digest, invoice=Invoice(), error=message)
        return save_run(run, db_path)
