from __future__ import annotations

import hashlib
import re
import tempfile
import time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from PIL import Image

import db
from pipeline import process_pdf
from rules import normalize_identifier, normalize_vendor_name


ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title="Invoice review desk", page_icon="📄", layout="wide")


def _vendor_rejected(run: Any) -> bool:
    return any(
        check.name == "Vendor"
        and str(getattr(check.status, "value", check.status)).casefold() == "reject"
        for check in run.checks
    )


def _matching_vendor(name: str | None, vendors: list[Any]) -> Any | None:
    key = normalize_vendor_name(name)
    if not key:
        return None
    return next(
        (
            vendor
            for vendor in vendors
            if key
            in {
                candidate
                for candidate in (
                    normalize_vendor_name(vendor.name),
                    *(normalize_vendor_name(alias) for alias in vendor.aliases),
                )
                if candidate
            }
        ),
        None,
    )


def _selected_file_hash(path: Path, uploaded_bytes: bytes | None = None) -> str:
    content = uploaded_bytes if uploaded_bytes is not None else path.read_bytes()
    return hashlib.sha256(content).hexdigest()


def _invoice_details(run: Any) -> dict[str, str]:
    invoice = run.invoice
    return {
        "filename": run.filename,
        "vendor": invoice.vendor or "Unreadable",
        "invoice_number": invoice.invoice_number or "Unreadable",
        "invoice_date": invoice.invoice_date.isoformat() if invoice.invoice_date else "Unreadable",
        "po_number": invoice.po_number or "",
        "currency": invoice.currency or "",
        "total": _money(invoice.total, invoice.currency),
    }


def _open_vendor_admin(details: dict[str, str], vendor_name: str | None) -> None:
    st.session_state["pending_vendor_invoice"] = details
    st.session_state.pop("pending_po_prefill", None)
    st.session_state.pop("admin_notice", None)
    st.session_state["admin_vendor_choice"] = vendor_name or "Add a vendor…"
    existing = next((vendor for vendor in db.get_vendors() if vendor.name == vendor_name), None)
    st.session_state["admin_vendor_name_pending"] = existing.name if existing else details["vendor"]
    st.session_state["admin_vendor_aliases_pending"] = ", ".join(existing.aliases) if existing else ""
    st.session_state["admin_vendor_approved_pending"] = False
    st.session_state["main_page"] = "Admin"


def _clear_pending_admin_details() -> None:
    for key in (
        "pending_vendor_invoice",
        "pending_po_prefill",
        "admin_po_prefill_active",
        "admin_notice",
    ):
        st.session_state.pop(key, None)
    for key in (
        "admin_po_number_new_prefill",
        "admin_po_vendor_new_prefill",
        "admin_po_currency_new_prefill",
        "admin_po_goods_new_prefill",
        "admin_po_shipping_new_prefill",
        "admin_vendor_name_pending",
        "admin_vendor_aliases_pending",
        "admin_vendor_approved_pending",
    ):
        st.session_state.pop(key, None)


def _cancel_vendor_add() -> None:
    _clear_pending_admin_details()
    st.session_state["admin_vendor_choice"] = "Add a vendor…"


def _back_to_process() -> None:
    _clear_pending_admin_details()
    st.session_state["main_page"] = "Process invoice"


def _sidebar_page_changed() -> None:
    if st.session_state.get("main_page") != "Admin":
        _clear_pending_admin_details()


def _prefill_purchase_order() -> None:
    details = st.session_state.pop("pending_po_prefill", None)
    if not details:
        return
    st.session_state["admin_po_prefill_active"] = True
    st.session_state["admin_po_choice"] = "Add a purchase order…"
    st.session_state["admin_po_number_new_prefill"] = details["po_number"]
    st.session_state["admin_po_vendor_new_prefill"] = details["vendor"]
    st.session_state["admin_po_currency_new_prefill"] = details["currency"] or ""
    st.session_state["admin_po_goods_new_prefill"] = ""
    st.session_state["admin_po_shipping_new_prefill"] = ""

