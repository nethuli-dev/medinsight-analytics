"""Data Quality & Methodology page: where the data comes from, how it was checked and how the analysis was done.

Sources read by the page (all registered in dashboard.data, under reports/):
    reports/sql/data_quality_checks.csv           the 67 Module 7 data-quality checks and their violation counts
    reports/sql/sql_run_summary.json              source-file SHA-256 values, table row counts, check totals
    reports/sql/overall_kpis.csv                  K27 survey response rate (limitations)
    reports/noshow/final_test_metrics.json        test ROC-AUC of the model and the lead-time baseline (limitations)
    reports/forecasting/final_test_metrics.json   test WAPE by level, selected vs fallback MASE (limitations)

Provenance facts that no report holds (seed, period, licence, how the Brazil dataset is used) are quoted from
committed files outside reports/ and from the project documentation; PROVENANCE_DOCS names them, and the tests
check every quoted fact against those files. The page never re-hashes the raw files and never reads data/.

Before anything is shown, the check list and the run summary are checked against each other: totals, pass flags,
violation counts and the row counts that the model checks vouch for. A missing or inconsistent source stops the
page with an error, so it never shows success it cannot support. A check that failed consistently is shown as
failed, not hidden. Module 6 (experimental optimisation) results are not shown. All appointment data is SYNTHETIC.
"""

from __future__ import annotations

import re

import pandas as pd
import streamlit as st

from dashboard import charts, data, formatting as fmt, ui

SOURCE_KEYS = ("data_quality_checks", "sql_run_summary", "overall_kpis", "ns_final_test_metrics",
               "fc_final_test_metrics")
SOURCES = tuple(f"reports/{data.SOURCES[key].path}" for key in SOURCE_KEYS)
PROVENANCE_DOCS = ("data/raw/synthetic/dataset_metadata.json", "data/raw/synthetic/SHA256SUMS",
                   "data/raw/real/SOURCE.md", "docs/MODULE7_SQL_ANALYTICS.md", "docs/MODULE3_VALIDATION_REPORT.md",
                   "README.md")

# Check groups, quoted from docs/MODULE7_SQL_ANALYTICS.md section 4 (the check file holds no group column).
GROUPS = (
    ("Uniqueness", "S01–S11", range(1, 12), "S", "Primary keys are unique and not null; at most one payment and one "
                                                "survey per booking"),
    ("Referential integrity", "S12–S21", range(12, 22), "S", "Every foreign key points to an existing record"),
    ("Cross-table consistency", "S22–S25", range(22, 26), "S", "Branch and department agree between appointments, "
                                                              "doctors, schedules, payments and surveys"),
    ("Status rules", "S26–S30", range(26, 31), "S", "Valid statuses; visit timings, payments and surveys exist for "
                                                   "completed bookings only"),
    ("Dates and times", "S31–S39", range(31, 40), "S", "Booking not after appointment; lead time correct and within "
                                                      "0–90 days; calendar fields correct; dates in 2025"),
    ("Payments", "S40–S43", range(40, 44), "S", "Valid payment status; amounts not negative; Paid collected in full, "
                                               "Pending nothing collected; amounts within the tariff"),
    ("Satisfaction and value domains", "S44, S50–S52", (44, 50, 51, 52), "S", "Scores 1–5; valid ages and age bands; "
                                                                          "documented category values"),
    ("Capacity and schedule", "S45–S47, S49", (45, 46, 47, 49), "S", "Every booking matches one of its doctor's "
                                                                    "slots; no slot double-booked; slot grid"),
    ("Provenance", "S48", (48,), "S", "Every record table is labelled SYNTHETIC_SIMULATION"),
    ("Model checks", "M01–M15", range(1, 16), "M", "Row counts equal the sources; operating days; one slot per "
                                                  "booking; payment totals; pending = billed − collected"),
)
LAYERS = {"S": "source", "M": "model"}
LAYER_NAMES = {"S": "Source files", "M": "Built tables"}
# Source-file and built-table checks keep one colour each across the cards and the legend above the group table.
LAYER_COLOURS = {"source": charts.CATEGORICAL[0], "model": charts.CATEGORICAL[2]}
SOURCE_FILES = 10

