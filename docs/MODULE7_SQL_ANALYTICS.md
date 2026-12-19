# Module 7 – SQL Business Analytics

> **Data notice:** every figure in this document comes from the **synthetic** hospital network created in Module 1. The results describe the simulation, not a real hospital. They show what the SQL analysis can reveal; they are not facts about real patients, doctors or revenue.

Module 7 answers management questions with SQL. It loads the committed synthetic CSV files into an in-memory DuckDB database, builds a star schema, checks data quality, runs eight analysis query files and exports 12 result tables to `reports/sql/`.

| Item | Location |
|---|---|
| SQL files | `sql/01_schema/` (schema), `sql/02_quality/` (quality checks), `sql/03_analysis/` (analyses) |
| Runner | `src/sql_analytics.py` |
| Outputs | `reports/sql/` (12 analysis CSVs, `data_quality_checks.csv`, `sql_run_summary.json`) |
| Tests | `tests/test_sql_analytics.py` (41 tests) |
| Engine | DuckDB 1.5.6 (pinned in `requirements.txt` and `requirements-lock.txt`) |

There is no Module 7 notebook: the SQL files are the analysis, and the CSV outputs are the results.

## 1. Business purpose and analytical questions

Hospital managers need one consistent set of numbers for bookings, attendance, capacity and billing. Module 7 provides that set and makes every definition visible in SQL, so each figure can be traced to its formula and denominator.

| # | Question | Answered by |
|---|---|---|
| 1 | How many bookings were completed, missed or cancelled, and what are the headline KPIs? | `overall_kpis.csv` |
| 2 | How do the four branches compare on volume, attendance, waiting time, utilisation and billing? | `branch_performance.csv` |
| 3 | Which departments carry the most demand, and how does each branch–department clinic perform? | `department_performance.csv`, `branch_department_matrix.csv` |
| 4 | How much of the scheduled doctor capacity is used, per doctor and per department? | `doctor_utilisation.csv`, `department_utilisation.csv` |
| 5 | Which booking, patient and doctor characteristics are associated with higher no-show rates? | `no_show_by_factor.csv` |
| 6 | How does booking lead time relate to no-shows and cancellations? | `lead_time_bands.csv`, `lead_time_by_department.csv` |
| 7 | Where does billing come from, how much is collected, and what billing could no-shows represent? | `revenue_breakdown.csv`, `estimated_noshow_billing_by_dept.csv` |
| 8 | How do the KPIs move month by month? | `monthly_trends.csv` |

## 2. DuckDB architecture

The runner (`src/sql_analytics.py`) works in this order:

1. **Verify the sources:** hashes every committed synthetic file and compares it with `data/raw/synthetic/SHA256SUMS`. Any difference stops the run.
2. **Open a restricted, in-memory database:** no `.duckdb` file is ever created. DuckDB may read only `data/raw/synthetic/`: `allowed_directories` names that folder, `enable_external_access` is off, and `lock_configuration` stops any query from changing these settings. The separate Brazil Kaggle dataset (`data/raw/real/`) and `data/processed/` cannot be read, and the two datasets are never combined.
3. **Staging views** (`sql/01_schema/01_staging.sql`): one `stg_*` view per source file with explicit column types. The runner checks that every view's columns equal its CSV header.
4. **Source checks** (`sql/02_quality/01_source_checks.sql`): 52 checks run *before* any table is built, so a problem is reported by its check name. Any violation stops the run.
5. **Dimensions and facts** (`02_dimensions.sql`, `03_facts.sql`), then 15 model checks (`sql/02_quality/02_model_checks.sql`). Any violation stops the run.
6. **Analyses** (`sql/03_analysis/01_…08_*.sql`): each file creates views named `analysis_<name>`; each view becomes `reports/sql/<name>.csv`. The runner stops if a file creates no view, a view returns no rows, or any value is a floating-point number.
7. **Re-hash the sources** and confirm they did not change during the run.
8. **Publish all or nothing:** every output is written to a temporary folder first and moved into `reports/sql/` only after the whole run succeeds. A failed run leaves no partial outputs. The runner refuses to write anywhere under `data/raw/`.