st.markdown("""
<style>
    .block-container {max-width: 1400px; padding-top: 2rem; padding-bottom: 3rem;}
    .hero {padding: 1.5rem 1.7rem; border-radius: 16px; background: linear-gradient(115deg,#16253a,#101a2b); border: 1px solid #2a3b53; margin-bottom: 1.2rem;}
    .hero h1 {margin: 0 0 .35rem 0; color: #f2f6fb; font-size: 2rem;}
    .hero p {color: #bdc9d8; margin: 0; font-size: 1.05rem;}
    .decision {padding: 1.2rem 1.4rem; border-radius: 14px; margin: .7rem 0 1.1rem; border: 1px solid;}
    .decision h2 {margin: 0; font-size: 1.8rem;}
    .decision p {margin: .35rem 0 0;}
    .decision-reason {font-size:1.05rem; line-height:1.5;}
    .approve {background:#10271f;border-color:#2e7958;color:#b9f3d2;}
    .review {background:#2c2515;border-color:#8c6b25;color:#ffe3a0;}
    .reject {background:#2b171b;border-color:#8b3642;color:#ffc1c7;}
    .error {background:#1c2633;border-color:#46586f;color:#d6e0ec;}
    .muted {color:#a9b8ca;font-size:.9rem;}
    .run-stage {height: 100%; min-height: 8.6rem; padding: .75rem .7rem; border-radius: 12px; background:#111d2e; border:1px solid #2a3b53; box-sizing: border-box;}
    .run-stage p {margin:.3rem 0 0; color:#bac8d8; font-size:.82rem; line-height:1.35; overflow-wrap: break-word;}
    [data-testid="stMetric"] {background:#111d2e;border:1px solid #2a3b53;padding:14px;border-radius:12px;color:#edf2f7 !important;}
    [data-testid="stMetric"] label,
    [data-testid="stMetric"] label p,
    [data-testid="stMetricValue"],
    [data-testid="stMetricValue"] div,
    [data-testid="stMetricDelta"] {color:#edf2f7 !important; opacity:1 !important;}
</style>
""", unsafe_allow_html=True)

try:
    db.initialize()
except Exception:
    st.error("The invoice database could not be opened. Please restart the app or ask the app owner to check the local data folder.")
    st.stop()


def _decision_box(run: Any) -> None:
    if run.error:
        st.markdown(f'<div class="decision error"><h2>Could not process this file</h2><p class="decision-reason">{_safe(run.error)}</p></div>', unsafe_allow_html=True)
        return
    value = run.decision.value if run.decision else "Review"
    css = value.casefold()
    summary = {
        "Approve": "All supported checks passed. This invoice is ready for normal payment processing.",
        "Review": "At least one check needs a person to verify the invoice before payment.",
        "Reject": "A rejection check matched. Do not send this invoice for payment.",
    }.get(value, "Review this invoice.")
    action = {"Approve": "Next: continue with your usual payment process.", "Review": "Next: check the reasons and confirm the unclear details.", "Reject": "Next: resolve the rejection reason with the vendor or your AP lead."}.get(value, "Next: review the invoice details.")
    main_reason = _format_reason_money(run.reasons[0]) if run.reasons else "All supported checks passed."
    st.markdown(f'<div class="decision {css}"><h2>{_safe(value)}</h2><p class="decision-reason"><strong>Main reason:</strong> {_safe(main_reason)}</p><p>{_safe(summary)}</p><p><strong>{_safe(action)}</strong></p></div>', unsafe_allow_html=True)


def _safe(value: Any) -> str:
    import html
    return html.escape(str(value))


def _format_amount(value: Any) -> str:
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        return str(value)
    return f"{amount:,.2f}"


_MONEY_TOKEN = re.compile(r"(?<![A-Za-z0-9-])-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![A-Za-z0-9-])")


