"""MedInsight Analytics - Module 5: daily appointment demand forecasting (1-7 days ahead).

Input (read-only): data/processed/module3/demand_forecasting_dataset.csv
    one row per (series, date); 45 series = network total (1) + branches (4) + departments (8)
    + branch x department pairs (32); 365 dates (2025); target `scheduled_appointments` =
    all bookings for that date, whatever their later outcome (Module 3 definition, unchanged).

Forecasting set-up
    origin t      : the end of day t. Everything dated <= t is known.
    horizon h     : 1..7 days. The target date is d = t + h.
    evaluation    : rolling origin (one origin per day). Train -> validation (selection) -> test (once).
    known future  : the calendar (weekday, Sundays, public holidays). The "roster" models ALSO use the
                    doctor roster (available_slots) of the target date, assumed published >= 7 days ahead.

Writes models/forecasting/ and reports/forecasting/. Run from the project root:
    venv/bin/python src/demand_forecasting.py
"""
from __future__ import annotations

import hashlib
import json
import sys
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from scipy.optimize import minimize
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor

SRC_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SRC_DIR.parent
DATA_PATH = PROJECT_ROOT / "data" / "processed" / "module3" / "demand_forecasting_dataset.csv"
MODEL_DIR = PROJECT_ROOT / "models" / "forecasting"
REPORT_DIR = PROJECT_ROOT / "reports" / "forecasting"
SEED = 42
HORIZONS = tuple(range(1, 8))
SEASON = 7
MIN_HISTORY_DAYS = 28          # an origin needs 4 weeks of history (4 same-weekday lags)
TARGET = "scheduled_appointments"
LEVELS = ["total", "branch", "department", "branch_department"]
REQUIRED_COLUMNS = ["series_level", "series_id", "series_name", "date", TARGET, "available_slots",
                    "is_operating_day", "is_public_holiday", "day_of_week", "split"]
INTERVAL_LEVELS = {"80": (0.10, 0.90), "95": (0.025, 0.975)}
SELECTION_TOLERANCE = 0.02     # models within 2% of the best validation score count as tied


