"""No-Show Prediction page: how well the Module 4 model ranked no-shows on held-out test bookings, compared
with a lead-time-only baseline and with chance. Evaluation results only.

Sources (Module 4 outputs, read as stored; all registered in dashboard.data):
    reports/noshow/final_test_metrics.json           selected model, threshold, test metrics with 95% CIs, baselines
    reports/noshow/threshold_comparison_test.csv     test precision / recall at fixed threshold rules
    reports/noshow/subgroup_evaluation.csv           test ROC-AUC with 95% CIs by patient type, age group, weekday
    reports/noshow/feature_importance_permutation.csv  validation permutation importance (why lead time matches)
The question, target, unit and data periods are quoted from docs/MODULE4_NOSHOW_PREDICTION.md, because the
outputs above do not contain them.

What the page must not do:
  * claim the model beats the lead-time baseline (it does not: the baseline lies inside the model's CIs);
  * present the threshold as operationally optimal (it maximises F1 on validation; no cost analysis exists);
  * suggest the model is deployed or ready for decisions, show patient-level scores, or claim it prevents
    no-shows, improves revenue, or that features cause no-shows.
Every displayed metric is checked for internal consistency (confusion-matrix counts against n, positives,
precision, recall and flagged share; CIs around their estimates; baselines on the same test sample) before
anything is drawn. All appointment data is SYNTHETIC.
"""

from __future__ import annotations

import math

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import charts, data, formatting as fmt, ui

SOURCES = ("reports/noshow/final_test_metrics.json", "reports/noshow/threshold_comparison_test.csv",
           "reports/noshow/subgroup_evaluation.csv", "reports/noshow/feature_importance_permutation.csv")
SOURCE_KEYS = ("ns_final_test_metrics", "ns_threshold_comparison_test", "ns_subgroup_evaluation",
               "ns_feature_importance")
DESIGN_DOC = "docs/MODULE4_NOSHOW_PREDICTION.md"

# Quoted from DESIGN_DOC (sections 1, 2 and 5): the evaluation outputs do not hold these facts.
DESIGN = (
    ("Question", "When an appointment is booked, how likely is it that the patient will not attend?"),
    ("Target", "No-show (1) versus completed visit (0). Cancelled appointments are excluded: the patient gave "
               "notice, so it is a different problem."),
    ("Prediction time", "The booking date; only information known at booking is used."),
    ("Data split", "Chronological: train 1 Jan – 15 Sep 2025, validation 16 Sep – 6 Nov, test 7 Nov – 31 Dec. "
                   "The test period was used once, after the model and threshold were frozen."),
)
SUBGROUP_VIEWS = {"Patient type": "patient_type", "Age group": "age_group", "Weekday": "appointment_weekday"}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
TOP_K_PREFIX = "top "

RANKER = charts.CATEGORICAL[0]          # model and lead-time baseline share one colour: neither is favoured
CHANCE = "#6B7489"
PRECISION_COLOUR, RECALL_COLOUR = charts.CATEGORICAL[0], charts.CATEGORICAL[1]
REFERENCE = charts.TEXT_MUTED
TOLERANCE = 1e-6

TEST_FIELDS = ("n", "positives", "prevalence_pct", "roc_auc", "pr_auc", "threshold", "flagged_pct", "precision",
               "recall", "specificity", "accuracy", "tp", "fp", "fn", "tn", "roc_auc_ci95", "pr_auc_ci95")
BASELINE_FIELDS = ("n", "positives", "prevalence_pct", "roc_auc", "pr_auc")
SELECTION_FIELDS = ("model", "family", "imbalance", "threshold", "threshold_rule", "selection_metric")
THRESHOLD_NUMERIC = ("threshold", "flagged_pct", "precision", "recall", "f1", "specificity", "accuracy",
                     "tp", "fp", "fn", "tn")
SUBGROUP_NUMERIC = ("n", "positives", "prevalence_pct", "roc_auc", "roc_auc_ci_low", "roc_auc_ci_high")

