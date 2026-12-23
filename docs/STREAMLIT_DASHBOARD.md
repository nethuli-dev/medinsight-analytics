# Executive Dashboard (Streamlit)

**Status:** Section 1 (Executive Summary, Phase 4B-1), Section 2 (Operations & Capacity, Phase 4B-2), Section 3 (No-Shows & Booking Behaviour, Phase 4B-3), Section 4 (Revenue & Collections, Phase 4B-4), Section 5 (Patient Experience, Phase 4B-5), Section 6 (No-Show Prediction, Phase 4B-6), Section 7 (Forecast Accuracy, Phase 4B-7) and Section 8 (Data Quality & Methodology, Phase 4B-8) are built, on top of the Phase 4A foundation: the landing page, data layer, formatting, chart theme and tests. All eight planned sections now exist. The app now opens on a **Home** welcome page (`views/home.py`), and the former landing page is the **About this dashboard** page (`views/about.py`), which is hidden from the navigation and linked from the sidebar.

> **Data notice:** all appointment data is **synthetic**: a Module 1 simulation of a hypothetical hospital network. Every figure in the dashboard describes the simulation, not a real hospital or real patients, and the dashboard does not use live data.

## 1. Purpose

The dashboard is an extra presentation layer for the project's validated results. It sits **alongside the Power BI report** (Module 8, see [MODULE8_POWER_BI.md](MODULE8_POWER_BI.md)) and does not replace it. Both are built from the same committed outputs, so they show the same figures.

## 2. Setup and launch

The dashboard uses the project's virtual environment. Streamlit 1.68.0 and Plotly 7.2.0 are pinned in `requirements.txt` and `requirements-lock.txt`. It was tested with Python 3.14.3 on macOS (arm64).

```bash
python -m pip install -r requirements-lock.txt   # once, inside the project's virtual environment
venv/bin/streamlit run src/dashboard/app.py      # run from the repository root
```

Streamlit prints a local address, by default `http://localhost:8501`. Launch it **from the repository root**, because Streamlit reads its theme from `.streamlit/config.toml` in the folder it is started from. The report files are found from the code's own location, so data loading works from any folder. Only the theme depends on launching from the root.

The app runs locally. It has not been deployed anywhere.

## 3. Architecture

| File | Role |
|---|---|
| `src/dashboard/app.py` | Streamlit entry point: page configuration, logo, navigation (Home first and default, then the eight sections; the About page is registered but hidden), the About page's content (`overview`), synthetic-data notice, the sidebar's data-status card (shown on every page; see section 4, rule 11) and the sidebar's About This Project panel with its link to the About page |
| `src/dashboard/ui.py` | Shared page parts: stylesheet, page header, synthetic-data notice, headings, KPI cards, takeaway box, footer, and the shared layouts: bordered panels (`panel`), chart panels with a title and note (`chart_panel`), the sidebar status card (`status_card`), highlighted KPI cards (`kpi_card(..., highlight=True)`, which requires an accent colour), hero card rows (`kpi_cards(..., hero=True)`, with the optional `lead4` and `two` layouts) and the sidebar's About This Project panel (`about_card`). All text is HTML-escaped |
| `src/dashboard/views/home.py` | Home: the default welcome page. A hero with a photo, title, headline and an *Explore the Platform* button; four photo cards (Patient Experience, Clinical Operations, Hospital Performance, Data Intelligence), each linking to a section; a *Get Started* banner; and a footer with the synthetic-project disclaimer. Both buttons open the Executive Summary. It shows no KPIs, charts or figures and loads no report files of its own |
| `src/dashboard/views/about.py` | About this dashboard: runs `app.overview()`, the former landing page. Hidden from the navigation (`/about`), linked from the sidebar |
| `src/dashboard/assets/home/` | The five Home photos (JPEG, stored locally and embedded in the page, so nothing is fetched from the internet) and `CREDITS.md`, which lists each photo's Unsplash page, photographer and licence (Unsplash License) |
| `src/dashboard/views/executive_summary.py` | Section 1: Executive Summary |
| `src/dashboard/views/operations_capacity.py` | Section 2: Operations & Capacity |
| `src/dashboard/views/no_shows_booking.py` | Section 3: No-Shows & Booking Behaviour |
| `src/dashboard/views/revenue_collections.py` | Section 4: Revenue & Collections |
| `src/dashboard/views/patient_experience.py` | Section 5: Patient Experience |
| `src/dashboard/views/noshow_prediction.py` | Section 6: No-Show Prediction |
| `src/dashboard/views/forecast_accuracy.py` | Section 7: Forecast Accuracy |
| `src/dashboard/views/data_quality_methodology.py` | Section 8: Data Quality & Methodology |
| `src/dashboard/data.py` | The only place report files are read: a registry of permitted sources, path resolution, column and key checks, a check that figure columns are complete and numeric (`require_numeric`), caching, and the sidebar's data-status summary (`SHELL_SOURCE_KEYS`, `quality_status`) |
| `src/dashboard/formatting.py` | Display formatting: counts, 0–100 percentages, percentage points, LKR, KPI units; correct pooling of rates |
| `src/dashboard/charts.py` | Shared Plotly template, colours and chart configuration. `style_figure` wraps chart titles longer than 40 characters onto further lines, gives each extra line room at the top, keeps legend room only when a legend is shown, and places the hover toolbar vertically so it does not cover the title |
| `.streamlit/config.toml` | Dark navy theme with electric-blue and soft-purple accents; usage statistics off |
| `tests/test_dashboard.py` | 53 unittest tests for the foundation, the About page (opened explicitly), the sidebar data-status card and the shared card options |
| `tests/test_dashboard_home.py` | 15 unittest tests for Home and the navigation: Home is the default page and renders cleanly; the agreed wording; every button and card link opens its section; no KPIs, charts, tables or figures; Home reads only the sidebar's shell source; local images with alt text and credits; the visible disclaimer; the hidden About page and its sidebar link; and the navigation order |
| `tests/test_dashboard_executive_summary.py` | 15 unittest tests that check every number on the Executive Summary page against the source CSVs |
| `tests/test_dashboard_operations_capacity.py` | 47 unittest tests for the Operations & Capacity page: figures, charts, failure handling and the source boundary |
| `tests/test_dashboard_no_shows_booking.py` | 42 unittest tests for the No-Shows & Booking Behaviour page: figures, denominators, both rate bases, every factor, wording, failure handling and the source boundary |
| `tests/test_dashboard_revenue_collections.py` | 38 unittest tests for the Revenue & Collections page: amounts, LKR formatting, every breakdown, the estimate, financial caveats, totals that do not add up and the source boundary |
| `tests/test_dashboard_patient_experience.py` | 40 unittest tests for the Patient Experience page: the overall survey figures, sample sizes, both views, missing values, unsupported breakdowns, wording, failure handling and the source boundary |
| `tests/test_dashboard_noshow_prediction.py` | 46 unittest tests for the No-Show Prediction page: the model-versus-baseline comparison, metrics recalculated from the confusion matrix, charts, subgroups, wording, failure handling and the source boundary |
| `tests/test_dashboard_forecast_accuracy.py` | 41 unittest tests for the Forecast Accuracy page: the headline figures, WAPE and bias recalculated from every stored forecast, charts for every level, wording, failure handling and the source boundary |
| `tests/test_dashboard_data_quality_methodology.py` | 35 unittest tests for the Data Quality & Methodology page: check counts and statuses, row counts, recorded and on-disk checksums, every quoted provenance fact, wording, failure handling, the source boundary and the About page's eight sections |

