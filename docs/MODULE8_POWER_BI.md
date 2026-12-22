# Module 8 – Power BI Dashboard

> **SYNTHETIC DATA.** Every figure comes from the Module 1 simulation of a hypothetical Sri Lankan private
> hospital network. Nothing here describes the performance of a real hospital.

| | |
|---|---|
| Status | **Complete.** The source workbook is built and validated locally (section 9). The workbook was uploaded to Power BI Service, and a seven-page report was built by hand on the resulting semantic model (section 7) |
| Tool | Power BI Service (web), Microsoft Fabric Free licence, *My workspace* |
| Data | `powerbi/medinsight_powerbi_source.xlsx`, a lossless copy of the validated Module 7 SQL outputs and the Module 5 forecast backtest results |
| Code | `src/powerbi/build_workbook.py`, `src/powerbi/validate_workbook.py` |
| Tests | `tests/test_powerbi_workbook.py` (31 tests) |
| Dashboard | 7 pages: Executive Overview, Branch Performance, Department & Doctor Performance, Appointments & No-Shows, Revenue & Payments, Monthly Trends, Forecast Accuracy – Backtesting (section 7) |

## 1. Purpose

The dashboard presents the results of Modules 5 and 7 to a hospital-management audience: overall performance, branches, departments and doctors, no-shows, revenue, monthly trends, and how accurate the demand forecasts were in a 2025 backtest.

**Design principle: Power BI displays results, it does not recalculate them.** The KPIs were calculated and tested in SQL (Module 7, 67/67 quality checks, 41 tests). The dashboard shows those values. A new calculation is used only where a visual combines several rows (for example, a no-show rate for a slicer selection). It is then a ratio of the SQL counts using the same definition, and it is checked against the SQL result (section 8).

## 2. Architecture and decisions

```
reports/sql/*.csv (Module 7)          reports/forecasting/*.csv (Module 5)
            \                                 /
             src/powerbi/build_workbook.py   (read-only: copies values, adds 2 lookup tables,
                                              1 sort column and a manifest)
                          |
             powerbi/medinsight_powerbi_source.xlsx   <-- src/powerbi/validate_workbook.py
                          |                               (cell-by-cell against the CSVs)
             Power BI Service: Upload -> one semantic model -> one report with 7 pages
```

| Decision | Reason |
|---|---|
| **One Excel workbook with 22 tables, uploaded once** | A Power BI report connects to exactly one semantic model. Uploading a CSV creates a separate model for each file, and the service has no documented way to add a local CSV to an existing model. One workbook gives one model holding every table. |
| **New semantic model; the existing `overall_kpis` model and report are left untouched** | Nothing is deleted or overwritten. The existing report stays as the first proof of concept. |
| **Values copied, not recalculated** | The SQL outputs are the single source of truth. Recalculating in Power BI would create a second, untested version of the business logic. |
| **Hybrid automation** | Microsoft's APIs and MCP servers cannot create report visuals on this licence (section 10). Data preparation, validation and documentation are automated; the report was built by hand in the browser, and section 8 lists the values to check it against. |
| **Raw text in, exact values out** | The CSVs are read with Python's `csv` module, not pandas, so no type is guessed. Each value is converted by an explicit rule (section 4) and checked cell by cell. |
| **Deterministic build** | Fixed workbook and zip timestamps: building again from unchanged sources gives a byte-identical file (tested). |

## 3. Workbook inventory

22 sheets, each holding exactly one Excel table with the same name. Power BI imports Excel *tables*.

| # | Table | Source | Rows | Cols | One row per |
|---|---|---|---|---|---|
| 1 | `overall_kpis` | reports/sql/overall_kpis.csv | 28 | 5 | KPI (K01–K28) |
| 2 | `branch_performance` | reports/sql/branch_performance.csv | 4 | 25 | branch |
| 3 | `department_performance` | reports/sql/department_performance.csv | 8 | 20 | department |
| 4 | `branch_department_matrix` | reports/sql/branch_department_matrix.csv | 32 | 13 | branch × department |
| 5 | `doctor_utilisation` | reports/sql/doctor_utilisation.csv | 49 | 21 | doctor |
| 6 | `department_utilisation` | reports/sql/department_utilisation.csv | 8 | 9 | department |
| 7 | `no_show_by_factor` | reports/sql/no_show_by_factor.csv | 46 | 11 + 1 | factor × category |
| 8 | `lead_time_bands` | reports/sql/lead_time_bands.csv | 4 | 12 | lead-time band |
| 9 | `lead_time_by_department` | reports/sql/lead_time_by_department.csv | 8 | 8 | department |
| 10 | `revenue_breakdown` | reports/sql/revenue_breakdown.csv | 20 | 9 | dimension × category |
| 11 | `est_noshow_billing_by_dept` | reports/sql/estimated_noshow_billing_by_dept.csv | 8 | 8 | department |
| 12 | `monthly_trends` | reports/sql/monthly_trends.csv | 12 | 25 | month of 2025 |
| 13 | `data_quality_checks` | reports/sql/data_quality_checks.csv | 67 | 5 | quality check |
| 14 | `fc_model_comparison_validation` | reports/forecasting/model_comparison_validation.csv | 11 | 13 | model |
| 15 | `fc_model_comparison_test` | reports/forecasting/model_comparison_test.csv | 11 | 12 | model |
| 16 | `fc_metrics_by_series_test` | reports/forecasting/metrics_by_series_test.csv | 495 | 11 | model × series |
| 17 | `fc_interval_coverage_test` | reports/forecasting/interval_coverage_test.csv | 56 | 8 | model × level × horizon |
| 18 | `fc_example_origin_20251224` | reports/forecasting/forecast_example_origin_2025-12-24.csv | 315 | 13 | series × horizon |
| 19 | `fc_forecasts_selected_test` | reports/forecasting/forecasts_selected_test.csv | 14,175 | 13 | origin × series × horizon |
| 20 | `dim_branch` | derived from branch_performance | 4 | 2 | branch |
| 21 | `dim_department` | derived from department_performance | 8 | 2 | department |
| 22 | `source_manifest` | the workbook itself | 21 | 9 | workbook table |

