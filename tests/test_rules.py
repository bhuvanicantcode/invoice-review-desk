from datetime import date
from decimal import Decimal as D

from models import Decision, HistoryRecord, Invoice, PurchaseOrder, Vendor
from rules import evaluate_invoice, normalize_identifier, normalize_vendor_name

VENDORS = [Vendor(name="Acme Office Supplies", aliases=["Acme"]), Vendor(name="Northwind Packaging", aliases=["Northwind"]), Vendor(name="Globex IT Services", aliases=["Globex"])]
POS = [PurchaseOrder(number="PO-1001", vendor="Acme Office Supplies", currency="USD", value=D("10000"), shipping_allowance=D("200")), PurchaseOrder(number="PO-1002", vendor="Northwind Packaging", currency="USD", value=D("20000"), shipping_allowance=D("0")), PurchaseOrder(number="PO-1003", vendor="Globex IT Services", currency="USD", value=D("15000"), shipping_allowance=D("0"))]
SEED_HISTORY = [HistoryRecord(vendor="Northwind Packaging", invoice_number="N-501", invoice_date=date(2026,11,10), po_number="PO-1002", currency="USD", subtotal=D("12000"), shipping=D("0"), tax=D("2160"), total=D("14160"), decision=Decision.APPROVE), HistoryRecord(vendor="Globex IT Services", invoice_number="GX-2041", invoice_date=date(2026,11,18), po_number="PO-1003", currency="USD", subtotal=D("5000"), shipping=D("0"), tax=D("900"), total=D("5900"), decision=Decision.APPROVE)]


def nw(subtotal: str, invoice_no="N-502"):
    s = D(subtotal)
    return Invoice(vendor="Northwind", invoice_number=invoice_no, invoice_date=date(2026,12,2), po_number="PO 1002", currency="USD", subtotal=s, shipping=D("0"), tax=s*D(".18"), total=s*D("1.18"))


def by_name(checks, name):
    return next(c for c in checks if c.name == name)


def test_identifier_normalization_and_empty_values():
    assert normalize_identifier(" P.O. - 10_01 ") == "po1001"
    assert normalize_identifier("  !!! ") is None
    assert normalize_identifier(None) is None


def test_legal_endings_are_ignored_for_approved_vendor_matching():
    expected = {
        "Acme Office Supplies Ltd.",
        "Acme Office Supplies Limited",
        "Acme Office Supplies Inc.",
        "Acme Office Supplies LLC",
        "Acme Office Supplies Pvt. Ltd.",
    }
    for vendor_name in expected:
        invoice = Invoice(vendor=vendor_name, invoice_number="A-800", invoice_date=date(2026, 12, 12), po_number="PO-1001", currency="USD", subtotal=D("100"), shipping=D("0"), tax=D("18"), total=D("118"))
        checks, _, _ = evaluate_invoice(invoice, VENDORS, POS, [])
        assert by_name(checks, "Vendor").status == "pass", vendor_name
    assert normalize_vendor_name("Acme Office Supplies Pvt Ltd") == normalize_vendor_name("Acme Office Supplies")
    assert normalize_vendor_name("Ltd Acme Office Supplies") != normalize_vendor_name("Acme Office Supplies")


def test_legal_endings_are_ignored_for_exact_duplicate():
    prior = HistoryRecord(vendor="Acme Office Supplies Ltd.", invoice_number="A-801", total=D("118"), decision=Decision.REVIEW)
    invoice = Invoice(vendor="Acme Office Supplies Inc.", invoice_number="A-801", invoice_date=date(2026, 12, 12), po_number="PO-1001", currency="USD", subtotal=D("100"), shipping=D("0"), tax=D("18"), total=D("118"))
    checks, decision, _ = evaluate_invoice(invoice, VENDORS, POS, [prior])
    assert by_name(checks, "Exact duplicate").status == "reject"
    assert decision == Decision.REJECT


