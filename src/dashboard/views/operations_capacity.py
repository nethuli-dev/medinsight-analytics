"""Operations & Capacity page: how the scheduled doctor slots of 2025 were used.

Sources (Module 7 SQL outputs, read as stored; no rate is recalculated, summed or averaged):
    reports/sql/overall_kpis.csv             K10, K11, K15-K19 (network capacity KPIs)
    reports/sql/branch_performance.csv       bookings, slots, booking and attended utilisation per branch
    reports/sql/department_utilisation.csv   the three utilisation measures, pooled per department
    reports/sql/department_performance.csv   standard and average consultation minutes per department
    reports/sql/branch_department_matrix.csv booking utilisation per clinic (branch x department)
    reports/sql/doctor_utilisation.csv       the three utilisation measures per doctor
    reports/sql/monthly_trends.csv           network booking utilisation per month

Three utilisation measures are kept apart throughout:
    booking utilisation        booked slots (any status) / available slots
    attended utilisation       completed bookings / available slots
    clinical-time utilisation  consultation minutes / (available slots x 30 minutes); the 30-minute slot
                               is an assumption from this dataset's schedule grid
Branch and clinic outputs carry no clinical-time figure, so none is shown for them.
Module 6 optimisation outputs are experimental and are never read (data.py refuses that folder).
All appointment data is SYNTHETIC.
"""

from __future__ import annotations

import math

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from dashboard import charts, data, formatting as fmt, ui

SOURCES = (
    "reports/sql/overall_kpis.csv", "reports/sql/branch_performance.csv",
    "reports/sql/department_utilisation.csv", "reports/sql/department_performance.csv",
    "reports/sql/branch_department_matrix.csv", "reports/sql/doctor_utilisation.csv",
    "reports/sql/monthly_trends.csv",
)
SOURCE_KEYS = ("overall_kpis", "branch_performance", "department_utilisation", "department_performance",
               "branch_department_matrix", "doctor_utilisation", "monthly_trends")

CONTEXT_KPIS = ("K15", "K10", "K11", "K19")
CONTEXT_ICONS = {"K15": "grid", "K10": "calendar", "K11": "trend", "K19": "missed"}
# (label, KPI id, column name used in the branch, department and doctor outputs). Colours follow this order.
MEASURES = (
    ("Booking utilisation", "K16", "booking_utilisation_pct"),
    ("Attended utilisation", "K17", "attended_utilisation_pct"),
    ("Clinical-time utilisation", "K18", "clinical_time_utilisation_pct"),
)
MEASURE_COLOURS = charts.colour_map(label for label, _, _ in MEASURES)
MEASURE_NOTES = {
    "K16": "Counts every booked slot, including no-shows and cancellations.",
    "K17": "Counts only completed visits, so booked slots that ended as no-shows or cancellations "
           "(K19: {k19}) are left out.",
    "K18": "Also depends on consultation length: shorter consultations give a lower figure for the same "
           "number of visits.",
}
SEQUENTIAL_SCALE = [[i / (len(charts.SEQUENTIAL_BLUE) - 1), c] for i, c in enumerate(charts.SEQUENTIAL_BLUE)]
SLOTS_COLOUR = "#6B7489"  # neutral grey for the capacity bar; 3.5:1 against the card surface

# Columns each figure needs; a blank or non-numeric cell stops the page instead of leaving a gap.
NUMERIC = {
    "branch_performance": ("bookings", "share_of_bookings_pct", "available_slots", "booking_utilisation_pct",
                           "attended_utilisation_pct"),
    "department_utilisation": ("doctors_with_slots", "available_slots", "booked", "completed",
                               "booking_utilisation_pct", "attended_utilisation_pct",
                               "clinical_time_utilisation_pct"),
    "department_performance": ("standard_duration_min", "avg_consultation_minutes"),
    "branch_department_matrix": ("bookings", "available_slots", "booking_utilisation_pct"),
    "doctor_utilisation": ("available_slots", "booked", "completed", "booking_utilisation_pct",
                           "attended_utilisation_pct", "clinical_time_utilisation_pct"),
    "monthly_trends": ("available_slots", "bookings", "booking_utilisation_pct"),
}
READING_NOTES = [
    "**Utilisation describes the simulated schedule.** It shows how scheduled slots were used in 2025; it "
    "does not explain why slots stayed unbooked, and a lower figure does not by itself show inefficiency "
    "or that capacity should be reduced.",
    "**Comparisons are descriptive.** Differences between branches, departments and doctors are patterns "
    "in synthetic data, not causes, and they do not measure any doctor's performance.",
    "**No recommendations are made.** Module 6 optimisation scenarios are experimental and are not shown "
    "on this page; nothing here is a validated staffing or scheduling recommendation.",
]


