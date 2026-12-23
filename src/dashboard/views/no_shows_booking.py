"""No-Shows & Booking Behaviour page: how often booked appointments were missed or cancelled, and how
that varied with booking lead time and with other recorded factors, one factor at a time.

Sources (Module 7 SQL outputs, read as stored):
    reports/sql/overall_kpis.csv              K01-K08 and K12
    reports/sql/lead_time_bands.csv           four lead-time bands with both no-show rates
    reports/sql/no_show_by_factor.csv         11 factors, each a complete breakdown of the same bookings
    reports/sql/lead_time_by_department.csv   lead-time statistics per department

Rates are never averaged or recalculated from other rates. Every rate shown is a stored value. Two figures
are derived from stored counts and shown with their arithmetic: the attended-basis denominator
(completed + no-shows) and each lead-time band's share of all no-shows. Before anything is shown, each
breakdown's counts must add up to the stored network totals; otherwise the page stops.

Everything here is descriptive: differences between groups are associations in synthetic data, not
causes. Nothing on this page scores patients or uses the Module 4 prediction model.
All appointment data is SYNTHETIC.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import charts, data, formatting as fmt, ui

SOURCES = ("reports/sql/overall_kpis.csv", "reports/sql/lead_time_bands.csv",
           "reports/sql/no_show_by_factor.csv", "reports/sql/lead_time_by_department.csv")
SOURCE_KEYS = ("overall_kpis", "lead_time_bands", "no_show_by_factor", "lead_time_by_department")

HERO_KPIS = ("K03", "K06", "K08", "K04", "K07", "K12")
HERO_ICONS = {"K03": "missed", "K06": "target", "K08": "check", "K04": "calendar", "K07": "trend", "K12": "clock"}
KPI_IDS = ("K01", "K02", "K03", "K04", "K05", "K06", "K07", "K08", "K12")

# (label, stored column, overall KPI). The attended basis excludes cancellations from the denominator.
BASES = {
    "All bookings (main rate)": ("no_show_rate_pct", "K06"),
    "Attended basis (cancellations excluded)": ("no_show_rate_attended_basis_pct", "K08"),
}
OUTCOME_COLOURS = {"Completed": charts.CATEGORICAL[0], "No-show": charts.CATEGORICAL[1],
                   "Cancelled": charts.CATEGORICAL[2]}
NEUTRAL = "#6B7489"          # neutral grey for "share of bookings"; 3.5:1 against the card surface
REFERENCE = charts.TEXT_MUTED
LEAD_TIME_ROW = "Booking lead time"
SMS_FACTOR_PREFIX = "SMS reminder"

COUNT_COLUMNS = ("bookings", "completed", "no_shows", "cancellations")
NUMERIC = {
    "lead_time_bands": COUNT_COLUMNS + ("min_lead_days", "max_lead_days", "avg_lead_days", "share_of_bookings_pct",
                                        "no_show_rate_pct", "cancellation_rate_pct",
                                        "no_show_rate_attended_basis_pct"),
    "no_show_by_factor": COUNT_COLUMNS + ("no_show_rate_pct", "cancellation_rate_pct",
                                          "no_show_rate_attended_basis_pct", "no_show_rate_vs_overall_pp"),
    "lead_time_by_department": ("bookings", "avg_lead_days", "median_lead_days", "p90_lead_days",
                                "same_day_share_pct", "lead_31_90_days_share_pct"),
}
TOTALS = (("bookings", "K01"), ("completed", "K02"), ("no_shows", "K03"), ("cancellations", "K04"))

READING_NOTES = [
    "**These are associations, not causes.** A group with a higher no-show rate is not shown to cause "
    "no-shows; groups differ in many ways at once, and the data is synthetic.",
    "**SMS reminders are descriptive only.** Reminders were not assigned at random and the reminder flag has "
    "no timestamp, so the gap between bookings with and without a reminder does not show that reminders "
    "reduce no-shows.",
    "**Check the basis.** The main rate divides no-shows by all bookings; the attended-basis rate leaves "
    "cancellations out of the denominator. Each chart says which one it shows.",
    "**Groups differ in size.** Each category shows its number of bookings; a rate from a small group can "
    "move more by chance. Overall rates are the stored network figures, never an average of group rates.",
    "**No patient-level scores.** This page describes past bookings. It does not score patients or use the "
    "Module 4 prediction model, which is not deployed.",
]


# ------------------------------------------------------------------------------------ loading and checks
def load_all() -> dict[str, pd.DataFrame]:
    frames = {key: data.load(key) for key in SOURCE_KEYS}
    for key, columns in NUMERIC.items():
        data.require_numeric(frames[key], columns, f"{key}.csv")
    return frames


def kpi_map(kpis: pd.DataFrame) -> dict[str, dict]:
    return {kpi_id: data.get_kpi(kpis, kpi_id) for kpi_id in KPI_IDS}


def check_totals(frame: pd.DataFrame, k: dict[str, dict], label: str) -> None:
    """Every breakdown must cover the same bookings: its counts add up to the stored network totals."""
    for column, kpi_id in TOTALS:
        total = float(frame[column].sum())
        if total != k[kpi_id]["value"]:
            raise data.SchemaError(f"{label}: {column} add up to {fmt.format_number(total)}, not the "
                                   f"{fmt.format_number(k[kpi_id]['value'])} in {kpi_id}")


def check_all(frames: dict[str, pd.DataFrame], k: dict[str, dict]) -> None:
    check_totals(frames["lead_time_bands"], k, "lead_time_bands.csv")
    for factor, rows in frames["no_show_by_factor"].groupby("factor", sort=False):
        check_totals(rows, k, f"no_show_by_factor.csv ({factor})")
    stored = round(k["K08"]["value"], 2)
    recomputed = round(fmt.pooled_rate_pct([k["K03"]["value"]], [attended_denominator(k)]), 2)
    if stored != recomputed:
        raise data.SchemaError(f"K08 is {stored} but no-shows / (completed + no-shows) gives {recomputed}")


def attended_denominator(k: dict[str, dict]) -> float:
    """Completed + no-shows: the bookings that ended as a visit or a missed visit."""
    return k["K02"]["value"] + k["K03"]["value"]


def rate_denominator(rows: pd.DataFrame, basis: str) -> tuple[pd.Series, str]:
    """The count each stored no-show rate divides by, and how to name it, on the chosen basis."""
    if BASES[basis][1] == "K06":
        return rows["bookings"], "bookings"
    return rows["completed"] + rows["no_shows"], "completed or missed bookings"


def overall_label(k: dict[str, dict], kpi_id: str) -> str:
    return f"Overall {show(k[kpi_id])} ({kpi_id})"


def show(kpi: dict) -> str:
    return fmt.format_kpi(kpi["value"], kpi["unit"])


def pct(value) -> str:
    return fmt.format_pct(value, 2)


def count(value) -> str:
    return fmt.format_number(value)


def factor_names(factors: pd.DataFrame) -> list[str]:
    return list(dict.fromkeys(factors["factor"]))


def no_show_share(bands: pd.DataFrame, k: dict[str, dict]) -> list[float]:
    """Each band's share of all no-shows: band no-shows / K03 x 100 (the bands add up to K03)."""
    return [fmt.pooled_rate_pct([n], [k["K03"]["value"]]) for n in bands["no_shows"]]


