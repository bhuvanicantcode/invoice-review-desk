# Cross review and holdout observations

## Holdout results before fixes

Both holdout PDFs contain fictional data and were run separately against freshly reset seed data. These first results were reported to the primary agent before any holdout-specific correction.

### `holdout_receipt_style.pdf` — first run

- Fields: Acme Office Supplies; invoice A-411; date 2026-12-08; PO-1001; USD; subtotal 250.00; shipping 10.00; tax 23.40; total 283.40; no line items.
- Sources: all scalar fields local. Mistral was not called.
- Checks: Required fields pass; Arithmetic pass; Vendor pass; PO match pass; Exact duplicate pass; Revised invoice pass; Possible duplicate pass; PO amount pass (250.00 <= 10,200.00); Shipping pass (10.00 <= 200.00); Negative values pass; Reading conflicts pass.
- Decision: Approve.

### `holdout_remittance_style.pdf` — first run

- Fields: vendor unreadable; invoice N-519; date 2026-12-09; PO-1002; USD; subtotal 7,500.00; shipping 0.00; tax 1,350.00; total 8,850.00; no line items.
- Sources: vendor unreadable; other scalar fields local. Mistral was not called because the installed SDK did not yet import successfully.
- Checks: Required fields review; Arithmetic pass; Vendor unresolved; PO match review; Exact duplicate unresolved; Revised invoice unresolved; Possible duplicate unresolved; PO amount pass (12,000.00 + 7,500.00 = 19,500.00 <= 20,400.00); Shipping pass; Negative values pass; Reading conflicts pass.
- Decision: Review.

## Holdout results after fixes

Both holdouts were rerun against freshly reset seed data after the holdout layout was corrected and extractor dependencies were installed.

- `holdout_receipt_style.pdf`: all fields local; no Mistral call; all 11 checks pass; Approve.
- `holdout_remittance_style.pdf`: all fields local; no Mistral call; all 11 checks pass; Approve.

## Cross review

### Agent A reviewed Agent B

Agent A found and B fixed these issues:

1. Readable unapproved vendors now use normalized raw-name matching for duplicate checks when no listed vendor alias matches.
2. Possible duplicate is unresolved when neither PO nor date is readable.
3. PO amount and shipping are unresolved when invoice/history currency does not allow comparison or approved history has an unknown amount.
4. Dashboard PO balances compare normalized PO identifiers and display `Unknown` when approved amounts cannot be established.
5. Duplicate, revision, and possible-duplicate checks use only Approve and Review history, not Reject.
6. Nullable same-vendor history rows that could hide a duplicate/revision leave those checks unresolved.
7. Database enum storage now uses values such as `local`, with compatibility for prior `FieldSource.LOCAL` rows.

Agent A confirmed the rule, database, and enum fixes. The dashboard was also exercised after the legacy enum decoder was corrected.

### Agent B reviewed Agent A

- Added the missing pandas dependency used by the UI.
- Agent A added cleanup for uploaded temporary PDFs.
- The UI displays extracted field sources, AI status, unverified suggestions, conflicts, checks, and reasons. The local reader does not use sample-specific logic.
- Agent A's extractor tests cover labels, ambiguity, shipping default, suggestions, conflicts, local-text verification, and AI-call metadata.

## Verification

At this earlier checkpoint, `python -m pytest -q` — 34 passed. Final suite after the inline-header regression tests: 39 passed.

`MISTRAL_API_KEY` was present and no key value was printed. The API endpoint returned HTTP 402 (payment required), so the extractor retried and safely continued with local readings. No paid request was made and no successful model response was verified.

## Sample runs after generator fixes

Each sample below was run with a database reset to the two seeded approvals first.

