"""Forecast Accuracy page: how close the Module 5 demand forecasts came to actual daily bookings in a 2025
historical backtest, at network, branch, department and clinic (branch x department) level.

Sources (Module 5 outputs, read as stored; all registered in dashboard.data):
    reports/forecasting/final_test_metrics.json        frozen selection, headline test metrics, fallback, coverage
    reports/forecasting/model_comparison_test.csv      test metrics for all 11 models
    reports/forecasting/metrics_by_series_test.csv     test WAPE, bias and MASE per model and series (45 series)
    reports/forecasting/metrics_by_horizon_test.csv    test metrics per level and horizon (level bias and n)
    reports/forecasting/forecasts_selected_test.csv    every test forecast of the selected model with its actual
Definitions, periods and the target are quoted from docs/MODULE5_DEMAND_FORECASTING.md.

This is a backtest of one simulated year: no live service, no 2026 forecast. Before anything is shown the page
recomputes WAPE, bias and actual totals from the raw forecasts and checks them against the stored metrics,
so a damaged or inconsistent file stops the page. The selected roster rule did worse on test than its
fallback; the page states that and never presents it as an improvement. Stored forecast intervals under-covered
on test, so they are reported, not drawn. All appointment data is SYNTHETIC.
"""

from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import charts, data, formatting as fmt, ui

SOURCES = ("reports/forecasting/final_test_metrics.json", "reports/forecasting/model_comparison_test.csv",
           "reports/forecasting/metrics_by_series_test.csv", "reports/forecasting/metrics_by_horizon_test.csv",
           "reports/forecasting/forecasts_selected_test.csv")
SOURCE_KEYS = ("fc_final_test_metrics", "fc_model_comparison_test", "fc_metrics_by_series_test",
               "fc_metrics_by_horizon_test", "fc_forecasts_selected_test")
DESIGN_DOC = "docs/MODULE5_DEMAND_FORECASTING.md"

LEVELS = {"total": "Network", "branch": "Branch", "department": "Department",
          "branch_department": "Clinic (branch × department)"}
LEVEL_COLOURS = dict(zip(LEVELS, charts.CATEGORICAL[:4]))
ACTUAL_COLOUR, FORECAST_COLOUR = charts.CATEGORICAL[0], charts.CATEGORICAL[1]
NEUTRAL = charts.CATEGORICAL[0]
# The clinic level keeps its scatter-chart colour wherever it is singled out (WAPE bar and headline card).
CLINIC_ACCENT = LEVEL_COLOURS["branch_department"]
OVER, UNDER = charts.DIVERGING[2], charts.DIVERGING[0]      # forecast above / below actual
REFERENCE = charts.TEXT_MUTED
SHOWN_HORIZON = 1
WAPE_TOLERANCE = 0.001          # percentage points: forecasts are stored to 4 decimals
SERIES_TOLERANCE = 0.0002       # per-series metrics are stored to 4 decimals

# Quoted from DESIGN_DOC (sections 2, 5, 8 and 9): the evaluation outputs do not hold these facts.
DESIGN = (
    ("What is forecast", "Scheduled appointments per day: every booking for the date, whether it was later "
                         "completed, missed or cancelled."),
    ("Levels", "The whole network, each branch, each department and each branch–department clinic."),
    ("Periods", "Train 1 Jan – 13 Sep 2025, validation 14 Sep – 7 Nov, test 8 Nov – 31 Dec. The test period was "
                "used once, after the model choice was frozen."),
    ("Method", "Rolling origin: from each day, forecasts for 1–7 days ahead. Only network operating days are "
               "scored."),
    ("Selection", "Lowest validation level-balanced MASE; models within 2% count as tied and the simplest is "
                  "chosen. A fallback that does not need the roster is chosen the same way."),
)
METRIC_NOTES = [
    "**WAPE (lower is better)** is the total absolute error divided by total actual demand: "
    "Σ|forecast − actual| ÷ Σ actual. A WAPE of 10% means the forecasts missed by one booking in total for every "
    "ten bookings that actually happened.",
    "**MASE (lower is better)** divides the forecast error by the error of a simple benchmark: repeating the same "
    "weekday of the previous week, measured on the training period for each series. Below 1 means better than that "
    "benchmark.",
    "**Level-balanced MASE** averages MASE within each level, then across the four levels, so the 32 clinics do not "
    "outweigh the network and branches. It is the metric used to choose the model.",
    "**Bias** is Σ(forecast − actual) ÷ Σ actual. A plus sign means the forecasts were too high overall; a minus "
    "sign means too low.",
]
CAVEATS = [
    "**A historical backtest, not a live forecast.** The forecasts were made for dates in November and December "
    "2025 that had already happened in the data, to measure accuracy. Nothing here predicts 2026.",
    "**One simulated year.** The data come from the Module 1 simulation of 2025, so yearly patterns could not be "
    "learned or tested. Real demand has more causes and would be harder to forecast.",
    "**A low network error does not mean every clinic is forecast well.** Random day-to-day changes in small "
    "clinics partly cancel out in the network total, so small clinics have much larger percentage errors.",
    "**Short evaluation windows.** Validation and test each cover about eight weeks, so models whose scores differ "
    "by about 2% cannot be ranked reliably.",
    "**Levels are forecast separately.** Clinic forecasts do not add up exactly to the branch or network forecast.",
]