# Model checks that vouch for row counts in the run summary: check id -> (built table, source table) pairs.
COUNT_CHECKS = {
    "M04": (("dim_branch", "stg_branches"), ("dim_department", "stg_departments"), ("dim_doctor", "stg_doctors"),
            ("dim_patient", "stg_patients")),
    "M05": (("fact_appointment", "stg_appointments"),),
    "M06": (("fact_payment", "stg_payments"),),
    "M07": (("fact_satisfaction", "stg_satisfaction"),),
    "M08": (("fact_schedule_slot", "stg_doctor_schedules"),),
}
TABLES = (("Appointments (bookings)", "stg_appointments"), ("Patient records", "stg_patients"), ("Doctors", "stg_doctors"),
          ("Branches", "stg_branches"), ("Departments", "stg_departments"),
          ("Doctor schedule slots", "stg_doctor_schedules"), ("Payments", "stg_payments"),
          ("Survey responses", "stg_satisfaction"), ("Capacity audit rows", "stg_capacity_audit"),
          ("Calendar days", "dim_date"))

# Quoted from data/raw/synthetic/dataset_metadata.json, README.md (Dataset Overview) and data/raw/real/SOURCE.md.
SYNTHETIC_FACTS = (
    ("Type", "Synthetic simulation", "Generated by notebook 01_data_generation.ipynb; no record describes a real "
                                     "patient, doctor or payment."),
    ("Period", "1 Jan – 31 Dec 2025", "One simulated year."),
    ("Random seed", "42", "Generation is seeded, so the files can be recreated exactly."),
    ("Context", "Sri Lanka-inspired", "Demonstration assumptions with amounts in LKR; not real hospital data and not "
                                      "representative of Sri Lankan hospitals."),
    ("Provenance label", "SYNTHETIC_SIMULATION", "Carried by every record table (capacity_audit.csv is a small "
                                                 "summary without the column)."),
)
BRAZIL_FACTS = (
    ("Dataset", "Medical Appointment No Shows", "Kaggle; creator Joni Hoppen, with credit to Aquarela Analytics."),
    ("Size", "110,527 appointments", "Brazil, 2016; 14 columns; kept unchanged in data/raw/real/."),
    ("Licence", "CC BY-NC-SA 4.0", "Attribution, non-commercial use, adaptations under the same licence."),
    ("Use", "Prepared, not analysed", "It is never combined with the synthetic data and no figure in this dashboard "
                                      "comes from it."),
)
CHECKSUM_RULE = ("The Module 7 runner hashes every committed synthetic file, compares it with "
                 "data/raw/synthetic/SHA256SUMS and stops on any difference, then re-hashes the files at the end "
                 "of the run to confirm they did not change. The values below are the ones it recorded. This page "
                 "does not re-hash the files; to check the files on disk, run "
                 "shasum -a 256 -c SHA256SUMS inside data/raw/synthetic/.")
OTHER_CHECKS = (
    ("Module 1 validator", "72 checks", "Run by the test suite on the committed synthetic files "
                                        "(README.md, Testing). Not re-checked by this page."),
    ("Module 3 pipeline", "54 checks", "Cleaning and feature-engineering checks reported in "
                                       "docs/MODULE3_VALIDATION_REPORT.md. Their output files are generated locally "
                                       "and not committed, so this page cannot check them."),
)
# Workflow quoted from README.md (Analytical Workflow).
WORKFLOW = (
    ("1 · Synthetic data generation", "Simulated appointment and hospital operations data, plus a prepared copy of "
                                      "the public dataset (notebook 01)."),
    ("2 · Exploratory data analysis", "Trends, no-shows, waiting times, utilisation, revenue and satisfaction; "
                                      "outliers flagged (notebook 02)."),
    ("3 · Cleaning and feature engineering", "Data-quality checks, missing values, features and model-ready "
                                             "datasets (notebook 03)."),
    ("4 · No-show prediction", "Models scored on held-out test bookings (notebook 04; Section 6)."),
    ("5 · Demand forecasting", "Daily demand 1–7 days ahead, backtested on 2025 (notebook 05; Section 7)."),
    ("6 · Operations optimisation", "Experimental extension outside the main workflow. Its results are not "
                                    "validated and are not shown in this dashboard."),
    ("7 · SQL business analytics", "DuckDB star schema, the 67 data-quality checks and the KPI tables behind "
                                   "Sections 1–5 (src/sql_analytics.py)."),
    ("8 · Dashboards", "The Power BI report and this Streamlit dashboard, both built from the same committed "
                       "outputs."),
)
# Tools named in requirements.txt (versions pinned in requirements-lock.txt) and docs/MODULE8_POWER_BI.md.
TOOLS = (
    ("Python with pandas and NumPy", "Data generation, cleaning and calculation"),
    ("Jupyter notebooks", "Step-by-step analysis (modules 1–6)"),
    ("Matplotlib and Seaborn", "Charts in the notebooks and reports"),
    ("SciPy and scikit-learn", "Statistics, machine-learning models and Holt-Winters fitting"),
    ("DuckDB (SQL)", "Star schema, data-quality checks and KPI queries (Module 7)"),
    ("openpyxl and Power BI Service", "Source workbook and the Power BI report (Module 8)"),
    ("Streamlit and Plotly", "This dashboard"),
)
RESULT_TYPES = [
    "**Descriptive analysis (Sections 1–5).** Counts, rates and amounts that summarise the simulated year, from the "
    "SQL outputs. They describe what happened in the simulation; they do not explain why.",
    "**Model evaluation (Section 6).** How well a no-show model ranks held-out test bookings it was not trained on. "
    "It measures a model, not the data, and no model is deployed.",
    "**Historical backtesting (Section 7).** How close demand forecasts came for dates in late 2025 that had "
    "already happened in the data. It is not a live forecast.",
    "**Automated software tests are a different thing again.** They check that the project's code computes and "
    "exports values correctly and that committed files are unchanged. Passing tests and passing data-quality checks "
    "show the outputs are internally consistent; neither shows that the simulated data is realistic.",
]


