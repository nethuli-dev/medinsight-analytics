"""Operations & Capacity page tests (src/dashboard/views/operations_capacity.py, Phase 4B-2).

Run from the project root:
    python -m unittest discover -s tests -p test_dashboard_operations_capacity.py -v

The committed CSVs are read here independently (standard library csv and Decimal), not through the
dashboard's loader, and every figure on the page is checked against them:
  1 the page renders with the synthetic-data notice, its sources and its methodological safeguards
  2 the seven capacity KPIs are shown at their stored values with their stored definitions
  3 the takeaway sentences quote the true lowest and highest branch, department, clinic and doctor
  4 a number audit: every number in the page text traces back to a source value
  5 the seven charts sent to the browser hold exactly the source columns, including after the
    measure and department controls are changed
  6 missing files, blank or non-numeric values and invalid schemas stop the page with an error
  7 only the seven registered Module 7 outputs are read; Module 6 optimisation outputs cannot enter
Read-only: the committed reports are never written; damaged copies are made in temporary folders.
"""

from __future__ import annotations

import base64
import csv
import html
import json
import math
import re
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from helpers import PROJECT_ROOT

from dashboard import charts, data, ui  # noqa: E402
from dashboard.views import operations_capacity as oc  # noqa: E402

APP = PROJECT_ROOT / "src" / "dashboard" / "app.py"
PAGE = "views/operations_capacity.py"
SQL = PROJECT_ROOT / "reports" / "sql"
FILES = {key: SQL / f"{key}.csv" for key in oc.SOURCE_KEYS}

# Numbers in the page's fixed wording, not in any figure: "Section 2", "Module 1/6/7", "30-minute slot",
# "2025", "0%" (start of the colour scale).
STATIC_NUMBERS = {Decimal(n) for n in ("0", "1", "2", "6", "7", "30", "2025")}
NUMBER = re.compile(r"(?<![A-Za-z_\d.])-?\d[\d,]*(?:\.\d+)?")
CAPACITY_KPIS = ("K15", "K10", "K11", "K19", "K16", "K17", "K18")
MEASURE_COLUMNS = {"Booking utilisation": "booking_utilisation_pct", "Attended utilisation": "attended_utilisation_pct",
                   "Clinical-time utilisation": "clinical_time_utilisation_pct"}


# ------------------------------------------------------------------------------------ helpers
def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def floats(rows, column) -> list[float]:
    return [float(row[column]) for row in rows]


def pct(text: str) -> str:
    """Independent display of a stored percentage: two decimals, no rescaling."""
    return f"{Decimal(text):.2f}%"


def count(text: str) -> str:
    return f"{int(Decimal(text)):,}"


def kpi_display(row: dict[str, str]) -> str:
    value, unit = Decimal(row["value"]), row["unit"]
    whole = value == value.to_integral_value()
    if unit == "%":
        return f"{value:.2f}%"
    if unit == "days":
        return f"{int(value)} days" if whole else f"{value:.2f} days"
    if unit == "count":
        return f"{int(value):,}" if whole else f"{value:,.2f}"
    raise AssertionError(f"unexpected unit {unit}")


def lowest(rows, column):
    return min(rows, key=lambda r: Decimal(r[column]))  # min/max keep the first row on a tie, like idxmin


def highest(rows, column):
    return max(rows, key=lambda r: Decimal(r[column]))


def decode(values) -> list:
    """Decode a Plotly JSON array, including Plotly 7's base64 typed arrays."""
    if isinstance(values, dict) and "bdata" in values:
        array = np.frombuffer(base64.b64decode(values["bdata"]), dtype=np.dtype(values["dtype"]))
        return array.reshape(values["shape"]).tolist() if "shape" in values else array.tolist()
    return list(values)