def _format_reason_money(reason: str) -> str:
    return _MONEY_TOKEN.sub(lambda match: _format_amount(match.group(0).replace(",", "")), reason)


def _money(value: Any, currency: str | None = None) -> str:
    if value is None:
        return "Unreadable"
    return f"{currency + ' ' if currency else ''}{_format_amount(value)}"


def _source_label(source: Any) -> str:
    value = source.value if hasattr(source, "value") else str(source)
    return {
        "local": "Read from document",
        "unreadable": "Unreadable",
        "default": "Read from document",
    }.get(str(value).casefold(), "Read from document")


def _field_rows(run: Any) -> list[dict[str, str]]:
    inv = run.invoice
    rows = []
    for name, label in (("vendor", "Vendor"), ("invoice_number", "Invoice number"), ("invoice_date", "Invoice date"), ("po_number", "PO number"), ("currency", "Currency"), ("subtotal", "Subtotal"), ("shipping", "Shipping"), ("tax", "Tax"), ("total", "Total")):
        value = getattr(inv, name)
        if name in {"subtotal", "shipping", "tax", "total"} and value is not None:
            value = _money(value, inv.currency)
        elif value is None:
            value = "Unreadable"
        rows.append({"Field": label, "Value": str(value), "Read as": _source_label(run.field_sources.get(name, "unreadable"))})
    if inv.line_items:
        rows.append({"Field": "Line items", "Value": ", ".join(_money(x, inv.currency) for x in inv.line_items), "Read as": "Read from document"})
    return rows


def _stage_summaries(run: Any) -> list[tuple[str, str]]:
    if run.error:
        read_result = "Stopped: " + str(run.error)
        validate_result = "Not reached"
        match_result = "Not reached"
        checks_result = "Not reached"
    else:
        unreadable = [name.replace("_", " ") for name, source in run.field_sources.items() if _source_label(source) == "Unreadable"]
        read_result = "PDF read locally."
        if unreadable:
            read_result = "Unreadable: " + ", ".join(unreadable) + "."
        required = next((check for check in run.checks if check.name == "Required fields"), None)
        validate_result = "Required fields readable." if required and str(getattr(required.status, "value", required.status)) == "pass" else "Required fields need review."
        po_check = next((check for check in run.checks if check.name == "PO match"), None)
        if po_check and str(getattr(po_check.status, "value", po_check.status)) == "pass":
            match_result = "Purchase order matched."
        elif not run.invoice.po_number:
            match_result = "No purchase order number found."
        else:
            match_result = "Purchase order needs review."
        counts: dict[str, int] = {}
        for check in run.checks:
            status = str(getattr(check.status, "value", check.status))
            counts[status] = counts.get(status, 0) + 1
        checks_result = f"{len(run.checks)} checks: {counts.get('pass', 0)} pass, {counts.get('review', 0)} review, {counts.get('reject', 0)} reject, {counts.get('unresolved', 0)} unresolved."
    decision_result = f"Decision: {run.decision.value}." if run.decision else "No decision (processing error)."
    return [
        ("Read", read_result),
        ("Validate", validate_result),
        ("Match PO", match_result),
        ("Check rules", checks_result),
        ("Decide", decision_result),
    ]


def _show_stages(run: Any) -> None:
    st.subheader("Run stages")
    columns = st.columns(5)
    for column, (stage, detail) in zip(columns, _stage_summaries(run)):
        with column:
            st.markdown(f'<div class="run-stage"><strong>✅ {_safe(stage)}</strong><p>{_safe(detail)}</p></div>', unsafe_allow_html=True)