# ------------------------------------------------------------------------------------ checks
def _int(value, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value) or value < 0:
        raise data.SchemaError(f"sql_run_summary.json: {label} must be a whole number of at least 0, got {value!r}")
    return int(value)


def _flag(value, row: int) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip()
    if text in ("True", "False"):
        return text == "True"
    raise data.SchemaError(f"data_quality_checks.csv: 'passed' must be True or False (data row {row}, got {value!r})")


def check_checks(frame: pd.DataFrame) -> pd.DataFrame:
    label = "data_quality_checks.csv"
    frame = data.require_numeric(frame, ("violations",), label).copy()
    frame["violations"] = pd.to_numeric(frame["violations"])
    if ((frame["violations"] < 0) | (frame["violations"] != frame["violations"].round())).any():
        raise data.SchemaError(f"{label}: violation counts must be whole numbers of at least 0")
    frame["violations"] = frame["violations"].astype(int)
    frame["passed"] = [_flag(v, i + 1) for i, v in enumerate(frame["passed"])]
    ids = frame["check_id"].astype(str)
    if ids.duplicated().any():
        raise data.SchemaError(f"{label}: check {ids[ids.duplicated()].iloc[0]} appears more than once")
    for i, (check_id, layer) in enumerate(zip(ids, frame["layer"]), start=1):
        if not re.fullmatch(r"[SM]\d{2}", check_id) or LAYERS[check_id[0]] != layer:
            raise data.SchemaError(f"{label}: data row {i} has check id {check_id!r} with layer {layer!r}")
    disagree = frame[frame["passed"] != (frame["violations"] == 0)]
    if not disagree.empty:
        raise data.SchemaError(f"{label}: check {disagree.iloc[0]['check_id']} is marked passed="
                               f"{disagree.iloc[0]['passed']} with {disagree.iloc[0]['violations']} violation(s)")
    expected = {f"{prefix}{n:02d}" for _, _, numbers, prefix, _ in GROUPS for n in numbers}
    if set(ids) != expected:
        missing, extra = sorted(expected - set(ids)), sorted(set(ids) - expected)
        raise data.SchemaError(f"{label}: the checks do not match the documented list (missing {missing}, "
                               f"unexpected {extra})")
    return frame


