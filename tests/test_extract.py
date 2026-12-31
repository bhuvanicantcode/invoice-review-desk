from datetime import date
from decimal import Decimal

from extract import _local_invoice, _parse_date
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


def test_unlabeled_letterhead_vendor_is_read_without_approved_vendor_lookup():
    text = """NORTHSTAR PARTS
INVOICE
Invoice Number: NS-401
Invoice Date: December 12, 2026
Purchase Order: PO-401
Currency: USD
Subtotal: $100.00
Shipping: $0.00
Tax: $18.00
Invoice Total: $118.00
"""
    invoice, sources, _ = _local_invoice(text)
    assert invoice.vendor == "NORTHSTAR PARTS"
    assert sources["vendor"] == FieldSource.LOCAL


def test_tax_label_with_rate_keeps_amount_only():
    text = """Supplier: Fictional Systems
Invoice Number: FS-82
Invoice Date: December 14, 2026
Subtotal: $8,000.00
Tax (18%): $1,440.00
Invoice Total: $9,440.00
"""
    invoice, sources, _ = _local_invoice(text)
    assert invoice.tax == Decimal("1440.00")
    assert sources["tax"] == FieldSource.LOCAL


def test_po_box_is_not_treated_as_purchase_order():
    text = """Fictional Components
P.O. Box 218
Invoice Number: FC-218
Invoice Date: December 15, 2026
Subtotal: $100.00
Tax: $18.00
Invoice Total: $118.00
"""
    invoice, _, notes = _local_invoice(text)
    assert invoice.po_number is None
    assert not any("purchase order label" in note.lower() for note in notes)


def test_two_column_header_maps_values_without_using_header_as_value():
    text = """Vendor                    Invoice Number             Invoice Date
Fictional Components      FC-992                     December 16, 2026
Purchase Order: PO-992
Currency: USD
Subtotal: $100.00
Tax: $18.00
Invoice Total: $118.00
"""
    invoice, sources, _ = _local_invoice(text)
    assert invoice.vendor == "Fictional Components"
    assert invoice.invoice_number == "FC-992"
    assert invoice.invoice_date == date(2026, 12, 16)
    assert sources["vendor"] == FieldSource.LOCAL
    assert sources["invoice_number"] == FieldSource.LOCAL
    assert sources["invoice_date"] == FieldSource.LOCAL


def test_inline_side_by_side_labels_extract_date_after_invoice_number():
    text = """Invoice Number: QX-731                Invoice Date: December 18, 2026
Vendor: Quartz Works
Subtotal: $300.00
Tax (6%): $18.00
Invoice Total: $318.00
"""
    invoice, sources, _ = _local_invoice(text)
    assert invoice.invoice_number == "QX-731"
    assert invoice.invoice_date == date(2026, 12, 18)
    assert sources["invoice_date"] == FieldSource.LOCAL


def test_unlabeled_vendor_stays_unreadable_for_ambiguous_or_greeting_letterhead():
    ambiguous = """NORTHWIND INDUSTRIAL
GLOBAL SUPPLY GROUP
INVOICE
Invoice Number: NW-815
Invoice Date: December 19, 2026
"""
    greeting = """Dear Accounts Payable,
Northwind Industrial
Invoice Number: NW-816
Invoice Date: December 20, 2026
"""
    sentence = """Please remit payment within 30 days
Invoice Number: NW-817
Invoice Date: December 21, 2026
"""
    short_sentence = """We ship parts worldwide
Invoice Number: NW-818
Invoice Date: December 22, 2026
"""
    ambiguous_invoice, _, _ = _local_invoice(ambiguous)
    greeting_invoice, _, _ = _local_invoice(greeting)
    sentence_invoice, _, _ = _local_invoice(sentence)
    short_sentence_invoice, _, _ = _local_invoice(short_sentence)
    assert ambiguous_invoice.vendor is None
    assert greeting_invoice.vendor is None
    assert sentence_invoice.vendor is None
    assert short_sentence_invoice.vendor is None


def test_invoice_date_is_not_confused_with_due_date():
    text = """Invoice Number: CH-911        Date: December 2, 2026        Due Date: December 15, 2026
From: Cedar Hill Components
Subtotal: $100.00
Tax: $6.00
Invoice Total: $106.00
"""
    invoice, sources, _ = _local_invoice(text)
    assert invoice.invoice_date == date(2026, 12, 2)
    assert sources["invoice_date"] == FieldSource.LOCAL


