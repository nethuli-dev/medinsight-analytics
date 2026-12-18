"""MedInsight Analytics - Module 6: hospital operations optimisation (decision support, SYNTHETIC data).

Questions answered
    * How much of the published doctor roster is used, by whom, when?                   (S1 baseline)
    * Where does forecast demand exceed, or fall far below, rostered capacity?             (capacity-gap engine)
    * Which rostered doctor-days are needed to serve forecast demand?                      (S2 demand-aware roster)
    * Can bookings be shared more evenly among interchangeable doctors?                    (S3 workload balancing)
    * What happens if demand rises or falls, and how much extra capacity would be needed?   (S4 demand shock, hypothetical)
    * Would spreading bookings across the day shorten simulated queues?                    (S5 respacing, hypothetical)

Inputs (read-only)
    data/raw/synthetic/{doctor_schedules,doctors,departments,branches,appointments}.csv   (Module 1)
    reports/forecasting/forecasts_fallback_{validation,test}.csv                         (Module 5, no-roster model)

Optimisation: scipy.optimize.milp (HiGHS), solved LEXICOGRAPHICALLY (one objective at a time, each optimum
frozen as a constraint for the next) so that no arbitrary objective weights are needed.

Run from the project root:   venv/bin/python src/operations_optimization.py
"""
from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import scipy
from scipy.optimize import Bounds, LinearConstraint, milp

SRC_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SRC_DIR.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw" / "synthetic"
FORECAST_DIR = PROJECT_ROOT / "reports" / "forecasting"
REPORT_DIR = PROJECT_ROOT / "reports" / "optimization"
CONFIG_DIR = PROJECT_ROOT / "models" / "optimization"
SEED = 42
DAY_START = 8 * 60                      # Module 1: every doctor-day starts at 08:00
SLOT_MINUTES = 30
VALIDATION_END = pd.Timestamp("2025-11-07")   # Module 5 split (target dates <= this are validation)
POLICIES = {"point": "forecast", "upper_80": "upper_80", "upper_95": "upper_95"}
DEFAULT_POLICY = "upper_95"             # approved conservative default (frozen before the test period)
SHOCK_MULTIPLIERS = (0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.5, 2.0, 2.5)
N_REPLICATES = 20
FORECAST_FILES = ["forecasts_fallback_validation.csv", "forecasts_fallback_test.csv"]
FORECAST_MODEL = "weekday_historical_average"
FORECAST_COLUMNS = ["model", "series_id", "series_level", "origin_date", "target_date", "horizon", "actual",
                    "forecast", "forced_zero", "lower_80", "upper_80", "lower_95", "upper_95"]

# Module 1 waiting-time generation rules (notebooks/01_data_generation.ipynb, cell 16)
SIM_BASE = {"arrival_mean": 4.0, "arrival_sd": 13.0, "arrival_min": -35, "arrival_max": 60,
            "duration_shift": 0.0, "duration_sd": 5.0, "duration_min": 8, "duration_max": 65,
            "buffer_min": 3, "buffer_max": 7}
SENSITIVITY = {
    "arrival_sd=8": {"arrival_sd": 8.0}, "arrival_sd=18": {"arrival_sd": 18.0},
    "arrival_mean=0": {"arrival_mean": 0.0}, "arrival_mean=10": {"arrival_mean": 10.0},
    "duration_sd=3": {"duration_sd": 3.0}, "duration_sd=8": {"duration_sd": 8.0},
    "duration_-3min": {"duration_shift": -3.0}, "duration_+3min": {"duration_shift": 3.0},
    "buffer_0-2": {"buffer_min": 0, "buffer_max": 2}, "buffer_5-10": {"buffer_min": 5, "buffer_max": 10},
}


# ============================================================================ 1. inputs
def _minutes(clock: pd.Series) -> pd.Series:
    parts = clock.str.split(":", expand=True)
    return parts[0].astype(float) * 60 + parts[1].astype(float)


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@dataclass
class OpsInputs:
    schedules: pd.DataFrame        # one row per bookable slot
    doctor_days: pd.DataFrame      # one row per rostered doctor-day (K slots)
    doctors: pd.DataFrame
    departments: pd.DataFrame
    branches: pd.DataFrame
    appointments: pd.DataFrame
    forecasts: pd.DataFrame        # Module 5 fallback forecasts, Sunday origins, all series levels
    hashes: dict = field(default_factory=dict)

    @property
    def clinic_names(self) -> pd.Series:
        b = self.branches.set_index("branch_id")["branch_name"]
        d = self.departments.set_index("department_id")["department_name"]
        clinics = self.doctors[["branch_id", "department_id"]].drop_duplicates()
        return pd.Series([f"{b[x]} - {d[y]}" for x, y in clinics.to_numpy()],
                         index=(clinics["branch_id"] + "|" + clinics["department_id"]).to_numpy())


def load_forecasts(forecast_dir: Path = FORECAST_DIR) -> pd.DataFrame:
    """Module 5 fallback forecasts (do not depend on the roster, so they can be compared with it).
    Keeps the weekly planning cadence: forecasts made on Sunday for Monday-Saturday (horizons 1-6)."""
    frames = []
    for name in FORECAST_FILES:
        path = forecast_dir / name
        if not path.exists():
            raise FileNotFoundError(f"Module 5 forecast file missing: {path}")
        f = pd.read_csv(path, parse_dates=["origin_date", "target_date"])
        if list(f.columns) != FORECAST_COLUMNS:
            raise ValueError(f"{name}: unexpected forecast schema {list(f.columns)}")
        if set(f["model"]) != {FORECAST_MODEL}:
            raise ValueError(f"{name}: expected only {FORECAST_MODEL} forecasts")
        frames.append(f)
    f = pd.concat(frames, ignore_index=True)
    f = f[f["origin_date"].dt.day_of_week == 6].copy()
    if f.duplicated(["series_id", "target_date"]).any():
        raise ValueError("Duplicate Sunday-origin forecasts for a series and date")
    if f[["forecast", "upper_80", "upper_95"]].isna().any().any() or (f[["forecast", "upper_80", "upper_95"]] < 0).any().any():
        raise ValueError("Forecasts must be non-missing and non-negative")
    f["period"] = np.where(f["target_date"] <= VALIDATION_END, "validation", "test")
    f["week"] = f["origin_date"]
    return f.reset_index(drop=True)


def load_inputs(raw_dir: Path = RAW_DIR, forecast_dir: Path = FORECAST_DIR) -> OpsInputs:
    hashes = {f"raw/{n}": file_sha256(raw_dir / n) for n in
              ["doctor_schedules.csv", "doctors.csv", "departments.csv", "branches.csv", "appointments.csv"]}
    hashes.update({f"forecasting/{n}": file_sha256(forecast_dir / n) for n in FORECAST_FILES if (forecast_dir / n).exists()})
    sch = pd.read_csv(raw_dir / "doctor_schedules.csv", usecols=["doctor_id", "branch_id", "department_id",
                                                               "appointment_date", "scheduled_minute"])
    sch["date"] = pd.to_datetime(sch.pop("appointment_date"))
    sch["clinic_id"] = sch["branch_id"] + "|" + sch["department_id"]
    doctors = pd.read_csv(raw_dir / "doctors.csv")
    departments = pd.read_csv(raw_dir / "departments.csv")
    branches = pd.read_csv(raw_dir / "branches.csv")
    a = pd.read_csv(raw_dir / "appointments.csv", usecols=[
        "appointment_id", "doctor_id", "branch_id", "department_id", "appointment_date", "booked_date",
        "scheduled_time", "consultation_end_time", "waiting_time_minutes", "consultation_duration_minutes", "status"])
    a["date"] = pd.to_datetime(a.pop("appointment_date"))
    a["booked_date"] = pd.to_datetime(a["booked_date"])
    a["minute"] = _minutes(a.pop("scheduled_time")).astype(int)
    a["end_minute"] = _minutes(a["consultation_end_time"].fillna("00:00")).where(a["consultation_end_time"].notna())
    a["clinic_id"] = a["branch_id"] + "|" + a["department_id"]
    a = a.sort_values("appointment_id").reset_index(drop=True)
    dd = (sch.groupby(["doctor_id", "date"]).agg(branch_id=("branch_id", "first"), department_id=("department_id", "first"),
                                                 clinic_id=("clinic_id", "first"), K=("scheduled_minute", "size"),
                                                 last_slot=("scheduled_minute", "max")).reset_index())
    dd["close_minute"] = dd["last_slot"] + SLOT_MINUTES
    dd["weekday"] = dd["date"].dt.day_of_week
    return OpsInputs(schedules=sch, doctor_days=dd, doctors=doctors, departments=departments, branches=branches,
                     appointments=a, forecasts=load_forecasts(forecast_dir), hashes=hashes)


