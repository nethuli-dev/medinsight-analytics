"""Patient Experience page: the survey satisfaction score, who it describes, and the visit times measured
for completed visits.

Sources (Module 7 SQL outputs, read as stored):
    reports/sql/overall_kpis.csv          K01, K02, K13, K14, K26-K28
    reports/sql/branch_performance.csv    survey responses, response rate, satisfaction and visit times per branch
    reports/sql/monthly_trends.csv        survey responses, response rate and satisfaction per month
    reports/sql/data_quality_checks.csv   the source checks that say who can respond (S07, S11, S25, S30, S44)

What the outputs support, and nothing more:
  * satisfaction is the mean 1-5 score of survey respondents; only completed visits can respond, so it
    describes about a third of completed visits, not every patient;
  * breakdowns exist by branch and by month only (no department, doctor or score distribution);
  * no significance tests were run, so differences between groups are described, never called significant.

Missing values stay missing: an average or rate that is blank because its group has no responses (or no
completed visits) is shown as "—" and left off the chart, never as zero. A blank anywhere else, a value
outside its scale, or counts that do not add up to the stored KPIs stops the page.
All appointment data is SYNTHETIC.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import charts, data, formatting as fmt, ui

SOURCES = ("reports/sql/overall_kpis.csv", "reports/sql/branch_performance.csv",
           "reports/sql/monthly_trends.csv", "reports/sql/data_quality_checks.csv")
SOURCE_KEYS = ("overall_kpis", "branch_performance", "monthly_trends", "data_quality_checks")

KPI_IDS = ("K01", "K02", "K13", "K14", "K26", "K27", "K28")
SURVEY_CHECKS = ("S07", "S11", "S25", "S30", "S44")
SCORE_MIN, SCORE_MAX = 1.0, 5.0
RATE_TOLERANCE = 0.005 + 1e-9        # stored rates are rounded to 2 decimals
AVERAGE_TOLERANCE = 0.01 + 1e-9      # rounded row averages vs rounded K28: up to half a hundredth each

SCORE_COLOUR, RATE_COLOUR = charts.CATEGORICAL[6], charts.CATEGORICAL[2]
RESPONDED, NOT_RESPONDED = charts.CATEGORICAL[6], "#6B7489"
WAIT_COLOUR, CONSULT_COLOUR = charts.CATEGORICAL[0], charts.CATEGORICAL[3]
REFERENCE = charts.TEXT_MUTED

VIEWS = {"By branch": "branch", "By month": "month"}
COMPLETE = {   # figure columns that must never be blank
    "branch_performance": ("completed", "survey_responses", "avg_waiting_minutes", "avg_consultation_minutes"),
    "monthly_trends": ("completed", "survey_responses"),
}
# (column, the count that must be above zero for it to exist, lowest, highest)
OPTIONAL = (("avg_satisfaction_respondents", "survey_responses", SCORE_MIN, SCORE_MAX),
            ("survey_response_rate_pct", "completed", 0.0, 100.0))

READING_NOTES = [
    "**The score describes survey respondents only.** Only completed visits could respond, and about a third "
    "did. Patients who did not respond, did not attend or cancelled are not in the score, so it may not "
    "represent every patient.",
    "**Always read the score with its response count and response rate.** Every chart and table shows them.",
    "**Small differences are not tested.** No significance tests were run on these outputs, so a gap of a few "
    "hundredths of a point between branches or months is described, not treated as a real difference.",
    "**No causes are claimed.** The page does not link satisfaction to waiting time or anything else; "
    "the outputs contain no such analysis.",
    "**Not available:** satisfaction by department or doctor, the spread of individual scores, and any "
    "comments. The outputs do not contain them, so they are not shown or estimated.",
]


# ------------------------------------------------------------------------------------ loading and checks
def _optional_numeric(frame: pd.DataFrame, column: str, count: str, low: float, high: float, label: str) -> None:
    """A blank is allowed only where the group has nothing to average; text or out-of-range values are not."""
    if column not in frame.columns:
        raise data.SchemaError(f"{label} is missing expected column {column!r}")
    raw = frame[column]
    values = pd.to_numeric(raw, errors="coerce")
    blank = raw.isna() | (raw.astype(str).str.strip() == "")
    text = frame.index[values.isna() & ~blank]
    if len(text):
        raise data.SchemaError(f"{label} has a non-numeric value in column {column!r} (data row {int(text[0]) + 1})")
    unexplained = frame.index[blank & (frame[count] > 0)]
    if len(unexplained):
        row = int(unexplained[0])
        raise data.SchemaError(f"{label}: {column} is blank in data row {row + 1} although it has "
                               f"{int(frame.loc[row, count])} {count.replace('_', ' ')}; the dashboard never fills gaps")
    outside = frame.index[(values < low) | (values > high)]
    if len(outside):
        raise data.SchemaError(f"{label}: {column} in data row {int(outside[0]) + 1} is outside {low:g}-{high:g}")
    frame[column] = values


def load_all() -> dict[str, pd.DataFrame]:
    frames = {key: data.load(key).copy() for key in SOURCE_KEYS}
    for key, columns in COMPLETE.items():
        data.require_numeric(frames[key], columns, f"{key}.csv")
        for column in columns:
            frames[key][column] = pd.to_numeric(frames[key][column])
    for key in COMPLETE:
        for column, count, low, high in OPTIONAL:
            _optional_numeric(frames[key], column, count, low, high, f"{key}.csv")
    return frames


def kpi_map(kpis: pd.DataFrame) -> dict[str, dict]:
    return {kpi_id: data.get_kpi(kpis, kpi_id) for kpi_id in KPI_IDS}


def check_group(frame: pd.DataFrame, k: dict[str, dict], label: str) -> None:
    for column, kpi_id in (("survey_responses", "K26"), ("completed", "K02")):
        total = float(frame[column].sum())
        if total != k[kpi_id]["value"]:
            raise data.SchemaError(f"{label}: {column} add up to {fmt.format_number(total)}, not the "
                                   f"{fmt.format_number(k[kpi_id]['value'])} in {kpi_id}")
    if (frame["survey_responses"] > frame["completed"]).any():
        raise data.SchemaError(f"{label}: a row has more survey responses than completed visits")
    has = frame["completed"] > 0
    expected = 100 * frame.loc[has, "survey_responses"] / frame.loc[has, "completed"]
    gap = (frame.loc[has, "survey_response_rate_pct"] - expected).abs()
    if (gap > RATE_TOLERANCE).any():
        raise data.SchemaError(f"{label}: survey_response_rate_pct in data row {int(gap.idxmax()) + 1} is not "
                               "responses / completed visits")
    rated = frame["survey_responses"] > 0
    weighted = (frame.loc[rated, "avg_satisfaction_respondents"] * frame.loc[rated, "survey_responses"]).sum()
    if abs(weighted / k["K26"]["value"] - k["K28"]["value"]) > AVERAGE_TOLERANCE:
        raise data.SchemaError(f"{label}: the response-weighted satisfaction averages do not match K28")


def check_all(frames: dict[str, pd.DataFrame], k: dict[str, dict]) -> None:
    if abs(100 * k["K26"]["value"] / k["K02"]["value"] - k["K27"]["value"]) > RATE_TOLERANCE:
        raise data.SchemaError("overall_kpis.csv: K27 is not K26 / K02")
    if not SCORE_MIN <= k["K28"]["value"] <= SCORE_MAX:
        raise data.SchemaError("overall_kpis.csv: K28 is outside the 1-5 scale")
    check_group(frames["branch_performance"], k, "branch_performance.csv")
    check_group(frames["monthly_trends"], k, "monthly_trends.csv")
    checks = frames["data_quality_checks"].set_index("check_id")
    for check_id in SURVEY_CHECKS:
        if check_id not in checks.index:
            raise data.SchemaError(f"data_quality_checks.csv: survey check {check_id} is missing")
        if str(checks.loc[check_id, "passed"]).strip().lower() != "true":
            raise data.SchemaError(f"data_quality_checks.csv: survey check {check_id} did not pass "
                                   f"({checks.loc[check_id, 'check_name']})")


# ------------------------------------------------------------------------------------ shaping and text
def show(kpi: dict) -> str:
    return fmt.format_kpi(kpi["value"], kpi["unit"])


def score(value) -> str:
    return fmt.MISSING if pd.isna(value) else f"{fmt.format_number(value, 2)} / 5"


def pct(value) -> str:
    return fmt.format_pct(value, 2)


def count(value) -> str:
    return fmt.format_number(value)


def minutes(value) -> str:
    return f"{fmt.format_number(value, 2)} min"


def groups(frames: dict[str, pd.DataFrame], view: str) -> pd.DataFrame:
    """One row per group with a common shape: label, completed, responses, rate, average."""
    if view == "branch":
        frame = frames["branch_performance"]
        labels, long = frame["branch_name"], frame["branch_name"]
    else:
        frame = frames["monthly_trends"]
        labels = frame["month_name"].str[:3]
        long = frame["month_name"] + " " + frame["month_start"].astype(str).str[:4]
    return pd.DataFrame({"group": list(labels), "name": list(long), "completed": list(frame["completed"]),
                         "responses": list(frame["survey_responses"]),
                         "rate": list(frame["survey_response_rate_pct"]),
                         "average": list(frame["avg_satisfaction_respondents"])})


def sample_label(row) -> str:
    """Axis label with the sample size on its own line, so twelve month labels do not run together."""
    return f"{row['group']}<br>n = {count(row['responses'])}"


def extremes(rows: pd.DataFrame, column: str, name: str = "name") -> tuple[tuple[float, list[str]], tuple[float, list[str]]]:
    """Lowest and highest value with every group that shares it; blanks are skipped, never treated as zero."""
    present = rows.dropna(subset=[column])
    low, high = present[column].min(), present[column].max()
    return ((low, list(present.loc[present[column] == low, name])),
            (high, list(present.loc[present[column] == high, name])))


def upper_first(text: str) -> str:
    return text[:1].upper() + text[1:]


def names(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def spread(rows: pd.DataFrame) -> float:
    (low, _), (high, _) = extremes(rows, "average")
    return float(high - low)


def spread_sentence(rows: pd.DataFrame, noun: str) -> str:
    (low, low_names), (high, high_names) = extremes(rows, "average")
    if low == high:
        return f"every {noun} averaged {score(low)}"
    return (f"by {noun}, averages ranged from {score(low)} ({names(low_names)}) to {score(high)} "
            f"({names(high_names)}), a gap of {fmt.format_number(high - low, 2)} points")


def takeaway_points(k: dict[str, dict], frames: dict[str, pd.DataFrame]) -> list[str]:
    branches, months = groups(frames, "branch"), groups(frames, "month")
    (rate_low, rate_low_names), (rate_high, rate_high_names) = extremes(branches, "rate")
    return [
        f"**Survey respondents gave an average score of {show(k['K28'])}.** That comes from "
        f"{show(k['K26'])} responses, {show(k['K27'])} of the {show(k['K02'])} completed visits.",
        f"**Branch and month averages were at most {fmt.format_number(max(spread(branches), spread(months)), 2)} "
        f"points apart on the 1-5 scale.** {upper_first(spread_sentence(branches, 'branch'))}; "
        f"{spread_sentence(months, 'month')}. No significance test was run on these gaps.",
        f"**Branch response rates ranged from {pct(rate_low)} ({names(rate_low_names)}) to "
        f"{pct(rate_high)} ({names(rate_high_names)})**, so each branch's score rests on about a third of its "
        "completed visits.",
        f"**Completed visits waited {show(k['K13'])} on average and consultations lasted {show(k['K14'])}.** "
        "These are measured for every completed visit, not only respondents.",
    ]


def view_caption(rows: pd.DataFrame, view: str) -> str:
    noun = "branch" if view == "branch" else "month"
    small = rows.loc[rows["responses"].idxmin()]
    missing = rows[rows["average"].isna()]
    gap = (f" {names(list(missing['name']))} had no survey responses, so no average is shown for "
           f"{'it' if len(missing) == 1 else 'them'}." if len(missing) else "")
    return (f"One row per {noun}; n is the number of survey responses behind each average. The smallest group is "
            f"{small['name']} with {count(small['responses'])} responses. The axis covers the full 1-5 scale and the "
            f"dashed line is the network average (K28), which is stored, not an average of these rows.{gap}")


# ------------------------------------------------------------------------------------ figures
def _reference(figure: go.Figure, value: float, label: str) -> None:
    line = dict(color=REFERENCE, width=2, dash="dash")
    figure.add_hline(y=value, line=line, layer="below")
    figure.add_scatter(x=[None], y=[None], mode="lines", name=label, hoverinfo="skip", line=line)
    charts.style_figure(figure, height=figure.layout.height)   # re-apply: the legend now needs room


def coverage_figure(k: dict[str, dict]) -> go.Figure:
    """Completed visits split into those with a survey response and those without (derived: K02 - K26)."""
    responded, completed = k["K26"]["value"], k["K02"]["value"]
    figure = go.Figure()
    for name, value, colour in (("Responded to the survey", responded, RESPONDED),
                                ("No survey response (derived)", completed - responded, NOT_RESPONDED)):
        figure.add_bar(y=["Completed visits"], x=[value], orientation="h", name=name, marker_color=colour,
                       customdata=[[name, count(value), pct(100 * value / completed), count(completed)]],
                       hovertemplate="%{customdata[0]}: %{customdata[1]}<br>%{customdata[2]} of %{customdata[3]} "
                                     "completed visits<extra></extra>")
    charts.style_figure(figure, title="Who the satisfaction score describes", height=230)
    figure.update_layout(barmode="stack", legend=dict(traceorder="normal"))
    figure.update_yaxes(title_text=None, showgrid=False)
    figure.update_xaxes(title_text="Completed visits", rangemode="tozero")
    return figure


def _hover(rows: pd.DataFrame) -> list[list[str]]:
    return [[r["name"], score(r["average"]), count(r["responses"]), count(r["completed"]), pct(r["rate"])]
            for _, r in rows.iterrows()]


HOVER = ("%{customdata[0]}<br>Average satisfaction: %{customdata[1]}<br>Survey responses: %{customdata[2]} of "
         "%{customdata[3]} completed visits<br>Response rate: %{customdata[4]}<extra></extra>")


def satisfaction_figure(rows: pd.DataFrame, view: str, k: dict[str, dict]) -> go.Figure:
    present = rows.dropna(subset=["average"])
    labels = [sample_label(r) for _, r in rows.iterrows()]
    shown = [sample_label(r) for _, r in present.iterrows()]
    mode = "markers" if view == "branch" else "lines+markers"
    figure = go.Figure(go.Scatter(x=shown, y=present["average"], mode=mode, name="Average satisfaction",
                                  marker=dict(color=SCORE_COLOUR, size=11), line=dict(color=SCORE_COLOUR),
                                  customdata=_hover(present), hovertemplate=HOVER))
    noun = "branch" if view == "branch" else "month"
    charts.style_figure(figure, title=f"Average satisfaction of survey respondents, by {noun} (1-5)", height=360)
    figure.update_xaxes(type="category", categoryorder="array", categoryarray=labels, title_text=None,
                        tickangle=0 if view == "branch" else None, automargin=True)   # months rotate when narrow
    figure.update_yaxes(title_text="Average score (1-5)", range=[SCORE_MIN, SCORE_MAX], dtick=1)
    _reference(figure, k["K28"]["value"], f"Network {show(k['K28'])} (K28)")
    return figure


def response_rate_figure(rows: pd.DataFrame, view: str, k: dict[str, dict]) -> go.Figure:
    present = rows.dropna(subset=["rate"])
    labels = [sample_label(r) for _, r in rows.iterrows()]
    figure = go.Figure(go.Bar(x=[sample_label(r) for _, r in present.iterrows()], y=present["rate"],
                              name="Response rate", marker_color=RATE_COLOUR, customdata=_hover(present),
                              hovertemplate=HOVER))
    noun = "branch" if view == "branch" else "month"
    charts.style_figure(figure, title=f"Survey response rate, by {noun}", height=340)
    figure.update_xaxes(type="category", categoryorder="array", categoryarray=labels, title_text=None,
                        tickangle=0 if view == "branch" else None, automargin=True)   # months rotate when narrow
    figure.update_yaxes(title_text="Responses ÷ completed visits", ticksuffix="%", range=[0, 100])
    _reference(figure, k["K27"]["value"], f"Network {show(k['K27'])} (K27)")
    return figure


def visit_times_figure(branches: pd.DataFrame) -> go.Figure:
    figure = go.Figure()
    for name, column, colour in (("Average waiting time", "avg_waiting_minutes", WAIT_COLOUR),
                                 ("Average consultation", "avg_consultation_minutes", CONSULT_COLOUR)):
        figure.add_bar(x=list(branches["branch_name"]), y=branches[column], name=name, marker_color=colour,
                       customdata=[[b, minutes(v), count(c)] for b, v, c in
                                   zip(branches["branch_name"], branches[column], branches["completed"])],
                       hovertemplate="%{customdata[0]}<br>" + name + ": %{customdata[1]}<br>Over %{customdata[2]} "
                                     "completed visits<extra></extra>")
    charts.style_figure(figure, title="Average waiting and consultation time per completed visit, by branch "
                                      "(minutes)", height=360)
    figure.update_layout(barmode="group")
    figure.update_xaxes(type="category", title_text=None)
    figure.update_yaxes(title_text="Minutes", rangemode="tozero")
    return figure


# ------------------------------------------------------------------------------------ tables
def group_table(rows: pd.DataFrame, view: str) -> pd.DataFrame:
    return pd.DataFrame({"Branch" if view == "branch" else "Month": rows["name"],
                         "Completed visits": rows["completed"], "Survey responses": rows["responses"],
                         "Response rate %": rows["rate"], "Average satisfaction (1-5)": rows["average"]})


def visit_times_table(branches: pd.DataFrame) -> pd.DataFrame:
    return branches[["branch_name", "completed", "avg_waiting_minutes", "avg_consultation_minutes"]].rename(columns={
        "branch_name": "Branch", "completed": "Completed visits", "avg_waiting_minutes": "Average waiting (min)",
        "avg_consultation_minutes": "Average consultation (min)"})


def check_rows(checks: pd.DataFrame) -> list[tuple[str, str, str]]:
    rows = checks.set_index("check_id")
    return [(check_id, "Passed", rows.loc[check_id, "check_name"]) for check_id in SURVEY_CHECKS]


# ------------------------------------------------------------------------------------ page
CARD_ICONS = {"K28": "smile", "K26": "chat", "K27": "target", "K02": "check", "K13": "clock", "K14": "users"}


def _card(k: dict[str, dict], kpi_id: str, sub: str = "") -> str:
    kpi = k[kpi_id]
    return ui.kpi_card(kpi["name"], show(kpi), sub=sub or kpi["definition"], tooltip=f"{kpi_id}: {kpi['definition']}",
                       icon_name=CARD_ICONS.get(kpi_id, ""))


def render() -> None:
    ui.page_header("Section 5 · Patient Experience", "What survey respondents said, and who they are",
                   "The average satisfaction score from the patient survey, always shown with how many completed "
                   "visits responded, by branch and by month, and the waiting and consultation times of completed "
                   "visits.", meta="Survey respondents within completed visits")
    ui.synthetic_notice()
    try:
        frames = load_all()
        k = kpi_map(frames["overall_kpis"])
        check_all(frames, k)
    except (data.DataSourceError, KeyError) as error:
        ui.source_error(error)
        return
    branches = frames["branch_performance"]

    ui.kpi_cards([
        _card(k, "K28", sub=f"Survey respondents only: {show(k['K26'])} responses, {show(k['K27'])} of completed "
                            f"visits. {k['K28']['definition']}"),
        _card(k, "K26"), _card(k, "K27"),
        _card(k, "K02", sub=f"{k['K02']['definition']}. The only visits that could respond; "
                            f"{show(k['K01'])} bookings in total"),
    ], hero=True)

    ui.heading("Who the score describes")
    chart, checks = st.columns([3, 2], gap="medium")
    with chart:
        ui.chart_panel(coverage_figure(k), "px_coverage",
                       note=f"Of {show(k['K01'])} bookings, {show(k['K02'])} were completed visits and "
                            f"{show(k['K26'])} of those have a survey response ({show(k['K27'])}). The rest of the "
                            "completed visits have no response, and no-shows and cancellations could not respond. "
                            "'No survey response' is derived as completed visits minus responses. Non-respondents' "
                            "views are unknown and are not estimated.")
    with checks:
        ui.kpi_cards([ui.kpi_list_card("Survey data checks behind these figures (Module 7)", check_rows(
            frames["data_quality_checks"]))], stretch=True)
    ui.spacer()
    left, right = st.columns([3, 2], gap="medium")
    with left:
        ui.takeaways("What the survey figures show", takeaway_points(k, frames), icon_name="spark")
    with right:
        ui.takeaways("How to read these figures", READING_NOTES)

    ui.heading("Satisfaction and response rate, one view at a time")
    with ui.panel("px_view_panel"):
        choice = st.radio("View", list(VIEWS), horizontal=True, key="px_view")
    ui.spacer(0.75)
    view = VIEWS[choice]
    rows = groups(frames, view)
    satisfaction, response = satisfaction_figure(rows, view, k), response_rate_figure(rows, view, k)
    charts.match_heights(satisfaction, response)
    left, right = st.columns(2, gap="medium")
    with left:
        ui.chart_panel(satisfaction, "px_satisfaction", note=view_caption(rows, view))
    with right:
        ui.chart_panel(response, "px_response_rate",
                       note="The response rate is survey responses divided by completed visits in the same group, as "
                            "stored. The network rate (K27) is stored too, not an average of these rates.")
    with st.expander(f"{choice} (table view)"):
        st.dataframe(group_table(rows, view), hide_index=True, width="stretch")

    ui.heading("Visit times (completed visits)")
    cards, chart = st.columns([2, 3], gap="medium")
    with cards:
        ui.kpi_cards([_card(k, "K13"), _card(k, "K14")], stretch=True)
        ui.caption("Network averages over all completed visits (K13, K14); the chart gives them by branch.")
    with chart:
        ui.chart_panel(visit_times_figure(branches), "px_visit_times",
                       note="Branch level. Waiting and consultation times are measured for every completed visit, not "
                            "only survey respondents. They are shown for context: this page does not relate them to "
                            "satisfaction, and the outputs contain no analysis that does. Monthly times are not in "
                            "the outputs.")
    with st.expander("Visit times by branch (table view)"):
        st.dataframe(visit_times_table(branches), hide_index=True, width="stretch")

    ui.footer(f"{data.SYNTHETIC_NOTE} Sources: {', '.join(SOURCES)} (Module 7 SQL outputs). Satisfaction is the "
              "mean 1-5 score of survey respondents only; it may not represent every patient. No significance "
              "tests were run.")

if __name__ == "__main__":
    render()