**Additions to the source data (the only differences from the CSVs):**

1. **`no_show_by_factor.source_row_order`**: the integers 1–46 in the CSV's original row order. It is a **dashboard-supporting column, not an SQL output**. Its only use is to sort categories within their factor (for example Monday → Saturday, 08:00 → 15:00). The 11 original columns, their values and the row order are unchanged, and `reports/sql/no_show_by_factor.csv` is not modified.
   - **Use it to sort a visual, not with *Sort by column*.** Power BI's *Sort by column* needs one sort value per distinct category value, but `category` repeats: `Yes` (rows 37 and 39) and `No` (rows 38 and 40) appear under both *SMS reminder sent (descriptive)* and *Booked at home branch*. Setting `category` to sort by `source_row_order` would therefore be refused. Instead, put the `Category Order` measure (section 5.4) in the visual's *Tooltips* and choose *More options (…) → Sort axis → Category Order*, then *Sort ascending*. Without model editing, use `source_row_order` itself in *Tooltips* with the aggregation *Minimum*.
2. **`dim_branch`, `dim_department`**: the key and name columns of `branch_performance` and `department_performance`, in source order. They exist only to support relationships and shared slicers.
3. **`source_manifest`**: for every table, its type (`sql_output`, `forecast_backtest`, `derived_dimension`), source file, the source file's SHA-256 hash, source and workbook sizes, and a note. Every note says the data is SYNTHETIC; forecast notes say "2025 backtest evaluation; not a future forecast".
4. **One rename**: `estimated_noshow_billing_by_dept` → `est_noshow_billing_by_dept`, because Excel sheet names are limited to 31 characters.

Excel keeps 15 significant digits. The longest source number has 11, so no precision is lost (the build refuses any source value with more than 15).

## 4. How values are written

Each column is typed from its raw CSV text, using all of its non-blank values:

| Raw text in every non-blank cell | Written as | Excel format | Examples |
|---|---|---|---|
| `True` / `False` | boolean | General | `passed`, `forced_zero`, `uses_roster` |
| whole number without leading zeros | integer | `0` | bookings, ranks, `horizon` |
| number with a decimal point | number (exact double) | `0.` + the source's decimal places | `7.72`, `406020084.02`, `123.5691` |
| `YYYY-MM-DD` | date | `yyyy-mm-dd` | `month_start`, `origin_date`, `target_date` |
| anything else | text | `@` (Text) | `BR01`, `DOC001`, `K20`, `08:00`, `0-17`, `1-7 days`, `BR01\|DEP01` |
| blank | **empty cell (never 0)** | – | January's `bookings_change_vs_previous_month`; January and February's `bookings_3_month_moving_avg` |

## 5. Semantic model specification

This section is the model specification the report was built on, written as steps so the model can be rebuilt from the workbook. The completed model has the 22 tables of section 3 and exactly the four relationships of section 5.2.

### 5.0 Post-upload verification (before building any visual)

When rebuilding, do these checks in order, on the **new** semantic model created from `medinsight_powerbi_source.xlsx`. Never open, edit or replace the existing `overall_kpis` model or its report.

1. **Name and location.** *My workspace* shows a new semantic model named after the file, and the `overall_kpis` model and report are still there, unchanged.
2. **Is browser model editing available?** Open the new semantic model, then *Open data model*. Editing is available if the ribbon offers *New measure* and *Manage relationships*. Model editing in the service can be turned off by a tenant administrator, and it requires write permission on the model, which the owner has.
   - Model changes save automatically and **cannot be undone**; the model's version history is the only way back. Make one change at a time and check it.
   - **If editing is not available**, use the *fallback* in section 5.6. Do not try to work around the restriction.
3. **Tables.** 22 tables with the row counts in section 3.
4. **Relationships.** Open *Manage relationships*. Delete every relationship that is not one of the four in section 5.2. The most likely automatically detected ones join same-named columns that are unique in more than one table:
   - `department_id` (unique in `department_performance`, `department_utilisation`, `lead_time_by_department`, `est_noshow_billing_by_dept` and `dim_department`)
   - `branch_id` (unique in `branch_performance` and `dim_branch`)
   - `model` (unique in `fc_model_comparison_test` and `fc_model_comparison_validation`, and repeated in the other `fc_*` tables)

   Such one-to-one, both-direction links create ambiguous filter paths. Afterwards the list must contain exactly the four relationships in section 5.2.
5. **Data types**, as in section 5.1.
6. Record the result of each step with a screenshot before building page 1.

### 5.1 Data types to confirm after upload

Power BI's import can re-detect types. Check these in the model view:

| Column(s) | Required type |
|---|---|
| every `*_id`, `doctor_name`, `category`, `lead_time_band`, `series_id`, `kpi_id` | Text (`no_show_by_factor[category]` contains `08:00`, which must not become a Time) |
| `monthly_trends[month_start]`, `fc_*[origin_date]`, `fc_*[target_date]` | Date (they may arrive as *Date/Time* with 00:00; change them to *Date*) |
| counts (`bookings`, `completed`, `no_shows`, …) | Whole number |
| `*_pct`, `*_lkr`, averages, forecast values | Decimal number |
| `passed`, `forced_zero`, `uses_roster` | True/false |

### 5.2 Relationships

Create exactly these four relationships, and delete any others that Power BI detects automatically (section 5.0, step 4):

| From (one) | To (many) | Cardinality | Cross-filter |
|---|---|---|---|
| `dim_branch[branch_id]` | `branch_department_matrix[branch_id]` | 1 : * | single |
| `dim_branch[branch_id]` | `doctor_utilisation[branch_id]` | 1 : * | single |
| `dim_department[department_id]` | `branch_department_matrix[department_id]` | 1 : * | single |
| `dim_department[department_id]` | `doctor_utilisation[department_id]` | 1 : * | single |

The per-branch and per-department summary tables (`branch_performance`, `department_performance`, `department_utilisation`, `lead_time_by_department`, `est_noshow_billing_by_dept`) can stay unrelated: each already holds one row per branch or department and is used on its own. Relating them would create one-to-one, both-direction relationships, which add no value here.