**Exact numbers.** Money is stored as `DECIMAL(12,2)`. Every exported number is an integer or a `DECIMAL`, rounded to two decimals at the final step, so the CSV files are byte-identical on every run. The time-difference checks use `date_diff('minute', start, end)`.

## 3. Star schema

```
                 dim_date (365)      dim_branch (4)     dim_department (8)
                        \                  |                 /
   dim_patient (25,000) — fact_appointment (100,000) — dim_doctor (49)
                        /         |                 \
        fact_payment (86,887)  fact_satisfaction (29,704)  fact_schedule_slot (218,624)
```

(Simplified: the lower three facts also join to the dimensions directly, not only through `fact_appointment`.)

`fact_appointment`, `fact_payment` and `fact_satisfaction` carry all five dimension keys (date, branch, department, doctor, patient), so each joins directly to every dimension. `fact_schedule_slot` carries every key except patient, because an empty slot has no patient. Payments, surveys and booked slots also link back to their booking.

| Table | Grain | Notes |
|---|---|---|
| `fact_appointment` | One row per booking | Status flags (completed / no-show / cancelled), lead time and lead-time band, waiting and consultation minutes (completed bookings only). Consultation minutes come from the source file; check S37 confirms they equal `date_diff('minute', start, end)`. |
| `fact_payment` | One row per payment = one per completed booking | Billed, collected and pending amounts. There are no payment dates, so billing is assigned to the visit date. |
| `fact_satisfaction` | One row per survey response | Completed visits only; about one in three completed visits has a survey response. |
| `fact_schedule_slot` | One row per bookable doctor slot (doctor × date × start time) | A slot holds at most one booking. `slot_length_minutes = 30` is an **assumption** (see section 5). |
| `dim_date` | One row per day of 2025 | Calendar attributes, ISO week, and `is_operating_day`. The 308 operating days are the dates with at least one scheduled slot. `booked_date` is not linked to it because some bookings were made in 2024. |
| `dim_branch`, `dim_department`, `dim_doctor`, `dim_patient` | One row per source record | Department standard duration and tariff range; doctor experience band; patient age band, gender, insurance type and home branch. Patient age is the static value in `patients.csv`, not recalculated at each appointment date. |

Constraints (primary keys, foreign keys, `NOT NULL`, `UNIQUE`) enforce structure, so a broken key stops the build. Business rules are reported by name in the quality checks.

## 4. Source datasets and data-quality checks

The module reads the 10 committed synthetic files in `data/raw/synthetic/`: `appointments`, `patients`, `doctors`, `branches`, `departments`, `doctor_schedules`, `payments`, `satisfaction`, `capacity_audit` and `dataset_metadata.json` (hash-checked only). It never modifies or regenerates them.

All **67 checks pass** (`reports/sql/data_quality_checks.csv` lists each one with its violation count).

| Group | Checks | What is checked |
|---|---|---|
| Uniqueness | S01–S11 | Primary keys are unique and not null; at most one payment and one survey per booking |
| Referential integrity | S12–S21 | Every foreign key points to an existing record |
| Cross-table consistency | S22–S25 | Branch and department agree between appointments, doctors, schedules, payments and surveys |
| Status rules | S26–S30 | Valid statuses; visit timings, payments and surveys exist for completed bookings only, and every completed booking has a payment |
| Dates and times | S31–S39 | Booking not after appointment; lead time correct and within 0–90 days; calendar fields correct; dates in 2025; consultation and arrival minutes match their timestamps |
| Payments | S40–S43 | Valid payment status; amounts not negative; Paid is collected in full, Pending has nothing collected; amounts within the department tariff |
| Satisfaction and value domains | S44, S50–S52 | Scores 1–5; valid ages and age bands; documented category values; minutes not negative |
| Capacity and schedule | S45–S47, S49 | Every booking matches one of its doctor's slots, no slot is double-booked, `capacity_audit` agrees with the schedule, slots start on the 30-minute grid |
| Provenance | S48 | Every record table is labelled `SYNTHETIC_SIMULATION` |
| Model checks | M01–M15 | Row counts equal the sources; operating days; one slot per booking; status flags; lead-time bands; payment totals; pending = billed − collected; dimension keys |