# ------------------------------------------------------------------------------------ text
def takeaway_points(k: dict[str, dict], frames: dict[str, pd.DataFrame]) -> list[str]:
    bands, factors = frames["lead_time_bands"], frames["no_show_by_factor"]
    top = bands.loc[bands["no_show_rate_pct"].idxmax()]
    others = bands.drop(index=top.name)
    share = no_show_share(bands, k)[bands.index.get_loc(top.name)]
    largest = factors.loc[factors["no_show_rate_vs_overall_pp"].abs().idxmax()]
    low_c, high_c = bands.loc[bands["cancellation_rate_pct"].idxmin()], bands.loc[bands["cancellation_rate_pct"].idxmax()]
    points = [
        f"**{show(k['K06'])} of all bookings were no-shows** ({show(k['K03'])} of {show(k['K01'])}). Leaving "
        f"cancellations out, the attended-basis rate is {show(k['K08'])}: {show(k['K03'])} of "
        f"{count(attended_denominator(k))} bookings that were completed or missed.",
        f"**The {top['lead_time_band']} lead-time band had the highest no-show rate ({pct(top['no_show_rate_pct'])})**, "
        f"against {pct(others['no_show_rate_pct'].min())} to {pct(others['no_show_rate_pct'].max())} for the other "
        f"bands. It held {pct(top['share_of_bookings_pct'])} of bookings but {pct(share)} of no-shows "
        f"({count(top['no_shows'])} of {show(k['K03'])}).",
        f"**Across the {len(factor_names(factors))} other factors, no category differs from the overall rate by "
        f"more than {fmt.format_number(abs(largest['no_show_rate_vs_overall_pp']), 2)} percentage points.** The "
        f"largest difference is {largest['category']} ({largest['factor']}) at {pct(largest['no_show_rate_pct'])}, "
        f"{fmt.format_pp(largest['no_show_rate_vs_overall_pp'], 2)} against {show(k['K06'])}.",
    ]
    sms = factors[factors["factor"].str.startswith(SMS_FACTOR_PREFIX)].set_index("category")
    if {"Yes", "No"} <= set(sms.index):
        points.append(
            f"**Bookings with an SMS reminder recorded had a {pct(sms.loc['Yes', 'no_show_rate_pct'])} no-show rate, "
            f"against {pct(sms.loc['No', 'no_show_rate_pct'])} without.** This does not show that reminders reduce "
            "no-shows: reminders were not assigned at random and the flag has no timestamp.")
    points.append(
        f"**Cancellations were {show(k['K07'])} of bookings ({show(k['K04'])}).** By lead time, the cancellation "
        f"rate ranged from {pct(low_c['cancellation_rate_pct'])} ({low_c['lead_time_band']}) to "
        f"{pct(high_c['cancellation_rate_pct'])} ({high_c['lead_time_band']}).")
    return points


