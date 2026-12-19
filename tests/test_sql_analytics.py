"""Module 7 tests: SQL business analytics (src/sql_analytics.py and sql/).

Run from the project root:
    python -m unittest discover -s tests -p test_sql_analytics.py -v

Read-only for project files. Every run writes only to temporary folders. Tests that need broken data or
broken SQL change a temporary copy, never data/raw/ or sql/.

Expected values are calculated independently, in plain Python, from the raw CSV text (csv + Decimal), with
no SQL, no DuckDB and no star schema. They are never taken from the SQL output itself. The headline
figures are also written out literally below, so a change to either side is caught.

Areas covered (one test class each):
   1 source integrity and file-access restriction     7 revenue and estimated no-show billing
   2 star-schema grains, keys and dim_date            8 monthly trends (incl. survey response rate)
   3 data-quality checks and run order                9 double-counting detection
   4 overall KPIs                                    10 export format, determinism, all-or-nothing publication
   5 branch, department, doctor and matrix tables    11 raw data and project-file safety
   6 no-show factors and lead time
"""

from __future__ import annotations

import csv
import json
import shutil
import tempfile
import unittest
from collections import Counter, defaultdict
from datetime import date, time
from decimal import ROUND_HALF_UP, Decimal, localcontext
from pathlib import Path
from unittest import mock

import duckdb

from helpers import PROJECT_ROOT, REAL_DIR, SYNTHETIC_DIR, TemporaryDirectoryMixin, sha256_file
import sql_analytics as sa  # noqa: E402  (src/ is added to the import path by helpers)

# Headline figures, written out literally (approved in Steps 7.3-7.5).
HEADLINE = {
    "bookings": 100_000, "completed": 86_887, "no_shows": 7_722, "cancellations": 5_391,
    "available_slots": 218_624, "operating_days": 308, "unique_patients": 22_195,
    "billed": Decimal("406020084.02"), "collected": Decimal("381391850.91"),
    "estimate": Decimal("36040512.56"), "estimate_department_rows": Decimal("36040512.55"),
    "survey_responses": 29_704,
}
EXPECTED_OUTPUTS = {
    "overall_kpis.csv": 28, "branch_performance.csv": 4, "department_performance.csv": 8,
    "branch_department_matrix.csv": 32, "doctor_utilisation.csv": 49, "department_utilisation.csv": 8,
    "no_show_by_factor.csv": 46, "lead_time_bands.csv": 4, "lead_time_by_department.csv": 8,
    "revenue_breakdown.csv": 20, "estimated_noshow_billing_by_dept.csv": 8, "monthly_trends.csv": 12,
}
ALL_FILES = sorted([*EXPECTED_OUTPUTS, "data_quality_checks.csv", "sql_run_summary.json"])
NOTE = "Descriptive association in synthetic data; not causal"
# English names written out: DuckDB's dayname() is always English, whereas calendar.day_name follows the
# process locale (it would give 'Montag' under a German locale).
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# ------------------------------------------------------------------------------------ number helpers
Q2 = Decimal("0.01")


def q2(x) -> Decimal:
    return Decimal(x).quantize(Q2, rounding=ROUND_HALF_UP)


def div(a, b):
    with localcontext() as ctx:
        ctx.prec = 50
        return Decimal(a) / Decimal(b)


def pct(n, d):
    return None if not d else q2(div(Decimal(100) * Decimal(n), d))


def mean(values):
    values = list(values)
    return q2(div(sum(values, Decimal(0)), len(values))) if values else None


def quantile_cont(values, q):
    v = sorted(values)
    pos = div((len(v) - 1) * Decimal(q), 1)
    lo = int(pos)
    hi = min(lo + 1, len(v) - 1)
    return q2(Decimal(v[lo]) + (Decimal(v[hi]) - Decimal(v[lo])) * (pos - lo))


def fmt(x) -> str:
    """How a value must appear in the exported CSV."""
    if x is None:
        return ""
    if isinstance(x, Decimal):
        return format(x, "f")
    return str(x)


def read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def group(rows, key):
    out = defaultdict(list)
    for r in rows:
        out[key(r)].append(r)
    return out


def status_counts(rows) -> dict:
    c = Counter(r["status"] for r in rows)
    return {"bookings": len(rows), "completed": c["Completed"], "no_shows": c["No Show"],
            "cancellations": c["Cancelled"]}