# ------------------------------------------------------------------------------------ checks
def _number(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise data.SchemaError(f"final_test_metrics.json: {label} is missing or not a number ({value!r})")
    return float(value)


METRIC_FIELDS = ("level_balanced_mase", "network_wape_pct", "network_bias_pct", "network_mae", "wape_pct_total",
                 "wape_pct_branch", "wape_pct_department", "wape_pct_branch_department")


def check_metrics(content: dict) -> dict:
    selection = content.get("selection")
    if not isinstance(selection, dict) or not {"selected_model", "fallback_model_without_roster"} <= set(selection):
        raise data.SchemaError("final_test_metrics.json: selection must name the selected and fallback models")
    blocks = {}
    for key, name in (("test_selected", selection["selected_model"]),
                      ("test_fallback", selection["fallback_model_without_roster"])):
        block = content[key]
        if not isinstance(block, dict) or block.get("model") != name:
            raise data.SchemaError(f"final_test_metrics.json: {key} is not the {name} model named in selection")
        values = {"model": name}
        for field in METRIC_FIELDS:
            if field not in block:
                raise data.SchemaError(f"final_test_metrics.json: {key} is missing {field!r}")
            values[field] = _number(block[field], f"{key}.{field}")
            if field != "network_bias_pct" and values[field] < 0:
                raise data.SchemaError(f"final_test_metrics.json: {key}.{field} is negative")
        blocks[key] = values
    coverage = content["test_interval_coverage_selected"]
    cover = {f: _number(coverage.get(f), f"test_interval_coverage_selected.{f}")
             for f in ("coverage_80_pct", "coverage_95_pct")}
    if not all(0 <= v <= 100 for v in cover.values()):
        raise data.SchemaError("final_test_metrics.json: interval coverage is outside 0-100")
    return {"selected": blocks["test_selected"], "fallback": blocks["test_fallback"], "coverage": cover,
            "selection": selection}


def _numeric(frame: pd.DataFrame, columns, label: str) -> pd.DataFrame:
    frame = data.require_numeric(frame, columns, label).copy()
    for column in columns:
        frame[column] = pd.to_numeric(frame[column])
    return frame


def check_comparison(frame: pd.DataFrame, m: dict) -> pd.DataFrame:
    label = "model_comparison_test.csv"
    frame = _numeric(frame, METRIC_FIELDS, label)
    if frame["model"].duplicated().any():
        raise data.SchemaError(f"{label}: a model appears more than once")
    for key in ("selected", "fallback"):
        rows = frame[frame["model"] == m[key]["model"]]
        if len(rows) != 1:
            raise data.SchemaError(f"{label}: the {key} model {m[key]['model']} is missing")
        for field in METRIC_FIELDS:
            if abs(rows.iloc[0][field] - m[key][field]) > 0.00005 + 1e-9:
                raise data.SchemaError(f"{label}: {field} for {m[key]['model']} does not match final_test_metrics.json")
    return frame


def check_series(frame: pd.DataFrame, m: dict) -> pd.DataFrame:
    label = "metrics_by_series_test.csv"
    frame = _numeric(frame, ("n", "actual_total", "mae", "wape_pct", "bias_pct", "mase"), label)
    rows = frame[frame["model"] == m["selected"]["model"]].copy()
    if rows.empty or set(rows["series_level"]) != set(LEVELS) or rows["series_id"].duplicated().any():
        raise data.SchemaError(f"{label}: the selected model needs exactly one row per series at all four levels")
    network = rows[rows["series_level"] == "total"]
    if len(network) != 1 or abs(network.iloc[0]["wape_pct"] - m["selected"]["network_wape_pct"]) > 0.00005 + 1e-9:
        raise data.SchemaError(f"{label}: the network WAPE does not match final_test_metrics.json")
    if (rows["actual_total"] <= 0).any() or (rows["wape_pct"] < 0).any() or (rows["mase"] < 0).any():
        raise data.SchemaError(f"{label}: a series has a non-positive actual total or a negative error")
    rows["daily_mean"] = rows["actual_total"] / rows["n"]
    return rows


def check_horizon(frame: pd.DataFrame, m: dict) -> pd.DataFrame:
    label = "metrics_by_horizon_test.csv"
    frame = _numeric(frame, ("horizon", "n", "actual_total", "wape_pct", "bias_pct", "mean_mase"), label)
    rows = frame[frame["model"] == m["selected"]["model"]]
    for level in LEVELS:
        part = rows[rows["series_level"] == level]
        if sorted(part["horizon"]) != list(range(1, 8)):
            raise data.SchemaError(f"{label}: horizons 1-7 are not all present for level {level}")
        if abs(part["wape_pct"] - m["selected"][f"wape_pct_{level}"]).max() > 0.00005 + 1e-9:
            raise data.SchemaError(f"{label}: the {level} WAPE does not match final_test_metrics.json")
    return rows


def check_forecasts(frame: pd.DataFrame, m: dict, series: pd.DataFrame) -> pd.DataFrame:
    label = "forecasts_selected_test.csv"
    frame = _numeric(frame, ("horizon", "actual", "forecast"), label)
    if set(frame["model"]) != {m["selected"]["model"]}:
        raise data.SchemaError(f"{label}: rows from a model other than the selected one")
    if (frame["actual"] < 0).any() or (frame["forecast"] < 0).any():
        raise data.SchemaError(f"{label}: a negative actual or forecast")
    frame["error"] = frame["forecast"] - frame["actual"]
    for level in LEVELS:
        part = frame[frame["series_level"] == level]
        if part.empty:
            raise data.SchemaError(f"{label}: no forecasts for level {level}")
        wape = 100 * part["error"].abs().sum() / part["actual"].sum()
        if abs(wape - m["selected"][f"wape_pct_{level}"]) > WAPE_TOLERANCE:
            raise data.SchemaError(f"{label}: the {level} forecasts give a WAPE of {wape:.4f}%, not the stored "
                                   f"{m['selected'][f'wape_pct_{level}']:.4f}%")
    network = frame[frame["series_level"] == "total"]
    bias = 100 * network["error"].sum() / network["actual"].sum()
    if abs(bias - m["selected"]["network_bias_pct"]) > WAPE_TOLERANCE:
        raise data.SchemaError(f"{label}: the network forecasts give a bias of {bias:.4f}%, not the stored value")
    totals = frame.groupby("series_id")["actual"].sum()
    stored = series.set_index("series_id")["actual_total"]
    if set(totals.index) != set(stored.index) or (totals - stored.reindex(totals.index)).abs().max() > 1e-6:
        raise data.SchemaError(f"{label}: actual totals do not match metrics_by_series_test.csv")
    by_series = frame.groupby("series_id")["error"].apply(lambda e: e.abs().sum()) / totals * 100
    if (by_series - series.set_index("series_id")["wape_pct"].reindex(by_series.index)).abs().max() > SERIES_TOLERANCE:
        raise data.SchemaError(f"{label}: a series WAPE does not match metrics_by_series_test.csv")
    return frame


def load_all() -> dict:
    m = check_metrics(data.load("fc_final_test_metrics"))
    series = check_series(data.load("fc_metrics_by_series_test"), m)
    return {
        "metrics": m,
        "comparison": check_comparison(data.load("fc_model_comparison_test"), m),
        "series": series,
        "horizon": check_horizon(data.load("fc_metrics_by_horizon_test"), m),
        "forecasts": check_forecasts(data.load("fc_forecasts_selected_test"), m, series),
    }


# ------------------------------------------------------------------------------------ formatting and text
def _half_up(value, places: str) -> Decimal:
    """Round a stored value half-up (21.705 -> 21.71); float formatting would round the binary value down."""
    return Decimal(str(float(value))).quantize(Decimal(places), ROUND_HALF_UP)


def pct(value) -> str:
    return f"{_half_up(value, '0.01')}%" if value is not None and math.isfinite(float(value)) else fmt.MISSING


def signed_pct(value) -> str:
    rounded = _half_up(value, "0.01")
    return f"{'+' if rounded > 0 else '−' if rounded < 0 else ''}{abs(rounded)}%"


def mase(value) -> str:
    return str(_half_up(value, "0.001"))


def one_dp(value) -> float:
    """Half-up rounding to 1 decimal of the stored 4-decimal value (Python's round() would give 370.2 for 370.25)."""
    return float(Decimal(str(value)).quantize(Decimal("0.1"), ROUND_HALF_UP)) + 0.0     # + 0.0 turns -0.0 into 0.0


def count(value) -> str:
    return fmt.format_number(value)


def level_rows(frames: dict) -> pd.DataFrame:
    """One row per level: stored WAPE from the JSON; bias, n and mean MASE from the horizon file (horizon 1,
    identical at every horizon); series count and median series size from the series file."""
    m, horizon, series = frames["metrics"]["selected"], frames["horizon"], frames["series"]
    rows = []
    for level, name in LEVELS.items():
        h = horizon[(horizon["series_level"] == level) & (horizon["horizon"] == SHOWN_HORIZON)].iloc[0]
        s = series[series["series_level"] == level]
        rows.append({"level": level, "name": name, "wape": m[f"wape_pct_{level}"], "bias": h["bias_pct"],
                     "mean_mase": h["mean_mase"], "forecasts": int(horizon.loc[horizon["series_level"] == level, "n"].sum()),
                     "series": len(s), "median_daily": s["daily_mean"].median()})
    return pd.DataFrame(rows)


def horizon_spread(horizon: pd.DataFrame) -> float:
    return float(horizon.groupby("series_level")["wape_pct"].agg(lambda x: x.max() - x.min()).max())


def ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def ranking(comparison: pd.DataFrame, model: str) -> int:
    ordered = comparison.sort_values("level_balanced_mase", kind="stable").reset_index(drop=True)
    return int(ordered.index[ordered["model"] == model][0]) + 1


def takeaway_points(frames: dict) -> list[str]:
    m, series, comparison = frames["metrics"], frames["series"], frames["comparison"]
    sel, fb = m["selected"], m["fallback"]
    clinics = series[series["series_level"] == "branch_department"]
    low, high = clinics.loc[clinics["wape_pct"].idxmin()], clinics.loc[clinics["wape_pct"].idxmax()]
    worst = series.loc[series["mase"].idxmax()]
    beats = (series["mase"] < 1).all()
    return [
        f"**Network forecasts were close to actual demand.** WAPE {pct(sel['network_wape_pct'])}, an average miss of "
        f"{sel['network_mae']:.1f} bookings a day, with a bias of {signed_pct(sel['network_bias_pct'])}.",
        f"**Errors grow as the forecast gets more detailed.** WAPE was {pct(sel['wape_pct_branch'])} for branches, "
        f"{pct(sel['wape_pct_department'])} for departments and {pct(sel['wape_pct_branch_department'])} for "
        f"clinics. Individual clinics ranged from {pct(low['wape_pct'])} ({low['series_name']}) to "
        f"{pct(high['wape_pct'])} ({high['series_name']}).",
        (f"**Every one of the {len(series)} series beat the same-weekday-last-week benchmark** (MASE below 1; highest "
         f"{mase(worst['mase'])}, {worst['series_name']})." if beats else
         f"**Not every series beat the same-weekday-last-week benchmark**: the highest MASE was "
         f"{mase(worst['mase'])} ({worst['series_name']})."),
        f"**The selected roster rule did worse on test than its fallback.** Level-balanced MASE {mase(sel['level_balanced_mase'])} "
        f"against {mase(fb['level_balanced_mase'])} for the weekday average that needs no roster; it ranked "
        f"{ordinal(ranking(comparison, sel['model']))} of {len(comparison)} models on test. The choice was frozen before the "
        "test and was not changed, so this is not evidence that using the roster improves forecasts.",
    ]


def series_label(row) -> str:
    # Two lines, so the label leaves room for the bars and their values on a phone screen.
    return f"{row['series_name']}<br>avg {row['daily_mean']:.1f} bookings/day"


def forecast_rows(forecasts: pd.DataFrame, series_id: str) -> pd.DataFrame:
    rows = forecasts[(forecasts["series_id"] == series_id) & (forecasts["horizon"] == SHOWN_HORIZON)]
    return rows.sort_values("target_date", kind="stable")


def series_caption(row, rows: pd.DataFrame) -> str:
    return (f"{row['series_name']}: {count(len(rows))} scored test days, next-day forecasts. Over the whole test "
            f"(all horizons) WAPE {pct(row['wape_pct'])}, bias {signed_pct(row['bias_pct'])}, MASE {mase(row['mase'])}. "
            "This model gives the same forecast for a date at every horizon from 1 to 7 days, so one horizon shows "
            "all of them.")


# ------------------------------------------------------------------------------------ figures
CHART_LEVELS = {"total": "Network", "branch": "Branch", "department": "Department",
                "branch_department": "Clinic<br>(branch × dept.)"}


def short_name(name: str) -> str:
    """Chart-title name: the network series is stored as 'All branches, all departments'."""
    return "Network" if name == "All branches, all departments" else name


def level_figure(levels: pd.DataFrame) -> go.Figure:
    figure = go.Figure(go.Bar(
        x=[CHART_LEVELS[level] for level in levels["level"]], y=levels["wape"], name="WAPE",
        marker_color=[CLINIC_ACCENT if level == "branch_department" else NEUTRAL for level in levels["level"]],
        text=[pct(v) for v in levels["wape"]], textposition="outside", cliponaxis=False,
        customdata=[[r["name"], pct(r["wape"]), signed_pct(r["bias"]), mase(r["mean_mase"]), count(r["series"]),
                     f"{r['median_daily']:.1f}"] for _, r in levels.iterrows()],
        hovertemplate="%{customdata[0]}<br>WAPE: %{customdata[1]}<br>Bias: %{customdata[2]}<br>Mean MASE: "
                      "%{customdata[3]}<br>Series: %{customdata[4]}, median %{customdata[5]} bookings/day"
                      "<extra></extra>"))
    charts.style_figure(figure, title="WAPE by level (test; lower is better)", height=340)
    figure.update_xaxes(type="category", title_text=None, tickangle=0)
    figure.update_yaxes(title_text="WAPE", ticksuffix="%", rangemode="tozero",
                        range=[0, max(levels["wape"]) * 1.2])
    return figure


def size_figure(series: pd.DataFrame) -> go.Figure:
    figure = go.Figure()
    for level, name in LEVELS.items():
        rows = series[series["series_level"] == level]
        figure.add_scatter(
            x=rows["daily_mean"], y=rows["wape_pct"], mode="markers", name=name,
            marker=dict(color=LEVEL_COLOURS[level], size=10, line=dict(color=charts.CARD_BG, width=1.5)),
            customdata=[[r["series_name"], f"{r['daily_mean']:.1f}", pct(r["wape_pct"]), mase(r["mase"])]
                        for _, r in rows.iterrows()],
            hovertemplate="%{customdata[0]}<br>Average %{customdata[1]} bookings/day<br>WAPE %{customdata[2]}"
                          "<br>MASE %{customdata[3]}<extra></extra>")
    charts.style_figure(figure, title="Smaller series, larger % errors (one dot per series)",
                        height=420)
    # Label the log axis at 1-2-5 steps only, so no unlabelled minor ticks are mistaken for values.
    low, high = series["daily_mean"].min(), series["daily_mean"].max()
    ticks = [v for v in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000) if low / 2 <= v <= high * 2]
    figure.update_xaxes(type="log", title_text="Average bookings per day (log scale)", tickvals=ticks,
                        ticktext=[str(v) for v in ticks], minor=dict(showgrid=False))
    figure.update_yaxes(title_text="WAPE", ticksuffix="%", rangemode="tozero")
    return figure


