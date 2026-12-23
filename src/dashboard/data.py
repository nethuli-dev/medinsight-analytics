"""Read-only access to the committed report outputs used by the executive dashboard.

Rules this module enforces:
- Every file is read from the repository's ``reports/`` folder, resolved from this file's location,
  so the dashboard works whatever folder it is launched from.
- Only registered sources are loaded, and each one is checked for its expected columns or keys.
- A missing file, a missing column or an unreadable file raises a clear error. Nothing is ever
  replaced by sample, simulated or default data.
- Module 6 (experimental operations optimisation) outputs are excluded by design.
- Nothing here writes to disk.

All appointment data in this project is SYNTHETIC (Module 1 simulation).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pandas as pd
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORTS_DIR = REPO_ROOT / "reports"
EXCLUDED_FOLDERS = ("optimization",)  # Module 6 is experimental and not part of the dashboard

SYNTHETIC_NOTE = ("All appointment data is SYNTHETIC: a Module 1 simulation of a hypothetical "
                  "hospital network. No figure describes a real hospital or real patients.")


class DataSourceError(Exception):
    """Base class for every problem with a dashboard data source."""


class MissingSourceError(DataSourceError):
    """The report file does not exist."""


class SchemaError(DataSourceError):
    """The report file exists but lacks expected columns or keys, or cannot be parsed."""


@dataclass(frozen=True)
class Source:
    """One committed report output the dashboard may read."""
    key: str
    path: str                  # relative to reports/, with forward slashes
    kind: str                  # "csv" or "json"
    required: tuple[str, ...]  # CSV: column names; JSON: top-level keys
    description: str


def _csv(key: str, path: str, columns: str, description: str) -> Source:
    return Source(key, path, "csv", tuple(columns.split(",")), description)


def _json(key: str, path: str, keys: str, description: str) -> Source:
    return Source(key, path, "json", tuple(keys.split(",")), description)


# Expected columns are the full headers of the committed files, so any schema change is caught.
SOURCES: dict[str, Source] = {s.key: s for s in (
    # Module 7: SQL business analytics
    _csv("overall_kpis", "sql/overall_kpis.csv", "kpi_id,kpi,value,unit,definition",
         "Headline KPIs K01-K28 in long format, with units and definitions"),
    _csv("branch_performance", "sql/branch_performance.csv",
         "branch_id,branch_name,bookings,share_of_bookings_pct,completed,no_shows,cancellations,"
         "completion_rate_pct,no_show_rate_pct,cancellation_rate_pct,no_show_rate_attended_basis_pct,"
         "avg_waiting_minutes,avg_consultation_minutes,available_slots,booking_utilisation_pct,"
         "attended_utilisation_pct,billed_lkr,collected_lkr,pending_billed_lkr,collection_rate_pct,"
         "survey_responses,survey_response_rate_pct,avg_satisfaction_respondents,rank_by_bookings,"
         "rank_by_no_show_rate",
         "One row per branch"),
    _csv("department_performance", "sql/department_performance.csv",
         "department_id,department_name,bookings,share_of_bookings_pct,operating_days,"
         "bookings_per_operating_day,completed,no_shows,cancellations,completion_rate_pct,"
         "no_show_rate_pct,cancellation_rate_pct,standard_duration_min,avg_consultation_minutes,"
         "consultation_vs_standard_minutes,available_slots,booking_utilisation_pct,billed_lkr,"
         "avg_bill_per_completed_visit_lkr,rank_by_bookings",
         "One row per department"),
    _csv("department_utilisation", "sql/department_utilisation.csv",
         "department_id,department_name,doctors_with_slots,available_slots,booked,completed,"
         "booking_utilisation_pct,attended_utilisation_pct,clinical_time_utilisation_pct",
         "Booking, attended and clinical-time utilisation per department"),
    _csv("doctor_utilisation", "sql/doctor_utilisation.csv",
         "doctor_id,doctor_name,branch_id,branch_name,department_id,department_name,years_experience,"
         "experience_band,working_days,available_slots,booked,completed,no_shows,cancellations,"
         "booking_utilisation_pct,attended_utilisation_pct,clinical_time_utilisation_pct,"
         "completed_per_working_day,no_show_rate_pct,rank_in_department_by_booking_utilisation,"
         "network_booking_utilisation_quartile",
         "One row per doctor"),
    _csv("branch_department_matrix", "sql/branch_department_matrix.csv",
         "branch_id,branch_name,department_id,department_name,bookings,completed,no_shows,"
         "cancellations,no_show_rate_pct,available_slots,booking_utilisation_pct,"
         "share_of_branch_bookings_pct,share_of_department_bookings_pct",
         "One row per branch x department"),
    _csv("no_show_by_factor", "sql/no_show_by_factor.csv",
         "factor,category,bookings,completed,no_shows,cancellations,no_show_rate_pct,"
         "cancellation_rate_pct,no_show_rate_attended_basis_pct,no_show_rate_vs_overall_pp,note",
         "11 complete breakdowns of the same bookings; descriptive, not causal"),
    _csv("lead_time_bands", "sql/lead_time_bands.csv",
         "lead_time_band,min_lead_days,max_lead_days,avg_lead_days,bookings,share_of_bookings_pct,"
         "completed,no_shows,cancellations,no_show_rate_pct,cancellation_rate_pct,"
         "no_show_rate_attended_basis_pct",
         "No-show and cancellation rates by booking lead-time band"),
    _csv("lead_time_by_department", "sql/lead_time_by_department.csv",
         "department_id,department_name,bookings,avg_lead_days,median_lead_days,p90_lead_days,"
         "same_day_share_pct,lead_31_90_days_share_pct",
         "Booking lead time per department"),
    _csv("revenue_breakdown", "sql/revenue_breakdown.csv",
         "dimension,category,completed_visits,billed_lkr,collected_lkr,pending_billed_lkr,"
         "collection_rate_pct,share_of_billed_pct,avg_bill_per_visit_lkr",
         "5 overlapping breakdowns of the same billed total; never add dimensions together"),
    _csv("estimated_noshow_billing_by_dept", "sql/estimated_noshow_billing_by_dept.csv",
         "department_id,department_name,no_shows,completed_visits,avg_bill_per_completed_visit_lkr,"
         "estimated_potential_billing_lkr,share_of_estimate_pct,note",
         "ESTIMATE of potential billing associated with no-shows; not confirmed lost revenue"),
    _csv("monthly_trends", "sql/monthly_trends.csv",
         "month_start,month_name,operating_days,bookings,bookings_per_operating_day,completed,no_shows,"
         "cancellations,completion_rate_pct,no_show_rate_pct,cancellation_rate_pct,available_slots,"
         "booking_utilisation_pct,billed_lkr,collected_lkr,pending_billed_lkr,collection_rate_pct,"
         "survey_responses,survey_response_rate_pct,avg_satisfaction_respondents,"
         "bookings_change_vs_previous_month,bookings_change_vs_previous_month_pct,bookings_year_to_date,"
         "billed_year_to_date_lkr,bookings_3_month_moving_avg",
         "Network-level monthly figures for 2025"),
    _csv("data_quality_checks", "sql/data_quality_checks.csv",
         "check_id,layer,check_name,violations,passed",
         "The 67 SQL data-quality checks"),
    _json("sql_run_summary", "sql/sql_run_summary.json", "data_note,row_counts,quality_checks",
          "SQL run summary: source hashes, row counts, quality-check totals"),
    # Module 5: demand forecasting (2025 backtest; validation and test kept separate)
    _csv("fc_model_comparison_test", "forecasting/model_comparison_test.csv",
         "model,level_balanced_mase,mean_mase_45_series,network_wape_pct,network_bias_pct,network_mae,"
         "wape_pct_total,wape_pct_branch,wape_pct_department,wape_pct_branch_department,"
         "network_weekly_wape_std,uses_roster",
         "Held-out TEST results for all 11 models"),
    _csv("fc_model_comparison_validation", "forecasting/model_comparison_validation.csv",
         "model,level_balanced_mase,mean_mase_45_series,network_wape_pct,network_bias_pct,network_mae,"
         "wape_pct_total,wape_pct_branch,wape_pct_department,wape_pct_branch_department,"
         "network_weekly_wape_std,uses_roster,family",
         "VALIDATION results used for model selection (not test results)"),
    _csv("fc_metrics_by_series_test", "forecasting/metrics_by_series_test.csv",
         "model,series_level,series_id,n,actual_total,mae,rmse,wape_pct,bias_pct,mase,series_name",
         "Test metrics per model and series"),
    _csv("fc_metrics_by_horizon_test", "forecasting/metrics_by_horizon_test.csv",
         "model,series_level,horizon,n,actual_total,mae,rmse,wape_pct,bias_pct,mean_mase",
         "Test metrics per model, level and horizon (1-7 days)"),
    _csv("fc_interval_coverage_test", "forecasting/interval_coverage_test.csv",
         "series_level,horizon,n,coverage_80_pct,mean_width_80,coverage_95_pct,mean_width_95,model",
         "Prediction-interval coverage per level and horizon (two models)"),
    _csv("fc_forecasts_selected_test", "forecasting/forecasts_selected_test.csv",
         "model,series_id,series_level,origin_date,target_date,horizon,actual,forecast,forced_zero,"
         "lower_80,upper_80,lower_95,upper_95",
         "Selected model's test forecasts, every origin, series and horizon"),
    _csv("fc_example_origin_20251224", "forecasting/forecast_example_origin_2025-12-24.csv",
         "model,series_id,series_level,origin_date,target_date,horizon,actual,forecast,forced_zero,"
         "lower_80,upper_80,lower_95,upper_95",
         "One 7-day backtest example (origin 24 Dec 2025)"),
    _json("fc_final_test_metrics", "forecasting/final_test_metrics.json",
          "data_note,selection,test_selected,test_fallback,test_seasonal_naive,"
          "test_interval_coverage_selected",
          "Frozen model selection and headline test metrics"),
    # Module 4: no-show prediction (evaluation outputs only; no patient-level scores)
    _csv("ns_model_comparison", "noshow/model_comparison.csv",
         "model,family,imbalance,n_features_in,train_rows_used,train_roc_auc,val_roc_auc,val_pr_auc,"
         "val_brier,val_log_loss,val_mean_predicted_pct,val_best_f1_threshold,val_flagged_pct_at_best_f1,"
         "val_precision_at_best_f1,val_recall_at_best_f1,val_f1_at_best_f1,train_minus_val_roc_auc",
         "Validation metrics for every candidate model and baseline"),
    _csv("ns_threshold_comparison_test", "noshow/threshold_comparison_test.csv",
         "rule,threshold,flagged_pct,precision,recall,f1,specificity,accuracy,tp,fp,fn,tn",
         "Test precision/recall trade-off at each threshold rule"),
    _csv("ns_subgroup_evaluation", "noshow/subgroup_evaluation.csv",
         "split,group_by,group,n,positives,prevalence_pct,roc_auc,pr_auc,brier,log_loss,"
         "mean_predicted_pct,flagged_pct,precision,recall,f1,specificity,accuracy,tp,fp,fn,tn,"
         "roc_auc_ci_low,roc_auc_ci_high,pr_auc_ci_low,pr_auc_ci_high,pr_auc_lift_over_prevalence",
         "Model performance by subgroup, with confidence intervals"),
    _csv("ns_feature_importance", "noshow/feature_importance_permutation.csv",
         "feature,pr_auc_drop_mean,pr_auc_drop_std,roc_auc_drop_mean,roc_auc_drop_std",
         "Permutation feature importance"),
    _csv("ns_calibration_validation", "noshow/calibration_validation.csv",
         "mean_predicted,observed_rate",
         "Calibration curve on the validation set"),
    _json("ns_final_test_metrics", "noshow/final_test_metrics.json",
          "selection,validation_metrics,test_metrics,test_baselines",
          "Selected model, threshold, test metrics and baselines"),
)}


# --------------------------------------------------------------------------------------- paths
def resolve_report_path(relative_path: str, reports_dir: Path | None = None) -> Path:
    """Turn a path relative to reports/ into an absolute path, refusing anything outside reports/.

    Excluded folders (Module 6 optimisation) are refused as well. Existence is checked when the
    file is read, so the error message can name the missing file.
    """
    root = Path(reports_dir or REPORTS_DIR).resolve()
    relative = PurePosixPath(str(relative_path).replace("\\", "/"))
    if relative.is_absolute() or not relative.parts:
        raise ValueError(f"report paths must be relative to reports/, got {relative_path!r}")
    resolved = (root / Path(*relative.parts)).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"{relative_path!r} points outside the reports folder")
    # Checked on the resolved path, so "sql/../optimization/..." cannot slip past the exclusion.
    inside = resolved.relative_to(root).parts
    if inside and inside[0] in EXCLUDED_FOLDERS:
        raise ValueError(f"{relative_path!r} is excluded: Module 6 optimisation outputs are experimental "
                         "and not part of the dashboard")
    return resolved


# --------------------------------------------------------------------------------------- readers
def read_csv(path: Path, required_columns: tuple[str, ...] = ()) -> pd.DataFrame:
    """Read a report CSV and check its columns. Only truly empty cells become missing values."""
    path = Path(path)
    if not path.is_file():
        raise MissingSourceError(f"Report file not found: {path}. Run the module that produces it "
                                 "(see README, How to Run); the dashboard never substitutes data.")
    try:
        frame = pd.read_csv(path, keep_default_na=False, na_values=[""])
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError) as error:
        raise SchemaError(f"Could not read {path}: {error}") from error
    missing = [c for c in required_columns if c not in frame.columns]
    if missing:
        raise SchemaError(f"{path.name} is missing expected columns {missing}. "
                          f"Found: {list(frame.columns)}")
    if frame.empty:
        raise SchemaError(f"{path.name} has a header but no data rows")
    return frame


def read_json(path: Path, required_keys: tuple[str, ...] = ()) -> dict:
    """Read a report JSON object and check its top-level keys."""
    path = Path(path)
    if not path.is_file():
        raise MissingSourceError(f"Report file not found: {path}. Run the module that produces it "
                                 "(see README, How to Run); the dashboard never substitutes data.")
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise SchemaError(f"Could not parse {path}: {error}") from error
    if not isinstance(content, dict):
        raise SchemaError(f"{path.name} must contain a JSON object, found {type(content).__name__}")
    missing = [k for k in required_keys if k not in content]
    if missing:
        raise SchemaError(f"{path.name} is missing expected keys {missing}. Found: {sorted(content)}")
    return content


@st.cache_data(show_spinner=False)
def _cached_read(path: str, kind: str, required: tuple[str, ...], modified_ns: int):
    """Cached read. ``modified_ns`` is part of the cache key, so an updated file is re-read."""
    reader = read_csv if kind == "csv" else read_json
    return reader(Path(path), required)


# --------------------------------------------------------------------------------------- public API
def source(key: str) -> Source:
    if key not in SOURCES:
        raise KeyError(f"unknown data source {key!r}; registered sources: {sorted(SOURCES)}")
    return SOURCES[key]


def load(key: str, reports_dir: Path | None = None, use_cache: bool = True):
    """Load a registered source: a DataFrame for CSV, a dict for JSON. Raises DataSourceError on problems."""
    spec = source(key)
    path = resolve_report_path(spec.path, reports_dir)
    if not path.is_file():
        raise MissingSourceError(f"Report file not found: {path} (source {key!r}). Run the module that "
                                 "produces it; the dashboard never substitutes data.")
    if use_cache:
        return _cached_read(str(path), spec.kind, spec.required, path.stat().st_mtime_ns)
    reader = read_csv if spec.kind == "csv" else read_json
    return reader(path, spec.required)


def check_sources(reports_dir: Path | None = None) -> list[dict]:
    """Check every registered source without caching. One dict per source: key, path, ok, message."""
    results = []
    for spec in SOURCES.values():
        try:
            load(spec.key, reports_dir, use_cache=False)
            results.append({"key": spec.key, "path": f"reports/{spec.path}", "ok": True, "message": "OK"})
        except (DataSourceError, ValueError) as error:
            results.append({"key": spec.key, "path": f"reports/{spec.path}", "ok": False,
                            "message": str(error)})
    return results


def require_numeric(frame: pd.DataFrame, columns, label: str) -> pd.DataFrame:
    """Refuse a report whose figure columns hold a blank or non-numeric cell, instead of showing a gap.

    Returns the frame unchanged. Raises SchemaError naming the file, column and first bad row.
    """
    for column in columns:
        if column not in frame.columns:
            raise SchemaError(f"{label} is missing expected column {column!r}")
        values = pd.to_numeric(frame[column], errors="coerce")
        bad = frame.index[values.isna()]
        if len(bad):
            raise SchemaError(f"{label} has {len(bad)} missing or non-numeric value(s) in column {column!r} "
                              f"(first at data row {int(bad[0]) + 1}); the dashboard never fills gaps")
    return frame


def get_kpi(overall_kpis: pd.DataFrame, kpi_id: str) -> dict:
    """Return one KPI's value, unit, name and definition exactly as stored (no recalculation)."""
    rows = overall_kpis[overall_kpis["kpi_id"] == kpi_id]
    if len(rows) != 1:
        raise KeyError(f"KPI {kpi_id!r} found {len(rows)} times in overall_kpis (expected exactly once)")
    row = rows.iloc[0]
    return {"kpi_id": kpi_id, "name": row["kpi"], "value": float(row["value"]), "unit": row["unit"],
            "definition": row["definition"]}