Each section is a page file in `src/dashboard/views/`, registered with `st.navigation` in `app.py`; Home and the About page are page files there too. A page loads its data through `data.load(...)`, styles its figures with `charts.style_figure(...)` and builds its layout from `ui`. Its data-preparation and figure functions can be imported by tests without running the page. The sources listed for each section below are the ones its page loads; in addition, the app shell reads `sql/data_quality_checks.csv` on every page for the sidebar's data-status card (section 4, rule 11).

### Section 1: Executive Summary

Sources: `reports/sql/overall_kpis.csv` and `reports/sql/monthly_trends.csv`.

- **Headline cards:** total bookings (K01), completion rate (K05), no-show rate (K06), booking utilisation (K16), billed amount (K20, shown compactly as `LKR 406.0 M` with the full amount underneath) and average satisfaction (K28). Each card shows the KPI's stored definition.
- **Key takeaways:** five short interpretations. Every figure in them is read from the two sources when the page loads, including the months with the lowest and highest values, so the text follows the data.
- **Charts:**
  - bookings by outcome (K02–K04 with their stored rates)
  - bookings per month with the stored 3-month moving average
  - no-show and cancellation rates by month, on an axis starting at zero
  - billed and collected amounts by month
  - Hover labels use the dashboard's formatting. A table view of the monthly figures is provided.
- **All 28 KPIs:** grouped into appointment outcomes, capacity and access, revenue, and patients and experience. Each shows its stored value and definition. A table view lists all 28 with their stored values.
- **Not shown:** branch-by-month figures, which do not exist in the outputs.

### Section 2: Operations & Capacity

Sources (all Module 7 SQL outputs under `reports/sql/`): `overall_kpis.csv`, `branch_performance.csv`, `department_utilisation.csv`, `department_performance.csv`, `branch_department_matrix.csv`, `doctor_utilisation.csv`, `monthly_trends.csv`.

- **Capacity cards:** available doctor slots (K15), operating days (K10), bookings per operating day (K11) and unused booked slots (K19), each with its stored definition.
- **Three utilisation measures,** shown side by side with their stored definitions and a note on what each counts. They share one denominator, the available slots:
  - booking utilisation (K16): every booked slot, any status
  - attended utilisation (K17): completed visits only
  - clinical-time utilisation (K18): consultation minutes against 30 minutes per slot. The 30-minute slot is an assumption from the dataset's schedule grid; the other two measures do not depend on it.
  - Each measure keeps the same colour in every chart on the page.
