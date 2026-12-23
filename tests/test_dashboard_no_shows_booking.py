"""No-Shows & Booking Behaviour page tests (src/dashboard/views/no_shows_booking.py, Phase 4B-3).

Run from the project root:
    python -m unittest discover -s tests -p test_dashboard_no_shows_booking.py -v

The committed CSVs are read here independently (standard library csv and Decimal), not through the
dashboard's loader, and the page is checked against them:
  1 the page renders with the synthetic-data notice, its sources and its safeguards
  2 KPI values and definitions; both no-show rates with their denominators, recalculated here
  3 the takeaway sentences quote the true extremes; a number audit of the whole page text
  4 every chart's data and hover labels, on both rate bases and for every factor
  5 no causal wording, no SMS-effect claim and no patient-level scores
  6 missing files, blank or non-numeric values, invalid schemas and inconsistent totals stop the page
  7 only the four registered Module 7 outputs are read
Read-only: the committed reports are never written; damaged copies are made in temporary folders.
"""

from __future__ import annotations

import base64
import csv
import html
import json
import re
import shutil
import tempfile
import unittest
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from helpers import PROJECT_ROOT

from dashboard import data  # noqa: E402
from dashboard.views import no_shows_booking as ns  # noqa: E402

APP = PROJECT_ROOT / "src" / "dashboard" / "app.py"
PAGE = "views/no_shows_booking.py"
SQL = PROJECT_ROOT / "reports" / "sql"
FILES = {key: SQL / f"{key}.csv" for key in ns.SOURCE_KEYS}
MAIN = "All bookings (main rate)"
ATTENDED = "Attended basis (cancellations excluded)"

# Numbers in the page's fixed wording: "Section 3", "Module 1/4/7", "2025", "90th percentile" / "90% of bookings".
STATIC_NUMBERS = {Decimal(n) for n in ("1", "3", "4", "7", "90", "2025")}
NUMBER = re.compile(r"(?<![A-Za-z_\d.])-?\d[\d,]*(?:\.\d+)?")
CAUSAL = re.compile(r"\b(caus(?:e|es|ed|ing|al)|reduc(?:e|es|ed|ing)|leads? to|driv(?:e|es|en)|prevent(?:s|ed)?|"
                    r"because of|due to|effect of|impact)\b", re.IGNORECASE)
NEGATION = re.compile(r"\b(not|no|never)\b", re.IGNORECASE)


# ------------------------------------------------------------------------------------ helpers
def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def D(text) -> Decimal:
    return Decimal(str(text))


def pct2(value) -> str:
    return f"{D(value).quantize(Decimal('0.01'), ROUND_HALF_UP)}%"


def count(text) -> str:
    return f"{int(D(text)):,}"


def floats(rows, column) -> list[float]:
    return [float(r[column]) for r in rows]


def kpi_display(row: dict[str, str]) -> str:
    value, unit = D(row["value"]), row["unit"]
    if unit == "%":
        return f"{value:.2f}%"
    if unit == "days":
        return f"{value:.2f} days" if value != value.to_integral_value() else f"{int(value)} days"
    if unit == "count":
        return f"{int(value):,}"
    raise AssertionError(unit)


def decode(values) -> list:
    if isinstance(values, dict) and "bdata" in values:
        array = np.frombuffer(base64.b64decode(values["bdata"]), dtype=np.dtype(values["dtype"]))
        return array.reshape(values["shape"]).tolist() if "shape" in values else array.tolist()
    return list(values)


def run_page(reports_dir: Path | None = None, basis: str | None = None, factor: str | None = None):
    from streamlit.testing.v1 import AppTest
    previous = data.REPORTS_DIR
    if reports_dir is not None:
        data.REPORTS_DIR = reports_dir
    try:
        app = AppTest.from_file(str(APP), default_timeout=60).run()
        app.switch_page(PAGE).run()
        if basis is not None:
            app.radio(key="ns_basis").set_value(basis).run()
        if factor is not None:
            app.selectbox(key="ns_factor").set_value(factor).run()
    finally:
        data.REPORTS_DIR = previous
    return app