def actual_forecast_figure(rows: pd.DataFrame, name: str) -> go.Figure:
    dates = list(rows["target_date"])
    figure = go.Figure()
    figure.add_scatter(x=dates, y=rows["actual"], mode="lines+markers", name="Actual bookings",
                       line=dict(color=ACTUAL_COLOUR, width=2), marker=dict(color=ACTUAL_COLOUR, size=7),
                       customdata=[[d, count(a), f"{one_dp(f):.1f}"] for d, a, f in zip(dates, rows["actual"], rows["forecast"])],
                       hovertemplate="%{customdata[0]}<br>Actual: %{customdata[1]}<br>Forecast: %{customdata[2]}"
                                     "<extra></extra>")
    figure.add_scatter(x=dates, y=rows["forecast"], mode="lines+markers", name="Forecast (made the day before)",
                       line=dict(color=FORECAST_COLOUR, width=2, dash="dash"),
                       marker=dict(color=FORECAST_COLOUR, size=8, symbol="diamond"), hoverinfo="skip")
    charts.style_figure(figure, title=f"Actual vs forecast: {short_name(name)}", height=380)
    figure.update_xaxes(type="category", title_text=None, nticks=12)
    figure.update_yaxes(title_text="Scheduled bookings", rangemode="tozero")
    return figure