READING_NOTES = [
    "**ROC-AUC measures ranking, not accuracy.** It is the chance that a randomly chosen no-show is given a "
    "higher risk than a randomly chosen attended visit. 0.5 is a coin toss and 1.0 is a perfect ranking. It is "
    "not the share of correct predictions.",
    "**PR-AUC measures how well the highest-ranked bookings pick out no-shows.** Its chance level is the share "
    "of no-shows in the test sample, so it must be read against that share, not against 1.0.",
    "**Accuracy is misleading here.** Most bookings are attended, so predicting that everyone attends is "
    "already right most of the time while finding no no-shows at all.",
    "**The threshold is a statistical choice, not an operational one.** It maximises F1 on validation data. "
    "No analysis of the costs of missed or wrongly flagged no-shows was done, so no threshold is shown as best "
    "for a hospital.",
    "**Feature importance describes the model, not causes.** It shows which inputs the model relies on, not "
    "why patients miss appointments.",
    "**This page differs from Section 3.** Section 3 describes observed no-show rates over all 100,000 "
    "bookings. This page evaluates a model on held-out test bookings only, with cancellations left out.",
]
CANNOT = [
    "**It is not deployed.** It is not used by any hospital and is not ready for clinical or operational "
    "decisions.",
    "**No patient-level risk scores are shown,** and no individual patient or booking appears on this page.",
    "**It does not prevent no-shows or change revenue.** It only ranks bookings; no intervention was tested.",
    "**It learned from one simulated year.** Results describe the Module 1 simulation, not real patients.",
]