# ------------------------------------------------------------------------------------ loading
def load_all() -> dict[str, pd.DataFrame]:
    """Load every source this page uses and check the figure columns are complete and numeric."""
    frames = {key: data.load(key) for key in SOURCE_KEYS}
    for key, columns in NUMERIC.items():
        data.require_numeric(frames[key], columns, f"{key}.csv")
    return frames


def kpi_map(kpis: pd.DataFrame) -> dict[str, dict]:
    ids = CONTEXT_KPIS + tuple(kpi_id for _, kpi_id, _ in MEASURES)
    return {kpi_id: data.get_kpi(kpis, kpi_id) for kpi_id in ids}


def show(kpi: dict) -> str:
    return fmt.format_kpi(kpi["value"], kpi["unit"])


def pct(value) -> str:
    return fmt.format_pct(value, 2)


def extremes(frame: pd.DataFrame, column: str) -> tuple[pd.Series, pd.Series]:
    """The rows with the lowest and highest stored value (the first row in file order wins a tie)."""
    return frame.loc[frame[column].idxmin()], frame.loc[frame[column].idxmax()]


def clinic_label(row: pd.Series) -> str:
    return f"{row['branch_name']} {row['department_name']}"


# ------------------------------------------------------------------------------------ text
def takeaway_points(k: dict[str, dict], frames: dict[str, pd.DataFrame]) -> list[str]:
    branches, departments = frames["branch_performance"], frames["department_utilisation"]
    clinics, doctors = frames["branch_department_matrix"], frames["doctor_utilisation"]
    low_b, high_b = extremes(branches, "booking_utilisation_pct")
    busiest = branches.loc[branches["bookings"].idxmax()]
    low_d, high_d = extremes(departments, "booking_utilisation_pct")
    low_c, high_c = extremes(clinics, "booking_utilisation_pct")
    low_doc, high_doc = extremes(doctors, "booking_utilisation_pct")
    return [
        f"**{show(k['K16'])} of available doctor slots were booked** and {show(k['K17'])} were used for "
        f"completed visits. Clinical-time utilisation, which also depends on consultation length, was "
        f"{show(k['K18'])}.",
        f"**By branch, booking utilisation ranged from {pct(low_b['booking_utilisation_pct'])} "
        f"({low_b['branch_name']}) to {pct(high_b['booking_utilisation_pct'])} ({high_b['branch_name']}).** "
        f"{busiest['branch_name']} handled {pct(busiest['share_of_bookings_pct'])} of bookings, with "
        f"{fmt.format_number(busiest['available_slots'])} of the {show(k['K15'])} available slots.",
        f"**By department, it ranged from {pct(low_d['booking_utilisation_pct'])} ({low_d['department_name']}) "
        f"to {pct(high_d['booking_utilisation_pct'])} ({high_d['department_name']}).** Department figures are "
        "pooled from slots and bookings, not averaged from doctors.",
        f"**Clinics ranged from {pct(low_c['booking_utilisation_pct'])} ({clinic_label(low_c)}) to "
        f"{pct(high_c['booking_utilisation_pct'])} ({clinic_label(high_c)})**, and the {len(doctors)} doctors "
        f"from {pct(low_doc['booking_utilisation_pct'])} to {pct(high_doc['booking_utilisation_pct'])}.",
    ]


