# MedInsight Analytics

**Hospital appointment analytics, from raw data to an executive dashboard.**

MedInsight Analytics is an end-to-end data analyst and business intelligence portfolio project. It looks at a simulated four-branch hospital network's 100,000 appointments in 2025 and asks where capacity goes unused, who misses appointments, how revenue is collected, how patients rate their visits, and how far ahead demand can be forecast. The work runs from data generation and cleaning, through SQL analytics, machine learning and forecasting, to a Power BI report and a Streamlit executive dashboard with a welcome page and eight analytical sections.

> **Data notice:** the hospital dataset is **synthetic**. It was generated for this project and does not describe a real hospital, real patients or real staff. Every figure below describes the simulation, not real hospital outcomes.

![Home page of the Streamlit dashboard: a hero banner with the title MedInsight Analytics, a photo of a doctor talking with a patient in a hospital bed and an Explore the Platform button; four photo cards for Patient Experience, Clinical Operations, Hospital Performance and Data Intelligence; a Get Started banner; and the footer note that this is a synthetic project, not a live hospital information system](assets/dashboard/00-home-page.png)

*Home page of the Streamlit dashboard: the welcome page it opens on, with links into the eight analytical sections. It shows no figures; the results start on the Executive Summary below.*

![Executive Summary page of the Streamlit dashboard: page header, synthetic-data notice, six headline KPI cards and the start of the outcome and monthly bookings charts](assets/dashboard/01-executive-summary.png)