def check_summary(summary: dict, checks: pd.DataFrame) -> dict:
    label = "sql_run_summary.json"
    totals = summary["quality_checks"]
    if not isinstance(totals, dict):
        raise data.SchemaError(f"{label}: quality_checks must be an object")
    counts = {key: _int(totals.get(key), f"quality_checks.{key}") for key in ("total", "passed", "failed")}
    if counts["total"] != len(checks) or counts["passed"] != int(checks["passed"].sum()) \
            or counts["failed"] != counts["total"] - counts["passed"]:
        raise data.SchemaError(f"{label}: quality_checks {counts} do not match the {len(checks)} checks in "
                               f"data_quality_checks.csv ({int(checks['passed'].sum())} passed)")
    hashes = summary.get("source_file_sha256")
    if not isinstance(hashes, dict) or len(hashes) != SOURCE_FILES or not all(
            isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in hashes.values()):
        raise data.SchemaError(f"{label}: source_file_sha256 must hold {SOURCE_FILES} SHA-256 values")
    rows = summary["row_counts"]
    if not isinstance(rows, dict):
        raise data.SchemaError(f"{label}: row_counts must be an object")
    needed = {table for _, table in TABLES} | {t for pairs in COUNT_CHECKS.values() for pair in pairs for t in pair}
    counts_by_table = {table: _int(rows.get(table), f"row_counts.{table}") for table in sorted(needed)}
    passed = dict(zip(checks["check_id"], checks["passed"]))
    for check_id, pairs in COUNT_CHECKS.items():
        for built, source in pairs:
            if passed[check_id] and counts_by_table[built] != counts_by_table[source]:
                raise data.SchemaError(f"{label}: {built} has {counts_by_table[built]} rows and {source} "
                                       f"{counts_by_table[source]}, but check {check_id} is marked passed")
    return {"totals": counts, "hashes": dict(sorted(hashes.items())), "rows": counts_by_table}


def check_limits(kpis: pd.DataFrame, noshow: dict, forecast: dict) -> dict:
    k27 = data.get_kpi(kpis, "K27")
    try:
        values = {
            "response_rate": float(k27["value"]),
            "roc_model": float(noshow["test_metrics"]["roc_auc"]),
            "roc_baseline": float(noshow["test_baselines"]["baseline_lead_time_only"]["roc_auc"]),
            "wape_network": float(forecast["test_selected"]["wape_pct_total"]),
            "wape_clinic": float(forecast["test_selected"]["wape_pct_branch_department"]),
            "mase_selected": float(forecast["test_selected"]["level_balanced_mase"]),
            "mase_fallback": float(forecast["test_fallback"]["level_balanced_mase"]),
        }
    except (KeyError, TypeError, ValueError) as error:
        raise data.SchemaError(f"a limitation figure is missing or not a number: {error!r}") from error
    if any(v != v or v < 0 for v in values.values()) or not 0 <= values["response_rate"] <= 100 \
            or not all(0 <= values[k] <= 1 for k in ("roc_model", "roc_baseline")):
        raise data.SchemaError("a limitation figure is outside its valid range")
    return values


def load_all() -> dict:
    checks = check_checks(data.load("data_quality_checks"))
    kpis = data.load("overall_kpis")
    booked = data.get_kpi(kpis, "K09")["value"]
    summary = check_summary(data.load("sql_run_summary"), checks)
    if not 0 < booked <= summary["rows"]["stg_patients"]:
        raise data.SchemaError(f"K09 ({booked}) must be between 1 and the {summary['rows']['stg_patients']} "
                               "patient records")
    return {"checks": checks, "summary": summary, "patients_booked": booked,
            "limits": check_limits(kpis, data.load("ns_final_test_metrics"), data.load("fc_final_test_metrics"))}


# ------------------------------------------------------------------------------------ prepared views
def group_rows(checks: pd.DataFrame) -> pd.DataFrame:
    by_id = checks.set_index("check_id")
    rows = []
    for name, ids_label, numbers, prefix, what in GROUPS:
        part = by_id.loc[[f"{prefix}{n:02d}" for n in numbers]]
        # Name, result and description first, so a phone screen shows them without scrolling sideways.
        rows.append({"Group": name, "Passed": f"{int(part['passed'].sum())} of {len(part)}", "What is checked": what,
                     "Violations": int(part["violations"].sum()), "Checks": ids_label,
                     "Layer": LAYER_NAMES[prefix]})
    return pd.DataFrame(rows)


def check_table(checks: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"Check": checks["check_id"], "Result": ["Passed" if p else "Failed" for p in checks["passed"]],
                         "What is checked": checks["check_name"], "Violations": checks["violations"],
                         "Layer": checks["layer"].str.capitalize()})