- **Key takeaways:** the lowest and highest branch, department, clinic and doctor, read from the sources when the page loads.
- **How to read these figures:** utilisation describes the simulated schedule and does not by itself show inefficiency; comparisons are descriptive and do not measure any doctor's performance; Module 6 optimisation scenarios are not shown and nothing on the page is a recommendation.
- **Charts:**
  - booked and available slots by branch
  - booking and attended utilisation by branch (the branch output has no clinical-time figure)
  - all three measures by department, with a caption that uses the stored standard consultation durations to explain why clinical-time utilisation is lower where consultations are shorter than 30 minutes
  - booking utilisation for each of the 32 clinics, with departments as rows and the four branches as columns (so the cell labels fit on a phone screen) and the colour bar below, on a blue scale that starts at 0% and ends at the next 10% above the highest clinic. Each cell label is white or black, whichever contrasts more with that cell's colour; every label meets the 4.5:1 contrast target (at least 4.58:1 anywhere on the scale), and a dark label chip is used if a future palette would fall short
  - one dot per doctor for a chosen measure, grouped by department, and all three measures for the doctors of a chosen department. Doctor names are synthetic labels.
  - network booking utilisation by month, on a 0–100% axis
  - Each group of charts has a table view with the stored values.
- **Not shown:** clinical-time or attended utilisation by branch, clinic or month, which the outputs do not contain, and anything from Module 6.

### Section 3: No-Shows & Booking Behaviour

Sources (Module 7 SQL outputs under `reports/sql/`): `overall_kpis.csv` (K01–K08, K12), `lead_time_bands.csv`, `no_show_by_factor.csv`, `lead_time_by_department.csv`.

- **Cards:** no-shows (K03), no-show rate (K06), attended-basis no-show rate (K08), cancellations (K04), cancellation rate (K07) and average booking lead time (K12), each with its stored definition.
- **Two no-show rates,** with their arithmetic: 7,722 ÷ 100,000 bookings (K06, the main rate) and 7,722 ÷ 94,609 completed or missed bookings (K08, cancellations left out; the Module 4 target). A stacked bar shows what each rate divides by.
- **Rate basis switch.** One control switches the lead-time, overview and factor charts between the two bases. The dashed reference line, its legend entry (with the KPI id) and every hover denominator follow the basis. Cancellation rates appear only on the all-bookings basis.
- **Key takeaways and a "How to read these figures" box.** The takeaways are filled in from the sources when the page loads. The box says: associations, not causes; the SMS gap does not show that reminders reduce no-shows (reminders were not randomised and the flag has no timestamp); check the basis; groups differ in size; no patient-level scores, and the Module 4 model is not deployed.
- **Charts:**
  - no-show and cancellation rates by lead-time band
  - each band's share of bookings and share of no-shows (the share of no-shows is derived: band no-shows ÷ K03)
  - every category of every factor on one chart, one factor per row, with the lead-time bands on top for comparison
  - one chosen factor at a time, with each category's number of bookings in its label and a caption naming the smallest and largest groups. Choosing the SMS factor adds the reminder caveat to the caption.
  - median, average and 90th-percentile lead time by department
  - Each group of charts has a table view.
- **Checks before display:** each factor's counts and the lead-time bands' counts must add up to K01–K04, and K08 must equal no-shows ÷ (completed + no-shows). Otherwise the page stops with an error.
- **Not shown:** no-show rates by department and lead time together, which the outputs do not contain, and anything from the Module 4 model.

### Section 4: Revenue & Collections

Sources (Module 7 SQL outputs under `reports/sql/`): `overall_kpis.csv` (K02, K03, K20–K25), `revenue_breakdown.csv`, `estimated_noshow_billing_by_dept.csv`, `monthly_trends.csv`.

- **Cards:** billed (K20), collected (K21), pending (K22), collection rate (K23) and average bill per completed visit (K24), each with its stored definition. Amounts of a million or more show a short form (LKR 406.0 M) and the full amount to the cent; smaller amounts are shown in full.
- **Billed = collected + pending,** shown as one stacked bar with the three amounts in the caption.
- **Key takeaways and a "How to read these figures" box.** The box says: billed, collected and pending are different amounts; pending is not overdue (no due or payment dates exist) and nothing says how much will be collected; the no-show figure is an estimate, not lost revenue; breakdowns overlap and are never added together; no recommendations are made.
- **By month (network level, by visit date):** billed per month split into collected and pending, and the stored monthly collection rate on a 0–100% axis with the year's rate (K23) as a dashed line. Table view included.
- **By group, one breakdown at a time:** a selector picks branch, department, payment method, patient insurance type or payment status. Each shows billed split into collected and pending, and the stored collection rate per group against K23. The hover gives billed, collected, pending, rate, share of billing, completed visits and average bill. Captions explain that insurance type is the patient record, not the "Insurance claim" payment method, and that payment-status rates are 100% and 0% by definition.
- **Estimated potential billing linked to no-shows:** K25 in its own card, an explanation of what the estimate means, and a hatched bar chart by department with the method (no-shows × department average bill) in the hover. The caption explains the LKR 0.01 rounding difference between the department rows and K25, and quotes the CSV's note column.
- **Checks before display:** in each breakdown and across the months, billed, collected and pending must add up to K20–K22 (half a cent of rounding per row allowed), and pending must equal billed minus collected in every row. Each breakdown's completed visits must equal K02, the estimate's no-shows must equal K03, and the department estimates must add up to K25. Otherwise the page stops with an error.
- **Not shown:** branch-by-month amounts, ageing of pending balances, cancellations' value and any forecast or recommendation, none of which the outputs contain.

### Section 5: Patient Experience

Sources (Module 7 SQL outputs under `reports/sql/`): `overall_kpis.csv` (K01, K02, K13, K14, K26–K28), `branch_performance.csv`, `monthly_trends.csv`, `data_quality_checks.csv` (survey checks S07, S11, S25, S30, S44).