def size_caption(rows: pd.DataFrame, factor: str) -> str:
    small, large = rows.loc[rows["bookings"].idxmin()], rows.loc[rows["bookings"].idxmax()]
    notes = list(dict.fromkeys(rows["note"]))
    text = (f"Group sizes in {factor} range from {count(small['bookings'])} bookings ({small['category']}) to "
            f"{count(large['bookings'])} ({large['category']}); a rate from a smaller group can move more by chance. "
            f"Source note: {'; '.join(notes)}.")
    if factor.startswith(SMS_FACTOR_PREFIX):
        text += (" Reminders were not assigned at random and the flag has no timestamp, so this comparison does "
                 "not show that reminders reduce no-shows.")
    return text


def department_caption(departments: pd.DataFrame) -> str:
    low, high = departments.loc[departments["avg_lead_days"].idxmin()], departments.loc[departments["avg_lead_days"].idxmax()]
    medians = set(departments["median_lead_days"])
    median_text = (f"every department has a median of {fmt.format_number(next(iter(medians)))} days"
                   if len(medians) == 1 else
                   f"medians range from {fmt.format_number(min(medians))} to {fmt.format_number(max(medians))} days")
    return (f"Average lead time ranges from {fmt.format_number(low['avg_lead_days'], 2)} days "
            f"({low['department_name']}) to {fmt.format_number(high['avg_lead_days'], 2)} days "
            f"({high['department_name']}), and {median_text}. The 90th percentile is the lead time that 90% of "
            "bookings do not exceed. No-show rates by department and lead time together are not in the outputs.")


# ------------------------------------------------------------------------------------ figures
def _reference(figure: go.Figure, value: float, label: str) -> None:
    """A dashed line at the stored overall rate, drawn beneath the data and named in the legend."""
    figure.add_vline(x=value, line=dict(color=REFERENCE, width=2, dash="dash"), layer="below")
    figure.add_scatter(x=[None], y=[None], mode="lines", name=label, hoverinfo="skip",
                       line=dict(color=REFERENCE, width=2, dash="dash"))
    charts.style_figure(figure, height=figure.layout.height)   # re-apply: the legend now needs room


