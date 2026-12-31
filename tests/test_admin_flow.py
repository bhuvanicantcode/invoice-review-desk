from __future__ import annotations

import ast
import hashlib
from pathlib import Path
from types import SimpleNamespace

from streamlit.testing.v1 import AppTest

import db
from models import CheckStatus, Decision, Invoice, PipelineRun, RuleCheck

ROOT = Path(__file__).resolve().parents[1]


def _pipeline_run(*checks: RuleCheck, vendor: str = "Northstar Components") -> PipelineRun:
    return PipelineRun(
        filename="unapproved-vendor.pdf",
        file_hash="fictional-hash",
        invoice=Invoice(vendor=vendor, invoice_number="NS-42"),
        checks=list(checks),
        decision=Decision.REJECT,
        reasons=["Vendor is not approved."],
    )


def _app_test(tmp_path: Path, monkeypatch, run: PipelineRun) -> AppTest:
    monkeypatch.setenv("INVOICE_DB_PATH", str(tmp_path / "app.sqlite3"))
    test_app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=10)
    test_app.session_state["latest_run"] = run
    test_app.run()
    assert not test_app.exception
    return test_app


def test_add_vendor_cta_only_appears_for_vendor_reject(tmp_path, monkeypatch):
    vendor_reject = _app_test(
        tmp_path,
        monkeypatch,
        _pipeline_run(RuleCheck(name="Vendor", status=CheckStatus.REJECT, reason="Not approved.")),
    )
    assert vendor_reject.button(key="add_vendor_from_rejected_invoice") is not None
    vendor_reject.radio(key="main_page").set_value("Dashboard").run()
    assert "add_vendor_from_rejected_invoice" not in {button.key for button in vendor_reject.button}

    other_reject = _app_test(
        tmp_path,
        monkeypatch,
        _pipeline_run(RuleCheck(name="PO amount", status=CheckStatus.REJECT, reason="Over limit.")),
    )
    assert "add_vendor_from_rejected_invoice" not in {button.key for button in other_reject.button}


def test_add_vendor_navigation_does_not_save_until_form_submit(tmp_path, monkeypatch):
    test_app = _app_test(
        tmp_path,
        monkeypatch,
        _pipeline_run(RuleCheck(name="Vendor", status=CheckStatus.REJECT, reason="Not approved.")),
    )
    test_app.button(key="add_vendor_from_rejected_invoice").click().run()
    assert not test_app.exception
    assert test_app.session_state["main_page"] == "Admin"
    assert test_app.session_state["pending_vendor_invoice"]["vendor"] == "Northstar Components"
    assert test_app.selectbox(key="admin_vendor_choice").disabled
    assert not any(v.name == "Northstar Components" for v in db.get_vendors(tmp_path / "app.sqlite3"))

    submit = next(button for button in test_app.button if button.label == "Save vendor")
    submit.click().run()
    assert not test_app.exception
    assert any(v.name == "Northstar Components" for v in db.get_vendors(tmp_path / "app.sqlite3"))


def test_rejected_invoice_selects_existing_unapproved_vendor(tmp_path, monkeypatch):
    path = tmp_path / "app.sqlite3"
    db.initialize(path)
    db.save_vendor("Northstar Components Ltd", ["Northstar"], False, path=path)
    test_app = _app_test(
        tmp_path,
        monkeypatch,
        _pipeline_run(RuleCheck(name="Vendor", status=CheckStatus.REJECT, reason="Not approved."), vendor="Northstar"),
    )
    test_app.button(key="add_vendor_from_rejected_invoice").click().run()

    assert not test_app.exception
    assert test_app.session_state["main_page"] == "Admin"
    assert test_app.session_state["admin_vendor_choice"] == "Northstar Components Ltd"
    assert test_app.text_input(key="admin_vendor_name_pending").value == "Northstar Components Ltd"
    assert test_app.checkbox(key="admin_vendor_approved_pending").value is False


def test_leaving_admin_through_sidebar_clears_pending_invoice_details(tmp_path, monkeypatch):
    test_app = _app_test(
        tmp_path,
        monkeypatch,
        _pipeline_run(RuleCheck(name="Vendor", status=CheckStatus.REJECT, reason="Not approved.")),
    )
    test_app.button(key="add_vendor_from_rejected_invoice").click().run()
    assert "pending_vendor_invoice" in test_app.session_state

    test_app.radio(key="main_page").set_value("Dashboard").run()

    assert test_app.session_state["main_page"] == "Dashboard"
    assert "pending_vendor_invoice" not in test_app.session_state


def test_approved_vendor_save_keeps_success_and_prefills_only_po_identifiers(tmp_path, monkeypatch):
    run = PipelineRun(
        filename="unapproved-vendor.pdf",
        file_hash="fictional-hash",
        invoice=Invoice(
            vendor="Northstar Components",
            invoice_number="NS-42",
            invoice_date="2026-12-03",
            po_number="PO-9007",
            currency="USD",
            subtotal="500.00",
            shipping="25.00",
            total="566.25",
        ),
        checks=[RuleCheck(name="Vendor", status=CheckStatus.REJECT, reason="Not approved.")],
        decision=Decision.REJECT,
        reasons=["Vendor is not approved."],
    )
    test_app = _app_test(tmp_path, monkeypatch, run)
    test_app.button(key="add_vendor_from_rejected_invoice").click().run()
    test_app.checkbox(key="admin_vendor_approved_pending").set_value(True)
    next(button for button in test_app.button if button.label == "Save vendor").click().run()

    assert not test_app.exception
    assert any("Vendor saved and approved" in element.value for element in test_app.success)
    assert test_app.session_state["pending_po_prefill"]["po_number"] == "PO-9007"
    test_app.button(key="prefill_po_from_invoice").click().run()
    assert not test_app.exception
    assert test_app.text_input(key="admin_po_number_new_prefill").value == "PO-9007"
    assert test_app.selectbox(key="admin_po_vendor_new_prefill").value == "Northstar Components"
    assert test_app.text_input(key="admin_po_currency_new_prefill").value == "USD"
    assert test_app.text_input(key="admin_po_goods_new_prefill").value == ""
    assert test_app.text_input(key="admin_po_shipping_new_prefill").value == ""


def test_uploaded_hash_survives_deleted_temp_path(tmp_path):
    app_tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    function = next(node for node in app_tree.body if isinstance(node, ast.FunctionDef) and node.name == "_selected_file_hash")
    isolated = ast.Module(body=[function], type_ignores=[])
    namespace = {"hashlib": hashlib, "Path": Path}
    exec(compile(isolated, str(ROOT / "app.py"), "exec"), namespace)

    temporary_path = tmp_path / "already-deleted-upload.pdf"
    payload = b"fictional uploaded bytes"
    actual = namespace["_selected_file_hash"](temporary_path, payload)
    assert actual == hashlib.sha256(payload).hexdigest()
