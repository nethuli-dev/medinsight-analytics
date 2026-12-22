# MedInsight Analytics

### Healthcare Appointment Analytics & Hospital Operations Intelligence

## Project Overview

MedInsight Analytics is a healthcare data analytics and business intelligence project. It explores hospital appointment patterns, patient no-shows, waiting times, doctor utilisation, departmental demand and operational performance.

The project uses Python, SQL and Power BI to turn appointment data into insights and recommendations that can support better hospital management decisions.

> **Data notice:** the main dataset is **synthetic**. It simulates a hospital network and is not real patient or hospital data. All results describe the simulation, not a real hospital.

## Business Problem

Hospitals lose capacity and patient goodwill when appointments are not managed well:

- **No-shows and cancellations** leave booked slots empty and waste doctor time.
- **Long waiting times** lower patient satisfaction.
- **Uneven doctor workloads** leave some doctors overloaded while others are under-used.
- **Unpredictable demand** makes it hard to plan staff and clinic sessions.

Managers need clear, data-driven answers: where capacity is lost, when demand peaks, which departments are under pressure and what can be improved.

## Project Objectives

- Analyse hospital appointment trends and operational performance.
- Identify departments with high patient demand and waiting times.
- Analyse appointment cancellations and patient no-shows.
- Predict appointment no-shows using machine learning.
- Explore doctor workload and resource utilisation.
- Forecast future appointment demand.
- Develop data-driven recommendations for improving hospital operations.

## Dataset Overview

| Dataset | Type | Size | Status |
|---|---|---|---|
| Hospital network operations data | **Synthetic** (generated in this project) | 100,000 appointments in 2025 | Main dataset used for all analysis |
| Kaggle "Medical Appointment No Shows" (Brazil, 2016) | Real, public | 110,527 appointments | Prepared only; not yet analysed |

**Synthetic dataset.** The simulated network has 4 branches, 8 departments, 49 doctors and 25,000 patients, using Sri Lanka-inspired assumptions and amounts in LKR. It includes appointments, doctor schedules, payments and patient satisfaction tables. Generation is seeded (seed 42), so the data can be recreated exactly. Every synthetic record table is labelled `data_provenance = SYNTHETIC_SIMULATION`. The exception is `capacity_audit.csv`, a small synthetic capacity summary (one row per branch and department) with no row-level provenance column. It is listed as synthetic in `dataset_metadata.json`. File checksums are in `data/raw/synthetic/SHA256SUMS`.