def denominator_figure(k: dict[str, dict]) -> go.Figure:
    """The two no-show rates side by side: what each one divides by."""
    rows = ["All bookings", "Completed or missed"]
    parts = (("Completed", "K02", (True, True)), ("No-show", "K03", (True, True)), ("Cancelled", "K04", (True, False)))
    figure = go.Figure()
    for label, kpi_id, present in parts:
        values = [k[kpi_id]["value"] if keep else None for keep in present]
        figure.add_bar(
            y=rows, x=values, orientation="h", name=label, marker_color=OUTCOME_COLOURS[label],
            customdata=[[row, count(v) if v is not None else fmt.MISSING] for row, v in zip(rows, values)],
            hovertemplate="%{customdata[0]}<br>" + label + ": %{customdata[1]}<extra></extra>")
    charts.style_figure(figure, title="What each no-show rate divides by", height=280)
    figure.update_layout(barmode="stack", legend=dict(traceorder="normal"))
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    figure.update_xaxes(title_text="Bookings", tickformat=",", rangemode="tozero")
    return figure


def lead_time_figure(bands: pd.DataFrame, k: dict[str, dict], basis: str) -> go.Figure:
    column, overall_id = BASES[basis]
    labels = list(bands["lead_time_band"])
    figure = go.Figure()
    series = [("No-show rate", column, OUTCOME_COLOURS["No-show"])]
    if overall_id == "K06":   # cancellation rates exist on the all-bookings basis only
        series.append(("Cancellation rate", "cancellation_rate_pct", OUTCOME_COLOURS["Cancelled"]))
    no_show_base, no_show_noun = rate_denominator(bands, basis)
    for name, col, colour in series:
        events, noun = ("No-shows", "no_shows") if name == "No-show rate" else ("Cancellations", "cancellations")
        base, base_noun = (no_show_base, no_show_noun) if name == "No-show rate" else (bands["bookings"], "bookings")
        figure.add_bar(
            y=labels, x=bands[col], orientation="h", name=name, marker_color=colour,
            customdata=[[b, pct(v), count(n), count(t)] for b, v, n, t in zip(labels, bands[col], bands[noun], base)],
            hovertemplate="%{customdata[0]}<br>" + name + ": %{customdata[1]}<br>" + events
                          + ": %{customdata[2]} of %{customdata[3]} " + base_noun + "<extra></extra>")
    top = max(float(bands[col].max()) for _, col, _ in series)
    charts.style_figure(figure, title=f"No-show rate by booking lead time ({basis.split(' (')[0].lower()})",
                        height=330)
    figure.update_layout(barmode="group")
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    figure.update_xaxes(title_text="% of bookings in the band" if overall_id == "K06" else
                        "% of completed or missed bookings<br>in the band", ticksuffix="%", range=[0, top * 1.2])
    _reference(figure, k[overall_id]["value"], overall_label(k, overall_id))
    return figure


def share_figure(bands: pd.DataFrame, k: dict[str, dict]) -> go.Figure:
    labels = list(bands["lead_time_band"])
    shares = no_show_share(bands, k)
    figure = go.Figure()
    figure.add_bar(y=labels, x=bands["share_of_bookings_pct"], orientation="h", name="Share of all bookings",
                   marker_color=NEUTRAL,
                   customdata=[[b, pct(v), count(n)] for b, v, n in zip(labels, bands["share_of_bookings_pct"], bands["bookings"])],
                   hovertemplate="%{customdata[0]}<br>Share of all bookings: %{customdata[1]} (%{customdata[2]})"
                                 "<extra></extra>")
    figure.add_bar(y=labels, x=shares, orientation="h", name="Share of all no-shows",
                   marker_color=OUTCOME_COLOURS["No-show"],
                   customdata=[[b, pct(v), count(n)] for b, v, n in zip(labels, shares, bands["no_shows"])],
                   hovertemplate="%{customdata[0]}<br>Share of all no-shows: %{customdata[1]} (%{customdata[2]})"
                                 "<extra></extra>")
    charts.style_figure(figure, title="Share of bookings and share of no-shows by lead time", height=330)
    figure.update_layout(barmode="group")
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    figure.update_xaxes(title_text="% of the network total", ticksuffix="%", rangemode="tozero")
    return figure