- **What the outputs support:** the mean 1–5 satisfaction score of survey respondents, with response counts and response rates, for the network, by branch (4 rows) and by month (12 rows). There is no satisfaction by department or doctor, no score distribution and no comments, so none are shown or estimated.
- **Cards:** average satisfaction (K28, 4.38 / 5) with its response count (K26, 29,704) and response rate (K27, 34.19%) in the same card; the responses and rate on their own; and completed visits (K02), the only visits that could respond.
- **Who the score describes:** completed visits split into those with a response and those without (derived: K02 − K26), with the survey data checks from Module 7 listed as passed.
- **Key takeaways and a "How to read these figures" box:** respondents only, so the score may not represent every patient; read it with its response count and rate; no significance tests were run, so small gaps are described, not treated as real differences; no causes are claimed; what is not available.
- **One view at a time (branch or month):** average satisfaction on the full 1–5 axis with K28 as a dashed line, and the response rate on 0–100% with K27. Every axis label carries its number of responses (n); the hover gives average, responses of completed visits and rate. Table view included.
- **Visit times (completed visits):** K13 and K14, and average waiting and consultation time by branch. They are shown for context; the page does not relate them to satisfaction.
- **Missing values stay missing:** an average that is blank because a group has no responses is shown as "—", left off the chart (its axis slot stays) and named in the caption; it is never shown as zero.
- **Checks before display:** responses and completed visits by branch and by month must add up to K26 and K02; each stored response rate must equal responses ÷ completed visits; the response-weighted averages must agree with K28 within rounding; K27 must equal K26 ÷ K02; scores must lie within 1–5 and rates within 0–100; the survey checks must have passed. Otherwise the page stops with an error.

### Section 6: No-Show Prediction

Sources (Module 4 outputs under `reports/noshow/`): `final_test_metrics.json`, `threshold_comparison_test.csv`, `subgroup_evaluation.csv` (test rows only), `feature_importance_permutation.csv` (validation). The question, target, prediction time and data periods are quoted from `docs/MODULE4_NOSHOW_PREDICTION.md`, because the outputs do not contain them.

- **Cards:** test ROC-AUC 0.594 (95% CI 0.575–0.613) next to the lead-time-only baseline's 0.597; test PR-AUC 0.135 (95% CI 0.123–0.150) next to the baseline's 0.134; and the test no-show share, 7.99% (1,132 of 14,164 test bookings, cancellations excluded).
- **Verdict, decided by the stored intervals:** both baseline values lie inside the model's intervals, so the page says the model does not outperform the baseline. If they did not, it would say only that they differ beyond the model's intervals, and that this is not a formal test.
- **What was evaluated:** the design quoted from the Module 4 document, and the selected model (logistic regression, `logreg_C0.1_none`), its selection rule and threshold (0.114, maximum F1 on validation).
- **Model versus baseline:** ROC-AUC and PR-AUC on a full 0–1 axis. The model and the baseline share one colour; chance is grey; only the model has an interval line, because the baselines have none stored.
- **"How to read" box:** ROC-AUC measures ranking, not accuracy; PR-AUC is read against the no-show share; accuracy is misleading; the threshold is statistical, not operational; importance is not causation; how this page differs from Section 3.
- **Threshold:** flagged share, precision, recall and accuracy at the selected threshold, the confusion matrix, and precision and recall for the "top X% risk" rules with the no-show share as reference. No point is marked as best.
- **Performance by group:** test ROC-AUC with 95% intervals by patient type, age group or weekday, at the 4 decimals stored in the file. Groups whose interval includes 0.5 are named as not shown to be better than chance (first-time patients).
- **What the model relies on:** permutation importance on validation data (lead time dominates), described as a property of the model, not a cause.
- **What the model cannot do:** it is not deployed; no patient-level scores; it does not prevent no-shows or change revenue; first-time patients; one simulated year.
- **Checks before display:** required fields present and numeric (not NaN); AUCs and rates within 0–1; confusion-matrix counts add up to n and positives; precision, recall, specificity, accuracy, prevalence and flagged share match the counts; each estimate lies inside its interval; the test threshold is the frozen selection threshold; both baselines exist and were scored on the same test sample; every threshold-table row adds up to the test sample with matching precision and recall; the overall subgroup row matches the test sample and each view's groups add up to it. Otherwise the page stops with an error.
- **Not shown:** validation-only outputs (model comparison, calibration), coefficients, partial dependence, branch and department subgroups (stored only as IDs), and any patient-level prediction.

### Section 7: Forecast Accuracy

Sources (Module 5 outputs under `reports/forecasting/`): `final_test_metrics.json`, `model_comparison_test.csv`, `metrics_by_series_test.csv`, `metrics_by_horizon_test.csv` and `forecasts_selected_test.csv` (all 14,175 test forecasts of the selected model). The target, levels, periods, method, selection rule and metric definitions are quoted from `docs/MODULE5_DEMAND_FORECASTING.md`, because the outputs do not contain them. The page is labelled a historical backtest of one simulated year, not a live forecast and not a prediction for 2026.

