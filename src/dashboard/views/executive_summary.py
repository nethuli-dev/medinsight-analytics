"""Executive Summary page: headline KPIs and network-level monthly trends for 2025.

Sources (Module 7 SQL outputs, read as stored; nothing is recalculated):
    reports/sql/overall_kpis.csv     K01-K28 with their units and definitions
    reports/sql/monthly_trends.csv   one row per month of 2025, network level only

The page shows every one of the 28 KPIs with its stored definition. Text that quotes a figure is built
from the loaded values, so it changes if the reports change. All appointment data is SYNTHETIC.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import charts, data, formatting as fmt, ui

SOURCES = ("reports/sql/overall_kpis.csv", "reports/sql/monthly_trends.csv")

HERO_KPIS = ("K01", "K05", "K06", "K16", "K20", "K28")
HERO_ICONS = {"K01": "calendar", "K05": "check", "K06": "missed", "K16": "gauge", "K20": "money", "K28": "smile"}
KPI_GROUPS = (
    ("Appointment outcomes", ("K02", "K03", "K04", "K07", "K08", "K19")),
    ("Capacity & access", ("K15", "K17", "K18", "K10", "K11", "K12")),
    ("Revenue", ("K21", "K22", "K23", "K24", "K25")),
    ("Patients & experience", ("K09", "K13", "K14", "K26", "K27")),
)
OUTCOMES = (("Completed", "K02", "K05"), ("No-show", "K03", "K06"), ("Cancelled", "K04", "K07"))
RATE_SERIES = (("No-show rate", "no_show_rate_pct"), ("Cancellation rate", "cancellation_rate_pct"))
MONEY_SERIES = (("Billed", "billed_lkr"), ("Collected", "collected_lkr"))


# ------------------------------------------------------------------------------------ values and text
def kpi_map(kpis: pd.DataFrame) -> dict[str, dict]:
    """Every KPI exactly as stored, keyed by id. Raises if any id is missing or duplicated."""
    ids = [f"K{n:02d}" for n in range(1, 29)]
    return {kpi_id: data.get_kpi(kpis, kpi_id) for kpi_id in ids}


def show(kpi: dict, compact: bool = False) -> str:
    return fmt.format_kpi(kpi["value"], kpi["unit"], compact=compact)


def extremes(monthly: pd.DataFrame, column: str) -> tuple[pd.Series, pd.Series]:
    """The months with the lowest and highest stored value (first month wins a tie)."""
    return monthly.loc[monthly[column].idxmin()], monthly.loc[monthly[column].idxmax()]


def takeaway_points(k: dict[str, dict], monthly: pd.DataFrame) -> list[str]:
    low_b, high_b = extremes(monthly, "bookings")
    low_d, high_d = extremes(monthly, "bookings_per_operating_day")
    half = "Fewer than half" if k["K16"]["value"] < 50 else "More than half"
    return [
        f"**{show(k['K05'])} of bookings were completed.** No-shows ({show(k['K06'])}) and cancellations "
        f"({show(k['K07'])}) left {show(k['K19'])} booked slots unused.",
        f"**{half} of available doctor slots were booked** ({show(k['K16'])}), and {show(k['K17'])} were used "
        "for completed visits, which leaves unbooked scheduled capacity in the simulated network.",
        f"**Monthly bookings ranged from {fmt.format_number(low_b['bookings'])} ({low_b['month_name']}) to "
        f"{fmt.format_number(high_b['bookings'])} ({high_b['month_name']}).** Months have different numbers of "
        f"operating days, so bookings per operating day ({fmt.format_number(low_d['bookings_per_operating_day'], 2)}"
        f" to {fmt.format_number(high_d['bookings_per_operating_day'], 2)}) is the fairer comparison.",
        f"**{show(k['K23'])} of the billed amount was collected.** The pending balance of {show(k['K22'])} is "
        "billed but not yet collected; it is not an overdue-receivables figure.",
        f"**Average satisfaction was {show(k['K28'])}** from {show(k['K26'])} survey responses, a "
        f"{show(k['K27'])} response rate. It covers respondents only, so it may not represent every patient.",
    ]


def rate_caption(k: dict[str, dict], monthly: pd.DataFrame) -> str:
    low, high = extremes(monthly, "no_show_rate_pct")
    return (f"The monthly no-show rate ranged from {fmt.format_pct(low['no_show_rate_pct'], 2)} "
            f"({low['month_name']}) to {fmt.format_pct(high['no_show_rate_pct'], 2)} ({high['month_name']}), "
            f"against {show(k['K06'])} for the year. Rates use all bookings as the denominator (K06 and K07).")


def billing_caption(monthly: pd.DataFrame) -> str:
    low, high = extremes(monthly, "collection_rate_pct")
    return (f"Monthly collection rates ranged from {fmt.format_pct(low['collection_rate_pct'], 2)} "
            f"({low['month_name']}) to {fmt.format_pct(high['collection_rate_pct'], 2)} ({high['month_name']}). "
            "Amounts are billed for completed visits by visit date.")


# ------------------------------------------------------------------------------------ figures
def _months(monthly: pd.DataFrame) -> list[str]:
    """Category labels for the x axis: the stored month names, abbreviated (January -> Jan)."""
    return [name[:3] for name in monthly["month_name"]]


def _month_labels(monthly: pd.DataFrame) -> list[str]:
    """Hover labels: the stored month name and the year of its month_start, e.g. 'January 2025'."""
    return [f"{name} {start[:4]}" for name, start in zip(monthly["month_name"], monthly["month_start"])]


def _month_axis(figure: go.Figure) -> None:
    figure.update_xaxes(type="category", title_text=None)  # Plotly tilts the months only when they would collide


def outcome_figure(k: dict[str, dict]) -> go.Figure:
    labels = [label for label, _, _ in OUTCOMES]
    counts = [k[count_id]["value"] for _, count_id, _ in OUTCOMES]
    text = [f"{show(k[count_id])} ({show(k[rate_id])})" for _, count_id, rate_id in OUTCOMES]
    figure = go.Figure(go.Bar(
        x=counts, y=labels, orientation="h", marker_color=charts.CATEGORICAL[0], text=text,
        textposition="outside", cliponaxis=False, textfont=dict(color=charts.TEXT, size=13),
        customdata=text, hovertemplate="%{y}: %{customdata}<extra></extra>"))
    charts.style_figure(figure, title="Where the bookings went", height=340)
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    # Room for the longest outside label ("86,887 (86.89%)") beside the bar on a 375 px phone screen.
    figure.update_xaxes(title_text="Bookings", range=[0, max(counts) * 1.65], tickformat=",")
    figure.update_layout(margin=dict(r=24), bargap=0.45)
    return figure


def bookings_figure(monthly: pd.DataFrame) -> go.Figure:
    months = _months(monthly)
    figure = go.Figure()
    figure.add_bar(x=months, y=monthly["bookings"], name="Bookings", marker_color=charts.CATEGORICAL[0],
                   customdata=list(zip(_month_labels(monthly), [fmt.format_number(v) for v in monthly["bookings"]])),
                   hovertemplate="%{customdata[0]}<br>Bookings: %{customdata[1]}<extra></extra>")
    figure.add_scatter(x=months, y=monthly["bookings_3_month_moving_avg"], name="3-month moving average",
                       mode="lines", line=dict(color=charts.TEXT_MUTED, width=2, dash="dash"),
                       customdata=list(zip(_month_labels(monthly),
                                           [fmt.format_number(v, 2) for v in monthly["bookings_3_month_moving_avg"]])),
                       hovertemplate="%{customdata[0]}<br>3-month average: %{customdata[1]}<extra></extra>")
    charts.style_figure(figure, title="Bookings per month", height=340)
    _month_axis(figure)
    figure.update_yaxes(title_text="Bookings", tickformat=",", rangemode="tozero")
    return figure


def rates_figure(monthly: pd.DataFrame) -> go.Figure:
    months = _months(monthly)
    colours = charts.colour_map(name for name, _ in RATE_SERIES)
    figure = go.Figure()
    for name, column in RATE_SERIES:
        figure.add_scatter(x=months, y=monthly[column], name=name, mode="lines+markers",
                           line=dict(color=colours[name]), marker=dict(color=colours[name]),
                           customdata=list(zip(_month_labels(monthly), [fmt.format_pct(v, 2) for v in monthly[column]])),
                           hovertemplate="%{customdata[0]}<br>" + name + ": %{customdata[1]}<extra></extra>")
    top = max(monthly[column].max() for _, column in RATE_SERIES)
    charts.style_figure(figure, title="No-show and cancellation rates by month", height=340)
    _month_axis(figure)
    figure.update_yaxes(title_text="% of all bookings", range=[0, top * 1.25], ticksuffix="%")
    return figure


def billing_figure(monthly: pd.DataFrame) -> go.Figure:
    months = _months(monthly)
    colours = charts.colour_map(name for name, _ in MONEY_SERIES)
    figure = go.Figure()
    for name, column in MONEY_SERIES:
        figure.add_scatter(
            x=months, y=monthly[column], name=name, mode="lines+markers",
            line=dict(color=colours[name]), marker=dict(color=colours[name]),
            customdata=[[label, fmt.format_lkr(v, 2), fmt.format_pct(r, 2)] for label, v, r
                        in zip(_month_labels(monthly), monthly[column], monthly["collection_rate_pct"])],
            hovertemplate="%{customdata[0]}<br>" + name + ": %{customdata[1]}<br>Collection rate: %{customdata[2]}"
                          "<extra></extra>")
    charts.style_figure(figure, title="Billed and collected amounts by month (LKR)", height=340)
    _month_axis(figure)
    figure.update_yaxes(title_text="LKR", rangemode="tozero", tickformat="~s")
    return figure


# ------------------------------------------------------------------------------------ tables
def monthly_table(monthly: pd.DataFrame) -> pd.DataFrame:
    columns = {"month_name": "Month", "operating_days": "Operating days", "bookings": "Bookings",
               "bookings_per_operating_day": "Bookings per operating day",
               "bookings_3_month_moving_avg": "3-month moving average", "no_show_rate_pct": "No-show rate %",
               "cancellation_rate_pct": "Cancellation rate %", "billed_lkr": "Billed (LKR)",
               "collected_lkr": "Collected (LKR)", "collection_rate_pct": "Collection rate %"}
    return monthly[list(columns)].rename(columns=columns)


def kpi_table(kpis: pd.DataFrame) -> pd.DataFrame:
    table = kpis.rename(columns={"kpi_id": "ID", "kpi": "KPI", "value": "Stored value", "unit": "Unit",
                                 "definition": "Definition"})
    table.insert(3, "Shown as", [fmt.format_kpi(v, u) for v, u in zip(kpis["value"], kpis["unit"])])
    return table


# ------------------------------------------------------------------------------------ page
def render() -> None:
    ui.page_header("Section 1 · Executive Summary", "Network performance at a glance",
                   "Headline results for the simulated four-branch hospital network across 2025: bookings, "
                   "outcomes, capacity, revenue and patient experience, with monthly trends.",
                   meta="January–December 2025 · network level")
    ui.synthetic_notice()
    try:
        kpis = data.load("overall_kpis")
        monthly = data.load("monthly_trends")
        k = kpi_map(kpis)
    except (data.DataSourceError, KeyError) as error:
        ui.source_error(error)
        return

    ui.kpi_cards([
        ui.kpi_card(k[i]["name"], show(k[i], compact=(k[i]["unit"] == "LKR")),
                    sub=(f"{show(k[i])}. {k[i]['definition']}" if k[i]["unit"] == "LKR" else k[i]["definition"]),
                    tooltip=f"{i}: {k[i]['definition']}", icon_name=HERO_ICONS[i])
        for i in HERO_KPIS], hero=True)

    # First chart row: where the bookings went, beside the monthly volume.
    outcomes, volume = st.columns([5, 7], gap="medium")
    with outcomes:
        ui.chart_panel(outcome_figure(k), "exec_outcomes",
                       note=f"Labels show the count and its share of all {show(k['K01'])} bookings. The "
                            f"attended-basis no-show rate (K08, excluding cancellations) is {show(k['K08'])}; it "
                            "is the Module 4 target.")
    with volume:
        ui.chart_panel(bookings_figure(monthly), "exec_bookings",
                       note="The dashed line is the stored 3-month moving average; it starts in March.")

    ui.html('<div style="height:1rem"></div>')
    ui.takeaways("Key takeaways from the 2025 figures", takeaway_points(k, monthly), icon_name="spark")
    ui.html('<div style="height:1rem"></div>')

    # Second chart row: monthly rates beside monthly billing.
    rates, money = st.columns(2, gap="medium")
    with rates:
        ui.chart_panel(rates_figure(monthly), "exec_rates", note=rate_caption(k, monthly))
    with money:
        ui.chart_panel(billing_figure(monthly), "exec_billing", note=billing_caption(monthly))
    with st.expander("Monthly figures (table view)"):
        st.dataframe(monthly_table(monthly), hide_index=True, width="stretch")

    ui.heading("All headline KPIs")
    ui.html('<div class="mi-grid mi-grid-2">' + "".join(
        ui.kpi_list_card(title, [(k[i]["name"], show(k[i]), k[i]["definition"]) for i in ids])
        for title, ids in KPI_GROUPS) + "</div>")
    with st.expander("All 28 KPIs with stored values (table view)"):
        st.dataframe(kpi_table(kpis), hide_index=True, width="stretch")

    ui.footer(f"{data.SYNTHETIC_NOTE} Sources: {', '.join(SOURCES)} (Module 7 SQL outputs). "
              "Monthly figures are network-level; branch-by-month figures do not exist in the outputs.")

if __name__ == "__main__":
    render()