def overview_rows(frames: dict[str, pd.DataFrame], basis: str) -> pd.DataFrame:
    """One row per category for every factor, plus the lead-time bands, on the chosen basis."""
    column, _ = BASES[basis]
    keep = ["factor", "category", "bookings", "completed", "no_shows", column]
    factors = frames["no_show_by_factor"][keep]
    bands = frames["lead_time_bands"].rename(columns={"lead_time_band": "category"})
    bands = bands.assign(factor=LEAD_TIME_ROW)[keep]
    return pd.concat([bands, factors], ignore_index=True).rename(columns={column: "rate"})


def overview_figure(frames: dict[str, pd.DataFrame], k: dict[str, dict], basis: str) -> go.Figure:
    rows = overview_rows(frames, basis)
    _, overall_id = BASES[basis]
    order = list(dict.fromkeys(rows["factor"]))
    base, noun = rate_denominator(rows, basis)
    figure = go.Figure(go.Scatter(
        x=rows["rate"], y=rows["factor"], mode="markers", name="One category",
        marker=dict(size=11, color=OUTCOME_COLOURS["No-show"], opacity=0.9, line=dict(width=2, color=charts.CARD_BG)),
        customdata=[[f, c, pct(r), count(n), count(b)] for f, c, r, n, b in
                    zip(rows["factor"], rows["category"], rows["rate"], rows["no_shows"], base)],
        hovertemplate="%{customdata[0]}: %{customdata[1]}<br>No-show rate: %{customdata[2]}"
                      "<br>No-shows: %{customdata[3]} of %{customdata[4]} " + noun + "<extra></extra>"))
    charts.style_figure(figure, title="No-show rate of every category, one factor per row", height=520)
    figure.update_yaxes(type="category", categoryorder="array", categoryarray=order, autorange="reversed",
                        title_text=None)
    figure.update_xaxes(title_text="No-show rate", ticksuffix="%", range=[0, float(rows["rate"].max()) * 1.15])
    _reference(figure, k[overall_id]["value"], overall_label(k, overall_id))
    return figure


def factor_figure(factors: pd.DataFrame, factor: str, k: dict[str, dict], basis: str) -> go.Figure:
    column, overall_id = BASES[basis]
    rows = factors[factors["factor"] == factor]
    labels = [f"{c} (n = {count(b)})" for c, b in zip(rows["category"], rows["bookings"])]
    stored_difference = overall_id == "K06"   # the stored pp difference is on the all-bookings basis
    base, noun = rate_denominator(rows, basis)
    customdata = [[c, pct(r), count(n), count(b), fmt.format_pp(d, 2)] for c, r, n, b, d in
                  zip(rows["category"], rows[column], rows["no_shows"], base, rows["no_show_rate_vs_overall_pp"])]
    hover = ("%{customdata[0]}<br>No-show rate: %{customdata[1]}<br>No-shows: %{customdata[2]} of "
             "%{customdata[3]} " + noun + ("<br>Difference from overall: %{customdata[4]}" if stored_difference else "")
             + "<extra></extra>")
    figure = go.Figure(go.Bar(y=labels, x=rows[column], orientation="h", name="No-show rate",
                              marker_color=OUTCOME_COLOURS["No-show"], customdata=customdata, hovertemplate=hover))
    charts.style_figure(figure, title=f"No-show rate by {factor}", height=max(260, 130 + 44 * len(rows)))
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    figure.update_xaxes(title_text="No-show rate", ticksuffix="%",
                        range=[0, max(float(rows[column].max()), k[overall_id]["value"]) * 1.2])
    _reference(figure, k[overall_id]["value"], overall_label(k, overall_id))
    return figure


# One blue hue in three steps: orange and green mean no-show and cancelled elsewhere on this page.
# Steps 9, 6 and 3 avoid #338CED, the "Completed" blue, and keep at least 3:1 against the page.
LEAD_STATS = (("Median", "median_lead_days", charts.SEQUENTIAL_BLUE[9]),
              ("Average", "avg_lead_days", charts.SEQUENTIAL_BLUE[6]),
              ("90th percentile", "p90_lead_days", charts.SEQUENTIAL_BLUE[3]))


