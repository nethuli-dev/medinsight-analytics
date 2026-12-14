"""MedInsight Analytics - Module 3: data cleaning & feature engineering pipeline.

Reads the Module 1 synthetic tables from data/raw/synthetic/ (read-only) and writes:

    data/processed/module3/
        cleaned_appointments.csv          appointment-level cleaned data + engineered features
        noshow_modeling_dataset.csv       binary no-show dataset (No Show=1, Completed=0) + split column
        noshow_train.csv / noshow_validation.csv / noshow_test.csv
        demand_forecasting_dataset.csv    daily scheduled demand (total / branch / department /
                                          branch x department) + calendar + lag features + split
        data_quality_summary.csv          column profiling of the raw tables
        data_dictionary.csv               every column of every output dataset
        validation_results.json           every automated check with pass/fail
    docs/
        MODULE3_DATA_DICTIONARY.md        generated from data_dictionary.csv
        MODULE3_VALIDATION_REPORT.md      generated from validation_results.json

Prediction time for the no-show task
------------------------------------
Predictions are made AT BOOKING TIME (on `booked_date`). Everything used as a predictor
must be known on that date. Patient history uses only appointments whose appointment
date is strictly before the current booking date, so their outcomes are already known.
`sms_reminder_sent` has no timestamp and is therefore excluded (see docs).

Run from the project root:
    venv/bin/python src/module3_pipeline.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw" / "synthetic"
OUTPUT_DIR = PROJECT_ROOT / "data" / "processed" / "module3"
DOCS_DIR = PROJECT_ROOT / "docs"

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate_synthetic_data  # noqa: E402  (reused relational-integrity checks)

RANDOM_SEED = 42
SPLIT_FRACTIONS = (0.70, 0.15, 0.15)
STATUSES = ["Completed", "No Show", "Cancelled"]
WEEKDAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
AGE_GROUP_ORDER = ["0-17", "18-34", "35-49", "50-64", "65+"]

# Columns that only exist after the patient attends, plus outcome columns.
POST_APPOINTMENT_COLUMNS = [
    "arrival_time", "arrival_deviation_minutes", "consultation_start_time", "consultation_end_time",
    "waiting_time_minutes", "consultation_duration_minutes",
]
OUTCOME_COLUMNS = ["status", "is_completed", "is_no_show", "is_cancelled"]
# Columns that must never be no-show predictors.
LEAKAGE_COLUMNS = (
    POST_APPOINTMENT_COLUMNS + OUTCOME_COLUMNS
    + ["payment_id", "payment_method", "payment_status", "billed_amount_lkr", "amount_collected_lkr",
       "satisfaction_id", "satisfaction_score", "feedback_channel",
       "sms_reminder_sent",          # no timestamp: cannot prove it is known at booking time
       "patient_booking_count",      # EDA field computed over the whole year (uses the future)
       "booking_frequency"]          # EDA field derived from patient_booking_count
)

# ----------------------------------------------------------------------------- no-show features
NOSHOW_KEY_COLUMNS = ["appointment_id", "patient_id", "appointment_date", "booked_date"]
NOSHOW_NUMERIC_FEATURES = [
    "lead_time_days", "appointment_hour", "age", "doctor_years_experience", "days_since_registration",
    "prev_appointment_count", "prev_completed_count", "prev_no_show_count", "prev_cancellation_count",
    "prev_no_show_rate", "prev_cancellation_rate", "days_since_last_appointment",
]
NOSHOW_CATEGORICAL_FEATURES = [
    "appointment_weekday", "age_group", "gender", "insurance_type", "branch_id", "department_id",
    "visit_reason", "doctor_id",
]
NOSHOW_BINARY_FEATURES = ["is_first_time_patient", "is_same_day_booking", "is_saturday", "booked_at_home_branch"]
NOSHOW_RECOMMENDED_FEATURES = NOSHOW_NUMERIC_FEATURES + NOSHOW_CATEGORICAL_FEATURES + NOSHOW_BINARY_FEATURES
# Known at booking time but NOT recommended under a chronological split (see docs).
NOSHOW_CAUTION_FEATURES = ["appointment_month", "observable_history_days"]
NOSHOW_TARGET = "no_show"

# ----------------------------------------------------------------------------- column documentation
COLUMN_DOCS: dict[str, str] = {
    "appointment_id": "Unique appointment identifier (primary key).",
    "patient_id": "Patient identifier (FK to patients). Grouping key, not a predictor.",
    "doctor_id": "Doctor identifier (FK to doctors). Known when the slot is booked.",
    "branch_id": "Branch identifier (FK to branches).",
    "department_id": "Department identifier (FK to departments).",
    "branch_name": "Branch name from branches.csv.",
    "department_name": "Department name from departments.csv.",
    "doctor_name": "Synthetic placeholder doctor name from doctors.csv.",
    "appointment_date": "Date of the scheduled appointment.",
    "booked_date": "Date the appointment was booked (the no-show prediction time).",
    "lead_time_days": "Days between booking and appointment (appointment_date - booked_date).",
    "scheduled_time": "Scheduled start time (HH:MM, 30-minute slots).",
    "scheduled_minute_of_day": "Scheduled start time as minutes after midnight.",
    "appointment_hour": "Hour of the scheduled start time (8-16).",
    "appointment_day_of_week": "Day of week of the appointment (0 = Monday ... 5 = Saturday).",
    "appointment_weekday": "Weekday name of the appointment.",
    "appointment_month": "Calendar month of the appointment (1-12).",
    "is_saturday": "1 if the appointment is on a Saturday (shorter sessions).",
    "is_same_day_booking": "1 if booked on the appointment date (lead time 0).",
    "arrival_time": "POST-APPOINTMENT. Patient arrival time (completed visits only).",
    "arrival_deviation_minutes": "POST-APPOINTMENT. Arrival minus scheduled time, minutes (completed only).",
    "consultation_start_time": "POST-APPOINTMENT. Actual consultation start (completed only).",
    "consultation_end_time": "POST-APPOINTMENT. Actual consultation end (completed only).",
    "waiting_time_minutes": "POST-APPOINTMENT. Minutes between arrival and consultation start (completed only).",
    "consultation_duration_minutes": "POST-APPOINTMENT. Consultation length in minutes (completed only).",
    "has_visit_details": "1 if the appointment was completed, so arrival/wait/consultation fields exist.",
    "status": "OUTCOME. Final appointment status: Completed, No Show or Cancelled.",
    "is_completed": "OUTCOME. 1 if status is Completed.",
    "is_no_show": "OUTCOME. 1 if status is No Show.",
    "is_cancelled": "OUTCOME. 1 if status is Cancelled.",
    "no_show": "TARGET. 1 = No Show, 0 = Completed (Cancelled appointments are excluded).",
    "sms_reminder_sent": "Whether an SMS reminder was sent. No timestamp exists, so it is excluded from no-show predictors.",
    "visit_reason": "Broad operational reason for the visit (department-specific label, not a diagnosis).",
    "data_provenance": "Provenance label: SYNTHETIC_SIMULATION.",
    "age": "Patient age in years (static value from patients.csv; no date of birth is available).",
    "age_group": "Patient age band: 0-17, 18-34, 35-49, 50-64, 65+.",
    "gender": "Patient gender (Female, Male, Other / Prefer not to say).",
    "insurance_type": "Insured or Self-pay (patient attribute).",
    "home_branch_id": "Patient's registered home branch.",
    "booked_at_home_branch": "1 if the appointment branch equals the patient's home branch.",
    "patient_created_date": "Date the patient was registered.",
    "days_since_registration": "Days between patient registration and booking (booked_date - created_date).",
    "doctor_years_experience": "Doctor's years of experience (doctors.csv).",
    "standard_duration_min": "Department's planned consultation length in minutes.",
    "observable_history_days": "Days of patient history observable at booking (booked_date - first date in the dataset, min 0). Time proxy; not recommended as a predictor.",
    "prev_appointment_count": "Number of the patient's appointments dated strictly before the booking date (any status).",
    "prev_completed_count": "Number of those prior appointments that were Completed.",
    "prev_no_show_count": "Number of those prior appointments that were No Show.",
    "prev_cancellation_count": "Number of those prior appointments that were Cancelled.",
    "prev_no_show_rate": "prev_no_show_count / prev_appointment_count. Missing (NaN) for first-time patients.",
    "prev_cancellation_rate": "prev_cancellation_count / prev_appointment_count. Missing (NaN) for first-time patients.",
    "days_since_last_appointment": "Days between the most recent prior appointment and the booking date. Missing (NaN) for first-time patients.",
    "is_first_time_patient": "1 if the patient has no appointment dated before the booking date (in the observable data).",
    "split": "Chronological partition: train, validation or test.",
    # demand dataset
    "date": "Calendar date (every date in the period, including closed days).",
    "series_level": "Aggregation level: total, branch, department or branch_department.",
    "series_id": "Series key: ALL, a branch_id, a department_id, or branch_id|department_id.",
    "series_name": "Readable series name.",
    "scheduled_appointments": "TARGET. Number of appointments scheduled for the date (all bookings, regardless of later outcome).",
    "available_slots": "Bookable 30-minute doctor slots on the date (planned roster from doctor_schedules.csv).",
    "is_operating_day": "1 if the series has any scheduled doctor slots on the date (Sundays and public holidays are closed).",
    "is_public_holiday": "1 if the whole network is closed on a non-Sunday (public holiday in the planned roster).",
    "year": "Calendar year.",
    "month": "Calendar month (1-12).",
    "quarter": "Calendar quarter (1-4).",
    "week_of_year": "ISO week number.",
    "day_of_month": "Day of month (1-31).",
    "day_of_year": "Day of year (1-366).",
    "day_of_week": "Day of week (0 = Monday ... 6 = Sunday).",
    "weekday_name": "Weekday name.",
    "is_sunday": "1 if Sunday (network closed).",
    "is_month_start": "1 if first day of the month.",
    "is_month_end": "1 if last day of the month.",
    "days_since_start": "Days since the first date in the series (trend index).",
    "lag_7": "scheduled_appointments 7 days earlier (same series).",
    "lag_14": "scheduled_appointments 14 days earlier (same series).",
    "lag_28": "scheduled_appointments 28 days earlier (same series).",
    "rolling_mean_7_lag_7": "Mean of scheduled_appointments over the 7 days ending 7 days earlier (same series).",
    "rolling_mean_28_lag_7": "Mean of scheduled_appointments over the 28 days ending 7 days earlier (same series).",
}


# ============================================================================ helpers
def file_fingerprints(folder: Path) -> dict[str, str]:
    """SHA-256 of every file in a folder (used to prove raw data is never modified)."""
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.glob("*")) if p.is_file()}


def _time_to_minutes(series: pd.Series) -> pd.Series:
    parts = series.str.split(":", expand=True)
    return parts[0].astype(float) * 60 + parts[1].astype(float)


def _check(results: list, category: str, name: str, passed, detail="") -> None:
    results.append({"category": category, "check": name, "passed": bool(passed), "detail": str(detail)})


# ============================================================================ 1. loading
def load_raw_tables(raw_dir: Path = RAW_DIR) -> dict[str, pd.DataFrame]:
    """Load the Module 1 CSVs as they are stored (strings stay strings; no parsing yet)."""
    names = ["appointments", "patients", "doctors", "branches", "departments", "doctor_schedules",
             "payments", "satisfaction", "capacity_audit"]
    missing = [n for n in names if not (raw_dir / f"{n}.csv").exists()]
    if missing:
        raise FileNotFoundError(f"Missing raw files in {raw_dir}: {missing}. Run 01_data_generation.ipynb first.")
    return {n: pd.read_csv(raw_dir / f"{n}.csv") for n in names}


# ============================================================================ 2. data-quality assessment
def missing_value_summary(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Missing count and percentage for every column of every table."""
    rows = []
    for name, df in tables.items():
        for col in df.columns:
            n = int(df[col].isna().sum())
            rows.append({"table": name, "column": col, "dtype": str(df[col].dtype), "rows": len(df),
                         "missing_count": n, "missing_pct": round(n / len(df) * 100, 3) if len(df) else 0.0,
                         "unique_values": int(df[col].nunique(dropna=True))})
    return pd.DataFrame(rows)