**Public dataset.** ["Medical Appointment No Shows"](https://www.kaggle.com/datasets/joniarroba/noshowappointments) by Joni Hoppen (Kaggle user `joniarroba`), who also asks for credit to Aquarela Analytics. It is licensed under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/): free to share and adapt with attribution, for non-commercial use only, and adaptations must use the same licence. The original file is kept unchanged in `data/raw/real/`. Source details and its checksum are in `data/raw/real/SOURCE.md`. Module 1 writes a separate prepared copy with standardised column names and five added columns, generated locally and not stored in the repository:

| Added column | Meaning |
|---|---|
| `no_show` | 1 if the patient missed the appointment, otherwise 0 |
| `lead_time_days` | Days between booking and appointment |
| `age_valid` | False if age is outside 0–110 |
| `date_order_valid` | False if the appointment date is before the booking date |
| `data_provenance` | Always `REAL_PUBLIC_DATA_BRAZIL_2016` |

Questionable records are flagged, not removed. The dataset has been prepared but not yet analysed.

Real and synthetic data are kept in separate folders and are never combined.

## Tools and Technologies

**Main data analytics tools**

| Tool | Use in this project |
|---|---|
| Python | Data generation, cleaning, analysis and modelling |
| pandas and NumPy | Data manipulation and calculations |
| Matplotlib and Seaborn | Charts and visualisations |
| Jupyter Notebook | Step-by-step analysis notebooks |
| SQL (DuckDB) | Business analytics queries: star schema, data-quality checks, KPIs, CTEs and window functions |
| Power BI | Seven-page dashboard built in Power BI Service from a prepared Excel source workbook |

**Advanced analytical techniques**

- Statistical analysis (distributions, outlier detection, group comparisons)
- Machine learning with scikit-learn (logistic regression, decision trees, random forests, gradient boosting)
- Time-series forecasting (seasonal baselines, Holt-Winters, machine learning models)
- Operations research / mixed-integer linear programming (experimental extension; see [Future Development](#future-development--advanced-operations-optimization))

## Analytical Workflow

| Stage | What it does | Notebook | Status |
|---|---|---|---|
| 1. Synthetic data generation | Creates realistic simulated appointment and hospital operations data, plus a prepared copy of the public dataset | `01_data_generation.ipynb` | Complete |
| 2. Exploratory data analysis | Explores appointment trends, no-shows and cancellations, waiting times, doctor utilisation, departmental demand, revenue and satisfaction; flags outliers | `02_data_cleaning.ipynb` | Complete |
| 3. Data cleaning & feature engineering | Checks data quality, handles missing values, creates analytical features and prepares model-ready datasets, with documented decisions | `03_data_cleaning_feature_engineering.ipynb` | Complete |
| 4. No-show prediction | Additional analysis: estimates how likely a booking is to be missed | `04_noshow_prediction.ipynb` | Complete |
| 5. Appointment demand forecasting | Uses past booking patterns to estimate daily demand 1–7 days ahead, for capacity and staff planning | `05_demand_forecasting.ipynb` | Complete |
| 6. Operations optimisation (experimental) | Explores staff rostering, workload balancing and what-if scenarios with mathematical optimisation; an extension outside the main analytics workflow (see [Future Development](#future-development--advanced-operations-optimization)) | `06_operations_optimization.ipynb` | Experimental |
| 7. SQL business analytics | Builds a DuckDB star schema from the synthetic data, runs 67 data-quality checks and answers KPI questions with joins, aggregations, CTEs and window functions | – (SQL files in `sql/`, run by `src/sql_analytics.py`) | Complete |
| 8. Power BI dashboard | Seven-page interactive report of hospital KPIs, trends and forecast backtest accuracy, built in Power BI Service from an Excel workbook of the validated SQL and forecasting outputs | – (workbook built and validated by `src/powerbi/`) | Complete |
| 9. Business insights & recommendations | Turns findings into management recommendations | `02_data_cleaning.ipynb` (section 18) | Started: initial recommendations from the EDA; a consolidated report is planned |

## Key Analytical Results

All figures come from the **synthetic** dataset. They show what the analysis can reveal, not facts about a real hospital.

**Exploratory data analysis**

- 86.9% of bookings were completed, 7.7% were no-shows and 5.4% were cancelled, leaving 13,113 booked slots unused.
- The no-show rate rises from 6.3% for same-day bookings to 17.0% for bookings made 31–90 days ahead.
- Across the network, 45.7% of available doctor slots were booked; individual doctors ranged from 22% to 69%.
- Average satisfaction falls from 4.44/5 for patients who did not wait to 3.79/5 for waits over 30 minutes.
- No-shows are associated with an estimated LKR 36.0M of potential billing. This is an estimate, not confirmed lost revenue.

**SQL business analytics:** all 67 data-quality checks pass, and the KPIs are defined in SQL with explicit denominators.

- The no-show rate is 7.72% of all bookings (8.16% if cancellations are excluded).
- Booking utilisation is 45.74% and attended utilisation 39.74%. Clinical-time utilisation is 30.46%, which assumes each slot lasts 30 minutes. That slot length is an assumption based on this dataset's 30-minute scheduling grid, not a universal standard.
- LKR 406.02M was billed and 93.93% collected. The LKR 24.63M still uncollected is a pending billed balance, not overdue receivables: the data has no payment dates.
- Satisfaction averages 4.38/5, but only 34.19% of completed visits answered the survey.
- Group comparisons (for example, SMS reminders) are descriptive associations, not causes.

**No-show prediction:** the selected logistic regression model performs only modestly (ROC-AUC 0.594). A simple model that uses only booking lead time performs about as well (ROC-AUC 0.597), so lead time is the main warning sign in this data.

**Demand forecasting:** forecasts of total daily network bookings, 1–7 days ahead, were tested on the final 54 days of 2025, a period kept aside until the model was chosen. The error measure is WAPE: total forecast error as a percentage of total actual bookings (lower is better).

| Model (same test period, network level) | WAPE |
|---|---|
| Selected model: booking rate of the last 4 weeks applied to the upcoming roster | 3.3% |
| Backup model: average of past same weekdays (no roster needed) | 3.1% |
| Simple baseline: same weekday last week | 4.7% |

Both models beat the simple baseline. The model chosen on the validation period did slightly worse on test than the simpler backup, and its uncertainty ranges were too narrow (95% ranges covered only 89% of actual values, averaged across the four reporting levels).

Detailed methods and limitations:

- Data cleaning & feature engineering: [feature documentation](docs/MODULE3_FEATURE_DOCUMENTATION.md), [data dictionary](docs/MODULE3_DATA_DICTIONARY.md), [validation report](docs/MODULE3_VALIDATION_REPORT.md)
- No-show prediction: [docs/MODULE4_NOSHOW_PREDICTION.md](docs/MODULE4_NOSHOW_PREDICTION.md)
- Demand forecasting: [docs/MODULE5_DEMAND_FORECASTING.md](docs/MODULE5_DEMAND_FORECASTING.md)
- SQL business analytics: [docs/MODULE7_SQL_ANALYTICS.md](docs/MODULE7_SQL_ANALYTICS.md)
- Power BI dashboard: [docs/MODULE8_POWER_BI.md](docs/MODULE8_POWER_BI.md)

## Power BI Dashboard

The dashboard is complete: a seven-page report authored in Power BI Service. Its data source is `powerbi/medinsight_powerbi_source.xlsx`, an Excel workbook that `src/powerbi/build_workbook.py` prepares from the Module 7 SQL outputs and the Module 5 forecast backtest results. `src/powerbi/validate_workbook.py` checks it cell by cell against those files. The dashboard displays the tested SQL values rather than recalculating them.

| Page | What it shows |
|---|---|
| Executive Overview | Headline KPIs (appointments, unique patients, completion and no-show rates, billed and collected amounts, collection rate, average satisfaction), monthly bookings and cancellations, and bookings by branch |
| Branch Performance | Bookings, completion rate, no-show rate and booking slot utilisation by branch; branch × department matrices of no-show rate and completed appointments |
| Department & Doctor Performance | Department performance and utilisation charts, and doctor performance charts filtered by branch and department slicers |
| Appointments & No-Shows | No-show rates on two labelled bases (7.72% of all bookings, 8.16% if cancellations are excluded), by a selected factor and by booking lead time; lead time by department |
| Revenue & Payments | Billed, collected and pending amounts and collection rate by branch, department, payment method, insurance type or payment status; estimated potential billing from no-shows |
| Monthly Trends | January–December 2025 trends in bookings, cancellations, no-shows, revenue, completion and no-show rates, satisfaction and survey response rate |
| Forecast Accuracy – Backtesting | How accurate the 1–7-day demand forecasts were on the held-out 2025 test period: model comparison, error by branch and department, a 7-day example and interval coverage |

- **Synthetic data:** every page carries a synthetic-data disclaimer. The figures describe the simulated hospital network, not real hospital performance.
- **Historical backtesting, not a forecast:** the forecasting page compares past forecasts with actual 2025 bookings. It does not provide live forecasts or predictions for 2026.
- Factor comparisons are descriptive, not causal; the no-show billing figure is an estimate of potential billing, not confirmed lost revenue; satisfaction covers survey respondents only.

## Expected Business Value

If applied to real hospital data, this type of analysis could help managers:

- Target no-show prevention, such as reminders for bookings made far in advance.
- Reduce waiting times by adjusting slot lengths where consultations often overrun.
- Balance doctor sessions to match demand.
- Plan clinic capacity using demand forecasts.
- Track hospital performance through a single KPI dashboard.

## Future Development – Advanced Operations Optimization

An experimental extension explores how appointment operations could be optimised:

- Doctor scheduling optimisation
- Workload balancing between doctors
- Appointment capacity allocation
- Appointment respacing during the day
- What-if operational simulations
- Mathematical optimisation using mixed-integer linear programming (MILP)

An experimental implementation already exists in the repository: `src/operations_optimization.py`, `notebooks/06_operations_optimization.ipynb`, its tests, reports in `reports/optimization/` and documentation in `docs/MODULE6_OPERATIONS_OPTIMIZATION.md`. It appears as stage 6 in the [Analytical Workflow](#analytical-workflow) but sits outside the main data analytics workflow and is kept as an advanced extension for further exploration. It runs on the synthetic data only and has not been validated in a real hospital.

Possible future engineering extensions (planned, not started): a PostgreSQL database, an API and a web front end.

## Project Structure

```
data/
  raw/synthetic/      Synthetic hospital tables (Module 1)
  raw/real/           Public Kaggle dataset, unchanged
  processed/          Cleaned and analysis-ready data (generated locally, not stored in the repository)
notebooks/            Analysis notebooks, run in numbered order
sql/                  SQL schema, data-quality checks and analysis queries (Module 7, DuckDB)
src/                  Reusable Python code for cleaning, modelling, forecasting, SQL analytics and data validation
models/               Saved no-show and forecasting models; optimisation settings
reports/              Charts and result tables for each stage
docs/                 Detailed documentation for each module
tests/                Automated tests for Modules 1–7 (see Testing below)
```

The notebooks `03_eda.ipynb`, `04_machine_learning.ipynb` and `05_forecasting.ipynb` are empty placeholders and are not used.

## How to Run

The project uses Python 3.14 (see `.python-version`). The pinned packages need Python 3.12 or newer, but only Python 3.14.3 has been tested. There are two ways to install the packages:

- **Recommended (reproducible):** `pip install -r requirements-lock.txt` installs every package, including indirect dependencies, at the exact versions verified on Python 3.14.3 and macOS.
- **Alternative:** `pip install -r requirements.txt` installs only the direct dependencies at exact versions and lets pip choose their sub-dependencies.

XGBoost is not required and is not part of the supported setup.

A fresh clone already contains all raw data: the 10 synthetic files and the original Kaggle file. Everything under `data/processed/` is generated locally, so run the steps below in order. Step 1 rebuilds the synthetic files (byte-identical, seed 42) and creates the prepared Kaggle copy. To check the synthetic files without regenerating them, run `cd data/raw/synthetic && shasum -a 256 -c SHA256SUMS`.

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements-lock.txt   # recommended; use only one install option (see above)

# 1. Generate the synthetic dataset and prepare the public dataset (seed 42)
cd notebooks
jupyter nbconvert --to notebook --execute --inplace 01_data_generation.ipynb

# 2. Exploratory data analysis
jupyter nbconvert --to notebook --execute --inplace 02_data_cleaning.ipynb

# 3. Data cleaning and feature engineering
cd .. && python src/module3_pipeline.py

# 4. No-show prediction
python src/noshow_model.py

# 5. Demand forecasting
python src/demand_forecasting.py

# Optional: experimental operations optimisation (needs step 5 outputs)
python src/operations_optimization.py

# 7. SQL business analytics (needs only the raw synthetic files; writes reports/sql/)
python src/sql_analytics.py

# Optional: automated tests (the earlier steps are not needed; see Testing below)
python -m unittest discover -s tests -v
```

Steps 3–5 can also be run through their notebooks (`03_…`, `04_…`, `05_…`) with the same `jupyter nbconvert` command. `--inplace` overwrites each notebook's saved outputs with the new run.

## Testing

The tests use Python's built-in `unittest` (no extra packages). Run them from the project root:

```bash
# Fast tests: about 2 minutes
python -m unittest discover -s tests -v

# Fast tests plus the opt-in slow tests: about 8 minutes
MEDINSIGHT_SLOW_TESTS=1 python -m unittest discover -s tests -v
```

Use the `discover -s tests` form shown above. The test files share a helper module, `tests/helpers.py`, so running a single file as `python -m unittest tests.test_noshow_model` is not supported; run one file with `python -m unittest discover -s tests -p test_noshow_model.py -v` instead. Slow tests run only when `MEDINSIGHT_SLOW_TESTS` is exactly `1`.

**Fast tests (run every time):**

| File | Covers |
|---|---|
| `test_synthetic_data.py` | Module 1 data: the 72 validator checks on the committed files, SHA-256 checksums, metadata and provenance labels, and that the validator catches deliberately broken data |
| `test_module3_pipeline.py` | Module 3: cleaning, data-quality checks, feature engineering, patient history that uses only earlier appointments, leakage prevention, chronological splits, preprocessing, and a full pipeline run |
| `test_noshow_model.py` | Module 4: metrics and thresholds against hand-calculated values, leakage and chronology guards, the model-selection rule, saving and loading, and that the committed model reproduces its reported test results |
| `test_demand_forecasting.py` | Module 5: input validation, features, chronological splits, forecasting models, metrics and prediction intervals |
| `test_operations_optimization.py` | Module 6 (experimental): staff rostering, demand balancing between clinics, assignment, scenario simulation and saved outputs |
| `test_sql_analytics.py` | Module 7: source checksums and DuckDB file-access restriction, star schema, the 67 quality checks, 1,765 exported values against an independent Python recalculation, double counting, all-or-nothing publishing, and unchanged source data |

**Slow tests (opt-in):**

| File | Covers |
|---|---|
| `test_synthetic_data.py` | Notebook 01 regenerates the 10 synthetic files byte-identical to `SHA256SUMS` |
| `test_noshow_model.py` | The full Module 4 training run (18 models) reproduces the committed results and reports |
| `test_notebooks.py` | Notebooks 02, 03 and 04 run end to end; their outputs match the committed docs and reports, and the expected figures are created |

**What the tests change:** nothing in the project. Tests that generate data, models or reports write only to temporary folders, which are deleted afterwards, and several tests check that the committed files are unchanged.

**Fresh clone:** the tests do not need `data/processed/`. Tests that need Module 3 outputs regenerate them in a temporary folder from the committed raw data. The only exception is two Module 5 tests (`TestRealDataset`), which are skipped until step 3 of How to Run has created `data/processed/module3/`.

**Reproducibility:** many tests compare results exactly: file hashes, byte-identical reports and documents, model metrics to many decimal places, and loading the saved model. These exact results are expected in the locked environment: Python 3.14 with `requirements-lock.txt` (verified on macOS with Python 3.14.3). On another platform, or with different library versions (for example after installing `requirements.txt` instead of the lock file), some exact comparisons may fail even though the code is correct. Re-running `python src/noshow_model.py` also rewrites one text field in `models/noshow/model_metadata.json` (`xgboost_note`), which records why XGBoost was unavailable on that machine.

## Data Disclaimer and Limitations

- **Synthetic data:** the hospital network data is simulated. All findings describe the simulation and must be validated on real data before being used for decisions.
- **Public dataset:** the Kaggle dataset has only been prepared, not analysed. It is used under CC BY-NC-SA 4.0 (non-commercial, attribution required).
- **No-show model:** predictive performance is modest and close to a simple lead-time-only model.
- **Demand forecasts:** accuracy was measured on synthetic data; the selected model did not beat the simpler backup on test, and its uncertainty ranges are too narrow.
- **Operations optimisation:** an experimental extension that has not been validated in a real hospital.
- **SQL analytics:** clinical-time utilisation assumes 30-minute slots. The no-show figure is an estimate of potential billing, not confirmed lost revenue, and the pending balance is not overdue receivables.
- This is an educational portfolio project, not a production system.