def layer_legend(checks: pd.DataFrame) -> str:
    """One chip per layer: its colour, name, check-id range and pass count, all from the loaded checks."""
    chips = []
    for prefix, layer in LAYERS.items():
        part = checks[checks["layer"] == layer]
        ids = sorted(part["check_id"])
        chips.append(f'<span class="mi-chip"><span class="mi-dot" style="background:{LAYER_COLOURS[layer]}"></span>'
                     f'{LAYER_NAMES[prefix]} · {ids[0]}–{ids[-1]} · {int(part["passed"].sum())} of {len(part)} passed'
                     "</span>")
    return f'<div style="display:flex;flex-wrap:wrap;gap:0.5rem;margin:0 0 0.75rem">{"".join(chips)}</div>'


def checksum_lines(hashes: dict) -> str:
    """The recorded values in the SHA256SUMS layout (hash, two spaces, file name)."""
    return "\n".join(f"{value}  {name}" for name, value in hashes.items())


def status_points(frames: dict) -> list[str]:
    checks, totals = frames["checks"], frames["summary"]["totals"]
    source = checks[checks["layer"] == "source"]
    model = checks[checks["layer"] == "model"]
    if totals["failed"] == 0:
        first = (f"**All {totals['total']} SQL checks found no violations in the committed run** "
                 f"({len(source)} on the source files before any table was built, {len(model)} on the built "
                 "tables).")
    else:
        failed = ", ".join(checks.loc[~checks["passed"], "check_id"])
        first = (f"**{totals['failed']} of {totals['total']} SQL checks failed** ({failed}). The results that depend "
                 "on them should not be relied on until the failure is explained.")
    return [
        first,
        "**What the checks confirm:** unique keys, valid references between tables, consistent branches and "
        "departments, valid statuses, dates, amounts and value ranges, and row counts that match from source to "
        "built tables.",
        "**What they cannot confirm:** that the simulated behaviour is realistic, that every possible issue has been "
        "found, or anything about a real hospital. They test the rules that were written, and only those.",
    ]


def limitation_points(limits: dict) -> list[str]:
    return [
        "**Synthetic data, one simulated year.** Every figure describes the Module 1 simulation of 2025, not a real "
        "hospital. There is no second year, so no year-on-year comparison or annual seasonality.",
        f"**Modest no-show prediction.** On held-out test bookings the model's ROC-AUC was "
        f"{limits['roc_model']:.3f} against {limits['roc_baseline']:.3f} for a rule using booking lead time alone.",
        f"**Forecast accuracy depends on the level.** Test WAPE was {fmt.format_pct(limits['wape_network'], 2)} for "
        f"the network but {fmt.format_pct(limits['wape_clinic'], 2)} across clinics, and the selected forecasting "
        f"model did worse on test than its simpler fallback (level-balanced MASE {limits['mase_selected']:.3f} "
        f"against {limits['mase_fallback']:.3f}).",
        f"**Survey coverage.** Satisfaction comes from {fmt.format_pct(limits['response_rate'], 2)} of completed "
        "visits, so it reflects respondents only.",
        "**Assumptions in operational metrics.** Clinical-time utilisation assumes 30-minute slots; the no-show "
        "billing figure is an estimate, not confirmed lost revenue; the pending balance is not overdue receivables; "
        "billing is reported by visit date because there are no payment dates.",
        "**Descriptive comparisons.** Differences between groups (SMS, age, branch and others) are not causal.",
        "**No live service.** No prediction model is deployed and no live or future forecast exists.",
        "**Not included:** the experimental Module 6 operations-optimisation results, and any analysis of the "
        "Brazil 2016 dataset.",
    ]