## 5. KPI definitions, formulas and denominators

Rates are calculated from summed counts and rounded once to two decimals. The table lists the 28 KPIs in `overall_kpis.csv`. The same definitions are used in every breakdown.

| ID | KPI | Formula and denominator | Value |
|---|---|---|---|
| K01 | Total bookings | All appointments booked for 2025, any status | 100,000 |
| K02–K04 | Completed / No-shows / Cancellations | Bookings by status | 86,887 / 7,722 / 5,391 |
| K05 | Completion rate | Completed ÷ all bookings | 86.89% |
| K06 | **No-show rate (main)** | No-shows ÷ **all bookings** | **7.72%** |
| K07 | Cancellation rate | Cancellations ÷ all bookings | 5.39% |
| K08 | No-show rate (attended basis, secondary) | No-shows ÷ (completed + no-shows), excluding cancellations; the Module 4 target definition | 8.16% |
| K09 | Unique patients | Distinct patients with at least one booking in 2025 | 22,195 |
| K10 | Operating days | Dates with at least one scheduled slot in this dataset | 308 |
| K11 | Bookings per operating day | All bookings ÷ operating days | 324.68 |
| K12 | Average booking lead time | Days from booking to appointment, all bookings | 12.70 days |
| K13 | Average waiting time | Completed bookings only | 4.29 min |
| K14 | Average consultation duration | Completed bookings only | 22.99 min |
| K15 | Available doctor slots | Scheduled bookable slots | 218,624 |
| K16 | **Booking utilisation** | All booked slots (any status) ÷ available slots | 45.74% |
| K17 | **Attended utilisation** | Completed bookings ÷ available slots | 39.74% |
| K18 | **Clinical-time utilisation** | Consultation minutes ÷ (available slots × 30 minutes) | 30.46% |
| K19 | Unused booked slots | No-shows + cancellations | 13,113 |
| K20 | Billed amount | Sum billed for completed visits, by visit date | LKR 406,020,084.02 |
| K21 | Collected amount | Sum collected for completed visits | LKR 381,391,850.91 |
| K22 | **Pending billed balance** | Billed but not yet collected (payment status Pending; 5,270 payments) | LKR 24,628,233.11 |
| K23 | Collection rate | Collected ÷ billed | 93.93% |
| K24 | Average bill per completed visit | Billed ÷ completed visits | LKR 4,672.97 |
| K25 | **Estimated potential billing from no-shows** | Σ over departments of (no-shows × department average bill per completed visit) | LKR 36,040,512.56 |
| K26 | Survey responses | Satisfaction responses (completed visits only) | 29,704 |
| K27 | Survey response rate | Responses ÷ completed bookings | 34.19% |
| K28 | Average satisfaction score | Respondents only, scale 1–5 | 4.38 |

**How to read the key definitions**

- **Two no-show rates.** The main rate (7.72%) uses all bookings as its denominator. The attended-basis rate (8.16%) excludes cancellations, matching the Module 4 prediction target. The branch, lead-time and no-show-factor tables show both, each labelled.
- **The 30-minute slot is an assumption.** The schedule file has slot start times on a 30-minute grid (08:00 to 15:30, Saturday to 12:30) but no slot-length column. Clinical-time utilisation assumes each slot is 30 minutes long. That assumption comes from this synthetic dataset's scheduling design; it is not a universal hospital standard. Booking and attended utilisation do not depend on it.
- **Pending billed balance (LKR 24.63M)** is billed but not yet collected. It is **not overdue receivables**: the data has no payment due dates or payment dates, so the age of the balance cannot be measured.
- **Estimated potential billing from no-shows (LKR 36.04M)** is an **estimate, not confirmed lost revenue**. It values each no-show at its department's average bill per completed visit. It does not know whether the slot was filled by another patient, whether the visit was rebooked, or whether the bill would have been paid. The total is calculated from unrounded department values; the department rows in `estimated_noshow_billing_by_dept.csv` are rounded separately and add up to LKR 36,040,512.55, LKR 0.01 less.
- **Satisfaction** describes respondents only. With a 34.19% response rate (monthly 33.48%–35.13%), the average may not represent all patients.
- **Operating day** means a date with at least one scheduled slot in this dataset.

