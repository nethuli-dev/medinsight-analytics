"""Revenue & Collections page: what the simulated network billed for completed visits in 2025, how much
was collected, what was still pending, and the separate ESTIMATE of potential billing linked to no-shows.

Sources (Module 7 SQL outputs, read as stored):
    reports/sql/overall_kpis.csv                     K02, K03, K20-K25
    reports/sql/revenue_breakdown.csv                5 dimensions, each a complete split of the same billing
    reports/sql/estimated_noshow_billing_by_dept.csv the no-show estimate per department
    reports/sql/monthly_trends.csv                   network billing per month, by visit date

Every amount and rate shown is a stored value; none is summed or averaged across rows or dimensions.
Before anything is shown, the page checks that each breakdown and the months add up to the stored
network totals (to the cent, allowing half a cent of rounding per row) and that pending = billed -
collected in every row. The department estimates must add up to K25 within the same rounding.

Billed, collected and pending are kept apart. The pending balance is billed but not yet collected: it is
not overdue receivables (no due dates or payment dates exist) and nothing says it will all be collected.
The no-show figure is an ESTIMATE of potential billing, not confirmed lost revenue.
All appointment data is SYNTHETIC.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import charts, data, formatting as fmt, ui

SOURCES = ("reports/sql/overall_kpis.csv", "reports/sql/revenue_breakdown.csv",
           "reports/sql/estimated_noshow_billing_by_dept.csv", "reports/sql/monthly_trends.csv")
SOURCE_KEYS = ("overall_kpis", "revenue_breakdown", "estimated_noshow_billing_by_dept", "monthly_trends")

HERO_KPIS = ("K20", "K21", "K22", "K23", "K24")
KPI_IDS = ("K02", "K03", "K20", "K21", "K22", "K23", "K24", "K25")
COLLECTED, PENDING = charts.CATEGORICAL[0], charts.CATEGORICAL[1]
RATE_COLOUR = charts.CATEGORICAL[2]
ESTIMATE_COLOUR = charts.CATEGORICAL[6]
REFERENCE = charts.TEXT_MUTED
STATUS_DIMENSION = "Payment status"
INSURANCE_DIMENSION = "Patient insurance type (patient record)"
CENT_TOLERANCE = 0.005   # each stored amount is rounded to the cent, so a sum may drift half a cent per row

NUMERIC = {
    "revenue_breakdown": ("completed_visits", "billed_lkr", "collected_lkr", "pending_billed_lkr",
                          "collection_rate_pct", "share_of_billed_pct", "avg_bill_per_visit_lkr"),
    "estimated_noshow_billing_by_dept": ("no_shows", "completed_visits", "avg_bill_per_completed_visit_lkr",
                                         "estimated_potential_billing_lkr", "share_of_estimate_pct"),
    "monthly_trends": ("billed_lkr", "collected_lkr", "pending_billed_lkr", "collection_rate_pct"),
}
DIMENSION_NOTES = {
    "Branch": "Each row is one branch.",
    "Department": "Each row is one department across all branches.",
    "Payment method": "Each row is how the visit was paid or is to be paid.",
    INSURANCE_DIMENSION: "Each row is the insurance type on the patient's record, not the status at each visit. "
                         "It is not the same as the 'Insurance claim' payment method: insured patients also pay "
                         "by card, cash or bank transfer.",
    STATUS_DIMENSION: "Paid visits are fully collected and pending visits not at all, so their collection rates "
                      "are 100% and 0% by definition, not a finding.",
}
READING_NOTES = [
    "**Billed, collected and pending are different amounts.** Billed is the amount charged for completed "
    "visits; collected is the part received; pending is the part not yet received. Collected plus pending "
    "equals billed.",
    "**Pending is not overdue.** The data has no due dates or payment dates, so it cannot say how old a pending "
    "balance is, whether it is late, or how much of it will be collected.",
    "**The no-show figure is an estimate, not lost revenue.** It values each no-show at its department's average "
    "bill. It does not know whether the slot was filled by another patient, the visit was rebooked or the bill "
    "would have been paid. Cancellations are not included.",
    "**Breakdowns overlap.** Branch, department, payment method, insurance type and payment status each split "
    "the same billing a different way. They are shown one at a time and never added together, and collection "
    "rates are stored values, never averages of other rates.",
    "**No recommendations are made.** The figures describe a simulation and are not a basis for pricing, "
    "collection or staffing decisions.",
]


# ------------------------------------------------------------------------------------ loading and checks
def load_all() -> dict[str, pd.DataFrame]:
    frames = {key: data.load(key) for key in SOURCE_KEYS}
    for key, columns in NUMERIC.items():
        data.require_numeric(frames[key], columns, f"{key}.csv")
    return frames


def kpi_map(kpis: pd.DataFrame) -> dict[str, dict]:
    return {kpi_id: data.get_kpi(kpis, kpi_id) for kpi_id in KPI_IDS}


def _close(total: float, expected: float, rows: int) -> bool:
    return abs(total - expected) <= CENT_TOLERANCE * rows + 1e-6


def check_amounts(frame: pd.DataFrame, k: dict[str, dict], label: str) -> None:
    """Billed, collected and pending must add up to K20-K22, and pending = billed - collected per row."""
    for column, kpi_id in (("billed_lkr", "K20"), ("collected_lkr", "K21"), ("pending_billed_lkr", "K22")):
        total = float(frame[column].sum())
        if not _close(total, k[kpi_id]["value"], len(frame)):
            raise data.SchemaError(f"{label}: {column} add up to {fmt.format_lkr(total, 2)}, not the "
                                   f"{fmt.format_lkr(k[kpi_id]['value'], 2)} in {kpi_id}")
    gap = (frame["billed_lkr"] - frame["collected_lkr"] - frame["pending_billed_lkr"]).abs()
    if (gap > 0.01 + 1e-6).any():
        raise data.SchemaError(f"{label}: pending is not billed minus collected in data row "
                               f"{int(gap.idxmax()) + 1}")


def check_all(frames: dict[str, pd.DataFrame], k: dict[str, dict]) -> None:
    for dimension, rows in frames["revenue_breakdown"].groupby("dimension", sort=False):
        check_amounts(rows, k, f"revenue_breakdown.csv ({dimension})")
        if float(rows["completed_visits"].sum()) != k["K02"]["value"]:
            raise data.SchemaError(f"revenue_breakdown.csv ({dimension}): completed visits do not add up to K02")
    check_amounts(frames["monthly_trends"], k, "monthly_trends.csv")
    estimate = frames["estimated_noshow_billing_by_dept"]
    if float(estimate["no_shows"].sum()) != k["K03"]["value"]:
        raise data.SchemaError("estimated_noshow_billing_by_dept.csv: no-shows do not add up to K03")
    total = float(estimate["estimated_potential_billing_lkr"].sum())
    if not _close(total, k["K25"]["value"], len(estimate)):
        raise data.SchemaError(f"estimated_noshow_billing_by_dept.csv: estimates add up to {fmt.format_lkr(total, 2)}, "
                               f"not the {fmt.format_lkr(k['K25']['value'], 2)} in K25")


# ------------------------------------------------------------------------------------ formatting
def lkr(value) -> str:
    return fmt.format_lkr(value, 2)


def lkr_short(value) -> str:
    """Millions and above are shortened (LKR 406.0 M); smaller amounts keep their full value."""
    return fmt.format_lkr(value, compact=True) if abs(float(value)) >= 1e6 else lkr(value)


def pct(value) -> str:
    return fmt.format_pct(value, 2)


def show(kpi: dict) -> str:
    return fmt.format_kpi(kpi["value"], kpi["unit"])


def dimension_names(breakdown: pd.DataFrame) -> list[str]:
    return list(dict.fromkeys(breakdown["dimension"]))


def extremes(frame: pd.DataFrame, column: str) -> tuple[pd.Series, pd.Series]:
    return frame.loc[frame[column].idxmin()], frame.loc[frame[column].idxmax()]


# ------------------------------------------------------------------------------------ text
def takeaway_points(k: dict[str, dict], frames: dict[str, pd.DataFrame]) -> list[str]:
    breakdown, monthly = frames["revenue_breakdown"], frames["monthly_trends"]
    departments = breakdown[breakdown["dimension"] == "Department"]
    top_share = departments.loc[departments["share_of_billed_pct"].idxmax()]
    top_bill = departments.loc[departments["avg_bill_per_visit_lkr"].idxmax()]
    comparable = breakdown[breakdown["dimension"] != STATUS_DIMENSION]
    low_r, high_r = extremes(comparable, "collection_rate_pct")
    low_m, high_m = extremes(monthly, "collection_rate_pct")
    return [
        f"**{lkr_short(k['K20']['value'])} was billed for completed visits and {show(k['K23'])} of it was "
        f"collected** ({lkr(k['K21']['value'])}). The remaining {lkr(k['K22']['value'])} is pending: billed but "
        "not yet collected, not an overdue amount.",
        f"**Across branches, departments, payment methods and insurance types, collection rates ranged from {pct(low_r['collection_rate_pct'])} ({low_r['category']}) to "
        f"{pct(high_r['collection_rate_pct'])} ({high_r['category']})**, and by month from "
        f"{pct(low_m['collection_rate_pct'])} ({low_m['month_name']}) to {pct(high_m['collection_rate_pct'])} "
        f"({high_m['month_name']}).",
        f"**{top_share['category']} had the largest share of billing ({pct(top_share['share_of_billed_pct'])})**; "
        f"{top_bill['category']} had the highest average bill per visit ({lkr(top_bill['avg_bill_per_visit_lkr'])}), "
        f"against {lkr(k['K24']['value'])} for the network.",
        f"**No-shows are linked to an estimated {lkr(k['K25']['value'])} of potential billing.** This is an "
        "estimate under stated assumptions, not confirmed lost revenue.",
    ]


def dimension_caption(rows: pd.DataFrame, dimension: str, k: dict[str, dict]) -> str:
    return (f"{DIMENSION_NOTES.get(dimension, '')} The {len(rows)} rows add up to the network billed total of "
            f"{lkr(k['K20']['value'])} (K20). Other breakdowns split the same billing differently, so they are "
            "never added to this one.").strip()


def monthly_caption(monthly: pd.DataFrame) -> str:
    low, high = extremes(monthly, "billed_lkr")
    return (f"Network level, by visit date: no payment dates exist, so an amount collected later still counts in "
            f"the month of the visit. Monthly billing ranged from {lkr(low['billed_lkr'])} ({low['month_name']}) "
            f"to {lkr(high['billed_lkr'])} ({high['month_name']}). Branch-by-month amounts are not in the outputs.")


ESTIMATE_EXPLANATION = (
    "What this estimate means: each department's no-shows are valued at that department's average bill per "
    "completed visit. It is potential billing under that assumption, not money that was lost: the data cannot "
    "say whether a missed slot was filled by another patient, the visit was rebooked or the bill would have been "
    "paid. Cancellations are not included. It is not part of the billed, collected or pending amounts above.")


def estimate_caption(k: dict[str, dict], estimate: pd.DataFrame) -> str:
    return (f"Department level. The averages are unrounded in the calculation, so multiplying the rounded values "
            f"in the table can differ by a few rupees. The department rows are rounded separately and add up to "
            f"{lkr(estimate['estimated_potential_billing_lkr'].sum())}, against {lkr(k['K25']['value'])} in K25. "
            f"Source note: {'; '.join(dict.fromkeys(estimate['note']))}.")


# ------------------------------------------------------------------------------------ figures
def _amount_axis(figure: go.Figure, axis: str = "x") -> None:
    update = figure.update_xaxes if axis == "x" else figure.update_yaxes
    update(title_text="LKR", tickformat="~s", rangemode="tozero")


def composition_figure(k: dict[str, dict]) -> go.Figure:
    """Billed = collected + pending, as one bar."""
    figure = go.Figure()
    for name, kpi_id, colour in (("Collected", "K21", COLLECTED), ("Pending", "K22", PENDING)):
        figure.add_bar(y=["Billed"], x=[k[kpi_id]["value"]], orientation="h", name=name, marker_color=colour,
                       customdata=[[name, lkr(k[kpi_id]["value"]), lkr(k["K20"]["value"])]],
                       hovertemplate="%{customdata[0]}: %{customdata[1]}<br>of %{customdata[2]} billed<extra></extra>")
    charts.style_figure(figure, title="Billed amount, split into collected and pending", height=230)
    figure.update_layout(barmode="stack", legend=dict(traceorder="normal"))
    figure.update_yaxes(title_text=None, showgrid=False)
    _amount_axis(figure)
    return figure


def monthly_amounts_figure(monthly: pd.DataFrame) -> go.Figure:
    months = [name[:3] for name in monthly["month_name"]]
    labels = [f"{name} {start[:4]}" for name, start in zip(monthly["month_name"], monthly["month_start"])]
    figure = go.Figure()
    for name, column, colour in (("Collected", "collected_lkr", COLLECTED), ("Pending", "pending_billed_lkr", PENDING)):
        figure.add_bar(x=months, y=monthly[column], name=name, marker_color=colour,
                       customdata=[[m, lkr(v), lkr(b)] for m, v, b in zip(labels, monthly[column], monthly["billed_lkr"])],
                       hovertemplate="%{customdata[0]}<br>" + name + ": %{customdata[1]}<br>Billed: %{customdata[2]}"
                                     "<extra></extra>")
    charts.style_figure(figure, title="Billed per month, split into collected and pending (LKR)", height=360)
    figure.update_layout(barmode="stack", legend=dict(traceorder="normal"))
    figure.update_xaxes(type="category", title_text=None)   # Plotly tilts the months only when they would collide
    _amount_axis(figure, "y")
    return figure


def _reference(figure: go.Figure, value: float, label: str, vertical: bool) -> None:
    """A dashed line at the stored network rate, named in the legend. On bar charts it is drawn above the
    bars, which would otherwise hide it; on line charts it sits beneath the data."""
    line = dict(color=REFERENCE, width=2, dash="dash")
    if vertical:
        figure.add_vline(x=value, line=line, layer="above")
    else:
        figure.add_hline(y=value, line=line, layer="below")
    figure.add_scatter(x=[None], y=[None], mode="lines", name=label, hoverinfo="skip", line=line)
    charts.style_figure(figure, height=figure.layout.height)   # re-apply: the legend now needs room


def monthly_rate_figure(monthly: pd.DataFrame, k: dict[str, dict]) -> go.Figure:
    months = [name[:3] for name in monthly["month_name"]]
    labels = [f"{name} {start[:4]}" for name, start in zip(monthly["month_name"], monthly["month_start"])]
    figure = go.Figure(go.Scatter(
        x=months, y=monthly["collection_rate_pct"], mode="lines+markers", name="Collection rate",
        line=dict(color=RATE_COLOUR), marker=dict(color=RATE_COLOUR),
        customdata=[[m, pct(r), lkr(c), lkr(b)] for m, r, c, b in
                    zip(labels, monthly["collection_rate_pct"], monthly["collected_lkr"], monthly["billed_lkr"])],
        hovertemplate="%{customdata[0]}<br>Collection rate: %{customdata[1]}<br>Collected %{customdata[2]} of "
                      "%{customdata[3]}<extra></extra>"))
    charts.style_figure(figure, title="Collection rate by month", height=320)
    figure.update_xaxes(type="category", title_text=None)   # Plotly tilts the months only when they would collide
    figure.update_yaxes(title_text="Collected ÷ billed", ticksuffix="%", range=[0, 100])
    _reference(figure, k["K23"]["value"], f"Year {show(k['K23'])} (K23)", vertical=False)
    return figure


def _category_hover(rows: pd.DataFrame) -> list[list[str]]:
    return [[c, lkr(b), lkr(col), lkr(p), pct(r), pct(s), fmt.format_number(v), lkr(a)] for c, b, col, p, r, s, v, a in
            zip(rows["category"], rows["billed_lkr"], rows["collected_lkr"], rows["pending_billed_lkr"],
                rows["collection_rate_pct"], rows["share_of_billed_pct"], rows["completed_visits"],
                rows["avg_bill_per_visit_lkr"])]


CATEGORY_HOVER = ("%{customdata[0]}<br>Billed: %{customdata[1]} (%{customdata[5]} of all billing)"
                  "<br>Collected: %{customdata[2]}<br>Pending: %{customdata[3]}<br>Collection rate: %{customdata[4]}"
                  "<br>Completed visits: %{customdata[6]}<br>Average bill per visit: %{customdata[7]}<extra></extra>")


def breakdown_figure(breakdown: pd.DataFrame, dimension: str) -> go.Figure:
    rows = breakdown[breakdown["dimension"] == dimension]
    hover = _category_hover(rows)
    figure = go.Figure()
    for name, column, colour in (("Collected", "collected_lkr", COLLECTED), ("Pending", "pending_billed_lkr", PENDING)):
        figure.add_bar(y=list(rows["category"]), x=rows[column], orientation="h", name=name, marker_color=colour,
                       customdata=hover, hovertemplate=CATEGORY_HOVER)
    charts.style_figure(figure, title=f"Billed by {dimension}, split into collected and pending (LKR)",
                        height=max(260, 140 + 46 * len(rows)))
    figure.update_layout(barmode="stack", legend=dict(traceorder="normal"))
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    _amount_axis(figure)
    return figure


def breakdown_rate_figure(breakdown: pd.DataFrame, dimension: str, k: dict[str, dict]) -> go.Figure:
    rows = breakdown[breakdown["dimension"] == dimension]
    figure = go.Figure(go.Bar(y=list(rows["category"]), x=rows["collection_rate_pct"], orientation="h",
                              name="Collection rate", marker_color=RATE_COLOUR, customdata=_category_hover(rows),
                              hovertemplate=CATEGORY_HOVER))
    charts.style_figure(figure, title=f"Collection rate by {dimension}", height=max(240, 130 + 44 * len(rows)))
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    figure.update_xaxes(title_text="Collected ÷ billed", ticksuffix="%", range=[0, 100])
    _reference(figure, k["K23"]["value"], f"Network {show(k['K23'])} (K23)", vertical=True)
    return figure


def estimate_order(estimate: pd.DataFrame) -> pd.DataFrame:
    return estimate.sort_values("estimated_potential_billing_lkr", ascending=False, kind="stable")


def estimate_figure(estimate: pd.DataFrame) -> go.Figure:
    rows = estimate_order(estimate)
    figure = go.Figure(go.Bar(
        y=list(rows["department_name"]), x=rows["estimated_potential_billing_lkr"], orientation="h",
        name="Estimated potential billing", marker=dict(color=ESTIMATE_COLOUR, pattern=dict(shape="/", solidity=0.3)),
        customdata=[[d, lkr(e), fmt.format_number(n), lkr(a), pct(s)] for d, e, n, a, s in
                    zip(rows["department_name"], rows["estimated_potential_billing_lkr"], rows["no_shows"],
                        rows["avg_bill_per_completed_visit_lkr"], rows["share_of_estimate_pct"])],
        hovertemplate="%{customdata[0]}<br>ESTIMATE: %{customdata[1]} (%{customdata[4]} of the estimate)"
                      "<br>%{customdata[2]} no-shows × average bill %{customdata[3]}<extra></extra>"))
    charts.style_figure(figure, title="Estimated potential billing linked to no-shows, by department "
                                      "(estimate, not lost revenue)", height=400)
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    _amount_axis(figure)
    return figure


# ------------------------------------------------------------------------------------ tables
def breakdown_table(breakdown: pd.DataFrame, dimension: str) -> pd.DataFrame:
    rows = breakdown[breakdown["dimension"] == dimension]
    return rows[["category", "completed_visits", "billed_lkr", "collected_lkr", "pending_billed_lkr",
                 "collection_rate_pct", "share_of_billed_pct", "avg_bill_per_visit_lkr"]].rename(columns={
        "category": dimension, "completed_visits": "Completed visits", "billed_lkr": "Billed (LKR)",
        "collected_lkr": "Collected (LKR)", "pending_billed_lkr": "Pending (LKR)",
        "collection_rate_pct": "Collection rate %", "share_of_billed_pct": "Share of billed %",
        "avg_bill_per_visit_lkr": "Average bill per visit (LKR)"})


def monthly_table(monthly: pd.DataFrame) -> pd.DataFrame:
    return monthly[["month_name", "billed_lkr", "collected_lkr", "pending_billed_lkr", "collection_rate_pct",
                    "billed_year_to_date_lkr"]].rename(columns={
        "month_name": "Month", "billed_lkr": "Billed (LKR)", "collected_lkr": "Collected (LKR)",
        "pending_billed_lkr": "Pending (LKR)", "collection_rate_pct": "Collection rate %",
        "billed_year_to_date_lkr": "Billed year to date (LKR)"})


def estimate_table(estimate: pd.DataFrame) -> pd.DataFrame:
    return estimate_order(estimate)[["department_name", "no_shows", "avg_bill_per_completed_visit_lkr",
                                     "estimated_potential_billing_lkr", "share_of_estimate_pct", "note"]].rename(columns={
        "department_name": "Department", "no_shows": "No-shows",
        "avg_bill_per_completed_visit_lkr": "Average bill per completed visit (LKR)",
        "estimated_potential_billing_lkr": "ESTIMATED potential billing (LKR)",
        "share_of_estimate_pct": "Share of estimate %", "note": "Note"})


# ------------------------------------------------------------------------------------ page
# Collected and pending cards carry the colours of their chart segments, so the split reads the same everywhere.
HERO_STYLE = {"K20": ("money", ""), "K21": ("check", COLLECTED), "K22": ("pending", PENDING), "K23": ("target", ""),
              "K24": ("scale", "")}


def _card(k: dict[str, dict], kpi_id: str) -> str:
    kpi = k[kpi_id]
    icon_name, accent = HERO_STYLE.get(kpi_id, ("", ""))
    if kpi["unit"] == "LKR" and abs(kpi["value"]) >= 1e6:
        return ui.kpi_card(kpi["name"], lkr_short(kpi["value"]), sub=f"{lkr(kpi['value'])}. {kpi['definition']}",
                           tooltip=f"{kpi_id}: {kpi['definition']}", accent=accent, icon_name=icon_name)
    return ui.kpi_card(kpi["name"], show(kpi), sub=kpi["definition"], tooltip=f"{kpi_id}: {kpi['definition']}",
                       accent=accent, icon_name=icon_name)


def render() -> None:
    ui.page_header("Section 4 · Revenue & Collections", "Billing, collections and pending balances",
                   "What the simulated network billed for completed visits in 2025, how much was collected and what "
                   "was still pending, by month and by group, with a separate estimate linked to no-shows.",
                   meta="January–December 2025 · amounts in LKR")
    ui.synthetic_notice()
    try:
        frames = load_all()
        k = kpi_map(frames["overall_kpis"])
        check_all(frames, k)
    except (data.DataSourceError, KeyError) as error:
        ui.source_error(error)
        return
    breakdown, estimate, monthly = (frames["revenue_breakdown"], frames["estimated_noshow_billing_by_dept"],
                                    frames["monthly_trends"])

    ui.kpi_cards([_card(k, i) for i in HERO_KPIS], hero=True)
    ui.heading("Billed, collected and pending")
    ui.chart_panel(composition_figure(k), "rev_composition",
                   note=f"Collected ({lkr(k['K21']['value'])}) plus pending ({lkr(k['K22']['value'])}) equals billed "
                        f"({lkr(k['K20']['value'])}). Network level, all of 2025. Amounts are billed for completed "
                        "visits only.")
    ui.spacer()
    left, right = st.columns([3, 2], gap="medium")
    with left:
        ui.takeaways("What the 2025 revenue figures show", takeaway_points(k, frames), icon_name="spark")
    with right:
        ui.takeaways("How to read these figures", READING_NOTES)

    ui.heading("By month")
    amounts, rate = monthly_amounts_figure(monthly), monthly_rate_figure(monthly, k)
    charts.match_heights(amounts, rate)
    left, right = st.columns([3, 2], gap="medium")
    with left:
        ui.chart_panel(amounts, "rev_monthly", note=monthly_caption(monthly))
    with right:
        ui.chart_panel(rate, "rev_monthly_rate",
                       note="The axis starts at 0%, so small monthly differences look as small as they are. The "
                            "dashed line is the stored rate for the year.")
    with st.expander("Monthly amounts (table view)"):
        st.dataframe(monthly_table(monthly), hide_index=True, width="stretch")

    ui.heading("By group, one breakdown at a time")
    with ui.panel("rev_dimension_panel"):
        dimension = st.selectbox("Breakdown", dimension_names(breakdown), key="rev_dimension")
    ui.spacer(0.75)
    amounts_by_group, rate_by_group = breakdown_figure(breakdown, dimension), breakdown_rate_figure(breakdown, dimension, k)
    charts.match_heights(amounts_by_group, rate_by_group)
    left, right = st.columns([3, 2], gap="medium")
    with left:
        ui.chart_panel(amounts_by_group, "rev_breakdown",
                       note=dimension_caption(breakdown[breakdown["dimension"] == dimension], dimension, k))
    with right:
        ui.chart_panel(rate_by_group, "rev_breakdown_rate")
    with st.expander(f"{dimension} (table view)"):
        st.dataframe(breakdown_table(breakdown, dimension), hide_index=True, width="stretch")

    ui.heading("Estimated potential billing linked to no-shows")
    left, right = st.columns([2, 3], gap="medium")
    with left:
        ui.kpi_cards([ui.kpi_card(k["K25"]["name"], lkr_short(k["K25"]["value"]),
                                  sub=f"{lkr(k['K25']['value'])}. {k['K25']['definition']}",
                                  tooltip=f"K25: {k['K25']['definition']}", accent=ESTIMATE_COLOUR,
                                  icon_name="scale")], stretch=True)
        ui.caption(ESTIMATE_EXPLANATION)
    with right:
        ui.chart_panel(estimate_figure(estimate), "rev_estimate", note=estimate_caption(k, estimate))
    with st.expander("Estimate by department (table view)"):
        st.dataframe(estimate_table(estimate), hide_index=True, width="stretch")

    ui.footer(f"{data.SYNTHETIC_NOTE} Sources: {', '.join(SOURCES)} (Module 7 SQL outputs). Amounts are in Sri "
              "Lankan rupees (LKR) and billed by visit date. The pending balance is not overdue receivables; the "
              "no-show figure is an estimate, not confirmed lost revenue.")

if __name__ == "__main__":
    render()