def clinical_time_caption(frames: dict[str, pd.DataFrame]) -> str:
    """Explain the clinical-time gap from the stored standard durations, without new calculations."""
    merged = frames["department_utilisation"].merge(
        frames["department_performance"][["department_id", "standard_duration_min"]], on="department_id",
        how="left", validate="one_to_one")
    sentences = ["Clinical-time utilisation assumes every slot is 30 minutes long."]
    full = merged[merged["standard_duration_min"] == 30]
    if len(full):
        pairs = "; ".join(f"{row['department_name']} {pct(row['clinical_time_utilisation_pct'])} against "
                          f"{pct(row['attended_utilisation_pct'])}" for _, row in full.iterrows())
        sentences.append(f"Where the standard consultation is 30 minutes, compare it with attended "
                         f"utilisation: {pairs}.")
    short = merged.loc[merged["standard_duration_min"].idxmin()]
    if short["standard_duration_min"] < 30:
        sentences.append(
            f"Where consultations are shorter it is lower: {short['department_name']}, with a "
            f"{fmt.format_number(short['standard_duration_min'])}-minute standard consultation, has "
            f"{pct(short['clinical_time_utilisation_pct'])} against {pct(short['attended_utilisation_pct'])} "
            "attended.")
    return " ".join(sentences)


def monthly_caption(monthly: pd.DataFrame) -> str:
    low, high = extremes(monthly, "booking_utilisation_pct")
    return (f"Monthly booking utilisation ranged from {pct(low['booking_utilisation_pct'])} ({low['month_name']}) "
            f"to {pct(high['booking_utilisation_pct'])} ({high['month_name']}). The simulation has little "
            "seasonality, so small monthly movements should not be read as trends. The monthly output holds "
            "booking utilisation only.")


# ------------------------------------------------------------------------------------ figures
def capacity_figure(branches: pd.DataFrame) -> go.Figure:
    """Available slots with the booked slots drawn inside them, one row per branch."""
    names = list(branches["branch_name"])
    hover = [[name, fmt.format_number(b), fmt.format_number(s), pct(u)] for name, b, s, u in
             zip(names, branches["bookings"], branches["available_slots"], branches["booking_utilisation_pct"])]
    figure = go.Figure()
    figure.add_bar(y=names, x=branches["available_slots"], orientation="h", name="Available slots",
                   marker_color=SLOTS_COLOUR, width=0.7, customdata=hover,
                   hovertemplate="%{customdata[0]}<br>Available slots: %{customdata[2]}<extra></extra>")
    figure.add_bar(y=names, x=branches["bookings"], orientation="h", name="Booked slots",
                   marker_color=MEASURE_COLOURS["Booking utilisation"], width=0.4, customdata=hover,
                   hovertemplate="%{customdata[0]}<br>Booked: %{customdata[1]} of %{customdata[2]} slots"
                                 "<br>Booking utilisation: %{customdata[3]}<extra></extra>")
    charts.style_figure(figure, title="Booked and available slots by branch", height=320)
    figure.update_layout(barmode="overlay")
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    figure.update_xaxes(title_text="Slots in 2025", tickformat=",", rangemode="tozero")
    return figure


def measure_bars(frame: pd.DataFrame, label_column: str, measures, title: str, height: int,
                 extra_hover: str = "") -> go.Figure:
    """Grouped horizontal bars, one colour per utilisation measure, in the frame's row order."""
    labels = list(frame[label_column])
    figure = go.Figure()
    for label, _, column in measures:
        figure.add_bar(y=labels, x=frame[column], orientation="h", name=label,
                       marker_color=MEASURE_COLOURS[label],
                       customdata=[[name, pct(v)] for name, v in zip(labels, frame[column])],
                       hovertemplate="%{customdata[0]}<br>" + label + ": %{customdata[1]}" + extra_hover
                                     + "<extra></extra>")
    charts.style_figure(figure, title=title, height=height)
    figure.update_layout(barmode="group", bargap=0.3, bargroupgap=0.08)
    figure.update_yaxes(autorange="reversed", title_text=None, showgrid=False)
    top = max(frame[column].max() for _, _, column in measures)
    figure.update_xaxes(title_text="% of available slots", ticksuffix="%", range=[0, max(top * 1.12, 10)])
    return figure