- **Cards (selected model `roster_utilisation_4w`, test 8 Nov – 31 Dec 2025):** WAPE 3.32% network, 6.93% branch, 9.46% department, 18.79% clinic (the 32 branch–department series); level-balanced MASE 0.729; network bias +0.55%.
- **Takeaways:** network WAPE with the average miss (10.7 bookings a day) and bias; errors growing with detail, with the best and worst clinic (9.15% Colombo – General Medicine to 46.42% Negombo – Neurology); all 45 series with MASE below 1; and the selected roster rule doing worse on test than its fallback (`weekday_historical_average`, MASE 0.692), ranked 7th of 11 models, so the result is not evidence that the roster improves forecasts.
- **Metric explanations:** WAPE = Σ|forecast − actual| ÷ Σ actual, lower is better; MASE against the same-weekday-last-week benchmark on each series' training period, below 1 is better; level-balanced MASE; bias = Σ(forecast − actual) ÷ Σ actual, + means too high (sign confirmed from the stored forecasts).
- **What was tested:** the design quoted from the Module 5 document; the selected and fallback models; the selection metric; 45 scored test days.
- **Why accuracy differs by level:** WAPE per level, with the network, branch and department bars in one neutral colour and the clinic bar highlighted in the clinic colour used for clinics in the scatter, with bias, mean MASE and series size in the hover; a log-scale scatter of every series' WAPE against its average daily bookings; a table view.
- **Forecast versus actual:** a level selector (network, branch, department, clinic) and a series selector; actual (solid) and next-day forecast (dashed, diamond markers) per test day; forecast-minus-actual bars; the series' whole-test WAPE, bias and MASE; a day-by-day table; for branch, department and clinic, the WAPE of every series at that level with a table. Next-day forecasts stand for all horizons because this model's forecast for a date is identical at horizons 1–7 (stored horizon metrics differ by 0.00 points).
- **Models:** all 11 models' test level-balanced MASE, with the MASE = 1 benchmark line and the selected and fallback models labelled, plus a table. The caption explains that the selection was frozen on validation and not changed after the test.
- **Limits:** backtest only; one simulated year; low network error does not mean every clinic is accurate; eight-week windows; levels forecast separately; stored 80% and 95% intervals are not drawn because they covered only 77.55% and 89.08% on test.
- **Checks before display:** the selected and fallback blocks name the models in `selection`; every headline metric present, numeric and finite, WAPE and MASE not negative, coverage within 0–100; the comparison table matches the JSON for both models; the series file has one row per series at all four levels and its network WAPE matches; horizons 1–7 present at every level with matching WAPE; forecasts only from the selected model, not negative and complete; WAPE at every level and the network bias recalculated from the forecasts within 0.001 points; each series' actual total and WAPE recalculated from the forecasts. Otherwise the page stops with an error.
- **Not shown:** validation-only tables, interval bands, the 24 Dec 2025 example origin, residual summaries, any forecast beyond the 2025 test period, and Module 6 roster-optimisation outputs.

### Section 8: Data Quality & Methodology

Sources read by the page: `sql/data_quality_checks.csv`, `sql/sql_run_summary.json`, and, for the limitations only, `sql/overall_kpis.csv` (K27), `noshow/final_test_metrics.json` and `forecasting/final_test_metrics.json`. Provenance facts that no report holds are quoted, not loaded, from `data/raw/synthetic/dataset_metadata.json`, `data/raw/synthetic/SHA256SUMS`, `data/raw/real/SOURCE.md`, `docs/MODULE7_SQL_ANALYTICS.md`, `docs/MODULE3_VALIDATION_REPORT.md` and `README.md`. The data layer reads only `reports/`, so no shared module was changed; the tests check every quoted fact against its file.

- **Cards:** SQL checks passed 67 of 67 (0 failed), source-file checks 52 of 52, built-table checks 15 of 15, 10 source files hash-checked by the runner, 100,000 appointments.
- **Status:** what the checks confirm (keys, references, consistency, valid values, row counts) and what they cannot (realism, every possible issue, anything about a real hospital). If any check failed, an error banner and the failed check IDs replace the success sentence.
- **Provenance:** the synthetic dataset (synthetic simulation, 1 Jan – 31 Dec 2025, seed 42, Sri Lanka-inspired with amounts in LKR, `SYNTHETIC_SIMULATION` label) beside the Brazil 2016 Kaggle dataset (110,527 appointments, CC BY-NC-SA 4.0, prepared but not analysed and never combined); the row counts the SQL run loaded. "Patient records" (25,000) are all registered patients; a caption explains that K09 on the Executive Summary (22,195 unique patients) counts only those with at least one 2025 booking.
- **Raw-data checksums:** the 10 SHA-256 values recorded by the SQL run, with the runner's rule quoted from the Module 7 document. The page does not re-hash the files and says how to check them on disk.
- **Data-quality checks:** the ten documented groups with passed counts and violations, and all 67 checks with a "Failed checks only" view inside an expander that opens by itself when any check failed. Both are static tables whose descriptions wrap, with name, result and description first so they show on a phone screen without sideways scrolling; the Module 1 validator and Module 3 checks are listed as documented but not re-checked here.
- **Methodology:** the eight workflow stages and the tools used; descriptive analysis, model evaluation, historical backtesting and automated software tests distinguished.
- **Limitations:** synthetic data and one year; no-show ROC-AUC 0.594 against 0.597 for the lead-time rule; forecast WAPE 3.32% for the network against 18.79% for clinics, and the selected model behind its fallback (MASE 0.729 against 0.692); survey coverage 34.19%; operational-metric assumptions; descriptive comparisons; no live service; Module 6 and the Brazil dataset not included.
- **Checks before display:** check IDs unique, matching their layer and exactly the documented list; violation counts whole and not negative; every pass flag True or False and agreeing with its violation count; the run summary's totals equal the check list; 10 SHA-256 values; the needed row counts whole numbers, and built-table counts equal to source counts wherever the model check that vouches for them passed; the limitation figures present and in range. Otherwise the page stops with an error and shows no success message.
- **Not shown:** quality scores (none exist), the Module 3 output files (generated locally, not committed), Module 6 optimisation results, and anything from the Brazil dataset.