def error_figure(rows: pd.DataFrame, name: str) -> go.Figure:
    dates = list(rows["target_date"])
    figure = go.Figure(go.Bar(
        x=dates, y=rows["error"], name="Forecast − actual",
        marker_color=[OVER if e > 0 else UNDER for e in rows["error"]],
        customdata=[[d, f"{one_dp(e):+.1f}", count(a)] for d, e, a in zip(dates, rows["error"], rows["actual"])],
        hovertemplate="%{customdata[0]}<br>Forecast − actual: %{customdata[1]}<br>Actual: %{customdata[2]}"
                      "<extra></extra>"))
    charts.style_figure(figure, title=f"Forecast − actual: {short_name(name)}", height=280)
    figure.update_xaxes(type="category", title_text=None, nticks=12)
    figure.update_yaxes(title_text="Bookings (+ = too high)", zeroline=True, zerolinecolor=REFERENCE)
    return figure


def level_series_figure(series: pd.DataFrame, level: str) -> go.Figure:
    rows = series[series["series_level"] == level].sort_values("wape_pct", kind="stable")
    labels = [series_label(r) for _, r in rows.iterrows()]
    figure = go.Figure(go.Bar(
        y=labels, x=rows["wape_pct"], orientation="h", marker_color=LEVEL_COLOURS[level], name="WAPE",
        text=[pct(v) for v in rows["wape_pct"]], textposition="outside", cliponaxis=False,
        customdata=[[r["series_name"], pct(r["wape_pct"]), signed_pct(r["bias_pct"]), mase(r["mase"])]
                    for _, r in rows.iterrows()],
        hovertemplate="%{customdata[0]}<br>WAPE %{customdata[1]}<br>Bias %{customdata[2]}<br>MASE %{customdata[3]}"
                      "<extra></extra>"))
    charts.style_figure(figure, title=f"WAPE of every {LEVELS[level].split(' (')[0].lower()} (test)",
                        height=max(240, 120 + 38 * len(rows)))
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    figure.update_xaxes(title_text="WAPE", ticksuffix="%", rangemode="tozero",
                        range=[0, float(rows["wape_pct"].max()) * 1.3])
    return figure


