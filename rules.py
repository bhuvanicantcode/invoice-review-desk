from __future__ import annotations

import re
from decimal import Decimal
from typing import Iterable

from models import CheckStatus, Decision, HistoryRecord, Invoice, PurchaseOrder, RuleCheck, Vendor

CENT = Decimal("0.01")


def normalize_identifier(value: str | None) -> str | None:
    """Case and punctuation insensitive comparison key; empty keys are missing."""
    if value is None:
        return None
    key = "".join(ch.casefold() for ch in value if ch.isalnum())
    return key or None


def normalize_vendor_name(value: str | None) -> str | None:
    """Normalize a vendor while ignoring terminal legal-entity endings."""
    if value is None:
        return None
    tokens = re.findall(r"[^\W_]+", value.casefold(), flags=re.UNICODE)
    while tokens:
        if len(tokens) >= 2 and tokens[-2:] == ["pvt", "ltd"]:
            del tokens[-2:]
        elif tokens[-1] in {"ltd", "limited", "inc", "llc"}:
            tokens.pop()
        else:
            break
    key = "".join(tokens)
    return key or None


def _check(name: str, status: CheckStatus, reason: str) -> RuleCheck:
    return RuleCheck(name=name, status=status, reason=reason)


def _vendor_matches(invoice_vendor: str | None, vendor: Vendor) -> bool:
    target = normalize_vendor_name(invoice_vendor)
    return bool(target and target in {k for k in (normalize_vendor_name(vendor.name), *(normalize_vendor_name(a) for a in vendor.aliases)) if k})


def _find_vendor(invoice_vendor: str | None, vendors: Iterable[Vendor]) -> Vendor | None:
    if not normalize_vendor_name(invoice_vendor):
        return None
    return next((v for v in vendors if _vendor_matches(invoice_vendor, v)), None)


def _vendor_key(value: str | None, vendors: list[Vendor]) -> str | None:
    """Canonicalize aliases when known and otherwise compare readable raw names."""
    matched = _find_vendor(value, vendors)
    return normalize_vendor_name(matched.name if matched else value)


def _find_po(po_number: str | None, purchase_orders: Iterable[PurchaseOrder]) -> PurchaseOrder | None:
    key = normalize_identifier(po_number)
    return next((po for po in purchase_orders if key and normalize_identifier(po.number) == key), None)