## 4. Data-source rules

1. **Committed outputs only.** The dashboard reads the 28 registered CSV and JSON files under `reports/sql/`, `reports/forecasting/` and `reports/noshow/` (listed in `data.SOURCES`). It does not read `data/raw/`, `data/processed/` or any ignored local file, so waiting-time breakdowns that exist only in local EDA files are not used.
2. **No invented values.** Figures are displayed as stored. KPIs keep their stored definitions and units (`count`, `%`, `LKR`, `days`, `minutes`, `score 1-5`). Nothing is replaced by sample, simulated or default data.
3. **Fail loudly.** A missing file raises `MissingSourceError`. A missing column or key, an empty file or a file that cannot be parsed raises `SchemaError`. Both errors name the file. The About page lists the status of every source.
4. **Schema checks.** Each CSV source must contain its full committed header. Each JSON source must contain its expected top-level keys.
5. **Text stays as written.** Only truly empty cells are treated as missing. Values such as `NA` or `None` in a text column are kept.
6. **Paths stay inside `reports/`.** Paths that lead outside the folder are refused.
7. **Complete figures.** A page can require its figure columns to be complete and numeric (`data.require_numeric`). A blank or non-numeric cell then stops the page with an error naming the file, column and row, instead of leaving a gap in a chart.
8. **Module 6 is excluded.** The experimental operations-optimisation outputs (`reports/optimization/`) are refused by design. The check is made on the resolved path, so a path such as `sql/../optimization/...` is refused too.
9. **Caching.** Loads are cached with `st.cache_data`. The file's modification time is part of the cache key, so an updated report is read again.
10. **Read-only.** Nothing in the dashboard writes to disk.
11. **One shell source on every page.** The sidebar's data-status card reads `sql/data_quality_checks.csv` on every page, including Home and the About page (`data.SHELL_SOURCE_KEYS`). `data.quality_status` summarises it exactly as recorded (checks, passed, failed, violations) and refuses results that contradict themselves: a missing column, no rows, a pass flag that is not True or False or that disagrees with its violation count, or a violation count that is not a whole number of at least 0. The card then shows the passed or failed counts and the violations, with the note that the data is synthetic and not live. If the file cannot be read or is refused, the card says the validation results could not be read; the sidebar never stops a page. This file is one of the 28 registered sources and is also read by Sections 5 and 8.

## 5. Presentation rules

- **Percentages** are stored on a 0–100 scale and shown as stored (7.72 shows as `7.72%`). They are never multiplied by 100.
- **Rates are never added or averaged across rows.** A combined rate is recalculated from its counts with `formatting.pooled_rate_pct`. For example, pooling the branch no-show counts reproduces K06 (7.72%).
- **Breakdowns overlap.** `no_show_by_factor` and `revenue_breakdown` describe the same bookings several ways, so they are shown one factor or one dimension at a time and never totalled across them.
- **A missing value is shown as `—`**, never as zero.
- **Colours.** The eight categorical colours are used in a fixed order. The order was checked with a colour-vision validator against both current chart surfaces, the chart-panel background `#10172A` (`charts.CARD_BG`) and the page background `#0A0F1C` (`charts.PAGE_BG`): adjacent pairs pass protan, deutan and tritan simulation (smallest adjacent difference ΔE 10.1), and every colour has at least 3:1 contrast against both surfaces. Blue and purple are kept apart in the chart palette because they look alike to protan readers, so the purple accent is mainly used in the interface. Status colours are reserved for good, warning, serious and critical, and are always shown with a text label.

## 6. Analytical safeguards

- **No-show model performance is modest.** The About page reads the test ROC-AUC (0.594) and the lead-time-only baseline (0.597) from `reports/noshow/final_test_metrics.json`. There are no patient-level risk scores.
- **Forecasts are 2025 historical backtests**, not forecasts of future demand.
- **Potential no-show billing (K25) is an estimate**, not confirmed lost revenue.
- **Satisfaction covers survey respondents only.** The response rate (K27) limits how representative it is.
- **Clinical-time utilisation (K18) assumes every slot is 30 minutes long.**
- **No branch-by-month figures.** `monthly_trends` is network-level only, and the dashboard does not derive further breakdowns.

## 7. Sections and sources (Phase 4B)