def test_legal_endings_are_ignored_for_revised_invoice():
    prior = HistoryRecord(vendor="Northwind Packaging Pvt. Ltd.", invoice_number="N-801", total=D("118"), decision=Decision.APPROVE)
    invoice = Invoice(vendor="Northwind Packaging LLC", invoice_number="N-801", invoice_date=date(2026, 12, 12), po_number="PO-1002", currency="USD", subtotal=D("100"), shipping=D("0"), tax=D("19"), total=D("119"))
    checks, decision, _ = evaluate_invoice(invoice, VENDORS, POS, [prior])
    assert by_name(checks, "Revised invoice").status == "review"
    assert decision == Decision.REVIEW


def test_legal_endings_are_ignored_for_possible_duplicate():
    prior = HistoryRecord(vendor="Globex IT Services Limited", invoice_number="GX-800", invoice_date=date(2026, 11, 18), po_number="PO-1003", currency="USD", subtotal=D("5000"), shipping=D("0"), tax=D("900"), total=D("5900"), decision=Decision.REVIEW)
    invoice = Invoice(vendor="Globex IT Services Pvt. Ltd.", invoice_number="GX-801", invoice_date=date(2026, 11, 18), po_number="PO-1003", currency="USD", subtotal=D("5000"), shipping=D("0"), tax=D("900"), total=D("5900"))
    checks, decision, _ = evaluate_invoice(invoice, VENDORS, POS, [prior])
    assert by_name(checks, "Possible duplicate").status == "review"
    assert decision == Decision.REVIEW


def test_northwind_exact_po_limit_passes():
    checks, decision, _ = evaluate_invoice(nw("8400.00"), VENDORS, POS, SEED_HISTORY)
    assert by_name(checks, "PO amount").status == "pass"
    assert "20400.00" in by_name(checks, "PO amount").reason
    assert decision == Decision.APPROVE


def test_northwind_one_cent_over_limit_reviews():
    checks, decision, _ = evaluate_invoice(nw("8400.01"), VENDORS, POS, SEED_HISTORY)
    assert by_name(checks, "PO amount").status == "review"
    assert "20400.01" in by_name(checks, "PO amount").reason
    assert decision == Decision.REVIEW


def test_sample_split_po_amount_reviews():
    checks, decision, _ = evaluate_invoice(nw("9000"), VENDORS, POS, SEED_HISTORY)
    assert by_name(checks, "PO amount").status == "review"
    assert "21000" in by_name(checks, "PO amount").reason
    assert decision == Decision.REVIEW


def test_alias_and_punctuation_match():
    i = Invoice(vendor="A.C.M.E!", invoice_number="A-300", invoice_date=date(2026,12,1), po_number="po 1001", currency="USD", subtotal=D("8000"), shipping=D("200"), tax=D("1440"), total=D("9640"))
    checks, decision, _ = evaluate_invoice(i, VENDORS, POS, [])
    assert by_name(checks, "Vendor").status == "pass"
    assert by_name(checks, "PO match").status == "pass"
    assert decision == Decision.APPROVE


def test_exact_duplicate_rejects_and_revision_reviews():
    i = Invoice(vendor="Globex", invoice_number="GX 2041", invoice_date=date(2026,11,18), po_number="PO-1003", currency="USD", subtotal=D("5000"), shipping=D("0"), tax=D("900"), total=D("5900"))
    checks, decision, _ = evaluate_invoice(i, VENDORS, POS, SEED_HISTORY)
    assert by_name(checks, "Exact duplicate").status == "reject"
    assert decision == Decision.REJECT
    i.total = D("6000")
    checks, decision, _ = evaluate_invoice(i, VENDORS, POS, SEED_HISTORY)
    assert by_name(checks, "Revised invoice").status == "review"
    assert decision == Decision.REVIEW


def test_disguised_duplicate_is_possible_duplicate_review():
    i = Invoice(vendor="Globex", invoice_number="GX-2041-A", invoice_date=date(2026,11,18), po_number="PO-1003", currency="USD", subtotal=D("5000"), shipping=D("0"), tax=D("900"), total=D("5900"))
    checks, decision, _ = evaluate_invoice(i, VENDORS, POS, SEED_HISTORY)
    assert by_name(checks, "Exact duplicate").status == "pass"
    assert by_name(checks, "Possible duplicate").status == "review"
    assert decision == Decision.REVIEW


