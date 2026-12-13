# MedInsight Analytics

### Healthcare Appointment Optimization & Hospital Operations Intelligence

MedInsight Analytics is a data analytics and predictive intelligence project designed to explore healthcare appointment management and hospital operational efficiency.

The project focuses on transforming appointment and operational data into actionable insights through data analysis, machine learning, forecasting and business intelligence dashboards.

## Project Objectives

- Analyse hospital appointment trends and operational performance.
- Identify departments with high patient demand and waiting times.
- Analyse appointment cancellations and patient no-shows.
- Predict appointment no-shows using machine learning.
- Explore doctor workload and resource utilisation.
- Forecast future appointment demand.
- Develop data-driven recommendations for improving hospital operations.

## Technology Stack

- Python
- Pandas and NumPy
- Matplotlib and Seaborn
- Scikit-learn
- Jupyter Notebook
- PostgreSQL
- Power BI
- React and TypeScript
- FastAPI

## Dataset Strategy

This project follows a hybrid dataset strategy:

**1. Real-world dataset**

A public medical appointment no-show dataset from Kaggle is used for exploring real-world appointment attendance patterns and no-show prediction.

**2. Synthetic hospital operations dataset**

A simulated dataset of 100,000 appointments is generated for demonstrating hospital operations analytics, including doctor workloads, waiting times, appointment outcomes and financial metrics.

Real and synthetic datasets are maintained separately. Synthetic records are not presented as actual hospital records.

## Project Structure

- `data/raw/synthetic/` – Synthetic hospital tables produced by Module 1 (appointments, patients, doctors, branches, departments, doctor_schedules, payments, satisfaction, capacity_audit, dataset_metadata.json).
- `data/raw/real/KaggleV2-May-2016.csv` – Original public Kaggle no-show dataset (Brazil, 2016), kept unchanged.
- `data/processed/real/` – Prepared copy of the real dataset (`real_no_show_prepared.csv`).
- `data/processed/eda/` – EDA output tables, the enriched appointment dataset and `eda_manifest.json` (Module 2).
- `data/processed/module3/` – Cleaned appointments, no-show modelling dataset with chronological train/validation/test files, demand-forecasting dataset, data dictionary and validation results (Module 3).
- `reports/figures/` – EDA charts (PNG); `reports/figures/module3/` – Module 3 charts.
- `models/noshow/` – Saved no-show model pipeline, fitted preprocessor and metadata (Module 4).
- `reports/noshow/` – Module 4 model comparison, threshold, subgroup, explainability and test-metric reports; charts in `reports/noshow/figures/`.
- `notebooks/` – Numbered notebooks, run in order.
- `src/validate_synthetic_data.py` – Independent validation of the synthetic dataset (also reused by Module 3).
- `src/module3_pipeline.py` – Reusable Module 3 pipeline: quality assessment, cleaning, feature engineering, splits, leakage validation, export.
- `src/noshow_model.py` – Module 4 no-show modelling: model comparison, selection, threshold tuning, test evaluation, subgroups, explainability, save/load.
- `docs/` – Project documentation, including the change log.

## Notebooks

| Notebook | Module | Status |
|---|---|---|
| `01_data_generation.ipynb` | Module 1: synthetic data generation + real-data preparation | Complete |
| `02_data_cleaning.ipynb` | Module 2: data-quality checks, dataset preparation and EDA | Complete |
| `03_data_cleaning_feature_engineering.ipynb` | Module 3: data cleaning, feature engineering, modelling datasets | Complete |
| `03_eda.ipynb` | Reserved (empty placeholder) | Not used |
| `04_noshow_prediction.ipynb` | Module 4: no-show prediction (synthetic data) | Complete |
| `04_machine_learning.ipynb` | Reserved (empty placeholder) | Not used |
| `05_forecasting.ipynb` | Planned: demand forecasting | Not started |

> Module 2's EDA lives in `02_data_cleaning.ipynb`; `03_eda.ipynb` is an empty placeholder.

## How to Run

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 1. Generate the synthetic dataset and prepare the real dataset (deterministic, seed 42)
cd notebooks
jupyter nbconvert --to notebook --execute --inplace 01_data_generation.ipynb

# 2. Run the EDA (reads data/raw, writes data/processed/eda and reports/figures)
jupyter nbconvert --to notebook --execute --inplace 02_data_cleaning.ipynb

# 3. Optional: independent validation of the synthetic tables
cd .. && python src/validate_synthetic_data.py

# 4. Module 3: cleaning + feature engineering (either command produces identical outputs)
python src/module3_pipeline.py
cd notebooks && jupyter nbconvert --to notebook --execute --inplace 03_data_cleaning_feature_engineering.ipynb

# 5. Module 4: no-show prediction (either command produces identical models and reports)
cd .. && python src/noshow_model.py
cd notebooks && jupyter nbconvert --to notebook --execute --inplace 04_noshow_prediction.ipynb
```

Module 3 documentation: `docs/MODULE3_FEATURE_DOCUMENTATION.md`, `docs/MODULE3_DATA_DICTIONARY.md` and `docs/MODULE3_VALIDATION_REPORT.md` (the last two are regenerated on every run). Module 4 documentation: `docs/MODULE4_NOSHOW_PREDICTION.md`.

Both notebooks are reproducible: re-running them produces byte-identical data files, tables and charts.

## Current Progress

- [x] Initial project setup
- [x] Synthetic hospital dataset generation pipeline
- [x] Relational dataset structure and validation
- [x] Real-world dataset preparation (prepared copy; analysis pending)
- [x] Exploratory Data Analysis (synthetic operations data)
- [x] Data cleaning & feature engineering (Module 3)
- [x] No-show prediction models (Module 4, synthetic data)
- [ ] Hospital operations dashboard
- [ ] Appointment demand forecasting
- [ ] Optimization and recommendations

## Disclaimer

This is an educational and portfolio project. Synthetic data is used to simulate hospital operations and does not represent actual patient or hospital records.
