# Invoice Review Demo

A local Streamlit case study for reviewing fictional vendor invoices against purchase orders. It reads PDFs locally using `pdfplumber` (digital PDFs) and Tesseract OCR (scanned PDFs), leaves unclear or missing fields blank for human review, and makes every business decision in deterministic Python rules. The demo database and all PDFs use made-up information.

## Run locally

Install Python 3.11 or newer. On Windows, install Tesseract OCR with `winget install --id UB-Mannheim.TesseractOCR -e --source winget`, then open a new PowerShell window. From this folder run:

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

On Windows, Tesseract must be available on `PATH`; if it is installed elsewhere, set `pytesseract.pytesseract.tesseract_cmd` in your local environment. Scanned PDFs produce an Error if Tesseract cannot be found.

## How the decision works

The reader extracts each field locally from selectable PDF text or Tesseract OCR. No external AI service or API key is used. Any missing, ambiguous, or low-confidence value stays blank (`Unreadable`) and sends the invoice to **Review**. Python runs all 10 checks with enough information: required fields, arithmetic, vendor approval, PO match, exact duplicate, revised invoice, possible duplicate, PO amount, shipping, and negative values. Reject wins; otherwise any review or unresolved check gives Review; only all-pass results approve.

The SQLite database is created in `data/invoice_demo.sqlite3` and seeded automatically when the vendor table is empty. Dashboard reset rebuilds tables and seeds demo history (and erases Admin changes). Error runs are recorded but do not add invoice history. Run and invoice history are inserted in one transaction. You can change the DB path with `INVOICE_DB_PATH`.

## Vendor and purchase order administration

Open **Admin** in the sidebar to add or edit vendors, aliases, and approval status, and to manage purchase orders, currencies, goods value limits, and shipping allowances. These values are saved in the same SQLite database that invoice review reads, so changes apply to the next invoice run. Vendor names and PO numbers are checked for normalized duplicates. A vendor rename keeps the previous name as an alias so saved history continues matching; records referenced by history cannot be deleted. The local demo has no sign-in or role controls, so this page is not access-controlled.

## Included demo PDFs

Sample PDFs are generated from fictional data with:

```powershell
python scripts/generate_samples.py
```

The two parser holdouts can be regenerated separately with:

```powershell
python scripts/generate_samples.py --holdouts --outdir tests/holdout
```

Reset the database before testing each sample to restore the exact starting history. Expected demo outcomes: happy path Approve; split PO Review because 21,000 exceeds 20,400; disguised duplicate Review; poor scan Review; exact duplicate Reject; unapproved vendor Reject.

## Tests

Run the automated suite with:

```powershell
python -m pytest -q
```

The unit tests cover rules, threshold boundaries, database seeding/reset, legacy saved-run compatibility, extraction behavior, and Admin flows.

## Known limits

OCR quality depends on scan quality and a local Tesseract installation. Skewed scans (e.g., 5 degrees without deskewing) and two-column merged PDF layouts can leave fields unreadable and route to **Review**. European comma-decimal amounts (`222,22`, `1.234,56`) are treated as unreadable rather than guessed. Real phone-camera photos (perspective warp, uneven lighting), rapid simultaneous UI double-clicks, and real third-party vendor PDFs have not been stress-tested. The reader leaves ambiguous or unreadable values blank; it does not infer missing amounts. This app has no login, email intake, or reviewer approval workflow. It is designed for local demonstration.