def input_checks(inp: OpsInputs) -> list[dict]:
    """Facts the optimisation relies on, re-verified from the raw files on every run."""
    c = []
    add = lambda name, ok, detail="": c.append({"stage": "inputs", "check": name, "passed": bool(ok), "detail": str(detail)})
    doc_home = inp.doctors.set_index("doctor_id")[["branch_id", "department_id"]]
    s = inp.schedules.merge(doc_home.add_suffix("_home"), left_on="doctor_id", right_index=True, how="left")
    add("every schedule slot is at the doctor's own branch and department",
        (s["branch_id"] == s["branch_id_home"]).all() and (s["department_id"] == s["department_id_home"]).all())
    add("no doctor has two slots at the same time", not inp.schedules.duplicated(["doctor_id", "date", "scheduled_minute"]).any())
    add("no rostered slot on a Sunday", (inp.schedules["date"].dt.day_of_week != 6).all())
    key = ["doctor_id", "date", "minute"]
    m = inp.appointments[key].merge(inp.schedules.rename(columns={"scheduled_minute": "minute"})[key].drop_duplicates(),
                                    on=key, how="left", indicator=True)
    add("every appointment occupies a rostered slot", m["_merge"].eq("both").all())
    add("no slot holds two appointments", not inp.appointments.duplicated(key).any())
    add("all slots are 30 minutes apart", inp.schedules["scheduled_minute"].mod(SLOT_MINUTES).eq(0).all())
    clinics = set(inp.doctor_days["clinic_id"])
    fc = inp.forecasts[inp.forecasts["series_level"] == "branch_department"]
    add("Module 5 forecasts cover every clinic", set(fc["series_id"]) == clinics, f"{len(clinics)} clinics")
    open_days = set(inp.doctor_days["date"])
    plan_days = set(fc["target_date"])
    add("every planning day is a rostered network day", plan_days <= open_days, f"{len(plan_days)} days")
    complete = fc.groupby("target_date")["series_id"].nunique().eq(len(clinics)).all()
    add("every planning day has a forecast for every clinic", complete)
    return c