**Not related, by design:** `overall_kpis`, `no_show_by_factor`, `revenue_breakdown`, `lead_time_bands`, `monthly_trends`, all `fc_*` tables, `data_quality_checks` and `source_manifest`. These are long-format or single-grain tables, each filtered inside its own visuals.

The two lookup tables filter only `branch_department_matrix` and `doctor_utilisation`, always from the lookup to the data. There is no path between `dim_branch` and `dim_department` and no other table is related, so no filter path is ambiguous.

**Slicer scope (important).** A `dim_branch` or `dim_department` slicer filters only those two tables. Visuals built on the summary tables would **not** change, so a page could show a filtered visual next to an unfiltered one. Therefore:
- **Page 2 has no branch or department slicer.** It is a comparison page and shows every branch at once.
- **On page 3 the Branch and Department slicers filter the three doctor charts only.** Select each slicer, open *Edit interactions* (Format ribbon) and set the six department charts to *None*, so they always show every department.
- On every other page, use no slicers from the lookup tables.

### 5.3 Aggregation rules

- **Never add up percentages, averages, rates, scores or ranks.** For every such column, set *Summarization* to *Don't summarize*.
- **Never total across factors or dimensions.** `no_show_by_factor` holds 11 complete breakdowns of the same 100,000 bookings, and `revenue_breakdown` holds 5 breakdowns of the same LKR 406.02M. Every visual on these tables needs a filter (or single-select slicer) on `factor` or `dimension`.
- **`overall_kpis[value]` mixes units** (count, %, days, minutes, LKR, score). Always filter it to one `kpi_id`; the measures below do that.
- Percentages are stored as percentage points on a 0–100 scale (`7.72` means 7.72%). They are shown with the format string `0.00"%"`, not divided by 100.
- **Do not use Power BI's Percentage format** (the *%* button or the *Percentage* format type). It multiplies the value by 100, so 7.72 would be shown as 772.00%.
- **The factor selector on page 4 is single-select.** Use a slicer on `no_show_by_factor[factor]` with *Single select* and *Require single selection* turned on, so exactly one factor is always shown.
- **The Revenue Dimension slicer on page 5 is single-select.** It is a slicer on `revenue_breakdown[dimension]` with *Single select* and *Require single selection* turned on. Each of the five dimensions (Branch, Department, Payment method, Patient insurance type, Payment status) is a complete breakdown of the same LKR 406.02M, so adding dimensions together would count the same revenue several times (LKR 2,030.10M for all five).
- **`fc_interval_coverage_test` repeats the same coverage for all 7 horizons** of a level (the intervals are calibrated per series, not per horizon), and it holds two models (`roster_utilisation_4w` and the fallback `weekday_historical_average`). Filter it to one horizon and `model = "roster_utilisation_4w"`; otherwise `n` is counted 7 times and the two models are mixed. The dashboard uses `horizon = 7`, which gives the same coverage as any other single horizon.
- **`est_noshow_billing_by_dept` adds up to LKR 36,040,512.55**, LKR 0.01 less than K25 (36,040,512.56), because each department row is rounded separately. Show the total with the K25 card and turn off totals on the department visual. Both round to LKR 36.04M.

**Sort orders** (text columns otherwise sort alphabetically):

| Column | Correct order | How |
|---|---|---|
| `no_show_by_factor[category]` | source order within each factor (Monday → Saturday, 08:00 → 15:00) | sort the visual by the `Category Order` tooltip measure (section 3, item 1). *Sort by column* is refused because `Yes`/`No` repeat |
| `lead_time_bands[lead_time_band]` | Same day, 1-7, 8-30, 31-90 days (alphabetical would be 1-7, 31-90, 8-30, Same day) | *Sort by column* → `min_lead_days` (4 unique values, so this one works) |
| months in `monthly_trends` | January → December | put `month_start` on the axis, not `month_name` (alphabetical starts at April). In the field well, choose `month_start` itself, not *Date Hierarchy*, so the 12 months show as dates |

### 5.4 Measures

Type A: **the SQL value as it is**, picked by key. Type B: **a ratio of SQL counts** for visuals that combine rows, with the SQL formula.

The DAX below is the reference definition of each measure. Names used in the report may differ; what must match is the logic and the result (section 8).

```DAX
-- Type A: headline KPIs from overall_kpis (one per KPI used; pattern shown for K01)
Total Bookings =
CALCULATE ( MAX ( overall_kpis[value] ), REMOVEFILTERS ( overall_kpis ), overall_kpis[kpi_id] = "K01" )
```

| Measure | kpi_id | Format string |
|---|---|---|
| Total Bookings | K01 | `#,##0` |
| Unique Patients | K09 | `#,##0` |
| Completion Rate % | K05 | `0.00"%"` |
| No-show Rate % | K06 | `0.00"%"` |
| Cancellation Rate % | K07 | `0.00"%"` |
| No-show Rate (attended basis) % | K08 | `0.00"%"` |
| Booking / Attended / Clinical-time Utilisation % | K16 / K17 / K18 | `0.00"%"` |
| Billed (LKR) / Collected (LKR) / Pending billed balance (LKR) | K20 / K21 / K22 | `"LKR "#,##0.00` |
| Collection Rate % | K23 | `0.00"%"` |
| Estimated potential no-show billing (LKR) | K25 | `"LKR "#,##0.00` |
| Survey Response Rate % / Avg Satisfaction | K27 / K28 | `0.00"%"` / `0.00` |

For cards in millions, divide for display only, for example `Billed (LKR M) = [Billed (LKR)] / 1000000` with format `"LKR "0.00"M"`, which shows LKR 406.02M. (Write the number out; do not use scientific notation such as `1e6`.)