def department_figure(departments: pd.DataFrame) -> go.Figure:
    labels = list(departments["department_name"])
    figure = go.Figure()
    for name, column, colour in LEAD_STATS:
        figure.add_bar(y=labels, x=departments[column], orientation="h", name=name,
                       marker_color=colour,
                       customdata=[[d, fmt.format_number(v, 2)] for d, v in zip(labels, departments[column])],
                       hovertemplate="%{customdata[0]}<br>" + name + " lead time: %{customdata[1]} days<extra></extra>")
    charts.style_figure(figure, title="Booking lead time by department (days)", height=520)
    figure.update_layout(barmode="group", bargap=0.3, bargroupgap=0.08)
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    figure.update_xaxes(title_text="Days from booking to appointment", rangemode="tozero")
    return figure


# ------------------------------------------------------------------------------------ tables
def band_table(bands: pd.DataFrame, k: dict[str, dict]) -> pd.DataFrame:
    table = bands[["lead_time_band", "min_lead_days", "max_lead_days", "bookings", "share_of_bookings_pct",
                   "no_shows", "no_show_rate_pct", "no_show_rate_attended_basis_pct", "cancellations",
                   "cancellation_rate_pct"]].copy()
    table.insert(6, "share_of_no_shows_pct", [round(v, 2) for v in no_show_share(bands, k)])
    return table.rename(columns={
        "lead_time_band": "Lead-time band", "min_lead_days": "From (days)", "max_lead_days": "To (days)",
        "bookings": "Bookings", "share_of_bookings_pct": "Share of bookings %", "no_shows": "No-shows",
        "share_of_no_shows_pct": "Share of no-shows % (derived)", "no_show_rate_pct": "No-show rate %",
        "no_show_rate_attended_basis_pct": "No-show rate, attended basis %", "cancellations": "Cancellations",
        "cancellation_rate_pct": "Cancellation rate %"})


def factor_table(factors: pd.DataFrame, factor: str) -> pd.DataFrame:
    rows = factors[factors["factor"] == factor]
    return rows[["category", "bookings", "completed", "no_shows", "cancellations", "no_show_rate_pct",
                 "no_show_rate_attended_basis_pct", "no_show_rate_vs_overall_pp", "cancellation_rate_pct"]].rename(
        columns={"category": "Category", "bookings": "Bookings", "completed": "Completed", "no_shows": "No-shows",
                 "cancellations": "Cancellations", "no_show_rate_pct": "No-show rate %",
                 "no_show_rate_attended_basis_pct": "No-show rate, attended basis %",
                 "no_show_rate_vs_overall_pp": "Difference from overall (pp)",
                 "cancellation_rate_pct": "Cancellation rate %"})


def department_table(departments: pd.DataFrame) -> pd.DataFrame:
    return departments[["department_name", "bookings", "avg_lead_days", "median_lead_days", "p90_lead_days",
                        "same_day_share_pct", "lead_31_90_days_share_pct"]].rename(columns={
        "department_name": "Department", "bookings": "Bookings", "avg_lead_days": "Average (days)",
        "median_lead_days": "Median (days)", "p90_lead_days": "90th percentile (days)",
        "same_day_share_pct": "Same-day share %", "lead_31_90_days_share_pct": "31-90 days share %"})