def test_unreadable_values_are_unresolved_not_reject():
    i = Invoice(vendor=None, invoice_number=None, invoice_date=None, po_number=None, currency=None, subtotal=None, shipping=None, tax=None, total=None)
    checks, decision, _ = evaluate_invoice(i, VENDORS, POS, SEED_HISTORY)
    assert by_name(checks, "Vendor").status == "unresolved"
    assert by_name(checks, "Exact duplicate").status == "unresolved"
    assert by_name(checks, "PO amount").status == "unresolved"
    assert decision == Decision.REVIEW


def test_unapproved_vendor_rejects():
    i = Invoice(vendor="Initech", invoice_number="I-77", invoice_date=date(2026,12,3), po_number=None, currency="USD", subtotal=D("700"), shipping=D("0"), tax=D("126"), total=D("826"))
    checks, decision, _ = evaluate_invoice(i, VENDORS, POS, [])
    assert by_name(checks, "Vendor").status == "reject"
    assert decision == Decision.REJECT


def test_shipping_over_allowance_reviews_and_negative_values_review():
    i = Invoice(vendor="Acme", invoice_number="A-301", invoice_date=date(2026,12,4), po_number="PO-1001", currency="USD", subtotal=D("100"), shipping=D("200.01"), tax=D("0"), total=D("300.01"))
    checks, decision, _ = evaluate_invoice(i, VENDORS, POS, [])
    assert by_name(checks, "Shipping").status == "review"
    i.shipping = D("0"); i.subtotal = D("-1"); i.total = D("0"); i.tax = D("1")
    checks, decision, _ = evaluate_invoice(i, VENDORS, POS, [])
    assert by_name(checks, "Negative values").status == "review"
    assert decision == Decision.REVIEW


def test_reading_conflicts_review():
    i = Invoice(vendor="Acme", invoice_number="A-301", invoice_date=date(2026,12,4), po_number="PO-1001", currency="USD", subtotal=D("100"), shipping=D("0"), tax=D("0"), total=D("100"))
    checks, decision, _ = evaluate_invoice(i, VENDORS, POS, [], ["total"])
    assert by_name(checks, "Reading conflicts").status == "review"
    assert decision == Decision.REVIEW


def test_missing_currency_leaves_po_consumption_unresolved():
    i = nw("100")
    i.currency = None
    checks, _, _ = evaluate_invoice(i, VENDORS, POS, SEED_HISTORY)
    assert by_name(checks, "PO amount").status == "unresolved"
    assert by_name(checks, "Shipping").status == "unresolved"


def test_unknown_approved_po_history_amount_is_unresolved():
    history = SEED_HISTORY + [HistoryRecord(vendor="Northwind", invoice_number="N-500", invoice_date=date(2026,11,1), po_number="PO-1002", currency="USD", subtotal=None, shipping=D("0"), tax=None, total=None, decision=Decision.APPROVE)]
    checks, _, _ = evaluate_invoice(nw("100"), VENDORS, POS, history)
    assert by_name(checks, "PO amount").status == "unresolved"


def test_readable_unapproved_vendor_still_checks_duplicates():
    prior = HistoryRecord(vendor="Initech", invoice_number="I-77", invoice_date=date(2026, 12, 3), po_number=None, currency="USD", subtotal=D("700"), shipping=D("0"), tax=D("126"), total=D("826"), decision=Decision.REVIEW)
    rejected = HistoryRecord(vendor="Initech", invoice_number="I-88", invoice_date=date(2026, 12, 3), po_number=None, currency="USD", subtotal=D("700"), shipping=D("0"), tax=D("126"), total=D("826"), decision=Decision.REJECT)
    invoice = Invoice(vendor="Initech", invoice_number="I-77", invoice_date=date(2026, 12, 3), currency="USD", subtotal=D("700"), shipping=D("0"), tax=D("126"), total=D("826"))
    checks, decision, _ = evaluate_invoice(invoice, VENDORS, POS, [prior, rejected])
    assert by_name(checks, "Vendor").status == "reject"
    assert by_name(checks, "Exact duplicate").status == "reject"
    assert decision == Decision.REJECT