def branch_figure(branches: pd.DataFrame) -> go.Figure:
    return measure_bars(branches, "branch_name", MEASURES[:2], "Booking and attended utilisation by branch", 330)


def department_order(departments: pd.DataFrame) -> pd.DataFrame:
    """Departments from highest to lowest booking utilisation (file order breaks ties)."""
    return departments.sort_values("booking_utilisation_pct", ascending=False, kind="stable")


def department_figure(departments: pd.DataFrame) -> go.Figure:
    return measure_bars(department_order(departments), "department_name", MEASURES,
                        "Three utilisation measures by department", 520)


# ------------------------------------------------------------------------------------ heatmap labels
LABEL_CONTRAST_MIN = 4.5          # WCAG AA for normal-size text
LABEL_INKS = ("#FFFFFF", "#000000")


def _rgb(colour: str) -> tuple[int, int, int]:
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def scale_colour(value: float, zmin: float, zmax: float) -> str:
    """The cell colour Plotly draws for ``value``: linear RGB interpolation between SEQUENTIAL_BLUE stops."""
    stops = charts.SEQUENTIAL_BLUE
    position = min(1.0, max(0.0, (value - zmin) / (zmax - zmin)))
    scaled = position * (len(stops) - 1)
    index = min(int(scaled), len(stops) - 2)
    share = scaled - index
    low, high = _rgb(stops[index]), _rgb(stops[index + 1])
    return "#" + "".join(f"{round(a + (b - a) * share):02X}" for a, b in zip(low, high))


def contrast_ratio(first: str, second: str) -> float:
    """WCAG 2 contrast ratio between two #RRGGBB colours."""
    def luminance(colour: str) -> float:
        channels = [c / 255 for c in _rgb(colour)]
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def label_style(value: float, zmin: float, zmax: float) -> dict:
    """Text colour (and, if ever needed, a backing chip) for a cell label, meeting LABEL_CONTRAST_MIN.

    The ink is whichever of white or black contrasts more with the cell's actual colour. Across the whole
    blue scale that is at least 4.58:1. If a future palette fell short, the label gets a dark chip instead.
    """
    cell = scale_colour(value, zmin, zmax)
    ink = max(LABEL_INKS, key=lambda colour: contrast_ratio(colour, cell))
    if contrast_ratio(ink, cell) >= LABEL_CONTRAST_MIN:
        return {"color": ink, "background": cell}
    return {"color": charts.TEXT, "background": charts.PAGE_BG, "chip": True}


def heatmap_top(values) -> int:
    """Top of the colour scale: the next multiple of 10% at or above the highest value (at most 100%).
    The scale always starts at 0%, so colour stays proportional to the value."""
    return min(100, max(10, math.ceil(max(float(v) for v in values) / 10) * 10))