# ----------------------------------------------------------------------- independent expected values
def independent_expected(raw: Path = SYNTHETIC_DIR) -> dict:
    """{output file: {row key: {column: expected CSV text}}}, from the raw CSVs only."""
    A = read_csv(raw / "appointments.csv")
    P = read_csv(raw / "payments.csv")
    S = read_csv(raw / "satisfaction.csv")
    SL = read_csv(raw / "doctor_schedules.csv")
    pat = {r["patient_id"]: r for r in read_csv(raw / "patients.csv")}
    doc = {r["doctor_id"]: r for r in read_csv(raw / "doctors.csv")}
    br = {r["branch_id"]: r for r in read_csv(raw / "branches.csv")}
    dep = {r["department_id"]: r for r in read_csv(raw / "departments.csv")}
    appt = {a["appointment_id"]: a for a in A}
    for p in P:
        p["b"], p["c"] = Decimal(p["billed_amount_lkr"]), Decimal(p["amount_collected_lkr"])
    minutes = lambda rows, col: [Decimal(a[col]) for a in rows if a["status"] == "Completed"]
    exp: dict[str, dict] = {}
    total = status_counts(A)

    # 01 overall KPIs
    bills = {d: (sum((p["b"] for p in g), Decimal(0)), len(g)) for d, g in group(P, lambda p: p["department_id"]).items()}
    ns_by_dep = Counter(a["department_id"] for a in A if a["status"] == "No Show")
    dept_estimate = {d: div(ns_by_dep[d] * bills[d][0], bills[d][1]) for d in dep}
    billed, collected = sum((p["b"] for p in P), Decimal(0)), sum((p["c"] for p in P), Decimal(0))
    days = len({s["appointment_date"] for s in SL})
    consult = sum(minutes(A, "consultation_duration_minutes"), Decimal(0))
    k = {"K01": total["bookings"], "K02": total["completed"], "K03": total["no_shows"], "K04": total["cancellations"],
         "K05": pct(total["completed"], len(A)), "K06": pct(total["no_shows"], len(A)),
         "K07": pct(total["cancellations"], len(A)),
         "K08": pct(total["no_shows"], total["completed"] + total["no_shows"]),
         "K09": len({a["patient_id"] for a in A}), "K10": days, "K11": q2(div(len(A), days)),
         "K12": mean(Decimal(a["lead_time_days"]) for a in A),
         "K13": mean(minutes(A, "waiting_time_minutes")), "K14": mean(minutes(A, "consultation_duration_minutes")),
         "K15": len(SL), "K16": pct(len(A), len(SL)), "K17": pct(total["completed"], len(SL)),
         "K18": q2(div(100 * consult, 30 * len(SL))), "K19": total["no_shows"] + total["cancellations"],
         "K20": billed, "K21": collected, "K22": billed - collected, "K23": q2(div(100 * collected, billed)),
         "K24": q2(div(billed, len(P))), "K25": q2(sum(dept_estimate.values(), Decimal(0))), "K26": len(S),
         "K27": pct(len(S), total["completed"]), "K28": mean(Decimal(s["satisfaction_score"]) for s in S)}
    exp["overall_kpis.csv"] = {kid: {"value": fmt(q2(v))} for kid, v in k.items()}

    # 02 branch performance
    a_b, p_b, s_b = group(A, lambda a: a["branch_id"]), group(P, lambda p: p["branch_id"]), group(S, lambda s: s["branch_id"])
    sl_b = Counter(s["branch_id"] for s in SL)
    rows = {}
    for b in br:
        c, pb, sb = status_counts(a_b[b]), p_b[b], s_b[b]
        bb, cc = sum((p["b"] for p in pb), Decimal(0)), sum((p["c"] for p in pb), Decimal(0))
        rows[b] = {**{x: fmt(c[x]) for x in c}, "branch_name": br[b]["branch_name"],
                   "share_of_bookings_pct": fmt(pct(c["bookings"], len(A))),
                   "completion_rate_pct": fmt(pct(c["completed"], c["bookings"])),
                   "no_show_rate_pct": fmt(pct(c["no_shows"], c["bookings"])),
                   "cancellation_rate_pct": fmt(pct(c["cancellations"], c["bookings"])),
                   "no_show_rate_attended_basis_pct": fmt(pct(c["no_shows"], c["completed"] + c["no_shows"])),
                   "avg_waiting_minutes": fmt(mean(minutes(a_b[b], "waiting_time_minutes"))),
                   "avg_consultation_minutes": fmt(mean(minutes(a_b[b], "consultation_duration_minutes"))),
                   "available_slots": fmt(sl_b[b]), "booking_utilisation_pct": fmt(pct(c["bookings"], sl_b[b])),
                   "attended_utilisation_pct": fmt(pct(c["completed"], sl_b[b])),
                   "billed_lkr": fmt(q2(bb)), "collected_lkr": fmt(q2(cc)), "pending_billed_lkr": fmt(q2(bb - cc)),
                   "collection_rate_pct": fmt(q2(div(100 * cc, bb))), "survey_responses": fmt(len(sb)),
                   "survey_response_rate_pct": fmt(pct(len(sb), c["completed"])),
                   "avg_satisfaction_respondents": fmt(mean(Decimal(s["satisfaction_score"]) for s in sb))}
    ranked = sorted(br, key=lambda b: -len(a_b[b]))
    for i, b in enumerate(ranked, start=1):
        rows[b]["rank_by_bookings"] = str(i)
    exp["branch_performance.csv"] = rows

    # 03 department performance and branch x department matrix
    a_d, p_d = group(A, lambda a: a["department_id"]), group(P, lambda p: p["department_id"])
    sl_d = group(SL, lambda s: s["department_id"])
    rows = {}
    for d in dep:
        c, sl = status_counts(a_d[d]), sl_d[d]
        od = len({s["appointment_date"] for s in sl})
        std = int(dep[d]["standard_duration_min"])
        avg_c = div(sum(minutes(a_d[d], "consultation_duration_minutes"), Decimal(0)), c["completed"])
        dbill = sum((p["b"] for p in p_d[d]), Decimal(0))
        rows[d] = {"department_name": dep[d]["department_name"], **{x: fmt(c[x]) for x in c},
                   "share_of_bookings_pct": fmt(pct(c["bookings"], len(A))), "operating_days": fmt(od),
                   "bookings_per_operating_day": fmt(q2(div(c["bookings"], od))),
                   "no_show_rate_pct": fmt(pct(c["no_shows"], c["bookings"])), "standard_duration_min": fmt(std),
                   "avg_consultation_minutes": fmt(q2(avg_c)), "consultation_vs_standard_minutes": fmt(q2(avg_c - std)),
                   "available_slots": fmt(len(sl)), "booking_utilisation_pct": fmt(pct(c["bookings"], len(sl))),
                   "billed_lkr": fmt(q2(dbill)), "avg_bill_per_completed_visit_lkr": fmt(q2(div(dbill, len(p_d[d]))))}
    exp["department_performance.csv"] = rows
    a_bd = group(A, lambda a: (a["branch_id"], a["department_id"]))
    sl_bd = Counter((s["branch_id"], s["department_id"]) for s in SL)
    exp["branch_department_matrix.csv"] = {
        (b, d): {"bookings": fmt(len(a_bd[(b, d)])), "available_slots": fmt(sl_bd[(b, d)]),
                 "no_show_rate_pct": fmt(pct(status_counts(a_bd[(b, d)])["no_shows"], len(a_bd[(b, d)]))),
                 "booking_utilisation_pct": fmt(pct(len(a_bd[(b, d)]), sl_bd[(b, d)])),
                 "share_of_branch_bookings_pct": fmt(pct(len(a_bd[(b, d)]), len(a_b[b]))),
                 "share_of_department_bookings_pct": fmt(pct(len(a_bd[(b, d)]), len(a_d[d])))}
        for b in br for d in dep}

    # 04 doctor and department utilisation (pooled, never averaged)
    a_doc, sl_doc = group(A, lambda a: a["doctor_id"]), group(SL, lambda s: s["doctor_id"])

    def utilisation(arows, slots):
        c = status_counts(arows)
        cm = sum(minutes(arows, "consultation_duration_minutes"), Decimal(0))
        return {"booking_utilisation_pct": fmt(pct(c["bookings"], len(slots))),
                "attended_utilisation_pct": fmt(pct(c["completed"], len(slots))),
                "clinical_time_utilisation_pct": fmt(q2(div(100 * cm, 30 * len(slots)))),
                "available_slots": fmt(len(slots))}

    exp["doctor_utilisation.csv"] = {
        d: {**utilisation(a_doc[d], sl_doc[d]), "booked": fmt(len(a_doc[d])),
            "completed": fmt(status_counts(a_doc[d])["completed"]),
            "working_days": fmt(len({s["appointment_date"] for s in sl_doc[d]})),
            "completed_per_working_day": fmt(q2(div(status_counts(a_doc[d])["completed"],
                                                     len({s["appointment_date"] for s in sl_doc[d]})))),
            "no_show_rate_pct": fmt(pct(status_counts(a_doc[d])["no_shows"], len(a_doc[d])))}
        for d in doc}
    exp["department_utilisation.csv"] = {
        d: {**utilisation(a_d[d], sl_d[d]), "doctors_with_slots": fmt(len({s["doctor_id"] for s in sl_d[d]}))}
        for d in dep}

    # 05 no-show by factor
    def exp_band(years):
        y = int(years)
        return "0-4 years" if y <= 4 else "5-9 years" if y <= 9 else "10-14 years" if y <= 14 else "15+ years"

    first = {}
    for a in sorted(A, key=lambda a: (a["appointment_date"], a["scheduled_time"], a["appointment_id"])):
        first.setdefault(a["patient_id"], a["appointment_id"])
    factors = {
        "Branch": lambda a: br[a["branch_id"]]["branch_name"],
        "Department": lambda a: dep[a["department_id"]]["department_name"],
        "Weekday": lambda a: WEEKDAYS[date.fromisoformat(a["appointment_date"]).weekday()],
        "Appointment hour": lambda a: a["scheduled_time"][:2] + ":00",
        "Patient age band": lambda a: pat[a["patient_id"]]["age_band"],
        "Gender": lambda a: pat[a["patient_id"]]["gender"],
        "Insurance type": lambda a: pat[a["patient_id"]]["insurance_type"],
        "SMS reminder sent (descriptive)": lambda a: "Yes" if a["sms_reminder_sent"] == "True" else "No",
        "Booked at home branch": lambda a: "Yes" if a["branch_id"] == pat[a["patient_id"]]["home_branch_id"] else "No",
        "Appointment sequence in 2025": lambda a: ("First" if first[a["patient_id"]] == a["appointment_id"] else "Repeat")
                                                   + " appointment in 2025 (by appointment date)",
        "Doctor experience band": lambda a: exp_band(doc[a["doctor_id"]]["years_experience"]),
    }
    rows = {}
    for factor, key in factors.items():
        for cat, g in group(A, key).items():
            c = status_counts(g)
            rows[(factor, cat)] = {**{x: fmt(c[x]) for x in c},
                                   "no_show_rate_pct": fmt(pct(c["no_shows"], c["bookings"])),
                                   "cancellation_rate_pct": fmt(pct(c["cancellations"], c["bookings"])),
                                   "no_show_rate_attended_basis_pct": fmt(pct(c["no_shows"], c["completed"] + c["no_shows"])),
                                   "note": NOTE}
    exp["no_show_by_factor.csv"] = rows

    # 06 lead time
    def band(days_):
        d = int(days_)
        return "Same day" if d == 0 else "1-7 days" if d <= 7 else "8-30 days" if d <= 30 else "31-90 days"

    rows = {}
    for name, g in group(A, lambda a: band(a["lead_time_days"])).items():
        c, lead = status_counts(g), [int(a["lead_time_days"]) for a in g]
        rows[name] = {**{x: fmt(c[x]) for x in c}, "min_lead_days": fmt(min(lead)), "max_lead_days": fmt(max(lead)),
                      "avg_lead_days": fmt(mean(Decimal(x) for x in lead)),
                      "share_of_bookings_pct": fmt(pct(len(g), len(A))),
                      "no_show_rate_pct": fmt(pct(c["no_shows"], len(g))),
                      "cancellation_rate_pct": fmt(pct(c["cancellations"], len(g)))}
    exp["lead_time_bands.csv"] = rows
    rows = {}
    for d in dep:
        lead = [int(a["lead_time_days"]) for a in a_d[d]]
        rows[d] = {"bookings": fmt(len(lead)), "avg_lead_days": fmt(mean(Decimal(x) for x in lead)),
                   "median_lead_days": fmt(quantile_cont(lead, "0.5")), "p90_lead_days": fmt(quantile_cont(lead, "0.9")),
                   "same_day_share_pct": fmt(pct(sum(x == 0 for x in lead), len(lead))),
                   "lead_31_90_days_share_pct": fmt(pct(sum(x >= 31 for x in lead), len(lead)))}
    exp["lead_time_by_department.csv"] = rows

    # 07 revenue breakdown and estimated no-show billing
    dims = {"Branch": lambda p: br[p["branch_id"]]["branch_name"],
            "Department": lambda p: dep[p["department_id"]]["department_name"],
            "Payment method": lambda p: p["payment_method"],
            "Patient insurance type (patient record)": lambda p: pat[p["patient_id"]]["insurance_type"],
            "Payment status": lambda p: p["payment_status"]}
    rows = {}
    for dim, key in dims.items():
        for cat, g in group(P, key).items():
            bb, cc = sum((p["b"] for p in g), Decimal(0)), sum((p["c"] for p in g), Decimal(0))
            rows[(dim, cat)] = {"completed_visits": fmt(len(g)), "billed_lkr": fmt(q2(bb)), "collected_lkr": fmt(q2(cc)),
                                "pending_billed_lkr": fmt(q2(bb - cc)), "collection_rate_pct": fmt(q2(div(100 * cc, bb))),
                                "share_of_billed_pct": fmt(q2(div(100 * bb, billed))),
                                "avg_bill_per_visit_lkr": fmt(q2(div(bb, len(g))))}
    exp["revenue_breakdown.csv"] = rows
    exp["estimated_noshow_billing_by_dept.csv"] = {
        d: {"no_shows": fmt(ns_by_dep[d]), "completed_visits": fmt(bills[d][1]),
            "avg_bill_per_completed_visit_lkr": fmt(q2(div(bills[d][0], bills[d][1]))),
            "estimated_potential_billing_lkr": fmt(q2(dept_estimate[d]))} for d in dep}

    # 08 monthly trends
    month = lambda d: d[:7] + "-01"
    a_m = group(A, lambda a: month(a["appointment_date"]))
    sl_m = group(SL, lambda s: month(s["appointment_date"]))
    p_m = group(P, lambda p: month(appt[p["appointment_id"]]["appointment_date"]))
    s_m = group(S, lambda s: month(appt[s["appointment_id"]]["appointment_date"]))
    rows, prev, ytd, ytd_billed, history = {}, None, 0, Decimal(0), []
    for m in sorted(a_m):
        c = status_counts(a_m[m])
        mb = sum((p["b"] for p in p_m[m]), Decimal(0))
        od = len({s["appointment_date"] for s in sl_m[m]})
        ytd, ytd_billed = ytd + c["bookings"], ytd_billed + mb
        history.append(c["bookings"])
        rows[m] = {**{x: fmt(c[x]) for x in c}, "operating_days": fmt(od),
                   "bookings_per_operating_day": fmt(q2(div(c["bookings"], od))),
                   "no_show_rate_pct": fmt(pct(c["no_shows"], c["bookings"])),
                   "available_slots": fmt(len(sl_m[m])), "booking_utilisation_pct": fmt(pct(c["bookings"], len(sl_m[m]))),
                   "billed_lkr": fmt(q2(mb)), "survey_responses": fmt(len(s_m[m])),
                   "survey_response_rate_pct": fmt(pct(len(s_m[m]), c["completed"])),
                   "avg_satisfaction_respondents": fmt(mean(Decimal(s["satisfaction_score"]) for s in s_m[m])),
                   "bookings_change_vs_previous_month": fmt(None if prev is None else c["bookings"] - prev),
                   "bookings_change_vs_previous_month_pct": fmt(None if prev is None else pct(c["bookings"] - prev, prev)),
                   "bookings_year_to_date": fmt(ytd), "billed_year_to_date_lkr": fmt(q2(ytd_billed)),
                   "bookings_3_month_moving_avg": fmt(q2(div(sum(history[-3:]), 3)) if len(history) >= 3 else None)}
        prev = c["bookings"]
    exp["monthly_trends.csv"] = rows
    return exp