*Executive Summary page of the Streamlit dashboard, which runs locally (see [Run it locally](#run-it-locally)).*

## At a glance

| | Result (synthetic 2025 data) |
|---|---|
| **Appointments** | 100,000 bookings: 86.89% completed, 7.72% no-shows, 5.39% cancelled |
| **Capacity** | 45.74% of available doctor slots were booked; 13,113 booked slots went unused |
| **Revenue** | LKR 406.02M billed, 93.93% collected |
| **Patient experience** | Average satisfaction 4.38 / 5, from the 34.19% of completed visits that answered the survey |
| **No-show prediction** | ROC-AUC 0.594: **not better** than a simple rule based only on booking lead time (0.597) |
| **Demand forecasting** | 3.32% error (WAPE) for daily network bookings, but 18.79% for individual clinics, in a 2025 backtest |
| **Data quality** | All 67 SQL data-quality checks pass; 633 automated tests |

## Contents

- [Executive dashboard](#executive-dashboard)
- [Objectives and business questions](#objectives-and-business-questions)
- [Data scope and provenance](#data-scope-and-provenance)
- [Workflow and modules](#workflow-and-modules)
- [Technologies](#technologies)
- [Key findings](#key-findings)
- [Model evaluation and forecast accuracy](#model-evaluation-and-forecast-accuracy)
- [Limitations and how to read the results](#limitations-and-how-to-read-the-results)
- [Run it locally](#run-it-locally)
- [Testing and validation](#testing-and-validation)
- [Repository structure and documentation](#repository-structure-and-documentation)

## Executive dashboard

The Streamlit dashboard (`src/dashboard/`) presents the project's validated results in eight analytical sections. It reads only the committed result files in `reports/` and does not recalculate any results, so it shows the same figures as the SQL outputs and the Power BI report. Every analytical page carries the synthetic-data notice. The dashboard runs on your own machine and is not deployed or hosted anywhere.

It opens on a **Home** welcome page, listed in the sidebar above the eight sections. Home introduces the platform with photos and short descriptions and links into the sections (its buttons open the Executive Summary); it shows no KPIs, charts or other figures. The sidebar's *About this dashboard* link opens a page that explains where the figures come from, lists the eight sections, sets out how to read the results, and checks that every report file the dashboard reads is present with the expected columns; it is not one of the numbered sections. The Home photos are stored in the repository and used under the Unsplash License; the photographers and sources are listed in [src/dashboard/assets/home/CREDITS.md](src/dashboard/assets/home/CREDITS.md).

| # | Section | What it shows |
|---|---|---|
| 1 | **Executive Summary** | Headline KPIs with their definitions, appointment outcomes, and monthly bookings, no-show, cancellation and billing trends |
| 2 | **Operations & Capacity** | Booking, attended and clinical-time utilisation by branch, department, clinic, doctor and month |
| 3 | **No-Shows & Booking Behaviour** | No-show rates on two clearly labelled bases, by booking lead time and by eleven other factors, one at a time |
| 4 | **Revenue & Collections** | Billed, collected and pending amounts by month and by group, and the estimated billing linked to no-shows |
| 5 | **Patient Experience** | Satisfaction and survey response rates by branch and month, always shown with their response counts, plus waiting and consultation times |
| 6 | **No-Show Prediction** | The no-show model's test results beside a lead-time-only baseline and chance, the precision–recall trade-off, and results by patient group |
| 7 | **Forecast Accuracy** | A 2025 backtest of 1–7-day demand forecasts: accuracy by level, actual against forecast, and all 11 models compared |
| 8 | **Data Quality & Methodology** | Data provenance, the 67 SQL checks, recorded file checksums, the workflow, and the project's documented limitations |

The screenshots below are unedited captures of the running dashboard, in its dark executive theme, at a 1280 × 900 desktop window size (the Home screenshot above shows that page's full height at the same width). Each one shows part of a page; the sidebar note "All data is synthetic" appears on every page.

<table>
  <tr>
    <td width="50%"><img src="assets/dashboard/01-executive-summary-trends.png" alt="Executive Summary: monthly no-show and cancellation rates, and monthly billed and collected amounts"><br><sub><b>1 · Executive Summary:</b> monthly no-show and cancellation rates, and billed and collected amounts</sub></td>
    <td width="50%"><img src="assets/dashboard/02-operations-capacity.png" alt="Operations and Capacity: heatmap of booking utilisation for 32 clinics, departments by branch"><br><sub><b>2 · Operations & Capacity:</b> booking utilisation for the 32 clinics (department × branch)</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="assets/dashboard/03-no-shows-booking.png" alt="No-Shows and Booking Behaviour: no-show and cancellation rates by booking lead time"><br><sub><b>3 · No-Shows & Booking Behaviour:</b> no-show rate by booking lead time</sub></td>
    <td width="50%"><img src="assets/dashboard/04-revenue-collections.png" alt="Revenue and Collections: monthly billed amounts split into collected and pending, and monthly collection rate"><br><sub><b>4 · Revenue & Collections:</b> billed, collected and pending amounts by month</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="assets/dashboard/05-patient-experience.png" alt="Patient Experience: average satisfaction by branch with response counts, and survey response rate by branch"><br><sub><b>5 · Patient Experience:</b> satisfaction by branch, with the number of responses behind each average</sub></td>
    <td width="50%"><img src="assets/dashboard/06-noshow-prediction.png" alt="No-Show Prediction: ROC-AUC and PR-AUC of the selected model with its 95% bootstrap interval, the lead-time-only baseline and chance, on a full 0 to 1 axis"><br><sub><b>6 · No-Show Prediction:</b> the model against its lead-time-only baseline and chance, with the model's 95% bootstrap interval</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="assets/dashboard/07-forecast-accuracy.png" alt="Forecast Accuracy: WAPE by level from network to clinic, with the clinic level highlighted, and WAPE against series size"><br><sub><b>7 · Forecast Accuracy:</b> forecast error grows from network level (3.32%) to individual clinics (18.79%)</sub></td>
    <td width="50%"><img src="assets/dashboard/08-data-quality-methodology.png" alt="Data Quality and Methodology: page header, synthetic-data notice, data-quality check cards and the data-quality status panel"><br><sub><b>8 · Data Quality & Methodology:</b> 67 of 67 SQL checks passed, and what the checks can and cannot confirm</sub></td>
  </tr>
</table>

Design, data rules and tests are described in [docs/STREAMLIT_DASHBOARD.md](docs/STREAMLIT_DASHBOARD.md).

## Objectives and business questions

Hospitals lose capacity and patient goodwill when appointments are not managed well: missed and cancelled appointments leave doctor time unused, long waits lower satisfaction, workloads are uneven, and unpredictable demand makes staffing hard to plan. The project sets out to answer the questions a hospital manager would ask:

1. **Capacity:** how much scheduled doctor time is booked and used, and where is it lowest?
2. **No-shows:** how often do patients miss appointments, and which booking patterns are associated with it?
3. **Revenue:** how much is billed and collected, and how much billing is linked to missed appointments?
4. **Patient experience:** how satisfied are patients who answer the survey, and how representative is that figure?
5. **Prediction:** can a no-show be predicted at booking time better than with a simple rule?
6. **Forecasting:** how accurately can daily appointment demand be forecast 1–7 days ahead, and at what level of detail?
7. **Trust:** how was the data checked, and what can the results not tell us?

## Data scope and provenance

| Dataset | Type | Size | Use |
|---|---|---|---|
| Hospital network operations data | **Synthetic** (generated in this project) | 100,000 appointments, 1 Jan – 31 Dec 2025 | All analysis, SQL, Power BI and dashboard results |
| Kaggle "Medical Appointment No Shows" (Brazil, 2016) | Real, public | 110,527 appointments | Prepared only; **not analysed** and never combined with the synthetic data |

**Synthetic dataset.** The simulated network has 4 branches, 8 departments, 49 doctors and 25,000 registered patients, with Sri Lanka-inspired assumptions and amounts in Sri Lankan rupees (LKR). It includes appointments, doctor schedules, payments and satisfaction surveys. Generation is seeded (seed 42), so the data can be recreated exactly. Every synthetic record table is labelled `data_provenance = SYNTHETIC_SIMULATION`; the one exception is `capacity_audit.csv`, a small synthetic capacity summary (one row per branch and department) that is listed as synthetic in `dataset_metadata.json`. File checksums are in `data/raw/synthetic/SHA256SUMS`.

**Public dataset.** ["Medical Appointment No Shows"](https://www.kaggle.com/datasets/joniarroba/noshowappointments) by Joni Hoppen (Kaggle user `joniarroba`), who also asks for credit to Aquarela Analytics. It is licensed under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/): free to share and adapt with attribution, for non-commercial use only, and adaptations must use the same licence. The original file is kept unchanged in `data/raw/real/`; source details and its checksum are in [data/raw/real/SOURCE.md](data/raw/real/SOURCE.md). Module 1 writes a separate prepared copy (generated locally, not stored in the repository) with standardised column names and five added columns:

| Added column | Meaning |
|---|---|
| `no_show` | 1 if the patient missed the appointment, otherwise 0 |
| `lead_time_days` | Days between booking and appointment |
| `age_valid` | False if age is outside 0–110 |
| `date_order_valid` | False if the appointment date is before the booking date |
| `data_provenance` | Always `REAL_PUBLIC_DATA_BRAZIL_2016` |

Questionable records are flagged, not removed.

## Workflow and modules

| Stage | What it does | Where | Status |
|---|---|---|---|
| 1. Synthetic data generation | Creates the simulated hospital network data and a prepared copy of the public dataset | `01_data_generation.ipynb` | Complete |
| 2. Exploratory data analysis | Explores trends, no-shows and cancellations, waiting times, utilisation, demand, revenue and satisfaction; flags outliers | `02_data_cleaning.ipynb` | Complete |
| 3. Data cleaning & feature engineering | Checks data quality, handles missing values, builds features and model-ready datasets with documented decisions | `03_data_cleaning_feature_engineering.ipynb` or `src/module3_pipeline.py` | Complete |
| 4. No-show prediction | Estimates how likely a booking is to be missed, and compares the model with simple baselines | `04_noshow_prediction.ipynb` or `src/noshow_model.py` | Complete |
| 5. Demand forecasting | Backtests daily demand forecasts 1–7 days ahead at network, branch, department and clinic level | `05_demand_forecasting.ipynb` or `src/demand_forecasting.py` | Complete |
| 6. Operations optimisation (experimental) | Explores rostering and what-if scenarios with mathematical optimisation | `06_operations_optimization.ipynb` or `src/operations_optimization.py` | **Not validated** |
| 7. SQL business analytics | Builds a DuckDB star schema, runs 67 data-quality checks and calculates the KPIs with joins, CTEs and window functions | `sql/`, `src/sql_analytics.py` | Complete |
| 8. Power BI report | Seven-page report built in Power BI Service from an Excel workbook of the validated SQL and forecasting outputs | `src/powerbi/`, `powerbi/` | Complete |
| 9. Streamlit executive dashboard | Local dashboard of the validated results: a welcome page and eight analytical sections | `src/dashboard/` | Complete |
| 10. Business recommendations | Turns findings into management recommendations | `02_data_cleaning.ipynb` (section 18) | Started: initial recommendations from the exploratory analysis; a consolidated report is planned |

Notebooks are in `notebooks/` and Python scripts in `src/`; steps 3–6 can be run either way.

**Power BI.** The report was authored by hand in Power BI Service on a semantic model uploaded from `powerbi/medinsight_powerbi_source.xlsx`. That workbook is built by `src/powerbi/build_workbook.py` and checked cell by cell against the source files by `src/powerbi/validate_workbook.py`. The repository contains the source workbook only; there is no `.pbix` file, because the report lives in the service. Its pages are Executive Overview, Branch Performance, Department & Doctor Performance, Appointments & No-Shows, Revenue & Payments, Monthly Trends, and Forecast Accuracy – Backtesting. Details are in [docs/MODULE8_POWER_BI.md](docs/MODULE8_POWER_BI.md).

**Operations optimisation (experimental).** Module 6 explores doctor rostering, workload balancing, appointment capacity allocation and what-if scenarios with mixed-integer linear programming. It runs on the synthetic data only, sits outside the main analytics workflow, has not been validated in a real hospital, and is not shown in the dashboard or the Power BI report. See [docs/MODULE6_OPERATIONS_OPTIMIZATION.md](docs/MODULE6_OPERATIONS_OPTIMIZATION.md).

## Technologies

| Area | Tools |
|---|---|
| Data processing and analysis | Python 3.14, pandas, NumPy, Jupyter |
| SQL | DuckDB: star schema, data-quality checks, KPIs, CTEs and window functions |
| Machine learning | scikit-learn: logistic regression, decision trees, random forests, gradient boosting |
| Forecasting | Seasonal baselines, Holt-Winters, roster-based and machine learning models |
| Visualisation | Matplotlib and Seaborn (analysis charts), Plotly (dashboard) |
| Dashboards | Streamlit (local executive dashboard), Power BI Service (report built from an Excel source workbook) |
| Optimisation (experimental) | Mixed-integer linear programming |
| Quality | Python `unittest`, SHA-256 checksums, pinned dependencies (`requirements-lock.txt`) |

## Key findings

All figures come from the synthetic dataset. They show what this kind of analysis can reveal, not facts about a real hospital. Group comparisons are descriptive associations, not causes.

**Appointments and no-shows**
- 86.89% of bookings were completed, 7.72% were no-shows and 5.39% were cancelled, leaving 13,113 booked slots unused.
- The no-show rate is 7.72% of all bookings, or 8.16% when cancellations are excluded. The two bases are always labelled.
- Booking lead time shows the clearest pattern: 6.29% of same-day bookings were missed, compared with 16.98% of bookings made 31–90 days ahead.

**Capacity**
- 45.74% of available doctor slots were booked and 39.74% were used for completed visits. Clinical-time utilisation was 30.46%, which assumes 30-minute slots, a figure taken from this dataset's scheduling grid rather than a universal standard.
- Booking utilisation ranged from 34.87% (Negombo) to 51.60% (Colombo) by branch, and from 22.14% to 68.67% across the 32 clinics.

**Revenue**
- LKR 406.02M was billed for completed visits and 93.93% was collected. The remaining LKR 24.63M is a pending billed balance, not overdue receivables: the data has no payment dates.
- No-shows are linked to an estimated LKR 36.04M of potential billing. This is an estimate based on department averages, not confirmed lost revenue.

**Patient experience**
- Average satisfaction was 4.38 / 5 from 29,704 survey responses, but only 34.19% of completed visits answered, so the score describes respondents only.
- In the exploratory analysis, average satisfaction fell from 4.44 / 5 for patients who did not wait to 3.79 / 5 for waits over 30 minutes.

## Model evaluation and forecast accuracy

**No-show prediction (Module 4).** The selected logistic regression model was evaluated once on 14,164 held-out test bookings (1,132 no-shows).

| Test result | Selected model | Lead-time-only baseline | Chance |
|---|---|---|---|
| ROC-AUC (ranking; 0.5 = chance) | 0.594 (95% interval 0.575–0.613) | 0.597 | 0.500 |
| PR-AUC (chance = share of no-shows) | 0.135 | 0.134 | 0.080 |

The model ranks no-shows better than chance, but **it does not outperform a simple rule that uses only booking lead time**. Lead time is the main warning sign in this data. The model is an evaluation exercise: it is not deployed and makes no patient-level decisions.

**Demand forecasting (Module 5).** This is a **historical backtest, not a live forecast**: daily bookings were forecast 1–7 days ahead over a held-out 2025 test period (8 Nov – 31 Dec, 54 days), and the forecasts were compared with what happened. No forecasts for 2026 are made. WAPE is total forecast error as a percentage of total actual bookings (lower is better).

| Model (test period) | Network | Branch | Department | Clinic | MASE |
|---|---|---|---|---|---|
| Selected: booking rate of the last 4 weeks applied to the roster | 3.32% | 6.93% | 9.46% | **18.79%** | 0.729 |
| Fallback: average of past same weekdays (no roster needed) | 3.08% | 6.39% | 9.23% | 18.19% | 0.692 |
| Baseline: same weekday last week | 4.71% | 9.09% | 13.61% | 25.12% | 1.003 |

- Forecasts of network totals are close, but **accuracy is much weaker for individual clinics** (about 19% error), where daily numbers are small.
- Both models beat the simple baseline. The model chosen on the validation period did slightly worse on test than the simpler fallback, so the roster-based model is not presented as an improvement.
- Its prediction intervals were too narrow: the 80% and 95% intervals covered 77.6% and 89.1% of actual values.

## Limitations and how to read the results

- **Synthetic data, one year.** Patterns reflect how the simulation was designed. Results must not be read as real hospital performance and would need validating on real data before any decision.
- **Descriptive comparisons.** Differences between groups (for example, SMS reminders or branches) are associations, not causes.
- **Assumptions.** Clinical-time utilisation assumes 30-minute slots; the no-show billing figure is an estimate; the pending balance is not overdue receivables; satisfaction covers survey respondents only.
- **Modest prediction.** The no-show model is no better than the lead-time-only rule.
- **Forecast accuracy varies by level.** Clinic-level forecasts are much less accurate than network totals, and the intervals are too narrow.
- **Data-quality checks are not proof of realism.** The 67 SQL checks confirm keys, references, valid values and consistent counts. They cannot show that the simulation is realistic or that every possible issue has been found.
- **Not included in the results:** the Brazil dataset (prepared, not analysed) and the experimental Module 6 optimisation work.
- **Portfolio project.** This is an educational project, not a production system. The dashboard runs locally and uses no live data.

## Run it locally

The project uses Python 3.14 (see `.python-version`). The pinned packages need Python 3.12 or newer, but only Python 3.14.3 on macOS has been tested.

```bash
git clone https://github.com/nethuli-dev/medinsight-analytics.git
cd medinsight-analytics
python -m venv venv
source venv/bin/activate
pip install -r requirements-lock.txt   # recommended: exact versions verified on Python 3.14.3
```

`requirements-lock.txt` pins every package, including indirect dependencies. `requirements.txt` pins only the direct dependencies and lets pip choose the rest; use one or the other. XGBoost is not part of the supported setup.

**Open the dashboard.** A fresh clone already contains every report the dashboard reads, so no pipeline step is needed first. Start it from the repository root, where Streamlit finds the theme in `.streamlit/config.toml`:

```bash
streamlit run src/dashboard/app.py
```

Streamlit prints a local address, by default `http://localhost:8501`.

**Re-run the analysis (optional).** A fresh clone contains all raw data: the 10 synthetic files and the original Kaggle file. Everything under `data/processed/` is generated locally, so run the steps in order:

```bash
# 1. Generate the synthetic dataset (byte-identical, seed 42) and prepare the public dataset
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

# 8. Power BI source workbook (reads reports/; writes powerbi/medinsight_powerbi_source.xlsx)
python src/powerbi/build_workbook.py
python src/powerbi/validate_workbook.py
```

`--inplace` overwrites each notebook's saved outputs with the new run. To check the synthetic files without regenerating them, run `cd data/raw/synthetic && shasum -a 256 -c SHA256SUMS`.

## Testing and validation

The tests use Python's built-in `unittest`. Run them from the project root:

```bash
# All fast tests (633 tests, about 6–8 minutes on the verified setup)
python -m unittest discover -s tests -v

# Dashboard tests only (about 1 minute)
python -m unittest discover -s tests -p "test_dashboard*.py" -v

# Fast tests plus the opt-in slow tests
MEDINSIGHT_SLOW_TESTS=1 python -m unittest discover -s tests -v
```

On the verified setup (Python 3.14.3, macOS, `requirements-lock.txt`), all 633 fast tests pass. 15 are skipped by design: the opt-in slow tests, and tests that need locally generated outputs. Use the `discover -s tests` form, because the test files share a helper module; to run one file, use `python -m unittest discover -s tests -p test_noshow_model.py -v`.

| Area | What the tests check |
|---|---|
| Module 1 data | Runs the 72 validator checks on the committed files; also SHA-256 checksums, metadata and provenance labels, and that broken data is caught |
| Module 3 pipeline | Cleaning, data-quality checks, features, leakage prevention and chronological splits |
| Module 4 no-show model | Metrics against hand-calculated values, leakage guards, the selection rule, and that the saved model reproduces its reported test results |
| Module 5 forecasting | Input validation, features, chronological splits, models, metrics and intervals |
| Module 6 (experimental) | Rostering, demand balancing, assignment, scenarios and saved outputs |
| Module 7 SQL | Source checksums, the star schema, the 67 quality checks, and 1,765 exported values against an independent Python recalculation |
| Power BI workbook | Every workbook cell against its source file, and a byte-identical rebuild |
| Streamlit dashboard | Every displayed number traced to its source file, chart data equal to the source columns, honest wording (for example, no causal or "outperforms" claims), and a clear error instead of figures when a source is missing or inconsistent; the Home page's wording, links, local images and credits, and that it shows no figures |
| Notebooks (slow, opt-in) | Notebook 01 regenerates the synthetic files byte-identical to `SHA256SUMS`; notebooks 02–04 reproduce the committed results and reports |

**Fresh clone:** the tests do not need `data/processed/`. Tests that need Module 3 outputs regenerate them in a temporary folder from the committed raw data. The only exception is two Module 5 tests (`TestRealDataset`), which are skipped until step 3 of [Run it locally](#run-it-locally) has created `data/processed/module3/`.

The tests write only to temporary folders and check that committed files are unchanged. Many comparisons are exact (file hashes, byte-identical reports, model metrics), so they are expected to pass in the locked environment; on other platforms or library versions some exact comparisons may differ even though the code is correct. Re-running `python src/noshow_model.py` also rewrites one text field in `models/noshow/model_metadata.json` (`xgboost_note`), which records why XGBoost was unavailable on that machine.

## Repository structure and documentation

```
assets/dashboard/     Dashboard screenshots used in this README
data/
  raw/synthetic/      Synthetic hospital tables, metadata and checksums (Module 1)
  raw/real/           Public Kaggle dataset, unchanged
  processed/          Cleaned and analysis-ready data (generated locally, not stored in the repository)
docs/                 Detailed documentation for each module and the dashboard
models/               Saved no-show and forecasting models; optimisation settings
notebooks/            Analysis notebooks, run in numbered order
powerbi/              Excel source workbook for the Power BI report
reports/              Result tables and charts for each module (the dashboard's only data source)
sql/                  DuckDB schema, data-quality checks and analysis queries (Module 7)
src/                  Python code for each module, the Power BI workbook builder and the Streamlit dashboard
tests/                Automated tests for every module and the dashboard
.streamlit/           Dashboard theme
```

The notebooks `03_eda.ipynb`, `04_machine_learning.ipynb` and `05_forecasting.ipynb` are empty placeholders and are not used.

| Topic | Document |
|---|---|
| Data cleaning and features | [Feature documentation](docs/MODULE3_FEATURE_DOCUMENTATION.md), [data dictionary](docs/MODULE3_DATA_DICTIONARY.md), [validation report](docs/MODULE3_VALIDATION_REPORT.md) |
| No-show prediction | [docs/MODULE4_NOSHOW_PREDICTION.md](docs/MODULE4_NOSHOW_PREDICTION.md) |
| Demand forecasting | [docs/MODULE5_DEMAND_FORECASTING.md](docs/MODULE5_DEMAND_FORECASTING.md) |
| Operations optimisation (experimental) | [docs/MODULE6_OPERATIONS_OPTIMIZATION.md](docs/MODULE6_OPERATIONS_OPTIMIZATION.md) |
| SQL business analytics | [docs/MODULE7_SQL_ANALYTICS.md](docs/MODULE7_SQL_ANALYTICS.md) |
| Power BI report | [docs/MODULE8_POWER_BI.md](docs/MODULE8_POWER_BI.md) |
| Streamlit dashboard | [docs/STREAMLIT_DASHBOARD.md](docs/STREAMLIT_DASHBOARD.md) |
| Modules 1–2 change log | [docs/CHANGELOG_module1_module2.md](docs/CHANGELOG_module1_module2.md) |