def clinic_figure(clinics: pd.DataFrame) -> go.Figure:
    """Booking utilisation for every branch x department clinic, on a sequential scale from 0%.

    Departments are rows and the four branches columns, with the colour bar below, so each cell label keeps
    enough width on a phone screen and department names read horizontally."""
    branches = list(dict.fromkeys(clinics.sort_values("branch_id", kind="stable")["branch_name"]))
    departments = list(dict.fromkeys(clinics.sort_values("department_id", kind="stable")["department_name"]))
    cells = clinics.set_index(["branch_name", "department_name"])
    if cells.index.duplicated().any() or len(cells) != len(branches) * len(departments):
        raise data.SchemaError("branch_department_matrix.csv must hold exactly one row per branch x department")
    z = [[float(cells.loc[(b, d), "booking_utilisation_pct"]) for b in branches] for d in departments]
    top = heatmap_top(clinics["booking_utilisation_pct"])
    hover = [[[b, d, pct(cells.loc[(b, d), "booking_utilisation_pct"]),
               fmt.format_number(cells.loc[(b, d), "bookings"]), fmt.format_number(cells.loc[(b, d), "available_slots"])]
              for b in branches] for d in departments]
    figure = go.Figure(go.Heatmap(
        z=z, x=branches, y=departments, zmin=0, zmax=top, colorscale=SEQUENTIAL_SCALE, xgap=2, ygap=2,
        customdata=hover,
        # Ticks every 10 points up to the top of the scale, so its end (70%) is labelled, not just 60%: the bar
        # stops short of the chart edge, where Plotly would otherwise hide that last label.
        colorbar=dict(title=dict(text="Booking utilisation", side="top"), ticksuffix="%", thickness=12,
                      tickvals=list(range(0, int(top) + 1, 10)), ticklabeloverflow="allow",
                      orientation="h", x=0, xanchor="left", y=-0.08, yanchor="top", len=0.97),
        hovertemplate="%{customdata[0]} %{customdata[1]}<br>Booking utilisation: %{customdata[2]}"
                      "<br>Booked %{customdata[3]} of %{customdata[4]} slots<extra></extra>"))
    for row, department in enumerate(departments):
        for col, branch in enumerate(branches):
            style = label_style(z[row][col], 0, top)
            figure.add_annotation(x=branch, y=department, text=pct(z[row][col]), showarrow=False,
                                  font=dict(size=12, color=style["color"]),
                                  bgcolor=style["background"] if style.get("chip") else None,
                                  borderpad=2 if style.get("chip") else None)
    charts.style_figure(figure, title="Booking utilisation by clinic (branch × department)", height=460)
    figure.update_layout(margin=dict(b=72))
    figure.update_xaxes(showgrid=False, showline=False, ticks="", title_text=None, side="top")
    figure.update_yaxes(showgrid=False, showline=False, ticks="", title_text=None, autorange="reversed")
    return figure


def doctor_strip_figure(doctors: pd.DataFrame, measure: tuple[str, str, str]) -> go.Figure:
    """One dot per doctor for the chosen measure, grouped by department."""
    label, _, column = measure
    hover = [[r["doctor_name"], r["branch_name"], r["department_name"], pct(r[column]),
              fmt.format_number(r["booked"]), fmt.format_number(r["available_slots"])] for _, r in doctors.iterrows()]
    figure = go.Figure(go.Scatter(
        x=doctors[column], y=doctors["department_name"], mode="markers", name=label,
        marker=dict(size=11, color=MEASURE_COLOURS[label], opacity=0.9, line=dict(width=2, color=charts.CARD_BG)),
        customdata=hover,
        hovertemplate="%{customdata[0]} (%{customdata[1]})<br>%{customdata[2]}<br>" + label
                      + ": %{customdata[3]}<br>Booked %{customdata[4]} of %{customdata[5]} slots<extra></extra>"))
    order = list(dict.fromkeys(doctors.sort_values("department_id", kind="stable")["department_name"]))
    charts.style_figure(figure, title=f"{label} by doctor, grouped by department", height=420)
    figure.update_yaxes(type="category", categoryorder="array", categoryarray=order, autorange="reversed",
                        title_text=None)
    figure.update_xaxes(title_text="% of the doctor's available slots", ticksuffix="%",
                        range=[0, max(float(doctors[column].max()) * 1.1, 10)])
    return figure


def doctor_detail_figure(doctors: pd.DataFrame, department: str) -> go.Figure:
    rows = doctors[doctors["department_name"] == department].sort_values(
        "booking_utilisation_pct", ascending=False, kind="stable").copy()
    rows["label"] = [f"{name} ({branch})" for name, branch in zip(rows["doctor_name"], rows["branch_name"])]
    return measure_bars(rows, "label", MEASURES, f"{department}: three utilisation measures per doctor",
                        150 + 62 * len(rows))