| # | Section | Main sources (under `reports/`) |
|---|---|---|
| 1 | Executive Summary (built) | `sql/overall_kpis.csv`, `sql/monthly_trends.csv` |
| 2 | Operations & Capacity (built) | `sql/branch_performance.csv`, `sql/department_performance.csv`, `sql/department_utilisation.csv`, `sql/doctor_utilisation.csv`, `sql/branch_department_matrix.csv`, `sql/overall_kpis.csv`, `sql/monthly_trends.csv` |
| 3 | No-Shows & Booking Behaviour (built) | `sql/no_show_by_factor.csv`, `sql/lead_time_bands.csv`, `sql/lead_time_by_department.csv`, `sql/overall_kpis.csv` |
| 4 | Revenue & Collections (built) | `sql/revenue_breakdown.csv`, `sql/estimated_noshow_billing_by_dept.csv`, `sql/monthly_trends.csv`, `sql/overall_kpis.csv` |
| 5 | Patient Experience (built) | `sql/overall_kpis.csv`, `sql/branch_performance.csv`, `sql/monthly_trends.csv`, `sql/data_quality_checks.csv` |
| 6 | No-Show Prediction (built) | `noshow/final_test_metrics.json`, `noshow/threshold_comparison_test.csv`, `noshow/subgroup_evaluation.csv`, `noshow/feature_importance_permutation.csv` |
| 7 | Forecast Accuracy (2025 backtest, built) | `forecasting/final_test_metrics.json`, `forecasting/model_comparison_test.csv`, `forecasting/metrics_by_series_test.csv`, `forecasting/metrics_by_horizon_test.csv`, `forecasting/forecasts_selected_test.csv` |
| 8 | Data Quality & Methodology (built) | `sql/data_quality_checks.csv`, `sql/sql_run_summary.json`, `sql/overall_kpis.csv`, `noshow/final_test_metrics.json`, `forecasting/final_test_metrics.json` |
| All | Sidebar data-status card (app shell, every page) | `sql/data_quality_checks.csv` |
| – | Home (welcome page, no figures) | None of its own; only the sidebar's shell source |

## 8. Testing

```bash
python -m unittest discover -s tests -p "test_dashboard*.py" -v
```

The tests cover:
- path resolution, including traversal and the Module 6 exclusion
- CSV and JSON loading, using temporary files
- errors for missing files, missing columns and malformed files
- that every registered source loads from the committed reports without changing them
- formatting edge cases
- the chart theme, including title wrapping, the room kept above wrapped titles and legends, and the vertical toolbar
- a headless run of the About page (the former landing page) with Streamlit's `AppTest`
- Home and the navigation (`test_dashboard_home.py`): Home is the default page and runs with no errors or warnings; the agreed wording, one page title and a visible disclaimer; every button and card link opens its section; no KPI cards, charts, metrics or tables, and no number other than the reporting year; only the sidebar's shell source is read; five local images, each with alt text and a credit; the About page is hidden from the navigation but linked from the sidebar; the navigation lists Home and then the eight numbered sections
- the sidebar data-status card: its counts equal the check file read independently, a failed check is shown as failed, contradictory or incomplete results are refused, and the headless app run shows the recorded counts with no invented update date
- the shared card options: a highlighted card needs an accent colour, and only the documented hero layouts are accepted
- source boundaries (Sections 2–8): each page's source-boundary test allows exactly the page's own sources plus the sidebar's shell source (`data.SHELL_SOURCE_KEYS`); for Sections 5 and 8 that file is already one of the page's own sources
- for the Executive Summary:
  - every KPI is shown once, at its stored precision and with its definition
  - every number in the page text traces back to a source value
  - the monthly sentences quote the true lowest and highest months
  - each chart's data, as sent to the browser, equals the CSV columns
  - a missing report shows an error instead of figures
- for Operations & Capacity:
  - the seven capacity KPIs are shown at their stored values with their definitions
  - the takeaways and captions quote the true lowest and highest branch, department, clinic, doctor and month
  - every number in the page text traces back to a source value
  - each of the seven charts, including after the measure and department controls change, equals the CSV columns
  - every heatmap label meets 4.5:1 contrast against its cell colour, recomputed independently of the page code
  - a missing file, a blank or non-numeric value, a missing column, a duplicated clinic or a missing KPI stops the page with one error and no charts
  - the page reads exactly its seven Module 7 sources plus the sidebar's shell source, and planted files in `reports/optimization/` never reach it
- for No-Shows & Booking Behaviour:
  - KPI values and definitions, and both no-show rates recalculated from their denominators
  - the takeaways quote the true extremes, and every number in the page text traces back to a source value
  - every chart and hover label on both rate bases, and the factor chart for each of the 11 factors
  - the overall reference line is the stored rate, not an average of group rates
  - no causal wording unless negated, no SMS-effect claim, no patient-level scores
  - a missing file, blank or non-numeric value, missing column, counts that do not add up, an inconsistent K08 or a missing KPI stops the page
  - the page reads exactly its four Module 7 sources plus the sidebar's shell source
- for Revenue & Collections:
  - KPI values and definitions, with every LKR amount in one of two formats (full to the cent, or millions to one decimal)
  - the takeaways and captions quote the true extremes, and every number in the page text traces back to a source value
  - every chart and hover label, for each of the five breakdowns; the reference lines are the stored K23
  - pending is never called overdue or certain to be collected, the estimate is never called lost revenue, and no recommendations appear
  - a missing file, blank or non-numeric value, missing column, a breakdown or the months not adding up, pending not equal to billed minus collected, an estimate not matching K25, visits not matching K02 or a missing KPI stops the page
  - the page reads exactly its four Module 7 sources plus the sidebar's shell source