```DAX
-- Type A at native grain: show a row's SQL value only when exactly one source row is in view;
-- otherwise (totals, no factor selected, or Yes/No shared by two factors) show blank, never a wrong value
Factor No-show Rate % =
IF ( COUNTROWS ( no_show_by_factor ) = 1, MAX ( no_show_by_factor[no_show_rate_pct] ) )

Factor No-show Rate (attended basis) % =
IF ( COUNTROWS ( no_show_by_factor ) = 1, MAX ( no_show_by_factor[no_show_rate_attended_basis_pct] ) )

Factor vs Overall (pp) =
IF ( COUNTROWS ( no_show_by_factor ) = 1, MAX ( no_show_by_factor[no_show_rate_vs_overall_pp] ) )

-- Sorting helper (not a KPI): the category's original position, used only to sort the axis
Category Order =
MIN ( no_show_by_factor[source_row_order] )

-- Type B: ratio of counts for the page 2 branch x department matrix (same definitions as K06 and K16)
Matrix No-show Rate % =
DIVIDE ( SUM ( branch_department_matrix[no_shows] ), SUM ( branch_department_matrix[bookings] ) ) * 100
Matrix Booking Utilisation % =
DIVIDE ( SUM ( branch_department_matrix[bookings] ), SUM ( branch_department_matrix[available_slots] ) ) * 100
```

**Filter context.**
- `Factor …` measures: with one factor selected and `category` on the axis, each bar has exactly one row, so the measure returns the SQL value. On a total row, or for `Yes`/`No` when no single factor is selected, two or more rows are in view, so it returns blank. `no_show_by_factor` has no relationships, so only its own filters apply.
- `Category Order`: within one factor every category has one row. It is used only for sorting and is never displayed.
- `Matrix …` measures: they sum counts over whatever cells are in view (a cell, a branch row, a department column or the grand total) before dividing, so every subtotal is a correct ratio, not an average of percentages.
- **The page 2 Branch × Department No-Show Rate matrix uses a ratio measure of this kind** (Σ no-shows ÷ Σ bookings), not the `no_show_rate_pct` column. This is the correct approach: summing or averaging `no_show_rate_pct` would give meaningless subtotals (a sum of rates), or an unweighted average that ignores branch and department size. With the ratio measure, the branch subtotals equal `branch_performance` and the grand total equals K06 (7.72%).

Type B measures are full precision; SQL rounds once to 2 decimals. Shown at 2 decimals, they must equal the SQL values: at the cell level they equal the matrix columns, at the branch level `branch_performance`, at the department level `department_performance`, and for the network K06 = 7.72 and K16 = 45.74. All four levels were checked against the CSVs before upload (32 of 32 cells, 4 of 4 branches, 8 of 8 departments and the network match at 2 decimals). The same checks are repeated in Power BI in section 8.

### 5.5 Rules for single-grain tables