def test_reject_history_is_ignored_by_duplicate_checks():
    rejected = HistoryRecord(vendor="Initech", invoice_number="I-88", invoice_date=date(2026, 12, 3), total=D("826"), decision=Decision.REJECT)
    invoice = Invoice(vendor="Initech", invoice_number="I-99", invoice_date=date(2026, 12, 3), subtotal=D("700"), shipping=D("0"), tax=D("126"), total=D("826"))
    checks, _, _ = evaluate_invoice(invoice, VENDORS, POS, [rejected])
    assert by_name(checks, "Exact duplicate").status == "pass"
    assert by_name(checks, "Revised invoice").status == "pass"
    assert by_name(checks, "Possible duplicate").status == "pass"


def test_possible_duplicate_unresolved_without_po_or_date():
    invoice = Invoice(vendor="Acme", invoice_number="A-500", currency="USD", subtotal=D("250"), shipping=D("10"), tax=D("23.40"), total=D("283.40"))
    checks, decision, _ = evaluate_invoice(invoice, VENDORS, POS, [])
    assert by_name(checks, "Possible duplicate").status == "unresolved"
    assert decision == Decision.REVIEW


def test_mismatched_invoice_or_history_currency_leaves_consumption_unresolved():
    invoice = nw("100")
    invoice.currency = "EUR"
    checks, _, _ = evaluate_invoice(invoice, VENDORS, POS, SEED_HISTORY)
    assert by_name(checks, "PO amount").status == "unresolved"
    assert by_name(checks, "Shipping").status == "unresolved"
    invoice = nw("100")
    wrong_currency = HistoryRecord(vendor="Northwind", invoice_number="N-500", invoice_date=date(2026, 11, 1), po_number="PO-1002", currency="EUR", subtotal=D("100"), shipping=D("1"), tax=D("18"), total=D("119"), decision=Decision.APPROVE)
    checks, _, _ = evaluate_invoice(invoice, VENDORS, POS, SEED_HISTORY + [wrong_currency])
    assert by_name(checks, "PO amount").status == "unresolved"
    assert by_name(checks, "Shipping").status == "unresolved"


def test_duplicate_checks_are_unresolved_when_relevant_history_fields_are_missing():
    invoice = Invoice(vendor="Acme", invoice_number="A-300", invoice_date=date(2026, 12, 1), po_number="PO-1001", currency="USD", subtotal=D("8000"), shipping=D("200"), tax=D("1440"), total=D("9640"))
    prior = HistoryRecord(vendor="Acme Office Supplies", invoice_number="A-300", total=None, decision=Decision.APPROVE)
    checks, _, _ = evaluate_invoice(invoice, VENDORS, POS, [prior])
    assert by_name(checks, "Exact duplicate").status == "unresolved"
    assert by_name(checks, "Revised invoice").status == "unresolved"


def test_duplicate_checks_are_unresolved_when_history_identifiers_and_amount_are_all_missing():
    invoice = Invoice(vendor="Acme", invoice_number="A-300", invoice_date=date(2026, 12, 1), po_number="PO-1001", currency="USD", subtotal=D("8000"), shipping=D("200"), tax=D("1440"), total=D("9640"))
    prior = HistoryRecord(vendor="Acme Office Supplies", po_number="PO-1001", decision=Decision.APPROVE)
    checks, _, _ = evaluate_invoice(invoice, VENDORS, POS, [prior])
    assert by_name(checks, "Exact duplicate").status == "unresolved"
    assert by_name(checks, "Revised invoice").status == "unresolved"
    assert by_name(checks, "Possible duplicate").status == "unresolved"


def test_possible_duplicate_is_unresolved_when_history_total_is_missing():
    invoice = Invoice(vendor="Acme", invoice_number="A-300", invoice_date=date(2026, 12, 1), po_number="PO-1001", currency="USD", subtotal=D("8000"), shipping=D("200"), tax=D("1440"), total=D("9640"))
    prior = HistoryRecord(vendor="Acme Office Supplies", invoice_number="A-299", po_number="PO-1001", decision=Decision.APPROVE)
    checks, _, _ = evaluate_invoice(invoice, VENDORS, POS, [prior])
    assert by_name(checks, "Possible duplicate").status == "unresolved"