def missing_by_status(appointments: pd.DataFrame) -> pd.DataFrame:
    """Missing operational values broken down by appointment status (shows they are structural)."""
    cols = [c for c in POST_APPOINTMENT_COLUMNS if c in appointments.columns]
    table = appointments[cols].isna().groupby(appointments["status"]).sum()
    table.insert(0, "appointments", appointments.groupby("status").size())
    return table.reindex([s for s in STATUSES if s in table.index])


def duplicate_summary(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Exact duplicate rows, primary-key duplicates and logical duplicates."""
    pks = {"appointments": ["appointment_id"], "patients": ["patient_id"], "doctors": ["doctor_id"],
           "branches": ["branch_id"], "departments": ["department_id"], "payments": ["payment_id"],
           "satisfaction": ["satisfaction_id"],
           "doctor_schedules": ["doctor_id", "appointment_date", "scheduled_minute"],
           "capacity_audit": ["branch_id", "department_id"]}
    rows = []
    for name, df in tables.items():
        rows.append({"table": name, "check": "exact duplicate rows", "count": int(df.duplicated().sum())})
        rows.append({"table": name, "check": f"duplicate primary key {pks[name]}",
                     "count": int(df.duplicated(pks[name]).sum())})
    a = tables["appointments"]
    rows.append({"table": "appointments", "check": "same doctor, date and time booked twice",
                 "count": int(a.duplicated(["doctor_id", "appointment_date", "scheduled_time"]).sum())})
    rows.append({"table": "appointments", "check": "same patient booked twice at the same date and time",
                 "count": int(a.duplicated(["patient_id", "appointment_date", "scheduled_time"]).sum())})
    rows.append({"table": "appointments", "check": "same patient with >1 appointment on the same date (informational)",
                 "count": int(a.duplicated(["patient_id", "appointment_date"]).sum())})
    rows.append({"table": "payments", "check": "more than one payment per appointment",
                 "count": int(tables["payments"].duplicated("appointment_id").sum())})
    rows.append({"table": "satisfaction", "check": "more than one survey per appointment",
                 "count": int(tables["satisfaction"].duplicated("appointment_id").sum())})
    return pd.DataFrame(rows)


def invalid_value_checks(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Range, format, date-parse and chronology rules. Returns one row per rule with the violation count."""
    a = tables["appointments"].copy()
    p = tables["patients"].copy()
    d = tables["departments"]
    rows = []

    def rule(table, name, mask_or_count, applicable):
        n = int(mask_or_count.sum()) if hasattr(mask_or_count, "sum") else int(mask_or_count)
        rows.append({"table": table, "rule": name, "violations": n, "records_checked": int(applicable)})

    appt_date = pd.to_datetime(a["appointment_date"], errors="coerce", format="%Y-%m-%d")
    booked = pd.to_datetime(a["booked_date"], errors="coerce", format="%Y-%m-%d")
    created = pd.to_datetime(p["created_date"], errors="coerce", format="%Y-%m-%d")
    rule("appointments", "appointment_date not a valid YYYY-MM-DD date", appt_date.isna(), len(a))
    rule("appointments", "booked_date not a valid YYYY-MM-DD date", booked.isna(), len(a))
    rule("patients", "created_date not a valid YYYY-MM-DD date", created.isna(), len(p))
    time_ok = a["scheduled_time"].str.fullmatch(r"([01]\d|2[0-3]):[0-5]\d")
    rule("appointments", "scheduled_time not HH:MM", ~time_ok.fillna(False), len(a))
    sched_min = _time_to_minutes(a["scheduled_time"])
    rule("appointments", "scheduled_time outside 08:00-17:00 operating hours", ~sched_min.between(480, 1020), len(a))
    rule("appointments", "appointment on a Sunday (network closed)", appt_date.dt.day_of_week.eq(6), len(a))
    rule("appointments", "booked_date after appointment_date", booked > appt_date, len(a))
    rule("appointments", "lead_time_days negative", a["lead_time_days"] < 0, len(a))
    rule("appointments", "lead_time_days != appointment_date - booked_date",
         (appt_date - booked).dt.days.ne(a["lead_time_days"]), len(a))
    rule("appointments", "weekday_name inconsistent with appointment_date",
         appt_date.dt.day_name().ne(a["weekday_name"]), len(a))
    rule("appointments", "month inconsistent with appointment_date", appt_date.dt.month.ne(a["month"]), len(a))
    rule("appointments", "status not in {Completed, No Show, Cancelled}", ~a["status"].isin(STATUSES), len(a))
    comp = a["status"].eq("Completed")
    rule("appointments", "waiting_time_minutes negative", a["waiting_time_minutes"] < 0, int(comp.sum()))
    rule("appointments", "consultation_duration_minutes <= 0", a["consultation_duration_minutes"] <= 0, int(comp.sum()))
    rule("appointments", "completed visit missing an operational value",
         a.loc[comp, POST_APPOINTMENT_COLUMNS].isna().any(axis=1), int(comp.sum()))
    rule("appointments", "cancelled/no-show visit with an operational value",
         a.loc[~comp, POST_APPOINTMENT_COLUMNS].notna().any(axis=1), int((~comp).sum()))
    start = _time_to_minutes(a.loc[comp, "consultation_start_time"])
    arrive = _time_to_minutes(a.loc[comp, "arrival_time"])
    end = _time_to_minutes(a.loc[comp, "consultation_end_time"])
    rule("appointments", "consultation starts before patient arrival", start < arrive, int(comp.sum()))
    rule("appointments", "consultation ends before it starts", end <= start, int(comp.sum()))
    rule("patients", "age outside 0-110", ~p["age"].between(0, 110), len(p))
    expected_band = pd.cut(p["age"], [-1, 17, 34, 49, 64, 200], labels=AGE_GROUP_ORDER).astype(str)
    rule("patients", "age_band inconsistent with age", expected_band.ne(p["age_band"]), len(p))
    first_booking = a.assign(booked=booked).groupby("patient_id")["booked"].min()
    reg = p.assign(created=created).set_index("patient_id")["created"].reindex(first_booking.index)
    rule("patients", "registered after first booking", reg > first_booking, len(first_booking))
    pay = tables["payments"].merge(d[["department_id", "tariff_min_lkr", "tariff_max_lkr"]], on="department_id")
    rule("payments", "billed amount outside department tariff", ~pay["billed_amount_lkr"].between(
        pay["tariff_min_lkr"], pay["tariff_max_lkr"]), len(pay))
    rule("payments", "collected amount negative or above billed",
         (pay["amount_collected_lkr"] < 0) | (pay["amount_collected_lkr"] > pay["billed_amount_lkr"]), len(pay))
    rule("satisfaction", "satisfaction_score outside 1-5",
         ~tables["satisfaction"]["satisfaction_score"].between(1, 5), len(tables["satisfaction"]))
    rule("doctors", "years_experience negative", tables["doctors"]["years_experience"] < 0, len(tables["doctors"]))
    return pd.DataFrame(rows)


def categorical_consistency(tables: dict[str, pd.DataFrame], max_listed: int = 12) -> pd.DataFrame:
    """Detect whitespace and case variants in text columns (e.g. 'male' vs 'Male ')."""
    rows = []
    id_like = ("_id", "_date", "_time")
    for name, df in tables.items():
        for col in df.select_dtypes(include=["object", "string", "str"]).columns:
            s = df[col].dropna().astype(str)
            stripped = s.str.strip()
            normalised = stripped.str.casefold()
            values = sorted(stripped.unique())
            rows.append({
                "table": name, "column": col, "unique_values": s.nunique(),
                "values_with_extra_whitespace": int((s != stripped).sum()),
                "case_or_whitespace_variants": int(s.nunique() - normalised.nunique()),
                "values": ", ".join(values) if (len(values) <= max_listed and not col.endswith(id_like)) else "(many)",
            })
    return pd.DataFrame(rows)


def relational_integrity_checks(raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    """Reuse the 72 keys/FK/chronology/schedule checks from src/validate_synthetic_data.py."""
    results = validate_synthetic_data.run_checks(raw_dir)
    return pd.DataFrame(results, columns=["check", "passed", "detail"])


# ============================================================================ 3. cleaning
def standardize_categories(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Strip leading/trailing whitespace in text columns. Case is NOT changed because the
    assessment found no case variants; changing case would alter valid labels."""
    df = df.copy()
    log = []
    for col in df.select_dtypes(include=["object", "string", "str"]).columns:
        before = df[col]
        after = before.str.strip()
        changed = int(((before != after) & before.notna()).sum())
        df[col] = after
        log.append({"column": col, "values_changed": changed})
    return df, pd.DataFrame(log)


def clean_appointments(tables: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, dict]:
    """Return an appointment-level cleaned table: typed dates/times, descriptive attributes joined,
    structural missingness flagged (never imputed), chronologically sorted."""
    log: dict = {}
    appts, log["appointments_standardisation"] = standardize_categories(tables["appointments"])
    patients, log["patients_standardisation"] = standardize_categories(tables["patients"])

    df = appts.copy()
    df["appointment_date"] = pd.to_datetime(df["appointment_date"], format="%Y-%m-%d")
    df["booked_date"] = pd.to_datetime(df["booked_date"], format="%Y-%m-%d")
    if df["sms_reminder_sent"].dtype != bool:
        df["sms_reminder_sent"] = df["sms_reminder_sent"].astype(str).str.lower().map({"true": True, "false": False})

    patients = patients.rename(columns={"created_date": "patient_created_date", "age_band": "age_group"})
    patients["patient_created_date"] = pd.to_datetime(patients["patient_created_date"], format="%Y-%m-%d")
    doctors = tables["doctors"].rename(columns={"years_experience": "doctor_years_experience"})

    rows_before = len(df)
    df = (
        df.merge(patients[["patient_id", "age", "age_group", "gender", "insurance_type", "home_branch_id",
                           "patient_created_date"]], on="patient_id", how="left", validate="many_to_one")
          .merge(doctors[["doctor_id", "doctor_name", "doctor_years_experience"]], on="doctor_id",
                 how="left", validate="many_to_one")
          .merge(tables["branches"][["branch_id", "branch_name"]], on="branch_id", how="left", validate="many_to_one")
          .merge(tables["departments"][["department_id", "department_name", "standard_duration_min"]],
                 on="department_id", how="left", validate="many_to_one")
    )
    assert len(df) == rows_before, "A merge changed the number of appointments"

    # Outcome indicators (kept for analysis; never used as predictors)
    df["is_completed"] = df["status"].eq("Completed").astype(int)
    df["is_no_show"] = df["status"].eq("No Show").astype(int)
    df["is_cancelled"] = df["status"].eq("Cancelled").astype(int)
    # Missing operational values are structural: flag, do not impute.
    df["has_visit_details"] = df["is_completed"]

    df = add_calendar_features(df)
    df = add_booking_features(df)
    df = add_patient_history_features(df)

    df = df.drop(columns=["weekday_name", "month", "day_type"])  # replaced by appointment_* calendar features
    df = df.sort_values(["appointment_date", "scheduled_minute_of_day", "appointment_id"]).reset_index(drop=True)
    log["rows"] = len(df)
    log["dropped_raw_columns"] = {"weekday_name": "replaced by appointment_weekday",
                                  "month": "replaced by appointment_month",
                                  "day_type": "replaced by is_saturday"}
    return df, log


# ============================================================================ 4. feature engineering
def add_calendar_features(df: pd.DataFrame) -> pd.DataFrame:
    """Calendar features of the appointment (all known at booking)."""
    df = df.copy()
    df["scheduled_minute_of_day"] = _time_to_minutes(df["scheduled_time"]).astype(int)
    df["appointment_hour"] = df["scheduled_minute_of_day"] // 60
    df["appointment_day_of_week"] = df["appointment_date"].dt.day_of_week
    df["appointment_weekday"] = df["appointment_date"].dt.day_name()
    df["appointment_month"] = df["appointment_date"].dt.month
    df["is_saturday"] = df["appointment_day_of_week"].eq(5).astype(int)
    return df


def add_booking_features(df: pd.DataFrame) -> pd.DataFrame:
    """Features describing the booking itself (all known at booking)."""
    df = df.copy()
    df["lead_time_days"] = (df["appointment_date"] - df["booked_date"]).dt.days
    df["is_same_day_booking"] = df["lead_time_days"].eq(0).astype(int)
    df["booked_at_home_branch"] = df["branch_id"].eq(df["home_branch_id"]).astype(int)
    df["days_since_registration"] = (df["booked_date"] - df["patient_created_date"]).dt.days
    data_start = df["appointment_date"].min()
    df["observable_history_days"] = (df["booked_date"] - data_start).dt.days.clip(lower=0)
    return df


def add_patient_history_features(df: pd.DataFrame) -> pd.DataFrame:
    """Patient attendance history known at BOOKING time.

    For each appointment, history = the same patient's appointments whose appointment_date is
    strictly earlier than the current booked_date (their outcomes are already known).
    Implementation: per patient, outcome counts per appointment date -> expanding (cumulative) sums
    -> as-of join on booked_date with allow_exact_matches=False (strictly earlier dates only).
    The current appointment can never be included because its appointment_date >= booked_date.
    """
    df = df.copy()
    status = df["status"]
    per_day = (
        pd.DataFrame({"patient_id": df["patient_id"], "history_date": df["appointment_date"],
                      "n": 1, "completed": status.eq("Completed").astype(int),
                      "no_show": status.eq("No Show").astype(int), "cancelled": status.eq("Cancelled").astype(int)})
        .groupby(["patient_id", "history_date"], as_index=False)[["n", "completed", "no_show", "cancelled"]].sum()
        .sort_values(["patient_id", "history_date"])
    )
    cum_cols = ["n", "completed", "no_show", "cancelled"]
    per_day[cum_cols] = per_day.groupby("patient_id")[cum_cols].cumsum()   # expanding counts up to that date

    left = df[["appointment_id", "patient_id", "booked_date"]].sort_values("booked_date", kind="stable")
    right = per_day.sort_values("history_date", kind="stable")
    hist = pd.merge_asof(left, right, left_on="booked_date", right_on="history_date", by="patient_id",
                         direction="backward", allow_exact_matches=False)
    hist = hist.set_index("appointment_id").reindex(df["appointment_id"])

    df["prev_appointment_count"] = hist["n"].fillna(0).astype(int).to_numpy()
    df["prev_completed_count"] = hist["completed"].fillna(0).astype(int).to_numpy()
    df["prev_no_show_count"] = hist["no_show"].fillna(0).astype(int).to_numpy()
    df["prev_cancellation_count"] = hist["cancelled"].fillna(0).astype(int).to_numpy()
    has_history = df["prev_appointment_count"] > 0
    df["prev_no_show_rate"] = np.where(has_history, df["prev_no_show_count"] / df["prev_appointment_count"].where(has_history), np.nan)
    df["prev_cancellation_rate"] = np.where(has_history, df["prev_cancellation_count"] / df["prev_appointment_count"].where(has_history), np.nan)
    last_date = pd.Series(pd.to_datetime(hist["history_date"]).to_numpy(), index=df.index)
    df["days_since_last_appointment"] = (df["booked_date"] - last_date).dt.days.astype(float)
    df.loc[~has_history, "days_since_last_appointment"] = np.nan
    df["is_first_time_patient"] = (~has_history).astype(int)
    return df


def recompute_history_naive(df: pd.DataFrame, appointment_ids) -> pd.DataFrame:
    """Slow, obviously-correct recomputation used only to verify add_patient_history_features."""
    by_patient = {pid: g for pid, g in df[["patient_id", "appointment_date", "status"]].groupby("patient_id")}
    rows = []
    lookup = df.set_index("appointment_id")
    for aid in appointment_ids:
        row = lookup.loc[aid]
        g = by_patient[row["patient_id"]]
        past = g[g["appointment_date"] < row["booked_date"]]
        rows.append({"appointment_id": aid, "prev_appointment_count": len(past),
                     "prev_completed_count": int(past["status"].eq("Completed").sum()),
                     "prev_no_show_count": int(past["status"].eq("No Show").sum()),
                     "prev_cancellation_count": int(past["status"].eq("Cancelled").sum()),
                     "days_since_last_appointment": float((row["booked_date"] - past["appointment_date"].max()).days)
                     if len(past) else np.nan})
    return pd.DataFrame(rows).set_index("appointment_id")


# ============================================================================ 5. modelling datasets
def build_noshow_dataset(cleaned: pd.DataFrame) -> pd.DataFrame:
    """Binary no-show dataset: Completed (0) vs No Show (1). Cancelled appointments are excluded
    because a cancellation is a separate outcome that frees the slot before the visit."""
    data = cleaned[cleaned["status"].isin(["Completed", "No Show"])].copy()
    data[NOSHOW_TARGET] = data["status"].eq("No Show").astype(int)
    columns = NOSHOW_KEY_COLUMNS + NOSHOW_RECOMMENDED_FEATURES + NOSHOW_CAUTION_FEATURES + [NOSHOW_TARGET]
    data = data[columns].sort_values(["appointment_date", "appointment_id"]).reset_index(drop=True)
    leaked = sorted(set(data.columns) & set(LEAKAGE_COLUMNS))
    if leaked:
        raise ValueError(f"Leakage columns present in no-show dataset: {leaked}")
    return data


def chronological_split_boundaries(dates: pd.Series, fractions=SPLIT_FRACTIONS) -> dict:
    """Split boundaries on whole dates so that ~fractions of ROWS fall in each partition.
    No date is split across partitions."""
    counts = pd.Series(dates).value_counts().sort_index()
    share = counts.cumsum() / counts.sum()
    train_end = share.index[int(share.searchsorted(fractions[0]))]
    validation_end = share.index[int(share.searchsorted(fractions[0] + fractions[1]))]
    return {"train_start": counts.index.min(), "train_end": train_end,
            "validation_start": counts.index[counts.index > train_end].min(), "validation_end": validation_end,
            "test_start": counts.index[counts.index > validation_end].min(), "test_end": counts.index.max()}


def assign_split(dates: pd.Series, boundaries: dict) -> pd.Series:
    return pd.Series(np.select([dates <= boundaries["train_end"], dates <= boundaries["validation_end"]],
                               ["train", "validation"], default="test"), index=dates.index)


def split_summary(data: pd.DataFrame, date_col: str, target: str | None = None) -> pd.DataFrame:
    rows = []
    for name in ["train", "validation", "test"]:
        part = data[data["split"] == name]
        row = {"split": name, "start_date": part[date_col].min().date(), "end_date": part[date_col].max().date(),
               "dates": part[date_col].nunique(), "rows": len(part),
               "share_of_rows_pct": round(len(part) / len(data) * 100, 2)}
        if target:
            row.update({"positives": int(part[target].sum()), "negatives": int((1 - part[target]).sum()),
                        "positive_rate_pct": round(part[target].mean() * 100, 2)})
        rows.append(row)
    return pd.DataFrame(rows)


def build_preprocessor(numeric=NOSHOW_NUMERIC_FEATURES, categorical=NOSHOW_CATEGORICAL_FEATURES,
                       binary=NOSHOW_BINARY_FEATURES) -> ColumnTransformer:
    """UNFITTED preprocessing for the no-show model. Fit it on the training partition only.
    Numeric: median imputation (e.g. NaN history rates of first-time patients) + scaling.
    Categorical: one-hot, unseen categories ignored. Binary: passed through."""
    return ColumnTransformer([
        ("numeric", Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]), list(numeric)),
        ("categorical", OneHotEncoder(handle_unknown="ignore", sparse_output=False), list(categorical)),
        ("binary", "passthrough", list(binary)),
    ])


def build_demand_dataset(cleaned: pd.DataFrame, schedules: pd.DataFrame, branches: pd.DataFrame,
                         departments: pd.DataFrame) -> pd.DataFrame:
    """Daily SCHEDULED demand = number of appointments booked for each appointment date, counted
    regardless of the later outcome (completed, no-show and cancelled bookings all count).
    Every calendar date is present (closed Sundays and quiet days have 0)."""
    sched = schedules.copy()
    sched["appointment_date"] = pd.to_datetime(sched["appointment_date"], format="%Y-%m-%d")
    all_dates = pd.date_range(cleaned["appointment_date"].min(), cleaned["appointment_date"].max(), freq="D")
    branch_names = branches.set_index("branch_id")["branch_name"]
    dept_names = departments.set_index("department_id")["department_name"]

    levels = {
        "total": (lambda d: pd.Series("ALL", index=d.index), lambda key: "All branches, all departments",
                  ["ALL"]),
        "branch": (lambda d: d["branch_id"], lambda key: branch_names[key], list(branch_names.index)),
        "department": (lambda d: d["department_id"], lambda key: dept_names[key], list(dept_names.index)),
        "branch_department": (lambda d: d["branch_id"] + "|" + d["department_id"],
                              lambda key: f"{branch_names[key.split('|')[0]]} - {dept_names[key.split('|')[1]]}",
                              [f"{b}|{d}" for b in branch_names.index for d in dept_names.index]),
    }
    frames = []
    for level, (key_fn, name_fn, keys) in levels.items():
        demand = cleaned.groupby([key_fn(cleaned).rename("series_id"), "appointment_date"]).size()
        slots = sched.groupby([key_fn(sched).rename("series_id"), "appointment_date"]).size()
        grid = pd.MultiIndex.from_product([keys, all_dates], names=["series_id", "appointment_date"])
        frame = pd.DataFrame({"scheduled_appointments": demand.reindex(grid, fill_value=0),
                              "available_slots": slots.reindex(grid, fill_value=0)}).reset_index()
        frame.insert(0, "series_level", level)
        frame.insert(2, "series_name", frame["series_id"].map(name_fn))
        frames.append(frame)
    data = pd.concat(frames, ignore_index=True).rename(columns={"appointment_date": "date"})

    date = data["date"]
    data["is_operating_day"] = data["available_slots"].gt(0).astype(int)
    # Network-wide closures on non-Sundays (public holidays in the Module 1 roster). Derived from the
    # planned roster, which is known in advance, not from realised demand.
    network_slots = data[data["series_level"] == "total"].set_index("date")["available_slots"]
    holidays = network_slots[(network_slots == 0) & (network_slots.index.day_of_week != 6)].index
    data["is_public_holiday"] = data["date"].isin(holidays).astype(int)
    data["year"] = date.dt.year
    data["month"] = date.dt.month
    data["quarter"] = date.dt.quarter
    data["week_of_year"] = date.dt.isocalendar().week.astype(int).to_numpy()
    data["day_of_month"] = date.dt.day
    data["day_of_year"] = date.dt.day_of_year
    data["day_of_week"] = date.dt.day_of_week
    data["weekday_name"] = date.dt.day_name()
    data["is_saturday"] = data["day_of_week"].eq(5).astype(int)
    data["is_sunday"] = data["day_of_week"].eq(6).astype(int)
    data["is_month_start"] = date.dt.is_month_start.astype(int)
    data["is_month_end"] = date.dt.is_month_end.astype(int)
    data["days_since_start"] = (date - date.min()).dt.days

    # Lag features: every value is at least 7 days old, so all are valid for horizons up to 7 days.
    data = data.sort_values(["series_level", "series_id", "date"]).reset_index(drop=True)
    g = data.groupby(["series_level", "series_id"])["scheduled_appointments"]
    data["lag_7"] = g.shift(7)
    data["lag_14"] = g.shift(14)
    data["lag_28"] = g.shift(28)
    data["rolling_mean_7_lag_7"] = g.transform(lambda s: s.shift(7).rolling(7).mean())
    data["rolling_mean_28_lag_7"] = g.transform(lambda s: s.shift(7).rolling(28).mean())

    boundaries = chronological_split_boundaries(pd.Series(all_dates))
    data["split"] = assign_split(data["date"], boundaries)
    level_order = {k: i for i, k in enumerate(levels)}
    data = data.sort_values(["series_level", "series_id", "date"], key=lambda s: s.map(level_order)
                            if s.name == "series_level" else s).reset_index(drop=True)
    return data


# ============================================================================ 6. validation
def run_validations(raw_tables: dict, cleaned: pd.DataFrame, noshow: pd.DataFrame, demand: pd.DataFrame,
                    noshow_boundaries: dict) -> list[dict]:
    """All automated Module 3 checks. Each returns pass/fail with a detail string."""
    results: list[dict] = []
    raw_appts = raw_tables["appointments"]

    # --- cleaned appointments
    _check(results, "cleaned", "row count equals raw appointments", len(cleaned) == len(raw_appts), f"{len(cleaned):,}")
    _check(results, "cleaned", "appointment_id unique", cleaned["appointment_id"].is_unique)
    _check(results, "cleaned", "sorted chronologically (date, time, id)",
           cleaned.equals(cleaned.sort_values(["appointment_date", "scheduled_minute_of_day", "appointment_id"])))
    for fk, parent, pk in [("patient_id", "patients", "patient_id"), ("doctor_id", "doctors", "doctor_id"),
                           ("branch_id", "branches", "branch_id"), ("department_id", "departments", "department_id")]:
        orphans = int((~cleaned[fk].isin(raw_tables[parent][pk])).sum())
        _check(results, "cleaned", f"FK {fk} -> {parent}", orphans == 0, f"{orphans} orphans")
    for col in ["age", "age_group", "gender", "insurance_type", "branch_name", "department_name",
                "doctor_years_experience"]:
        _check(results, "cleaned", f"no missing {col} after joins", cleaned[col].notna().all())
    comp = cleaned["status"].eq("Completed")
    _check(results, "cleaned", "post-appointment fields missing only for non-completed visits (structural)",
           cleaned.loc[comp, POST_APPOINTMENT_COLUMNS].notna().all().all()
           and cleaned.loc[~comp, POST_APPOINTMENT_COLUMNS].isna().all().all())
    _check(results, "cleaned", "no imputation of post-appointment fields",
           int(cleaned["waiting_time_minutes"].isna().sum()) == int(raw_appts["waiting_time_minutes"].isna().sum()))
    _check(results, "cleaned", "booked_date <= appointment_date", (cleaned["booked_date"] <= cleaned["appointment_date"]).all())
    _check(results, "cleaned", "status distribution unchanged",
           cleaned["status"].value_counts().sort_index().equals(raw_appts["status"].value_counts().sort_index()))

    # --- history features: correctness and no future information
    rng = np.random.default_rng(RANDOM_SEED)
    sample_ids = rng.choice(cleaned["appointment_id"].to_numpy(), size=3000, replace=False)
    naive = recompute_history_naive(cleaned, sample_ids)
    fast = cleaned.set_index("appointment_id").loc[sample_ids, naive.columns]
    mismatches = int((~(fast.fillna(-1) == naive.fillna(-1)).all(axis=1)).sum())
    _check(results, "history", "matches naive recomputation (3,000 random appointments)", mismatches == 0,
           f"{mismatches} mismatches")

    cutoff = noshow_boundaries["validation_start"]
    perturbed = cleaned[["appointment_id", "patient_id", "appointment_date", "booked_date", "status"]].copy()
    future = perturbed["appointment_date"] >= cutoff
    perturbed.loc[future, "status"] = rng.permutation(perturbed.loc[future, "status"].to_numpy())
    perturbed.loc[future, "status"] = perturbed.loc[future, "status"].map(
        {"Completed": "No Show", "No Show": "Cancelled", "Cancelled": "Completed"})
    recomputed = add_patient_history_features(perturbed).set_index("appointment_id")
    hist_cols = ["prev_appointment_count", "prev_completed_count", "prev_no_show_count", "prev_cancellation_count",
                 "prev_no_show_rate", "prev_cancellation_rate", "days_since_last_appointment"]
    known = cleaned["booked_date"] <= cutoff
    original = cleaned.loc[known].set_index("appointment_id")[hist_cols]
    changed = int((~(original.fillna(-1) == recomputed.loc[original.index, hist_cols].fillna(-1)).all(axis=1)).sum())
    _check(results, "history", f"features unchanged when ALL outcomes on/after {cutoff.date()} are altered",
           changed == 0, f"{changed} of {known.sum():,} appointments booked on/before cutoff changed")

    own = cleaned.copy()
    own["status"] = np.where(own["status"].eq("No Show"), "Completed", "No Show")
    flipped = add_patient_history_features(own).set_index("appointment_id")
    self_dependent = int((cleaned.set_index("appointment_id")["prev_no_show_count"]
                          != flipped.loc[cleaned["appointment_id"], "prev_no_show_count"]).groupby(
        cleaned.set_index("appointment_id")["prev_appointment_count"].eq(0)).sum().get(True, 0))
    _check(results, "history", "first-time patients unaffected by flipping every outcome (no self-reference)",
           self_dependent == 0, f"{self_dependent} affected")
    _check(results, "history", "prev counts are consistent (completed + no-show + cancelled = total)",
           (cleaned["prev_completed_count"] + cleaned["prev_no_show_count"] + cleaned["prev_cancellation_count"]
            == cleaned["prev_appointment_count"]).all())
    _check(results, "history", "rates missing exactly for first-time patients",
           cleaned["prev_no_show_rate"].isna().eq(cleaned["is_first_time_patient"].eq(1)).all())

    # --- no-show dataset
    _check(results, "noshow", "contains only Completed and No Show appointments",
           len(noshow) == int(raw_appts["status"].isin(["Completed", "No Show"]).sum()), f"{len(noshow):,} rows")
    _check(results, "noshow", "target is binary 0/1", set(noshow[NOSHOW_TARGET].unique()) <= {0, 1})
    _check(results, "noshow", "no leakage columns present",
           not (set(noshow.columns) & set(LEAKAGE_COLUMNS)), sorted(set(noshow.columns) & set(LEAKAGE_COLUMNS)))
    suspicious = [c for c in noshow.columns if any(k in c for k in
                  ["wait", "consult", "arrival", "payment", "billed", "collected", "satisf", "feedback", "status", "sms"])]
    _check(results, "noshow", "no column name suggests post-appointment information", not suspicious, suspicious)
    feature_missing = noshow[NOSHOW_RECOMMENDED_FEATURES].isna().sum()
    allowed_nan = {"prev_no_show_rate", "prev_cancellation_rate", "days_since_last_appointment"}
    unexpected = feature_missing[(feature_missing > 0) & ~feature_missing.index.isin(allowed_nan)]
    _check(results, "noshow", "missing values only in documented history fields (first-time patients)",
           unexpected.empty, unexpected.to_dict())
    _check(results, "noshow", "appointment_id unique", noshow["appointment_id"].is_unique)
    _check(results, "noshow", "sorted chronologically", noshow["appointment_date"].is_monotonic_increasing)

    split_dates = noshow.groupby("split")["appointment_date"].agg(["min", "max"])
    _check(results, "split", "train ends before validation starts",
           split_dates.loc["train", "max"] < split_dates.loc["validation", "min"])
    _check(results, "split", "validation ends before test starts",
           split_dates.loc["validation", "max"] < split_dates.loc["test", "min"])
    dates_per_split = noshow.groupby("appointment_date")["split"].nunique()
    _check(results, "split", "no appointment date appears in more than one split", (dates_per_split == 1).all())
    shares = noshow["split"].value_counts(normalize=True)
    _check(results, "split", "split sizes close to 70/15/15 (within 1 pp)",
           all(abs(shares[s] - f) <= 0.01 for s, f in zip(["train", "validation", "test"], SPLIT_FRACTIONS)),
           {k: round(v * 100, 2) for k, v in shares.items()})
    _check(results, "split", "every row assigned to exactly one split",
           noshow["split"].isin(["train", "validation", "test"]).all())

    train = noshow[noshow["split"] == "train"]
    pre = build_preprocessor().fit(train[NOSHOW_RECOMMENDED_FEATURES])
    medians = pre.named_transformers_["numeric"].named_steps["impute"].statistics_
    _check(results, "encoders", "imputer medians equal TRAIN medians (fitted on train only)",
           np.allclose(medians, train[NOSHOW_NUMERIC_FEATURES].median().to_numpy()))
    cats = pre.named_transformers_["categorical"].categories_
    _check(results, "encoders", "one-hot categories learned from TRAIN only",
           all(set(c) == set(train[col].dropna().unique()) for c, col in zip(cats, NOSHOW_CATEGORICAL_FEATURES)))
    for name in ["validation", "test"]:
        part = noshow[noshow["split"] == name]
        transformed = pre.transform(part[NOSHOW_RECOMMENDED_FEATURES])
        _check(results, "encoders", f"{name} transforms with train-fitted preprocessor",
               transformed.shape[0] == len(part) and np.isfinite(transformed).all(), transformed.shape)

    auc_rows = {}
    for col in NOSHOW_NUMERIC_FEATURES + NOSHOW_BINARY_FEATURES + NOSHOW_CAUTION_FEATURES:
        x = train[col].fillna(train[col].median())
        auc_rows[col] = round(float(roc_auc_score(train[NOSHOW_TARGET], x)), 4)
    too_good = {k: v for k, v in auc_rows.items() if abs(v - 0.5) > 0.4}
    _check(results, "leakage", "no single feature separates the target almost perfectly (train AUC within 0.1-0.9)",
           not too_good, too_good or "max |AUC-0.5| = " + str(round(max(abs(v - 0.5) for v in auc_rows.values()), 3)))

    # --- demand dataset
    n_dates = demand["date"].nunique()
    expected_series = 1 + len(raw_tables["branches"]) + len(raw_tables["departments"]) \
        + len(raw_tables["branches"]) * len(raw_tables["departments"])
    _check(results, "demand", "complete date x series grid (zeros included)",
           len(demand) == n_dates * expected_series, f"{n_dates} dates x {expected_series} series = {len(demand):,} rows")
    _check(results, "demand", "every calendar date present",
           n_dates == (demand["date"].max() - demand["date"].min()).days + 1)
    _check(results, "demand", "no duplicate (series, date)", not demand.duplicated(["series_level", "series_id", "date"]).any())
    total = demand[demand["series_level"] == "total"]["scheduled_appointments"].sum()
    _check(results, "demand", "total demand equals number of bookings (all statuses)", total == len(raw_appts), f"{total:,}")
    for level in ["branch", "department", "branch_department"]:
        lvl = demand[demand["series_level"] == level].groupby("date")["scheduled_appointments"].sum()
        tot = demand[demand["series_level"] == "total"].set_index("date")["scheduled_appointments"]
        _check(results, "demand", f"{level} series sum to the total every day", lvl.equals(tot.reindex(lvl.index)))
    closed = demand[(demand["series_level"] == "total") & (demand["is_sunday"] == 1)]
    _check(results, "demand", "Sundays present with zero demand", len(closed) > 0 and closed["scheduled_appointments"].eq(0).all(),
           f"{len(closed)} Sundays")
    hol = demand[(demand["series_level"] == "total") & (demand["is_public_holiday"] == 1)]
    _check(results, "demand", "public holidays present with zero demand",
           len(hol) > 0 and hol["scheduled_appointments"].eq(0).all(),
           ", ".join(hol["date"].dt.strftime("%Y-%m-%d")))
    _check(results, "demand", "demand never exceeds available slots",
           (demand["scheduled_appointments"] <= demand["available_slots"]).all())
    tot = demand[demand["series_level"] == "total"].set_index("date")
    lag_ok = tot["lag_7"].iloc[7:].equals(tot["scheduled_appointments"].shift(7).iloc[7:])
    _check(results, "demand", "lag_7 equals the value 7 days earlier (no look-ahead)", lag_ok)
    roll_expected = tot["scheduled_appointments"].shift(7).rolling(7).mean()
    _check(results, "demand", "rolling means use only values >= 7 days old",
           np.allclose(tot["rolling_mean_7_lag_7"].dropna(), roll_expected.dropna()))
    dsplit = demand.groupby("split")["date"].agg(["min", "max"])
    _check(results, "demand", "forecast splits are chronological and non-overlapping",
           dsplit.loc["train", "max"] < dsplit.loc["validation", "min"]
           and dsplit.loc["validation", "max"] < dsplit.loc["test", "min"])
    return results


# ============================================================================ 7. data dictionary & export
def _role(dataset: str, col: str) -> str:
    if dataset == "noshow_modeling_dataset":
        if col == NOSHOW_TARGET:
            return "target"
        if col in NOSHOW_RECOMMENDED_FEATURES:
            return "feature (recommended)"
        if col in NOSHOW_CAUTION_FEATURES:
            return "feature (use with caution)"
        if col == "split":
            return "split"
        return "identifier / time key"
    if dataset == "demand_forecasting_dataset":
        if col == "scheduled_appointments":
            return "target"
        if col in ("date", "series_level", "series_id", "series_name"):
            return "identifier / time key"
        if col == "split":
            return "split"
        if col.startswith(("lag_", "rolling_")):
            return "lag feature"
        if col == "available_slots":
            return "exogenous feature (planned roster)"
        return "calendar feature"
    if col == "sms_reminder_sent":
        return "excluded from no-show predictors (timing unknown)"
    if col in LEAKAGE_COLUMNS or col in POST_APPOINTMENT_COLUMNS or col == "has_visit_details":
        return "post-appointment / outcome (not a no-show predictor)"
    if col in NOSHOW_RECOMMENDED_FEATURES or col in NOSHOW_CAUTION_FEATURES:
        return "feature known at booking"
    return "descriptive / identifier"


def build_data_dictionary(datasets: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for name, df in datasets.items():
        for col in df.columns:
            known = ""
            if name == "noshow_modeling_dataset":
                known = "yes" if col not in (NOSHOW_TARGET, "split") else "no"
            elif name == "cleaned_appointments":
                known = "no" if (col in LEAKAGE_COLUMNS or col in ("has_visit_details",)) else "yes"
            dtype = "date (YYYY-MM-DD)" if str(df[col].dtype).startswith("datetime64") else str(df[col].dtype)
            rows.append({"dataset": name, "column": col, "dtype": dtype, "role": _role(name, col),
                         "known_at_booking_time": known,
                         "missing_count": int(df[col].isna().sum()),
                         "missing_pct": round(float(df[col].isna().mean() * 100), 3),
                         "description": COLUMN_DOCS.get(col, "")})
    dictionary = pd.DataFrame(rows)
    undocumented = dictionary[dictionary["description"] == ""]
    if not undocumented.empty:
        raise ValueError(f"Undocumented columns: {undocumented[['dataset', 'column']].values.tolist()}")
    return dictionary


def _to_csv(df: pd.DataFrame, path: Path) -> None:
    out = df.copy()
    for col in out.select_dtypes(include=["datetime64[ns]", "datetime64[us]", "datetime64[ms]", "datetime64[s]"]).columns:
        out[col] = out[col].dt.strftime("%Y-%m-%d")
    out.to_csv(path, index=False)


def export_outputs(artifacts: dict, output_dir: Path = OUTPUT_DIR) -> list[str]:
    """Write every processed dataset to data/processed/module3/ (never to data/raw/)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    assert RAW_DIR.resolve() not in output_dir.resolve().parents and output_dir.resolve() != RAW_DIR.resolve()
    noshow = artifacts["noshow"]
    files = {
        "cleaned_appointments.csv": artifacts["cleaned"],
        "noshow_modeling_dataset.csv": noshow,
        "noshow_train.csv": noshow[noshow["split"] == "train"],
        "noshow_validation.csv": noshow[noshow["split"] == "validation"],
        "noshow_test.csv": noshow[noshow["split"] == "test"],
        "demand_forecasting_dataset.csv": artifacts["demand"],
        "data_quality_summary.csv": artifacts["quality"]["missing"],
        "data_dictionary.csv": artifacts["dictionary"],
    }
    for name, df in files.items():
        _to_csv(df, output_dir / name)
    payload = {
        "module": "Module 3 - Data cleaning & feature engineering",
        "prediction_time": "booking time (booked_date)",
        "all_checks_passed": all(r["passed"] for r in artifacts["validation"]),
        "checks_passed": sum(r["passed"] for r in artifacts["validation"]),
        "checks_total": len(artifacts["validation"]),
        "raw_data_unchanged": artifacts.get("raw_unchanged"),
        "noshow_split_boundaries": {k: str(v.date()) for k, v in artifacts["noshow_boundaries"].items()},
        "noshow_split_summary": artifacts["noshow_split_summary"].astype(str).to_dict(orient="records"),
        "demand_split_summary": artifacts["demand_split_summary"].astype(str).to_dict(orient="records"),
        "outputs": {name: {"rows": int(len(df)), "columns": int(df.shape[1])} for name, df in files.items()},
        "checks": artifacts["validation"],
        "relational_integrity_checks": {"passed": int(artifacts["quality"]["relational"]["passed"].sum()),
                                        "total": int(len(artifacts["quality"]["relational"]))},
    }
    (output_dir / "validation_results.json").write_text(json.dumps(payload, indent=2, default=str))
    return sorted(list(files) + ["validation_results.json"])


def _md_table(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join(str(v).replace("|", "\\|") for v in row) + " |")
    return "\n".join(lines)


def write_generated_docs(artifacts: dict, docs_dir: Path = DOCS_DIR) -> list[str]:
    """Generate the data dictionary and validation report markdown from the actual outputs."""
    docs_dir.mkdir(parents=True, exist_ok=True)
    d = artifacts["dictionary"]
    parts = ["# Module 3 – Data Dictionary", "",
             "_Generated by `src/module3_pipeline.py` from the actual output files. Do not edit by hand; re-run the pipeline._", "",
             "**Roles.** *target*: what a model predicts. *feature (recommended)*: known at booking time and safe for the "
             "no-show model. *feature (use with caution)*: known at booking but problematic under a chronological split. "
             "*post-appointment / outcome*: only known after the visit; never a no-show predictor.", ""]
    for name, g in d.groupby("dataset", sort=False):
        parts += [f"## `{name}.csv`", "", f"{len(g)} columns.", "",
                  _md_table(g[["column", "dtype", "role", "known_at_booking_time", "missing_pct", "description"]]), ""]
    parts += ["The training/validation/test files (`noshow_train.csv`, `noshow_validation.csv`, `noshow_test.csv`) "
              "have exactly the same columns as `noshow_modeling_dataset.csv`."]
    (docs_dir / "MODULE3_DATA_DICTIONARY.md").write_text("\n".join(parts) + "\n")

    v = pd.DataFrame(artifacts["validation"])
    v["result"] = np.where(v["passed"], "PASS", "FAIL")
    q = artifacts["quality"]
    rel = q["relational"]
    report = [
        "# Module 3 – Validation Report", "",
        "_Generated by `src/module3_pipeline.py`. Every number below comes from the latest pipeline run._", "",
        "## Summary", "",
        f"- Module 3 checks passed: **{int(v['passed'].sum())}/{len(v)}**",
        f"- Relational-integrity checks reused from `src/validate_synthetic_data.py`: **{int(rel['passed'].sum())}/{len(rel)}**",
        f"- Raw data unchanged (SHA-256 before vs after): **{artifacts.get('raw_unchanged')}**", "",
        "## Output datasets", "",
        _md_table(pd.DataFrame([{"file": f, "rows": f"{s['rows']:,}", "columns": s["columns"]}
                                for f, s in artifacts["outputs_summary"].items()])), "",
        "## No-show split (chronological, whole dates)", "",
        _md_table(artifacts["noshow_split_summary"]), "",
        "## Demand-forecasting split (chronological, calendar dates)", "",
        "Counts are calendar dates of one series; every one of the 45 series uses the same date boundaries.", "",
        _md_table(artifacts["demand_split_summary"]), "",
        "## Data-quality assessment of the raw tables", "",
        "### Missing values (columns with any missing values)", "",
        _md_table(q["missing"][q["missing"]["missing_count"] > 0][["table", "column", "missing_count", "missing_pct"]]), "",
        "### Missing operational values by appointment status", "",
        "All missing values belong to cancelled and no-show appointments, which never reached a consultation. "
        "They are **structural** and are kept as missing (no imputation).", "",
        _md_table(q["missing_by_status"].reset_index()), "",
        "### Duplicates", "", _md_table(q["duplicates"]), "",
        "### Invalid values, formats and chronology", "", _md_table(q["invalid"]), "",
        "### Categorical consistency (whitespace / case variants)", "",
        _md_table(q["categorical"][["table", "column", "unique_values", "values_with_extra_whitespace",
                                    "case_or_whitespace_variants"]]), "",
        "## Module 3 automated checks", "", _md_table(v[["category", "check", "result", "detail"]]), "",
        "## Relational-integrity checks (reused)", "",
        _md_table(rel.assign(result=np.where(rel["passed"], "PASS", "FAIL"))[["check", "result", "detail"]]), "",
    ]
    (docs_dir / "MODULE3_VALIDATION_REPORT.md").write_text("\n".join(report) + "\n")
    return ["MODULE3_DATA_DICTIONARY.md", "MODULE3_VALIDATION_REPORT.md"]


# ============================================================================ 8. orchestration
def assess_data_quality(tables: dict[str, pd.DataFrame], raw_dir: Path = RAW_DIR) -> dict[str, pd.DataFrame]:
    return {
        "missing": missing_value_summary(tables),
        "missing_by_status": missing_by_status(tables["appointments"]),
        "duplicates": duplicate_summary(tables),
        "invalid": invalid_value_checks(tables),
        "categorical": categorical_consistency(tables),
        "relational": relational_integrity_checks(raw_dir),
    }


def run_pipeline(raw_dir: Path = RAW_DIR, output_dir: Path = OUTPUT_DIR, docs_dir: Path = DOCS_DIR,
                 export: bool = True) -> dict:
    fingerprints_before = file_fingerprints(raw_dir)
    tables = load_raw_tables(raw_dir)
    quality = assess_data_quality(tables, raw_dir)
    cleaned, cleaning_log = clean_appointments(tables)

    noshow = build_noshow_dataset(cleaned)
    boundaries = chronological_split_boundaries(noshow["appointment_date"])
    noshow["split"] = assign_split(noshow["appointment_date"], boundaries)
    demand = build_demand_dataset(cleaned, tables["doctor_schedules"], tables["branches"], tables["departments"])

    artifacts = {
        "tables": tables, "quality": quality, "cleaned": cleaned, "cleaning_log": cleaning_log,
        "noshow": noshow, "noshow_boundaries": boundaries, "demand": demand,
        "noshow_split_summary": split_summary(noshow, "appointment_date", NOSHOW_TARGET),
        "demand_split_summary": split_summary(demand[demand["series_level"] == "total"], "date"),
    }
    artifacts["validation"] = run_validations(tables, cleaned, noshow, demand, boundaries)
    if export:
        finalize_and_export(artifacts, fingerprints_before, raw_dir, output_dir, docs_dir)
    return artifacts


def finalize_and_export(artifacts: dict, fingerprints_before: dict, raw_dir: Path = RAW_DIR,
                        output_dir: Path = OUTPUT_DIR, docs_dir: Path = DOCS_DIR) -> dict:
    """Build the data dictionary, confirm raw data is unchanged, export datasets and generated docs.
    Shared by run_pipeline() and the Module 3 notebook so both produce identical outputs."""
    artifacts["dictionary"] = build_data_dictionary({"cleaned_appointments": artifacts["cleaned"],
                                                     "noshow_modeling_dataset": artifacts["noshow"],
                                                     "demand_forecasting_dataset": artifacts["demand"]})
    artifacts["raw_unchanged"] = file_fingerprints(raw_dir) == fingerprints_before
    _check(artifacts["validation"], "raw", "raw data files unchanged (SHA-256)", artifacts["raw_unchanged"])
    artifacts["files"] = export_outputs(artifacts, output_dir)
    artifacts["outputs_summary"] = json.loads((output_dir / "validation_results.json").read_text())["outputs"]
    artifacts["docs"] = write_generated_docs(artifacts, docs_dir)
    # Final guarantee: exporting must not have touched raw data either.
    assert file_fingerprints(raw_dir) == fingerprints_before, "Raw data was modified!"
    return artifacts


def main() -> int:
    artifacts = run_pipeline()
    v = artifacts["validation"]
    failed = [r for r in v if not r["passed"]]
    print("MedInsight Analytics - Module 3 pipeline")
    print(f"  cleaned_appointments:    {artifacts['cleaned'].shape}")
    print(f"  noshow_modeling_dataset: {artifacts['noshow'].shape}")
    print(f"  demand_forecasting:      {artifacts['demand'].shape}")
    print(artifacts["noshow_split_summary"].to_string(index=False))
    print(f"  checks passed: {len(v) - len(failed)}/{len(v)}; raw data unchanged: {artifacts['raw_unchanged']}")
    for r in failed:
        print(f"  FAIL [{r['category']}] {r['check']}: {r['detail']}")
    print(f"  outputs: {OUTPUT_DIR}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