def _show_run(run: Any, include_decision: bool = True) -> None:
    if include_decision:
        _decision_box(run)
        _show_stages(run)
    st.subheader("Invoice fields")
    st.dataframe(pd.DataFrame(_field_rows(run)), hide_index=True, use_container_width=True)
    if run.reasons:
        st.subheader("What drove the decision")
        for reason in run.reasons:
            st.write(f"• {_format_reason_money(reason)}")
    if run.checks:
        st.subheader("Every check")
        for check in run.checks:
            status = check.status.value if hasattr(check.status, "value") else str(check.status)
            icon = {"pass": "✅", "review": "⚠️", "reject": "⛔", "unresolved": "➖"}.get(status, "•")
            st.markdown(f"**{icon} {check.name} — {status.title()}**  \n{_format_reason_money(check.reason)}")
    if run.error:
        st.caption("Error runs are saved for visibility and do not create a history decision.")


def _show_process_result(run: Any) -> None:
    _decision_box(run)
    if _vendor_rejected(run):
        st.write("This vendor is not approved. Do you want to add it?")
        existing_vendor = _matching_vendor(run.invoice.vendor, db.get_vendors())
        st.button(
            "Add vendor",
            key="add_vendor_from_rejected_invoice",
            on_click=_open_vendor_admin,
            args=(_invoice_details(run), existing_vendor.name if existing_vendor else None),
        )
    _show_stages(run)
    _show_run(run, include_decision=False)


def _preview(path: Path) -> None:
    try:
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(str(path))
        if len(doc):
            image = doc[0].render(scale=1.1).to_pil()
            st.image(image, caption="Page 1 preview", use_container_width=True)
    except Exception:
        st.info("A page preview is unavailable for this file, but you can still run the checks.")


def process_page() -> None:
    st.markdown('<section class="hero"><h1>Process an invoice</h1><p>Read the document, match its purchase order, and see every check behind the result.</p></section>', unsafe_allow_html=True)
    sample_dir = ROOT / "data" / "samples"
    samples = sorted(sample_dir.glob("*.pdf")) if sample_dir.exists() else []
    samples += [p for p in sorted((ROOT / "data").glob("*.pdf")) if p not in samples]
    sample_labels = {p.name: p for p in samples}
    upload_col, sample_col = st.columns([1.4, 1])
    with upload_col:
        uploaded = st.file_uploader("Upload invoice PDF", type=["pdf"], help="PDF files up to 20 MB")
    with sample_col:
        sample_name = st.selectbox("Or choose a demo invoice", ["Choose a sample…", *sample_labels.keys()])
    selected_path: Path | None = None
    uploaded_temp: Path | None = None
    display_name = ""
    uploaded_bytes: bytes | None = None
    if uploaded is not None:
        display_name = uploaded.name
        uploaded_bytes = uploaded.getvalue()
        with tempfile.NamedTemporaryFile(prefix="invoice_", suffix=".pdf", delete=False) as f:
            f.write(uploaded_bytes)
            selected_path = uploaded_temp = Path(f.name)
    elif sample_name != "Choose a sample…":
        selected_path = sample_labels[sample_name]
        display_name = selected_path.name

    run_to_show = None
    if selected_path:
        left, right = st.columns([.8, 1.2])
        with left:
            _preview(selected_path)
        with right:
            st.markdown(f"**Selected file**  \n{display_name}")
            run_clicked = st.button("Run invoice checks", type="primary", use_container_width=True)
            if run_clicked:
                stage_details: dict[str, str] = {}
                progress = st.progress(0, text="Starting…")
                stage_view = st.empty()
                stage_order = ["Read", "Validate", "Match PO", "Check rules", "Decide"]
                previous_stage = None
                def on_progress(stage: str, detail: str) -> None:
                    nonlocal previous_stage
                    if previous_stage is not None and stage != previous_stage:
                        time.sleep(.22)
                    previous_stage = stage
                    stage_details[stage] = detail
                    index = stage_order.index(stage) if stage in stage_order else max(0, len(stage_order) - 1)
                    progress.progress(min(100, int((index + 1) / len(stage_order) * 100)), text=f"{stage} — {detail}")
                    lines = []
                    for i, name in enumerate(stage_order):
                        marker = "✅" if i < index else ("🔄" if i == index else "◻️")
                        lines.append(f"{marker} **{name}**" + (f" — {stage_details[name]}" if name in stage_details else ""))
                    if stage == "Error":
                        lines.append(f"⛔ **Error** — {detail}")
                    stage_view.markdown("\n".join(lines))
                try:
                    run = process_pdf(selected_path, filename=display_name, progress=on_progress)
                finally:
                    if uploaded_temp:
                        uploaded_temp.unlink(missing_ok=True)
                st.session_state["latest_run_id"] = run.run_id
                st.session_state["latest_run"] = run
                progress.empty()
                stage_view.empty()
                st.success("Run saved. The result and each check are below.")
                run_to_show = run
            elif uploaded_temp:
                # Each Streamlit rerun creates a fresh upload copy for preview; remove it after rendering.
                uploaded_temp.unlink(missing_ok=True)
    else:
        st.markdown("### What happens to your invoice")
        cols = st.columns(5)
        for col, title, detail in zip(cols, ("Read", "Validate", "Match PO", "Check rules", "Decide"), ("Read the PDF locally first", "Identify missing or unclear fields", "Compare vendor, currency and PO", "Run each applicable business check", "Show the result and next step")):
            with col:
                st.markdown(f"**{title}**")
                st.caption(detail)
    last = st.session_state.get("latest_run")
    if run_to_show is not None:
        st.divider()
        _show_process_result(run_to_show)
    elif last and (not selected_path or _selected_file_hash(selected_path, uploaded_bytes) == last.file_hash):
        st.divider()
        st.subheader("Latest run")
        _show_process_result(last)