# Sources the app shell reads on every page, as SOURCES keys: the sidebar's data-status card (app.data_status).
SHELL_SOURCE_KEYS = ("data_quality_checks",)


def quality_status(checks: pd.DataFrame) -> dict:
    """Summarise the Module 7 data-quality checks exactly as recorded: total, passed, failed, violations.

    Every pass flag must be True or False and agree with its violation count (a check passes only with 0
    violations); otherwise SchemaError is raised, so a status is never shown for results that contradict
    themselves.
    """
    for column in ("check_id", "passed", "violations"):
        if column not in checks.columns:
            raise SchemaError(f"data_quality_checks is missing expected column {column!r}")
    if checks.empty:
        raise SchemaError("data_quality_checks holds no checks")
    flags = {True: True, False: False, "True": True, "False": False}
    if any(not isinstance(v, (bool, str)) or v not in flags for v in checks["passed"]):
        raise SchemaError("data_quality_checks has a pass flag that is not True or False")
    passed = [flags[v] for v in checks["passed"]]
    violations = pd.to_numeric(checks["violations"], errors="coerce")
    if violations.isna().any() or (violations < 0).any() or (violations % 1 != 0).any():
        raise SchemaError("data_quality_checks has a violation count that is not a whole number of at least 0")
    if any(flag != (count == 0) for flag, count in zip(passed, violations)):
        raise SchemaError("data_quality_checks has a pass flag that disagrees with its violation count")
    return {"total": len(passed), "passed": sum(passed), "failed": len(passed) - sum(passed),
            "violations": int(violations.sum())}