def model_figure(comparison: pd.DataFrame, m: dict) -> go.Figure:
    rows = comparison.sort_values("level_balanced_mase", kind="stable")
    role = {m["selected"]["model"]: " (selected)", m["fallback"]["model"]: " (fallback)"}
    labels = [f"{name}{role.get(name, '')}" for name in rows["model"]]
    figure = go.Figure(go.Bar(
        y=labels, x=rows["level_balanced_mase"], orientation="h", marker_color=NEUTRAL, name="Level-balanced MASE",
        customdata=[[l, mase(v), pct(w), "yes" if r else "no"] for l, v, w, r in
                    zip(labels, rows["level_balanced_mase"], rows["network_wape_pct"], rows["uses_roster"])],
        hovertemplate="%{customdata[0]}<br>Level-balanced MASE %{customdata[1]}<br>Network WAPE %{customdata[2]}"
                      "<br>Uses the roster: %{customdata[3]}<extra></extra>"))
    figure.add_vline(x=1.0, line=dict(color=REFERENCE, width=2, dash="dash"), layer="below")
    figure.add_scatter(x=[None], y=[None], mode="lines", name="Benchmark (MASE = 1)", hoverinfo="skip",
                       line=dict(color=REFERENCE, width=2, dash="dash"))
    charts.style_figure(figure, title=f"All {len(rows)} models on test (lower MASE is better)",
                        height=max(320, 120 + 30 * len(rows)))
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    # The axis title is one line at every width: it ends at the right end of the axis instead of being centred
    # under it, because on a phone the plot is narrower than the title and a centred title ran off the chart.
    figure.update_xaxes(title_text=None, rangemode="tozero")
    figure.add_annotation(text="Level-balanced MASE", xref="x domain", yref="y domain", x=1, y=0, xanchor="right",
                          yanchor="top", yshift=-36, showarrow=False, font=dict(color=charts.TEXT_MUTED, size=13))
    figure.update_layout(margin_b=58)
    return figure