def monthly_figure(monthly: pd.DataFrame) -> go.Figure:
    months = [name[:3] for name in monthly["month_name"]]
    labels = [f"{name} {start[:4]}" for name, start in zip(monthly["month_name"], monthly["month_start"])]
    figure = go.Figure(go.Scatter(
        x=months, y=monthly["booking_utilisation_pct"], mode="lines+markers", name="Booking utilisation",
        line=dict(color=MEASURE_COLOURS["Booking utilisation"]), marker=dict(color=MEASURE_COLOURS["Booking utilisation"]),
        customdata=[[label, pct(u), fmt.format_number(b), fmt.format_number(s)] for label, u, b, s in
                    zip(labels, monthly["booking_utilisation_pct"], monthly["bookings"], monthly["available_slots"])],
        hovertemplate="%{customdata[0]}<br>Booking utilisation: %{customdata[1]}"
                      "<br>Booked %{customdata[2]} of %{customdata[3]} slots<extra></extra>"))
    charts.style_figure(figure, title="Network booking utilisation by month", height=320)
    figure.update_xaxes(type="category", tickangle=0, title_text=None)
    figure.update_yaxes(title_text="% of available slots", ticksuffix="%", range=[0, 100])
    return figure


# ------------------------------------------------------------------------------------ tables
def branch_table(branches: pd.DataFrame) -> pd.DataFrame:
    columns = {"branch_name": "Branch", "bookings": "Bookings", "share_of_bookings_pct": "Share of bookings %",
               "available_slots": "Available slots", "booking_utilisation_pct": "Booking utilisation %",
               "attended_utilisation_pct": "Attended utilisation %"}
    return branches[list(columns)].rename(columns=columns)


def department_table(frames: dict[str, pd.DataFrame]) -> pd.DataFrame:
    merged = department_order(frames["department_utilisation"]).merge(
        frames["department_performance"][["department_id", "standard_duration_min", "avg_consultation_minutes"]],
        on="department_id", how="left", validate="one_to_one")
    columns = {"department_name": "Department", "doctors_with_slots": "Doctors with slots",
               "available_slots": "Available slots", "booked": "Booked", "completed": "Completed",
               "booking_utilisation_pct": "Booking utilisation %", "attended_utilisation_pct": "Attended utilisation %",
               "clinical_time_utilisation_pct": "Clinical-time utilisation %",
               "standard_duration_min": "Standard consultation (min)",
               "avg_consultation_minutes": "Average consultation (min)"}
    return merged[list(columns)].rename(columns=columns)


def clinic_table(clinics: pd.DataFrame) -> pd.DataFrame:
    columns = {"branch_name": "Branch", "department_name": "Department", "bookings": "Bookings",
               "available_slots": "Available slots", "booking_utilisation_pct": "Booking utilisation %"}
    return clinics[list(columns)].rename(columns=columns)


def doctor_table(doctors: pd.DataFrame) -> pd.DataFrame:
    columns = {"doctor_name": "Doctor (synthetic label)", "branch_name": "Branch", "department_name": "Department",
               "working_days": "Working days", "available_slots": "Available slots", "booked": "Booked",
               "completed": "Completed", "booking_utilisation_pct": "Booking utilisation %",
               "attended_utilisation_pct": "Attended utilisation %",
               "clinical_time_utilisation_pct": "Clinical-time utilisation %",
               "rank_in_department_by_booking_utilisation": "Rank in department (booking)"}
    return doctors[list(columns)].rename(columns=columns)