- for Patient Experience:
  - the known overall figures (4.38 / 5, 29,704 responses, 34.19%) match the source and K27 is recalculated from K26 and K02
  - the score is always shown with its response count and rate; every axis label carries its n
  - the takeaways and captions quote the true extremes, and every number in the page text traces back to a source value
  - both views' charts and hover labels, and the reference lines are the stored K28 and K27
  - only branch and month views exist; the committed department and doctor outputs hold no survey columns
  - a month with no responses keeps a blank average (shown as "—", off the chart), not zero
  - no significance, causal, "all patients" or recommendation wording
  - a missing file, blank or non-numeric value, out-of-range score or rate, missing column, counts that do not add up, an inconsistent rate, K27 or K28, a failed survey check or a missing KPI stops the page
  - the page reads exactly its four Module 7 sources
- for No-Show Prediction:
  - the reported comparison (0.594 / 0.135 against 0.597 / 0.134) matches the source, and both baseline values lie inside the model's intervals
  - precision, recall and prevalence recalculated from the confusion matrix; the takeaways and every number in the page text trace back to the sources
  - both comparison charts (same colour for model and baseline, interval only on the model), the trade-off chart (no "best" point) and each subgroup view, including hover labels
  - no "outperforms", deployment, patient-level, prevention, revenue, optimal-threshold or causal claims unless negated; ROC-AUC explained as ranking and PR-AUC against the no-show share
  - the design statements appear in the Module 4 document
  - a missing file, missing baseline or field, non-numeric or NaN metric, metric outside 0–1, estimate outside its interval, inconsistent confusion matrix or precision, baseline on another sample, changed threshold, threshold or subgroup rows that do not add up, or a missing importance column stops the page
  - the page reads exactly its four registered Module 4 outputs plus the sidebar's shell source; the Module 4 outputs hold no patient-level rows, and validation rows are never shown as test results
- for Forecast Accuracy:
  - the reference figures (3.32 / 6.93 / 9.46 / 18.79% WAPE, level-balanced MASE 0.729, network bias +0.55%) match the source and the cards
  - WAPE at every level, the network bias and MAE recalculated from all 14,175 stored forecasts; forecasts identical at every horizon
  - the definitions, periods and selection facts appear in the Module 5 document; the takeaways and every number in the page text trace back to the sources
  - every chart's data and hover labels, for the network and a chosen branch, department and clinic; all 32 clinics selectable
  - no live-service or 2026 claims, no roster-improvement claim, the clinic weakness stated, no interval bands drawn
  - a missing file or field, a non-numeric, negative or out-of-range metric, a mismatched model, a headline or comparison that disagrees, a missing level or horizon, a blank or negative forecast, forecasts that do not reproduce the stored WAPE, actual totals that do not match, or rows from another model stops the page
  - the page reads exactly its five registered Module 5 outputs plus the sidebar's shell source
- for Data Quality & Methodology:
  - the check counts (67, 52 source, 15 model, 0 failed), every check row and the group totals match the check file and the run summary
  - the row counts match the run summary, and the patient-record count is labelled apart from K09; the recorded SHA-256 values equal `SHA256SUMS` and the hashes of the files on disk
  - every provenance, workflow, tool and limitation fact appears in the file it is quoted from; every number in the page text traces back to a source
  - no realism, representativeness, "every issue" or real-hospital claims unless negated; tests, checks, model evaluation and backtesting distinguished; Module 6 only described as experimental and not shown
  - a missing source, column or field, an invalid or disagreeing pass flag, totals that do not match, a missing or mislabelled check, row counts that contradict a passed check, a bad hash record or a missing limitation figure stops the page with no success message; a consistent failed check is shown as failed
  - the page reads exactly its five registered sources; the About page lists eight built sections with no Planned badge, and each section's listed sources, together with the sidebar's shell source, equal the files its page loads

## 9. Current limitations

- Home, the About page and all eight sections exist. Section 8 quotes provenance facts instead of loading them, because the data layer reads only `reports/`; it does not re-hash the raw files.
- The theme applies only when the app is launched from the repository root.
- The app has been checked headlessly (Streamlit `AppTest` and an HTTP check of a local server) and in Chrome. In the final review every page was checked in Chrome at the real window width of about 661 px (the window could not be resized), and at 375, 800 and 1440 px by loading the page in a frame of exactly that width inside the same window (1440 px scaled down to fit). The frame checks are layout checks, not a resized browser window or a real phone. In each, a script compared every chart's text with its chart's edges, the toolbar with the title, and the page width with the frame; the alternative views (measures, rate bases, breakdowns, subgroups and forecast levels) were checked at 375 px. On Forecast Accuracy the network actual and forecast lines lie close together on most days, so the forecast-minus-actual bars below them carry the differences. At narrow widths daily date labels rotate, and wide tables scroll sideways inside their own frame. Other browsers and real mobile devices have not been checked. Home was added later and checked in headless Chrome at 1920, 1440, 1280, 800 and 375 px viewport widths (emulated, not a real phone): no sideways scrolling, clipped text or overlaps, images loaded, the four cards four across at 1280 px and wider and one per row at 800 and 375 px (where the photo moves above the text), and each button opening its section when clicked.
- On the doctor chart, doctors with nearly equal values overlap; the hover and the table view show each one.
- Deployment has not been decided. The app runs locally only.