# ------------------------------------------------------------------------------------ tables
def level_table(levels: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"Level": levels["name"], "Series": levels["series"], "Scored forecasts": levels["forecasts"],
                         "WAPE %": levels["wape"], "Bias %": levels["bias"], "Mean MASE": levels["mean_mase"],
                         "Median bookings/day per series": levels["median_daily"].round(1)})


def series_table(series: pd.DataFrame, level: str) -> pd.DataFrame:
    rows = series[series["series_level"] == level].sort_values("wape_pct", kind="stable")
    return pd.DataFrame({"Series": rows["series_name"], "Average bookings/day": rows["daily_mean"].round(1),
                         "WAPE %": rows["wape_pct"], "Bias %": rows["bias_pct"], "MASE": rows["mase"],
                         "Scored forecasts": rows["n"]})


def forecast_table(rows: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"Date": rows["target_date"], "Actual": rows["actual"], "Forecast": rows["forecast"].map(one_dp),
                         "Forecast − actual": rows["error"].map(one_dp)})


def model_table(comparison: pd.DataFrame) -> pd.DataFrame:
    rows = comparison.sort_values("level_balanced_mase", kind="stable")
    return rows[["model", "level_balanced_mase", "network_wape_pct", "wape_pct_branch", "wape_pct_department",
                 "wape_pct_branch_department", "network_bias_pct", "uses_roster"]].rename(columns={
        "model": "Model", "level_balanced_mase": "Level-balanced MASE", "network_wape_pct": "Network WAPE %",
        "wape_pct_branch": "Branch WAPE %", "wape_pct_department": "Department WAPE %",
        "wape_pct_branch_department": "Clinic WAPE %", "network_bias_pct": "Network bias %",
        "uses_roster": "Uses roster"})