# ------------------------------------------------------------------------------------ checks
def _number(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise data.SchemaError(f"final_test_metrics.json: {label} is missing or not a number ({value!r})")
    return float(value)


def _require(block: dict, fields, label: str) -> None:
    if not isinstance(block, dict):
        raise data.SchemaError(f"final_test_metrics.json: {label} must be an object")
    missing = [f for f in fields if f not in block]
    if missing:
        raise data.SchemaError(f"final_test_metrics.json: {label} is missing {missing}")


def _ratio(field: str, value: float, label: str) -> None:
    if not 0.0 <= value <= 1.0:
        raise data.SchemaError(f"final_test_metrics.json: {label}.{field} = {value} is outside 0-1")


def _interval(block: dict, field: str, label: str) -> tuple[float, float]:
    pair = block[f"{field}_ci95"]
    if not isinstance(pair, list) or len(pair) != 2:
        raise data.SchemaError(f"final_test_metrics.json: {label}.{field}_ci95 must be [low, high]")
    low, high = (_number(v, f"{label}.{field}_ci95") for v in pair)
    if not low <= block[field] <= high:
        raise data.SchemaError(f"final_test_metrics.json: {label}.{field} is not inside its 95% interval")
    return low, high


def check_metrics(metrics: dict) -> dict:
    """Validate the JSON and return the figures the page uses, as plain floats."""
    _require(metrics, ("selection", "test_metrics", "test_baselines"), "the file")
    _require(metrics["selection"], SELECTION_FIELDS, "selection")
    test = dict(metrics["test_metrics"])
    _require(test, TEST_FIELDS, "test_metrics")
    for field in TEST_FIELDS:
        if not field.endswith("_ci95"):
            test[field] = _number(test[field], f"test_metrics.{field}")
    for field in ("roc_auc", "pr_auc", "threshold", "precision", "recall", "specificity", "accuracy"):
        _ratio(field, test[field], "test_metrics")
    tp, fp, fn, tn = (test[c] for c in ("tp", "fp", "fn", "tn"))
    if tp + fp + fn + tn != test["n"] or tp + fn != test["positives"]:
        raise data.SchemaError("final_test_metrics.json: the confusion-matrix counts do not add up to n and positives")
    derived = {"precision": tp / (tp + fp), "recall": tp / (tp + fn), "specificity": tn / (tn + fp),
               "accuracy": (tp + tn) / test["n"]}
    for field, value in derived.items():
        if abs(test[field] - value) > TOLERANCE:
            raise data.SchemaError(f"final_test_metrics.json: test_metrics.{field} does not match the confusion matrix")
    for field, value in (("prevalence_pct", 100 * test["positives"] / test["n"]),
                         ("flagged_pct", 100 * (tp + fp) / test["n"])):
        if abs(test[field] - value) > 0.005 + TOLERANCE:
            raise data.SchemaError(f"final_test_metrics.json: test_metrics.{field} does not match the counts")
    test["roc_ci"] = _interval(test, "roc_auc", "test_metrics")
    test["pr_ci"] = _interval(test, "pr_auc", "test_metrics")
    threshold = _number(metrics["selection"]["threshold"], "selection.threshold")
    if abs(round(threshold, 3) - test["threshold"]) > TOLERANCE:
        raise data.SchemaError("final_test_metrics.json: the test threshold is not the frozen selection threshold")

    baselines = {}
    for key in ("baseline_lead_time_only", "baseline_prior"):
        if key not in metrics["test_baselines"]:
            raise data.SchemaError(f"final_test_metrics.json: test_baselines.{key} is missing; the comparison "
                                   "cannot be shown without it")
        block = dict(metrics["test_baselines"][key])
        _require(block, BASELINE_FIELDS, key)
        for field in BASELINE_FIELDS:
            block[field] = _number(block[field], f"{key}.{field}")
        for field in ("roc_auc", "pr_auc"):
            _ratio(field, block[field], key)
        if (block["n"], block["positives"]) != (test["n"], test["positives"]):
            raise data.SchemaError(f"final_test_metrics.json: {key} was not scored on the same test sample")
        baselines[key] = block
    return {"selection": metrics["selection"], "test": test, "lead": baselines["baseline_lead_time_only"],
            "prior": baselines["baseline_prior"], "note": metrics.get("data_note", "")}


def _numeric(frame: pd.DataFrame, columns, label: str) -> pd.DataFrame:
    frame = data.require_numeric(frame, columns, label).copy()
    for column in columns:
        frame[column] = pd.to_numeric(frame[column])
    return frame


def check_thresholds(frame: pd.DataFrame, test: dict) -> pd.DataFrame:
    label = "threshold_comparison_test.csv"
    frame = _numeric(frame, THRESHOLD_NUMERIC, label)
    totals = frame["tp"] + frame["fp"] + frame["fn"] + frame["tn"]
    if (totals != test["n"]).any() or ((frame["tp"] + frame["fn"]) != test["positives"]).any():
        raise data.SchemaError(f"{label}: a row's counts do not add up to the {fmt.format_number(test['n'])} test "
                               "bookings and their no-shows")
    flagged = frame["tp"] + frame["fp"]
    precision = (frame["tp"] / flagged.where(flagged > 0)).fillna(0.0)
    if ((frame["precision"] - precision).abs() > 0.00005 + TOLERANCE).any() or \
            ((frame["recall"] - frame["tp"] / test["positives"]).abs() > 0.00005 + TOLERANCE).any():
        raise data.SchemaError(f"{label}: precision or recall does not match the row's counts")
    return frame


def check_subgroups(frame: pd.DataFrame, test: dict) -> pd.DataFrame:
    label = "subgroup_evaluation.csv"
    frame = _numeric(frame, SUBGROUP_NUMERIC, label)
    rows = frame[frame["split"] == "test"]
    overall = rows[rows["group_by"] == "overall"]
    if len(overall) != 1 or (overall.iloc[0]["n"], overall.iloc[0]["positives"]) != (test["n"], test["positives"]):
        raise data.SchemaError(f"{label}: the overall test row does not match the test sample")
    if ((rows["roc_auc"] < rows["roc_auc_ci_low"]) | (rows["roc_auc"] > rows["roc_auc_ci_high"])).any():
        raise data.SchemaError(f"{label}: a subgroup ROC-AUC lies outside its own interval")
    for group_by in SUBGROUP_VIEWS.values():
        part = rows[rows["group_by"] == group_by]
        if part.empty:
            raise data.SchemaError(f"{label}: no test rows for {group_by}")
        if part["n"].sum() != test["n"] or part["positives"].sum() != test["positives"]:
            raise data.SchemaError(f"{label}: the {group_by} test groups do not add up to the test sample")
    return rows


def load_all() -> dict:
    metrics = check_metrics(data.load("ns_final_test_metrics"))
    return {
        "metrics": metrics,
        "thresholds": check_thresholds(data.load("ns_threshold_comparison_test"), metrics["test"]),
        "subgroups": check_subgroups(data.load("ns_subgroup_evaluation"), metrics["test"]),
        "importance": _numeric(data.load("ns_feature_importance"), ("roc_auc_drop_mean", "pr_auc_drop_mean"),
                               "feature_importance_permutation.csv"),
    }


# ------------------------------------------------------------------------------------ formatting and text
def auc(value) -> str:
    return f"{float(value):.3f}"


def stored(value) -> str:
    """Subgroup metrics are stored to 4 decimals; showing them at 3 would round them twice."""
    return f"{float(value):.4f}"


def share(fraction) -> str:
    return fmt.format_pct(100 * float(fraction), 1)


def count(value) -> str:
    return fmt.format_number(value)


def interval(pair) -> str:
    return f"{auc(pair[0])}–{auc(pair[1])}"


def inside(value: float, pair) -> bool:
    return pair[0] <= value <= pair[1]


def comparison_sentence(m: dict) -> str:
    """The model-versus-baseline verdict, decided by the stored intervals, never by which number is larger."""
    test, lead = m["test"], m["lead"]
    if inside(lead["roc_auc"], test["roc_ci"]) and inside(lead["pr_auc"], test["pr_ci"]):
        return (f"**The model does not outperform the lead-time-only baseline.** Its ROC-AUC is {auc(test['roc_auc'])} "
                f"against {auc(lead['roc_auc'])}, and its PR-AUC {auc(test['pr_auc'])} against "
                f"{auc(lead['pr_auc'])}. Both baseline values lie inside the model's 95% intervals "
                f"({interval(test['roc_ci'])} and {interval(test['pr_ci'])}), so the two cannot be told apart.")
    return (f"**The model and the lead-time-only baseline differ beyond the model's 95% intervals.** ROC-AUC "
            f"{auc(test['roc_auc'])} against {auc(lead['roc_auc'])}; PR-AUC {auc(test['pr_auc'])} against "
            f"{auc(lead['pr_auc'])}. The baseline has no stored interval, so this is not a formal test.")


def accuracy_trap(test: dict) -> float:
    """Accuracy of predicting that every booking is attended: the attended share of the test sample."""
    return 100 * (test["n"] - test["positives"]) / test["n"]


def takeaway_points(m: dict) -> list[str]:
    test = m["test"]
    flagged = test["tp"] + test["fp"]
    return [
        f"**Predictive performance is modest.** On {count(test['n'])} held-out test bookings the model's ROC-AUC "
        f"was {auc(test['roc_auc'])}, where 0.5 is chance and 1.0 is perfect.",
        comparison_sentence(m),
        f"**PR-AUC was {auc(test['pr_auc'])} against a chance level of {auc(test['prevalence_pct'] / 100)}**, the "
        f"share of no-shows in the test sample ({fmt.format_pct(test['prevalence_pct'], 2)}).",
        f"**At the selected threshold most flagged bookings were attended.** {count(flagged)} bookings "
        f"({fmt.format_pct(test['flagged_pct'], 2)}) were flagged; {count(test['tp'])} of them were no-shows "
        f"(precision {share(test['precision'])}). {count(test['fn'])} of the {count(test['positives'])} no-shows "
        f"were not flagged (recall {share(test['recall'])}).",
    ]


def cannot_points(subgroups: pd.DataFrame) -> list[str]:
    """The fixed limits, plus a statement for each patient type whose test interval includes chance."""
    rows = subgroups[subgroups["group_by"] == "patient_type"]
    weak = rows[rows["roc_auc_ci_low"] <= 0.5]
    extra = [f"**It cannot be shown to rank {g.lower()} patients better than chance.** Their test ROC-AUC is "
             f"{stored(a)} with a 95% interval of {stored(lo)}–{stored(hi)}, which includes 0.5 (see Performance by group)."
             for g, a, lo, hi in zip(weak["group"], weak["roc_auc"], weak["roc_auc_ci_low"], weak["roc_auc_ci_high"])]
    return CANNOT[:3] + extra + CANNOT[3:]


def tradeoff_caption(thresholds: pd.DataFrame) -> str:
    rows = tradeoff_rows(thresholds)
    best = rows.loc[rows["precision"].idxmax()]
    cutoff = thresholds[~thresholds["rule"].str.startswith(TOP_K_PREFIX) & (thresholds["flagged_pct"] < 0.05)]
    empty = (f" The table also lists fixed probability cut-offs: from {cutoff['threshold'].min():.2f} upwards fewer "
             "than 0.05% of bookings are flagged, because predicted probabilities rarely go that high."
             if len(cutoff) else "")
    return (f"Each point flags a fixed share of test bookings with the highest predicted risk. Precision is at most "
            f"{share(best['precision'])} (flagging the {best['rule']}), so most flagged bookings are attended at every "
            f"share shown. No point is marked as best.{empty}")


def subgroup_rows(subgroups: pd.DataFrame, group_by: str) -> pd.DataFrame:
    rows = subgroups[subgroups["group_by"] == group_by].copy()
    if group_by == "appointment_weekday":
        order = {day: i for i, day in enumerate(WEEKDAYS)}
        rows = rows.sort_values("group", key=lambda s: s.map(order).fillna(len(order)), kind="stable")
    return rows


def subgroup_caption(rows: pd.DataFrame, test: dict) -> str:
    chance = list(rows.loc[rows["roc_auc_ci_low"] <= 0.5, "group"])
    note = (f" The interval for {', '.join(chance)} includes 0.5, so there is no evidence the model ranks "
            f"{'that group' if len(chance) == 1 else 'those groups'} better than chance." if chance else
            " Every interval here excludes 0.5.")
    return (f"Test bookings only; n is the number of bookings and no-shows in each group. Values are shown at the "
            f"4 decimals stored in the subgroup file. Lines show 95% bootstrap "
            f"intervals (500 resamples per group). Overlapping intervals mean the groups cannot be told apart; they "
            f"do not show that the model works equally well for all of them.{note} The dotted line is chance and "
            f"the dashed line is the overall "
            f"test ROC-AUC ({auc(test['roc_auc'])}).")


# ------------------------------------------------------------------------------------ figures
AXIS_TICKS = (0, 0.2, 0.4, 0.6, 0.8, 1.0)   # the model-comparison charts' full 0-1 axis


def comparison_figure(m: dict, metric: str) -> go.Figure:
    """Model, lead-time baseline and chance on one 0-1 axis, in one colour for both rankers."""
    test, lead, prior = m["test"], m["lead"], m["prior"]
    is_roc = metric == "roc_auc"
    ci = test["roc_ci"] if is_roc else test["pr_ci"]
    names = ["Selected model (logistic regression)", "Lead-time-only baseline",
             "Chance (no information)" if is_roc else "Chance (share of no-shows)"]
    values = [test[metric], lead[metric], prior[metric]]
    notes = [f"95% interval {interval(ci)}", "No interval stored", "Reference level"]
    label = "ROC-AUC" if is_roc else "PR-AUC"
    figure = go.Figure(go.Bar(
        y=names, x=values, orientation="h", marker_color=[RANKER, RANKER, CHANCE], name=label,
        customdata=[[n, auc(v), note] for n, v, note in zip(names, values, notes)],
        hovertemplate="%{customdata[0]}<br>" + label + ": %{customdata[1]}<br>%{customdata[2]}<extra></extra>"))
    # Only the model has a stored interval: drawn as its own line, so the baselines get no empty whisker.
    figure.add_scatter(x=[ci[0], ci[1]], y=[names[0], names[0]], mode="lines+markers", name="95% interval",
                       line=dict(color=charts.TEXT, width=2), marker=dict(symbol="line-ns-open", size=12,
                                                                         color=charts.TEXT),
                       hovertemplate=f"Model 95% interval: {interval(ci)}<extra></extra>")
    for name, value, end in zip(names, values, (ci[1], values[1], values[2])):
        figure.add_annotation(x=end, y=name, text=auc(value), showarrow=False, xanchor="left", xshift=8,
                              font=dict(color=charts.TEXT, size=13))
    title = "ROC-AUC on the test bookings (ranking; 0.5 = chance)" if is_roc else \
        "PR-AUC on the test bookings (chance = share of no-shows)"
    figure.update_layout(showlegend=False)        # no legend, so style_figure keeps no room for one
    charts.style_figure(figure, title=title, height=240 + charts.TITLE_LINE_PX)    # both titles wrap to two lines
    # Ticks every 0.2 stay horizontal on a phone screen; every 0.1 turned vertical and ran into the next chart.
    # The 1.0 label sits on the plot's right edge: with no right margin Plotly hid it, so the axis looked as if
    # it stopped at 0.8. Listed ticks and a right margin keep the whole 0-1 scale labelled.
    figure.update_xaxes(range=[0, 1], tickvals=AXIS_TICKS, ticktext=[f"{t:.1f}" if t else "0" for t in AXIS_TICKS],
                        title_text=None)
    figure.update_layout(margin_r=28)
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    return figure


def tradeoff_rows(thresholds: pd.DataFrame) -> pd.DataFrame:
    return thresholds[thresholds["rule"].str.startswith(TOP_K_PREFIX)].sort_values("flagged_pct", kind="stable")


def tradeoff_figure(thresholds: pd.DataFrame, test: dict) -> go.Figure:
    rows = tradeoff_rows(thresholds)
    figure = go.Figure()
    for name, column, colour in (("Precision (flagged bookings that were no-shows)", "precision", PRECISION_COLOUR),
                                 ("Recall (no-shows that were flagged)", "recall", RECALL_COLOUR)):
        figure.add_scatter(
            x=rows["flagged_pct"], y=100 * rows[column], mode="lines+markers", name=name,
            line=dict(color=colour), marker=dict(color=colour, size=9),
            customdata=[[r, fmt.format_pct(f, 2), share(v), count(tp), count(tp + fp)] for r, f, v, tp, fp in
                        zip(rows["rule"], rows["flagged_pct"], rows[column], rows["tp"], rows["fp"])],
            hovertemplate="Flag the %{customdata[0]} (%{customdata[1]} of bookings)<br>" + name.split(" (")[0] +
                          ": %{customdata[2]}<br>%{customdata[3]} no-shows among %{customdata[4]} flagged"
                          "<extra></extra>")
    figure.add_hline(y=test["prevalence_pct"], line=dict(color=REFERENCE, width=2, dash="dash"), layer="below")
    figure.add_scatter(x=[None], y=[None], mode="lines", hoverinfo="skip",
                       name=f"Share of no-shows ({fmt.format_pct(test['prevalence_pct'], 2)})",
                       line=dict(color=REFERENCE, width=2, dash="dash"))
    charts.style_figure(figure, title="Precision and recall by share of test bookings flagged",
                        height=380)
    figure.update_xaxes(title_text="Share of test bookings flagged<br>as highest risk", ticksuffix="%", range=[0, 45])
    figure.update_yaxes(title_text="Percent", ticksuffix="%", range=[0, 100])
    return figure


def subgroup_figure(rows: pd.DataFrame, test: dict, label: str) -> go.Figure:
    names = [f"{g}<br>n = {count(n)}, {count(p)} no-shows" for g, n, p in zip(rows["group"], rows["n"], rows["positives"])]
    figure = go.Figure(go.Scatter(
        x=rows["roc_auc"], y=names, mode="markers", name="Test ROC-AUC", marker=dict(color=RANKER, size=10),
        error_x=dict(type="data", symmetric=False, array=rows["roc_auc_ci_high"] - rows["roc_auc"],
                     arrayminus=rows["roc_auc"] - rows["roc_auc_ci_low"], color=RANKER, thickness=1.5, width=5),
        customdata=[[g, stored(a), stored(lo), stored(hi), count(n), count(p), fmt.format_pct(r, 2)] for g, a, lo, hi, n, p, r
                    in zip(rows["group"], rows["roc_auc"], rows["roc_auc_ci_low"], rows["roc_auc_ci_high"],
                           rows["n"], rows["positives"], rows["prevalence_pct"])],
        hovertemplate="%{customdata[0]}<br>ROC-AUC %{customdata[1]} (95% interval %{customdata[2]}–%{customdata[3]})"
                      "<br>%{customdata[4]} bookings, %{customdata[5]} no-shows (%{customdata[6]})<extra></extra>"))
    chance = dict(color=CHANCE, width=2, dash="dot")
    overall = dict(color=REFERENCE, width=2, dash="dash")
    figure.add_vline(x=0.5, line=chance, layer="below")
    figure.add_vline(x=test["roc_auc"], line=overall, layer="below")
    figure.add_scatter(x=[None], y=[None], mode="lines", hoverinfo="skip", name="Chance (0.5)", line=chance)
    figure.add_scatter(x=[None], y=[None], mode="lines", hoverinfo="skip",
                       name=f"Overall test {auc(test['roc_auc'])}", line=overall)
    charts.style_figure(figure, title=f"Test ROC-AUC by {label.lower()}, with 95% intervals",
                        height=max(300, 150 + 52 * len(rows)))
    figure.update_xaxes(range=[0.4, 0.75], title_text="ROC-AUC")
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    return figure


# ------------------------------------------------------------------------------------ tables
def comparison_table(m: dict) -> pd.DataFrame:
    test, lead, prior = m["test"], m["lead"], m["prior"]
    return pd.DataFrame({
        "Ranking": ["Selected model (logistic regression)", "Lead-time-only baseline", "Chance (no information)"],
        "ROC-AUC": [test["roc_auc"], lead["roc_auc"], prior["roc_auc"]],
        "ROC-AUC 95% interval": [interval(test["roc_ci"]), "not stored", "—"],
        "PR-AUC": [test["pr_auc"], lead["pr_auc"], prior["pr_auc"]],
        "PR-AUC 95% interval": [interval(test["pr_ci"]), "not stored", "—"],
        "Test bookings": [test["n"], lead["n"], prior["n"]],
    })


def confusion_table(test: dict) -> pd.DataFrame:
    return pd.DataFrame({"Test bookings": ["Was a no-show", "Was attended"],
                         "Flagged": [count(test["tp"]), count(test["fp"])],
                         "Not flagged": [count(test["fn"]), count(test["tn"])]})


def threshold_table(thresholds: pd.DataFrame) -> pd.DataFrame:
    table = thresholds[["rule", "threshold", "flagged_pct", "precision", "recall", "tp", "fp", "fn", "tn"]].copy()
    table[["precision", "recall"]] = table[["precision", "recall"]] * 100
    return table.rename(columns={"rule": "Rule", "threshold": "Probability cut-off", "flagged_pct": "Flagged %",
                                 "precision": "Precision %", "recall": "Recall %", "tp": "Flagged no-shows",
                                 "fp": "Flagged, attended", "fn": "Missed no-shows", "tn": "Not flagged, attended"})


def importance_table(importance: pd.DataFrame) -> pd.DataFrame:
    rows = importance.sort_values("roc_auc_drop_mean", ascending=False, kind="stable")
    return rows[["feature", "roc_auc_drop_mean", "pr_auc_drop_mean"]].rename(columns={
        "feature": "Input", "roc_auc_drop_mean": "ROC-AUC drop when shuffled",
        "pr_auc_drop_mean": "PR-AUC drop when shuffled"})


def importance_figure(importance: pd.DataFrame) -> go.Figure:
    """Every input's stored mean ROC-AUC drop when shuffled, largest first, with its stored standard deviation."""
    rows = importance.sort_values("roc_auc_drop_mean", ascending=False, kind="stable")
    figure = go.Figure(go.Bar(
        x=rows["roc_auc_drop_mean"], y=rows["feature"], orientation="h", marker_color=charts.CATEGORICAL[0],
        error_x=dict(type="data", array=rows["roc_auc_drop_std"], color=charts.TEXT_MUTED, thickness=1.2, width=3),
        customdata=[[f"{m:.5f}", f"{sd:.5f}"] for m, sd in zip(rows["roc_auc_drop_mean"], rows["roc_auc_drop_std"])],
        hovertemplate="%{y}<br>ROC-AUC drop: %{customdata[0]} (sd %{customdata[1]})<extra></extra>"))
    charts.style_figure(figure, title="Drop in validation ROC-AUC when each input is shuffled",
                        height=140 + 20 * len(rows))
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False, tickfont=dict(size=11))
    figure.update_xaxes(title_text="Mean ROC-AUC drop<br>(higher = relied on more)", zeroline=True,
                        zerolinecolor=charts.TEXT_MUTED)
    figure.update_layout(bargap=0.35)
    return figure