def page_text(app) -> str:
    blocks = [m.value for m in app.markdown if "<style>" not in m.value]
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", " ".join(blocks))))


def figures(app) -> dict[str, dict]:
    result = {}
    for chart in app.get("plotly_chart"):
        spec = json.loads(chart.proto.spec)
        result[spec["layout"]["title"]["text"].replace("<br>", " ")] = spec   # long titles wrap
    return result


def trace(fig: dict, name: str) -> dict:
    matches = [t for t in fig["data"] if t.get("name") == name]
    assert len(matches) == 1, (name, [t.get("name") for t in fig["data"]])
    return matches[0]


def reference_x(fig: dict) -> float:
    lines = [s for s in fig["layout"].get("shapes", []) if s.get("type") == "line"]
    assert len(lines) == 1
    assert lines[0]["x0"] == lines[0]["x1"]
    return lines[0]["x0"]


def copy_reports(folder: Path) -> Path:
    shutil.copytree(SQL, folder / "sql")
    return folder


def rewrite(path: Path, change) -> None:
    assert not path.resolve().is_relative_to(SQL.resolve()), "refusing to modify a committed report"
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fields, rows = list(reader.fieldnames), list(reader)
    fields, rows = change(fields, rows)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


class Sources:
    rows = {key: read_rows(path) for key, path in FILES.items()}
    kpis = {r["kpi_id"]: r for r in rows["overall_kpis"]}
    bands = rows["lead_time_bands"]
    factors = rows["no_show_by_factor"]
    departments = rows["lead_time_by_department"]
    factor_names = list(dict.fromkeys(r["factor"] for r in factors))

    @classmethod
    def factor_rows(cls, factor):
        return [r for r in cls.factors if r["factor"] == factor]