ROW_KEYS = {
    "overall_kpis.csv": lambda r: r["kpi_id"],
    "branch_performance.csv": lambda r: r["branch_id"],
    "department_performance.csv": lambda r: r["department_id"],
    "branch_department_matrix.csv": lambda r: (r["branch_id"], r["department_id"]),
    "doctor_utilisation.csv": lambda r: r["doctor_id"],
    "department_utilisation.csv": lambda r: r["department_id"],
    "no_show_by_factor.csv": lambda r: (r["factor"], r["category"]),
    "lead_time_bands.csv": lambda r: r["lead_time_band"],
    "lead_time_by_department.csv": lambda r: r["department_id"],
    "revenue_breakdown.csv": lambda r: (r["dimension"], r["category"]),
    "estimated_noshow_billing_by_dept.csv": lambda r: r["department_id"],
    "monthly_trends.csv": lambda r: r["month_start"],
}


def mismatches(actual: dict[str, list[dict]], expected: dict) -> list[str]:
    """Every expected cell that differs from (or is missing in) the actual outputs."""
    problems = []
    for name, exp_rows in expected.items():
        rows = {ROW_KEYS[name](r): r for r in actual.get(name, [])}
        if set(rows) != set(exp_rows):
            problems.append(f"{name}: row keys differ: {sorted(map(str, set(rows) ^ set(exp_rows)))[:5]}")
        for key, cols in exp_rows.items():
            for col, value in cols.items():
                got = rows.get(key, {}).get(col)
                if got != value:
                    problems.append(f"{name} {key} {col}: got {got!r}, expected {value!r}")
    return problems