# ============================================================================ 1. data loading & validation
def validate_demand_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Check and return a sorted copy of a long demand frame. Raises ValueError on any problem.
    Checks: required columns, parseable dates, no duplicate (series, date), no missing dates inside a series,
    identical date range for every series, non-negative integer demand."""
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Missing columns: {missing}")
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"], format="%Y-%m-%d")
    dup = out.duplicated(["series_id", "date"])
    if dup.any():
        raise ValueError(f"{int(dup.sum())} duplicate (series_id, date) rows, e.g. "
                         f"{out.loc[dup, ['series_id', 'date']].iloc[0].tolist()}")
    if (out[TARGET] < 0).any() or not np.allclose(out[TARGET], out[TARGET].round()):
        raise ValueError("Demand must be non-negative whole numbers")
    out = out.sort_values(["series_id", "date"]).reset_index(drop=True)
    ranges = out.groupby("series_id")["date"].agg(["min", "max", "size"])
    if ranges["min"].nunique() != 1 or ranges["max"].nunique() != 1:
        raise ValueError("Series do not share the same date range")
    expected = (ranges["max"] - ranges["min"]).dt.days + 1
    gaps = ranges.index[ranges["size"] != expected]
    if len(gaps):
        raise ValueError(f"Missing dates in series {list(gaps)[:5]}")
    return out


def load_demand(path: Path = DATA_PATH) -> pd.DataFrame:
    """Load the Module 3 demand dataset and validate it (does not modify the file)."""
    return validate_demand_frame(pd.read_csv(path))


def hierarchy_checks(df: pd.DataFrame) -> list[dict]:
    """Lower levels must add up to the network total on every date (Module 3 guarantee, re-checked)."""
    checks = []
    total = df[df["series_level"] == "total"].set_index("date")[TARGET]
    for level in ["branch", "department", "branch_department"]:
        if not (df["series_level"] == level).any():
            continue
        s = df[df["series_level"] == level].groupby("date")[TARGET].sum()
        checks.append({"check": f"{level} series sum to the network total every day",
                       "passed": bool(s.reindex(total.index).eq(total).all()), "detail": ""})
    return checks


@dataclass
class DemandData:
    """Wide (date x series) view of the data plus calendar information. Built once, reused everywhere."""
    dates: pd.DatetimeIndex
    series: pd.DataFrame              # series_id, series_level, series_name (column order of the matrices)
    y: np.ndarray                     # demand, shape (n_dates, n_series)
    slots: np.ndarray                 # roster slots, same shape
    network_closed: np.ndarray        # bool per date: Sunday or public holiday (known calendar)
    split: pd.Series                  # split label per date
    boundaries: dict = field(default_factory=dict)

    @property
    def n_dates(self):
        return len(self.dates)

    def idx(self, date) -> int:
        return int(self.dates.get_loc(pd.Timestamp(date)))


def to_wide(df: pd.DataFrame) -> DemandData:
    order = {lvl: i for i, lvl in enumerate(LEVELS)}
    series = (df[["series_id", "series_level", "series_name"]].drop_duplicates()
              .assign(_o=lambda t: t["series_level"].map(order)).sort_values(["_o", "series_id"])
              .drop(columns="_o").reset_index(drop=True))
    y = df.pivot(index="date", columns="series_id", values=TARGET)[series["series_id"]]
    slots = df.pivot(index="date", columns="series_id", values="available_slots")[series["series_id"]]
    cal = df[df["series_level"] == "total"].set_index("date").sort_index()
    closed = ((cal["day_of_week"] == 6) | (cal["is_public_holiday"] == 1)).to_numpy()
    split = cal["split"]
    bounds = {s: (split.index[split == s].min(), split.index[split == s].max()) for s in ["train", "validation", "test"]}
    return DemandData(dates=pd.DatetimeIndex(y.index), series=series, y=y.to_numpy(float),
                      slots=slots.to_numpy(float), network_closed=closed, split=split, boundaries=bounds)


# ============================================================================ 2. leakage-safe origin features
FEATURE_AVAILABILITY = pd.DataFrame([
    # feature, source dates relative to origin t (target d = t + h, 1 <= h <= 7), known at origin?
    ("horizon", "-", "design choice", True),
    ("target_day_of_week / target_is_saturday", "d (calendar)", "calendar is known in advance", True),
    ("target_network_closed", "d (calendar)", "Sundays and public holidays are published in advance", True),
    ("same_weekday_lag_1..4", "d-7, d-14, d-21, d-28 (all <= t because h <= 7)", "observed demand", True),
    ("seasonal_mean_4w", "d-7 .. d-28", "observed demand", True),
    ("weekday_history_mean", "all same-weekday dates <= d-7 <= t", "observed demand", True),
    ("last_open_value", "latest open day <= t", "observed demand", True),
    ("rolling_mean_7 / rolling_mean_28", "t-6..t / t-27..t", "observed demand", True),
    ("scale (rolling_mean_28)", "t-27..t", "observed demand", True),
    ("utilisation_mean_4w", "d-7 .. d-28 (demand / slots)", "observed demand and past roster", True),
    ("target_slots, slots_ratio_vs_last_week", "d (roster)", "ASSUMPTION: roster for the next 7 days is published by t", True),
], columns=["feature", "source dates", "basis", "available_at_origin"])

BASE_FEATURES = ["horizon", "target_day_of_week", "target_is_saturday", "level_code", "log_scale",
                 "sw_lag_1", "sw_lag_2", "sw_lag_3", "sw_lag_4", "seasonal_mean_4w", "weekday_history_mean",
                 "last_open_value", "rolling_mean_7"]
ROSTER_FEATURES = ["target_slots", "slots_ratio_vs_last_week", "utilisation_mean_4w"]


def _nanmean(stack: np.ndarray) -> np.ndarray:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)       # all-NaN slices -> NaN (handled later)
        return np.nanmean(stack, axis=0)


def build_origin_features(data: DemandData, origin_idx: np.ndarray, horizons=HORIZONS) -> pd.DataFrame:
    """One row per (origin, horizon, series). Every demand-derived value is taken from dates <= origin.
    Demand features are divided by `scale` (mean open-day demand over the 28 days ending at the origin),
    so one global model can serve series of very different sizes."""
    y_open = np.where(data.network_closed[:, None], np.nan, data.y)       # closed days carry no information
    y_df = pd.DataFrame(y_open)
    roll7 = y_df.rolling(7, min_periods=1).mean().to_numpy()            # window ends AT the row (<= t)
    roll28 = y_df.rolling(28, min_periods=1).mean().to_numpy()
    last_open = y_df.ffill().to_numpy()
    # expanding mean of the same weekday up to and including each date
    wd = data.dates.day_of_week.to_numpy()
    hist = np.full_like(y_open, np.nan)
    for w in range(7):
        rows = np.where(wd == w)[0]
        block = y_open[rows]
        csum = np.nancumsum(block, axis=0)
        cnt = np.cumsum(~np.isnan(block), axis=0)
        with np.errstate(invalid="ignore", divide="ignore"):
            hist[rows] = np.where(cnt > 0, csum / np.maximum(cnt, 1), np.nan)
    util = np.where((data.slots > 0) & ~data.network_closed[:, None], data.y / np.where(data.slots > 0, data.slots, 1), np.nan)

    n_series = data.y.shape[1]
    level_code = data.series["series_level"].map({l: i for i, l in enumerate(LEVELS)}).to_numpy()
    frames = []
    for h in horizons:
        if not 1 <= h <= 7:
            raise ValueError("Only horizons 1-7 are supported: same-weekday lags must be <= origin")
        t = np.asarray(origin_idx)
        t = t[(t >= MIN_HISTORY_DAYS - 1) & (t + h < data.n_dates)]
        d = t + h
        scale = np.maximum(roll28[t], 1.0)
        lags = [y_open[d - 7 * k] for k in range(1, 5)]                   # d-7k <= t since h <= 7
        assert np.all(d - 7 <= t)
        sw_mean = _nanmean(np.stack(lags))
        seasonal_naive = np.where(np.isnan(lags[0]), np.where(np.isnan(lags[1]), lags[2], lags[1]), lags[0])
        util_mean = _nanmean(np.stack([util[d - 7 * k] for k in range(1, 5)]))
        prev_slots = data.slots[d - 7]
        block = {
            "origin_idx": np.repeat(t, n_series), "target_idx": np.repeat(d, n_series),
            "horizon": np.full(len(t) * n_series, h),
            "series_pos": np.tile(np.arange(n_series), len(t)),
            "level_code": np.tile(level_code, len(t)),
            "target_day_of_week": np.repeat(wd[d], n_series),
            "target_is_saturday": np.repeat((wd[d] == 5).astype(int), n_series),
            "target_network_closed": np.repeat(data.network_closed[d].astype(int), n_series),
            "scale": scale.ravel(), "log_scale": np.log(scale).ravel(),
            "actual": data.y[d].ravel(),
            # raw (unscaled) baseline quantities
            "raw_seasonal_naive": seasonal_naive.ravel(), "raw_seasonal_mean_4w": sw_mean.ravel(),
            "raw_weekday_history_mean": hist[d - 7].ravel(), "raw_last_open_value": last_open[t].ravel(),
            "raw_rolling_mean_7": roll7[t].ravel(), "raw_target_slots": data.slots[d].ravel(),
            "raw_utilisation_mean_4w": util_mean.ravel(),
        }
        for k in range(4):
            block[f"sw_lag_{k + 1}"] = (lags[k] / scale).ravel()
        block["seasonal_mean_4w"] = (sw_mean / scale).ravel()
        block["weekday_history_mean"] = (hist[d - 7] / scale).ravel()
        block["last_open_value"] = (last_open[t] / scale).ravel()
        block["rolling_mean_7"] = (roll7[t] / scale).ravel()
        block["target_slots"] = (data.slots[d] / scale).ravel()
        with np.errstate(invalid="ignore", divide="ignore"):
            block["slots_ratio_vs_last_week"] = np.where(prev_slots > 0, data.slots[d] / np.where(prev_slots > 0, prev_slots, 1), np.nan).ravel()
        block["utilisation_mean_4w"] = util_mean.ravel()
        frames.append(pd.DataFrame(block))
    out = pd.concat(frames, ignore_index=True)
    out["origin_date"] = data.dates[out["origin_idx"]]
    out["target_date"] = data.dates[out["target_idx"]]
    out["series_id"] = data.series["series_id"].to_numpy()[out["series_pos"]]
    out["series_level"] = data.series["series_level"].to_numpy()[out["series_pos"]]
    return out


def rows_for_period(features: pd.DataFrame, data: DemandData, period: str) -> pd.DataFrame:
    """Forecast rows whose TARGET date lies in `period` and on a network operating day."""
    start, end = data.boundaries[period]
    m = features["target_date"].between(start, end) & (features["target_network_closed"] == 0)
    return features[m].reset_index(drop=True)


def training_rows(features: pd.DataFrame, fit_end, uses_roster: bool) -> pd.DataFrame:
    """Rows usable for fitting: target date <= fit_end (so every value, including the label, is in the past)."""
    m = (features["target_date"] <= pd.Timestamp(fit_end)) & (features["target_network_closed"] == 0)
    if uses_roster:
        m &= features["raw_target_slots"] > 0
    return features[m].reset_index(drop=True)


# ============================================================================ 3. Holt-Winters (additive weekly)
def impute_closures(y: np.ndarray, closed: np.ndarray) -> np.ndarray:
    """Replace demand on non-Sunday network closures (public holidays) with the value 7 days earlier,
    so a holiday does not distort the weekly pattern. Uses only past values."""
    y = y.astype(float).copy()
    for i in np.where(closed)[0]:          # ascending order, so a value copied forward is already clean
        if i >= 7:
            y[i] = y[i - 7]
    return y


def hw_filter(y: np.ndarray, alpha: float, gamma: float, m: int = SEASON, init_weeks: int = 2):
    """Additive Holt-Winters without trend, error-correction form:
        forecast   f_t = l_{t-1} + s_{t-m}
        level      l_t = l_{t-1} + alpha * e_t
        season     s_t = s_{t-m} + gamma * e_t
    Returns one-step forecasts, and the level and seasonal vector AFTER observing each t (so the
    state at t depends only on y[0..t])."""
    n = len(y)
    init = y[: m * init_weeks].reshape(init_weeks, m)
    level = init.mean()
    season = init.mean(axis=0) - level
    one_step = np.empty(n)
    levels = np.empty(n)
    seasons = np.empty((n, m))
    for t in range(n):
        k = t % m
        one_step[t] = level + season[k]
        e = y[t] - one_step[t]
        level = level + alpha * e
        season[k] = season[k] + gamma * e
        levels[t] = level
        seasons[t] = season
    return one_step, levels, seasons


def fit_holt_winters(y: np.ndarray, open_mask: np.ndarray) -> dict:
    """Estimate alpha and gamma by minimising squared one-step errors on open days (after the 2-week warm-up)."""
    warm = 2 * SEASON

    def sse(p):
        a, g_share = p
        g = g_share * (1 - a)                       # keeps gamma <= 1 - alpha (usual admissible region)
        f, _, _ = hw_filter(y, a, g)
        e = (y - f)[warm:][open_mask[warm:]]
        return float(np.mean(e ** 2))

    best = None
    for start in [(0.05, 0.1), (0.2, 0.3), (0.5, 0.5)]:
        res = minimize(sse, start, method="L-BFGS-B", bounds=[(0.001, 0.999), (0.0, 1.0)])
        if best is None or res.fun < best.fun:
            best = res
    a, g_share = best.x
    return {"alpha": float(a), "gamma": float(g_share * (1 - a)), "train_mse": float(best.fun)}


def hw_forecasts(y_imputed: np.ndarray, params: dict, origin_idx: np.ndarray, horizon: np.ndarray) -> np.ndarray:
    """Forecast y[t+h] = l_t + s_t[(t+h) % 7] from the state after observing t."""
    _, levels, seasons = hw_filter(y_imputed, params["alpha"], params["gamma"])
    return levels[origin_idx] + seasons[origin_idx, (origin_idx + horizon) % SEASON]


# ============================================================================ 4. models
@dataclass
class ForecastModel:
    name: str
    family: str
    kind: str                    # "rule" | "holt_winters" | "ml"
    uses_roster: bool
    complexity: int              # used only to break ties: simpler wins
    description: str
    hyperparameters: dict = field(default_factory=dict)
    estimator: object = None     # fitted sklearn regressor for kind == "ml"
    hw_params: dict = field(default_factory=dict)   # per series_id for kind == "holt_winters"
    features: list = field(default_factory=list)
    fitted_through: str = ""

    # ---- fitting
    def fit(self, data: DemandData, features: pd.DataFrame, fit_end) -> "ForecastModel":
        fit_end = pd.Timestamp(fit_end)
        self.fitted_through = str(fit_end.date())
        if self.kind == "ml":
            rows = training_rows(features, fit_end, self.uses_roster)
            est = _make_estimator(self.name, self.hyperparameters)
            est.fit(rows[self.features], rows["actual"] / rows["scale"])
            if isinstance(est, RandomForestRegressor):
                est.set_params(n_jobs=1)   # parallel fit is deterministic; serial predict makes sums bit-identical
            self.estimator = est
        elif self.kind == "holt_winters":
            end = data.idx(fit_end)
            self.hw_params = {}
            for j, sid in enumerate(data.series["series_id"]):
                y = impute_closures(data.y[: end + 1, j], data.network_closed[: end + 1] & (data.dates[: end + 1].day_of_week != 6))
                self.hw_params[sid] = fit_holt_winters(y, ~data.network_closed[: end + 1])
        return self

    # ---- forecasting
    def predict(self, data: DemandData, rows: pd.DataFrame) -> np.ndarray:
        if self.kind == "rule":
            p = _rule_forecast(self.name, rows)
        elif self.kind == "ml":
            p = self.estimator.predict(rows[self.features]) * rows["scale"].to_numpy()
        else:  # Holt-Winters: run the filter over the full series; the state at t only uses y[<= t]
            p = np.empty(len(rows))
            for j, sid in enumerate(data.series["series_id"]):
                m = (rows["series_id"] == sid).to_numpy()
                if m.any():
                    holidays = data.network_closed & (data.dates.day_of_week != 6)
                    y = impute_closures(data.y[:, j], holidays)
                    p[m] = hw_forecasts(y, self.hw_params[sid], rows.loc[m, "origin_idx"].to_numpy(),
                                        rows.loc[m, "horizon"].to_numpy())
        p = np.nan_to_num(np.asarray(p, float), nan=0.0)
        p = np.clip(p, 0, None)                                      # counts cannot be negative
        p[rows["target_network_closed"].to_numpy() == 1] = 0.0         # known closure (calendar)
        if self.uses_roster:
            p[rows["raw_target_slots"].to_numpy() == 0] = 0.0          # no clinic on the roster
            p = np.minimum(p, rows["raw_target_slots"].to_numpy())     # cannot book more than the slots
        return p


def _rule_forecast(name: str, rows: pd.DataFrame) -> np.ndarray:
    rules = {
        "naive_last_value": rows["raw_last_open_value"],
        "seasonal_naive": rows["raw_seasonal_naive"],
        "moving_average_7d": rows["raw_rolling_mean_7"],
        "seasonal_moving_average_4w": rows["raw_seasonal_mean_4w"],
        "weekday_historical_average": rows["raw_weekday_history_mean"],
        "roster_utilisation_4w": rows["raw_utilisation_mean_4w"] * rows["raw_target_slots"],
    }
    return rules[name].to_numpy(float)


def _make_estimator(name: str, hp: dict):
    if name.startswith("random_forest"):
        return RandomForestRegressor(random_state=SEED, n_jobs=-1, **hp)
    return HistGradientBoostingRegressor(random_state=SEED, **hp)


def candidate_models() -> list[ForecastModel]:
    rf_hp = {"n_estimators": 200, "min_samples_leaf": 20, "max_features": 0.5}
    hgb_hp = {"loss": "poisson", "learning_rate": 0.05, "max_iter": 300, "max_leaf_nodes": 31,
              "min_samples_leaf": 50, "l2_regularization": 1.0, "early_stopping": False}
    models = [
        ForecastModel("naive_last_value", "Baseline", "rule", False, 0,
                      "Demand on the most recent open day before the origin"),
        ForecastModel("seasonal_naive", "Baseline", "rule", False, 0,
                      "Demand on the same weekday one week earlier (two weeks if that day was a holiday)"),
        ForecastModel("moving_average_7d", "Baseline", "rule", False, 0,
                      "Mean demand over the open days in the 7 days ending at the origin (ignores weekday)"),
        ForecastModel("seasonal_moving_average_4w", "Baseline", "rule", False, 0,
                      "Mean of the last 4 same-weekday values"),
        ForecastModel("weekday_historical_average", "Baseline", "rule", False, 0,
                      "Mean of ALL past same-weekday values up to the origin (expanding window)"),
        ForecastModel("roster_utilisation_4w", "Baseline (roster)", "rule", True, 1,
                      "Target-day roster slots x mean booking rate per slot on the last 4 same weekdays"),
        ForecastModel("holt_winters", "Exponential smoothing", "holt_winters", False, 2,
                      "Additive Holt-Winters, weekly season, no trend; alpha/gamma fitted per series",
                      {"seasonal_period": 7, "trend": None, "init_weeks": 2,
                       "holiday_handling": "holiday zeros replaced by the value 7 days earlier before fitting"}),
    ]
    for roster in (False, True):
        feats = BASE_FEATURES + (ROSTER_FEATURES if roster else [])
        suffix = "_roster" if roster else ""
        models.append(ForecastModel(f"random_forest{suffix}", "Random Forest (global, direct multi-horizon)",
                                    "ml", roster, 3, "One model for all 45 series and horizons 1-7; scaled target",
                                    dict(rf_hp), features=feats))
        models.append(ForecastModel(f"gradient_boosting{suffix}", "Gradient Boosting (HistGB, Poisson loss)",
                                    "ml", roster, 3, "One model for all 45 series and horizons 1-7; scaled target",
                                    dict(hgb_hp), features=feats))
    return models


# ============================================================================ 5. metrics
def mase_denominators(data: DemandData, end) -> pd.Series:
    """Per-series in-sample MAE of the 7-day seasonal naive on the training period (open days only)."""
    e = data.idx(end)
    y, closed = data.y[: e + 1], data.network_closed[: e + 1]
    ok = ~closed[7:] & ~closed[:-7]
    denom = np.mean(np.abs(y[7:] - y[:-7])[ok], axis=0)
    return pd.Series(np.maximum(denom, 1e-9), index=data.series["series_id"])


def error_metrics(actual, forecast) -> dict:
    a, f = np.asarray(actual, float), np.asarray(forecast, float)
    e = f - a
    total = a.sum()
    return {"n": int(len(a)), "actual_total": float(total), "mae": float(np.mean(np.abs(e))),
            "rmse": float(np.sqrt(np.mean(e ** 2))),
            "wape_pct": float(np.abs(e).sum() / total * 100) if total else np.nan,
            "bias_pct": float(e.sum() / total * 100) if total else np.nan}


def evaluate(forecasts: pd.DataFrame, denominators: pd.Series) -> dict[str, pd.DataFrame]:
    """forecasts: model, series_id, series_level, horizon, actual, forecast. Returns per-series,
    per-level, per-horizon and overall tables."""
    def per(group_cols):
        rows = []
        for key, g in forecasts.groupby(group_cols, sort=False):
            rows.append({**dict(zip(group_cols, key if isinstance(key, tuple) else (key,))),
                         **error_metrics(g["actual"], g["forecast"])})
        return pd.DataFrame(rows)

    by_series = per(["model", "series_level", "series_id"])
    by_series["mase"] = by_series["mae"] / by_series["series_id"].map(denominators)
    by_series_h = per(["model", "series_level", "series_id", "horizon"])
    by_series_h["mase"] = by_series_h["mae"] / by_series_h["series_id"].map(denominators)
    by_level = per(["model", "series_level"]).merge(
        by_series.groupby(["model", "series_level"])["mase"].mean().rename("mean_mase").reset_index())
    by_horizon = per(["model", "series_level", "horizon"]).merge(
        by_series_h.groupby(["model", "series_level", "horizon"])["mase"].mean().rename("mean_mase").reset_index())
    overall = (by_level.groupby("model")["mean_mase"].mean().rename("level_balanced_mase").to_frame()
               .join(by_series.groupby("model")["mase"].mean().rename("mean_mase_45_series"))
               .join(by_level[by_level["series_level"] == "total"].set_index("model")[["wape_pct", "bias_pct", "mae"]]
                     .add_prefix("network_"))
               .join(by_level.pivot(index="model", columns="series_level", values="wape_pct")[LEVELS]
                     .add_prefix("wape_pct_")))
    return {"by_series": by_series, "by_series_horizon": by_series_h, "by_level": by_level,
            "by_horizon": by_horizon, "overall": overall.reset_index()}


def weekly_stability(forecasts: pd.DataFrame) -> pd.Series:
    """Standard deviation of the network WAPE across target weeks (lower = more stable)."""
    net = forecasts[forecasts["series_level"] == "total"].assign(week=lambda t: t["target_date"].dt.isocalendar().week)
    w = net.groupby(["model", "week"]).apply(lambda g: np.abs(g["forecast"] - g["actual"]).sum() / g["actual"].sum() * 100,
                                             include_groups=False)
    return w.groupby("model").std().rename("network_weekly_wape_std")


# ============================================================================ 6. selection & intervals
def select_model(overall: pd.DataFrame, models: dict, uses_roster: bool | None = None) -> tuple[str, dict]:
    """Lowest validation level-balanced MASE (each hierarchy level weighs equally). Models within
    SELECTION_TOLERANCE of the best are treated as tied; the simplest of them is chosen (then the lower score).
    uses_roster=False restricts the choice to models that need only past demand and the calendar."""
    t = overall.copy()
    t["uses_roster"] = t["model"].map(lambda m: models[m].uses_roster)
    t["complexity"] = t["model"].map(lambda m: models[m].complexity)
    if uses_roster is False:
        t = t[~t["uses_roster"]]
    best = t["level_balanced_mase"].min()
    tied = t[t["level_balanced_mase"] <= best * (1 + SELECTION_TOLERANCE)]
    chosen = tied.sort_values(["complexity", "level_balanced_mase"]).iloc[0]["model"]
    return str(chosen), {"best_score_model": str(t.sort_values("level_balanced_mase").iloc[0]["model"]),
                         "best_score": float(best), "tied_within_tolerance": tied["model"].tolist(),
                         "chosen": str(chosen),
                         "rule": f"lowest validation level-balanced MASE; models within {SELECTION_TOLERANCE:.0%} "
                                 "are tied and the simplest is chosen"}


def calibrate_intervals(val_fc: pd.DataFrame) -> pd.DataFrame:
    """Empirical residual quantiles per series from VALIDATION forecasts (split-conformal style).
    Rows forced to zero by a known closure are excluded."""
    v = val_fc[~val_fc["forced_zero"]]
    resid = v["actual"] - v["forecast"]
    out = {}
    for name, (lo, hi) in INTERVAL_LEVELS.items():
        out[f"q_low_{name}"] = resid.groupby(v["series_id"]).quantile(lo)
        out[f"q_high_{name}"] = resid.groupby(v["series_id"]).quantile(hi)
    return pd.DataFrame(out).reset_index()


def apply_intervals(fc: pd.DataFrame, calibration: pd.DataFrame) -> pd.DataFrame:
    out = fc.merge(calibration, on="series_id", how="left")
    for name in INTERVAL_LEVELS:
        out[f"lower_{name}"] = np.clip(out["forecast"] + out[f"q_low_{name}"], 0, None)
        out[f"upper_{name}"] = np.clip(out["forecast"] + out[f"q_high_{name}"], 0, None)
        out.loc[out["forced_zero"], [f"lower_{name}", f"upper_{name}"]] = 0.0
    return out.drop(columns=[c for c in out.columns if c.startswith("q_")])


def interval_coverage(fc: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (level, h), g in fc[~fc["forced_zero"]].groupby(["series_level", "horizon"]):
        row = {"series_level": level, "horizon": h, "n": len(g)}
        for name in INTERVAL_LEVELS:
            row[f"coverage_{name}_pct"] = float(g["actual"].between(g[f"lower_{name}"], g[f"upper_{name}"]).mean() * 100)
            row[f"mean_width_{name}"] = float((g[f"upper_{name}"] - g[f"lower_{name}"]).mean())
        rows.append(row)
    return pd.DataFrame(rows)


# ============================================================================ 7. forecasting runs
def forecast_frame(model: ForecastModel, data: DemandData, rows: pd.DataFrame) -> pd.DataFrame:
    """Standard prediction output: one row per series x origin x horizon."""
    p = model.predict(data, rows)
    forced = (rows["target_network_closed"] == 1) | (model.uses_roster & (rows["raw_target_slots"] == 0))
    return pd.DataFrame({"model": model.name, "series_id": rows["series_id"], "series_level": rows["series_level"],
                         "origin_date": rows["origin_date"], "target_date": rows["target_date"],
                         "horizon": rows["horizon"].astype(int), "actual": rows["actual"].astype(float),
                         "forecast": p, "forced_zero": forced.to_numpy()})


PREDICTION_COLUMNS = ["model", "series_id", "series_level", "origin_date", "target_date", "horizon", "actual",
                      "forecast", "forced_zero"]


def generate_forecast(model: ForecastModel, data: DemandData, origin_date, calibration: pd.DataFrame | None = None):
    """Operational use: forecast the next 7 days for every series from one origin date.
    Target days beyond the data are not supported (the roster and calendar for them are not in the dataset)."""
    t = data.idx(origin_date)
    if t + max(HORIZONS) >= data.n_dates:
        raise ValueError("Origin too late: the next 7 days must be inside the dataset's calendar/roster")
    rows = build_origin_features(data, np.array([t]))
    fc = forecast_frame(model, data, rows)
    if calibration is not None:
        fc = apply_intervals(fc, calibration)
    return fc.sort_values(["series_id", "horizon"]).reset_index(drop=True)


def run_models(models: list[ForecastModel], data: DemandData, features: pd.DataFrame, fit_end, period: str):
    rows = rows_for_period(features, data, period)
    out = []
    for m in models:
        m.fit(data, features, fit_end)
        out.append(forecast_frame(m, data, rows))
    return pd.concat(out, ignore_index=True)


# ============================================================================ 8. validation checks
def leakage_checks(data: DemandData, n_origins: int = 6, seed: int = SEED) -> list[dict]:
    """Perturb every demand value AFTER an origin; features and Holt-Winters states at that origin must not move."""
    rng = np.random.default_rng(seed)
    checks = []
    origins = rng.choice(np.arange(60, data.n_dates - 8), n_origins, replace=False)
    feat_cols = BASE_FEATURES + ROSTER_FEATURES + [c for c in build_origin_features(data, np.array([60])).columns
                                                    if c.startswith("raw_") and c != "raw_target_slots"]
    ok_feat, ok_hw = True, True
    for t in origins:
        base = build_origin_features(data, np.array([t]))
        perturbed = DemandData(**{**data.__dict__, "y": data.y.copy()})
        perturbed.y[t + 1:] = rng.integers(0, 500, perturbed.y[t + 1:].shape)
        pert = build_origin_features(perturbed, np.array([t]))
        ok_feat &= bool(np.allclose(base[feat_cols].to_numpy(float), pert[feat_cols].to_numpy(float), equal_nan=True))
        p = {"alpha": 0.3, "gamma": 0.2}
        _, l1, s1 = hw_filter(data.y[:, 0], **p)
        _, l2, s2 = hw_filter(perturbed.y[:, 0], **p)
        ok_hw &= bool(np.isclose(l1[t], l2[t]) and np.allclose(s1[t], s2[t]))
    checks.append({"check": "origin features unchanged when all demand after the origin is randomised",
                   "passed": ok_feat, "detail": f"{n_origins} random origins"})
    checks.append({"check": "Holt-Winters state at the origin unchanged when future demand is randomised",
                   "passed": ok_hw, "detail": f"{n_origins} random origins"})
    sample = build_origin_features(data, np.arange(30, data.n_dates - 8))
    checks.append({"check": "every forecast row has target_date = origin_date + horizon",
                   "passed": bool((sample["target_date"] - sample["origin_date"]).dt.days.eq(sample["horizon"]).all()),
                   "detail": f"{len(sample):,} rows"})
    checks.append({"check": "same-weekday lags never come after the origin (target - 7 <= origin)",
                   "passed": bool((sample["target_idx"] - 7 <= sample["origin_idx"]).all()), "detail": ""})
    return checks


def split_checks(data: DemandData, features: pd.DataFrame) -> list[dict]:
    b = data.boundaries
    tr = training_rows(features, b["train"][1], uses_roster=False)
    trv = training_rows(features, b["validation"][1], uses_roster=False)
    val = rows_for_period(features, data, "validation")
    test = rows_for_period(features, data, "test")
    return [
        {"check": "train < validation < test date ranges", "passed": bool(b["train"][1] < b["validation"][0] and
                                                                      b["validation"][1] < b["test"][0]),
         "detail": {k: [str(v[0].date()), str(v[1].date())] for k, v in b.items()}},
        {"check": "model-fitting rows for validation have target dates <= train end",
         "passed": bool(tr["target_date"].max() <= b["train"][1]), "detail": str(tr["target_date"].max().date())},
        {"check": "model-fitting rows for test have target dates <= validation end",
         "passed": bool(trv["target_date"].max() <= b["validation"][1]), "detail": str(trv["target_date"].max().date())},
        {"check": "validation rows have targets inside validation",
         "passed": bool(val["target_date"].between(*b["validation"]).all()), "detail": f"{len(val):,} rows"},
        {"check": "test rows have targets inside test",
         "passed": bool(test["target_date"].between(*b["test"]).all()), "detail": f"{len(test):,} rows"},
        {"check": "every series and horizon is evaluated in validation and test",
         "passed": bool(val.groupby(["series_id", "horizon"]).ngroups == len(data.series) * len(HORIZONS)
                        and test.groupby(["series_id", "horizon"]).ngroups == len(data.series) * len(HORIZONS)),
         "detail": ""},
    ]


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ============================================================================ 9. persistence
def save_model(model: ForecastModel, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, path, compress=3)
    return file_sha256(path)


def load_model(path: Path) -> ForecastModel:
    return joblib.load(path)


# ============================================================================ 10. orchestration
def run(data_path: Path = DATA_PATH, model_dir: Path = MODEL_DIR, report_dir: Path = REPORT_DIR, verbose=True) -> dict:
    report_dir.mkdir(parents=True, exist_ok=True)
    model_dir.mkdir(parents=True, exist_ok=True)
    input_hash = file_sha256(data_path)
    long = load_demand(data_path)
    data = to_wide(long)
    b = data.boundaries
    checks = [{"stage": "data", **c} for c in hierarchy_checks(long)]
    checks.append({"stage": "data", "check": "45 series x 365 consecutive dates, no duplicates",
                   "passed": bool(data.y.shape == (365, 45)), "detail": str(data.y.shape)})

    all_origins = np.arange(MIN_HISTORY_DAYS - 1, data.n_dates - 1)
    features = build_origin_features(data, all_origins)
    checks += [{"stage": "leakage", **c} for c in leakage_checks(data)]
    checks += [{"stage": "splits", **c} for c in split_checks(data, features)]
    denominators = mase_denominators(data, b["train"][1])

    # ---- 1. fit on TRAIN, evaluate on VALIDATION (rolling origin, horizons 1-7)
    models = {m.name: m for m in candidate_models()}
    if verbose:
        print("Validation: fitting on train, rolling-origin forecasts for", len(models), "models")
    val_fc = run_models(list(models.values()), data, features, b["train"][1], "validation")
    val_eval = evaluate(val_fc, denominators)
    stability = weekly_stability(val_fc)
    val_overall = val_eval["overall"].merge(stability, on="model")
    val_overall["uses_roster"] = val_overall["model"].map(lambda m: models[m].uses_roster)
    val_overall["family"] = val_overall["model"].map(lambda m: models[m].family)
    val_overall = val_overall.sort_values("level_balanced_mase").reset_index(drop=True)
    selected, sel_info = select_model(val_overall, models)
    fallback, fb_info = select_model(val_overall, models, uses_roster=False)
    calibration = {name: calibrate_intervals(val_fc[val_fc["model"] == name]) for name in {selected, fallback}}
    hw_val_params = dict(models["holt_winters"].hw_params)

    # reproducibility: refit the selected model on train -> identical validation forecasts
    again = candidate_models()
    again = {m.name: m for m in again}[selected].fit(data, features, b["train"][1])
    same = np.array_equal(forecast_frame(again, data, rows_for_period(features, data, "validation"))["forecast"].to_numpy(),
                          val_fc.loc[val_fc["model"] == selected, "forecast"].to_numpy())
    checks.append({"stage": "reproducibility", "check": "refitting the selected model reproduces validation forecasts",
                   "passed": bool(same), "detail": ""})

    # ---- 2. freeze the selection BEFORE any test forecast is computed
    selection = {"selected_model": selected, "selected_info": sel_info, "fallback_model_without_roster": fallback,
                 "fallback_info": fb_info, "metric": "validation level-balanced MASE (mean of per-level mean MASE)",
                 "intervals": "empirical validation residual quantiles per series (80% and 95%)"}
    frozen = hashlib.sha256(json.dumps(selection, sort_keys=True, default=str).encode()).hexdigest()

    # ---- 3. refit on TRAIN + VALIDATION, forecast TEST once (rolling origin, horizons 1-7)
    if verbose:
        print("Selected:", selected, "| fallback without roster:", fallback, "| refitting on train+validation for test")
    final_models = {m.name: m for m in candidate_models()}
    test_fc = run_models(list(final_models.values()), data, features, b["validation"][1], "test")
    test_eval = evaluate(test_fc, denominators)
    test_overall = test_eval["overall"].merge(weekly_stability(test_fc), on="model")
    test_overall["uses_roster"] = test_overall["model"].map(lambda m: models[m].uses_roster)
    test_overall = test_overall.sort_values("level_balanced_mase").reset_index(drop=True)

    fc_out = {}
    for name in [selected, fallback]:
        for period, fc in [("validation", val_fc), ("test", test_fc)]:
            fc_out[(name, period)] = apply_intervals(fc[fc["model"] == name].reset_index(drop=True), calibration[name])
    coverage = pd.concat([interval_coverage(fc_out[(n, "test")]).assign(model=n) for n in dict.fromkeys([selected, fallback])],
                         ignore_index=True)

    # ---- 4. save, reload, verify
    model_hashes = {}
    paths = {"selected": model_dir / "selected_model.joblib", "fallback": model_dir / "fallback_model.joblib"}
    model_hashes["selected_model.joblib"] = save_model(final_models[selected], paths["selected"])
    model_hashes["fallback_model.joblib"] = save_model(final_models[fallback], paths["fallback"])
    test_rows = rows_for_period(features, data, "test")
    for key, name in [("selected", selected), ("fallback", fallback)]:
        reloaded = load_model(paths[key])
        p = reloaded.predict(data, test_rows)
        checks.append({"stage": "serialization", "check": f"reloaded {key} model reproduces test forecasts exactly",
                       "passed": bool(np.array_equal(p, test_fc.loc[test_fc["model"] == name, "forecast"].to_numpy())),
                       "detail": name})
    sel_test = fc_out[(selected, "test")]
    checks.append({"stage": "outputs", "check": "all forecasts and interval bounds are non-negative",
                   "passed": bool((test_fc["forecast"] >= 0).all() and (sel_test[["lower_80", "lower_95"]] >= 0).all().all()),
                   "detail": ""})
    checks.append({"stage": "outputs", "check": "lower <= point forecast <= upper for the selected model",
                   "passed": bool(((sel_test["lower_95"] <= sel_test["forecast"] + 1e-9) &
                                   (sel_test["forecast"] <= sel_test["upper_95"] + 1e-9)).all()), "detail": ""})
    checks.append({"stage": "outputs", "check": "prediction output has the documented schema",
                   "passed": list(test_fc.columns) == PREDICTION_COLUMNS, "detail": ""})
    checks.append({"stage": "inputs", "check": "Module 3 demand dataset unchanged",
                   "passed": file_sha256(data_path) == input_hash, "detail": input_hash[:16]})

    # ---- 5. reports
    demo = generate_forecast(final_models[selected], data, "2025-12-24", calibration[selected])
    metadata = {
        "data_note": "SYNTHETIC data (Module 1 simulation). Results do not describe a real hospital.",
        "target": "scheduled_appointments: all bookings for the date (completed + no-show + cancelled)",
        "horizons_days": list(HORIZONS), "selection": selection, "selection_frozen_sha256": frozen,
        "periods": {k: [str(v[0].date()), str(v[1].date())] for k, v in b.items()},
        "fit_for_validation": f"data <= {b['train'][1].date()}", "fit_for_test": f"data <= {b['validation'][1].date()}",
        "models": {m.name: {"family": m.family, "kind": m.kind, "uses_roster": m.uses_roster,
                            "description": m.description, "hyperparameters": m.hyperparameters,
                            "features": m.features} for m in final_models.values()},
        "holt_winters_params_fit_on_train": hw_val_params,
        "holt_winters_params_fit_on_train_validation": final_models["holt_winters"].hw_params,
        "roster_assumption": "available_slots for the next 7 days is known at the forecast origin",
        "random_seed": SEED, "sklearn_version": sklearn.__version__, "input_sha256": input_hash,
        "model_file_sha256": model_hashes,
    }
    (model_dir / "model_metadata.json").write_text(json.dumps(metadata, indent=2, default=str))
    for name, cal in calibration.items():
        cal.round(4).to_csv(model_dir / f"interval_calibration_{name}.csv", index=False)

    r = lambda df: df.round({c: 4 for c in df.columns if pd.api.types.is_float_dtype(df[c])})
    r(val_overall).to_csv(report_dir / "model_comparison_validation.csv", index=False)
    r(test_overall).to_csv(report_dir / "model_comparison_test.csv", index=False)
    for period, ev in [("validation", val_eval), ("test", test_eval)]:
        r(ev["by_level"]).to_csv(report_dir / f"metrics_by_level_{period}.csv", index=False)
        r(ev["by_horizon"]).to_csv(report_dir / f"metrics_by_horizon_{period}.csv", index=False)
        r(ev["by_series"].merge(data.series, on=["series_id", "series_level"])).to_csv(
            report_dir / f"metrics_by_series_{period}.csv", index=False)
    for (name, period), fc in fc_out.items():
        role = "selected" if name == selected else "fallback"
        r(fc).to_csv(report_dir / f"forecasts_{role}_{period}.csv", index=False)
    r(coverage).to_csv(report_dir / "interval_coverage_test.csv", index=False)
    r(demo).to_csv(report_dir / "forecast_example_origin_2025-12-24.csv", index=False)
    FEATURE_AVAILABILITY.to_csv(report_dir / "feature_availability.csv", index=False)
    denominators.rename("mase_denominator_train_seasonal_naive_mae").round(4).to_csv(report_dir / "mase_denominators.csv")
    resid = sel_test[~sel_test["forced_zero"]].assign(residual=lambda t: t["actual"] - t["forecast"])
    r(resid.groupby(["series_level", "horizon"])["residual"].describe().reset_index()).to_csv(
        report_dir / "residual_summary_test.csv", index=False)
    sel_row = test_overall.set_index("model").loc[selected]
    final = {"data_note": metadata["data_note"], "selection": selection, "selection_frozen_sha256": frozen,
             "test_selected": test_overall[test_overall["model"] == selected].iloc[0].to_dict(),
             "test_fallback": test_overall[test_overall["model"] == fallback].iloc[0].to_dict(),
             "test_seasonal_naive": test_overall[test_overall["model"] == "seasonal_naive"].iloc[0].to_dict(),
             "test_interval_coverage_selected": coverage[coverage["model"] == selected][
                 ["coverage_80_pct", "coverage_95_pct"]].mean().to_dict(),
             "model_file_sha256": model_hashes}
    (report_dir / "final_test_metrics.json").write_text(json.dumps(final, indent=2, default=float))
    (report_dir / "validation_checks.json").write_text(json.dumps(checks, indent=2, default=str))

    return {"long": long, "data": data, "features": features, "models": models, "final_models": final_models,
            "val_fc": val_fc, "test_fc": test_fc, "val_eval": val_eval, "test_eval": test_eval,
            "val_overall": val_overall, "test_overall": test_overall, "selected": selected, "fallback": fallback,
            "selection": selection, "calibration": calibration, "forecasts": fc_out, "coverage": coverage,
            "denominators": denominators, "checks": checks, "metadata": metadata, "demo": demo,
            "selected_test_row": sel_row}


# ============================================================================ 11. exploratory helpers
def train_period(long: pd.DataFrame) -> pd.DataFrame:
    """Exploratory analysis uses the TRAINING period only, so validation/test stay unseen."""
    return long[long["split"] == "train"].copy()


def weekday_profile(long: pd.DataFrame, level="total") -> pd.DataFrame:
    d = long[(long["series_level"] == level) & (long["available_slots"] > 0)]
    return d.groupby(["series_id", "day_of_week"])[TARGET].agg(["mean", "std", "count"]).reset_index()


def anomaly_table(long: pd.DataFrame, z: float = 3.0) -> pd.DataFrame:
    """Open days whose demand is unusual for that series and weekday (robust z-score with median/MAD)."""
    d = long[long["available_slots"] > 0].copy()
    g = d.groupby(["series_id", "day_of_week"])[TARGET]
    med = g.transform("median")
    mad = g.transform(lambda s: (s - s.median()).abs().median()) * 1.4826
    d["robust_z"] = (d[TARGET] - med) / mad.replace(0, np.nan)
    d["weekday_median"] = med
    return d[d["robust_z"].abs() >= z].sort_values("robust_z", key=np.abs, ascending=False)


def variability_table(long: pd.DataFrame) -> pd.DataFrame:
    """Per-series demand level and variability on open weekdays (Mon-Fri) and Saturdays."""
    d = long[long["available_slots"] > 0].assign(day_type=lambda t: np.where(t["day_of_week"] == 5, "Saturday", "Mon-Fri"))
    t = d.groupby(["series_level", "series_id", "series_name", "day_type"])[TARGET].agg(["mean", "std"]).reset_index()
    t["cv_pct"] = t["std"] / t["mean"] * 100
    return t


def main() -> int:
    out = run()
    failed = [c for c in out["checks"] if not c["passed"]]
    vo, to = out["val_overall"], out["test_overall"]
    cols = ["model", "level_balanced_mase", "network_wape_pct", "wape_pct_branch", "wape_pct_department",
            "wape_pct_branch_department"]
    print("\nVALIDATION\n", vo[cols].round(3).to_string(index=False))
    print("\nTEST\n", to[cols].round(3).to_string(index=False))
    print(f"\nSelected: {out['selected']} | fallback (no roster): {out['fallback']}")
    print(f"Checks passed: {len(out['checks']) - len(failed)}/{len(out['checks'])}")
    for c in failed:
        print(f"  FAIL [{c['stage']}] {c['check']}: {c['detail']}")
    return 1 if failed else 0


if __name__ == "__main__":
    # Re-import under the real module name so saved models reference `demand_forecasting.ForecastModel`
    # (not `__main__.ForecastModel`), which keeps them loadable from notebooks and other scripts.
    sys.path.insert(0, str(SRC_DIR))
    import demand_forecasting
    sys.exit(demand_forecasting.main())
