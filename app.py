from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from PIL import Image

import db
from pipeline import process_pdf


ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title="Invoice review desk", page_icon="📄", layout="wide")

st.markdown("""
<style>
    .block-container {max-width: 1280px; padding-top: 2rem; padding-bottom: 3rem;}
    .hero {padding: 1.5rem 1.7rem; border-radius: 16px; background: linear-gradient(115deg,#eff6ff,#f8fafc); border: 1px solid #dbeafe; margin-bottom: 1.2rem;}
    .hero h1 {margin: 0 0 .35rem 0; color: #102a43; font-size: 2rem;}
    .hero p {color: #486581; margin: 0; font-size: 1.05rem;}
    .decision {padding: 1.2rem 1.4rem; border-radius: 14px; margin: .7rem 0 1.1rem; border: 1px solid;}
    .decision h2 {margin: 0; font-size: 1.8rem;}
    .decision p {margin: .35rem 0 0;}
    .approve {background:#ecfdf3;border-color:#86efac;color:#166534;}
    .review {background:#fffbeb;border-color:#fcd34d;color:#92400e;}
    .reject {background:#fef2f2;border-color:#fca5a5;color:#991b1b;}
    .error {background:#f1f5f9;border-color:#cbd5e1;color:#334155;}
    .muted {color:#627d98;font-size:.9rem;}
    [data-testid="stMetric"] {background:#f8fafc;border:1px solid #e2e8f0;padding:14px;border-radius:12px;color:#102a43 !important;}
    [data-testid="stMetric"] label,
    [data-testid="stMetric"] label p,
    [data-testid="stMetricValue"],
    [data-testid="stMetricValue"] div,
    [data-testid="stMetricDelta"] {color:#102a43 !important; opacity:1 !important;}
</style>
""", unsafe_allow_html=True)

try:
    db.initialize()
except Exception:
    st.error("The invoice database could not be opened. Please restart the app or ask the app owner to check the local data folder.")
    st.stop()


def _decision_box(run: Any) -> None:
    if run.error:
        st.markdown(f'<div class="decision error"><h2>Could not process this file</h2><p>{_safe(run.error)}</p></div>', unsafe_allow_html=True)
        return
    value = run.decision.value if run.decision else "Review"
    css = value.casefold()
    summary = {
        "Approve": "All supported checks passed. This invoice is ready for normal payment processing.",
        "Review": "At least one check needs a person to verify the invoice before payment.",
        "Reject": "A rejection check matched. Do not send this invoice for payment.",
    }.get(value, "Review this invoice.")
    action = {"Approve": "Next: continue with your usual payment process.", "Review": "Next: check the reasons and confirm the unclear details.", "Reject": "Next: resolve the rejection reason with the vendor or your AP lead."}.get(value, "Next: review the invoice details.")
    st.markdown(f'<div class="decision {css}"><h2>{value}</h2><p>{summary}</p><p><strong>{action}</strong></p></div>', unsafe_allow_html=True)


def _safe(value: Any) -> str:
    import html
    return html.escape(str(value))


def _money(value: Any, currency: str | None = None) -> str:
    if value is None:
        return "Unreadable"
    return f"{currency + ' ' if currency else ''}{value}"


def _field_rows(run: Any) -> list[dict[str, str]]:
    inv = run.invoice
    rows = []
    for name, label in (("vendor", "Vendor"), ("invoice_number", "Invoice number"), ("invoice_date", "Invoice date"), ("po_number", "PO number"), ("currency", "Currency"), ("subtotal", "Subtotal"), ("shipping", "Shipping"), ("tax", "Tax"), ("total", "Total")):
        value = getattr(inv, name)
        if name in {"subtotal", "shipping", "tax", "total"} and value is not None:
            value = _money(value, inv.currency)
        elif value is None:
            value = "Unreadable"
        rows.append({"Field": label, "Value": str(value), "Read as": str(run.field_sources.get(name, "unreadable"))})
    if inv.line_items:
        rows.append({"Field": "Line items", "Value": ", ".join(str(x) for x in inv.line_items), "Read as": "local"})
    return rows


def _show_run(run: Any) -> None:
    _decision_box(run)
    st.subheader("Invoice fields")
    st.dataframe(pd.DataFrame(_field_rows(run)), hide_index=True, use_container_width=True)
    if run.suggestions:
        st.warning("Unverified suggestions: " + "; ".join(f"{k.replace('_',' ')}: {v}" for k, v in run.suggestions.items()) + ". These values were not used in the decision.")
    if run.conflicts:
        st.warning("Reading conflicts: " + ", ".join(x.replace("_", " ") for x in run.conflicts) + ". The local reading was kept; please verify it.")
    if getattr(run, "ai_status", None):
        st.caption(f"AI reading: {run.ai_status}")
    elif getattr(run, "ai_called", False):
        st.caption("AI reading was attempted.")
    if run.reasons:
        st.subheader("What drove the decision")
        for reason in run.reasons:
            st.write(f"• {reason}")
    if run.checks:
        st.subheader("Every check")
        for check in run.checks:
            status = check.status.value if hasattr(check.status, "value") else str(check.status)
            icon = {"pass": "✅", "review": "⚠️", "reject": "⛔", "unresolved": "➖"}.get(status, "•")
            st.markdown(f"**{icon} {check.name} — {status.title()}**  \n{check.reason}")
    if run.error:
        st.caption("Error runs are saved for visibility and do not create a history decision.")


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
    st.info("Use made-up invoices for this demo. The Mistral free Experiment plan may use submitted requests to improve its services.")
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
    if uploaded is not None:
        display_name = uploaded.name
        with tempfile.NamedTemporaryFile(prefix="invoice_", suffix=".pdf", delete=False) as f:
            f.write(uploaded.getvalue())
            selected_path = uploaded_temp = Path(f.name)
    elif sample_name != "Choose a sample…":
        selected_path = sample_labels[sample_name]
        display_name = selected_path.name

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
                def on_progress(stage: str, detail: str) -> None:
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
                _show_run(run)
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
    if last and not selected_path:
        st.divider()
        st.subheader("Latest run")
        _show_run(last)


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
            rows.append({"PO": b["number"], "Vendor": b["vendor"], "Goods value": f'{b["currency"]} {b["value"]}', "Approved goods used": f'{b["currency"]} {b["used"]}', "Goods remaining": f'{b["currency"]} {b["remaining"]}', "Shipping allowance": f'{b["currency"]} {b["shipping_allowance"]}', "Shipping used": f'{b["currency"]} {b["shipping_used"]}', "Shipping remaining": f'{b["currency"]} {b["shipping_remaining"]}'})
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
        st.write("This clears run history and recreates the original demo vendors, purchase orders, and seeded history.")
        confirmed = st.checkbox("I understand that run history will be cleared", key="confirm_reset")
        if st.button("Reset demo data", disabled=not confirmed):
            db.reset()
            st.session_state.pop("latest_run", None)
            st.success("Demo data was reset.")
            st.rerun()


st.sidebar.title("Invoice review desk")
page = st.sidebar.radio("Open", ["Process invoice", "Dashboard"], label_visibility="collapsed")
if page == "Process invoice":
    try:
        process_page()
    except Exception:
        st.error("This invoice screen could not finish loading. Your local data is still private; refresh the page and try again.")
else:
    try:
        dashboard_page()
    except Exception:
        st.error("The dashboard could not load its saved run history. Refresh the page and try again; no invoice decision has been changed.")