# ------------------------------------------------------------------------------------ page
def render() -> None:
    ui.page_header("Section 2 · Operations & Capacity", "How scheduled doctor capacity was used",
                   "Booked, attended and clinical-time use of the simulated network's doctor slots in 2025, "
                   "compared across branches, departments, clinics and doctors.",
                   meta="January–December 2025 · network level")
    ui.synthetic_notice()
    try:
        frames = load_all()
        k = kpi_map(frames["overall_kpis"])
        clinic_chart = clinic_figure(frames["branch_department_matrix"])
    except (data.DataSourceError, KeyError) as error:
        ui.source_error(error)
        return
    branches, departments = frames["branch_performance"], frames["department_utilisation"]
    doctors, monthly = frames["doctor_utilisation"], frames["monthly_trends"]

    ui.kpi_cards([ui.kpi_card(k[i]["name"], show(k[i]), sub=k[i]["definition"], tooltip=f"{i}: {k[i]['definition']}",
                              icon_name=CONTEXT_ICONS[i])
                  for i in CONTEXT_KPIS], stretch=True)

    ui.heading("Three utilisation measures")
    ui.kpi_cards([
        ui.kpi_card(label, show(k[kpi_id]),
                    sub=f"{k[kpi_id]['definition']}. {MEASURE_NOTES[kpi_id].format(k19=show(k['K19']))}",
                    tooltip=f"{kpi_id}: {k[kpi_id]['definition']}", accent=MEASURE_COLOURS[label])
        for label, kpi_id, _ in MEASURES], stretch=True)
    ui.caption("All three share the same denominator, the available scheduled slots. Booking and attended "
               "utilisation do not depend on the 30-minute slot assumption; clinical-time utilisation does.")

    left, right = st.columns([3, 2], gap="medium")
    with left:
        ui.takeaways("What the 2025 capacity figures show", takeaway_points(k, frames), icon_name="spark")
    with right:
        ui.takeaways("How to read these figures", READING_NOTES)

    ui.heading("Branches")
    capacity, branch = capacity_figure(branches), branch_figure(branches)
    charts.match_heights(capacity, branch)
    left, right = st.columns(2, gap="medium")
    with left:
        ui.chart_panel(capacity, "ops_capacity",
                       note="The grey bar is each branch's available slots; the blue bar inside it is the slots that "
                            "were booked, with any status.")
    with right:
        ui.chart_panel(branch, "ops_branch",
                       note="The branch output holds booking and attended utilisation only, so clinical-time "
                            "utilisation is shown for departments and doctors.")
    with st.expander("Branch figures (table view)"):
        st.dataframe(branch_table(branches), hide_index=True, width="stretch")

    ui.heading("Departments")
    ui.chart_panel(department_figure(departments), "ops_department", note=clinical_time_caption(frames))
    with st.expander("Department figures (table view)"):
        st.dataframe(department_table(frames), hide_index=True, width="stretch")

    ui.heading("Clinics")
    ui.chart_panel(clinic_chart, "ops_clinics",
                   note=f"A clinic is one department at one branch. Colour runs from 0% to "
                        f"{heatmap_top(frames['branch_department_matrix']['booking_utilisation_pct'])}% of available "
                        "slots booked; the clinic output holds booking utilisation only.")
    with st.expander("Clinic figures (table view)"):
        st.dataframe(clinic_table(frames["branch_department_matrix"]), hide_index=True, width="stretch")

    ui.heading("Doctors")
    labels = [label for label, _, _ in MEASURES]
    with ui.panel("ops_doctors_panel"):
        chosen = st.radio("Utilisation measure", labels, horizontal=True, key="ops_measure")
        ui.chart_panel(doctor_strip_figure(doctors, MEASURES[labels.index(chosen)]), "ops_doctors", in_panel=False,
                       note="Each dot is one doctor; dots that overlap have nearly equal values, and the table view "
                            "lists every doctor. Doctor names are synthetic labels, not real people, and these "
                            "figures describe how each simulated schedule was used, not how well anyone works.")
    ui.spacer()
    names = list(dict.fromkeys(doctors.sort_values("department_id", kind="stable")["department_name"]))
    with ui.panel("ops_doctor_detail_panel"):
        department = st.selectbox("Department", names, key="ops_department_pick")
        ui.chart_panel(doctor_detail_figure(doctors, department), "ops_doctor_detail", in_panel=False)
    with st.expander("Doctor figures (table view)"):
        st.dataframe(doctor_table(doctors), hide_index=True, width="stretch")

    ui.heading("Monthly")
    ui.chart_panel(monthly_figure(monthly), "ops_monthly", note=monthly_caption(monthly))

    ui.footer(f"{data.SYNTHETIC_NOTE} Sources: {', '.join(SOURCES)} (Module 7 SQL outputs). "
              "Module 6 optimisation outputs are not used.")

if __name__ == "__main__":
    render()
