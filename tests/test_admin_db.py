from decimal import Decimal

import pytest

from db import get_purchase_orders, get_vendors, initialize, save_purchase_order, save_vendor, delete_purchase_order, delete_vendor, save_run
from models import Decision, Invoice, PipelineRun


def test_vendor_create_edit_and_delete(tmp_path):
    path = tmp_path / "admin.sqlite3"
    initialize(path)

    created = save_vendor("Future Vendor Ltd", ["Future"], False, path=path)
    assert created.name == "Future Vendor Ltd"
    assert created.aliases == ["Future"]
    assert created.approved is False
    assert any(v.name == created.name and not v.approved for v in get_vendors(path))

    edited = save_vendor("Future Supply Ltd", ["Future Supply"], True, original_name=created.name, path=path)
    assert edited.name == "Future Supply Ltd"
    assert edited.approved is True
    assert "Future Vendor Ltd" in edited.aliases
    assert not any(v.name == created.name for v in get_vendors(path))

    delete_vendor(edited.name, path)
    assert not any(v.name == edited.name for v in get_vendors(path))


def test_purchase_order_create_edit_and_delete(tmp_path):
    path = tmp_path / "admin.sqlite3"
    initialize(path)
    vendor = save_vendor("Future Vendor", [], True, path=path)

    created = save_purchase_order("PO-9001", vendor.name, "usd", "1250", "25", path=path)
    assert created.number == "PO-9001"
    assert created.currency == "USD"
    assert created.value == Decimal("1250.00")
    assert created.shipping_allowance == Decimal("25.00")

    edited = save_purchase_order("PO-9002", vendor.name, "EUR", "2400.50", "0", original_number=created.number, path=path)
    assert edited.number == "PO-9002"
    assert edited.currency == "EUR"
    assert edited.value == Decimal("2400.50")
    assert edited.shipping_allowance == Decimal("0.00")
    assert any(po.number == edited.number for po in get_purchase_orders(path))
    assert not any(po.number == created.number for po in get_purchase_orders(path))

    delete_purchase_order(edited.number, path)
    assert not any(po.number == edited.number for po in get_purchase_orders(path))
    delete_vendor(vendor.name, path)
    assert not any(v.name == vendor.name for v in get_vendors(path))


def test_admin_deletes_block_records_referenced_by_history_or_pos(tmp_path):
    path = tmp_path / "admin.sqlite3"
    initialize(path)

    with pytest.raises(ValueError, match="Saved invoice history"):
        delete_purchase_order("PO-1002", path)
    with pytest.raises(ValueError, match="purchase orders"):
        delete_vendor("Northwind Packaging", path)
    with pytest.raises(ValueError, match="vendor cannot be changed"):
        save_purchase_order("PO-1002", "Acme Office Supplies", "USD", "20000", "0", original_number="PO-1002", path=path)


def test_vendor_edit_preserves_alias_used_by_history(tmp_path):
    path = tmp_path / "admin.sqlite3"
    initialize(path)
    vendor = save_vendor("Alias Supplier", ["Old Alias"], True, path=path)
    save_run(PipelineRun(
        filename="history.pdf",
        file_hash="history-hash",
        invoice=Invoice(vendor="Old Alias", invoice_number="H-1"),
        decision=Decision.REVIEW,
    ), path)

    edited = save_vendor(vendor.name, [], False, original_name=vendor.name, path=path)
    assert "Old Alias" in edited.aliases
    assert edited.approved is False