def dashboard_page() -> None:
    st.markdown('<section class="hero"><h1>Invoice dashboard</h1><p>Review previous runs, see purchase order usage, and reset the demo data.</p></section>', unsafe_allow_html=True)
    counts = db.get_counts()
    cols = st.columns(4)
    cols[0].metric("All runs", sum(counts.values()))
    cols[1].metric("Approved", counts.get("Approve", 0))
    cols[2].metric("Need review", counts.get("Review", 0))
    cols[3].metric("Rejected", counts.get("Reject", 0))
    st.subheader("Purchase order balances")
    balances = db.po_balances()
    if balances:
        rows = []
        for b in balances:
            rows.append({"PO": b["number"], "Vendor": b["vendor"], "Goods limit": _money(b["value"], b["currency"]), "Goods used": _money(b["used"], b["currency"]), "Goods left": _money(b["remaining"], b["currency"]), "Ship limit": _money(b["shipping_allowance"], b["currency"]), "Ship used": _money(b["shipping_used"], b["currency"]), "Ship left": _money(b["shipping_remaining"], b["currency"])})
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    st.subheader("Run history")
    selected_decision = st.selectbox("Filter by decision", ["All", "Approve", "Review", "Reject", "Error"])
    runs = db.get_runs(decision=None if selected_decision == "Error" else selected_decision)
    if selected_decision == "Error":
        runs = [r for r in runs if r.error]
    elif selected_decision != "All":
        runs = [r for r in runs if not r.error]
    if not runs:
        st.info("No runs match this filter yet. Process an invoice to add one.")
    else:
        options = {f"{r.timestamp.astimezone().strftime('%Y-%m-%d %H:%M')} · {r.filename} · {r.decision.value if r.decision else 'Error'}": r for r in runs}
        choice = st.selectbox("Open run details", list(options))
        run = options[choice]
        st.caption(f"File hash: {run.file_hash[:12]}…  ·  Saved run #{run.run_id}")
        _show_run(run)
    st.divider()
    with st.expander("Reset demo data"):
        st.write("This clears run history and admin changes, then restores the original demo vendors, purchase orders, and seeded history.")
        confirmed = st.checkbox("I understand that run history and admin changes will be erased", key="confirm_reset")
        if st.button("Reset demo data", disabled=not confirmed):
            db.reset()
            st.session_state.pop("latest_run", None)
            _clear_pending_admin_details()
            st.success("Demo data was reset.")
            st.rerun()