## 6. The eight SQL analyses and their outputs

Each analysis aggregates every fact table in its own CTE before joining, so a payment or survey is never counted twice. SQL techniques used: joins, CTEs, `GROUP BY` aggregation, `CROSS JOIN` (to show every branch–department combination), and window functions (`RANK`, `NTILE`, `ROW_NUMBER`, `LAG`, running totals and a 3-month moving average), plus `quantile_cont` for medians and the 90th percentile.

| File | Output(s) | Rows | Contents |
|---|---|---|---|
| `01_overall_kpis.sql` | `overall_kpis.csv` | 28 | The KPIs in section 5, each with its unit and definition |
| `02_branch_performance.sql` | `branch_performance.csv` | 4 | Per branch: volume and share, status rates (both no-show definitions), waiting and consultation time, utilisation, billing and collection, survey responses, satisfaction, ranks |
| `03_department_performance.sql` | `department_performance.csv` | 8 | Per department: demand, status rates, consultation time versus standard duration, booking utilisation, billing, rank |
| | `branch_department_matrix.csv` | 32 | Every branch × department clinic: bookings, statuses, no-show rate, utilisation, share of the branch and of the department |
| `04_doctor_utilisation.sql` | `doctor_utilisation.csv` | 49 | Per doctor: working days, slots, booked and completed, the three utilisation measures, completed per working day, rank in department and network quartile |
| | `department_utilisation.csv` | 8 | The three utilisation measures pooled per department |
| `05_no_show_analysis.sql` | `no_show_by_factor.csv` | 46 | No-show and cancellation rates for 11 factors: branch, department, weekday, appointment hour, patient age band, gender, insurance type, SMS reminder, booked at home branch, first or repeat appointment in 2025, doctor experience band |
| `06_lead_time_analysis.sql` | `lead_time_bands.csv` | 4 | Same day, 1–7, 8–30 and 31–90 days: share of bookings, status rates |
| | `lead_time_by_department.csv` | 8 | Average, median and 90th-percentile lead time; same-day and 31–90-day shares |
| `07_revenue_analysis.sql` | `revenue_breakdown.csv` | 20 | Billed, collected, pending and collection rate by branch, department, payment method, patient insurance type and payment status |
| | `estimated_noshow_billing_by_dept.csv` | 8 | The K25 estimate per department, labelled as an estimate on every row |
| `08_monthly_trends.sql` | `monthly_trends.csv` | 12 | Monthly volume, status rates, utilisation, billing, survey response rate, satisfaction, month-on-month change, year-to-date totals, 3-month moving average (blank for January and February) |

`sql_run_summary.json` records the DuckDB version, the source file hashes, the row count of every table, the quality-check totals and the row count of each output.

## 7. Key findings (synthetic data)

All findings describe the simulation. Comparisons between groups are **descriptive associations, not causes**.

1. **Most capacity is not booked.** Only 45.74% of available doctor slots were booked and 39.74% attended. Booking utilisation ranges from 34.87% (Negombo) to 51.60% (Colombo) by branch, and from 31.40% (ENT) to 54.12% (Cardiology) by department. Clinics range from 22.14% (Negombo ENT) to 68.67% (Galle Cardiology).
2. **Clinical-time utilisation is lower again (30.46%)** because most departments' consultations are shorter than the assumed 30-minute slot. In Cardiology and Neurology, whose standard duration is 30 minutes, clinical-time and attended utilisation are almost equal (47.03% vs 47.07%; 31.31% vs 31.26%).
3. **Lead time shows the strongest no-show pattern.** Bookings made 31–90 days ahead have a 16.98% no-show rate, against 6.17%–7.22% for shorter lead times. They are 10.91% of bookings but 24.0% of no-shows (1,853 of 7,722). This agrees with Module 4, where lead time was the main predictor.
4. **Other factors differ only slightly.** Mondays have the highest no-show rate (8.63%) and Saturdays the lowest (6.97%). Bookings without an SMS reminder show 8.51% against 7.35% with one. This is descriptive only: reminders were not assigned at random, so the gap does not show that reminders reduce no-shows. Department, branch, age, gender and insurance differences are within about one percentage point of the overall rate.
5. **Billing and collection.** Billed LKR 406.02M, collected LKR 381.39M (93.93%). Collection rates are close across branches, departments and payment methods (93.57%–94.22%). The pending billed balance of LKR 24.63M is not described as overdue, because payment dates are not available. Cardiology has 17% of bookings but 22.74% of billing, because its average bill (LKR 6,245.20) is the second highest.
6. **No-show estimate.** No-shows are associated with an estimated LKR 36.04M of potential billing, the largest shares in Cardiology (22.06%) and General Medicine (18.30%). This is an estimate under stated assumptions, not confirmed lost revenue.
7. **Stable months.** Bookings per operating day stay between 315.38 and 330.00, the no-show rate between 7.17% (July) and 8.39% (September), and average satisfaction between 4.35 and 4.41. The simulation has little seasonality, so small monthly movements should not be read as trends.
8. **Patient experience.** Average satisfaction is 4.38 out of 5 among the 34.19% of completed visits that answered the survey. Average waiting time is 4.29 minutes and average consultation 22.99 minutes.