# ------------------------------------------------------------------------------------ page tests
class NoShowsPageTests(unittest.TestCase, Sources):
    @classmethod
    def setUpClass(cls):
        cls.app = run_page()
        cls.text = page_text(cls.app)
        cls.cards = " ".join(m.value for m in cls.app.markdown if "mi-kpi" in m.value)
        cls.figs = figures(cls.app)

    # ---------------------------------------------------------------- 1 rendering and safeguards
    def test_renders_without_errors(self):
        self.assertEqual([e.message for e in self.app.exception], [])
        self.assertEqual([e.value for e in self.app.error], [])
        self.assertIn("Missed and cancelled appointments", self.text)
        self.assertEqual(len(self.figs), 6)

    def test_synthetic_notice_and_sources_are_shown(self):
        self.assertIn("Synthetic data.", self.text)
        self.assertIn("not live data", self.text)
        self.assertIn(data.SYNTHETIC_NOTE, self.text)
        for path in ns.SOURCES:
            self.assertIn(path, self.text)

    def test_safeguards_are_stated(self):
        for phrase in ("These are associations, not causes.",
                       "does not show that reminders reduce no-shows",
                       "Reminders were not assigned at random and the reminder flag has no timestamp",
                       "Overall rates are the stored network figures, never an average of group rates",
                       "a rate from a small group can move more by chance",
                       "It does not score patients or use the Module 4 prediction model, which is not deployed",
                       "no patient-level risk scores are produced or shown",
                       "factors are compared one at a time and never added together",
                       "Descriptive association in synthetic data; not causal"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    # ---------------------------------------------------------------- 5 wording
    def test_no_unqualified_causal_wording(self):
        sentences = re.split(r"(?<=[.;])\s+", self.text)
        flagged = [s for s in sentences if CAUSAL.search(s) and not NEGATION.search(s)]
        self.assertEqual(flagged, [])

    def test_sms_gap_is_never_presented_as_an_effect(self):
        for match in re.finditer(r"reminders? (?:reduce|lower|cut|prevent)", self.text, re.IGNORECASE):
            self.assertTrue(self.text[:match.start()].endswith("does not show that "), match.group(0))
        lowered = self.text.lower()
        for phrase in ("reminders work", "reminders help", "sms reduces", "thanks to the reminder"):
            self.assertNotIn(phrase, lowered)

    def test_no_patient_level_scores_or_deployed_model(self):
        lowered = self.text.lower()
        for phrase in ("risk score", "deployed"):
            for sentence in re.split(r"(?<=[.;])\s+", lowered):
                if phrase in sentence:
                    self.assertRegex(sentence, r"\b(no|not)\b", sentence)
        for phrase in ("high-risk patient", "predicted to miss", "likely to miss"):
            self.assertNotIn(phrase, lowered)

    # ---------------------------------------------------------------- 2 KPIs and denominators
    def test_kpi_cards_show_stored_values_and_definitions(self):
        for kpi_id in ns.HERO_KPIS:
            row = self.kpis[kpi_id]
            with self.subTest(kpi=kpi_id):
                self.assertIn(f'<div class="mi-kpi-value">{html.escape(kpi_display(row))}</div>', self.cards)
                self.assertIn(html.escape(row["kpi"]), self.cards)
                self.assertIn(row["definition"], self.text)

    def test_both_rates_show_their_denominators(self):
        k = self.kpis
        attended = D(k["K02"]["value"]) + D(k["K03"]["value"])
        self.assertIn(f"{count(k['K03']['value'])} no-shows ÷ {count(k['K01']['value'])} bookings", self.text)
        self.assertIn(f"{count(k['K03']['value'])} no-shows ÷ {count(attended)} completed or missed bookings "
                      f"({count(k['K02']['value'])} + {count(k['K03']['value'])})", self.text)
        # The stored rates follow from those denominators.
        self.assertEqual(pct2(D(k["K03"]["value"]) / D(k["K01"]["value"]) * 100), kpi_display(k["K06"]))
        self.assertEqual(pct2(D(k["K03"]["value"]) / attended * 100), kpi_display(k["K08"]))

    def test_denominator_chart_matches_the_kpis(self):
        fig = self.figs["What each no-show rate divides by"]
        expected = {"Completed": "K02", "No-show": "K03", "Cancelled": "K04"}
        for name, kpi_id in expected.items():
            t = trace(fig, name)
            self.assertEqual(decode(t["y"]), ["All bookings", "Completed or missed"])
            value = float(self.kpis[kpi_id]["value"])
            self.assertEqual(decode(t["x"]), [value, None if name == "Cancelled" else value])
        self.assertEqual(fig["layout"]["barmode"], "stack")

    # ---------------------------------------------------------------- 3 sentences and number audit
    def test_takeaways_quote_true_extremes(self):
        k, bands = self.kpis, self.bands
        top = max(bands, key=lambda r: D(r["no_show_rate_pct"]))
        others = [r for r in bands if r is not top]
        share = D(top["no_shows"]) / D(k["K03"]["value"]) * 100
        largest = max(self.factors, key=lambda r: abs(D(r["no_show_rate_vs_overall_pp"])))
        pp = D(largest["no_show_rate_vs_overall_pp"])
        sms = {r["category"]: r for r in self.factors if r["factor"].startswith("SMS reminder")}
        low_c = min(bands, key=lambda r: D(r["cancellation_rate_pct"]))
        high_c = max(bands, key=lambda r: D(r["cancellation_rate_pct"]))
        expected = [
            f"The {top['lead_time_band']} lead-time band had the highest no-show rate ({pct2(top['no_show_rate_pct'])})",
            f"against {pct2(min(D(r['no_show_rate_pct']) for r in others))} to "
            f"{pct2(max(D(r['no_show_rate_pct']) for r in others))} for the other bands",
            f"It held {pct2(top['share_of_bookings_pct'])} of bookings but {pct2(share)} of no-shows "
            f"({count(top['no_shows'])} of {count(k['K03']['value'])})",
            f"Across the {len(self.factor_names)} other factors, no category differs from the overall rate by more "
            f"than {abs(pp):.2f} percentage points",
            f"The largest difference is {largest['category']} ({largest['factor']}) at "
            f"{pct2(largest['no_show_rate_pct'])}, {'+' if pp > 0 else ''}{pp:.2f} pp against {kpi_display(k['K06'])}",
            f"Bookings with an SMS reminder recorded had a {pct2(sms['Yes']['no_show_rate_pct'])} no-show rate, "
            f"against {pct2(sms['No']['no_show_rate_pct'])} without.",
            f"the cancellation rate ranged from {pct2(low_c['cancellation_rate_pct'])} ({low_c['lead_time_band']}) to "
            f"{pct2(high_c['cancellation_rate_pct'])} ({high_c['lead_time_band']})",
        ]
        for sentence in expected:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, self.text)

    def test_department_caption_quotes_true_extremes(self):
        low = min(self.departments, key=lambda r: D(r["avg_lead_days"]))
        high = max(self.departments, key=lambda r: D(r["avg_lead_days"]))
        self.assertIn(f"Average lead time ranges from {D(low['avg_lead_days']):.2f} days ({low['department_name']}) "
                      f"to {D(high['avg_lead_days']):.2f} days ({high['department_name']})", self.text)
        medians = {D(r["median_lead_days"]) for r in self.departments}
        if len(medians) == 1:
            self.assertIn(f"every department has a median of {int(next(iter(medians)))} days", self.text)

    def test_every_number_on_the_page_comes_from_a_source(self):
        allowed = set(STATIC_NUMBERS) | {Decimal(len(self.factor_names))}
        for rows in self.rows.values():
            for row in rows:
                for cell in row.values():
                    try:
                        allowed.add(Decimal(cell))
                    except ArithmeticError:
                        allowed.update(Decimal(t.replace(",", "")) for t in NUMBER.findall(cell))
        k = self.kpis
        allowed.add(D(k["K02"]["value"]) + D(k["K03"]["value"]))                       # attended denominator
        allowed.update((D(r["no_shows"]) / D(k["K03"]["value"]) * 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
                       for r in self.bands)                                                # share of no-shows
        found = NUMBER.findall(self.text)
        self.assertGreater(len(found), 40)
        unexplained = [t for t in found if Decimal(t.replace(",", "")) not in allowed]
        self.assertEqual(unexplained, [])

    # ---------------------------------------------------------------- 4 charts, default view
    def test_lead_time_chart_main_basis(self):
        fig = self.figs["No-show rate by booking lead time (all bookings)"]
        labels = [r["lead_time_band"] for r in self.bands]
        for name, column in (("No-show rate", "no_show_rate_pct"), ("Cancellation rate", "cancellation_rate_pct")):
            t = trace(fig, name)
            self.assertEqual(decode(t["y"]), labels)
            self.assertEqual(decode(t["x"]), floats(self.bands, column))
        self.assertEqual(reference_x(fig), float(self.kpis["K06"]["value"]))
        trace(fig, f"Overall {kpi_display(self.kpis['K06'])} (K06)")
        hover = trace(fig, "No-show rate")["customdata"]
        self.assertEqual(hover, [[r["lead_time_band"], pct2(r["no_show_rate_pct"]), count(r["no_shows"]),
                                  count(r["bookings"])] for r in self.bands])
        self.assertIn("of %{customdata[3]} bookings", trace(fig, "No-show rate")["hovertemplate"])

    def test_share_chart_derives_no_show_shares_from_counts(self):
        fig = self.figs["Share of bookings and share of no-shows by lead time"]
        self.assertEqual(sum(int(r["no_shows"]) for r in self.bands), int(D(self.kpis["K03"]["value"])))
        self.assertEqual(decode(trace(fig, "Share of all bookings")["x"]), floats(self.bands, "share_of_bookings_pct"))
        shares = decode(trace(fig, "Share of all no-shows")["x"])
        for got, row in zip(shares, self.bands):
            self.assertAlmostEqual(got, float(row["no_shows"]) / float(self.kpis["K03"]["value"]) * 100, places=9)
        self.assertEqual([h[1] for h in trace(fig, "Share of all no-shows")["customdata"]],
                         [pct2(D(r["no_shows"]) / D(self.kpis["K03"]["value"]) * 100) for r in self.bands])

    def test_overview_holds_every_category_on_the_main_basis(self):
        fig = self.figs["No-show rate of every category, one factor per row"]
        t = trace(fig, "One category")
        expected = self.bands + self.factors
        self.assertEqual(decode(t["x"]), floats(expected, "no_show_rate_pct"))
        self.assertEqual(decode(t["y"]), [ns.LEAD_TIME_ROW] * len(self.bands) + [r["factor"] for r in self.factors])
        self.assertEqual([h[4] for h in t["customdata"]], [count(r["bookings"]) for r in expected])
        self.assertEqual(reference_x(fig), float(self.kpis["K06"]["value"]))

    def test_overall_line_is_the_stored_rate_not_an_average_of_groups(self):
        branch = self.factor_rows("Branch")
        mean_of_rates = sum(D(r["no_show_rate_pct"]) for r in branch) / len(branch)
        self.assertNotEqual(pct2(mean_of_rates), kpi_display(self.kpis["K06"]))   # the trap exists in this data
        fig = self.figs["No-show rate by Branch"]
        self.assertEqual(reference_x(fig), float(self.kpis["K06"]["value"]))

    def test_factor_chart_defaults_to_the_first_factor(self):
        self.assert_factor_chart(self.figs, self.factor_names[0], MAIN)

    def assert_factor_chart(self, figs, factor, basis):
        column, overall = ns.BASES[basis]
        fig = figs[f"No-show rate by {factor}"]
        rows = self.factor_rows(factor)
        t = trace(fig, "No-show rate")
        self.assertEqual(decode(t["x"]), floats(rows, column))
        self.assertEqual(decode(t["y"]), [f"{r['category']} (n = {count(r['bookings'])})" for r in rows])
        base = [D(r["bookings"]) if overall == "K06" else D(r["completed"]) + D(r["no_shows"]) for r in rows]
        self.assertEqual([h[:4] for h in t["customdata"]],
                         [[r["category"], pct2(r[column]), count(r["no_shows"]), count(b)] for r, b in zip(rows, base)])
        # Every hover rate follows from its own numerator and denominator.
        for r, b in zip(rows, base):
            self.assertEqual(pct2(D(r["no_shows"]) / b * 100), pct2(r[column]))
        self.assertEqual("Difference from overall" in t["hovertemplate"], overall == "K06")
        self.assertEqual(reference_x(fig), float(self.kpis[overall]["value"]))

    def test_department_lead_time_chart(self):
        fig = self.figs["Booking lead time by department (days)"]
        for name, column, _ in ns.LEAD_STATS:
            t = trace(fig, name)
            self.assertEqual(decode(t["y"]), [r["department_name"] for r in self.departments])
            self.assertEqual(decode(t["x"]), floats(self.departments, column))

    def test_colours_keep_their_meaning_on_the_page(self):
        no_show = ns.OUTCOME_COLOURS["No-show"]
        self.assertEqual(trace(self.figs["No-show rate by Branch"], "No-show rate")["marker"]["color"], no_show)
        dept_colours = {t["marker"]["color"] for t in self.figs["Booking lead time by department (days)"]["data"]
                        if t.get("type") == "bar"}
        self.assertFalse(dept_colours & set(ns.OUTCOME_COLOURS.values()))

    def test_table_views_hold_the_stored_values(self):
        bands, factor, departments = (frame.value for frame in self.app.dataframe)
        self.assertEqual(list(bands["No-show rate, attended basis %"]),
                         floats(self.bands, "no_show_rate_attended_basis_pct"))
        self.assertEqual(list(bands["Share of no-shows % (derived)"]),
                         [float(pct2(D(r["no_shows"]) / D(self.kpis["K03"]["value"]) * 100)[:-1]) for r in self.bands])
        rows = self.factor_rows(self.factor_names[0])
        self.assertEqual(list(factor["Category"]), [r["category"] for r in rows])
        self.assertEqual(list(factor["Difference from overall (pp)"]), floats(rows, "no_show_rate_vs_overall_pp"))
        self.assertEqual(list(departments["90th percentile (days)"]), floats(self.departments, "p90_lead_days"))


# ------------------------------------------------------------------------------------ interactive controls
class NoShowsControlTests(unittest.TestCase, Sources):
    @classmethod
    def setUpClass(cls):
        cls.app = run_page(basis=ATTENDED, factor="SMS reminder sent (descriptive)")
        cls.figs = figures(cls.app)
        cls.text = page_text(cls.app)

    def test_attended_basis_switches_the_lead_time_chart(self):
        self.assertEqual([e.message for e in self.app.exception], [])
        fig = self.figs["No-show rate by booking lead time (attended basis)"]
        names = [t["name"] for t in fig["data"]]
        self.assertNotIn("Cancellation rate", names)       # cancellations are outside this basis
        t = trace(fig, "No-show rate")
        self.assertEqual(decode(t["x"]), floats(self.bands, "no_show_rate_attended_basis_pct"))
        self.assertEqual([h[3] for h in t["customdata"]],
                         [count(D(r["completed"]) + D(r["no_shows"])) for r in self.bands])
        self.assertIn("completed or missed bookings", t["hovertemplate"])
        self.assertEqual(reference_x(fig), float(self.kpis["K08"]["value"]))
        trace(fig, f"Overall {kpi_display(self.kpis['K08'])} (K08)")

    def test_attended_basis_switches_the_overview(self):
        t = trace(self.figs["No-show rate of every category, one factor per row"], "One category")
        expected = self.bands + self.factors
        self.assertEqual(decode(t["x"]), floats(expected, "no_show_rate_attended_basis_pct"))
        self.assertEqual([h[4] for h in t["customdata"]],
                         [count(D(r["completed"]) + D(r["no_shows"])) for r in expected])

    def test_sms_factor_on_the_attended_basis(self):
        NoShowsPageTests.assert_factor_chart(self, self.figs, "SMS reminder sent (descriptive)", ATTENDED)
        self.assertIn("so this comparison does not show that reminders reduce no-shows", self.text)

    def test_every_factor_can_be_selected(self):
        for factor in self.factor_names:
            with self.subTest(factor=factor):
                app = run_page(factor=factor)
                self.assertEqual([e.message for e in app.exception], [])
                NoShowsPageTests.assert_factor_chart(self, figures(app), factor, MAIN)
                rows = self.factor_rows(factor)
                small = min(rows, key=lambda r: int(r["bookings"]))
                self.assertIn(f"Group sizes in {factor} range from {count(small['bookings'])} bookings "
                              f"({small['category']})", page_text(app))


# ------------------------------------------------------------------------------------ failure handling
class NoShowsFailureTests(unittest.TestCase):
    def assert_stopped(self, app, *fragments):
        self.assertEqual([e.message for e in app.exception], [])
        self.assertEqual(len(app.error), 1)
        for fragment in fragments:
            self.assertIn(fragment, app.error[0].value)
        self.assertEqual(len(app.get("plotly_chart")), 0)
        self.assertEqual(len(app.dataframe), 0)
        self.assertIn("Synthetic data.", page_text(app))

    def damaged(self, filename, change, *fragments):
        with tempfile.TemporaryDirectory() as folder:
            root = copy_reports(Path(folder))
            rewrite(root / "sql" / filename, change)
            self.assert_stopped(run_page(root), *fragments)

    def test_each_missing_report_stops_the_page(self):
        for key in ns.SOURCE_KEYS:
            with self.subTest(source=key), tempfile.TemporaryDirectory() as folder:
                root = copy_reports(Path(folder))
                (root / "sql" / f"{key}.csv").unlink()
                self.assert_stopped(run_page(root), f"{key}.csv")

    def test_blank_rate_stops_the_page(self):
        self.damaged("no_show_by_factor.csv",
                     lambda f, rows: (f, [dict(r, no_show_rate_pct="" if i == 5 else r["no_show_rate_pct"])
                                          for i, r in enumerate(rows)]),
                     "no_show_by_factor.csv", "no_show_rate_pct", "data row 6")

    def test_non_numeric_value_stops_the_page(self):
        self.damaged("lead_time_by_department.csv",
                     lambda f, rows: (f, [dict(r, avg_lead_days="twelve" if i == 0 else r["avg_lead_days"])
                                          for i, r in enumerate(rows)]),
                     "lead_time_by_department.csv", "avg_lead_days")

    def test_missing_column_stops_the_page(self):
        self.damaged("lead_time_bands.csv",
                     lambda f, rows: ([c for c in f if c != "no_show_rate_attended_basis_pct"], rows),
                     "lead_time_bands.csv", "no_show_rate_attended_basis_pct")

    def test_factor_counts_that_do_not_add_up_stop_the_page(self):
        self.damaged("no_show_by_factor.csv",
                     lambda f, rows: (f, [dict(r, no_shows=str(int(r["no_shows"]) + 1)) if i == 0 else r
                                          for i, r in enumerate(rows)]),
                     "no_show_by_factor.csv (Branch)", "no_shows", "K03")

    def test_band_counts_that_do_not_add_up_stop_the_page(self):
        self.damaged("lead_time_bands.csv", lambda f, rows: (f, rows[:-1]), "lead_time_bands.csv", "K01")

    def test_inconsistent_attended_rate_stops_the_page(self):
        self.damaged("overall_kpis.csv",
                     lambda f, rows: (f, [dict(r, value="8.50") if r["kpi_id"] == "K08" else r for r in rows]),
                     "K08")

    def test_missing_kpi_stops_the_page(self):
        self.damaged("overall_kpis.csv", lambda f, rows: (f, [r for r in rows if r["kpi_id"] != "K08"]), "K08")


# ------------------------------------------------------------------------------------ data boundary
class NoShowsSourceTests(unittest.TestCase):
    def test_page_reads_exactly_its_four_module7_sources(self):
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
        self.assertEqual(sorted(set(loaded)), sorted(set(ns.SOURCE_KEYS) | set(data.SHELL_SOURCE_KEYS)))
        self.assertTrue(all(data.SOURCES[key].path.startswith("sql/") for key in loaded))
        self.assertNotIn("noshow", " ".join(data.SOURCES[key].path for key in loaded))

    def test_sources_listed_on_the_page_match_the_registry(self):
        self.assertEqual(ns.SOURCES, tuple(f"reports/{data.SOURCES[k].path}" for k in ns.SOURCE_KEYS))


# ------------------------------------------------------------------------------------ logic
def frame(rows):
    return pd.DataFrame(rows)


def kpis(**values):
    return {kpi_id: {"value": float(v), "unit": "count", "name": kpi_id, "definition": ""} for kpi_id, v in values.items()}


class NoShowsLogicTests(unittest.TestCase):
    def test_bases_pair_each_column_with_its_overall_kpi(self):
        self.assertEqual(ns.BASES[MAIN], ("no_show_rate_pct", "K06"))
        self.assertEqual(ns.BASES[ATTENDED], ("no_show_rate_attended_basis_pct", "K08"))

    def test_rate_denominator_follows_the_basis(self):
        rows = frame([{"bookings": 100, "completed": 80, "no_shows": 10}])
        main, main_noun = ns.rate_denominator(rows, MAIN)
        attended, attended_noun = ns.rate_denominator(rows, ATTENDED)
        self.assertEqual((list(main), main_noun), ([100], "bookings"))
        self.assertEqual((list(attended), attended_noun), ([90], "completed or missed bookings"))

    def test_attended_denominator_is_completed_plus_no_shows(self):
        self.assertEqual(ns.attended_denominator(kpis(K02=86887, K03=7722)), 94609)

    def test_check_totals_accepts_matching_and_rejects_other_counts(self):
        k = kpis(K01=10, K02=7, K03=2, K04=1)
        good = frame([{"bookings": 6, "completed": 4, "no_shows": 1, "cancellations": 1},
                      {"bookings": 4, "completed": 3, "no_shows": 1, "cancellations": 0}])
        ns.check_totals(good, k, "x")
        bad = good.assign(no_shows=[1, 2])
        with self.assertRaisesRegex(data.SchemaError, "x: no_shows add up to 3, not the 2 in K03"):
            ns.check_totals(bad, k, "x")

    def test_no_show_share_uses_the_k03_total(self):
        bands = frame([{"no_shows": 25}, {"no_shows": 75}])
        self.assertEqual(ns.no_show_share(bands, kpis(K03=100)), [25.0, 75.0])

    def test_size_caption_names_smallest_and_largest_and_adds_the_sms_caveat(self):
        rows = frame([{"category": "Yes", "bookings": 300, "note": "n1"}, {"category": "No", "bookings": 100, "note": "n1"}])
        sms = ns.size_caption(rows, "SMS reminder sent (descriptive)")
        self.assertIn("range from 100 bookings (No) to 300 (Yes)", sms)
        self.assertIn("does not show that reminders reduce no-shows", sms)
        self.assertNotIn("reminders", ns.size_caption(rows, "Gender"))

    def test_department_caption_handles_differing_medians(self):
        rows = frame([{"department_name": "A", "avg_lead_days": 10.0, "median_lead_days": 6.0},
                      {"department_name": "B", "avg_lead_days": 11.5, "median_lead_days": 8.0}])
        text = ns.department_caption(rows)
        self.assertIn("from 10.00 days (A) to 11.50 days (B)", text)
        self.assertIn("medians range from 6 to 8 days", text)

    def test_takeaways_skip_the_sms_point_when_the_factor_is_absent(self):
        k = kpis(K01=100, K02=80, K03=10, K04=10)
        for kpi_id, value, unit in (("K06", 10.0, "%"), ("K07", 10.0, "%"), ("K08", 11.11, "%")):
            k[kpi_id] = {"value": value, "unit": unit, "name": kpi_id, "definition": ""}
        bands = frame([{"lead_time_band": "Short", "no_show_rate_pct": 5.0, "share_of_bookings_pct": 50.0,
                        "no_shows": 3, "cancellation_rate_pct": 4.0},
                       {"lead_time_band": "Long", "no_show_rate_pct": 15.0, "share_of_bookings_pct": 50.0,
                        "no_shows": 7, "cancellation_rate_pct": 16.0}])
        factors = frame([{"factor": "Gender", "category": "F", "no_show_rate_pct": 9.0, "no_show_rate_vs_overall_pp": -1.0},
                         {"factor": "Gender", "category": "M", "no_show_rate_pct": 11.0, "no_show_rate_vs_overall_pp": 1.0}])
        points = ns.takeaway_points(k, {"lead_time_bands": bands, "no_show_by_factor": factors})
        self.assertEqual(len(points), 4)
        self.assertFalse(any("SMS" in p for p in points))
        self.assertIn("The Long lead-time band had the highest no-show rate (15.00%)", points[1])
        self.assertIn("It held 50.00% of bookings but 70.00% of no-shows (7 of 10)", points[1])


if __name__ == "__main__":
    unittest.main()
