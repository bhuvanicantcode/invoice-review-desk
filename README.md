# Invoice Review Demo

A local Streamlit case study for reviewing fictional vendor invoices against purchase orders. It reads PDFs locally first, uses Mistral only when a required reading is unclear or arithmetic does not reconcile, and makes every business decision in deterministic Python rules. The demo database and all PDFs use made-up information.

## Run locally

Install Python 3.11 or newer. On Windows, install Tesseract OCR with `winget install --id UB-Mannheim.TesseractOCR -e --source winget`, then open a new PowerShell window. From this folder run:

```powershell
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

On Windows, Tesseract must be available on `PATH`; if it is installed elsewhere, set `pytesseract.pytesseract.tesseract_cmd` in your local environment. Scanned PDFs produce an Error if Tesseract cannot be found.

For Mistral fallback, put the key in `.streamlit/secrets.toml`:

```toml
MISTRAL_API_KEY = "paste-key-here"
```

The app can also read `MISTRAL_API_KEY` from the process environment. The key file is gitignored. A no-key run remains local-only and clearly reports that AI was not called. Mistral's free Experiment plan may use requests for model training, so the app and sample generator use fictional invoices only.

## How the decision works

The reader extracts each field from selectable PDF text or local Tesseract OCR. Mistral can offer values only when needed. A suggestion is accepted only when that same value appears in local text, and a clear local value is never replaced. Python then runs all checks with enough information: required fields, arithmetic, vendor approval, PO match, duplicate checks, PO amount, shipping, negative amounts, and reading conflicts. Reject wins; otherwise any review or unresolved check gives Review; only all-pass results approve.

The SQLite database is created in `data/invoice_demo.sqlite3` and seeded automatically when the vendor table is empty. Dashboard reset rebuilds tables and seeds demo history. Error runs are recorded but do not add invoice history. Run and invoice history are inserted in one transaction. You can change the DB path with `INVOICE_DB_PATH`.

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

The unit tests cover rules, threshold boundaries, database seeding/reset, extraction behavior, and generated PDFs. Holdout PDFs are exercised separately as end-to-end parser checks.

## Known limits

OCR quality depends on scan quality and a local Tesseract installation. The reader leaves ambiguous or unverifiable values blank; it does not infer missing amounts. This app has no login, email intake, or reviewer approval workflow. It is designed for local demonstration and does not include hosting configuration.

During local verification, the configured Mistral key reached the API but the account returned HTTP 402 (payment required). No paid request was made and a successful model response could not be verified. The app retried and safely continued with local readings, leaving unclear values unreadable.