## 8. Caveats and limitations

- **Synthetic data.** The hospital network is simulated. Patterns reflect the simulation's design (for example, consultation times sit within ±0.13 minutes of each department's standard duration), and all findings need validating on real data before any decision.
- **30-minute slot assumption.** Clinical-time utilisation depends on it; the other utilisation measures do not.
- **Estimates are not losses.** The no-show and cancellation figures are not actual financial losses, and the pending balance is not overdue receivables.
- **Billing timing.** There are no payment dates, so billing and collection are reported by visit date.
- **Survey coverage.** Satisfaction covers 34.19% of completed visits.
- **Descriptive comparisons.** SMS, demographic and other category comparisons are not causal.
- **Patient attributes.** Age is the static source value, not recalculated at the appointment date. Insurance type comes from the patient record, not the individual payment.
- **First or repeat appointment** is based on appointment dates within 2025 only; visits before 2025 are not in the data.
- **One year only.** `dim_date` covers 2025, so there is no year-on-year comparison.
- **Number format.** All values in `overall_kpis.csv` share one `DECIMAL` column, so counts appear with two decimals (for example `100000.00`).
- **Not used.** The Brazil Kaggle dataset is not part of this module.

## 9. How to run

From the project root, with the project environment active (`pip install -r requirements-lock.txt` installs DuckDB 1.5.6):

```bash
# Build, check and publish reports/sql/ (about 7 seconds)
python src/sql_analytics.py

# Build and run every check without writing any files
python src/sql_analytics.py --no-export
```

The module needs only the committed raw synthetic files; it does not need `data/processed/` or any earlier module's outputs. If a source file does not match `SHA256SUMS` or any quality check fails, the runner prints `FAILED: …`, exits with code 1 and publishes nothing. Re-running produces byte-identical files.

**Tests** (about 1 minute):

```bash
python -m unittest discover -s tests -p test_sql_analytics.py -v
```

The 41 tests cover 11 areas: source integrity and file access, the star schema, quality checks, overall KPIs, branch/department/doctor results, no-show and lead-time results, revenue and the no-show estimate, monthly trends, double counting, export and publication, and safety. The expected values are recalculated independently in plain Python from the raw CSV files. Tests also confirm that a failed run publishes nothing, that the runner refuses to write under `data/raw/`, and that the source data is unchanged. All test outputs go to temporary folders; the tests never change `reports/sql/`.

## 10. Verification

| Check | Result |
|---|---|
| Data-quality checks | 67/67 passed (52 source, 15 model) |
| Independent recalculation (plain Python, in the test suite) | 1,765 cells, 0 mismatches |
| Second independent recalculation (pandas, during development) | 1,218 cells, 0 mismatches |
| Reproducibility | Two full runs produce byte-identical outputs |
| Planted mistakes (wrong denominator, early rounding, 15-minute slots, truncated lead time, and others) | 7 of 7 detected by the tests |
| Source files | Unchanged before and after every run (SHA-256) |