# ------------------------------------------------------------------------------------ page
def render() -> None:
    ui.page_header("Section 7 · Forecast Accuracy", "How close the demand forecasts came in a 2025 backtest",
                   "Forecasts of daily scheduled bookings, 1–7 days ahead, compared with what actually happened in "
                   "the test period (8 Nov – 31 Dec 2025). A historical backtest, not a live forecast and not a "
                   "prediction for 2026.", meta="Historical backtest · 8 Nov – 31 Dec 2025", balance=True)
    ui.synthetic_notice()
    try:
        frames = load_all()
    except (data.DataSourceError, KeyError) as error:
        ui.source_error(error)
        return
    m, series, comparison = frames["metrics"], frames["series"], frames["comparison"]
    sel, fb = m["selected"], m["fallback"]
    levels = level_rows(frames)

    ui.kpi_cards([
        ui.kpi_card("Network WAPE", pct(sel["wape_pct_total"]), sub="Total absolute error ÷ total actual bookings",
                    icon_name="layers"),
        ui.kpi_card("Branch WAPE", pct(sel["wape_pct_branch"]), sub="All 4 branches pooled", icon_name="layers"),
        ui.kpi_card("Department WAPE", pct(sel["wape_pct_department"]), sub="All 8 departments pooled",
                    icon_name="layers"),
        # The weakest level is highlighted, not hidden: clinic forecasts miss by the largest share. It closes the
        # first row of WAPE cards, in the clinic colour of the charts below.
        ui.kpi_card("Clinic WAPE", pct(sel["wape_pct_branch_department"]),
                    sub="All 32 branch–department clinics pooled", accent=CLINIC_ACCENT, icon_name="layers",
                    highlight=True),
        ui.kpi_card("Level-balanced MASE", mase(sel["level_balanced_mase"]),
                    sub="Below 1 = better than repeating last week's same weekday", icon_name="scale"),
        ui.kpi_card("Network bias", signed_pct(sel["network_bias_pct"]), sub="+ = forecasts too high overall",
                    icon_name="target"),
    ], hero=True, layout="lead4")

    left, right = st.columns([3, 2], gap="medium")
    with left:
        ui.takeaways("What the backtest shows", takeaway_points(frames), icon_name="spark")
    with right:
        ui.takeaways("What the metrics mean", METRIC_NOTES)

    ui.heading("What was tested")
    ui.kpi_cards([
        ui.kpi_list_card(f"Design (quoted from {DESIGN_DOC})", [(name, "", text) for name, text in DESIGN]),
        ui.kpi_list_card("Models (final_test_metrics.json)", [
            ("Selected", sel["model"], "Roster slots for the date × the booking rate of the last 4 same weekdays; "
                                       "needs next week's roster at the forecast date"),
            ("Fallback", fb["model"], "Average of all past same weekdays; needs no roster"),
            ("Selection metric", "", m["selection"]["metric"]),
            ("Scored test days", count(series["n"].iloc[0] // 7), "Network operating days, each forecast from 7 "
                                                                   "origins (horizons 1–7)"),
        ]),
    ], stretch=True)

    ui.heading("Why accuracy differs by level")
    by_level, by_size = level_figure(levels), size_figure(series)
    charts.match_heights(by_level, by_size, share_top=False)
    left, right = st.columns([2, 3], gap="medium")
    with left:
        ui.chart_panel(by_level, "fc_levels",
                       note=f"Each level's WAPE pools the absolute errors of all its series. A one-booking miss is a "
                            f"small share of the network's {levels.iloc[0]['median_daily']:.0f} bookings a day but a "
                            f"large share of a typical clinic's {levels.iloc[3]['median_daily']:.1f} (the median "
                            "clinic), and random day-to-day changes in small series partly cancel out in larger "
                            "totals. Stored metrics are identical at every horizon from 1 to 7 days (largest "
                            f"difference {horizon_spread(frames['horizon']):.2f} percentage points).")
    with right:
        ui.chart_panel(by_size, "fc_size",
                       note="Average bookings per day is the series' actual test total divided by its number of "
                            "scored forecasts. The horizontal axis is logarithmic so the network and the smallest "
                            "clinics fit on one chart.")
    with st.expander("Levels (table view)"):
        st.dataframe(level_table(levels), hide_index=True, width="stretch")

    ui.heading("Forecast versus actual")
    with ui.panel("fc_pick_panel"):
        level_name = st.radio("Level", list(LEVELS.values()), horizontal=True, key="fc_level")
        level = next(k for k, v in LEVELS.items() if v == level_name)
        options = series[series["series_level"] == level].sort_values("actual_total", ascending=False, kind="stable")
        if level == "total":
            row = options.iloc[0]
        else:
            names = list(options["series_name"])
            pick = st.selectbox("Series", names, key=f"fc_series_{level}")
            row = options.iloc[names.index(pick)]
    ui.spacer(0.75)
    rows = forecast_rows(frames["forecasts"], row["series_id"])
    with ui.panel("fc_series_panel"):
        ui.chart_panel(actual_forecast_figure(rows, row["series_name"]), "fc_actual", in_panel=False)
        ui.chart_panel(error_figure(rows, row["series_name"]), "fc_error", in_panel=False,
                       note=series_caption(row, rows))
    with st.expander(f"{row['series_name']} by day (table view)"):
        st.dataframe(forecast_table(rows), hide_index=True, width="stretch")
    if level != "total":
        ui.chart_panel(level_series_figure(series, level), "fc_level_series")
        with st.expander(f"Every {level_name.split(' (')[0].lower()} (table view)"):
            st.dataframe(series_table(series, level), hide_index=True, width="stretch")

    ui.heading("The selected model and the alternatives")
    ui.chart_panel(model_figure(comparison, m), "fc_models",
                   note=f"The selected roster rule ({sel['model']}) was chosen on validation data, where it was within "
                        f"2% of the best score and the simplest of the tied models. On test it ranked "
                        f"{ordinal(ranking(comparison, sel['model']))} of {len(comparison)}, behind its fallback "
                        f"({fb['model']}, {ordinal(ranking(comparison, fb['model']))}). The best test score is not "
                        "adopted after the fact, because that would turn the test period into a second validation "
                        "period; with about eight weeks of test data, differences of about 2% are not reliable.")
    with st.expander("All models on the test period (table view)"):
        st.dataframe(model_table(comparison), hide_index=True, width="stretch")

    ui.heading("Limits of this evaluation")
    ui.takeaways("Read the results with these in mind", CAVEATS + [
        f"**Forecast intervals are not shown.** The outputs store 80% and 95% intervals, but on test they contained "
        f"{pct(m['coverage']['coverage_80_pct'])} and {pct(m['coverage']['coverage_95_pct'])} of actual values, below "
        "their stated levels. They are empirical ranges, not guaranteed confidence intervals.",
    ])

    ui.footer(f"{data.SYNTHETIC_NOTE} Sources: {', '.join(SOURCES)} (Module 5 outputs) and {DESIGN_DOC} for the "
              "definitions. A historical backtest of one simulated year; not a live forecast.")

if __name__ == "__main__":
    render()