def evaluate_invoice(
    invoice: Invoice,
    vendors: list[Vendor],
    purchase_orders: list[PurchaseOrder],
    history: list[HistoryRecord],
    reading_conflicts: list[str] | None = None,
) -> tuple[list[RuleCheck], Decision, list[str]]:
    """Evaluate all supported checks using only Python business rules."""
    checks: list[RuleCheck] = []
    conflicts = reading_conflicts or []

    required_ok = all((normalize_identifier(invoice.vendor), normalize_identifier(invoice.invoice_number), invoice.invoice_date, invoice.total is not None))
    if required_ok:
        checks.append(_check("Required fields", CheckStatus.PASS, "Vendor, invoice number, date, and total are readable."))
    else:
        missing = []
        if not normalize_identifier(invoice.vendor): missing.append("vendor")
        if not normalize_identifier(invoice.invoice_number): missing.append("invoice number")
        if invoice.invoice_date is None: missing.append("invoice date")
        if invoice.total is None: missing.append("total")
        checks.append(_check("Required fields", CheckStatus.REVIEW, "Unreadable or missing: " + ", ".join(missing) + "."))

    totals_known = invoice.subtotal is not None and invoice.shipping is not None and invoice.tax is not None and invoice.total is not None
    items_mismatch = invoice.subtotal is not None and bool(invoice.line_items) and abs(sum(invoice.line_items, Decimal("0")) - invoice.subtotal) > CENT
    if totals_known:
        expected = invoice.subtotal + invoice.shipping + invoice.tax
        if abs(expected - invoice.total) <= CENT:
            reason = f"Subtotal {invoice.subtotal} + shipping {invoice.shipping} + tax {invoice.tax} = {expected}; total is {invoice.total} (within 0.01)."
            checks.append(_check("Arithmetic", CheckStatus.PASS, reason))
        else:
            reason = f"Subtotal {invoice.subtotal} + shipping {invoice.shipping} + tax {invoice.tax} = {expected}, but total is {invoice.total}."
            checks.append(_check("Arithmetic", CheckStatus.REVIEW, reason))
        if invoice.line_items:
            items_sum = sum(invoice.line_items, Decimal("0"))
            if abs(items_sum - invoice.subtotal) > CENT:
                checks[-1] = _check("Arithmetic", CheckStatus.REVIEW, checks[-1].reason + f" Line items sum to {items_sum}, not subtotal {invoice.subtotal}.")
            else:
                checks[-1] = _check("Arithmetic", checks[-1].status, checks[-1].reason + f" Line items sum to {items_sum}.")
    elif items_mismatch:
        items_sum = sum(invoice.line_items, Decimal("0"))
        checks.append(_check("Arithmetic", CheckStatus.REVIEW, f"Line items sum to {items_sum}, not subtotal {invoice.subtotal}; the invoice total equation is unresolved because another amount is unreadable."))
    else:
        checks.append(_check("Arithmetic", CheckStatus.UNRESOLVED, "Subtotal, shipping, tax, or total is unreadable, so the invoice total equation cannot be checked."))

    matched_vendor = _find_vendor(invoice.vendor, vendors)
    if matched_vendor is None and normalize_identifier(invoice.vendor) is None:
        checks.append(_check("Vendor", CheckStatus.UNRESOLVED, "Vendor name is unreadable, so approval cannot be checked."))
    elif matched_vendor and matched_vendor.approved:
        checks.append(_check("Vendor", CheckStatus.PASS, f"{invoice.vendor} matches approved vendor {matched_vendor.name}."))
    elif matched_vendor:
        checks.append(_check("Vendor", CheckStatus.REJECT, f"{matched_vendor.name} is not on the approved vendor list."))
    else:
        checks.append(_check("Vendor", CheckStatus.REJECT, f"{invoice.vendor} is not on the approved vendor list."))

    po = _find_po(invoice.po_number, purchase_orders)
    if normalize_identifier(invoice.po_number) is None:
        checks.append(_check("PO match", CheckStatus.REVIEW, "No readable PO number was found."))
    elif po is None:
        checks.append(_check("PO match", CheckStatus.REVIEW, f"PO {invoice.po_number} was not found."))
    else:
        po_vendor = _find_vendor(po.vendor, vendors)
        vendor_agrees = bool(matched_vendor and po_vendor and matched_vendor.name == po_vendor.name)
        currency_agrees = bool(invoice.currency and invoice.currency.casefold() == po.currency.casefold())
        if vendor_agrees and currency_agrees:
            checks.append(_check("PO match", CheckStatus.PASS, f"PO {po.number} is for {po.vendor} in {po.currency}, matching this invoice."))
        else:
            issues = []
            if not vendor_agrees: issues.append(f"vendor {invoice.vendor or 'unreadable'} does not match PO vendor {po.vendor}")
            if not currency_agrees: issues.append(f"currency {invoice.currency or 'unreadable'} does not match PO currency {po.currency}")
            checks.append(_check("PO match", CheckStatus.REVIEW, f"PO {po.number} found, but " + " and ".join(issues) + "."))

    readable_vendor_key = _vendor_key(invoice.vendor, vendors)
    duplicate_history = [h for h in history if h.decision in (Decision.APPROVE, Decision.APPROVE.value, Decision.REVIEW, Decision.REVIEW.value)]
    same_vendor_history = [h for h in duplicate_history if readable_vendor_key and _vendor_key(h.vendor, vendors) == readable_vendor_key]
    inv_no_key = normalize_identifier(invoice.invoice_number)
    total = invoice.total
    if not inv_no_key or not readable_vendor_key or total is None:
        checks.append(_check("Exact duplicate", CheckStatus.UNRESOLVED, "Vendor, invoice number, or total is unreadable; exact duplicate cannot be checked."))
    elif any(normalize_identifier(h.invoice_number) == inv_no_key and h.total == total for h in same_vendor_history):
        checks.append(_check("Exact duplicate", CheckStatus.REJECT, f"History already contains {invoice.vendor} invoice {invoice.invoice_number} for {total}."))
    elif any(h.invoice_number is None or (normalize_identifier(h.invoice_number) == inv_no_key and h.total is None) for h in same_vendor_history):
        checks.append(_check("Exact duplicate", CheckStatus.UNRESOLVED, "A same-vendor history record is missing the invoice number or total needed to rule out an exact duplicate."))
    else:
        checks.append(_check("Exact duplicate", CheckStatus.PASS, "No history has the same vendor, invoice number, and total."))

    if not inv_no_key or not readable_vendor_key or total is None:
        checks.append(_check("Revised invoice", CheckStatus.UNRESOLVED, "Vendor, invoice number, or total is unreadable; revision cannot be checked."))
    elif any(normalize_identifier(h.invoice_number) == inv_no_key and h.total is not None and h.total != total for h in same_vendor_history):
        prior = next(h for h in same_vendor_history if normalize_identifier(h.invoice_number) == inv_no_key and h.total is not None and h.total != total)
        checks.append(_check("Revised invoice", CheckStatus.REVIEW, f"History has the same invoice number with total {prior.total}; this invoice total is {total}."))
    elif any(h.invoice_number is None or (normalize_identifier(h.invoice_number) == inv_no_key and h.total is None) for h in same_vendor_history):
        checks.append(_check("Revised invoice", CheckStatus.UNRESOLVED, "A same-vendor history record is missing the invoice number or total needed to rule out a revised invoice."))
    else:
        checks.append(_check("Revised invoice", CheckStatus.PASS, "No prior invoice with this vendor and number has a different total."))

    if not readable_vendor_key or total is None or not inv_no_key:
        checks.append(_check("Possible duplicate", CheckStatus.UNRESOLVED, "Vendor, invoice number, or total is unreadable; possible duplicate cannot be checked."))
    elif not normalize_identifier(invoice.po_number) and invoice.invoice_date is None:
        checks.append(_check("Possible duplicate", CheckStatus.UNRESOLVED, "Neither a readable PO number nor invoice date is available to compare possible duplicates."))
    else:
        current_po = normalize_identifier(invoice.po_number)
        possible_candidates = [h for h in same_vendor_history if normalize_identifier(h.invoice_number) != inv_no_key]
        possible = next((h for h in possible_candidates if h.total == total and ((current_po and normalize_identifier(h.po_number) == current_po) or (invoice.invoice_date and h.invoice_date == invoice.invoice_date)) and normalize_identifier(h.invoice_number)), None)
        possible_unknown = any(
            (h.invoice_number is None and (h.total == total or h.total is None) and ((current_po and (h.po_number is None or normalize_identifier(h.po_number) == current_po)) or (invoice.invoice_date and (h.invoice_date is None or h.invoice_date == invoice.invoice_date))))
            or (h.total is None and normalize_identifier(h.invoice_number) != inv_no_key and ((current_po and (h.po_number is None or normalize_identifier(h.po_number) == current_po)) or (invoice.invoice_date and (h.invoice_date is None or h.invoice_date == invoice.invoice_date))))
            for h in possible_candidates
        )
        if possible:
            checks.append(_check("Possible duplicate", CheckStatus.REVIEW, f"History has a different invoice number with total {total} and the same PO or invoice date."))
        elif possible_unknown:
            checks.append(_check("Possible duplicate", CheckStatus.UNRESOLVED, "A same-vendor history record has the same total and PO or date but no readable invoice number."))
        else:
            checks.append(_check("Possible duplicate", CheckStatus.PASS, "No same-vendor, same-total history entry shares this PO or date under another invoice number."))

    if not po or not invoice.currency or invoice.subtotal is None:
        checks.append(_check("PO amount", CheckStatus.UNRESOLVED, "A matched PO, currency, or subtotal is missing; PO amount cannot be checked."))
    elif invoice.currency.casefold() != po.currency.casefold():
        checks.append(_check("PO amount", CheckStatus.UNRESOLVED, f"Invoice currency {invoice.currency} does not match PO currency {po.currency}; amounts cannot be compared."))
    else:
        approved_subtotals: list[Decimal] = []
        unknown = False
        for h in history:
            if h.decision != Decision.APPROVE and h.decision != Decision.APPROVE.value:
                continue
            if normalize_identifier(h.po_number) == normalize_identifier(po.number):
                if not h.currency or h.currency.casefold() != po.currency.casefold():
                    unknown = True
                    continue
                if h.subtotal is None:
                    unknown = True
                else:
                    approved_subtotals.append(h.subtotal)
        used = sum(approved_subtotals, Decimal("0"))
        proposed = used + invoice.subtotal
        limit = po.value * Decimal("1.02")
        if unknown:
            checks.append(_check("PO amount", CheckStatus.UNRESOLVED, f"Known approved subtotals {used} + this subtotal {invoice.subtotal} = {proposed}; at least one approved PO amount is unknown."))
        elif proposed <= limit:
            checks.append(_check("PO amount", CheckStatus.PASS, f"Approved subtotals {used} + this subtotal {invoice.subtotal} = {proposed}; limit is {po.value} × 1.02 = {limit}."))
        else:
            checks.append(_check("PO amount", CheckStatus.REVIEW, f"Approved subtotals {used} + this subtotal {invoice.subtotal} = {proposed}, exceeding limit {limit}."))

    if not po or not invoice.currency or invoice.shipping is None:
        checks.append(_check("Shipping", CheckStatus.UNRESOLVED, "A matched PO, currency, or shipping amount is missing; shipping allowance cannot be checked."))
    elif invoice.currency.casefold() != po.currency.casefold():
        checks.append(_check("Shipping", CheckStatus.UNRESOLVED, f"Invoice currency {invoice.currency} does not match PO currency {po.currency}; shipping cannot be compared."))
    else:
        approved_shipping: list[Decimal] = []
        unknown_ship = False
        for h in history:
            if (h.decision == Decision.APPROVE or h.decision == Decision.APPROVE.value) and normalize_identifier(h.po_number) == normalize_identifier(po.number):
                if not h.currency or h.currency.casefold() != po.currency.casefold():
                    unknown_ship = True
                    continue
                if h.shipping is None: unknown_ship = True
                else: approved_shipping.append(h.shipping)
        used_shipping = sum(approved_shipping, Decimal("0"))
        proposed_shipping = used_shipping + invoice.shipping
        if unknown_ship:
            checks.append(_check("Shipping", CheckStatus.UNRESOLVED, f"Known approved shipping {used_shipping} + this shipping {invoice.shipping} = {proposed_shipping}; at least one approved shipping amount is unknown."))
        elif proposed_shipping <= po.shipping_allowance:
            checks.append(_check("Shipping", CheckStatus.PASS, f"Approved shipping {used_shipping} + this shipping {invoice.shipping} = {proposed_shipping}; allowance is {po.shipping_allowance}."))
        else:
            checks.append(_check("Shipping", CheckStatus.REVIEW, f"Approved shipping {used_shipping} + this shipping {invoice.shipping} = {proposed_shipping}, exceeding allowance {po.shipping_allowance}."))

    known_values = [v for v in (invoice.subtotal, invoice.shipping, invoice.tax) if v is not None]
    has_negative = any(v < 0 for v in known_values) or (invoice.total is not None and invoice.total <= 0)
    if has_negative:
        checks.append(_check("Negative values", CheckStatus.REVIEW, f"Total is {invoice.total}; subtotal {invoice.subtotal}, shipping {invoice.shipping}, and tax {invoice.tax} must be nonnegative, with total above zero."))
    elif invoice.total is None or len(known_values) != 3:
        checks.append(_check("Negative values", CheckStatus.UNRESOLVED, "Total, subtotal, shipping, or tax is unreadable; not all value signs can be checked."))
    else:
        checks.append(_check("Negative values", CheckStatus.PASS, f"Total {invoice.total} is above zero; subtotal {invoice.subtotal}, shipping {invoice.shipping}, and tax {invoice.tax} are nonnegative."))

    if conflicts:
        checks.append(_check("Reading conflicts", CheckStatus.REVIEW, "Local and AI readings disagree for: " + ", ".join(conflicts) + "."))
    else:
        checks.append(_check("Reading conflicts", CheckStatus.PASS, "No disagreement between local readings and AI suggestions."))

    statuses = {c.status for c in checks}
    if CheckStatus.REJECT in statuses:
        decision = Decision.REJECT
    elif CheckStatus.REVIEW in statuses or CheckStatus.UNRESOLVED in statuses:
        decision = Decision.REVIEW
    else:
        decision = Decision.APPROVE
    reasons = [f"{c.name}: {c.reason}" for c in checks if c.status in (CheckStatus.REJECT, CheckStatus.REVIEW, CheckStatus.UNRESOLVED)]
    return checks, decision, reasons


def suggest_purchase_orders(invoice: Invoice, purchase_orders: list[PurchaseOrder], history: list[HistoryRecord], vendors: list[Vendor]) -> list[dict[str, str]]:
    """Return same-vendor POs with enough remaining goods balance."""
    v = _find_vendor(invoice.vendor, vendors)
    if not v or invoice.subtotal is None:
        return []
    results = []
    for po in purchase_orders:
        pv = _find_vendor(po.vendor, vendors)
        if not pv or pv.name != v.name or (invoice.currency and invoice.currency.casefold() != po.currency.casefold()):
            continue
        used = Decimal("0")
        unknown = False
        for h in history:
            if (h.decision == Decision.APPROVE or h.decision == Decision.APPROVE.value) and normalize_identifier(h.po_number) == normalize_identifier(po.number):
                if h.subtotal is None: unknown = True
                else: used += h.subtotal
        remaining = po.value * Decimal("1.02") - used
        if not unknown and invoice.subtotal <= remaining:
            results.append({"number": po.number, "remaining": str(remaining), "currency": po.currency})
    return results