# ============================================================================ 2. baseline KPIs (S1)
def kpi_table(appts: pd.DataFrame, doctor_days: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    """Capacity, bookings and outcomes aggregated by `by` (columns present on both inputs).
    booked_utilisation = booked / rostered slots (slots reserved, whatever the outcome);
    attended_utilisation = completed / rostered slots (doctor time actually used for visits)."""
    cap = doctor_days.groupby(by).agg(rostered_doctor_days=("K", "size"), slots=("K", "sum"))
    st = pd.crosstab([appts[b] for b in by], appts["status"]).reindex(columns=["Completed", "No Show", "Cancelled"], fill_value=0)
    t = cap.join(st, how="left").fillna(0)
    t = t.rename(columns={"Completed": "completed", "No Show": "no_show", "Cancelled": "cancelled"})
    t["booked"] = t[["completed", "no_show", "cancelled"]].sum(axis=1)
    t["unused_slots"] = t["slots"] - t["booked"]
    t["booked_utilisation_pct"] = np.where(t["slots"] > 0, t["booked"] / t["slots"].where(t["slots"] > 0) * 100, np.nan)
    t["attended_utilisation_pct"] = np.where(t["slots"] > 0, t["completed"] / t["slots"].where(t["slots"] > 0) * 100, np.nan)
    t["no_show_pct_of_booked"] = np.where(t["booked"] > 0, t["no_show"] / t["booked"].where(t["booked"] > 0) * 100, np.nan)
    t["cancelled_pct_of_booked"] = np.where(t["booked"] > 0, t["cancelled"] / t["booked"].where(t["booked"] > 0) * 100, np.nan)
    return t.reset_index()


def baseline_reports(inp: OpsInputs) -> dict[str, pd.DataFrame]:
    a, dd = inp.appointments.copy(), inp.doctor_days.copy()
    a["hour"] = a["minute"] // 60
    a["weekday"] = a["date"].dt.day_of_week
    slots = inp.schedules.assign(hour=lambda s: s["scheduled_minute"] // 60, weekday=lambda s: s["date"].dt.day_of_week)
    out = {}
    out["network_daily"] = kpi_table(a, dd, ["date"])
    out["by_branch"] = kpi_table(a, dd, ["branch_id"])
    out["by_department"] = kpi_table(a, dd, ["department_id"])
    out["by_clinic"] = kpi_table(a, dd, ["clinic_id"])
    out["by_weekday"] = kpi_table(a, dd, ["weekday"])
    doc = kpi_table(a, dd, ["doctor_id"]).merge(inp.doctors[["doctor_id", "branch_id", "department_id"]], on="doctor_id")
    doc["clinic_id"] = doc["branch_id"] + "|" + doc["department_id"]
    obs = a[a["status"] == "Completed"].groupby("doctor_id").agg(observed_mean_wait=("waiting_time_minutes", "mean"))
    over = observed_overrun(inp).groupby("doctor_id").agg(overrun_days=("overrun", lambda s: int((s > 0).sum())),
                                                          mean_overrun_minutes=("overrun", "mean"))
    out["by_doctor"] = doc.join(obs, on="doctor_id").join(over, on="doctor_id")
    # weekday x hour: hourly slots and bookings
    hs = slots.groupby(["weekday", "hour"]).size().rename("slots")
    hb = a.groupby(["weekday", "hour"]).size().rename("booked")
    wh = pd.concat([hs, hb], axis=1).fillna(0)
    wh["booked_utilisation_pct"] = wh["booked"] / wh["slots"] * 100
    out["weekday_hour"] = wh.reset_index()
    # clinic-day demand-to-capacity ratio distribution
    cd = kpi_table(a, dd, ["clinic_id", "date"])
    out["clinic_day"] = cd
    q = cd.groupby("clinic_id")["booked_utilisation_pct"].describe(percentiles=[0.5, 0.9, 0.99])
    out["clinic_day_ratio_distribution"] = q.reset_index()
    # status patterns
    out["status_by_hour"] = (pd.crosstab(a["hour"], a["status"], normalize="index") * 100).reset_index()
    out["status_by_weekday"] = (pd.crosstab(a["weekday"], a["status"], normalize="index") * 100).reset_index()
    nd = out["network_daily"]
    out["peak_days"] = nd.sort_values("booked_utilisation_pct", ascending=False).head(10)
    return out


def observed_overrun(inp: OpsInputs) -> pd.DataFrame:
    """Observed (synthetic) end of the last consultation vs the roster closing time, per doctor-day."""
    c = inp.appointments[inp.appointments["status"] == "Completed"]
    last = c.groupby(["doctor_id", "date"])["end_minute"].max().rename("last_end")
    dd = inp.doctor_days.set_index(["doctor_id", "date"])[["close_minute"]].join(last)
    dd["overrun"] = (dd["last_end"] - dd["close_minute"]).clip(lower=0).fillna(0)
    return dd.reset_index()


# ============================================================================ 3. capacity-gap engine
def series_capacity(inp: OpsInputs) -> pd.DataFrame:
    """Rostered slots per series-day for all four hierarchy levels (series ids match Module 5)."""
    dd = inp.doctor_days
    frames = [dd.groupby("date")["K"].sum().rename("capacity").reset_index().assign(series_level="total", series_id="ALL")]
    for level, col in [("branch", "branch_id"), ("department", "department_id"), ("branch_department", "clinic_id")]:
        frames.append(dd.groupby([col, "date"])["K"].sum().rename("capacity").reset_index()
                      .rename(columns={col: "series_id"}).assign(series_level=level))
    cap = pd.concat(frames, ignore_index=True)
    return cap.rename(columns={"date": "target_date"})


def classify_capacity(capacity, point, upper_95, doctor_day_slots) -> np.ndarray:
    """Transparent rules (no arbitrary percentages), checked in this order:
        no_roster_but_demand_forecast : no slot rostered that day although the forecast expects bookings
                                        (in this data: Saturdays on which the clinic's doctor(s) were not rostered)
        likely_shortage    : point forecast > capacity
        shortage_risk      : upper-95 bound > capacity (but point forecast fits)
        releasable_surplus : capacity - ceil(upper-95) >= the slots of ONE doctor-day (16 weekday, 10 Saturday)
        adequate           : everything else"""
    capacity, point, upper_95 = (np.asarray(v, float) for v in (capacity, point, upper_95))
    return np.select([(capacity == 0) & (point > 0), point > capacity, upper_95 > capacity,
                      capacity - np.ceil(upper_95) >= doctor_day_slots],
                     ["no_roster_but_demand_forecast", "likely_shortage", "shortage_risk", "releasable_surplus"],
                     default="adequate")


def capacity_gap(inp: OpsInputs) -> pd.DataFrame:
    f = inp.forecasts.merge(series_capacity(inp), on=["series_level", "series_id", "target_date"], how="left")
    f["capacity"] = f["capacity"].fillna(0)
    one_day = np.where(f["target_date"].dt.day_of_week == 5, 10, 16)
    f["condition"] = classify_capacity(f["capacity"], f["forecast"], f["upper_95"], one_day)
    f["forecast_to_capacity_pct"] = np.where(f["capacity"] > 0, f["forecast"] / f["capacity"].where(f["capacity"] > 0) * 100, np.nan)
    f["headroom_slots_vs_upper95"] = f["capacity"] - f["upper_95"]
    f["actual_to_capacity_pct"] = np.where(f["capacity"] > 0, f["actual"] / f["capacity"].where(f["capacity"] > 0) * 100, np.nan)
    return f.drop(columns=["model", "forced_zero"])


# ============================================================================ 4. lexicographic MILP
MILP_STATUS = {0: "optimal", 1: "limit_reached", 2: "infeasible", 3: "unbounded", 4: "solver_error"}


def solve_lexicographic(objectives: list[np.ndarray], A: np.ndarray, lb: np.ndarray, ub: np.ndarray,
                        integrality: np.ndarray, bounds: Bounds, tol: float = 1e-6) -> dict:
    """Minimise objectives[0]; freeze its optimum as a constraint; minimise objectives[1]; and so on.
    Returns status, x (None unless every stage is optimal) and the value of every stage objective."""
    rows, lo, hi = [A], [lb], [ub]
    values = []
    x = None
    for k, c in enumerate(objectives):
        cons = LinearConstraint(np.vstack(rows), np.concatenate(lo), np.concatenate(hi))
        res = milp(c, constraints=cons, integrality=integrality, bounds=bounds)
        status = MILP_STATUS.get(res.status, "solver_error")
        if status != "optimal":
            return {"status": status, "failed_stage": k, "x": None, "stage_values": values}
        x = res.x
        values.append(float(c @ x))
        rows.append(c[None, :])
        lo.append(np.array([-np.inf]))
        hi.append(np.array([values[-1] + tol * max(1.0, abs(values[-1]))]))
    # higher-priority optima must be preserved by the final solution
    preserved = all(objectives[k] @ x <= values[k] + 1e-5 * max(1.0, abs(values[k])) for k in range(len(objectives)))
    return {"status": "optimal", "failed_stage": None, "x": x, "stage_values": values, "priorities_preserved": preserved}


def _round_integral(x: np.ndarray, mask: np.ndarray) -> np.ndarray:
    out = x.copy()
    if mask.any():
        r = np.round(x[mask])
        if np.max(np.abs(x[mask] - r), initial=0) > 1e-6:
            raise ValueError("Solver returned a non-integral value for an integer variable")
        out[mask] = r
    return out


def roster_model(doctor_days: pd.DataFrame, demand: pd.Series, *, keep_coverage: bool = True,
                 allow_unserved: bool = True, allow_extra: bool = False) -> dict:
    """S2/S4 model for ONE clinic and ONE planning week.

    doctor_days : rostered doctor-days of the clinic (columns doctor_id, date, K). Only these may be used, so
                  availability, branch, specialisation, Sundays and holidays are enforced by construction.
    demand      : integer planning demand per date (index = date).
    Variables   : y_j in {0,1} keep doctor-day j;  x_j in {0..K_j} appointments planned on it;
                  u_t >= 0 unserved demand on date t;  e_t >= 0 hypothetical extra capacity (S4 only);  W = max doctor load.
    Constraints : x_j <= K_j y_j                    (capacity; one booking per slot => no double booking)
                  sum_j(t) x_j + e_t + u_t = D_t    (every unit of demand is served, extra, or explicitly unserved)
                  sum_j(t) y_j >= 1                 (keep_coverage: a clinic open in the roster stays open)
                  sum_t x_ij <= W                   (per doctor, for workload balance)
    Objectives  : 1) min sum u   2) min sum e (if allowed)   3) min sum K_j y_j (capacity kept)   4) min W."""
    dd = doctor_days.reset_index(drop=True)
    dates = list(demand.index)
    n, T = len(dd), len(dates)
    docs = sorted(dd["doctor_id"].unique())
    nv = 2 * n + 2 * T + 1                        # y | x | u | e | W
    iy, ix, iu, ie, iW = 0, n, 2 * n, 2 * n + T, 2 * n + 2 * T
    K = dd["K"].to_numpy(float)
    rows, lo, hi = [], [], []

    def add(coefs: dict, l, h):
        r = np.zeros(nv)
        for j, v in coefs.items():
            r[j] += v
        rows.append(r); lo.append(l); hi.append(h)

    for j in range(n):
        add({ix + j: 1, iy + j: -K[j]}, -np.inf, 0)
    date_pos = {d: k for k, d in enumerate(dates)}
    for k, d in enumerate(dates):
        js = np.where(dd["date"].to_numpy() == np.datetime64(d))[0]
        add({**{ix + j: 1 for j in js}, iu + k: 1, ie + k: 1}, float(demand[d]), float(demand[d]))
        if keep_coverage and len(js):
            add({iy + j: 1 for j in js}, 1, np.inf)
    for doc in docs:
        js = np.where(dd["doctor_id"].to_numpy() == doc)[0]
        add({**{ix + j: 1 for j in js}, iW: -1}, -np.inf, 0)
    if any(d not in date_pos for d in dd["date"]):
        raise ValueError("A doctor-day falls outside the planning dates")

    lbv, ubv = np.zeros(nv), np.full(nv, np.inf)
    ubv[iy:iy + n] = 1
    ubv[ix:ix + n] = K
    if not allow_unserved:
        ubv[iu:iu + T] = 0
    if not allow_extra:
        ubv[ie:ie + T] = 0
    integrality = np.ones(nv)
    objs = []
    c = np.zeros(nv); c[iu:iu + T] = 1; objs.append(c)
    if allow_extra:
        c = np.zeros(nv); c[ie:ie + T] = 1; objs.append(c)
    c = np.zeros(nv); c[iy:iy + n] = K; objs.append(c)
    c = np.zeros(nv); c[iW] = 1; objs.append(c)
    A = np.array(rows) if rows else np.zeros((0, nv))
    res = solve_lexicographic(objs, A, np.array(lo, float), np.array(hi, float), integrality, Bounds(lbv, ubv))
    out = {"status": res["status"], "stage_values": res["stage_values"],
           "priorities_preserved": res.get("priorities_preserved", False), "n_doctor_days": n, "n_days": T}
    if res["x"] is None:
        out.update({"doctor_days": None, "days": None})
        return out
    x = _round_integral(res["x"], integrality.astype(bool))
    plan = dd[["doctor_id", "date", "K"]].copy().astype({"K": int})
    plan["keep"] = x[iy:iy + n].astype(int)
    plan["planned"] = x[ix:ix + n].astype(int)
    days = pd.DataFrame({"date": dates, "demand": [int(demand[d]) for d in dates],
                         "unserved_planned": x[iu:iu + T].astype(int), "extra_capacity": x[ie:ie + T].astype(int)})
    days["kept_capacity"] = [int(plan.loc[(plan["date"] == d) & (plan["keep"] == 1), "K"].sum()) for d in dates]
    days["baseline_capacity"] = [int(plan.loc[plan["date"] == d, "K"].sum()) for d in dates]
    days["no_roster_day"] = days["baseline_capacity"] == 0
    out.update({"doctor_days": plan, "days": days})
    return out


def proportional_targets(bookings: int, capacity: np.ndarray) -> np.ndarray:
    """Integer allocation of `bookings` in proportion to capacity: T_i = B * K_i / sum K (largest remainder).
    Never exceeds K_i, sums exactly to B. Ties go to the lower index (deterministic)."""
    capacity = np.asarray(capacity, float)
    if bookings > capacity.sum() + 1e-9:
        raise ValueError("Bookings exceed the available slots")
    if bookings == 0 or capacity.sum() == 0:
        return np.zeros(len(capacity), int)
    exact = bookings * capacity / capacity.sum()
    base = np.floor(exact).astype(int)
    rem = bookings - base.sum()
    order = np.lexsort((np.arange(len(exact)), -(exact - base)))
    base[order[:rem]] += 1
    return base


def balancing_model(doctor_days: pd.DataFrame, bookings: pd.Series) -> dict:
    """S3 for ONE clinic over a period. Each day the clinic's bookings B_t are split among its rostered doctors:
        daily target  tau_it = B_t * K_it / sum_j K_jt          (approved proportional-capacity rule)
        x_it integer in [floor(tau_it), ceil(tau_it)], x_it <= K_it, sum_i x_it = B_t
        period target T_i = sum_t tau_it;  load L_i = sum_t x_it
    Objectives: 1) min sum_i |L_i - T_i|   2) min max_i |L_i - T_i|."""
    dd = doctor_days.reset_index(drop=True)
    n = len(dd)
    docs = sorted(dd["doctor_id"].unique())
    m = len(docs)
    nv = n + m + 1                                 # x (per doctor-day) | dev_i (per doctor) | W (max dev)
    ix, idev, iW = 0, n, n + m
    tau = np.zeros(n)
    rows, lo, hi = [], [], []

    def add(coefs, l, h):
        r = np.zeros(nv)
        for j, v in coefs.items():
            r[j] += v
        rows.append(r); lo.append(l); hi.append(h)

    for d, js in dd.groupby("date").indices.items():
        B = int(bookings.get(d, 0))
        K = dd.loc[js, "K"].to_numpy(float)
        if B > K.sum():
            raise ValueError(f"Bookings on {d} exceed rostered slots")
        tau[js] = B * K / K.sum() if K.sum() else 0
        add({ix + j: 1 for j in js}, B, B)
    T = {doc: tau[dd["doctor_id"].to_numpy() == doc].sum() for doc in docs}
    for k, doc in enumerate(docs):
        js = np.where(dd["doctor_id"].to_numpy() == doc)[0]
        add({**{ix + j: 1 for j in js}, idev + k: -1}, -np.inf, T[doc])     # L - T <= dev
        add({**{ix + j: 1 for j in js}, idev + k: 1}, T[doc], np.inf)       # L - T >= -dev
        add({idev + k: 1, iW: -1}, -np.inf, 0)                               # dev <= W
    lbv, ubv = np.zeros(nv), np.full(nv, np.inf)
    lbv[ix:ix + n] = np.floor(tau + 1e-9)
    ubv[ix:ix + n] = np.minimum(np.ceil(tau - 1e-9), dd["K"].to_numpy())
    integrality = np.zeros(nv); integrality[ix:ix + n] = 1
    c1 = np.zeros(nv); c1[idev:idev + m] = 1
    c2 = np.zeros(nv); c2[iW] = 1
    res = solve_lexicographic([c1, c2], np.array(rows), np.array(lo, float), np.array(hi, float), integrality,
                              Bounds(lbv, ubv))
    out = {"status": res["status"], "stage_values": res["stage_values"],
           "priorities_preserved": res.get("priorities_preserved", False)}
    if res["x"] is None:
        out["allocation"] = None
        return out
    x = _round_integral(res["x"], integrality.astype(bool))
    alloc = dd[["doctor_id", "date", "K"]].copy()
    alloc["target_daily"] = tau
    alloc["allocated"] = x[ix:ix + n].astype(int)
    out["allocation"] = alloc
    out["period_targets"] = T
    return out


# ============================================================================ 5. slot-level assignment
def assign_appointments(appts: pd.DataFrame, slots: dict[str, list[int]], quotas: dict[str, int] | None = None):
    """Place ONE clinic-day's appointments into the slots of the doctors in `slots` (doctor -> slot minutes).
    * If there are more appointments than slots, the LAST-BOOKED ones are unserved (they would not have found a slot).
    * quotas: appointments per doctor (default: proportional to slots).
    * Each appointment keeps its original doctor and time when possible, otherwise the same time with another doctor,
      otherwise the nearest free slot (earlier slot first on ties). One appointment per slot, by construction."""
    docs = sorted(slots)
    cap = {d: len(slots[d]) for d in docs}
    total = sum(cap.values())
    appts = appts.sort_values(["booked_date", "appointment_id"])
    unserved = appts.iloc[total:] if len(appts) > total else appts.iloc[:0]
    served = appts.iloc[:total].sort_values(["minute", "appointment_id"])
    if quotas is None:
        q = proportional_targets(len(served), np.array([cap[d] for d in docs], float))
        quotas = dict(zip(docs, q))
    if sum(quotas.values()) != len(served) or any(quotas[d] > cap[d] for d in docs):
        raise ValueError("Quotas must sum to the served appointments and fit each doctor's slots")
    free = {d: set(slots[d]) for d in docs}
    used = {d: 0 for d in docs}
    rows = []
    for r in served.itertuples(index=False):
        cands = [d for d in docs if used[d] < quotas[d]]
        if r.doctor_id in cands and r.minute in free[r.doctor_id]:
            doc, minute = r.doctor_id, r.minute
        else:
            same = [d for d in cands if r.minute in free[d]]
            if same:
                doc = min(same, key=lambda d: (used[d] / max(quotas[d], 1), d))
                minute = r.minute
            else:
                doc, minute = min(((d, s) for d in cands for s in free[d]),
                                  key=lambda ds: (abs(ds[1] - r.minute), ds[1], used[ds[0]], ds[0]))
        free[doc].discard(minute)
        used[doc] += 1
        rows.append((r.appointment_id, doc, minute))
    assigned = pd.DataFrame(rows, columns=["appointment_id", "doctor_id", "minute"])
    return assigned, unserved["appointment_id"].tolist()


def realise(inp: OpsInputs, kept: pd.DataFrame, period_days, quotas: pd.DataFrame | None = None,
            scale: float = 1.0) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Apply a roster (kept doctor-days) to the ACTUAL appointments of `period_days`.
    Returns (assignment table, unserved table). quotas: optional (doctor_id, date, allocated) table."""
    days = set(pd.to_datetime(list(period_days)))
    appts = inp.appointments[inp.appointments["date"].isin(days)]
    sch = inp.schedules[inp.schedules["date"].isin(days)]
    keep_keys = set(map(tuple, kept.loc[kept["keep"] == 1, ["doctor_id", "date"]].itertuples(index=False, name=None)))
    sch = sch[[k in keep_keys for k in zip(sch["doctor_id"], sch["date"])]]
    grid = sch.groupby(["clinic_id", "date", "doctor_id"])["scheduled_minute"].apply(lambda s: sorted(s)).to_dict()
    by_clinic_day = {}
    for (c, d, doc), mins in grid.items():
        by_clinic_day.setdefault((c, d), {})[doc] = mins
    qmap = None
    if quotas is not None:
        qmap = quotas.set_index(["doctor_id", "date"])["allocated"].to_dict()
    out, lost = [], []
    for (c, d), g in appts.groupby(["clinic_id", "date"]):
        slots = by_clinic_day.get((c, d), {})
        q = None if qmap is None else {doc: int(qmap.get((doc, d), 0)) for doc in slots}
        if not slots:
            lost.extend(g["appointment_id"])
            continue
        assigned, unserved = assign_appointments(g, slots, q)
        out.append(assigned.assign(date=d, clinic_id=c))
        lost.extend(unserved)
    assigned = pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["appointment_id", "doctor_id", "minute", "date", "clinic_id"])
    meta = inp.appointments.set_index("appointment_id")[["status", "department_id", "minute", "doctor_id"]]
    assigned = assigned.join(meta.rename(columns={"minute": "original_minute", "doctor_id": "original_doctor_id"}),
                             on="appointment_id")
    assigned["moved_doctor"] = assigned["doctor_id"] != assigned["original_doctor_id"]
    assigned["moved_time"] = assigned["minute"] != assigned["original_minute"]
    unserved = inp.appointments[inp.appointments["appointment_id"].isin(lost)][["appointment_id", "clinic_id", "date", "status"]]
    return assigned, unserved.reset_index(drop=True)


def baseline_assignment(inp: OpsInputs, period_days) -> pd.DataFrame:
    days = set(pd.to_datetime(list(period_days)))
    a = inp.appointments[inp.appointments["date"].isin(days)]
    out = a[["appointment_id", "doctor_id", "minute", "date", "clinic_id", "status", "department_id"]].copy()
    out["original_minute"], out["original_doctor_id"] = out["minute"], out["doctor_id"]
    out["moved_doctor"] = False
    out["moved_time"] = False
    return out.reset_index(drop=True)


def respace(assigned: pd.DataFrame, inp: OpsInputs) -> pd.DataFrame:
    """S5 (HYPOTHETICAL): within each doctor-day keep the same patients and order, but spread them evenly over
    the doctor's slots (slot index floor(j*K/n)). Assumes patients would accept the new time."""
    sch = inp.schedules.groupby(["doctor_id", "date"])["scheduled_minute"].apply(lambda s: np.sort(s.to_numpy())).to_dict()
    out = assigned.sort_values(["doctor_id", "date", "minute", "appointment_id"]).copy()
    new = np.empty(len(out), dtype=int)
    pos = 0
    for (doc, d), g in out.groupby(["doctor_id", "date"], sort=False):
        grid = sch[(doc, d)]
        n, K = len(g), len(grid)
        new[pos:pos + n] = grid[(np.arange(n) * K) // n]
        pos += n
    out["minute"] = new
    out["moved_time"] = out["minute"] != out["original_minute"]
    return out.reset_index(drop=True)


# ============================================================================ 6. independent constraint validator
def validate_assignment(assigned: pd.DataFrame, unserved: pd.DataFrame, kept: pd.DataFrame | None,
                        inp: OpsInputs, period_days, label: str) -> list[dict]:
    """Re-checks a saved allocation against the RAW schedule and appointment tables (does not trust the optimiser)."""
    c = []
    add = lambda name, ok, detail="": c.append({"stage": f"validator:{label}", "check": name, "passed": bool(ok),
                                                 "detail": str(detail)})
    days = set(pd.to_datetime(list(period_days)))
    sch_keys = set(zip(inp.schedules["doctor_id"], inp.schedules["date"], inp.schedules["scheduled_minute"]))
    keys = list(zip(assigned["doctor_id"], pd.to_datetime(assigned["date"]), assigned["minute"].astype(int)))
    add("every assignment uses a rostered slot of that doctor", all(k in sch_keys for k in keys))
    home = inp.doctors.set_index("doctor_id")
    appt = inp.appointments.set_index("appointment_id")
    a_clinic = appt.loc[assigned["appointment_id"], "clinic_id"].to_numpy()
    d_clinic = (home.loc[assigned["doctor_id"], "branch_id"] + "|" + home.loc[assigned["doctor_id"], "department_id"]).to_numpy()
    add("every appointment stays with a doctor of its own branch and department", (a_clinic == d_clinic).all())
    add("no slot is double-booked", not pd.Series(keys).duplicated().any())
    add("no appointment on a Sunday or public holiday",
        pd.to_datetime(assigned["date"]).isin(set(inp.doctor_days["date"])).all() and
        (pd.to_datetime(assigned["date"]).dt.day_of_week != 6).all())
    add("appointments keep their original date", (appt.loc[assigned["appointment_id"], "date"].to_numpy() ==
                                                  pd.to_datetime(assigned["date"]).to_numpy()).all())
    expected = set(inp.appointments.loc[inp.appointments["date"].isin(days), "appointment_id"])
    got = list(assigned["appointment_id"]) + list(unserved["appointment_id"])
    add("every actual appointment is either assigned once or reported unserved",
        len(got) == len(set(got)) and set(got) == expected, f"{len(assigned):,} assigned, {len(unserved):,} unserved")
    per_dd = assigned.groupby(["doctor_id", "date"]).size().rename("n").reset_index()
    per_dd = per_dd.merge(inp.doctor_days[["doctor_id", "date", "K"]], on=["doctor_id", "date"], how="left")
    add("no doctor-day exceeds its rostered slots (working hours)", (per_dd["n"] <= per_dd["K"]).all())
    if kept is not None:
        kk = set(zip(kept.loc[kept["keep"] == 1, "doctor_id"], kept.loc[kept["keep"] == 1, "date"]))
        add("only kept doctor-days receive appointments", all((d, t) in kk for d, t in zip(per_dd["doctor_id"], per_dd["date"])))
        base = inp.doctor_days[inp.doctor_days["date"].isin(days)]
        k2 = kept.drop(columns=["clinic_id"], errors="ignore").merge(base[["doctor_id", "date", "K"]], on=["doctor_id", "date"], how="left", suffixes=("", "_roster"))
        base_cap = base.groupby(["clinic_id", "date"])["K"].sum()
        kept_cap = k2[k2["keep"] == 1].merge(base[["doctor_id", "date", "clinic_id"]], on=["doctor_id", "date"]) \
            .groupby(["clinic_id", "date"])["K"].sum().reindex(base_cap.index, fill_value=0)
        released = base_cap - kept_cap
        add("kept doctor-days are real roster entries with their rostered slot count",
            k2["K_roster"].notna().all() and (k2["K"] == k2["K_roster"]).all() and kept["keep"].isin([0, 1]).all())
        add("released capacity is between 0 and the rostered capacity for every clinic-day",
            bool(((released >= 0) & (released <= base_cap)).all()), f"{int(released.sum()):,} slots released")
    add("counts are non-negative integers", pd.api.types.is_integer_dtype(assigned["minute"]) and (assigned["minute"] >= DAY_START).all())
    return c


def validate_plan(plan: pd.DataFrame, days: pd.DataFrame, inp: OpsInputs, label: str) -> list[dict]:
    """Checks on the optimiser's own planned allocation (forecast demand)."""
    c = []
    add = lambda name, ok, detail="": c.append({"stage": f"plan:{label}", "check": name, "passed": bool(ok), "detail": str(detail)})
    merged = plan.merge(inp.doctor_days[["doctor_id", "date", "K", "clinic_id"]], on=["doctor_id", "date"], how="left",
                        suffixes=("", "_roster"))
    add("plan uses only rostered doctor-days", merged["K_roster"].notna().all())
    add("planned appointments <= slots of kept doctor-days", (plan["planned"] <= plan["K"] * plan["keep"]).all())
    add("planned values are non-negative integers", (plan[["keep", "planned"]] >= 0).all().all() and
        all(pd.api.types.is_integer_dtype(plan[col]) for col in ["keep", "planned"]))
    served = plan.groupby(["clinic_id", "date"])["planned"].sum()
    d = days.set_index(["clinic_id", "date"])
    bal = served.reindex(d.index).fillna(0) + d["unserved_planned"] + d["extra_capacity"]
    add("planned + extra + unserved = planning demand (unserved computed correctly)", (bal == d["demand"]).all())
    add("kept capacity <= baseline capacity", (d["kept_capacity"] <= d["baseline_capacity"]).all())
    return c


# ============================================================================ 7. waiting-time simulation
@dataclass
class SimDraws:
    """Common random numbers: the same standard draws are used for an appointment in every scenario."""
    ids: np.ndarray
    z_arrival: np.ndarray
    z_duration: np.ndarray
    u_buffer: np.ndarray


def make_draws(appointment_ids, n_rep: int = N_REPLICATES, seed: int = SEED) -> list[SimDraws]:
    ids = np.sort(np.asarray(appointment_ids))
    out = []
    for r in range(n_rep):
        rng = np.random.default_rng([seed, r])
        out.append(SimDraws(ids, rng.standard_normal(len(ids)), rng.standard_normal(len(ids)), rng.random(len(ids))))
    return out


def simulate_waits(assigned: pd.DataFrame, inp: OpsInputs, draws: SimDraws, params: dict | None = None):
    """Module 1 queue: completed patients arrive at slot + deviation, are served in slot order by one doctor who
    starts at 08:00, each consultation lasts the department duration + noise, then a turnover buffer.
    Returns (per-appointment waits, per-doctor-day overrun). Vectorised over doctor-days."""
    p = {**SIM_BASE, **(params or {})}
    c = assigned[assigned["status"] == "Completed"]
    base = c["department_id"].map(inp.departments.set_index("department_id")["standard_duration_min"]).to_numpy(float)
    idx = np.searchsorted(draws.ids, c["appointment_id"].to_numpy())
    dev = np.clip(np.round(p["arrival_mean"] + p["arrival_sd"] * draws.z_arrival[idx]), p["arrival_min"], p["arrival_max"])
    dur = np.clip(np.round(base + p["duration_shift"] + p["duration_sd"] * draws.z_duration[idx]),
                  p["duration_min"], p["duration_max"])
    buf = p["buffer_min"] + np.floor(draws.u_buffer[idx] * (p["buffer_max"] - p["buffer_min"] + 1))
    df = pd.DataFrame({"appointment_id": c["appointment_id"].to_numpy(), "doctor_id": c["doctor_id"].to_numpy(),
                       "date": pd.to_datetime(c["date"]).to_numpy(), "minute": c["minute"].to_numpy(float),
                       "arrival": c["minute"].to_numpy(float) + dev, "dur": dur, "buf": buf})
    df = df.sort_values(["doctor_id", "date", "minute", "appointment_id"]).reset_index(drop=True)
    grp = df.groupby(["doctor_id", "date"], sort=False)
    dd_id = grp.ngroup().to_numpy()
    pos = grp.cumcount().to_numpy()
    n_dd, width = dd_id.max() + 1 if len(df) else 0, (pos.max() + 1 if len(df) else 0)
    arr = np.full((n_dd, width), np.nan); dur_m = np.zeros((n_dd, width)); buf_m = np.zeros((n_dd, width))
    arr[dd_id, pos] = df["arrival"]; dur_m[dd_id, pos] = df["dur"]; buf_m[dd_id, pos] = df["buf"]
    avail = np.full(n_dd, float(DAY_START))
    last_end = np.full(n_dd, np.nan)
    wait = np.full((n_dd, width), np.nan)
    for k in range(width):
        valid = ~np.isnan(arr[:, k])
        start = np.maximum(arr[:, k], avail)
        end = start + dur_m[:, k]
        wait[valid, k] = (start - arr[:, k])[valid]
        last_end = np.where(valid, end, last_end)
        avail = np.where(valid, end + buf_m[:, k], avail)
    df["simulated_wait"] = wait[dd_id, pos]
    keys = grp.size().reset_index()[["doctor_id", "date"]]
    keys["last_end"] = last_end
    keys = keys.merge(inp.doctor_days[["doctor_id", "date", "close_minute"]], on=["doctor_id", "date"], how="left")
    keys["overrun"] = (keys["last_end"] - keys["close_minute"]).clip(lower=0)
    return df[["appointment_id", "doctor_id", "date", "simulated_wait"]], keys


def wait_summary(assigned: pd.DataFrame, inp: OpsInputs, draws: list[SimDraws], params=None, kept_days: int | None = None) -> dict:
    """Mean over replicates of the key simulated queue measures (with the replicate range)."""
    stats = []
    for dr in draws:
        w, o = simulate_waits(assigned, inp, dr, params)
        n_days = kept_days if kept_days is not None else assigned.groupby(["doctor_id", "date"]).ngroups
        stats.append({"mean_wait": w["simulated_wait"].mean(), "p90_wait": w["simulated_wait"].quantile(0.9),
                      "share_wait_over_30_pct": (w["simulated_wait"] > 30).mean() * 100,
                      "overrun_days_pct": (o["overrun"] > 0).sum() / max(n_days, 1) * 100,
                      "mean_overrun_minutes": o["overrun"].mean()})
    s = pd.DataFrame(stats)
    out = s.mean().to_dict()
    out.update({f"{k}_rep_min": v for k, v in s.min().items()})
    out.update({f"{k}_rep_max": v for k, v in s.max().items()})
    return out


def simulator_validation(inp: OpsInputs, draws: list[SimDraws]) -> pd.DataFrame:
    """Baseline, full year: simulated waits (Module 1 rules, our random numbers) vs the OBSERVED synthetic waits."""
    base = baseline_assignment(inp, inp.doctor_days["date"].unique())
    obs = inp.appointments[inp.appointments["status"] == "Completed"]
    rows = []
    sims = [simulate_waits(base, inp, dr)[0].merge(obs[["appointment_id", "department_id"]], on="appointment_id")
            for dr in draws]
    obs_over = observed_overrun(inp)
    for dep, g in obs.groupby("department_id"):
        means = [s.loc[s["department_id"] == dep, "simulated_wait"].mean() for s in sims]
        rows.append({"department_id": dep, "observed_mean_wait": g["waiting_time_minutes"].mean(),
                     "simulated_mean_wait": float(np.mean(means)), "simulated_min_of_replicates": float(np.min(means)),
                     "simulated_max_of_replicates": float(np.max(means)),
                     "observed_p90_wait": g["waiting_time_minutes"].quantile(0.9),
                     "simulated_p90_wait": float(np.mean([s.loc[s["department_id"] == dep, "simulated_wait"].quantile(0.9) for s in sims]))})
    t = pd.DataFrame(rows)
    allw = [s["simulated_wait"].mean() for s in sims]
    overs = [simulate_waits(base, inp, dr)[1] for dr in draws[:5]]
    t.loc[len(t)] = {"department_id": "ALL", "observed_mean_wait": obs["waiting_time_minutes"].mean(),
                     "simulated_mean_wait": float(np.mean(allw)), "simulated_min_of_replicates": float(np.min(allw)),
                     "simulated_max_of_replicates": float(np.max(allw)),
                     "observed_p90_wait": obs["waiting_time_minutes"].quantile(0.9),
                     "simulated_p90_wait": float(np.mean([s["simulated_wait"].quantile(0.9) for s in sims]))}
    t["observed_within_replicate_range"] = (t["observed_mean_wait"] >= t["simulated_min_of_replicates"] - 0.05) & \
                                           (t["observed_mean_wait"] <= t["simulated_max_of_replicates"] + 0.05)
    t.attrs["observed_overrun_days_pct"] = float((obs_over["overrun"] > 0).mean() * 100)
    t.attrs["simulated_overrun_days_pct"] = float(np.mean([(o["overrun"] > 0).sum() / len(inp.doctor_days) * 100 for o in overs]))
    return t


# ============================================================================ 8. scenarios
def planning_demand(inp: OpsInputs, policy: str, multiplier: float = 1.0) -> pd.DataFrame:
    f = inp.forecasts[inp.forecasts["series_level"] == "branch_department"]
    col = POLICIES[policy]
    return pd.DataFrame({"clinic_id": f["series_id"], "date": f["target_date"], "week": f["week"], "period": f["period"],
                         "demand": np.ceil(f[col].to_numpy() * multiplier - 1e-9).astype(int)})


def run_roster_scenario(inp: OpsInputs, policy: str, period: str | None, multiplier: float = 1.0,
                        allow_unserved=True, allow_extra=False, keep_coverage=True):
    """S2 (and S4): one MILP per clinic and planning week. Weeks are the Sunday-origin forecast weeks."""
    dem = planning_demand(inp, policy, multiplier)
    if period:
        dem = dem[dem["period"] == period]
    plans, days, status = [], [], []
    dd_all = inp.doctor_days.set_index(["clinic_id", "date"]).sort_index()
    for (clinic, week), g in dem.groupby(["clinic_id", "week"]):
        demand = g.set_index("date")["demand"]
        rows = dd_all.loc[[(clinic, d) for d in demand.index if (clinic, d) in dd_all.index]].reset_index()
        res = roster_model(rows[["doctor_id", "date", "K"]] if len(rows) else pd.DataFrame(columns=["doctor_id", "date", "K"]),
                           demand, keep_coverage=keep_coverage, allow_unserved=allow_unserved, allow_extra=allow_extra)
        status.append({"clinic_id": clinic, "week": week, "status": res["status"],
                       "stage_values": res["stage_values"], "priorities_preserved": res["priorities_preserved"]})
        if res["status"] == "optimal":
            plans.append(res["doctor_days"].assign(clinic_id=clinic, week=week))
            days.append(res["days"].assign(clinic_id=clinic, week=week))
    plan = pd.concat(plans, ignore_index=True) if plans else pd.DataFrame(columns=["doctor_id", "date", "K", "keep", "planned", "clinic_id", "week"])
    day = pd.concat(days, ignore_index=True) if days else pd.DataFrame()
    plan["date"] = pd.to_datetime(plan["date"])
    plan = plan.astype({"K": int, "keep": int, "planned": int})
    if len(day):
        day["date"] = pd.to_datetime(day["date"])
    return plan, day, pd.DataFrame(status)


def roster_kpis(inp: OpsInputs, assigned: pd.DataFrame, unserved: pd.DataFrame, kept: pd.DataFrame | None,
                period_days, label: str, draws: list[SimDraws] | None) -> dict:
    """Scenario KPIs on ACTUAL demand (same appointments for every scenario)."""
    days = set(pd.to_datetime(list(period_days)))
    base_dd = inp.doctor_days[inp.doctor_days["date"].isin(days)]
    if kept is None:
        kept_dd = base_dd[["doctor_id", "date", "K"]]
    else:
        kept_dd = kept[kept["keep"] == 1][["doctor_id", "date", "K"]]
    slots = int(kept_dd["K"].sum())
    booked = len(assigned)
    completed = int((assigned["status"] == "Completed").sum())
    load = assigned.groupby("doctor_id").size().reindex(base_dd["doctor_id"].unique(), fill_value=0)
    cap_doc = kept_dd.groupby("doctor_id")["K"].sum().reindex(load.index, fill_value=0)
    util_doc = (load / cap_doc.where(cap_doc > 0)) * 100
    clinic = inp.doctors.set_index("doctor_id").loc[load.index].pipe(lambda d: d["branch_id"] + "|" + d["department_id"])
    within = pd.DataFrame({"load": load, "clinic": clinic}).groupby("clinic")["load"]
    multi = within.transform("size") > 1
    rel_dev = (load - within.transform("mean")).abs() / within.transform("mean").replace(0, np.nan)
    out = {"scenario": label, "rostered_slots_baseline": int(base_dd["K"].sum()), "slots_retained": slots,
           "slots_released": int(base_dd["K"].sum()) - slots, "doctor_days_retained": len(kept_dd),
           "doctor_days_released": len(base_dd) - len(kept_dd), "actual_bookings": booked + len(unserved),
           "served_bookings": booked, "unserved_bookings": len(unserved),
           "unserved_pct": len(unserved) / max(booked + len(unserved), 1) * 100, "unused_slots": slots - booked,
           "booked_utilisation_pct": booked / max(slots, 1) * 100, "attended_utilisation_pct": completed / max(slots, 1) * 100,
           "doctor_util_min_pct": float(util_doc.min()), "doctor_util_max_pct": float(util_doc.max()),
           "doctor_util_cv_pct": float(util_doc.std() / util_doc.mean() * 100),
           "within_clinic_mean_abs_load_dev_pct": float(rel_dev[multi].mean() * 100),
           "max_doctor_day_bookings": int(assigned.groupby(["doctor_id", "date"]).size().max()),
           "appointments_moved_doctor": int(assigned["moved_doctor"].sum()),
           "appointments_moved_time": int(assigned["moved_time"].sum())}
    if draws:
        w = wait_summary(assigned, inp, draws, kept_days=len(kept_dd))
        out.update({f"sim_{k}": v for k, v in w.items() if not k.endswith(("_rep_min", "_rep_max"))})
        out.update({"sim_mean_wait_rep_min": w["mean_wait_rep_min"], "sim_mean_wait_rep_max": w["mean_wait_rep_max"]})
    return out


def run_balancing(inp: OpsInputs, period_days) -> tuple[pd.DataFrame, pd.DataFrame]:
    """S3 for every clinic with >= 2 doctors (single-doctor clinics have nothing to balance)."""
    days = set(pd.to_datetime(list(period_days)))
    dd = inp.doctor_days[inp.doctor_days["date"].isin(days)]
    b = inp.appointments[inp.appointments["date"].isin(days)].groupby(["clinic_id", "date"]).size()
    allocs, status = [], []
    for clinic, g in dd.groupby("clinic_id"):
        if g["doctor_id"].nunique() < 2:
            continue
        res = balancing_model(g[["doctor_id", "date", "K"]], b.loc[clinic] if clinic in b.index.get_level_values(0) else pd.Series(dtype=int))
        status.append({"clinic_id": clinic, "status": res["status"], "stage_values": res["stage_values"],
                       "priorities_preserved": res["priorities_preserved"]})
        if res["allocation"] is not None:
            allocs.append(res["allocation"].assign(clinic_id=clinic))
    return pd.concat(allocs, ignore_index=True), pd.DataFrame(status)


# ============================================================================ 9. orchestration
def _round(df: pd.DataFrame, n: int = 4) -> pd.DataFrame:
    return df.round({c: n for c in df.columns if pd.api.types.is_float_dtype(df[c])})


def run(raw_dir=RAW_DIR, forecast_dir=FORECAST_DIR, report_dir=REPORT_DIR, config_dir=CONFIG_DIR,
        n_rep: int = N_REPLICATES, verbose=True) -> dict:
    report_dir.mkdir(parents=True, exist_ok=True)
    config_dir.mkdir(parents=True, exist_ok=True)
    inp = load_inputs(raw_dir, forecast_dir)
    checks = input_checks(inp)
    draws = make_draws(inp.appointments["appointment_id"], n_rep)
    log = (lambda *a: print(*a)) if verbose else (lambda *a: None)

    # ---- S1 baseline + capacity gap + simulator check
    log("Baseline KPIs, capacity gap and simulator validation")
    base = baseline_reports(inp)
    gap = capacity_gap(inp)
    sim_val = simulator_validation(inp, draws)
    checks.append({"stage": "simulation", "check": "simulated baseline mean wait matches observed synthetic waits "
                   "(observed mean inside the replicate range, every department)",
                   "passed": bool(sim_val["observed_within_replicate_range"].all()), "detail": ""})
    a = inp.appointments
    checks.append({"stage": "baseline", "check": "baseline booked utilisation recomputed from raw rows",
                   "passed": bool(np.isclose(base["by_branch"]["booked"].sum() / base["by_branch"]["slots"].sum(),
                                             len(a) / len(inp.schedules))),
                   "detail": f"{len(a) / len(inp.schedules) * 100:.2f}%"})

    periods = {p: sorted(inp.forecasts.loc[inp.forecasts["period"] == p, "target_date"].unique()) for p in ["validation", "test"]}

    # ---- policy comparison on VALIDATION (S2 with each planning policy)
    log("Validation: comparing planning policies")
    policy_rows, val_plans = [], {}
    base_val = baseline_assignment(inp, periods["validation"])
    policy_rows.append({"policy": "baseline (no change)", **roster_kpis(inp, base_val, base_val.iloc[:0], None,
                                                                         periods["validation"], "S1", draws)})
    for pol in POLICIES:
        plan, day, st = run_roster_scenario(inp, pol, "validation")
        assigned, unserved = realise(inp, plan, periods["validation"])
        checks += validate_assignment(assigned, unserved, plan, inp, periods["validation"], f"S2-{pol}-validation")
        checks += validate_plan(plan, day, inp, f"S2-{pol}-validation")
        checks.append({"stage": f"plan:S2-{pol}-validation", "check": "all MILPs optimal and higher priorities preserved",
                       "passed": bool((st["status"] == "optimal").all() and st["priorities_preserved"].all()),
                       "detail": f"{len(st)} models"})
        policy_rows.append({"policy": pol, **roster_kpis(inp, assigned, unserved, plan, periods["validation"],
                                                         f"S2-{pol}", draws),
                            "planned_unserved": int(day["unserved_planned"].sum())})
        val_plans[pol] = plan
    policy_cmp = pd.DataFrame(policy_rows)

    # ---- freeze the planning policy BEFORE the test period is evaluated
    frozen = {"policy": DEFAULT_POLICY, "reason": "approved conservative default (upper-95 forecast bound); "
              "validation comparison recorded for transparency", "keep_coverage": True,
              "objective_order": ["min unserved planned demand", "min retained slots", "min max doctor load"],
              "validation_policy_comparison": _round(policy_cmp[["policy", "slots_retained", "unserved_bookings",
                                                                 "booked_utilisation_pct"]], 3).to_dict("records")}
    frozen_hash = hashlib.sha256(json.dumps(frozen, sort_keys=True, default=str).encode()).hexdigest()

    # ---- TEST: all scenarios on identical actual demand
    log(f"Test: scenarios with frozen policy {DEFAULT_POLICY}")
    tdays = periods["test"]
    scen, saved = [], {}
    s1 = baseline_assignment(inp, tdays)
    scen.append(roster_kpis(inp, s1, s1.iloc[:0], None, tdays, "S1 baseline", draws))
    saved["S1_baseline"] = s1
    plan2, day2, st2 = run_roster_scenario(inp, DEFAULT_POLICY, "test")
    s2, u2 = realise(inp, plan2, tdays)
    checks += validate_plan(plan2, day2, inp, "S2-test")
    checks += validate_assignment(s2, u2, plan2, inp, tdays, "S2-test")
    checks.append({"stage": "plan:S2-test", "check": "all MILPs optimal and higher priorities preserved",
                   "passed": bool((st2["status"] == "optimal").all() and st2["priorities_preserved"].all()),
                   "detail": f"{len(st2)} models"})
    scen.append(roster_kpis(inp, s2, u2, plan2, tdays, f"S2 demand-aware roster ({DEFAULT_POLICY})", draws))
    saved["S2_demand_aware_roster"] = s2
    alloc3, st3 = run_balancing(inp, tdays)
    s3, u3 = realise(inp, inp.doctor_days[inp.doctor_days["date"].isin(tdays)].assign(keep=1), tdays,
                     quotas=pd.concat([alloc3, _single_doctor_quotas(inp, tdays)], ignore_index=True))
    checks += validate_assignment(s3, u3, None, inp, tdays, "S3-test")
    checks.append({"stage": "plan:S3-test", "check": "all balancing MILPs optimal, priorities preserved, x within "
                   "[floor, ceil] of the proportional target and <= K",
                   "passed": bool((st3["status"] == "optimal").all() and st3["priorities_preserved"].all() and
                                  (alloc3["allocated"] >= np.floor(alloc3["target_daily"] + 1e-9)).all() and
                                  (alloc3["allocated"] <= np.ceil(alloc3["target_daily"] - 1e-9)).all() and
                                  (alloc3["allocated"] <= alloc3["K"]).all()), "detail": f"{len(st3)} clinics"})
    realised3 = s3.groupby(["doctor_id", "date"]).size().rename("n").reset_index().merge(
        alloc3, on=["doctor_id", "date"], how="inner")
    checks.append({"stage": "plan:S3-test", "check": "realised doctor-day bookings equal the balanced allocation",
                   "passed": bool((realised3["n"] == realised3["allocated"]).all()), "detail": ""})
    scen.append(roster_kpis(inp, s3, u3, None, tdays, "S3 workload balancing", draws))
    saved["S3_workload_balancing"] = s3
    s5a = respace(s1, inp)
    s5b = respace(s2, inp)
    for lab, df_, kept_ in [("S5a respaced baseline", s5a, None), ("S5b respaced S2", s5b, plan2)]:
        checks += validate_assignment(df_, u2 if kept_ is not None else s1.iloc[:0], kept_, inp, tdays, lab)
    scen.append(roster_kpis(inp, s5a, s1.iloc[:0], None, tdays, "S5a HYPOTHETICAL respaced baseline", draws))
    scen.append(roster_kpis(inp, s5b, u2, plan2, tdays, "S5b HYPOTHETICAL respaced S2", draws))
    saved["S5a_respaced_baseline"], saved["S5b_respaced_s2"] = s5a, s5b
    scenarios = pd.DataFrame(scen)

    # ---- S4 demand shock (test weeks, hypothetical)
    log("S4 demand shocks")
    shock_rows = []
    actual_cd = inp.appointments[inp.appointments["date"].isin(tdays)].groupby(["clinic_id", "date"]).size()
    for m in SHOCK_MULTIPLIERS:
        pl, dy, st = run_roster_scenario(inp, DEFAULT_POLICY, "test", multiplier=m)               # roster only
        ple, dye, ste = run_roster_scenario(inp, DEFAULT_POLICY, "test", multiplier=m, allow_extra=True)
        _, _, sts = run_roster_scenario(inp, DEFAULT_POLICY, "test", multiplier=m, allow_unserved=False)  # must serve all
        checks.append({"stage": "S4", "check": f"x{m}: models optimal with priorities preserved",
                       "passed": bool((st["status"] == "optimal").all() and (ste["status"] == "optimal").all() and
                                      st["priorities_preserved"].all() and ste["priorities_preserved"].all()), "detail": ""})
        kept_cap = dy.set_index(["clinic_id", "date"])["kept_capacity"]
        scaled_actual = np.round(actual_cd * m).astype(int)
        realised_unserved = (scaled_actual - kept_cap.reindex(scaled_actual.index).fillna(0)).clip(lower=0).sum()
        rostered = ~dy["no_roster_day"]
        short_weeks = dy[rostered].groupby(["clinic_id", "week"])["unserved_planned"].sum().gt(0).sum()
        shock_rows.append({
            "multiplier": m, "planning_demand": int(dy["demand"].sum()), "baseline_slots": int(dy["baseline_capacity"].sum()),
            "slots_retained": int(dy["kept_capacity"].sum()),
            "planned_unserved_on_rostered_days": int(dy.loc[rostered, "unserved_planned"].sum()),
            "planned_unserved_on_unrostered_days": int(dy.loc[~rostered, "unserved_planned"].sum()),
            "clinic_weeks_infeasible_if_all_demand_must_be_served": int((sts["status"] == "infeasible").sum()),
            "clinic_weeks_short_on_rostered_days": int(short_weeks),
            "clinic_weeks_total": len(sts),
            "extra_slots_needed_on_rostered_days_hypothetical": int(dye.loc[~dye["no_roster_day"], "extra_capacity"].sum()),
            "extra_slots_needed_on_unrostered_days_hypothetical": int(dye.loc[dye["no_roster_day"], "extra_capacity"].sum()),
            "extra_doctor_day_equivalents_rostered_days": float(dye.loc[~dye["no_roster_day"], "extra_capacity"].sum() / 16),
            "scaled_actual_bookings": int(scaled_actual.sum()), "realised_unserved_scaled_actual": int(realised_unserved),
            "clinics_short_on_rostered_days": int(dy[rostered].groupby("clinic_id")["unserved_planned"].sum().gt(0).sum())})
    shocks = pd.DataFrame(shock_rows)

    # ---- sensitivity of the simulation (baseline vs S2 vs S5b on test)
    log("Simulation sensitivity")
    sens_rows = []
    few = draws[: max(5, n_rep // 4)]
    for name, par in {"base (Module 1 rules)": {}, **SENSITIVITY}.items():
        row = {"assumption": name}
        for lab, df_ in [("S1", s1), ("S2", s2), ("S5b", s5b)]:
            w = wait_summary(df_, inp, few, par)
            row[f"{lab}_mean_wait"] = w["mean_wait"]
            row[f"{lab}_overrun_days_pct"] = w["overrun_days_pct"]
        row["S2_minus_S1_wait"] = row["S2_mean_wait"] - row["S1_mean_wait"]
        row["S5b_minus_S2_wait"] = row["S5b_mean_wait"] - row["S2_mean_wait"]
        sens_rows.append(row)
    sensitivity = pd.DataFrame(sens_rows)
    checks.append({"stage": "simulation", "check": "direction of the S2-vs-S1 simulated wait change is the same under "
                   "every sensitivity assumption", "passed": bool(np.sign(sensitivity["S2_minus_S1_wait"]).nunique() == 1),
                   "detail": ""})

    # ---- KPI cross-checks and reproducibility
    s1row = scenarios.iloc[0]
    tb = inp.appointments[inp.appointments["date"].isin(tdays)]
    checks.append({"stage": "kpi", "check": "S1 booked utilisation equals raw bookings / raw slots on test days",
                   "passed": bool(np.isclose(s1row["booked_utilisation_pct"],
                                             len(tb) / inp.schedules["date"].isin(tdays).sum() * 100)), "detail": ""})
    checks.append({"stage": "kpi", "check": "every scenario serves or reports every actual test booking",
                   "passed": bool((scenarios["served_bookings"] + scenarios["unserved_bookings"] == len(tb)).all()),
                   "detail": f"{len(tb):,} bookings"})
    plan_again, _, _ = run_roster_scenario(inp, DEFAULT_POLICY, "test")
    checks.append({"stage": "reproducibility", "check": "re-solving S2 gives an identical plan",
                   "passed": bool(plan_again.equals(plan2)), "detail": ""})
    after = {f"raw/{n}": file_sha256(raw_dir / n) for n in ["doctor_schedules.csv", "doctors.csv", "departments.csv",
                                                            "branches.csv", "appointments.csv"]}
    after.update({f"forecasting/{n}": file_sha256(forecast_dir / n) for n in FORECAST_FILES})
    checks.append({"stage": "inputs", "check": "raw data and Module 5 forecasts unchanged", "passed": after == inp.hashes,
                   "detail": ""})

    # ---- save
    log("Saving reports")
    r = lambda df, name: _round(df).to_csv(report_dir / name, index=False)
    r(base["by_clinic"].assign(clinic_name=lambda t: t["clinic_id"].map(inp.clinic_names)), "baseline_capacity_by_clinic.csv")
    r(base["by_branch"], "baseline_capacity_by_branch.csv")
    r(base["by_department"], "department_utilisation.csv")
    r(base["by_doctor"], "doctor_workload_baseline.csv")
    r(base["weekday_hour"], "peak_periods_weekday_hour.csv")
    r(base["peak_days"], "peak_days.csv")
    r(base["network_daily"], "baseline_network_daily.csv")
    r(base["clinic_day_ratio_distribution"], "demand_to_capacity_distribution_by_clinic.csv")
    r(pd.concat([base["status_by_weekday"].assign(dimension="weekday").rename(columns={"weekday": "value"}),
                 base["status_by_hour"].assign(dimension="hour").rename(columns={"hour": "value"})]), "status_patterns.csv")
    r(gap, "capacity_gap.csv")
    gap_summary = (gap.groupby(["period", "series_level", "condition"]).size().unstack(fill_value=0).reset_index())
    r(gap_summary, "capacity_gap_summary.csv")
    horizon_cap = gap[gap["series_level"] == "total"].groupby("horizon")[["capacity", "forecast", "upper_95", "actual"]].sum().reset_index()
    horizon_cap["headroom_vs_upper95_pct"] = (horizon_cap["capacity"] - horizon_cap["upper_95"]) / horizon_cap["capacity"] * 100
    r(horizon_cap, "capacity_by_forecast_horizon.csv")
    r(policy_cmp, "policy_comparison_validation.csv")
    r(scenarios, "scenario_comparison_test.csv")
    r(shocks, "demand_shock_s4_test.csv")
    r(sensitivity, "simulation_sensitivity_test.csv")
    r(sim_val, "simulator_validation_baseline.csv")
    r(plan2, "allocation_s2_doctor_days_test.csv")
    r(day2, "allocation_s2_clinic_days_test.csv")
    r(alloc3, "allocation_s3_balancing_test.csv")
    for name, df_ in saved.items():
        r(df_.drop(columns=["clinic_id"], errors="ignore"), f"assignments_{name}_test.csv")
    r(u2, "unserved_s2_test.csv")
    wl = []
    for name, df_ in saved.items():
        if name.startswith("S5"):
            continue
        kept_ = plan2 if name.startswith("S2") else None
        cap = (kept_[kept_["keep"] == 1] if kept_ is not None else inp.doctor_days[inp.doctor_days["date"].isin(tdays)])
        t = (df_.groupby("doctor_id").size().rename("bookings").to_frame()
             .join(cap.groupby("doctor_id")["K"].sum().rename("slots"), how="outer").fillna(0))
        t["utilisation_pct"] = t["bookings"] / t["slots"].replace(0, np.nan) * 100
        wl.append(t.reset_index().assign(scenario=name))
    r(pd.concat(wl, ignore_index=True), "doctor_workload_scenarios_test.csv")
    (report_dir / "constraint_validation.json").write_text(json.dumps(checks, indent=2, default=str))
    config = {
        "data_note": "SYNTHETIC data (Module 1 simulation). Results are simulated decision support, not real hospital outcomes.",
        "solver": f"scipy.optimize.milp (HiGHS), scipy {scipy.__version__}", "lexicographic": True,
        "frozen_selection": frozen, "frozen_sha256": frozen_hash, "periods": {k: [str(v[0])[:10], str(v[-1])[:10]] for k, v in periods.items()},
        "forecast_source": {"files": FORECAST_FILES, "model": FORECAST_MODEL,
                            "why": "the selected Module 5 model uses the roster (forecast capped at slots), which would make a "
                                   "capacity comparison circular; the fallback model uses only past demand and the calendar"},
        "planning_cadence": "forecasts made on Sunday for Monday-Saturday (horizons 1-6)",
        "classification_rules": classify_capacity.__doc__, "simulation_rules": SIM_BASE, "sensitivity": SENSITIVITY,
        "replicates": n_rep, "common_random_numbers": True, "seed": SEED, "shock_multipliers": list(SHOCK_MULTIPLIERS),
        "input_sha256": inp.hashes,
    }
    (config_dir / "config_metadata.json").write_text(json.dumps(config, indent=2, default=str))
    final = {"data_note": config["data_note"], "frozen_sha256": frozen_hash, "policy": DEFAULT_POLICY,
             "scenarios_test": _round(scenarios, 3).to_dict("records"),
             "checks_passed": int(sum(c["passed"] for c in checks)), "checks_total": len(checks)}
    (report_dir / "final_metrics.json").write_text(json.dumps(final, indent=2, default=float))
    return {"inp": inp, "base": base, "gap": gap, "gap_summary": gap_summary, "horizon_cap": horizon_cap,
            "sim_val": sim_val, "policy_cmp": policy_cmp, "scenarios": scenarios, "shocks": shocks,
            "sensitivity": sensitivity, "plan2": plan2, "day2": day2, "alloc3": alloc3, "saved": saved, "u2": u2,
            "checks": checks, "config": config, "frozen": frozen, "periods": periods, "status2": st2, "status3": st3}


def _single_doctor_quotas(inp: OpsInputs, period_days) -> pd.DataFrame:
    """Single-doctor clinics: the only doctor keeps all bookings (nothing to balance)."""
    days = set(pd.to_datetime(list(period_days)))
    dd = inp.doctor_days[inp.doctor_days["date"].isin(days)]
    single = dd.groupby("clinic_id")["doctor_id"].transform("nunique") == 1
    b = inp.appointments[inp.appointments["date"].isin(days)].groupby(["doctor_id", "date"]).size().rename("allocated")
    return dd[single][["doctor_id", "date", "K"]].join(b, on=["doctor_id", "date"]).fillna({"allocated": 0}).astype({"allocated": int})


def main() -> int:
    out = run()
    failed = [c for c in out["checks"] if not c["passed"]]
    cols = ["scenario", "slots_retained", "slots_released", "unserved_bookings", "booked_utilisation_pct",
            "doctor_util_cv_pct", "sim_mean_wait", "sim_overrun_days_pct"]
    print(out["scenarios"][cols].round(2).to_string(index=False))
    print(f"Checks passed: {len(out['checks']) - len(failed)}/{len(out['checks'])}")
    for c in failed:
        print(f"  FAIL [{c['stage']}] {c['check']}: {c['detail']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.path.insert(0, str(SRC_DIR))
    import operations_optimization
    sys.exit(operations_optimization.main())