- `happy_path.pdf`: Acme Office Supplies / A-300 / 2026-12-01 / PO-1001 / USD / 8,000.00 + 200.00 + 1,440.00 = 9,640.00; all fields local, Mistral not called; all 11 checks pass; Approve.
- `split_po.pdf`: Northwind Packaging / N-502 / 2026-12-02 / PO-1002 / USD / item lines 5,000.00 and 4,000.00 / 9,000.00 + 0.00 + 1,620.00 = 10,620.00; all fields local, Mistral not called; PO amount review (12,000.00 + 9,000.00 = 21,000.00 > 20,400.00), other checks pass; Review.
- `disguised_duplicate.pdf`: Globex IT Services / GX-2041-A / 2026-11-18 / PO-1003 / USD / 5,000.00 + 0.00 + 900.00 = 5,900.00; all fields local, Mistral not called; Possible duplicate review, other checks pass; Review.
- `poor_scan.pdf`: Acme Office Supplies / A-301 / 2026-12-04 / PO-1001 / USD / subtotal 1,500.00 / shipping 0.00 / tax 270.00 / total unreadable; Tesseract read local fields, Mistral attempted and failed with API unavailable after retries (HTTP 402 payment required); Required fields review, Arithmetic unresolved, Vendor pass, PO match pass, Exact duplicate unresolved, Revised invoice unresolved, Possible duplicate unresolved, PO amount pass, Shipping pass, Negative values unresolved, Reading conflicts pass; Review.
- `exact_duplicate.pdf`: Globex IT Services / GX-2041 / 2026-11-18 / PO-1003 / USD / 5,000.00 + 0.00 + 900.00 = 5,900.00; all fields local, Mistral not called; Exact duplicate reject, other checks pass; Reject.
- `unapproved_vendor.pdf`: Initech / I-77 / 2026-12-05 / no PO / USD / 700.00 + 0.00 + 126.00 = 826.00; readable fields local, Mistral not called; Vendor reject, PO match review, Exact duplicate pass, Revised invoice pass, Possible duplicate pass, PO amount and Shipping unresolved, remaining checks pass; Reject.

A separate no-key run used the poor scan with the key lookup disabled for that run only; the configured secret file was left untouched. It returned Review, `ai_called=False`, a clear “no API key is configured” status, total unreadable, and no processing error.

## New sample layout first results (before the next parser fix)

After changing the generator as requested, only the six samples were regenerated; holdouts stayed untouched. Each was run with fresh seed data and the Mistral key lookup disabled for the run, so no Mistral calls were made. This baseline was reported before Agent A's follow-up parser fix.

- `happy_path.pdf`: Acme Office Supplies; invoice A-300; date unreadable; PO-1001; USD; 8,000.00 / 200.00 / 1,440.00 / 9,640.00. Vendor, invoice number, PO and amounts were local. Required fields review; other checks pass. **Review**, unexpected; the side-by-side header text line caused the date label/value to be missed.
- `split_po.pdf`: Northwind Packaging; N-502; 2026-12-02; PO-1002; USD; 9,000.00 / 0.00 / 1,620.00 / 10,620.00 with 5,000.00 and 4,000.00 item lines. All fields local including `Tax (18%)`. PO amount review at 21,000.00 > 20,400.00; **Review**, expected.
- `disguised_duplicate.pdf`: Globex IT Services; GX-2041-A; 2026-11-18; PO-1003; USD; 5,000.00 / 0.00 / 900.00 / 5,900.00. All fields local; possible duplicate review; **Review**, expected.
- `poor_scan.pdf`: Acme Office Supplies; A-301; 2026-12-04; PO-1001; USD; subtotal 1,500.00 / shipping 0.00 / tax 270.00; total unreadable. Noisy, slightly rotated scan; all fields except total read locally. **Review**, expected.
- `exact_duplicate.pdf`: Globex IT Services; GX-2041; 2026-11-18; PO-1003; USD; 5,000.00 / 0.00 / 900.00 / 5,900.00. All fields local; exact duplicate reject; **Reject**, expected.
- `unapproved_vendor.pdf`: Initech; I-77; 2026-12-05; no PO; USD; 700.00 / 0.00 / 126.00 / 826.00. Vendor and all amounts local; Vendor reject; **Reject**, expected.

This first-result baseline is preserved above. Agent A subsequently fixed the generic inline header parsing; the final six-sample verification is recorded below.

## Final verification of requested layouts

After Agent A's generic inline header fix, the six regenerated samples were rerun from fresh seed data with Mistral key lookup disabled for each run. All expected outcomes now match:

- `happy_path.pdf`: vendor Acme Office Supplies from unlabeled letterhead; A-300; 2026-12-01; PO-1001; USD; 8,000.00 / 200.00 / 1,440.00 / 9,640.00. All fields local, all checks pass, Approve.
- `split_po.pdf`: vendor Northwind Packaging from unlabeled letterhead; N-502; 2026-12-02; PO-1002; USD; 9,000.00 / 0.00 / 1,620.00 / 10,620.00; item lines 5,000.00 and 4,000.00. Tax (18%) read locally. PO amount review at 21,000.00 > 20,400.00; Review.
- `disguised_duplicate.pdf`: vendor Globex IT Services from unlabeled letterhead; GX-2041-A; 2026-11-18; PO-1003; USD; 5,000.00 / 0.00 / 900.00 / 5,900.00. All fields local; possible duplicate review; Review.
- `poor_scan.pdf`: Acme Office Supplies; A-301; 2026-12-04; PO-1001; USD; subtotal 1,500.00 / shipping 0.00 / tax 270.00; total unreadable. All other fields local despite slight rotation and noise; Review.
- `exact_duplicate.pdf`: Globex IT Services; GX-2041; 2026-11-18; PO-1003; USD; 5,000.00 / 0.00 / 900.00 / 5,900.00. All fields local; exact duplicate reject; Reject.
- `unapproved_vendor.pdf`: Initech from unlabeled letterhead; I-77; 2026-12-05; no PO; USD; 700.00 / 0.00 / 126.00 / 826.00. Readable fields local; vendor reject; Reject.

Both separate holdouts were freshly reset and rerun with Mistral disabled: all fields local, all 11 checks pass, Approve.

### Focused extractor review

Reviewed Agent A's changed extractor and synthetic parser tests. The changes add generic inline/aligned label parsing, a percentage suffix for tax labels, P.O. Box exclusion, and a filtered first plausible unlabeled letterhead candidate. There is no logic keyed to sample vendors, invoice numbers, or filenames, and no business-rule changes. Agent A's parser suite passes 13 tests.

Final full suite: `python -m pytest -q` — 39 passed. The earlier Mistral-enabled baseline request retried three times; each attempt returned HTTP 402. No successful response or paid request was observed.

## Approved legal-ending vendor rule update

Per root's approval, vendor matching and duplicate/revision/possible-duplicate comparisons now ignore terminal `Ltd`, `Limited`, `Inc`, `LLC`, and `Pvt Ltd`, including punctuation variants. Invoice and PO number normalization is unchanged. Added rule tests cover approved vendor names with each ending, exact duplicates, revised invoices, and possible duplicates across changed endings. `AGENTS.md` sections 4 and 6 document the update. Latest `python -m pytest -q` — 43 passed.

## Final parser follow-up from root probes

Root's pre-fix probes found these parser failures before Agent A's latest changes: multiple plausible letterhead lines incorrectly selected the first; greeting/sentence text was accepted as a vendor; the Invoice Date candidate was incorrectly taken from Due Date (2026-12-15); a side-by-side From / Bill To header selected `Bill To`; and IGST/CGST/SGST tax components were unreadable. Agent A added generic ambiguity/greeting guards, Date/Due boundaries, From/Bill To column boundaries, and Indian tax extraction. The changes do not use fixture-specific text.

### Final verification after those fixes

With fresh seed data and key lookup disabled for each run, all six regenerated samples and both untouched holdouts returned their expected outcomes with no errors:

- Happy path: local date 2026-12-01; all 11 checks pass; Approve.
- Split PO: local `Tax (18%)` amount 1,620.00; PO amount review at 21,000.00 > 20,400.00; Review.
- Disguised duplicate: possible duplicate review; Review.
- Poor scan: every field except total local; Review.
- Exact duplicate: exact duplicate reject; Reject.
- Unapproved vendor: vendor reject; Reject.
- Both holdouts: all fields local, all 11 checks pass; Approve.

The approved vendor legal-ending behavior remains covered by rule tests for all five endings and each duplicate comparison type. Final full suite: `python -m pytest -q` — 49 passed. Agent A's extractor suite: 19 passed.

## Final generic letterhead heuristic review

Agent A's last extractor update restricts unlabeled vendor candidates to a single all-caps or proper-case company-name shape and rejects greeting/sentence openings, including the synthetic `We ship parts worldwide` case. It also keeps the already-reviewed generic Date/Due and From/Bill To column boundaries. Cross-review found no sample-specific vendor/invoice/file checks and no change to business decision logic. The terminal legal-ending vendor comparison rule remains in `rules.py` and is covered by tests; the extractor only reads the printed vendor text.

Latest verification: `python -m pytest -q` — 49 passed. The six regenerated samples and both holdouts retain their expected outcomes with fresh resets and Mistral disabled.

## Final IGST rate syntax review

Agent A expanded the tax-label rate suffix to accept both `(18%)` and `@ 18%`; the IGST and CGST/SGST regression fixtures now use the requested `@` syntax. The regex remains label extraction only: it reads the amount following the rate and the existing local tax component logic remains unchanged. No sample-specific parsing or decision-rule changes were found. Verification: extractor tests 19 passed; full suite 49 passed.