def admin_page() -> None:
    st.markdown('<section class="hero"><h1>Vendor and purchase order settings</h1><p>Maintain the vendor approval list and the goods and shipping limits used by invoice checks.</p></section>', unsafe_allow_html=True)
    st.info("Changes are saved to the local invoice database and apply to the next invoice run. This demo has no sign-in or role controls.")
    st.button("Back to Process invoice", on_click=_back_to_process, key="admin_back_to_process")

    pending_details = st.session_state.get("pending_vendor_invoice")
    if pending_details:
        st.subheader("Check invoice details")
        st.warning("Check these details against the PDF before adding or approving the vendor.")
        st.dataframe(pd.DataFrame([{
            "Filename": pending_details["filename"],
            "Vendor": pending_details["vendor"],
            "Invoice number": pending_details["invoice_number"],
            "Date": pending_details["invoice_date"],
            "PO number": pending_details["po_number"] or "Unreadable",
            "Currency": pending_details["currency"] or "Unreadable",
            "Total": pending_details["total"],
        }]), hide_index=True, use_container_width=True)
        st.button("Cancel", on_click=_cancel_vendor_add, key="cancel_pending_vendor_add")

    if st.session_state.get("admin_notice"):
        st.success(st.session_state["admin_notice"])

    st.subheader("Vendor approvals")
    vendors = db.get_vendors()
    vendor_by_name = {vendor.name: vendor for vendor in vendors}
    vendor_options = ["Add a vendor…", *vendor_by_name.keys()]
    current_vendor_choice = st.session_state.get("admin_vendor_choice", vendor_options[0])
    vendor_index = vendor_options.index(current_vendor_choice) if current_vendor_choice in vendor_options else 0
    vendor_choice = st.selectbox("Vendor to edit", vendor_options, index=vendor_index, key="admin_vendor_choice", disabled=bool(pending_details))
    selected_vendor = vendor_by_name.get(vendor_choice)
    vendor_suffix = "pending" if pending_details else (selected_vendor.name if selected_vendor else "new")
    vendor_name_default = selected_vendor.name if selected_vendor else (pending_details["vendor"] if pending_details else "")
    aliases_default = ", ".join(selected_vendor.aliases) if selected_vendor else ""
    approved_default = selected_vendor.approved if selected_vendor else not bool(pending_details)
    approved_key = f"admin_vendor_approved_{vendor_suffix}"
    if approved_key not in st.session_state:
        st.session_state[approved_key] = approved_default
    with st.form("admin_vendor_form_pending" if pending_details else "admin_vendor_form"):
        if pending_details:
            vendor_name = st.text_input("Vendor name", key=f"admin_vendor_name_{vendor_suffix}")
            aliases_text = st.text_input("Aliases, separated by commas", key=f"admin_vendor_aliases_{vendor_suffix}", help="Invoice names matching an alias use this vendor's approval status.")
        else:
            vendor_name = st.text_input("Vendor name", value=vendor_name_default, key=f"admin_vendor_name_{vendor_suffix}")
            aliases_text = st.text_input("Aliases, separated by commas", value=aliases_default, key=f"admin_vendor_aliases_{vendor_suffix}", help="Invoice names matching an alias use this vendor's approval status.")
        approved = st.checkbox("Approved vendor", key=approved_key)
        vendor_saved = st.form_submit_button("Save vendor", type="primary")
    if vendor_saved:
        aliases = [alias.strip() for alias in aliases_text.split(",") if alias.strip()]
        try:
            saved_vendor = db.save_vendor(vendor_name.strip(), aliases, approved, original_name=selected_vendor.name if selected_vendor else None)
            if pending_details:
                st.session_state.pop("pending_vendor_invoice", None)
                if approved:
                    message = "Vendor saved and approved. Future invoice checks will use this approval status."
                    po_number = pending_details.get("po_number")
                    existing_po_keys = {normalize_identifier(po.number) for po in db.get_purchase_orders()}
                    if po_number and normalize_identifier(po_number) not in existing_po_keys:
                        st.session_state["pending_po_prefill"] = {
                            "po_number": po_number,
                            "vendor": saved_vendor.name,
                            "currency": pending_details.get("currency", ""),
                        }
                else:
                    message = "Vendor saved, but it is still not approved. Future invoices from this vendor will remain unapproved."
                st.session_state["admin_notice"] = message
            else:
                st.session_state["admin_notice"] = "Vendor saved. Future invoice checks will use this approval status and alias list."
            st.rerun()
        except (ValueError, KeyError) as exc:
            st.error(str(exc))
        except Exception:
            st.error("The vendor could not be saved. Check that its name is unique and try again.")
    if selected_vendor:
        st.caption("Changing a vendor name also updates purchase orders linked to that vendor.")
        remove_vendor_confirm = st.checkbox("Confirm vendor removal", key=f"remove_vendor_confirm_{selected_vendor.name}")
        if st.button("Remove vendor", disabled=not remove_vendor_confirm, key=f"remove_vendor_{selected_vendor.name}"):
            try:
                db.delete_vendor(selected_vendor.name)
                st.success("Vendor removed.")
                st.rerun()
            except (ValueError, KeyError) as exc:
                st.error(str(exc))
            except Exception:
                st.error("This vendor could not be removed. Check whether a purchase order still uses it.")
    if vendors:
        st.dataframe(pd.DataFrame([{"Vendor": vendor.name, "Aliases": ", ".join(vendor.aliases) or "—", "Status": "Approved" if vendor.approved else "Not approved"} for vendor in vendors]), hide_index=True, use_container_width=True)
    else:
        st.caption("No vendors are configured yet.")

    st.divider()
    st.subheader("Purchase order limits")
    st.caption("The goods value and shipping allowance are the limits used by the existing PO amount and shipping checks.")
    purchase_orders = db.get_purchase_orders()
    po_by_number = {po.number: po for po in purchase_orders}
    po_options = ["Add a purchase order…", *po_by_number.keys()]
    current_po_choice = st.session_state.get("admin_po_choice", po_options[0])
    po_index = po_options.index(current_po_choice) if current_po_choice in po_options else 0
    po_choice = st.selectbox("Purchase order to edit", po_options, index=po_index, key="admin_po_choice")
    selected_po = po_by_number.get(po_choice)
    prefill_active = bool(st.session_state.get("admin_po_prefill_active") and selected_po is None)
    po_suffix = "new_prefill" if prefill_active else (selected_po.number if selected_po else "new")
    current_vendor_names = [vendor.name for vendor in db.get_vendors()]
    if selected_po and selected_po.vendor not in current_vendor_names:
        current_vendor_names.append(selected_po.vendor)
    prefilled_po_number = st.session_state.get(f"admin_po_number_{po_suffix}", "")
    prefilled_po_vendor = st.session_state.get(f"admin_po_vendor_{po_suffix}", "")
    prefilled_po_currency = st.session_state.get(f"admin_po_currency_{po_suffix}", "")
    default_po_number = selected_po.number if selected_po else prefilled_po_number
    default_po_vendor = selected_po.vendor if selected_po else prefilled_po_vendor
    if default_po_vendor and default_po_vendor not in current_vendor_names:
        current_vendor_names.append(default_po_vendor)
    default_po_currency = selected_po.currency if selected_po else (prefilled_po_currency if prefill_active else "USD")
    default_goods_limit = str(selected_po.value) if selected_po else ""
    default_shipping_limit = str(selected_po.shipping_allowance) if selected_po else ("" if prefill_active else "0")
    if st.session_state.get("pending_po_prefill"):
        pending_po = st.session_state["pending_po_prefill"]
        st.info(f"The invoice lists PO {pending_po['po_number']}, which is not in the current PO list.")
        st.caption("Prefill only the PO number, vendor, and currency. Enter the goods value and shipping allowance from the real purchase order.")
        st.button("Prefill PO form", on_click=_prefill_purchase_order, key="prefill_po_from_invoice")
    with st.form("admin_po_form"):
        po_number = st.text_input("Purchase order number", value=default_po_number, key=f"admin_po_number_{po_suffix}")
        if current_vendor_names:
            default_vendor_index = current_vendor_names.index(default_po_vendor) if default_po_vendor in current_vendor_names else 0
            po_vendor = st.selectbox("Vendor", current_vendor_names, index=default_vendor_index, key=f"admin_po_vendor_{po_suffix}")
        else:
            po_vendor = st.text_input("Vendor name", key=f"admin_po_vendor_{po_suffix}", help="Add a vendor above before creating a purchase order.")
        currency = st.text_input("Currency", value=default_po_currency, max_chars=3, key=f"admin_po_currency_{po_suffix}").strip().upper()
        goods_limit = st.text_input("Goods value limit (before tax)", value=default_goods_limit, key=f"admin_po_goods_{po_suffix}")
        shipping_limit = st.text_input("Shipping allowance", value=default_shipping_limit, key=f"admin_po_shipping_{po_suffix}")
        po_saved = st.form_submit_button("Save purchase order", type="primary")
    if po_saved:
        try:
            goods_amount = Decimal(goods_limit.strip().replace(",", ""))
            shipping_amount = Decimal(shipping_limit.strip().replace(",", ""))
            db.save_purchase_order(po_number.strip(), po_vendor, currency, goods_amount, shipping_amount, original_number=selected_po.number if selected_po else None)
            st.session_state["admin_notice"] = "Purchase order saved. Future invoice checks will use these limits."
            st.session_state.pop("admin_po_prefill_active", None)
            st.rerun()
        except (InvalidOperation, ValueError, KeyError) as exc:
            st.error(str(exc) or "Enter valid numeric limits for this purchase order.")
        except Exception:
            st.error("The purchase order could not be saved. Check that its number is unique and try again.")
    if selected_po:
        remove_po_confirm = st.checkbox("Confirm purchase order removal", key=f"remove_po_confirm_{selected_po.number}")
        if st.button("Remove purchase order", disabled=not remove_po_confirm, key=f"remove_po_{selected_po.number}"):
            try:
                db.delete_purchase_order(selected_po.number)
                st.success("Purchase order removed. Existing run history remains available.")
                st.rerun()
            except (ValueError, KeyError) as exc:
                st.error(str(exc))
            except Exception:
                st.error("This purchase order could not be removed. Try again or check whether it is referenced by history.")
    balances = db.po_balances()
    if balances:
        rows = [{"PO": row["number"], "Vendor": row["vendor"], "Curr": row["currency"], "Goods limit": _money(row["value"]), "Goods used": _money(row["used"]), "Goods left": _money(row["remaining"]), "Ship limit": _money(row["shipping_allowance"]), "Ship used": _money(row["shipping_used"]), "Ship left": _money(row["shipping_remaining"])} for row in balances]
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
    else:
        st.caption("No purchase orders are configured yet.")


st.sidebar.title("Invoice review desk")
page = st.sidebar.radio("Open", ["Process invoice", "Dashboard", "Admin"], key="main_page", on_change=_sidebar_page_changed, label_visibility="collapsed")
if page == "Process invoice":
    try:
        process_page()
    except Exception:
        st.error("This invoice screen could not finish loading. Your local data is still private; refresh the page and try again.")
elif page == "Dashboard":
    try:
        dashboard_page()
    except Exception:
        st.error("The dashboard could not load its saved run history. Refresh the page and try again; no invoice decision has been changed.")
else:
    try:
        admin_page()
    except Exception:
        st.error("The admin settings could not be loaded. Refresh the page and try again; no invoice decision has been changed.")