def importance_sentence(importance: pd.DataFrame) -> str:
    rows = importance.sort_values("roc_auc_drop_mean", ascending=False, kind="stable")
    top, second = rows.iloc[0], rows.iloc[1]
    lead = (" The model relies mostly on booking lead time, which is consistent with a lead-time-only rule ranking "
            "bookings as well as the full model." if top["feature"] == "lead_time_days" else "")
    return (f"On the validation bookings, shuffling {top['feature']} lowered the model's ROC-AUC by "
            f"{auc(top['roc_auc_drop_mean'])}; no other input lowered it by more than "
            f"{auc(second['roc_auc_drop_mean'])}.{lead} This describes the model, not why patients miss "
            "appointments.")


# ------------------------------------------------------------------------------------ page
def render() -> None:
    ui.page_header("Section 6 · No-Show Prediction", "How well a booking-time model ranks no-shows",
                   "An evaluation of the Module 4 model on held-out test bookings, compared with a rule that uses "
                   "booking lead time alone. Evaluation results only: no patient-level risk scores.",
                   meta="Held-out test bookings · evaluation only")
    ui.synthetic_notice()
    try:
        frames = load_all()
    except (data.DataSourceError, KeyError) as error:
        ui.source_error(error)
        return
    m, thresholds, subgroups = frames["metrics"], frames["thresholds"], frames["subgroups"]
    test, lead, selection = m["test"], m["lead"], m["selection"]

    # Each model card sits beside its baseline card (ROC-AUC pair, then PR-AUC pair), never apart.
    ui.kpi_cards([
        ui.kpi_card("Model ROC-AUC (test)", auc(test["roc_auc"]), sub=f"95% interval {interval(test['roc_ci'])}. "
                    "Ranking quality; 0.5 = chance, 1.0 = perfect", icon_name="trend"),
        ui.kpi_card("Lead-time-only baseline ROC-AUC", auc(lead["roc_auc"]), sub="Same test bookings; no interval stored",
                    icon_name="clock"),
        ui.kpi_card("Model PR-AUC (test)", auc(test["pr_auc"]), sub=f"95% interval {interval(test['pr_ci'])}. "
                    f"Chance level {auc(test['prevalence_pct'] / 100)}", icon_name="trend"),
        ui.kpi_card("Lead-time-only baseline PR-AUC", auc(lead["pr_auc"]), sub="Same test bookings; no interval stored",
                    icon_name="clock"),
    ], hero=True)
    ui.spacer(0.25)
    card, points = st.columns([1, 3], gap="medium")
    with card:
        ui.kpi_cards([ui.kpi_card("Test no-shows", fmt.format_pct(test["prevalence_pct"], 2),
                                  sub=f"{count(test['positives'])} of {count(test['n'])} test bookings (cancellations "
                                      "excluded)", icon_name="missed")], stretch=True, fill=True)
    with points:
        ui.takeaways("What the evaluation shows", takeaway_points(m), icon_name="spark")

    ui.heading("Model versus baseline")
    roc, pr = comparison_figure(m, "roc_auc"), comparison_figure(m, "pr_auc")
    left, right = st.columns(2, gap="medium")
    with left:
        ui.chart_panel(roc, "nsp_roc")
    with right:
        ui.chart_panel(pr, "nsp_pr")
    ui.caption("Both rankers are drawn in the same colour on a full 0–1 axis. The light line on the model's bar is its "
               "95% bootstrap interval (1,000 resamples); the baselines have no stored interval. Chance is a rule "
               "that gives every booking the same risk.")
    with st.expander("Comparison (table view)"):
        st.dataframe(comparison_table(m), hide_index=True, width="stretch")
    left, right = st.columns(2, gap="medium")
    with left:
        ui.takeaways("How to read these figures", READING_NOTES)
    with right:
        ui.kpi_cards([
            ui.kpi_list_card("Selected model (final_test_metrics.json)", [
                ("Model", "", f"{selection['family']} ({selection['model']}); class re-balancing: "
                              f"{selection['imbalance']}"),
                ("Chosen by", "", f"On validation data: {selection['selection_metric']}"),
                ("Threshold", f"{float(selection['threshold']):.3f}", f"Rule: {selection['threshold_rule']}"),
                ("Test sample", count(test["n"]), f"{count(test['positives'])} no-shows; scored once, after freezing"),
            ])], stretch=True)

    ui.heading("What was evaluated")
    ui.kpi_cards([ui.kpi_list_card(f"Design (quoted from {DESIGN_DOC})", [(name, "", text) for name, text in DESIGN])],
                 stretch=True)

    ui.heading("The selected threshold and the trade-off")
    # The figures at the selected threshold (cards two by two, beside the counts they come from), then the
    # trade-off across thresholds at full width: neighbours of similar height, so no panel is left half empty.
    cards, table = st.columns([3, 2], gap="medium")
    with cards:
        ui.kpi_cards([
            ui.kpi_card("Bookings flagged", fmt.format_pct(test["flagged_pct"], 2),
                        sub=f"{count(test['tp'] + test['fp'])} of {count(test['n'])}, at probability ≥ "
                            f"{test['threshold']:.3f}", icon_name="target"),
            ui.kpi_card("Precision", share(test["precision"]),
                        sub=f"{count(test['tp'])} of the flagged bookings were no-shows", icon_name="check"),
            ui.kpi_card("Recall", share(test["recall"]),
                        sub=f"{count(test['tp'])} of {count(test['positives'])} no-shows were flagged",
                        icon_name="missed"),
            ui.kpi_card("Accuracy", share(test["accuracy"]),
                        sub=f"Lower than the {fmt.format_pct(accuracy_trap(test), 2)} from predicting that everyone "
                            "attends, which finds no no-shows", icon_name="gauge"),
        ], hero=True, layout="two", fill=True)
    with table:
        with ui.panel("nsp_confusion_panel"):
            ui.html('<div class="mi-kpi-label" style="margin-bottom:0.5rem">Test bookings at the selected threshold</div>')
            st.dataframe(confusion_table(test), hide_index=True, width="stretch")
            ui.caption("Counts of test bookings at the selected threshold. The threshold maximised F1 on validation "
                       "data; it is not an operational optimum, because no costs of missed or wrongly flagged "
                       "no-shows were analysed.")
    ui.chart_panel(tradeoff_figure(thresholds, test), "nsp_tradeoff", note=tradeoff_caption(thresholds))
    with st.expander("All threshold rules on the test bookings (table view)"):
        st.dataframe(threshold_table(thresholds), hide_index=True, width="stretch")

    ui.heading("Performance by group")
    with ui.panel("nsp_group_panel"):
        choice = st.radio("Group by", list(SUBGROUP_VIEWS), horizontal=True, key="nsp_group")
        rows = subgroup_rows(subgroups, SUBGROUP_VIEWS[choice])
        ui.chart_panel(subgroup_figure(rows, test, choice), "nsp_subgroup", in_panel=False,
                       note=subgroup_caption(rows, test))

    ui.heading("What the model relies on")
    ui.chart_panel(importance_figure(frames["importance"]), "nsp_importance",
                   note=importance_sentence(frames["importance"]) + " Error bars show the stored standard deviation "
                        "across repeated shuffles; values near zero, or below it, mean shuffling that input made no "
                        "reliable difference.")
    with st.expander("Permutation importance on validation bookings (table view)"):
        st.dataframe(importance_table(frames["importance"]), hide_index=True, width="stretch")

    ui.heading("What the model cannot do")
    ui.takeaways("Limits of this evaluation", cannot_points(subgroups))

    ui.footer(f"{data.SYNTHETIC_NOTE} Sources: {', '.join(SOURCES)} (Module 4 outputs) and {DESIGN_DOC} for the "
              "design. The model is evaluated, not deployed; no patient-level risk scores are shown.")

if __name__ == "__main__":
    render()