# ------------------------------------------------------------------------------------ page
def render() -> None:
    ui.page_header("Section 3 · No-Shows & Booking Behaviour", "Missed and cancelled appointments",
                   "How often booked appointments in the simulated network were missed or cancelled in 2025, and "
                   "how no-show rates varied with booking lead time and other recorded factors, one factor at a time.",
                   meta="January–December 2025 · network level")
    ui.synthetic_notice()
    try:
        frames = load_all()
        k = kpi_map(frames["overall_kpis"])
        check_all(frames, k)
    except (data.DataSourceError, KeyError) as error:
        ui.source_error(error)
        return
    bands, factors, departments = frames["lead_time_bands"], frames["no_show_by_factor"], frames["lead_time_by_department"]

    ui.kpi_cards([ui.kpi_card(k[i]["name"], show(k[i]), sub=k[i]["definition"], tooltip=f"{i}: {k[i]['definition']}",
                              icon_name=HERO_ICONS[i])
                  for i in HERO_KPIS], hero=True)

    ui.heading("Two no-show rates")
    cards, chart = st.columns([2, 3], gap="medium")
    with cards:
        ui.kpi_cards([
            ui.kpi_card("Main rate: share of all bookings", show(k["K06"]),
                        sub=f"{show(k['K03'])} no-shows ÷ {show(k['K01'])} bookings. Used throughout the dashboard.",
                        accent=charts.CATEGORICAL[0]),
            ui.kpi_card("Attended basis: cancellations left out", show(k["K08"]),
                        sub=f"{show(k['K03'])} no-shows ÷ {count(attended_denominator(k))} completed or missed "
                            f"bookings ({show(k['K02'])} + {show(k['K03'])}). The Module 4 prediction target.",
                        accent=charts.CATEGORICAL[1]),
        ], stretch=True)
    with chart:
        ui.chart_panel(denominator_figure(k), "ns_denominators",
                       note=f"Both rates count the same {show(k['K03'])} no-shows; only the denominator differs, so "
                            "the attended-basis rate is never lower than the main rate. Compare a group's rate with "
                            "the overall rate on the same basis.")
    ui.spacer()
    left, right = st.columns([3, 2], gap="medium")
    with left:
        ui.takeaways("What the 2025 booking figures show", takeaway_points(k, frames), icon_name="spark")
    with right:
        ui.takeaways("How to read these figures", READING_NOTES)

    ui.heading("Booking lead time")
    with ui.panel("ns_basis_panel"):
        basis = st.radio("No-show rate basis (applies to every chart on this page that shows a no-show rate)",
                         list(BASES), horizontal=True, key="ns_basis")
    ui.spacer(0.75)
    lead, share = lead_time_figure(bands, k, basis), share_figure(bands, k)
    charts.match_heights(lead, share)
    left, right = st.columns(2, gap="medium")
    with left:
        ui.chart_panel(lead, "ns_lead_time",
                       note="Lead time is the number of days from booking to appointment. The dashed line is the "
                            "stored overall rate on the same basis. Cancellation rates are shown on the all-bookings "
                            "basis only, because the attended basis leaves cancellations out.")
    with right:
        ui.chart_panel(share, "ns_lead_share",
                       note=f"Share of no-shows is derived from stored counts: a band's no-shows ÷ all "
                            f"{show(k['K03'])} no-shows. The bands' no-shows add up to that total.")
    with st.expander("Lead-time bands (table view)"):
        st.dataframe(band_table(bands, k), hide_index=True, width="stretch")

    ui.heading("Other factors, one at a time")
    ui.caption("Each factor splits the same bookings a different way, so factors are compared one at a time and "
               "never added together. The top row repeats the lead-time bands for comparison. The chart uses the "
               "basis chosen above; dots that overlap have nearly equal rates, and the factor chart below shows "
               "each category.")
    ui.chart_panel(overview_figure(frames, k, basis), "ns_overview")
    ui.spacer()
    names = factor_names(factors)
    with ui.panel("ns_factor_panel"):
        factor = st.selectbox("Factor", names, key="ns_factor")
        ui.chart_panel(factor_figure(factors, factor, k, basis), "ns_factor_chart", in_panel=False,
                       note=size_caption(factors[factors["factor"] == factor], factor))
    with st.expander(f"{factor} (table view)"):
        st.dataframe(factor_table(factors, factor), hide_index=True, width="stretch")

    ui.heading("Lead time by department")
    ui.chart_panel(department_figure(departments), "ns_departments", note=department_caption(departments))
    with st.expander("Lead time by department (table view)"):
        st.dataframe(department_table(departments), hide_index=True, width="stretch")

    ui.footer(f"{data.SYNTHETIC_NOTE} Sources: {', '.join(SOURCES)} (Module 7 SQL outputs). Descriptive "
              "associations only; no patient-level risk scores are produced or shown.")

if __name__ == "__main__":
    render()