def as_csv_text(value) -> str:
    """Test-local formatter: the text a value must have in the exported CSV (no production helpers)."""
    if value is None:
        return ""
    if isinstance(value, bool) or isinstance(value, float):
        raise AssertionError(f"unexpected {type(value).__name__} value in analysis output: {value!r}")
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, (int, str)):
        return str(value)
    raise AssertionError(f"unexpected value type in analysis output: {type(value).__name__}")


def analyses_as_text(result: dict) -> dict[str, list[dict]]:
    """run(export=False) results converted to CSV text with the test-local formatter."""
    prefix = "analysis_"
    return {view["view"][len(prefix):] + ".csv":
            [dict(zip(view["columns"], map(as_csv_text, row))) for row in view["rows"]]
            for view in result["analyses"]}


# --------------------------------------------------------------------------- shared run and helpers
SHARED: dict = {}


def tree_hashes(*folders: Path) -> dict[str, str]:
    return {str(p.relative_to(PROJECT_ROOT)): sha256_file(p)
            for folder in folders for p in sorted(folder.rglob("*")) if p.is_file()}


def setUpModule():
    SHARED["raw_before"] = tree_hashes(SYNTHETIC_DIR, REAL_DIR)
    SHARED["report_dir_existed"] = sa.REPORT_DIR.exists()
    tmp = tempfile.TemporaryDirectory(prefix="medinsight-test-")
    SHARED["tmp"] = tmp
    report_dir = Path(tmp.name) / "reports" / "sql"
    SHARED["result"] = sa.run(report_dir=report_dir, verbose=False)
    SHARED["report_dir"] = report_dir
    SHARED["outputs"] = {name: read_csv(report_dir / name) for name in EXPECTED_OUTPUTS}
    SHARED["expected"] = independent_expected()


def tearDownModule():
    SHARED["tmp"].cleanup()


def copy_raw(destination: Path) -> Path:
    """Full copy of the synthetic folder, SHA256SUMS included."""
    target = destination / "synthetic"
    shutil.copytree(SYNTHETIC_DIR, target)
    return target


def resign(raw: Path) -> None:
    """Rewrite SHA256SUMS in a temporary copy after it has been edited on purpose."""
    names = [line.split("  ", 1)[1] for line in (raw / "SHA256SUMS").read_text().splitlines()]
    (raw / "SHA256SUMS").write_text("".join(f"{sha256_file(raw / n)}  {n}\n" for n in names))