def test_vendor_in_from_column_is_read_without_label_text_leak():
    text = """From: Cedar Hill Components        Invoice Number: CH-912
Invoice Date: December 22, 2026
Subtotal: $100.00
Tax: $6.00
Invoice Total: $106.00
"""
    invoice, sources, _ = _local_invoice(text)
    assert invoice.vendor == "Cedar Hill Components"
    assert invoice.invoice_number == "CH-912"
    assert sources["vendor"] == FieldSource.LOCAL


def test_vendor_under_from_header_ignores_bill_to_column():
    text = """From:                         Bill To:
Cedar Hill Components         Kestrel Market
Invoice Number: CH-915
Date: December 25, 2026
Subtotal: $100.00
Tax: $6.00
Invoice Total: $106.00
"""
    invoice, sources, _ = _local_invoice(text)
    assert invoice.vendor == "Cedar Hill Components"
    assert sources["vendor"] == FieldSource.LOCAL


def test_igst_amount_is_the_tax_total():
    text = """Supplier: Cedar Hill Components
Invoice Number: CH-913
Invoice Date: December 23, 2026
Currency: INR
Subtotal: ₹10,000.00
IGST @ 18%: ₹1,800.00
Invoice Total: ₹11,800.00
"""
    invoice, sources, _ = _local_invoice(text)
    assert invoice.tax == Decimal("1800.00")
    assert invoice.currency == "INR"
    assert sources["tax"] == FieldSource.LOCAL


def test_cgst_and_sgst_are_summed_into_tax():
    text = """Supplier: Cedar Hill Components
Invoice Number: CH-914
Invoice Date: December 24, 2026
Currency: INR
Subtotal: ₹10,000.00
CGST @ 9%: ₹900.00
SGST @ 9%: ₹900.00
Invoice Total: ₹11,800.00
"""
    invoice, sources, _ = _local_invoice(text)
    assert invoice.tax == Decimal("1800.00")
    assert sources["tax"] == FieldSource.LOCAL


def test_no_shipping_line_defaults_to_zero_but_illegible_line_does_not():
    no_shipping, sources, _ = _local_invoice("Subtotal: 10.00\nTax: 1.00\nTotal: 11.00")
    illegible, _, _ = _local_invoice("Subtotal: 10.00\nShipping:\nTax: 1.00\nTotal: 11.00")
    assert no_shipping.shipping == Decimal("0")
    assert sources["shipping"] == FieldSource.DEFAULT
    assert illegible.shipping is None


def test_ambiguous_date_stays_unreadable():
    assert _parse_date("03/12/2026") is None


def test_extraction_result_is_local_only():
    result = ExtractionResult(invoice=Invoice())
    assert not hasattr(result, "ai_called")
    assert not hasattr(result, "suggestions")
    assert not hasattr(result, "conflicts")


def test_negative_amounts_keep_minus_sign():
    text = """Vendor: Acme Office Supplies
Invoice Number: CN-1
Invoice Date: 2026-12-14
PO Number: PO-1001
Currency: USD
Subtotal: -$500.00
Shipping: $0.00
Tax: $-90.00
Total: -$590.00
"""
    invoice, _, _ = _local_invoice(text)
    assert invoice.subtotal == Decimal("-500.00")
    assert invoice.tax == Decimal("-90.00")
    assert invoice.total == Decimal("-590.00")


def test_comma_decimals_unreadable_while_us_thousands_work():
    from extract import _money
    assert _money("222,22") is None
    assert _money("1.234,56") is None
    assert _money("12,34") is None
    assert _money("1,234") == Decimal("1234")
    assert _money("1,234.56") == Decimal("1234.56")
    assert _money("-$1,234.56") == Decimal("-1234.56")
    assert _money("$-1,234.56") == Decimal("-1234.56")


def test_ocr_low_confidence_word_blanks_entire_vendor_line(monkeypatch):
    import io
    import pytesseract
    from PIL import Image
    from extract import _ocr_page

    buff = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(buff, format="PNG")
    fake_data = {
        "text": ["Vendor:", "Aome", "Office", "Supplies", "Total:", "$100.00"],
        "conf": ["84", "27", "9", "93", "90", "91"],
        "block_num": [1, 1, 1, 1, 2, 2],
        "par_num": [1, 1, 1, 1, 1, 1],
        "line_num": [1, 1, 1, 1, 1, 1],
    }
    monkeypatch.setattr(pytesseract, "image_to_data", lambda *args, **kwargs: fake_data)
    text, _ = _ocr_page(buff.getvalue())
    invoice, sources, _ = _local_invoice(text)
    assert invoice.vendor is None
    assert sources["vendor"] == FieldSource.UNREADABLE
    assert invoice.total == Decimal("100.00")