def wcag_contrast(first: str, second: str) -> float:
    """Independent WCAG 2 contrast ratio (relative luminance of sRGB)."""
    def luminance(colour):
        values = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        values = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in values]
        return 0.2126 * values[0] + 0.7152 * values[1] + 0.0722 * values[2]
    a, b = sorted((luminance(first), luminance(second)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def plotly_cell_colour(value: float, zmin: float, zmax: float) -> str:
    """Independent model of the colour Plotly draws: evenly spaced stops, linear RGB blend, clamped."""
    stops = [[int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in charts.SEQUENTIAL_BLUE]
    t = min(1.0, max(0.0, (value - zmin) / (zmax - zmin))) * (len(stops) - 1)
    i = min(int(t), len(stops) - 2)
    return "#" + "".join(f"{round(a + (b - a) * (t - i)):02X}" for a, b in zip(stops[i], stops[i + 1]))


def run_page(reports_dir: Path | None = None):
    from streamlit.testing.v1 import AppTest
    previous = data.REPORTS_DIR
    if reports_dir is not None:
        data.REPORTS_DIR = reports_dir
    try:
        app = AppTest.from_file(str(APP), default_timeout=60).run()
        app.switch_page(PAGE).run()
    finally:
        data.REPORTS_DIR = previous
    return app


def page_text(app) -> str:
    blocks = [m.value for m in app.markdown if "<style>" not in m.value]
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", " ".join(blocks))))


def figures(app) -> dict[str, dict]:
    """Every chart on the page, keyed by its title."""
    result = {}
    for chart in app.get("plotly_chart"):
        spec = json.loads(chart.proto.spec)
        result[spec["layout"]["title"]["text"].replace("<br>", " ")] = spec   # long titles wrap
    return result


def copy_reports(folder: Path) -> Path:
    shutil.copytree(SQL, folder / "sql")
    return folder


def rewrite(path: Path, change) -> None:
    """Apply ``change`` to the rows of a copied CSV and write it back (copies only, never the originals)."""
    assert not path.resolve().is_relative_to(SQL.resolve()), "refusing to modify a committed report"
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fields, rows = list(reader.fieldnames), list(reader)
    fields, rows = change(fields, rows)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


# ------------------------------------------------------------------------------------ page tests
class OperationsCapacityPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = run_page()
        cls.text = page_text(cls.app)
        cls.cards = " ".join(m.value for m in cls.app.markdown if "mi-kpi" in m.value)
        cls.figs = figures(cls.app)
        cls.rows = {key: read_rows(path) for key, path in FILES.items()}
        cls.kpis = {row["kpi_id"]: row for row in cls.rows["overall_kpis"]}

    # ---------------------------------------------------------------- 1 rendering and safeguards
    def test_renders_without_errors(self):
        self.assertEqual([e.message for e in self.app.exception], [])
        self.assertEqual([e.value for e in self.app.error], [])
        self.assertIn("How scheduled doctor capacity was used", self.text)
        self.assertEqual(len(self.figs), 7)

    def test_synthetic_notice_and_sources_are_shown(self):
        self.assertIn("Synthetic data.", self.text)
        self.assertIn("not live data", self.text)
        self.assertIn(data.SYNTHETIC_NOTE, self.text)
        for path in oc.SOURCES:
            self.assertIn(path, self.text)

    def test_methodological_safeguards_are_stated(self):
        for phrase in (
                "the 30-minute slot is an assumption",
                "Booking and attended utilisation do not depend on the 30-minute slot assumption",
                "does not by itself show inefficiency",
                "not causes",
                "do not measure any doctor's performance",
                "Module 6 optimisation scenarios are experimental and are not shown",
                "nothing here is a validated staffing or scheduling recommendation",
                "Doctor names are synthetic labels, not real people",
                "Module 6 optimisation outputs are not used",
                "small monthly movements should not be read as trends"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_no_wording_presents_utilisation_as_proven_inefficiency(self):
        lowered = self.text.lower()
        for phrase in ("wasted", "waste of", "underperform", "inefficient", "should cut", "recommend reducing"):
            with self.subTest(phrase=phrase):
                self.assertNotIn(phrase, lowered)

    # ---------------------------------------------------------------- 2 KPI cards
    def test_capacity_kpis_show_stored_values_names_and_definitions(self):
        for kpi_id in CAPACITY_KPIS:
            row = self.kpis[kpi_id]
            with self.subTest(kpi=kpi_id):
                self.assertIn(f'<div class="mi-kpi-value">{html.escape(kpi_display(row))}</div>', self.cards)
                self.assertIn(html.escape(row["kpi"]), self.cards)
                self.assertIn(row["definition"], self.text)

    def test_measure_cards_carry_the_series_colour(self):
        for label, kpi_id, _ in oc.MEASURES:
            self.assertIn(f'title="{kpi_id}: {html.escape(self.kpis[kpi_id]["definition"])}" '
                          f'style="border-top-color: {oc.MEASURE_COLOURS[label]}"', self.cards)

    def test_attended_card_quotes_k19(self):
        self.assertIn(f"(K19: {kpi_display(self.kpis['K19'])}) are left out", self.text)

    # ---------------------------------------------------------------- 3 sentences
    def test_takeaways_quote_true_extremes(self):
        b, d = self.rows["branch_performance"], self.rows["department_utilisation"]
        c, doc = self.rows["branch_department_matrix"], self.rows["doctor_utilisation"]
        col = "booking_utilisation_pct"
        busiest = highest(b, "bookings")
        expected = [
            f"By branch, booking utilisation ranged from {pct(lowest(b, col)[col])} ({lowest(b, col)['branch_name']}) "
            f"to {pct(highest(b, col)[col])} ({highest(b, col)['branch_name']}).",
            f"{busiest['branch_name']} handled {pct(busiest['share_of_bookings_pct'])} of bookings, with "
            f"{count(busiest['available_slots'])} of the {kpi_display(self.kpis['K15'])} available slots.",
            f"By department, it ranged from {pct(lowest(d, col)[col])} ({lowest(d, col)['department_name']}) to "
            f"{pct(highest(d, col)[col])} ({highest(d, col)['department_name']}).",
            f"Clinics ranged from {pct(lowest(c, col)[col])} ({lowest(c, col)['branch_name']} "
            f"{lowest(c, col)['department_name']}) to {pct(highest(c, col)[col])} ({highest(c, col)['branch_name']} "
            f"{highest(c, col)['department_name']})",
            f"the {len(doc)} doctors from {pct(lowest(doc, col)[col])} to {pct(highest(doc, col)[col])}.",
            f"{kpi_display(self.kpis['K16'])} of available doctor slots were booked and "
            f"{kpi_display(self.kpis['K17'])} were used for completed visits.",
        ]
        for sentence in expected:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, self.text)

    def test_clinical_time_caption_uses_stored_durations(self):
        durations = {r["department_id"]: Decimal(r["standard_duration_min"]) for r in self.rows["department_performance"]}
        util = self.rows["department_utilisation"]
        for row in util:
            if durations[row["department_id"]] == 30:
                self.assertIn(f"{row['department_name']} {pct(row['clinical_time_utilisation_pct'])} against "
                              f"{pct(row['attended_utilisation_pct'])}", self.text)
        short = min(util, key=lambda r: durations[r["department_id"]])
        self.assertIn(f"{short['department_name']}, with a {int(durations[short['department_id']])}-minute standard "
                      f"consultation, has {pct(short['clinical_time_utilisation_pct'])} against "
                      f"{pct(short['attended_utilisation_pct'])} attended", self.text)

    def test_monthly_caption_quotes_true_extremes(self):
        m, col = self.rows["monthly_trends"], "booking_utilisation_pct"
        self.assertIn(f"ranged from {pct(lowest(m, col)[col])} ({lowest(m, col)['month_name']}) to "
                      f"{pct(highest(m, col)[col])} ({highest(m, col)['month_name']})", self.text)

    # ---------------------------------------------------------------- 4 number audit
    def test_every_number_on_the_page_comes_from_a_source(self):
        allowed = set(STATIC_NUMBERS)
        for rows in self.rows.values():
            for row in rows:
                for cell in row.values():
                    try:
                        allowed.add(Decimal(cell))
                    except ArithmeticError:
                        allowed.update(Decimal(t.replace(",", "")) for t in NUMBER.findall(cell))
        allowed.add(Decimal(len(self.rows["doctor_utilisation"])))
        top = max(Decimal(r["booking_utilisation_pct"]) for r in self.rows["branch_department_matrix"])
        allowed.add(Decimal(math.ceil(top / 10) * 10))  # top of the clinic colour scale
        found = NUMBER.findall(self.text)
        self.assertGreater(len(found), 40)
        unexplained = [t for t in found if Decimal(t.replace(",", "")) not in allowed]
        self.assertEqual(unexplained, [])

    # ---------------------------------------------------------------- 5 charts
    def test_capacity_chart_matches_branch_slots_and_bookings(self):
        fig, b = self.figs["Booked and available slots by branch"], self.rows["branch_performance"]
        slots, booked = fig["data"]
        self.assertEqual((slots["name"], booked["name"]), ("Available slots", "Booked slots"))
        self.assertEqual(decode(slots["y"]), [r["branch_name"] for r in b])
        self.assertEqual(decode(slots["x"]), floats(b, "available_slots"))
        self.assertEqual(decode(booked["x"]), floats(b, "bookings"))
        self.assertEqual(fig["layout"]["barmode"], "overlay")

    def test_branch_chart_has_booking_and_attended_only(self):
        fig, b = self.figs["Booking and attended utilisation by branch"], self.rows["branch_performance"]
        self.assertEqual([t["name"] for t in fig["data"]], ["Booking utilisation", "Attended utilisation"])
        for trace in fig["data"]:
            self.assertEqual(decode(trace["y"]), [r["branch_name"] for r in b])
            self.assertEqual(decode(trace["x"]), floats(b, MEASURE_COLUMNS[trace["name"]]))

    def test_department_chart_holds_three_measures_sorted_by_booking(self):
        fig = self.figs["Three utilisation measures by department"]
        ordered = sorted(self.rows["department_utilisation"], key=lambda r: -Decimal(r["booking_utilisation_pct"]))
        self.assertEqual([t["name"] for t in fig["data"]], list(MEASURE_COLUMNS))
        for trace in fig["data"]:
            with self.subTest(measure=trace["name"]):
                self.assertEqual(decode(trace["y"]), [r["department_name"] for r in ordered])
                self.assertEqual(decode(trace["x"]), floats(ordered, MEASURE_COLUMNS[trace["name"]]))
                self.assertEqual(trace["marker"]["color"], oc.MEASURE_COLOURS[trace["name"]])

    def test_clinic_heatmap_matches_the_matrix(self):
        fig = self.figs["Booking utilisation by clinic (branch × department)"]
        heat = fig["data"][0]
        rows = self.rows["branch_department_matrix"]
        branches = list(dict.fromkeys(r["branch_name"] for r in sorted(rows, key=lambda r: r["branch_id"])))
        departments = list(dict.fromkeys(r["department_name"] for r in sorted(rows, key=lambda r: r["department_id"])))
        cell = {(r["branch_name"], r["department_name"]): r for r in rows}
        # Departments are rows and branches columns (transposed in the final review for narrow screens).
        self.assertEqual(decode(heat["y"]), departments)
        self.assertEqual(decode(heat["x"]), branches)
        self.assertEqual(decode(heat["z"]), [[float(cell[(b, d)]["booking_utilisation_pct"]) for b in branches]
                                             for d in departments])
        top = max(Decimal(r["booking_utilisation_pct"]) for r in rows)
        self.assertEqual((heat["zmin"], heat["zmax"]), (0, math.ceil(top / 10) * 10))
        labels = {(a["x"], a["y"]): a["text"] for a in fig["layout"]["annotations"]}
        self.assertEqual(labels, {(b, d): pct(cell[(b, d)]["booking_utilisation_pct"]) for b, d in cell})

    def test_every_heatmap_label_meets_4_5_to_1_contrast(self):
        fig = self.figs["Booking utilisation by clinic (branch × department)"]
        heat = fig["data"][0]
        cell = {(r["branch_name"], r["department_name"]): float(r["booking_utilisation_pct"])
                for r in self.rows["branch_department_matrix"]}
        annotations = fig["layout"]["annotations"]
        self.assertEqual(len(annotations), len(cell))
        for a in annotations:
            with self.subTest(clinic=(a["x"], a["y"])):
                background = a.get("bgcolor") or plotly_cell_colour(cell[(a["x"], a["y"])], heat["zmin"], heat["zmax"])
                self.assertGreaterEqual(wcag_contrast(a["font"]["color"], background), 4.5)

    def test_clinic_hover_quotes_bookings_and_slots(self):
        heat = self.figs["Booking utilisation by clinic (branch × department)"]["data"][0]
        hover = {(h[0], h[1]): h[2:] for row in heat["customdata"] for h in row}
        for r in self.rows["branch_department_matrix"]:
            self.assertEqual(hover[(r["branch_name"], r["department_name"])],
                             [pct(r["booking_utilisation_pct"]), count(r["bookings"]), count(r["available_slots"])])

    def test_doctor_strip_defaults_to_booking_utilisation(self):
        fig, doctors = self.figs["Booking utilisation by doctor, grouped by department"], self.rows["doctor_utilisation"]
        trace = fig["data"][0]
        self.assertEqual(decode(trace["x"]), floats(doctors, "booking_utilisation_pct"))
        self.assertEqual(decode(trace["y"]), [r["department_name"] for r in doctors])
        self.assertEqual([h[0] for h in trace["customdata"]], [r["doctor_name"] for r in doctors])

    def test_doctor_detail_defaults_to_the_first_department(self):
        doctors = self.rows["doctor_utilisation"]
        first = min(doctors, key=lambda r: r["department_id"])["department_name"]
        self.assert_detail(self.figs, first)

    def assert_detail(self, figs, department):
        fig = figs[f"{department}: three utilisation measures per doctor"]
        rows = sorted((r for r in self.rows["doctor_utilisation"] if r["department_name"] == department),
                      key=lambda r: -Decimal(r["booking_utilisation_pct"]))
        for trace in fig["data"]:
            with self.subTest(department=department, measure=trace["name"]):
                self.assertEqual(decode(trace["y"]), [f"{r['doctor_name']} ({r['branch_name']})" for r in rows])
                self.assertEqual(decode(trace["x"]), floats(rows, MEASURE_COLUMNS[trace["name"]]))

    def test_monthly_chart_matches_monthly_booking_utilisation(self):
        trace = self.figs["Network booking utilisation by month"]["data"][0]
        monthly = self.rows["monthly_trends"]
        self.assertEqual(decode(trace["x"]), [r["month_name"][:3] for r in monthly])
        self.assertEqual(decode(trace["y"]), floats(monthly, "booking_utilisation_pct"))
        self.assertEqual(trace["customdata"][0][0], f"{monthly[0]['month_name']} {monthly[0]['month_start'][:4]}")

    def test_controls_redraw_from_the_chosen_column(self):
        app = run_page()
        app.radio(key="ops_measure").set_value("Clinical-time utilisation").run()
        app.selectbox(key="ops_department_pick").set_value("ENT").run()
        self.assertEqual([e.message for e in app.exception], [])
        figs = figures(app)
        trace = figs["Clinical-time utilisation by doctor, grouped by department"]["data"][0]
        self.assertEqual(decode(trace["x"]), floats(self.rows["doctor_utilisation"], "clinical_time_utilisation_pct"))
        self.assertEqual(trace["marker"]["color"], oc.MEASURE_COLOURS["Clinical-time utilisation"])
        self.assert_detail(figs, "ENT")

    # ---------------------------------------------------------------- tables
    def test_table_views_hold_the_stored_values(self):
        branch, department, clinic, doctor = (frame.value for frame in self.app.dataframe)
        b = self.rows["branch_performance"]
        self.assertEqual(list(branch["Branch"]), [r["branch_name"] for r in b])
        self.assertEqual(list(branch["Attended utilisation %"]), floats(b, "attended_utilisation_pct"))
        d = {r["department_name"]: r for r in self.rows["department_utilisation"]}
        perf = {r["department_name"]: r for r in self.rows["department_performance"]}
        for _, row in department.iterrows():
            self.assertEqual(row["Clinical-time utilisation %"], float(d[row["Department"]]["clinical_time_utilisation_pct"]))
            self.assertEqual(row["Standard consultation (min)"], float(perf[row["Department"]]["standard_duration_min"]))
        self.assertEqual(len(clinic), len(self.rows["branch_department_matrix"]))
        self.assertEqual(list(doctor["Doctor (synthetic label)"]), [r["doctor_name"] for r in self.rows["doctor_utilisation"]])
        self.assertEqual(list(doctor["Clinical-time utilisation %"]),
                         floats(self.rows["doctor_utilisation"], "clinical_time_utilisation_pct"))


# ------------------------------------------------------------------------------------ failure handling
class OperationsCapacityFailureTests(unittest.TestCase):
    def assert_stopped(self, app, *fragments):
        self.assertEqual([e.message for e in app.exception], [])
        self.assertEqual(len(app.error), 1)
        for fragment in fragments:
            self.assertIn(fragment, app.error[0].value)
        self.assertEqual(len(app.get("plotly_chart")), 0)
        self.assertEqual(len(app.dataframe), 0)
        self.assertIn("Synthetic data.", page_text(app))

    def test_each_missing_report_stops_the_page(self):
        for key in oc.SOURCE_KEYS:
            with self.subTest(source=key), tempfile.TemporaryDirectory() as folder:
                root = copy_reports(Path(folder))
                (root / "sql" / f"{key}.csv").unlink()
                self.assert_stopped(run_page(root), f"{key}.csv")

    def test_blank_value_stops_the_page(self):
        with tempfile.TemporaryDirectory() as folder:
            root = copy_reports(Path(folder))
            rewrite(root / "sql" / "branch_performance.csv",
                    lambda f, rows: (f, [dict(r, booking_utilisation_pct="" if i == 2 else r["booking_utilisation_pct"])
                                         for i, r in enumerate(rows)]))
            self.assert_stopped(run_page(root), "branch_performance.csv", "booking_utilisation_pct", "data row 3")

    def test_non_numeric_value_stops_the_page(self):
        with tempfile.TemporaryDirectory() as folder:
            root = copy_reports(Path(folder))
            rewrite(root / "sql" / "doctor_utilisation.csv",
                    lambda f, rows: (f, [dict(r, clinical_time_utilisation_pct="n/a" if i == 0
                                              else r["clinical_time_utilisation_pct"]) for i, r in enumerate(rows)]))
            self.assert_stopped(run_page(root), "doctor_utilisation.csv", "clinical_time_utilisation_pct")

    def test_missing_column_stops_the_page(self):
        with tempfile.TemporaryDirectory() as folder:
            root = copy_reports(Path(folder))
            rewrite(root / "sql" / "department_utilisation.csv",
                    lambda f, rows: ([c for c in f if c != "clinical_time_utilisation_pct"], rows))
            self.assert_stopped(run_page(root), "department_utilisation.csv", "clinical_time_utilisation_pct")

    def test_duplicate_clinic_stops_the_page(self):
        with tempfile.TemporaryDirectory() as folder:
            root = copy_reports(Path(folder))
            rewrite(root / "sql" / "branch_department_matrix.csv", lambda f, rows: (f, rows + rows[:1]))
            self.assert_stopped(run_page(root), "one row per branch x department")

    def test_missing_kpi_stops_the_page(self):
        with tempfile.TemporaryDirectory() as folder:
            root = copy_reports(Path(folder))
            rewrite(root / "sql" / "overall_kpis.csv", lambda f, rows: (f, [r for r in rows if r["kpi_id"] != "K18"]))
            self.assert_stopped(run_page(root), "K18")


# ------------------------------------------------------------------------------------ data boundary
class OperationsCapacitySourceTests(unittest.TestCase):
    def test_page_reads_exactly_its_seven_module7_sources(self):
        loaded = []
        original = data.load

        def recording_load(key, *args, **kwargs):
            loaded.append(key)
            return original(key, *args, **kwargs)

        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(APP), default_timeout=60).run()
        data.load = recording_load
        try:
            app.switch_page(PAGE).run()
        finally:
            data.load = original
        self.assertEqual([e.message for e in app.exception], [])
        # The app shell's sidebar also reads its own source on every page (data.SHELL_SOURCE_KEYS).
        self.assertEqual(sorted(set(loaded)), sorted(set(oc.SOURCE_KEYS) | set(data.SHELL_SOURCE_KEYS)))
        for key in loaded:
            self.assertTrue(data.SOURCES[key].path.startswith("sql/"), key)

    def test_sources_listed_on_the_page_match_the_registry(self):
        self.assertEqual(oc.SOURCES, tuple(f"reports/{data.SOURCES[k].path}" for k in oc.SOURCE_KEYS))
        self.assertTrue(all("optimization" not in path for path in oc.SOURCES))

    def test_optimisation_outputs_cannot_be_read(self):
        self.assertFalse(any(spec.path.startswith("optimization/") for spec in data.SOURCES.values()))
        for path in ("optimization/scenario_results.csv", "sql/../optimization/x.csv"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                data.resolve_report_path(path)

    def test_optimisation_files_in_the_reports_folder_are_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            root = copy_reports(Path(folder))
            (root / "optimization").mkdir()
            (root / "optimization" / "department_utilisation.csv").write_text("planted,999.99\n", encoding="utf-8")
            app = run_page(root)
        text = page_text(app)
        self.assertEqual([e.message for e in app.exception], [])
        self.assertNotIn("999.99", text)
        self.assertNotIn("planted", text)


# ------------------------------------------------------------------------------------ logic and formatting
def frame(rows: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(rows)


class OperationsCapacityLogicTests(unittest.TestCase):
    def test_extremes_keep_the_first_row_on_a_tie(self):
        table = frame([{"name": "A", "v": 2.0}, {"name": "B", "v": 1.0}, {"name": "C", "v": 1.0}, {"name": "D", "v": 2.0}])
        low, high = oc.extremes(table, "v")
        self.assertEqual((low["name"], high["name"]), ("B", "A"))

    def test_department_order_is_descending_and_stable(self):
        table = frame([{"department_name": n, "booking_utilisation_pct": v} for n, v in
                       (("A", 30.0), ("B", 50.0), ("C", 30.0), ("D", 40.0))])
        self.assertEqual(list(oc.department_order(table)["department_name"]), ["B", "D", "A", "C"])

    def test_heatmap_top_starts_scale_at_zero_and_rounds_up(self):
        self.assertEqual(oc.heatmap_top([22.14, 68.67]), 70)
        self.assertEqual(oc.heatmap_top([70.0]), 70)
        self.assertEqual(oc.heatmap_top([70.01]), 80)
        self.assertEqual(oc.heatmap_top([0.5]), 10)
        self.assertEqual(oc.heatmap_top([99.9]), 100)

    def test_contrast_ratio_matches_known_wcag_values(self):
        self.assertAlmostEqual(oc.contrast_ratio("#FFFFFF", "#000000"), 21.0, places=6)
        self.assertAlmostEqual(oc.contrast_ratio("#338CED", "#338CED"), 1.0, places=6)
        self.assertAlmostEqual(oc.contrast_ratio(charts.TEXT, charts.PAGE_BG), wcag_contrast(charts.TEXT, charts.PAGE_BG))

    def test_scale_colour_follows_the_sequential_stops(self):
        stops = charts.SEQUENTIAL_BLUE
        self.assertEqual(oc.scale_colour(0, 0, 70), stops[0])
        self.assertEqual(oc.scale_colour(70, 0, 70), stops[-1])
        self.assertEqual(oc.scale_colour(7, 0, 70), stops[1])       # exactly on the second stop
        self.assertEqual(oc.scale_colour(-5, 0, 70), stops[0])      # clamped like Plotly
        self.assertEqual(oc.scale_colour(3.5, 0, 70), plotly_cell_colour(3.5, 0, 70))

    def test_every_position_on_the_scale_gets_a_label_of_at_least_4_5_to_1(self):
        worst = min(wcag_contrast(oc.label_style(k / 10, 0, 100)["color"], plotly_cell_colour(k / 10, 0, 100))
                    for k in range(0, 1001))
        self.assertGreaterEqual(worst, 4.5)
        self.assertFalse(any(oc.label_style(k / 10, 0, 100).get("chip") for k in range(0, 1001)))

    def test_label_falls_back_to_a_chip_when_no_ink_is_readable(self):
        from unittest import mock
        with mock.patch.object(oc, "LABEL_INKS", ("#808080",)):
            style = oc.label_style(35, 0, 70)
        self.assertTrue(style["chip"])
        self.assertGreaterEqual(wcag_contrast(style["color"], style["background"]), 4.5)

    def test_measure_colours_follow_the_fixed_categorical_order(self):
        self.assertEqual(list(oc.MEASURE_COLOURS.values()), list(charts.CATEGORICAL[:3]))
        self.assertEqual(list(oc.MEASURE_COLOURS), [label for label, _, _ in oc.MEASURES])

    def test_pct_keeps_two_decimals_without_rescaling(self):
        self.assertEqual(oc.pct(45.74), "45.74%")
        self.assertEqual(oc.pct(0.5), "0.50%")
        self.assertEqual(oc.pct(float("nan")), "\u2014")

    def test_clinical_time_caption_without_30_minute_departments(self):
        frames = {
            "department_utilisation": frame([
                {"department_id": "D1", "department_name": "One", "clinical_time_utilisation_pct": 10.0,
                 "attended_utilisation_pct": 20.0},
                {"department_id": "D2", "department_name": "Two", "clinical_time_utilisation_pct": 15.0,
                 "attended_utilisation_pct": 25.0}]),
            "department_performance": frame([{"department_id": "D1", "standard_duration_min": 15},
                                             {"department_id": "D2", "standard_duration_min": 20}]),
        }
        text = oc.clinical_time_caption(frames)
        self.assertNotIn("compare it with attended", text)
        self.assertIn("One, with a 15-minute standard consultation, has 10.00% against 20.00% attended", text)

    def test_clinical_time_caption_when_all_departments_use_30_minutes(self):
        frames = {
            "department_utilisation": frame([{"department_id": "D1", "department_name": "One",
                                              "clinical_time_utilisation_pct": 40.0, "attended_utilisation_pct": 41.0}]),
            "department_performance": frame([{"department_id": "D1", "standard_duration_min": 30}]),
        }
        text = oc.clinical_time_caption(frames)
        self.assertIn("One 40.00% against 41.00%", text)
        self.assertNotIn("Where consultations are shorter", text)


class FoundationAdditionTests(unittest.TestCase):
    def test_require_numeric_accepts_complete_columns(self):
        table = frame([{"a": 1.5, "b": "x"}, {"a": 2, "b": "y"}])
        self.assertIs(data.require_numeric(table, ["a"], "t.csv"), table)

    def test_require_numeric_rejects_blank_text_and_missing_columns(self):
        cases = ([{"a": 1.0}, {"a": float("nan")}], [{"a": "1"}, {"a": "n/a"}])
        for rows in cases:
            with self.subTest(rows=rows), self.assertRaisesRegex(data.SchemaError, r"t\.csv .*'a' .*data row 2"):
                data.require_numeric(frame(rows), ["a"], "t.csv")
        with self.assertRaisesRegex(data.SchemaError, "missing expected column 'z'"):
            data.require_numeric(frame([{"a": 1}]), ["z"], "t.csv")

    def test_kpi_card_accent_is_validated_and_text_escaped(self):
        card = ui.kpi_card("<b>", "1", accent="#338CED")
        self.assertIn('style="border-top-color: #338CED"', card)
        self.assertIn("&lt;b&gt;", card)
        self.assertNotIn("style=", ui.kpi_card("a", "1"))
        for bad in ("red", "#12345", '#123456" onclick="x', "338CED0"):
            with self.subTest(accent=bad), self.assertRaises(ValueError):
                ui.kpi_card("a", "1", accent=bad)

    def test_kpi_cards_stretch_is_opt_in(self):
        from unittest import mock
        with mock.patch.object(ui, "html") as render:
            ui.kpi_cards(["x"])
            ui.kpi_cards(["x"], stretch=True)
        self.assertEqual(render.call_args_list[0].args[0], '<div class="mi-kpis">x</div>')
        self.assertEqual(render.call_args_list[1].args[0], '<div class="mi-kpis mi-stretch">x</div>')


if __name__ == "__main__":
    unittest.main()
