"""Executive Summary page tests (src/dashboard/views/executive_summary.py, Phase 4B-1).

Run from the project root:
    python -m unittest discover -s tests -p test_dashboard_executive_summary.py -v

Every number on the page is checked against the committed CSVs, which are read here independently
(standard library csv and Decimal) rather than through the dashboard's loader:
  1 the page renders, with the synthetic-data notice and no errors
  2 all 28 KPIs are shown once, with their stored definitions, at their stored precision
  3 a number audit: every number in the page text traces back to a source value
  4 the monthly sentences quote the true minimum and maximum months
  5 the four charts sent to the browser contain exactly the source values
  6 a missing report shows an error instead of figures
Read-only: the committed reports are never written.
"""

from __future__ import annotations

import base64
import csv
import html
import json
import re
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

import numpy as np

from helpers import PROJECT_ROOT

from dashboard import data, formatting as fmt  # noqa: E402
from dashboard.views import executive_summary as es  # noqa: E402

APP = PROJECT_ROOT / "src" / "dashboard" / "app.py"
PAGE = "views/executive_summary.py"
KPI_CSV = PROJECT_ROOT / "reports" / "sql" / "overall_kpis.csv"
MONTHLY_CSV = PROJECT_ROOT / "reports" / "sql" / "monthly_trends.csv"

# Numbers that appear in the page's own fixed wording, not in any figure:
# "Section 1", "Module 1/4/7", "3-month moving average", "2025".
STATIC_NUMBERS = {Decimal(n) for n in ("1", "3", "4", "7", "2025")}
NUMBER = re.compile(r"(?<![A-Za-z_\d.])-?\d[\d,]*(?:\.\d+)?")


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def to_decimal(token: str) -> Decimal:
    return Decimal(token.replace(",", ""))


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
    """The visible text of every markdown block except the stylesheet, with tags removed."""
    blocks = [m.value for m in app.markdown if "<style>" not in m.value]
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", " ".join(blocks))))


def decode(values) -> list:
    """Decode a Plotly JSON array, including Plotly 7's base64 typed arrays."""
    if isinstance(values, dict) and "bdata" in values:
        array = np.frombuffer(base64.b64decode(values["bdata"]), dtype=np.dtype(values["dtype"]))
        return array.reshape(values["shape"]).tolist() if "shape" in values else array.tolist()
    return list(values)


class ExecutiveSummaryPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = run_page()
        cls.text = page_text(cls.app)
        cls.kpis = {row["kpi_id"]: row for row in read_rows(KPI_CSV)}
        cls.monthly = read_rows(MONTHLY_CSV)

    # ---------------------------------------------------------------- 1 rendering
    def test_renders_without_errors(self):
        self.assertEqual([e.message for e in self.app.exception], [])
        self.assertEqual([e.value for e in self.app.error], [])
        self.assertIn("Network performance at a glance", self.text)

    def test_synthetic_notice_and_sources_are_shown(self):
        self.assertIn("Synthetic data.", self.text)
        self.assertIn("not live data", self.text)
        self.assertIn(data.SYNTHETIC_NOTE, self.text)
        for source in es.SOURCES:
            self.assertIn(source, self.text)

    def test_safeguard_wording_is_present(self):
        for phrase in ("not an overdue-receivables figure", "ESTIMATE, not confirmed lost revenue",
                       "covers respondents only", "the 30-minute slot is an assumption",
                       "branch-by-month figures do not exist"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    # ---------------------------------------------------------------- 2 KPIs
    def test_every_kpi_is_placed_exactly_once(self):
        placed = list(es.HERO_KPIS) + [i for _, ids in es.KPI_GROUPS for i in ids]
        self.assertEqual(sorted(placed), sorted(self.kpis))
        self.assertEqual(len(placed), 28)

    def test_every_kpi_value_name_and_definition_is_shown(self):
        for kpi_id, row in self.kpis.items():
            with self.subTest(kpi=kpi_id):
                shown = fmt.format_kpi(float(row["value"]), row["unit"])
                self.assertIn(shown, self.text)
                self.assertIn(row["kpi"], self.text)
                self.assertIn(re.sub(r"\s+", " ", row["definition"]), self.text)

    def test_displayed_kpi_values_keep_the_stored_value(self):
        """The number inside each formatted KPI equals the CSV text exactly (no rounding loss)."""
        for kpi_id, row in self.kpis.items():
            with self.subTest(kpi=kpi_id):
                shown = fmt.format_kpi(float(row["value"]), row["unit"])
                self.assertEqual(to_decimal(NUMBER.search(shown).group()), Decimal(row["value"]))

    def test_compact_billed_card_also_shows_the_full_amount(self):
        self.assertIn("LKR 406.0 M", self.text)
        self.assertIn(f"LKR {Decimal(self.kpis['K20']['value']):,}", self.text)

    # ---------------------------------------------------------------- 3 number audit
    def test_every_number_on_the_page_comes_from_a_source(self):
        allowed = set(STATIC_NUMBERS)
        for row in self.kpis.values():
            allowed.add(Decimal(row["value"]))
            allowed.update(to_decimal(t) for t in NUMBER.findall(" ".join((row["kpi"], row["definition"], row["unit"]))))
            if row["unit"] == "LKR":  # compact form, e.g. LKR 406.0 M
                allowed.add(round(Decimal(row["value"]) / Decimal(1_000_000), 1))
        for row in self.monthly:
            allowed.update(Decimal(v) for v in row.values() if v and NUMBER.fullmatch(v))
        found = {token: to_decimal(token) for token in NUMBER.findall(self.text)}
        unexplained = sorted(token for token, value in found.items() if value not in allowed)
        self.assertEqual(unexplained, [])
        self.assertGreater(len(found), 40)

    # ---------------------------------------------------------------- 4 monthly sentences
    def _extreme(self, column: str, highest: bool) -> dict[str, str]:
        rows = sorted(self.monthly, key=lambda r: Decimal(r[column]), reverse=highest)
        return rows[0]

    def test_monthly_ranges_quote_the_true_minimum_and_maximum(self):
        for column, decimals, unit in (("bookings", 0, ""), ("bookings_per_operating_day", 2, ""),
                                       ("no_show_rate_pct", 2, "%"), ("collection_rate_pct", 2, "%")):
            for highest in (False, True):
                row = self._extreme(column, highest)
                value = Decimal(row[column])
                shown = f"{value:,.{decimals}f}{unit}"
                with self.subTest(column=column, highest=highest):
                    self.assertIn(shown, self.text)
                    if column != "bookings_per_operating_day":
                        self.assertIn(f"{shown} ({row['month_name']})", self.text)

    # ---------------------------------------------------------------- 5 charts
    def test_four_charts_with_exact_source_values(self):
        figures = [json.loads(chart.proto.spec) for chart in self.app.get("plotly_chart")]
        self.assertEqual(len(figures), 4)
        titles = [f["layout"]["title"]["text"].replace("<br>", " ") for f in figures]   # long titles wrap
        self.assertEqual(titles, ["Where the bookings went", "Bookings per month",
                                  "No-show and cancellation rates by month",
                                  "Billed and collected amounts by month (LKR)"])
        outcomes, bookings, rates, billing = figures

        self.assertEqual(decode(outcomes["data"][0]["x"]),
                         [float(self.kpis[i]["value"]) for i in ("K02", "K03", "K04")])
        expected_series = {
            "Bookings": "bookings", "3-month moving average": "bookings_3_month_moving_avg",
            "No-show rate": "no_show_rate_pct", "Cancellation rate": "cancellation_rate_pct",
            "Billed": "billed_lkr", "Collected": "collected_lkr"}
        for figure in (bookings, rates, billing):
            for trace in figure["data"]:
                column = expected_series[trace["name"]]
                with self.subTest(series=trace["name"]):
                    source = [float(r[column]) if r[column] else None for r in self.monthly]
                    shown = [None if v is None or (isinstance(v, float) and np.isnan(v)) else v
                             for v in decode(trace["y"])]
                    self.assertEqual(shown, source)
                    self.assertEqual(decode(trace["x"]), [r["month_name"][:3] for r in self.monthly])

    def test_hover_labels_use_the_dashboard_formatting(self):
        figures = [json.loads(chart.proto.spec) for chart in self.app.get("plotly_chart")]
        outcome_labels = decode(figures[0]["data"][0]["customdata"])
        self.assertEqual(outcome_labels[1], "7,722 (7.72%)")
        billed = decode(figures[3]["data"][0]["customdata"])
        self.assertEqual(billed[0], ["January 2025", fmt.format_lkr(float(self.monthly[0]["billed_lkr"]), 2),
                                     fmt.format_pct(float(self.monthly[0]["collection_rate_pct"]), 2)])

    def test_table_views_hold_the_stored_values(self):
        monthly_view, kpi_view = (frame.value for frame in self.app.dataframe)
        self.assertEqual(list(monthly_view["Bookings"]), [int(r["bookings"]) for r in self.monthly])
        self.assertEqual(list(kpi_view["Stored value"]), [float(r["value"]) for r in self.kpis.values()])
        self.assertEqual(len(kpi_view), 28)


class ExecutiveSummaryMissingDataTests(unittest.TestCase):
    def test_missing_reports_show_an_error_and_no_figures(self):
        with tempfile.TemporaryDirectory() as folder:
            app = run_page(Path(folder))
        self.assertEqual([e.message for e in app.exception], [])
        self.assertEqual(len(app.error), 1)
        self.assertIn("overall_kpis.csv", app.error[0].value)
        self.assertEqual(len(app.get("plotly_chart")), 0)
        self.assertIn("Synthetic data.", page_text(app))


class ExecutiveSummaryLogicTests(unittest.TestCase):
    def test_capacity_sentence_follows_the_value(self):
        kpis = data.load("overall_kpis", use_cache=False)
        monthly = data.load("monthly_trends", use_cache=False)
        k = es.kpi_map(kpis)
        self.assertTrue(es.takeaway_points(k, monthly)[1].startswith("**Fewer than half"))
        k["K16"] = dict(k["K16"], value=55.0)
        self.assertTrue(es.takeaway_points(k, monthly)[1].startswith("**More than half"))

    def test_kpi_map_requires_all_28(self):
        kpis = data.load("overall_kpis", use_cache=False)
        with self.assertRaises(KeyError):
            es.kpi_map(kpis[kpis["kpi_id"] != "K25"])


if __name__ == "__main__":
    unittest.main()
