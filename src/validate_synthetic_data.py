"""Independent validation of the Module 1 synthetic hospital dataset.

Reads the CSVs in data/raw/synthetic/ (read-only) and checks keys, relationships,
date logic, schedule validity, payments and satisfaction against the rules that
01_data_generation.ipynb is meant to guarantee.

Usage (from the project root):
    venv/bin/python src/validate_synthetic_data.py [path/to/synthetic_dir]

Exits with status 1 if any check fails. Other modules can call
`run_checks(synthetic_dir)` to get the results as a list without printing.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = PROJECT_ROOT / "data" / "raw" / "synthetic"
EXPECTED_APPOINTMENTS = 100_000

results: list[tuple[str, bool, str]] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    results.append((name, bool(condition), detail))


def to_minutes(series: pd.Series) -> pd.Series:
    """Convert 'HH:MM' strings to minutes after midnight (NaN stays NaN)."""
    parts = series.str.split(":", expand=True)
    return parts[0].astype(float) * 60 + parts[1].astype(float)


def run_checks(synthetic_dir: Path = DEFAULT_DIR) -> list[tuple[str, bool, str]]:
    """Run every check and return (name, passed, detail) tuples. Read-only."""
    results.clear()
    read = lambda name: pd.read_csv(synthetic_dir / f"{name}.csv")
    appts = read("appointments")
    patients = read("patients")
    doctors = read("doctors")
    branches = read("branches")
    departments = read("departments")
    schedules = read("doctor_schedules")
    payments = read("payments")
    satisfaction = read("satisfaction")
    capacity = read("capacity_audit")

    for df, cols in [(appts, ["appointment_date", "booked_date"]),
                     (schedules, ["appointment_date"]),
                     (patients, ["created_date"])]:
        for c in cols:
            df[c] = pd.to_datetime(df[c])

    # ---------------------------------------------------------------- volume
    check("appointments row count == 100,000", len(appts) == EXPECTED_APPOINTMENTS, f"{len(appts):,}")
    for name, df in {"patients": patients, "doctors": doctors, "branches": branches,
                     "departments": departments, "doctor_schedules": schedules,
                     "payments": payments, "satisfaction": satisfaction}.items():
        check(f"{name} is non-empty", len(df) > 0, f"{len(df):,} rows")

    # ---------------------------------------------------------- primary keys
    for name, df, key in [("appointments", appts, "appointment_id"), ("patients", patients, "patient_id"),
                          ("doctors", doctors, "doctor_id"), ("branches", branches, "branch_id"),
                          ("departments", departments, "department_id"), ("payments", payments, "payment_id"),
                          ("satisfaction", satisfaction, "satisfaction_id")]:
        check(f"PK unique & non-null: {name}.{key}", df[key].notna().all() and df[key].is_unique)
    check("PK unique: doctor_schedules (doctor_id, date, minute)",
          not schedules.duplicated(["doctor_id", "appointment_date", "scheduled_minute"]).any())

    # ---------------------------------------------------------- foreign keys
    fks = [
        (appts, "patient_id", patients, "patient_id"), (appts, "doctor_id", doctors, "doctor_id"),
        (appts, "branch_id", branches, "branch_id"), (appts, "department_id", departments, "department_id"),
        (doctors, "branch_id", branches, "branch_id"), (doctors, "department_id", departments, "department_id"),
        (patients, "home_branch_id", branches, "branch_id"), (schedules, "doctor_id", doctors, "doctor_id"),
        (payments, "appointment_id", appts, "appointment_id"), (payments, "patient_id", patients, "patient_id"),
        (satisfaction, "appointment_id", appts, "appointment_id"),
        (satisfaction, "patient_id", patients, "patient_id"),
    ]
    for child, ck, parent, pk in fks:
        bad = (~child[ck].isin(parent[pk])).sum()
        check(f"FK {ck} -> {pk} valid", bad == 0, f"{bad} orphans")

    doc = appts.merge(doctors[["doctor_id", "branch_id", "department_id"]], on="doctor_id", suffixes=("", "_doc"))
    check("appointment branch/department match the doctor's",
          (doc.branch_id.eq(doc.branch_id_doc) & doc.department_id.eq(doc.department_id_doc)).all())
    sched_doc = schedules.merge(doctors[["doctor_id", "branch_id", "department_id"]], on="doctor_id", suffixes=("", "_doc"))
    check("schedule branch/department match the doctor's",
          (sched_doc.branch_id.eq(sched_doc.branch_id_doc) & sched_doc.department_id.eq(sched_doc.department_id_doc)).all())

    # ------------------------------------------------------------ date logic
    check("booked_date <= appointment_date", (appts.booked_date <= appts.appointment_date).all())
    check("lead_time_days == appointment_date - booked_date",
          (appts.appointment_date - appts.booked_date).dt.days.eq(appts.lead_time_days).all())
    check("appointment dates within 2025",
          appts.appointment_date.between("2025-01-01", "2025-12-31").all(),
          f"{appts.appointment_date.min().date()} .. {appts.appointment_date.max().date()}")
    check("no Sunday appointments", (appts.appointment_date.dt.day_of_week != 6).all())
    check("weekday_name consistent with date", appts.appointment_date.dt.day_name().eq(appts.weekday_name).all())
    check("month consistent with date", appts.appointment_date.dt.month.eq(appts.month).all())
    expected_day_type = np.where(appts.appointment_date.dt.day_of_week == 5, "Saturday", "Weekday")
    check("day_type consistent with date", (appts.day_type.to_numpy() == expected_day_type).all(),
          f"values: {sorted(appts.day_type.unique())}")
    first_booking = appts.groupby("patient_id").booked_date.min()
    reg = patients.set_index("patient_id").created_date.reindex(first_booking.index)
    check("patient registered on/before first booking", (reg <= first_booking).all())

    # ------------------------------------------- status-specific missingness
    check("status values valid", appts.status.isin(["Completed", "No Show", "Cancelled"]).all(),
          str(appts.status.value_counts().to_dict()))
    op_cols = ["arrival_time", "arrival_deviation_minutes", "consultation_start_time", "consultation_end_time",
               "waiting_time_minutes", "consultation_duration_minutes"]
    completed = appts.status.eq("Completed")
    check("completed visits have all operational fields", appts.loc[completed, op_cols].notna().all().all())
    check("cancelled/no-show visits have no operational fields", appts.loc[~completed, op_cols].isna().all().all())

    # ---------------------------------------------- timing / queue arithmetic
    c = appts.loc[completed].copy()
    sched_m, arr_m = to_minutes(c.scheduled_time), to_minutes(c.arrival_time)
    start_m, end_m = to_minutes(c.consultation_start_time), to_minutes(c.consultation_end_time)
    check("arrival = scheduled + deviation", (arr_m - sched_m).eq(c.arrival_deviation_minutes).all())
    check("waiting = start - arrival", (start_m - arr_m).eq(c.waiting_time_minutes).all())
    check("waiting >= 0", (c.waiting_time_minutes >= 0).all())
    check("end = start + duration", (end_m - start_m).eq(c.consultation_duration_minutes).all())
    c["start_m"], c["end_m"] = start_m, end_m
    c = c.sort_values(["doctor_id", "appointment_date", "start_m"])
    prev_end = c.groupby(["doctor_id", "appointment_date"]).end_m.shift()
    overlaps = (c.start_m < prev_end).sum()
    check("no overlapping consultations per doctor-day", overlaps == 0, f"{overlaps} overlaps")

    # --------------------------------------------------- schedule & slot use
    slot_keys = ["doctor_id", "appointment_date", "scheduled_time"]
    check("no doctor double-booked in a slot", not appts.duplicated(slot_keys).any())
    matched = appts[slot_keys].merge(schedules[slot_keys], on=slot_keys, how="left", indicator=True)
    check("every appointment uses an existing schedule slot", matched._merge.eq("both").all(),
          f"{(matched._merge != 'both').sum()} unmatched")
    check("no Sunday schedule slots", (schedules.appointment_date.dt.day_of_week != 6).all())
    check("schedule times on 30-minute grid", (schedules.scheduled_minute % 30 == 0).all())
    check("schedule_time text matches scheduled_minute",
          to_minutes(schedules.scheduled_time).eq(schedules.scheduled_minute).all())
    used = appts.groupby(["branch_id", "department_id"]).size().rename("booked")
    cap = capacity.set_index(["branch_id", "department_id"]).join(used)
    check("capacity_audit planned == booked per branch-department", cap.planned_appointments.eq(cap.booked).all())
    slots = schedules.groupby(["branch_id", "department_id"]).size()
    check("capacity_audit available_slots == schedule rows", cap.available_slots.eq(slots.reindex(cap.index)).all())

    # --------------------------------------------------------------- payments
    pay = payments.merge(appts[["appointment_id", "status", "patient_id", "branch_id", "department_id"]],
                         on="appointment_id", suffixes=("", "_appt"))
    check("one payment per appointment", payments.appointment_id.is_unique)
    check("payments only for completed appointments", pay.status.eq("Completed").all())
    check("every completed appointment has a payment",
          set(appts.loc[completed, "appointment_id"]) == set(payments.appointment_id))
    check("payment patient/branch/department match appointment",
          (pay.patient_id.eq(pay.patient_id_appt) & pay.branch_id.eq(pay.branch_id_appt)
           & pay.department_id.eq(pay.department_id_appt)).all())
    paid = payments.payment_status.eq("Paid")
    check("Paid => collected == billed", payments.loc[paid, "amount_collected_lkr"].eq(payments.loc[paid, "billed_amount_lkr"]).all())
    check("Pending => collected == 0", payments.loc[~paid, "amount_collected_lkr"].eq(0).all())
    tariff = payments.merge(departments[["department_id", "tariff_min_lkr", "tariff_max_lkr"]], on="department_id")
    check("billed amount within department tariff range",
          tariff.billed_amount_lkr.between(tariff.tariff_min_lkr, tariff.tariff_max_lkr).all())
    ins = payments.merge(patients[["patient_id", "insurance_type"]], on="patient_id")
    selfpay_claims = (ins.payment_method.eq("Insurance claim") & ins.insurance_type.eq("Self-pay")).sum()
    check("no 'Insurance claim' payments by Self-pay patients", selfpay_claims == 0,
          f"{selfpay_claims:,} of {len(ins):,} payments")

    # ----------------------------------------------------------- satisfaction
    sat = satisfaction.merge(appts[["appointment_id", "status", "patient_id", "branch_id", "department_id"]],
                             on="appointment_id", suffixes=("", "_appt"))
    check("at most one survey per appointment", satisfaction.appointment_id.is_unique)
    check("surveys only for completed appointments", sat.status.eq("Completed").all())
    check("survey patient/branch/department match appointment",
          (sat.patient_id.eq(sat.patient_id_appt) & sat.branch_id.eq(sat.branch_id_appt)
           & sat.department_id.eq(sat.department_id_appt)).all())
    check("satisfaction_score in 1..5", satisfaction.satisfaction_score.between(1, 5).all())
    rate = len(satisfaction) / completed.sum() * 100
    check("survey response rate is a subset (20-60%)", 20 <= rate <= 60, f"{rate:.2f}%")

    # ------------------------------------------------------------ provenance
    for name, df in {"appointments": appts, "patients": patients, "doctors": doctors, "payments": payments,
                     "satisfaction": satisfaction, "doctor_schedules": schedules}.items():
        check(f"{name} labelled SYNTHETIC_SIMULATION", df.data_provenance.eq("SYNTHETIC_SIMULATION").all())

    return list(results)


def main(synthetic_dir: Path) -> int:
    results = run_checks(synthetic_dir)
    width = max(len(n) for n, _, _ in results)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name:<{width}}  {detail}")
    failed = [n for n, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DIR
    sys.exit(main(target))