`branch_performance`, `department_performance`, `department_utilisation`, `doctor_utilisation`, `lead_time_bands`, `lead_time_by_department`, `est_noshow_billing_by_dept`, `revenue_breakdown` and `monthly_trends` hold one row per item shown. Put their SQL columns in visuals as they are (*Don't summarize* in the model, or *Maximum* in the visual) with totals turned off for any rate, average or rank column. Page 3 uses `department_utilisation` for department utilisation, never an average of the doctor rows.

### 5.6 Fallback if browser model editing is not available

Without model editing there are no new measures, relationships or *Don't summarize* settings, but every SQL value can still be shown exactly at its own row level:
- **KPI cards:** a card on `overall_kpis[value]` with a visual-level filter on one `kpi_id`, as in the existing `overall_kpis` report.
- **Single-grain tables:** set each value field's aggregation to *Maximum* in the visual and turn off totals and subtotals.
- **Branch × department matrix:** a matrix visual with `branch_department_matrix[no_show_rate_pct]` (*Maximum*) and subtotals and grand totals turned off. Subtotal ratios need the Type B measures, so they are left out.
- **Factor visuals:** a visual-level filter on exactly one `factor`, and *Minimum* of `source_row_order` in *Tooltips* for sorting.
- Page 2 and 3 slicers are left out, because there are no relationships.

The completed report did not need this fallback: its four relationships (section 5.2) and its ratio measure (section 5.4) were created in the service, which requires model editing. The fallback is kept for anyone rebuilding the report where model editing is switched off.

## 6. KPI dictionary

Definitions come from Module 7 (`overall_kpis.definition`, `docs/MODULE7_SQL_ANALYTICS.md` section 5) and Module 5. The *Page* column names the dashboard page where the KPI, or a breakdown of it, appears. A dash means it is not one of the visuals listed in section 7; the value is still available in `overall_kpis`.

| ID | KPI | Definition and denominator | Value | Page |
|---|---|---|---|---|
| K01 | Total bookings | All appointments booked for 2025, any status | 100,000 | 1 |
| K02–K04 | Completed / No-shows / Cancellations | Bookings by status | 86,887 / 7,722 / 5,391 | 1, 6 (monthly counts) |
| K05 | Completion rate | Completed ÷ all bookings | 86.89% | 1, 2 (by branch), 6 (monthly) |
| K06 | **No-show rate (main)** | No-shows ÷ **all bookings** | **7.72%** | 1, 2 (by branch), 4, 6 (monthly) |
| K07 | Cancellation rate | Cancellations ÷ all bookings | 5.39% | – |
| K08 | No-show rate (attended basis, secondary) | No-shows ÷ (completed + no-shows); excludes cancellations | 8.16% | 4 |
| K09 | Unique patients | Distinct patients with a booking in 2025 | 22,195 | 1 |
| K10–K11 | Operating days / Bookings per operating day | Dates with a scheduled slot / all bookings ÷ operating days | 308 / 324.68 | – |
| K12 | Average booking lead time | Days from booking to appointment, all bookings | 12.70 days | 4 (by department) |
| K13–K14 | Average waiting / consultation time | Completed bookings only | 4.29 / 22.99 min | – |
| K15 | Available doctor slots | Scheduled bookable slots | 218,624 | – |
| K16 | Booking utilisation | All booked slots (any status) ÷ available slots | 45.74% | 2 (by branch) |
| K17 | Attended utilisation | Completed bookings ÷ available slots | 39.74% | – |
| K18 | Clinical-time utilisation | Consultation minutes ÷ (available slots × 30 min). **Assumes every slot is 30 minutes long.** This is an assumption, not each department's standard appointment duration, which is 15, 20, 25 or 30 minutes | 30.46% | 3 (by department) |
| K19 | Unused booked slots | No-shows + cancellations | 13,113 | – |
| K20 | Billed amount | Billed for completed visits, by visit date | LKR 406.02M | 1, 5, 6 (monthly) |
| K21 | Collected amount | Collected for completed visits | LKR 381.39M | 1, 5, 6 (monthly) |
| K22 | Pending billed balance | Billed, not yet collected. **Not overdue receivables** (no payment dates exist) | LKR 24.63M | 5 (by category) |
| K23 | Collection rate | Collected ÷ billed | 93.93% | 1, 5 (by category) |
| K24 | Average bill per completed visit | Billed ÷ completed visits | LKR 4,672.97 | – |
| K25 | Estimated potential billing from no-shows | Each no-show × its department's average bill. **An estimate, not actual lost revenue** | LKR 36.04M | 5 |
| K26–K27 | Survey responses / response rate | Responses ÷ completed bookings | 29,704 / 34.19% | 1 (note), 6 (monthly) |
| K28 | Average satisfaction | **Survey respondents only**, not all patients; 1–5. Always shown with K27 | 4.38 | 1, 6 (monthly) |
| F1 | WAPE (weighted absolute percentage error) | Σ\|actual − forecast\| ÷ Σ actual, in %, over **all 1–7-day horizons** of the test period | network 3.32% (3.316, selected model, test) | 7 |
| F1b | WAPE by level | The same ratio over all series of one level (`wape_pct_branch`, `wape_pct_department`, `wape_pct_branch_department` in `fc_model_comparison_test`). Smaller series have larger relative errors. These level-wide figures are **not** what the page 7 branch and department charts show; those show per-series WAPE (section 7, page 7 filters) | branch 6.93% · department 9.46% · clinic 18.79% | 7 (text) |
| F2a | Level-balanced MASE (the selection metric) | Mean of the four levels' mean MASE (network, branch, department, clinic) | 0.729 | 7 |
| F2b | Network MASE | MAE of the network series ÷ its training-period MAE of "same weekday last week"; < 1 beats that baseline. In `fc_metrics_by_series_test` (`series_id = "ALL"`) | 0.697 | 7 (reference; not one of the KPI cards) |
| F3 | Bias | Σ(forecast − actual) ÷ Σ actual, in %. Positive means the model over-forecast | +0.55% | 7 |
| F4 | Interval coverage, per level | Share of test actuals inside the nominal 80% / 95% interval, for one level | network 77.78% / 82.22% · branch 69.44% / 87.78% · department 83.61% / 93.06% · clinic 79.38% / 93.25% | 7 |
| F4a | Interval coverage, level average | **Unweighted mean of the four level coverages** (Module 5's "Average" row). It is **not** a pooled coverage, the share of all forecasts inside their interval | 77.55% / 89.08% | – |

## 7. Dashboard pages

The completed report has seven pages. Every page has a consistent title and layout and a synthetic-data disclaimer (the figures come from a simulation and are not real hospital performance), and its charts are laid out without overlaps. The slicers, KPI formatting, chart readability and the historical-backtesting labels were checked by hand when the report was completed.

**Design guidelines** (from the build specification):
- Colours: deep navy `#1B2A4A` (primary series), blue `#2F6FD6` (accent), purple `#6B4FBB` (second series only), grey `#6B7280` (secondary text), light-grey canvas `#F4F6FA`, white visual backgrounds.
- Text: Segoe UI throughout. Titles 14 pt, labels at least 10 pt.
- Number formats: percentages to 2 decimals with the `0.00"%"` format string (section 5.3), LKR with the "LKR" prefix and M for millions on cards.
- Every visual has a title that says what it shows.

| Page | Business question | Visuals | Tables |
|---|---|---|---|
| **1 Executive Overview** | How is the network performing overall? | 8 KPI cards: Total Appointments (K01), Unique Patients (K09), Completion Rate (K05), No-Show Rate (K06, all bookings), Billed Amount (K20), Collected Amount (K21), Collection Rate (K23), Average Satisfaction (K28) · note: average satisfaction (4.38) covers survey respondents only, not all patients, and the survey response rate is 34.19% (K27) · Monthly Bookings vs Completed (line) · Monthly Appointment Cancellations · Total Bookings by Branch · synthetic-data disclaimer | overall_kpis, monthly_trends, branch_performance |
| **2 Branch Performance** | How do branches compare? | Total Bookings by Branch · Completion Rate by Branch · No-Show Rate by Branch · Branch × Department No-Show Rate matrix (a ratio measure, so subtotals and the grand total are true rates; section 5.4) · Completed Appointments by Branch and Department matrix · Booking Slot Utilisation by Branch · no slicers (comparison page) · synthetic-data disclaimer | branch_performance, branch_department_matrix, dim_branch, dim_department |
| **3 Department & Doctor Performance** | How well is capacity used? | six department performance charts, including clinical-time utilisation with a note that it assumes every slot is 30 minutes long while departments' standard appointment durations are 15, 20, 25 or 30 minutes · three doctor performance charts · Branch and Department slicers that filter **the three doctor charts only**; the department charts are unaffected (section 5.2) · synthetic-data disclaimer | department_performance, department_utilisation, doctor_utilisation, dim_branch, dim_department |
| **4 Appointments & No-Shows** | What patterns go with missed appointments? | two no-show KPI cards, each labelled with its denominator: 7.72% of all bookings (K06) and 8.16% attended basis, of completed + no-shows (K08) · Factor slicer (single select) · No-Show Rate by Selected Factor Category, with a horizontal 7.72% overall-average reference line · No-Show Rate Difference vs Overall Average (pp) · No-Show Rate by Appointment Lead Time, in ascending band order · Average Appointment Lead Time by Department · Share of Bookings Made 31–90 Days in Advance by Department · interpretation note: factor comparisons are descriptive associations, not causal · synthetic-data disclaimer | no_show_by_factor, lead_time_bands, lead_time_by_department, overall_kpis |
| **5 Revenue & Payments** | How are billing and collection performing? | Revenue Dimension slicer (*Single select*, *Require single selection*) · Billed Revenue by Category · Collected vs Pending Billed Amount by Category · Payment Collection Rate by Category · Estimated Potential Billing from No-Shows by Department (totals off) · Estimated Potential Billing KPI card (K25) · note: an estimate of potential billing, not actual lost revenue · synthetic-data disclaimer | revenue_breakdown, est_noshow_billing_by_dept, overall_kpis |
| **6 Monthly Trends** | How do indicators change during 2025? | Monthly Bookings vs Completed Appointments · Monthly Cancellations vs No-Shows · Monthly Billed vs Collected Revenue · Monthly Completion Rate vs No-Show Rate · Monthly Average Patient Satisfaction · Monthly Patient Survey Response Rate · every chart January → December 2025 in chronological order (section 5.3) · notes: satisfaction covers survey respondents only, and the response rate is shown for context · synthetic-data disclaimer | monthly_trends |
| **7 Forecast Accuracy – Backtesting** | How accurate were 1–7-day demand forecasts in the 2025 held-out test period? | Forecast Model Comparison – Network WAPE (including the baselines `naive_last_value` and `moving_average_7d`) · Forecast Error by Branch (WAPE of each branch series) · Forecast Error by Department (WAPE of each department series) · Actual vs Forecast – 7-Day Backtesting Example · Actual Forecast Interval Coverage – 7-Day Horizon · KPI cards: Network WAPE, Level-Balanced MASE, Network Forecast Bias · Forecast Model Evaluation – Test Results table · labelled as historical backtesting, not a 2026 forecast · synthetic-data disclaimer | fc_model_comparison_test, fc_metrics_by_series_test, fc_example_origin_20251224, fc_interval_coverage_test |

**Page 4 notes:**
- The two no-show rates use different denominators and are always labelled: **7.72%** of all bookings (main) and **8.16%** of completed + no-show bookings (attended basis, which excludes cancellations). They are not interchangeable.
- The reference line is K06 (7.72%), the overall rate on the same all-bookings basis as the factor bars.
- Factor comparisons are descriptive associations in synthetic data, not causes.

**Page 5 notes:**
- **Payment status** is one of the slicer's five dimensions. Its categories are Paid (collection rate 100%) and Pending (0%), by definition: it splits the same billed amount by whether it was collected.
- The five dimensions are alternative breakdowns of the same LKR 406.02M. They must never be added together as if they were independent revenue totals; the single-select slicer prevents that.
- The estimated potential billing from no-shows is **an estimate, not actual lost revenue**. The card shows K25, about LKR 36.04M (LKR 36,040,512.56). The department values add up to LKR 36,040,512.55, LKR 0.01 less, because each department row is rounded separately (section 5.3).

**Page 7 required text (Module 5):**
- Method: daily bookings for 45 series (network, 4 branches, 8 departments, 32 clinics), forecast 1–7 days ahead from rolling origins.
- Periods: training 1 Jan–13 Sep 2025, validation 14 Sep–7 Nov, test 8 Nov–31 Dec. Selection was frozen before the test.
- **Validation vs test.** Every result on page 7 is from the **held-out test period** (`fc_*_test` tables and `fc_example_origin_20251224`, which lies inside it). The main model comparisons use the test results (`fc_model_comparison_test`). Validation results are kept separate, in `fc_model_comparison_validation`; they were used to select the model before the test, and must not be mixed with or labelled as test results; for example, the selected model's network WAPE is 2.80% on validation and 3.32% on test.
- Selected model: `roster_utilisation_4w`, the simplest of the models tied on validation. Fallback without a roster: `weekday_historical_average`.
- Honest results: on test the selected rule (network WAPE 3.32% over 1–7-day horizons; level-balanced MASE 0.729; network MASE 0.697; bias +0.55%, a slight over-forecast) did slightly worse than the fallback (3.08%, 0.692) and the two roster ML models. Every reasonable model beat seasonal naive by about 25–35%.
- Error grows as series get smaller: level-wide WAPE (`fc_model_comparison_test`) is 3.32% for the network, 6.93% for branches, 9.46% for departments and 18.79% for clinics. These are one figure per level, not the per-branch or per-department values in the error charts.
- **Baselines.** `naive_last_value` (network WAPE 31.0%) and `moving_average_7d` (21.2%) appear in the model comparison as **comparison baselines**, not as candidate or selected models. They ignore the weekly pattern, which is why their errors are so much larger.
- Intervals under-cover: fewer actuals fall inside them than their nominal 80% and 95%. By level, 80% / 95% coverage is network 77.78% / 82.22%, branch 69.44% / 87.78%, department 83.61% / 93.06% and clinic 79.38% / 93.25%. These are per-level figures. Their unweighted mean (77.55% / 89.08%) is not a pooled coverage and is not shown as one. The network's 95% interval is the weakest (82.22%), so treat the "95%" band as roughly a 90% band until more history is available.
- **Horizons.** WAPE, MASE and bias cover every forecast at horizons 1–7 days over the whole test period. The 7-day example shows a single forecast made on 24 Dec 2025 for the next 7 days, so its errors are one illustration, not the basis of the metrics. Always say which MASE is shown (level-balanced 0.729 or network 0.697).
- Limitations: one synthetic year, short validation and test windows, horizons of 1–7 days only, and the roster for the coming week is assumed to be known. **No forecast beyond 31 Dec 2025 exists or is shown; this is not a 2026 forecast.**

**Page 7 filters:**
- `model = "roster_utilisation_4w"` wherever a single model is shown (forecast error by branch and department, the KPI cards and interval coverage).
- **Forecast Error by Branch / by Department:** per-series WAPE from `fc_metrics_by_series_test`, with `series_level = "branch"` (4 bars, one per branch) or `series_level = "department"` (8 bars, one per department), and the selected model. Each bar is that series' own WAPE over the test period, so the charts are labelled as WAPE per branch or per department.
- **Level-wide WAPE is a different figure.** Branch 6.93%, department 9.46% and clinic 18.79% come from `fc_model_comparison_test` (`wape_pct_branch`, `wape_pct_department`, `wape_pct_branch_department`). Each is one value for a whole level, so it is neither the average of the bars nor shown as one of them. Do not mix the two in one visual or label.
- **7-day example:** `fc_example_origin_20251224` with `series_id = "ALL"`: 7 points, target dates 25–31 Dec 2025 (horizons 1–7).
- **Interval coverage:** `fc_interval_coverage_test` with `horizon = 7` and the selected model. Coverage is the same for horizons 1–7 (section 5.3), so `horizon = 7` gives the per-level values above.
- **Zeros on 25 and 28 Dec.** In the 7-day example, actual and forecast are both 0 on 25 Dec (holiday) and 28 Dec (Sunday). These are known closures in the schedule (`forced_zero = True`), not forecast failures or a forecast of no demand. Across all series, `fc_example_origin_20251224` has 100 such rows: all 45 series on 25 and 28 Dec, and 10 clinic series with no Saturday session on 27 Dec. The network series is open on 27 Dec (actual 118).
- **Interval bands:** if the line chart's *Error bars* option is not available, add `lower_80`, `upper_80`, `lower_95` and `upper_95` as separate thin lines.

## 8. Validation checklist (in Power BI, per page)

Expected values for checking the report against the source data, for example after a rebuild. Before building, complete section 5.0: model editing available (or fallback recorded), 22 tables with the row counts in section 3, exactly the four relationships in section 5.2 (automatically detected ones deleted), and types as in section 5.1.

| Page | Check | Expected value (source) |
|---|---|---|
| 1 | KPI cards | Total Appointments 100,000 (K01) · Unique Patients 22,195 (K09) · Completion Rate 86.89% (K05) · No-Show Rate 7.72% (K06) · Billed LKR 406.02M (K20) · Collected LKR 381.39M (K21) · Collection Rate 93.93% (K23) · Average Satisfaction 4.38 (K28) |
| 1 | Satisfaction note | says respondents only; response rate 34.19% (K27) |
| 1 | Monthly bookings | Jan 8,480 … Dec 8,554; lowest Feb 7,469, highest Oct 8,910; monthly completed add up to 86,887 |
| 1 | Monthly cancellations | Jan 485 … Dec 452; add up to 5,391 (K04) |
| 1, 2 | Bookings by branch | Colombo 46,000 · Kandy 22,000 · Galle 18,000 · Negombo 14,000 |
| 2 | Branch completion rates | Colombo 86.81 · Kandy 86.95 · Galle 87.07 · Negombo 86.83% |
| 2 | Branch no-show rates | Colombo 7.73 · Kandy 7.64 · Galle 7.69 · Negombo 7.87% |
| 2 | No-show matrix (ratio measure) | branch subtotals 7.73 / 7.64 / 7.69 / 7.87%; grand total 7.72% (K06) |
| 2 | Completed matrix | grand total 86,887 (K02) |
| 2 | Booking slot utilisation by branch | 51.60 / 44.74 / 44.83 / 34.87% (branch_performance) |
| 2 | Slicers | none on this page |
| 3 | Department booking utilisation | Cardiology 54.12% highest, ENT 31.40% lowest |
| 3 | Clinical-time utilisation | Cardiology 47.03% highest, ENT 18.08% lowest; note on the 30-minute slot assumption present |
| 3 | Slicer interactions | a branch or department slicer changes the three doctor charts only; department charts unchanged (*Edit interactions* = None) |
| 4 | No-show cards | 7.72% (all bookings) and 8.16% (completed + no-shows), each labelled with its denominator |
| 4 | Reference line | 7.72% on the factor chart |
| 4 | Lead-time bands no-show rate | 6.29 / 6.17 / 7.22 / 16.98% |
| 4 | Lead-time band order | Same day, 1-7, 8-30, 31-90 days (sorted by `min_lead_days`) |
| 4 | Lead time by department | average 12.39 (Gastroenterology) to 12.84 days (General Medicine); 31–90-day share 10.39% to 11.15% |
| 4 | Weekday order and rate | Monday 8.63% first … Saturday 6.97% last (sorted by `Category Order`) |
| 4 | Factor slicer | single select; one factor is always shown |
| 4 | SMS reminder factor | Yes 7.35% / No 8.51%; labelled descriptive, not causal |
| 5 | Revenue Dimension slicer | *Single select* and *Require single selection* on; any one dimension adds up to LKR 406.02M |
| 5 | Payment method | Card LKR 168.99M is the largest |
| 5 | Payment status | Paid 100% and Pending 0% collection rate |
| 5 | Estimated no-show billing | K25 card LKR 36.04M; Cardiology 7.95M (22.06%) largest; department visual totals off; labelled an estimate |
| 6 | Month order | January → December 2025 on a `month_start` axis |
| 6 | Satisfaction / response rate range | 4.35–4.41 / 33.48%–35.13%; satisfaction labelled respondents only |
| 7 | KPI cards (selected model, test) | Network WAPE 3.32% (1–7-day horizons) · Level-Balanced MASE 0.729 · Network Forecast Bias +0.55%; each label names its metric |
| 7 | Model comparison | all values from `fc_model_comparison_test`; `naive_last_value` 31.0% and `moving_average_7d` 21.2% identified as baselines |
| 7 | Forecast Error by Branch (`fc_metrics_by_series_test`, `series_level = "branch"`, selected model) | 4 bars: Colombo 4.19%, Kandy 8.63%, Galle 9.02%, Negombo 10.64%; labelled per-branch WAPE |
| 7 | Forecast Error by Department (`fc_metrics_by_series_test`, `series_level = "department"`, selected model) | 8 bars: General Medicine 5.70% lowest … ENT 15.82% highest; labelled per-department WAPE |
| 7 | Level-wide WAPE (`fc_model_comparison_test`), if quoted | branch 6.93%, department 9.46%, clinic 18.79%; kept separate from the per-series charts |
| 7 | Interval coverage (selected model, horizon 7) | network 77.78% / 82.22%; branch 69.44% / 87.78%; department 83.61% / 93.06%; clinic 79.38% / 93.25%; no level average presented as a pooled coverage |
| 7 | 7-day example | 7 points, 25–31 Dec 2025, `series_id = "ALL"`; zeros on 25 and 28 Dec are closures |
| 7 | Page title and text | historical backtesting on the held-out test period, not a 2026 forecast; no date after 31 Dec 2025 |
| all | Synthetic-data disclaimer | present on every page |

## 9. Local validation results

`venv/bin/python src/powerbi/validate_workbook.py` (read-only; exit code 0 = pass):

| Result | |
|---|---|
| Tables checked | 22, plus cross-table checks |
| Data rows | 15,390 |
| Cells and values compared | 198,579 = 197,952 source cells (19 CSVs) + 46 sort values + 24 lookup cells + 189 manifest cells + 368 cross-table values |
| Mismatches | **0** |
| Checks | sheet order; one table per sheet with a matching name and range; no stray cells; header names and **column order**; row count and **row order** (a reordering is reported as such); every cell against the raw CSV text (exact numbers, integers, dates, booleans, text, blanks); consistent value kinds per column; display formats keep the source decimal places; lookup coverage of every branch, department and forecast series ID; manifest hashes and sizes; SYNTHETIC and backtest labels; headline figures as literals |

`tests/test_powerbi_workbook.py`: 31 tests. 17 of them plant a mistake in a copy of the workbook and require the validator to catch it with a clear reason:

| Planted mistake | Detected |
|---|---|
| a value changed by LKR 0.01 · a decimal rounded (123.5691 → 123.57) | yes · yes |
| a blank turned into 0 · a value turned into a blank | yes · yes |
| identifier `BR01` → `BR1` · label `08:00` converted to a time · a date shifted by one day · a boolean stored as text | yes · yes · yes · yes |
| a missing row · a renamed column · two columns swapped · two rows swapped | yes · yes · yes · yes |
| a stray cell outside the table · `source_row_order` altered · a missing sheet · a branch missing from the lookup table | yes · yes · yes · yes |
| a source CSV edited after the build | yes (hash and cell) |

Other tests: the round trip passes with 0 mismatches; every source cell is compared; inventory and types; the sort column; the lookup tables; manifest labels and hashes; the output-path guard (refuses `reports/`, `data/raw/`, the project root and `src/`); a rebuild is byte-identical; a failed build publishes nothing; a ragged CSV is refused; the project workbook equals a fresh build; `reports/` and `data/raw/` are unchanged by the tests.

## 10. Automation options considered

| Option | Outcome |
|---|---|
| Power BI / Fabric REST API (Fabric *Create Report* with a report definition) | Needs app registration and OAuth consent, a contributor role and an appropriate licence; not documented for *My workspace* on Fabric Free. Not used. |
| Power BI Authoring MCP server (Microsoft) | Edits semantic models only, never report pages or visuals. The local server does not support macOS; the hosted server is in preview and needs a tenant admin setting. Not used. |
| XMLA endpoint (Tabular Editor and similar tools) | Requires Premium, PPU or Fabric capacity. Not available. |
| Browser automation (Claude in Chrome / Playwright) | Not supported by Microsoft for report authoring and fragile on the report canvas. At most it can be used, with the user signed in themselves, to inspect and take screenshots. |
| **Chosen: hybrid** | Data, validation and specifications automated locally; the report was built by hand in the browser, with section 8 as its checklist. |

These outcomes reflect the options as assessed when Module 8 was planned. Microsoft's licensing and API support change over time, so check the current documentation before relying on them.

## 11. How to run

```bash
# from the project root, with the project venv
venv/bin/python src/powerbi/build_workbook.py      # writes powerbi/medinsight_powerbi_source.xlsx
venv/bin/python src/powerbi/validate_workbook.py   # cell-by-cell check; exit code 0 = pass
venv/bin/python -m unittest discover -s tests -p test_powerbi_workbook.py -v   # about 2 minutes
```

Rebuild the workbook whenever a source CSV changes. The validator and a test fail if the workbook is out of date. The build only reads `reports/`, refuses to write anywhere in the project except `powerbi/`, writes to a temporary file first, and publishes nothing if any step fails.

The Power BI semantic model is an import of the uploaded workbook; it does not update when the local file changes. After a rebuild, upload the workbook again and repeat sections 5.0 and 8.

## 12. Limitations

- **Synthetic data.** Patterns reflect the simulation's design. For example, every branch has the same share of each department's bookings (46 / 22 / 18 / 14%), so branch differences are mostly differences in size.
- **Pre-aggregated tables.** The model holds SQL results, not appointment-level rows. Slicers filter only the tables related to them, and some combinations (for example weekday × branch) do not exist in the outputs. This is by design: it keeps every figure identical to the tested SQL.
- **Fabric Free.** Content stays in *My workspace* and cannot be shared with other users (that needs Pro). Portfolio evidence is therefore screenshots and, if the service allows it on this licence, a PDF export.
- **Type re-detection.** Power BI may re-detect column types on upload. Section 5.1 must be checked before building visuals.
- **Browser model editing.** Measures, relationships and summarization settings need model editing in the service, which a tenant administrator can switch off. If it is not available, the section 5.6 fallback still shows every SQL value exactly, but without ratio subtotals or slicers. Model edits save automatically with no undo.
- **Sorting `category`.** Because `Yes`/`No` repeat across two factors, `category` cannot use *Sort by column*; visuals are sorted by the `Category Order` tooltip measure instead (section 3).
- **Forecast page.** It shows 2025 backtest accuracy on the held-out test period only; no future (2026) forecast exists in Module 5.
- **Caveats carried over from Module 7:** the 30-minute slot assumption (K18; departments' standard appointment durations are 15–30 minutes), the pending balance is not overdue receivables (K22), the no-show billing figure is an estimate (K25), satisfaction covers respondents only (34.19%), and comparisons are descriptive, not causal.
