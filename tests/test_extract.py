from datetime import date
from decimal import Decimal

from extract import _local_invoice, _parse_date, _value_in_text, _apply_ai
from models import ExtractionResult, FieldSource, Invoice


def test_extract_labeled_fields_from_text():
    text = """Example Supplier Ltd.
Vendor: Example Supplier Ltd.
Invoice Number: INV-82
Invoice Date: 2026-12-17
Purchase Order: PO-887
Currency: USD
Subtotal: $1,000.00
Shipping: $20.00
Tax: $81.60
Invoice Total: $1,101.60
"""
    invoice, sources, notes = _local_invoice(text)
    assert invoice.vendor == "Example Supplier Ltd."
    assert invoice.invoice_number == "INV-82"
    assert invoice.invoice_date == date(2026, 12, 17)
    assert invoice.po_number == "PO-887"
    assert invoice.currency == "USD"
    assert invoice.subtotal == Decimal("1000.00")
    assert invoice.shipping == Decimal("20.00")
    assert invoice.tax == Decimal("81.60")
    assert invoice.total == Decimal("1101.60")
    assert sources["total"] == FieldSource.LOCAL
    assert notes == []


def test_ambiguous_or_multiple_fields_remain_unreadable():
    text = """Vendor: Northwind
Vendor: Westwind
Invoice No: A-12
Invoice Date: 03/12/2026
Total: 100.00
"""
    invoice, sources, notes = _local_invoice(text)
    assert invoice.vendor is None
    assert invoice.invoice_date is None
    assert invoice.shipping == Decimal("0")
    assert sources["vendor"] == FieldSource.UNREADABLE
    assert sources["invoice_date"] == FieldSource.UNREADABLE
    assert any("more than one" in note.lower() for note in notes)


def test_vendor_value_after_blank_layout_lines_is_read():
    text = """INVOICE
Bill From


Example Supplier Ltd.
Invoice Number: INV-82
Invoice Date: December 17, 2026
"""
    invoice, sources, _ = _local_invoice(text)
    assert invoice.vendor == "Example Supplier Ltd."
    assert sources["vendor"] == FieldSource.LOCAL


def test_no_shipping_line_defaults_to_zero_but_illegible_line_does_not():
    no_shipping, sources, _ = _local_invoice("Subtotal: 10.00\nTax: 1.00\nTotal: 11.00")
    illegible, _, _ = _local_invoice("Subtotal: 10.00\nShipping:\nTax: 1.00\nTotal: 11.00")
    assert no_shipping.shipping == Decimal("0")
    assert sources["shipping"] == FieldSource.DEFAULT
    assert illegible.shipping is None


def test_unverified_ai_value_is_suggestion_and_never_sets_field():
    invoice = Invoice(vendor=None)
    sources = {"vendor": FieldSource.UNREADABLE}
    suggestions = {}
    conflicts = []
    updated = _apply_ai(invoice, sources, suggestions, conflicts, {"vendor": "Made Up Vendor"}, "Invoice total 25.00")
    assert updated.vendor is None
    assert suggestions["vendor"] == "Made Up Vendor"
    assert not conflicts


def test_ai_disagreement_does_not_overwrite_clear_local_value():
    invoice = Invoice(vendor="Example Supplier")
    sources = {"vendor": FieldSource.LOCAL}
    conflicts = []
    updated = _apply_ai(invoice, sources, {}, conflicts, {"vendor": "Example Vendor"}, "Vendor: Example Vendor\nVendor: Example Supplier")
    assert updated.vendor == "Example Supplier"
    assert conflicts == ["vendor"]


def test_date_and_amount_local_text_validation():
    assert _parse_date("03/12/2026") is None
    assert _value_in_text("subtotal", "100.00", "Subtotal $100.00")
    assert not _value_in_text("subtotal", "101.00", "Subtotal $100.00")


def test_extraction_records_whether_ai_was_called():
    not_called = ExtractionResult(invoice=Invoice())
    called = ExtractionResult(invoice=Invoice(), ai_called=True, ai_status="request completed")
    assert not not_called.ai_called
    assert called.ai_called
    assert called.ai_status == "request completed"
