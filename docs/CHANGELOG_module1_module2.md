# Module 1 & Module 2 – Audit, Changes and Validation (2026-12-13)

## Module 1 – `notebooks/01_data_generation.ipynb`

### Issues found
| # | Issue | Impact |
|---|---|---|
| 1 | `payment_method` was drawn without looking at the patient's `insurance_type`. **14,221 of 86,887 payments** were "Insurance claim" from **Self-pay** patients. | Logically impossible records; misleading payment-method and insurance analysis. The notebook text said it "models insurance/self-pay differently", but the code did not. |
| 2 | The real-data cell looked for `noshowappointments-kagglev2-may-2016.csv`, but the file on disk is `KaggleV2-May-2016.csv`. | The real dataset was never prepared; `data/processed/real/` was empty. |

### Changes
1. **Payment fix (cell 18):** after the original random draw, Self-pay rows with "Insurance claim" are reassigned to Cash/Card/Bank transfer using a **separate** generator (`default_rng(RANDOM_SEED + 1)`). The main random stream is unchanged, so every other value in every table is identical to before.
2. **Validation (cell 24):** new assertions: exactly one payment per completed appointment; Paid ⇒ collected = billed; Pending ⇒ collected = 0; no Self-pay insurance claims.
3. **Real data (cells 31–32):** accept either Kaggle file name. The prepared copy is now written to `data/processed/real/real_no_show_prepared.csv` (110,527 rows, no-show rate 20.19%).
4. Markdown in cell 17 updated to describe the insurance rule.

### Data regeneration
- Before the change, the unmodified notebook was re-run in an isolated folder. All 10 outputs were **byte-identical** to the committed files, which shows the generator is deterministic.
- The original files were backed up to `data/raw/synthetic_backup_v1_20261213/` (git-ignored).
- After the fix, **only `payments.csv` changed**, and only its `payment_method` column (14,221 rows). The other 9 synthetic files are byte-identical to the originals.

New payment-method mix: Card 36,221 · Cash 29,364 · Bank transfer 12,765 · Insurance claim 8,537.

## Module 2 – `notebooks/02_data_cleaning.ipynb`

### Fixes to existing cells
- **Merge (section 5):** the previous merge joined every column of every table, producing duplicated columns (`branch_id_doctor`, `data_provenance_patient`, …; 45 columns). It now selects only the descriptive columns and uses `validate=` on every join. Payments and survey responses are also attached (one-to-one).
- **Validation (section 5):** now asserts row preservation, unique IDs, no missing lookups, and that payments align with completed visits.
- **Data quality (section 4):** added a check proving that the 13,113 missing operational values belong only to cancelled/no-show appointments (structural, not errors).
- **KPIs (section 6):** added doctors, branches, departments, billed, collected, collection rate, survey response rate and average satisfaction; the table is exported.
- **Outcome chart:** colours, value/percentage labels, saved to file.
- Typos fixed ("oppointment", "missng", "processes", "The IDs acts").
- Section 7 previously had a heading only; it is now implemented.

### New sections (7–18)
7 Patient demographics & lead time · 8 Branch & department demand · 9 No-show & cancellation (incl. SMS × lead-time confounding) · 10 Waiting time · 11 Consultation duration · 12 Monthly/weekday/hourly demand · 13 Doctor workload & utilisation · 14 Revenue (incl. estimated unrealised revenue from no-shows) · 15 Satisfaction (with response-rate caveats) · 16 Outliers (IQR + business rules; flagged, not removed) · 17 Export & output verification · 18 Key findings, recommendations, limitations.

### Outputs
- `data/processed/eda/`: 31 CSV tables + `appointments_enriched.csv` (100,000 × 57) + `eda_manifest.json`.
- `reports/figures/`: 18 PNG charts.

## Added files
- `src/validate_synthetic_data.py` – 72 independent checks (keys, FKs, dates, queue arithmetic, schedule slots, double-booking, payments, satisfaction, provenance).
- `docs/CHANGELOG_module1_module2.md` – this file.

## Validation results
| Check | Result |
|---|---|
| `01_data_generation.ipynb`, fresh kernel | All 17 code cells ran in order; 0 errors; "ALL VALIDATION CHECKS PASSED" |
| `02_data_cleaning.ipynb`, fresh kernel, after 01 | All 37 code cells ran in order; 0 errors; 0 warnings |
| `src/validate_synthetic_data.py` | 72/72 checks passed (was 71/72 before the payment fix) |
| Raw data modified by EDA | No: SHA-256 fingerprints identical before and after (asserted in the notebook) |
| Reproducibility | Two consecutive EDA runs produced byte-identical tables and figures |
| Charts | 18/18 saved and displayed inline |