# ------------------------------------------------------------------------------------ page
def render() -> None:
    ui.page_header("Section 8 · Data Quality & Methodology", "Where the data comes from and how it was checked",
                   "The provenance of the synthetic dataset, the SQL data-quality checks and source checksums, "
                   "the analytical workflow and the project's documented limitations.",
                   meta="Committed Module 7 SQL run", balance=True)
    ui.synthetic_notice()
    try:
        frames = load_all()
    except (data.DataSourceError, KeyError) as error:
        ui.source_error(error)
        return
    checks, summary, limits = frames["checks"], frames["summary"], frames["limits"]
    totals, rows = summary["totals"], summary["rows"]
    source = checks[checks["layer"] == "source"]
    model = checks[checks["layer"] == "model"]

    ui.kpi_cards([
        ui.kpi_card("SQL checks passed", f"{totals['passed']} of {totals['total']}",
                    sub=f"{totals['failed']} failed · committed Module 7 run", icon_name="shield"),
        ui.kpi_card("Source-file checks", f"{int(source['passed'].sum())} of {len(source)}",
                    sub="Run on the raw files before any table is built", accent=LAYER_COLOURS["source"],
                    icon_name="file"),
        ui.kpi_card("Built-table checks", f"{int(model['passed'].sum())} of {len(model)}",
                    sub="Run on the star schema", accent=LAYER_COLOURS["model"], icon_name="database"),
        ui.kpi_card("Source files hash-checked", fmt.format_number(len(summary["hashes"])),
                    sub="SHA-256 compared with SHA256SUMS by the runner", icon_name="check"),
        ui.kpi_card("Appointments", fmt.format_number(rows["stg_appointments"]), sub="One simulated year (2025)",
                    icon_name="calendar"),
    ], hero=True)
    if totals["failed"]:
        st.error(f"{totals['failed']} of {totals['total']} data-quality checks failed in the committed run. "
                 "See the failed checks below.")
    ui.takeaways("Data-quality status", status_points(frames), icon_name="shield")

    ui.heading("Data-quality checks")
    with ui.panel("dq_groups_panel"):
        ui.html(layer_legend(checks))
        ui.caption("Each check counts the records that break one rule; a check passes only with 0 violations. Groups "
                   "are quoted from docs/MODULE7_SQL_ANALYTICS.md.")
        # Static tables wrap long descriptions on narrow screens, where a scrolling grid would cut them off.
        st.table(group_rows(checks), hide_index=True, border="horizontal")
    with st.expander(f"Every check, one per row ({totals['total']})", expanded=bool(totals["failed"])):
        view = st.radio("Show", ("All checks", "Failed checks only"), horizontal=True, key="dq_view")
        shown = checks if view == "All checks" else checks[~checks["passed"]]
        if shown.empty:
            ui.caption("No check failed in the committed run.")
        else:
            st.table(check_table(shown), hide_index=True, border="horizontal")
    left, right = st.columns([3, 2], gap="medium")
    with left:
        with ui.panel("dq_checksum_panel"):
            ui.html('<div class="mi-kpi-label" style="margin-bottom:0.4rem">Raw-data checksums</div>')
            ui.caption(CHECKSUM_RULE)
            st.code(checksum_lines(summary["hashes"]), language=None, wrap_lines=True)
    with right:
        ui.kpi_cards([ui.kpi_list_card("Other documented checks (not re-checked here)", list(OTHER_CHECKS))],
                     stretch=True)

    ui.heading("Data provenance")
    ui.kpi_cards([
        ui.kpi_list_card("Synthetic hospital dataset (used for every section)", list(SYNTHETIC_FACTS)),
        ui.kpi_list_card("Brazil 2016 Kaggle dataset (separate; not analysed)", list(BRAZIL_FACTS)),
    ], stretch=True)
    ui.spacer()
    with ui.panel("dq_rows_panel"):
        ui.caption("Quoted from data/raw/synthetic/dataset_metadata.json, README.md and data/raw/real/SOURCE.md. "
                   "The table below gives the row counts the SQL run loaded. Patient records include every registered "
                   f"patient; K09 on the Executive Summary counts the {fmt.format_number(frames['patients_booked'])} "
                   "who had at least one booking in 2025.")
        st.dataframe(pd.DataFrame({"Table": [name for name, _ in TABLES],
                                   "Rows": [fmt.format_number(rows[table]) for _, table in TABLES]}),
                     hide_index=True, width="stretch")

    ui.heading("Analytical methodology")
    ui.kpi_cards([
        ui.kpi_list_card("Project workflow (README.md)", [(stage, "", text) for stage, text in WORKFLOW]),
        ui.kpi_list_card("Tools used (requirements.txt)", [(tool, "", use) for tool, use in TOOLS]),
    ], stretch=True)
    ui.spacer()
    ui.takeaways("Four kinds of evidence, not to be confused", RESULT_TYPES)

    ui.heading("Limitations")
    ui.takeaways("Documented limitations", limitation_points(limits))

    ui.footer(f"{data.SYNTHETIC_NOTE} Sources: {', '.join(SOURCES)}. Provenance quoted from "
              f"{', '.join(PROVENANCE_DOCS)}.")

if __name__ == "__main__":
    render()