def edit_file(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise AssertionError(f"test setup: expected exactly one {old!r} in {path.name}")
    path.write_text(text.replace(old, new), encoding="utf-8")


def copy_sql(destination: Path) -> Path:
    target = destination / "sql"
    shutil.copytree(sa.SQL_DIR, target)
    return target


# =============================================================================================== tests
class Area01SourceIntegrityAndAccess(TemporaryDirectoryMixin, unittest.TestCase):
    def test_committed_files_match_sha256sums(self):
        hashes = sa.verify_sources()
        self.assertLessEqual({f"{t}.csv" for t in sa.SOURCE_TABLES}, set(hashes))
        for name, digest in hashes.items():
            self.assertEqual(sha256_file(SYNTHETIC_DIR / name), digest)

    def test_changed_file_is_rejected_before_any_sql_runs(self):
        raw = copy_raw(self.make_temp_dir())
        with open(raw / "branches.csv", "a", encoding="utf-8") as fh:
            fh.write("\n")
        with mock.patch.object(sa, "connect", wraps=sa.connect) as connect:
            with self.assertRaisesRegex(sa.DataQualityError, "do not match SHA256SUMS"):
                sa.run(raw_dir=raw, export=False, verbose=False)
        connect.assert_not_called()

    def test_missing_source_file_and_missing_checksum_file(self):
        raw = copy_raw(self.make_temp_dir())
        (raw / "satisfaction.csv").unlink()
        with self.assertRaisesRegex(sa.DataQualityError, "source file missing or unreadable"):
            sa.run(raw_dir=raw, export=False, verbose=False)
        (raw / "SHA256SUMS").unlink()
        with self.assertRaisesRegex(sa.DataQualityError, "checksum file not found"):
            sa.run(raw_dir=raw, export=False, verbose=False)

    def test_connection_reads_only_the_synthetic_folder(self):
        kaggle = REAL_DIR / "KaggleV2-May-2016.csv"
        processed = next((p for p in (PROJECT_ROOT / "data" / "processed").rglob("*.csv")), None)
        scratch = self.make_temp_dir()
        con = sa.connect()
        try:
            self.assertEqual(con.execute(f"SELECT count(*) FROM read_csv('{SYNTHETIC_DIR}/branches.csv')").fetchone()[0], 4)
            blocked = [f"SELECT * FROM read_csv('{kaggle}')",
                       f"SELECT * FROM read_csv('{SYNTHETIC_DIR}/../real/KaggleV2-May-2016.csv')",
                       f"COPY (SELECT 1) TO '{scratch}/out.csv'",
                       f"ATTACH '{scratch}/x.duckdb'",
                       "SET enable_external_access = true",
                       "SET allowed_directories = ['/']"]
            if processed is not None:
                blocked.append(f"SELECT * FROM read_csv('{processed}')")
            for sql in blocked:
                with self.subTest(sql=sql), self.assertRaises(duckdb.Error):
                    con.execute(sql).fetchall()
        finally:
            con.close()
        self.assertEqual(list(scratch.iterdir()), [])


class Area02StarSchema(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.con, _ = sa.build()

    @classmethod
    def tearDownClass(cls):
        cls.con.close()

    def q(self, sql):
        return self.con.execute(sql).fetchall()

    def test_row_counts_match_the_grains(self):
        counts = SHARED["result"]["row_counts"]
        self.assertEqual(counts["fact_appointment"], HEADLINE["bookings"])
        self.assertEqual(counts["fact_payment"], HEADLINE["completed"])
        self.assertEqual(counts["fact_satisfaction"], HEADLINE["survey_responses"])
        self.assertEqual(counts["fact_schedule_slot"], HEADLINE["available_slots"])
        self.assertEqual((counts["dim_date"], counts["dim_branch"], counts["dim_department"],
                          counts["dim_doctor"], counts["dim_patient"]), (365, 4, 8, 49, 25_000))

    def test_keys_are_unique_and_slots_link_to_at_most_one_booking(self):
        for table, key in [("fact_appointment", "appointment_id"), ("fact_payment", "appointment_id"),
                           ("fact_satisfaction", "appointment_id"),
                           ("fact_schedule_slot", "doctor_id, slot_date, slot_minute")]:
            with self.subTest(table=table):
                self.assertEqual(self.q(f"SELECT count(*) - count(DISTINCT ({key})) FROM {table}")[0][0], 0)
        self.assertEqual(self.q("""SELECT count(*) FROM (SELECT booked_appointment_id FROM fact_schedule_slot
                                   WHERE booked_appointment_id IS NOT NULL GROUP BY 1 HAVING count(*) > 1)""")[0][0], 0)
        self.assertEqual(self.q("SELECT count(*) FROM fact_schedule_slot WHERE is_booked = 1")[0][0], HEADLINE["bookings"])

    def test_payments_and_surveys_belong_only_to_completed_bookings(self):
        for table in ("fact_payment", "fact_satisfaction"):
            with self.subTest(table=table):
                self.assertEqual(self.q(f"""SELECT count(*) FROM {table} f JOIN fact_appointment a USING (appointment_id)
                                            WHERE a.is_completed = 0""")[0][0], 0)

    def test_dim_date_operating_days_and_iso_year(self):
        self.assertEqual(self.q("SELECT sum(is_operating_day) FROM dim_date")[0][0], HEADLINE["operating_days"])
        rows = self.q("""SELECT CAST(date_key AS VARCHAR), year, iso_year, iso_week FROM dim_date
                         WHERE date_key IN ('2025-01-01', '2025-12-28', '2025-12-29', '2025-12-31') ORDER BY 1""")
        self.assertEqual(rows, [("2025-01-01", 2025, 2025, 1), ("2025-12-28", 2025, 2025, 52),
                                ("2025-12-29", 2025, 2026, 1), ("2025-12-31", 2025, 2026, 1)])

    def test_money_columns_are_exact_decimals(self):
        types = dict(self.q("SELECT column_name, data_type FROM duckdb_columns() WHERE table_name = 'fact_payment'"))
        for col in ("billed_amount_lkr", "amount_collected_lkr", "pending_amount_lkr"):
            self.assertEqual(types[col], "DECIMAL(12,2)")


class Area03QualityChecks(TemporaryDirectoryMixin, unittest.TestCase):
    def test_all_67_checks_pass_and_are_reported(self):
        checks = SHARED["result"]["checks"]
        self.assertEqual(len(checks), 67)
        self.assertEqual(sorted(c["check_id"] for c in checks if c["layer"] == "source"), [f"S{i:02d}" for i in range(1, 53)])
        self.assertEqual(sorted(c["check_id"] for c in checks if c["layer"] == "model"), [f"M{i:02d}" for i in range(1, 16)])
        self.assertTrue(all(c["passed"] and c["violations"] == 0 for c in checks))
        dq = read_csv(SHARED["report_dir"] / "data_quality_checks.csv")
        self.assertEqual(len(dq), 67)

    def test_source_failure_is_named_and_stops_before_the_star_schema(self):
        raw = copy_raw(self.make_temp_dir())
        edit_file(raw / "payments.csv", "PAY0000001,APT0000001,", "PAY0000001,APT9999999,")   # orphan payment
        resign(raw)
        with mock.patch.object(sa, "run_sql_file", wraps=sa.run_sql_file) as spy:
            with self.assertRaises(sa.DataQualityError) as ctx:
                sa.run(raw_dir=raw, export=False, verbose=False)
        message = str(ctx.exception)
        self.assertIn("source check(s) failed", message)
        self.assertRegex(message, r"\n  S19 ")
        self.assertRegex(message, r"\n  S29 ")
        self.assertEqual([c.args[1] for c in spy.call_args_list], [sa.STAGING_FILE, sa.SOURCE_CHECKS_FILE])

    def test_model_failure_stops_before_any_analysis(self):
        sql = copy_sql(self.make_temp_dir())
        edit_file(sql / "01_schema" / "02_dimensions.sql", "CASE WHEN o.date_key IS NOT NULL THEN 1 ELSE 0 END",
                  "CASE WHEN o.date_key IS NOT NULL AND isodow(c.date_key) < 6 THEN 1 ELSE 0 END")
        with mock.patch.object(sa, "run_analyses", wraps=sa.run_analyses) as analyses:
            with self.assertRaisesRegex(sa.DataQualityError, r"model check\(s\) failed[\s\S]*\n  M03 "):
                sa.run(sql_dir=sql, export=False, verbose=False)
        analyses.assert_not_called()

    def test_connection_is_closed_on_success_and_failure(self):
        opened, real_connect = [], duckdb.connect

        def spy(*args, **kwargs):
            opened.append(real_connect(*args, **kwargs))
            return opened[-1]

        raw = copy_raw(self.make_temp_dir())
        edit_file(raw / "payments.csv", "PAY0000001,APT0000001,", "PAY0000001,APT9999999,")
        resign(raw)
        with mock.patch.object(sa.duckdb, "connect", side_effect=spy):
            with self.assertRaises(sa.DataQualityError):
                sa.run(raw_dir=raw, export=False, verbose=False)
            sa.run(export=False, verbose=False)
        self.assertEqual(len(opened), 2)
        for con in opened:
            with self.assertRaises(duckdb.ConnectionException):
                con.execute("SELECT 1")


class ExpectedValuesMixin:
    """Compares one exported file with the independent expected values."""

    def check_output(self, name: str):
        expected = {name: SHARED["expected"][name]}
        problems = mismatches(SHARED["outputs"], expected)
        self.assertEqual(problems, [], "\n".join(problems[:20]))


class Area04OverallKpis(ExpectedValuesMixin, unittest.TestCase):
    def kpi(self):
        return {r["kpi_id"]: r for r in SHARED["outputs"]["overall_kpis.csv"]}

    def test_every_kpi_matches_the_independent_calculation(self):
        self.check_output("overall_kpis.csv")

    def test_headline_figures_written_out(self):
        k = self.kpi()
        self.assertEqual(k["K01"]["value"], "100000.00")
        self.assertEqual(k["K03"]["value"], "7722.00")
        self.assertEqual(k["K04"]["value"], "5391.00")
        self.assertEqual(k["K09"]["value"], "22195.00")
        for kid, key in [("K01", "bookings"), ("K02", "completed"), ("K03", "no_shows"), ("K04", "cancellations"),
                         ("K09", "unique_patients"), ("K10", "operating_days"), ("K15", "available_slots"),
                         ("K26", "survey_responses")]:
            self.assertEqual(Decimal(k[kid]["value"]), HEADLINE[key], kid)
        self.assertEqual(Decimal(k["K20"]["value"]), HEADLINE["billed"])
        self.assertEqual(Decimal(k["K21"]["value"]), HEADLINE["collected"])
        self.assertEqual(k["K06"]["value"], "7.72")       # main no-show rate: all bookings
        self.assertEqual(k["K08"]["value"], "8.16")       # secondary: completed + no-shows
        self.assertEqual(k["K16"]["value"], "45.74")
        self.assertEqual(k["K20"]["value"], "406020084.02")
        self.assertEqual(k["K21"]["value"], "381391850.91")
        self.assertEqual(k["K22"]["value"], "24628233.11")
        self.assertEqual(k["K23"]["value"], "93.93")
        self.assertEqual(k["K25"]["value"], "36040512.56")
        self.assertEqual(k["K27"]["value"], "34.19")
        self.assertEqual(k["K28"]["value"], "4.38")

    def test_required_wording(self):
        k = self.kpi()
        self.assertIn("not confirmed lost revenue", k["K25"]["definition"])
        self.assertIn("LKR 0.01 less", k["K25"]["definition"])
        self.assertIn("not an overdue-receivables figure", k["K22"]["definition"])
        self.assertIn("assumption", k["K18"]["definition"])
        self.assertIn("30 minutes", k["K18"]["definition"])
        self.assertIn("response rate", k["K28"]["definition"])


class Area05BranchDepartmentDoctor(ExpectedValuesMixin, unittest.TestCase):
    def test_branch_performance(self):
        self.check_output("branch_performance.csv")

    def test_department_performance(self):
        self.check_output("department_performance.csv")

    def test_branch_department_matrix(self):
        self.check_output("branch_department_matrix.csv")

    def test_doctor_utilisation(self):
        self.check_output("doctor_utilisation.csv")

    def test_department_utilisation_is_pooled_not_averaged(self):
        self.check_output("department_utilisation.csv")

    def test_breakdowns_add_up_to_the_network_totals(self):
        out = SHARED["outputs"]
        for name, col, total in [("branch_performance.csv", "bookings", HEADLINE["bookings"]),
                                 ("branch_performance.csv", "available_slots", HEADLINE["available_slots"]),
                                 ("department_performance.csv", "no_shows", HEADLINE["no_shows"]),
                                 ("branch_department_matrix.csv", "bookings", HEADLINE["bookings"]),
                                 ("branch_department_matrix.csv", "available_slots", HEADLINE["available_slots"]),
                                 ("doctor_utilisation.csv", "booked", HEADLINE["bookings"]),
                                 ("doctor_utilisation.csv", "available_slots", HEADLINE["available_slots"]),
                                 ("department_utilisation.csv", "completed", HEADLINE["completed"])]:
            with self.subTest(file=name, column=col):
                self.assertEqual(sum(int(r[col]) for r in out[name]), total)
        self.assertEqual(sum(Decimal(r["billed_lkr"]) for r in out["branch_performance.csv"]), HEADLINE["billed"])
        self.assertEqual(sum(Decimal(r["collected_lkr"]) for r in out["branch_performance.csv"]), HEADLINE["collected"])


class Area06NoShowAndLeadTime(ExpectedValuesMixin, unittest.TestCase):
    def test_no_show_factors(self):
        self.check_output("no_show_by_factor.csv")

    def test_every_factor_adds_up_and_carries_the_note(self):
        rows = SHARED["outputs"]["no_show_by_factor.csv"]
        self.assertEqual(len({r["factor"] for r in rows}), 11)
        for factor, g in group(rows, lambda r: r["factor"]).items():
            with self.subTest(factor=factor):
                self.assertEqual(sum(int(r["bookings"]) for r in g), HEADLINE["bookings"])
                self.assertEqual(sum(int(r["no_shows"]) for r in g), HEADLINE["no_shows"])
        self.assertEqual({r["note"] for r in rows}, {NOTE})
        self.assertNotIn("Booking sequence in 2025", {r["factor"] for r in rows})

    def test_lead_time_bands_and_department_lead_times(self):
        self.check_output("lead_time_bands.csv")
        self.check_output("lead_time_by_department.csv")
        bands = [r["lead_time_band"] for r in SHARED["outputs"]["lead_time_bands.csv"]]
        self.assertEqual(bands, ["Same day", "1-7 days", "8-30 days", "31-90 days"])


class Area07RevenueAndEstimate(ExpectedValuesMixin, unittest.TestCase):
    def test_revenue_breakdown(self):
        self.check_output("revenue_breakdown.csv")

    def test_each_revenue_dimension_adds_up(self):
        rows = SHARED["outputs"]["revenue_breakdown.csv"]
        dims = group(rows, lambda r: r["dimension"])
        self.assertEqual(sorted(dims), sorted(["Branch", "Department", "Payment method", "Payment status",
                                               "Patient insurance type (patient record)"]))
        for dim, g in dims.items():
            with self.subTest(dimension=dim):
                self.assertEqual(sum(Decimal(r["billed_lkr"]) for r in g), HEADLINE["billed"])
                self.assertEqual(sum(Decimal(r["collected_lkr"]) for r in g), HEADLINE["collected"])
                self.assertEqual(sum(int(r["completed_visits"]) for r in g), HEADLINE["completed"])

    def test_estimate_headline_and_separately_rounded_department_total(self):
        self.check_output("estimated_noshow_billing_by_dept.csv")
        rows = SHARED["outputs"]["estimated_noshow_billing_by_dept.csv"]
        k25 = {r["kpi_id"]: r for r in SHARED["outputs"]["overall_kpis.csv"]}["K25"]["value"]
        self.assertEqual(Decimal(k25), HEADLINE["estimate"])
        self.assertEqual(sum(Decimal(r["estimated_potential_billing_lkr"]) for r in rows),
                         HEADLINE["estimate_department_rows"])
        self.assertEqual(sum(int(r["no_shows"]) for r in rows), HEADLINE["no_shows"])
        self.assertTrue(all("not confirmed lost revenue" in r["note"] for r in rows))


class Area08MonthlyTrends(ExpectedValuesMixin, unittest.TestCase):
    def test_monthly_values_windows_and_response_rates(self):
        self.check_output("monthly_trends.csv")

    def test_monthly_totals_and_response_rate_literals(self):
        rows = SHARED["outputs"]["monthly_trends.csv"]
        self.assertEqual([r["month_start"] for r in rows], [f"2025-{m:02d}-01" for m in range(1, 13)])
        self.assertEqual(sum(int(r["operating_days"]) for r in rows), HEADLINE["operating_days"])
        self.assertEqual(sum(int(r["survey_responses"]) for r in rows), HEADLINE["survey_responses"])
        self.assertEqual(rows[-1]["bookings_year_to_date"], "100000")
        self.assertEqual(Decimal(rows[-1]["billed_year_to_date_lkr"]), HEADLINE["billed"])
        self.assertEqual(rows[0]["survey_response_rate_pct"], "34.55")
        self.assertEqual(min(r["survey_response_rate_pct"] for r in rows), "33.48")
        self.assertEqual(max(r["survey_response_rate_pct"] for r in rows), "35.13")
        self.assertEqual((rows[0]["bookings_3_month_moving_avg"], rows[1]["bookings_3_month_moving_avg"]), ("", ""))
        self.assertEqual(rows[0]["bookings_change_vs_previous_month"], "")


class Area09DoubleCounting(TemporaryDirectoryMixin, unittest.TestCase):
    """A fact table joined row by row to another fact table inflates totals; the checks must notice."""

    def run_broken(self, relative: str, old: str, new: str) -> list[str]:
        sql = copy_sql(self.make_temp_dir())
        edit_file(sql / relative, old, new)
        result = sa.run(sql_dir=sql, export=False, verbose=False)
        return mismatches(analyses_as_text(result), SHARED["expected"])

    def test_the_committed_sql_has_no_mismatches(self):
        self.assertEqual(mismatches(SHARED["outputs"], SHARED["expected"]), [])

    def test_bookings_joined_to_survey_rows_is_detected(self):
        problems = self.run_broken("03_analysis/01_overall_kpis.sql", "    FROM fact_appointment\n),\nslots AS (",
                                   "    FROM fact_appointment JOIN (SELECT patient_id FROM fact_satisfaction) AS s"
                                   " USING (patient_id)\n),\nslots AS (")
        self.assertTrue(any(p.startswith("overall_kpis.csv K01 value") for p in problems), problems[:5])

    def test_payments_joined_to_survey_rows_is_detected(self):
        problems = self.run_broken("03_analysis/02_branch_performance.sql", "    FROM fact_payment\n    GROUP BY branch_id",
                                   "    FROM fact_payment JOIN (SELECT appointment_id FROM fact_appointment UNION ALL"
                                   " SELECT appointment_id FROM fact_satisfaction) AS x USING (appointment_id)\n"
                                   "    GROUP BY branch_id")
        billed = [p for p in problems if p.startswith("branch_performance.csv") and " billed_lkr:" in p]
        self.assertEqual(len(billed), 4, problems[:5])


class Area10ExportAndPublication(TemporaryDirectoryMixin, unittest.TestCase):
    def test_exactly_the_expected_files_with_expected_row_counts(self):
        report_dir = SHARED["report_dir"]
        self.assertEqual(sorted(p.name for p in report_dir.iterdir()), ALL_FILES)
        for name, n in EXPECTED_OUTPUTS.items():
            self.assertEqual(len(SHARED["outputs"][name]), n, name)
        summary = json.loads((report_dir / "sql_run_summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["analysis_outputs"], EXPECTED_OUTPUTS)
        self.assertEqual(summary["quality_checks"], {"total": 67, "passed": 67, "failed": 0})
        self.assertEqual(summary["duckdb_version"], "1.5.6")
        self.assertEqual(set(summary), {"module", "data_note", "duckdb_version", "source_file_sha256", "row_counts",
                                        "quality_checks", "analysis_outputs"})   # no timestamps: reproducible

    def test_csv_text_format(self):
        for name in EXPECTED_OUTPUTS:
            raw = (SHARED["report_dir"] / name).read_bytes()
            with self.subTest(file=name):
                self.assertNotIn(b"\r", raw)
                self.assertTrue(raw.endswith(b"\n"))
                raw.decode("utf-8")
                for row in SHARED["outputs"][name]:
                    for col, value in row.items():
                        if col.endswith(("_pct", "_lkr", "_minutes", "_avg", "_days")) and value:
                            self.assertRegex(value, r"^-?\d+(\.\d{1,2})?$", f"{col}={value}")
                        if col.endswith(("_pct", "_lkr")) and value:
                            self.assertRegex(value, r"\.\d{2}$", f"{col}={value}")
                        self.assertNotRegex(value, r"\d[eE][+-]?\d", f"{col}={value}")

    def test_two_runs_are_byte_identical(self):
        second = self.make_temp_dir() / "sql"
        sa.run(report_dir=second, verbose=False)
        for name in ALL_FILES:
            self.assertEqual((second / name).read_bytes(), (SHARED["report_dir"] / name).read_bytes(), name)

    def assert_nothing_published(self, **kwargs):
        report_dir = self.make_temp_dir() / "reports" / "sql"
        report_dir.mkdir(parents=True)
        (report_dir / "previous.csv").write_text("old\n")
        with self.assertRaises(sa.DataQualityError) as ctx:
            sa.run(report_dir=report_dir, verbose=False, **kwargs)
        self.assertEqual([p.name for p in report_dir.parent.rglob("*") if p.is_file()], ["previous.csv"])
        return str(ctx.exception)

    def test_failed_runs_publish_nothing(self):
        raw = copy_raw(self.make_temp_dir())
        edit_file(raw / "payments.csv", ",Card,Paid,4494.34,4494.34,", ",Card,Paid,4494.34,9999.99,")
        resign(raw)
        cases = {"source check": ({"raw_dir": raw}, "source check(s) failed")}
        sql_model = copy_sql(self.make_temp_dir())
        edit_file(sql_model / "01_schema/02_dimensions.sql", "CASE WHEN o.date_key IS NOT NULL THEN 1 ELSE 0 END",
                  "CASE WHEN o.date_key IS NOT NULL AND isodow(c.date_key) < 6 THEN 1 ELSE 0 END")
        cases["model check"] = ({"sql_dir": sql_model}, ("model check(s) failed", "\n  M03 "))
        sql_float = copy_sql(self.make_temp_dir())
        edit_file(sql_float / "03_analysis/08_monthly_trends.sql",
                  "CAST(round(100.0 * responses / NULLIF(completed, 0), 2) AS DECIMAL(9,2))",
                  "100.0 * responses / NULLIF(completed, 0)")
        cases["floating-point output"] = ({"sql_dir": sql_float}, "survey_response_rate_pct is a floating-point value")
        sql_error = copy_sql(self.make_temp_dir())
        edit_file(sql_error / "03_analysis/01_overall_kpis.sql", "FROM department_no_shows AS n",
                  "FROM department_noshows AS n")
        cases["SQL error in an analysis file"] = (
            {"sql_dir": sql_error},
            ("03_analysis/01_overall_kpis.sql: CatalogException", "Table with name department_noshows does not exist"))
        sql_no_view = copy_sql(self.make_temp_dir())
        (sql_no_view / "03_analysis/05_no_show_analysis.sql").write_text("SELECT 1;\n")
        cases["file creates no view"] = ({"sql_dir": sql_no_view}, "did not create any analysis_")
        for label, (kwargs, expected) in cases.items():
            with self.subTest(case=label):
                message = self.assert_nothing_published(**kwargs)
                for part in (expected,) if isinstance(expected, str) else expected:
                    self.assertIn(part, message)

    def test_publish_is_all_or_nothing(self):
        report_dir = self.make_temp_dir() / "out"

        def broken(path):
            raise OSError("disk full")

        with self.assertRaises(OSError):
            sa.publish(report_dir, {"a.csv": lambda p: p.write_text("a\n"), "b.csv": broken})
        self.assertFalse(report_dir.exists())
        self.assertEqual(list(report_dir.parent.iterdir()), [])

    def test_publish_refuses_the_raw_data_folder(self):
        # The guard is exercised against a temporary stand-in for data/raw/synthetic, never the real folder:
        # sa.RAW_DIR is pointed at the stand-in, so even a broken guard could only write inside the temp tree.
        fake_root = self.make_temp_dir()
        fake_raw = fake_root / "data" / "raw" / "synthetic"
        fake_raw.mkdir(parents=True)
        (fake_raw / "branches.csv").write_text("stand-in\n")
        before = sorted(str(p.relative_to(fake_root)) for p in fake_root.rglob("*"))
        write = {"a.csv": lambda p: p.write_text("a\n")}
        with mock.patch.object(sa, "RAW_DIR", fake_raw):
            for target in (fake_raw, fake_raw / "out", fake_raw.parent, fake_raw.parent / "real" / "out"):
                with self.subTest(target=str(target.relative_to(fake_root))):
                    with self.assertRaisesRegex(ValueError, "refusing to write outputs under data/raw/"):
                        sa.publish(target, write)
            allowed = sa.publish(fake_root / "reports" / "sql", write)      # outside data/raw: accepted
        self.assertEqual([p.name for p in allowed], ["a.csv"])
        after = sorted(str(p.relative_to(fake_root)) for p in fake_root.rglob("*"))
        self.assertEqual(sorted(set(after) - set(before)), ["reports", "reports/sql", "reports/sql/a.csv"])
        self.assertEqual((fake_raw / "branches.csv").read_text(), "stand-in\n")


class Area11Safety(unittest.TestCase):
    def test_raw_data_unchanged_by_the_runs(self):
        self.assertEqual(tree_hashes(SYNTHETIC_DIR, REAL_DIR), SHARED["raw_before"])
        self.assertEqual(SHARED["result"]["source_file_sha256"],
                         {n: sha256_file(SYNTHETIC_DIR / n) for n in SHARED["result"]["source_file_sha256"]})

    def test_no_database_file_or_project_report_folder_created(self):
        self.assertEqual(sa.REPORT_DIR.exists(), SHARED["report_dir_existed"])
        leftovers = [p for p in PROJECT_ROOT.rglob("*")
                     if "venv" not in p.parts and ".git" not in p.parts
                     and (p.suffix in {".duckdb", ".wal"} or p.name.startswith(".sql-export-"))]
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
