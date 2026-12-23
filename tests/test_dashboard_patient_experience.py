"""Patient Experience page tests (src/dashboard/views/patient_experience.py, Phase 4B-5).

Run from the project root:
    python -m unittest discover -s tests -p test_dashboard_patient_experience.py -v

The committed CSVs are read here independently (standard library csv and Decimal), not through the
dashboard's loader, and the page is checked against them:
  1 the page renders with the synthetic-data notice, its sources and its respondent-only caveats
  2 the known overall figures (4.38 / 5, 29,704 responses, 34.19%) match the source and are recalculated
  3 takeaways, captions and a number audit of the whole page text
  4 every chart's data, sample-size labels and hover labels, for both views
  5 wording: no significance, causal, "all patients" or recommendation claims
  6 only the supported breakdowns (branch, month) exist; department, doctor and distributions are absent
  7 a group without responses is shown as missing, never as zero
  8 missing files, blank or non-numeric values, out-of-range scores, invalid schemas and inconsistent
    totals stop the page
  9 only the four registered Module 7 outputs are read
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
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np
import pandas as pd

from helpers import PROJECT_ROOT

from dashboard import data  # noqa: E402
from dashboard.views import patient_experience as px  # noqa: E402

APP = PROJECT_ROOT / "src" / "dashboard" / "app.py"
PAGE = "views/patient_experience.py"
SQL = PROJECT_ROOT / "reports" / "sql"
FILES = {key: SQL / f"{key}.csv" for key in px.SOURCE_KEYS}

# Numbers in the page's fixed wording: "Section 5", "Module 1/7", the 1-5 scale, check ids S07... are words.
STATIC_NUMBERS = {Decimal(n) for n in ("1", "5", "7")}
NUMBER = re.compile(r"(?<![A-Za-z_\d.])-?\d[\d,]*(?:\.\d+)?")


# ------------------------------------------------------------------------------------ helpers
def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def D(text) -> Decimal:
    return Decimal(str(text))


def q2(value) -> Decimal:
    return D(value).quantize(Decimal("0.01"), ROUND_HALF_UP)


def score(value) -> str:
    return f"{q2(value)} / 5"


def pct2(value) -> str:
    return f"{q2(value)}%"


def count(value) -> str:
    return f"{int(D(value)):,}"


def decode(values) -> list:
    if isinstance(values, dict) and "bdata" in values:
        array = np.frombuffer(base64.b64decode(values["bdata"]), dtype=np.dtype(values["dtype"]))
        return array.reshape(values["shape"]).tolist() if "shape" in values else array.tolist()
    return list(values)


def run_page(reports_dir: Path | None = None, view: str | None = None):
    from streamlit.testing.v1 import AppTest
    previous = data.REPORTS_DIR
    if reports_dir is not None:
        data.REPORTS_DIR = reports_dir
    try:
        app = AppTest.from_file(str(APP), default_timeout=60).run()
        app.switch_page(PAGE).run()
        if view is not None:
            app.radio(key="px_view").set_value(view).run()
    finally:
        data.REPORTS_DIR = previous
    return app


def page_text(app) -> str:
    blocks = [m.value for m in app.markdown if "<style>" not in m.value]
    inline = re.sub(r"</?(?:strong|em|b)>", "", " ".join(blocks))
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", inline)))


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


def reference_line(fig: dict) -> dict:
    lines = [s for s in fig["layout"].get("shapes", []) if s.get("type") == "line"]
    assert len(lines) == 1
    return lines[0]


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


def sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.;:])\s+", text)


def edit_row(index: int, **changes):
    return lambda fields, rows: (fields, [dict(r, **changes) if i == index else r for i, r in enumerate(rows)])


def move_january_responses(fields, rows):
    """January loses all its responses to February: January's average becomes blank (no respondents), its
    rate becomes 0.00, and February's figures are recomputed. Totals and the weighted average still agree."""
    jan, feb = rows[0], rows[1]
    r_jan, r_feb = int(jan["survey_responses"]), int(feb["survey_responses"])
    merged = r_jan + r_feb
    average = (D(jan["avg_satisfaction_respondents"]) * r_jan + D(feb["avg_satisfaction_respondents"]) * r_feb) / merged
    rows[0] = dict(jan, survey_responses="0", survey_response_rate_pct="0.00", avg_satisfaction_respondents="")
    rows[1] = dict(feb, survey_responses=str(merged),
                   survey_response_rate_pct=str(q2(D(100) * merged / D(feb["completed"]))),
                   avg_satisfaction_respondents=str(q2(average)))
    return fields, rows


class Sources:
    rows = {key: read_rows(path) for key, path in FILES.items()}
    kpis = {r["kpi_id"]: r for r in rows["overall_kpis"]}
    branches = rows["branch_performance"]
    monthly = rows["monthly_trends"]
    checks = {r["check_id"]: r for r in rows["data_quality_checks"]}

    @classmethod
    def value(cls, kpi_id):
        return D(cls.kpis[kpi_id]["value"])

    @classmethod
    def groups(cls, view):
        if view == "branch":
            return [dict(label=r["branch_name"], name=r["branch_name"], row=r) for r in cls.branches]
        return [dict(label=r["month_name"][:3], name=f"{r['month_name']} {r['month_start'][:4]}", row=r)
                for r in cls.monthly]

    @staticmethod
    def hover(g) -> list[str]:
        r = g["row"]
        return [g["name"], score(r["avg_satisfaction_respondents"]), count(r["survey_responses"]),
                count(r["completed"]), pct2(r["survey_response_rate_pct"])]


# ------------------------------------------------------------------------------------ page tests
class ExperiencePageTests(unittest.TestCase, Sources):
    @classmethod
    def setUpClass(cls):
        cls.app = run_page()
        cls.text = page_text(cls.app)
        cls.cards = " ".join(m.value for m in cls.app.markdown if "mi-kpi" in m.value)
        cls.figs = figures(cls.app)

    # ---------------------------------------------------------------- 1 rendering and caveats
    def test_renders_without_errors(self):
        self.assertEqual([e.message for e in self.app.exception], [])
        self.assertEqual([e.value for e in self.app.error], [])
        self.assertIn("What survey respondents said, and who they are", self.text)
        self.assertEqual(len(self.figs), 4)

    def test_synthetic_notice_and_sources_are_shown(self):
        self.assertIn("Synthetic data.", self.text)
        self.assertIn(data.SYNTHETIC_NOTE, self.text)
        for path in px.SOURCES:
            self.assertIn(path, self.text)

    def test_respondent_only_caveats_are_stated(self):
        for phrase in ("Respondents only; the response rate (K27) limits how representative it is",   # K28 definition
                       "The score describes survey respondents only.",
                       "so it may not represent every patient",
                       "no-shows and cancellations could not respond",
                       "Non-respondents' views are unknown and are not estimated.",
                       "No significance tests were run",
                       "No causes are claimed.",
                       "measured for every completed visit, not only survey respondents"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    # ---------------------------------------------------------------- 2 known overall figures
    def test_known_overall_figures_match_the_source(self):
        self.assertEqual(self.value("K28"), D("4.38"))
        self.assertEqual(self.value("K26"), D("29704"))
        self.assertEqual(self.value("K27"), D("34.19"))
        self.assertEqual(self.kpis["K28"]["unit"], "score 1-5")
        self.assertEqual(q2(D(100) * self.value("K26") / self.value("K02")), self.value("K27"))

    def test_cards_show_score_with_its_response_count_and_rate(self):
        self.assertIn('<div class="mi-kpi-value">4.38 / 5</div>', self.cards)
        self.assertIn("Survey respondents only: 29,704 responses, 34.19% of completed visits.", self.text)
        for kpi_id, shown in (("K26", "29,704"), ("K27", "34.19%"), ("K02", "86,887"), ("K13", "4.29 min"),
                              ("K14", "22.99 min")):
            with self.subTest(kpi=kpi_id):
                self.assertIn(f'<div class="mi-kpi-value">{shown}</div>', self.cards)
                self.assertIn(html.escape(self.kpis[kpi_id]["kpi"]), self.cards)
                self.assertIn(html.escape(self.kpis[kpi_id]["definition"]), self.cards)

    def test_survey_checks_are_listed_as_passed_from_the_source(self):
        for check_id in px.SURVEY_CHECKS:
            row = self.checks[check_id]
            self.assertEqual(row["passed"], "True")
            self.assertIn(f"{check_id} Passed {row['check_name']}", self.text)

    # ---------------------------------------------------------------- 3 sentences and audit
    def test_takeaways_quote_the_sources(self):
        def extreme(rows, column, key, pick):
            target = pick(D(r[column]) for r in rows)
            return target, [key(r) for r in rows if D(r[column]) == target]

        month_name = lambda r: f"{r['month_name']} {r['month_start'][:4]}"
        b_lo = extreme(self.branches, "avg_satisfaction_respondents", lambda r: r["branch_name"], min)
        b_hi = extreme(self.branches, "avg_satisfaction_respondents", lambda r: r["branch_name"], max)
        m_lo = extreme(self.monthly, "avg_satisfaction_respondents", month_name, min)
        m_hi = extreme(self.monthly, "avg_satisfaction_respondents", month_name, max)
        r_lo = extreme(self.branches, "survey_response_rate_pct", lambda r: r["branch_name"], min)
        r_hi = extreme(self.branches, "survey_response_rate_pct", lambda r: r["branch_name"], max)
        for found in (b_lo, b_hi, m_lo, m_hi, r_lo, r_hi):
            self.assertEqual(len(found[1]), 1)          # no ties in the committed data
        widest = max(b_hi[0] - b_lo[0], m_hi[0] - m_lo[0])
        expected = [
            "Survey respondents gave an average score of 4.38 / 5. That comes from 29,704 responses, 34.19% of the "
            "86,887 completed visits.",
            f"Branch and month averages were at most {q2(widest)} points apart on the 1-5 scale.",
            f"By branch, averages ranged from {score(b_lo[0])} ({b_lo[1][0]}) to {score(b_hi[0])} ({b_hi[1][0]}), "
            f"a gap of {q2(b_hi[0] - b_lo[0])} points; by month, averages ranged from {score(m_lo[0])} ({m_lo[1][0]}) "
            f"to {score(m_hi[0])} ({m_hi[1][0]}), a gap of {q2(m_hi[0] - m_lo[0])} points.",
            f"Branch response rates ranged from {pct2(r_lo[0])} ({r_lo[1][0]}) to {pct2(r_hi[0])} ({r_hi[1][0]}), so "
            "each branch's score rests on about a third of its completed visits.",
            "Completed visits waited 4.29 min on average and consultations lasted 22.99 min.",
        ]
        for sentence in expected:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, self.text)

    def test_coverage_caption_uses_the_stored_counts(self):
        self.assertIn(f"Of {count(self.value('K01'))} bookings, {count(self.value('K02'))} were completed visits and "
                      f"{count(self.value('K26'))} of those have a survey response ({pct2(self.value('K27'))}).",
                      self.text)
        smallest = min(self.branches, key=lambda r: int(r["survey_responses"]))
        self.assertIn(f"The smallest group is {smallest['branch_name']} with {count(smallest['survey_responses'])} "
                      "responses.", self.text)

    def test_every_number_on_the_page_comes_from_a_source(self):
        allowed = set(STATIC_NUMBERS)
        for rows in self.rows.values():
            for row in rows:
                for cell in row.values():
                    try:
                        allowed.add(Decimal(cell))
                    except ArithmeticError:
                        allowed.update(Decimal(t.replace(",", "")) for t in NUMBER.findall(cell))
        for rows, column in ((self.branches, "avg_satisfaction_respondents"),
                             (self.monthly, "avg_satisfaction_respondents")):
            values = [D(r[column]) for r in rows]
            allowed.add(max(values) - min(values))                       # the stated gaps
        allowed.add(Decimal(2025))                                       # "June 2025"
        found = NUMBER.findall(self.text)
        self.assertGreater(len(found), 30)
        unexplained = [t for t in found if Decimal(t.replace(",", "")) not in allowed]
        self.assertEqual(unexplained, [])

    # ---------------------------------------------------------------- 5 wording
    def test_no_significance_causal_or_all_patient_claims(self):
        for sentence in sentences(self.text):
            if re.search(r"significan", sentence, re.IGNORECASE):
                self.assertRegex(sentence, r"(?i)\bno\b|\bnot\b", sentence)
            if re.search(r"\b(caus\w*|because of|leads? to|drives?|driven by|due to|improv\w*)\b", sentence,
                         re.IGNORECASE):
                self.assertRegex(sentence, r"(?i)\bno\b|\bnot\b", sentence)
            if re.search(r"\b(recommend\w*|should)\b", sentence, re.IGNORECASE):
                self.assertRegex(sentence, r"(?i)\bno\b|\bnot\b", sentence)
        for phrase in ("all patients", "every patient was", "patients are satisfied", "patients were satisfied"):
            self.assertNotIn(phrase, self.text.lower())

    # ---------------------------------------------------------------- 4 charts
    def test_coverage_chart_splits_completed_visits(self):
        fig = self.figs["Who the satisfaction score describes"]
        responded = trace(fig, "Responded to the survey")
        rest = trace(fig, "No survey response (derived)")
        self.assertEqual(decode(responded["x"]), [float(self.value("K26"))])
        self.assertEqual(decode(rest["x"]), [float(self.value("K02") - self.value("K26"))])
        self.assertEqual(responded["customdata"], [["Responded to the survey", "29,704", "34.19%", "86,887"]])

    def assert_view(self, figs, view):
        noun = "branch" if view == "branch" else "month"
        gs = self.groups(view)
        labels = [f"{g['label']}<br>n = {count(g['row']['survey_responses'])}" for g in gs]
        sat = figs[f"Average satisfaction of survey respondents, by {noun} (1-5)"]
        t = trace(sat, "Average satisfaction")
        self.assertEqual(decode(t["x"]), labels)
        self.assertEqual(decode(t["y"]), [float(g["row"]["avg_satisfaction_respondents"]) for g in gs])
        self.assertEqual(t["customdata"], [self.hover(g) for g in gs])
        self.assertEqual(sat["layout"]["yaxis"]["range"], [1, 5])
        self.assertEqual(sat["layout"]["xaxis"]["categoryarray"], labels)
        line = reference_line(sat)
        self.assertEqual((line["y0"], line["y1"]), (float(self.value("K28")),) * 2)
        rate = figs[f"Survey response rate, by {noun}"]
        t = trace(rate, "Response rate")
        self.assertEqual(decode(t["y"]), [float(g["row"]["survey_response_rate_pct"]) for g in gs])
        self.assertEqual(t["customdata"], [self.hover(g) for g in gs])
        self.assertEqual(rate["layout"]["yaxis"]["range"], [0, 100])
        line = reference_line(rate)
        self.assertEqual((line["y0"], line["y1"]), (float(self.value("K27")),) * 2)

    def test_branch_view_charts(self):
        self.assert_view(self.figs, "branch")

    def test_month_view_charts(self):
        app = run_page(view="By month")
        self.assertEqual([e.message for e in app.exception], [])
        self.assert_view(figures(app), "month")
        self.assertIn("One row per month", page_text(app))

    def test_visit_times_chart(self):
        fig = self.figs["Average waiting and consultation time per completed visit, by branch (minutes)"]
        for name, column in (("Average waiting time", "avg_waiting_minutes"),
                             ("Average consultation", "avg_consultation_minutes")):
            t = trace(fig, name)
            self.assertEqual(decode(t["x"]), [r["branch_name"] for r in self.branches])
            self.assertEqual(decode(t["y"]), [float(r[column]) for r in self.branches])
            self.assertEqual(t["customdata"], [[r["branch_name"], f"{q2(r[column])} min", count(r["completed"])]
                                               for r in self.branches])

    def test_tables_show_sample_sizes_and_stored_values(self):
        groups_table, times = (frame.value for frame in self.app.dataframe)
        self.assertEqual(list(groups_table.columns), ["Branch", "Completed visits", "Survey responses",
                                                      "Response rate %", "Average satisfaction (1-5)"])
        self.assertEqual(list(groups_table["Survey responses"]), [int(r["survey_responses"]) for r in self.branches])
        self.assertEqual(list(groups_table["Average satisfaction (1-5)"]),
                         [float(r["avg_satisfaction_respondents"]) for r in self.branches])
        self.assertEqual(list(times["Average waiting (min)"]), [float(r["avg_waiting_minutes"]) for r in self.branches])

    # ---------------------------------------------------------------- 6 unsupported breakdowns
    def test_only_supported_breakdowns_are_offered(self):
        self.assertEqual(list(self.app.radio(key="px_view").options), ["By branch", "By month"])
        self.assertEqual(len(self.app.selectbox), 0)
        for title in self.figs:
            self.assertNotRegex(title.lower(), r"department|doctor|distribution|histogram")
        self.assertIn("Not available: satisfaction by department or doctor, the spread of individual scores, and any "
                      "comments.", self.text)

    def test_sources_hold_no_department_or_doctor_satisfaction(self):
        for name in ("department_performance", "doctor_utilisation", "branch_department_matrix",
                     "department_utilisation", "lead_time_by_department"):
            with (SQL / f"{name}.csv").open(newline="", encoding="utf-8") as handle:
                columns = next(csv.reader(handle))
            self.assertFalse([c for c in columns if "satisf" in c or "survey" in c], name)


# ------------------------------------------------------------------------------------ missing values
class MissingValueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        root = copy_reports(Path(cls.folder.name))
        rewrite(root / "sql" / "monthly_trends.csv", move_january_responses)
        cls.app = run_page(root, view="By month")
        cls.text = page_text(cls.app)
        cls.figs = figures(cls.app)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_page_still_renders(self):
        self.assertEqual([e.message for e in self.app.exception], [])
        self.assertEqual([e.value for e in self.app.error], [])

    def test_a_month_without_responses_is_missing_not_zero(self):
        t = trace(self.figs["Average satisfaction of survey respondents, by month (1-5)"], "Average satisfaction")
        x, y = decode(t["x"]), decode(t["y"])
        self.assertNotIn("Jan<br>n = 0", x)
        self.assertEqual(len(x), 11)
        self.assertNotIn(0.0, y)
        self.assertEqual(self.figs["Average satisfaction of survey respondents, by month (1-5)"]["layout"]["xaxis"]
                         ["categoryarray"][0], "Jan<br>n = 0")           # the slot stays, empty
        table = self.app.dataframe[0].value
        self.assertTrue(math.isnan(table["Average satisfaction (1-5)"].iloc[0]))
        self.assertEqual(table["Survey responses"].iloc[0], 0)
        self.assertIn("January 2025 had no survey responses, so no average is shown for it.", self.text)

    def test_a_zero_response_rate_is_a_real_zero(self):
        t = trace(self.figs["Survey response rate, by month"], "Response rate")
        self.assertEqual(decode(t["y"])[0], 0.0)
        self.assertEqual(t["customdata"][0][1], "\u2014")              # its average is still shown as missing


# ------------------------------------------------------------------------------------ failure handling
class ExperienceFailureTests(unittest.TestCase):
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
        for key in px.SOURCE_KEYS:
            with self.subTest(source=key), tempfile.TemporaryDirectory() as folder:
                root = copy_reports(Path(folder))
                (root / "sql" / f"{key}.csv").unlink()
                self.assert_stopped(run_page(root), f"{key}.csv")

    def test_blank_average_with_responses_stops_the_page(self):
        self.damaged("branch_performance.csv", edit_row(2, avg_satisfaction_respondents=""),
                     "avg_satisfaction_respondents is blank in data row 3", "survey responses")

    def test_non_numeric_average_stops_the_page(self):
        self.damaged("monthly_trends.csv", edit_row(0, avg_satisfaction_respondents="good"),
                     "non-numeric value", "avg_satisfaction_respondents")

    def test_score_outside_the_scale_stops_the_page(self):
        self.damaged("branch_performance.csv", edit_row(0, avg_satisfaction_respondents="6.10"), "outside 1-5")

    def test_rate_outside_0_100_stops_the_page(self):
        self.damaged("monthly_trends.csv", edit_row(3, survey_response_rate_pct="134.19"), "outside 0-100")

    def test_blank_response_count_stops_the_page(self):
        self.damaged("branch_performance.csv", edit_row(1, survey_responses=""), "survey_responses", "data row 2")

    def test_missing_column_stops_the_page(self):
        self.damaged("monthly_trends.csv",
                     lambda f, rows: ([c for c in f if c != "avg_satisfaction_respondents"], rows),
                     "monthly_trends.csv", "avg_satisfaction_respondents")

    def test_responses_that_do_not_add_up_stop_the_page(self):
        self.damaged("branch_performance.csv",
                     lambda f, rows: (f, [dict(r, survey_responses=str(int(r["survey_responses"]) + 1)) if i == 0
                                          else r for i, r in enumerate(rows)]),
                     "survey_responses add up to 29,705", "K26")

    def test_rate_that_is_not_responses_over_completed_stops_the_page(self):
        self.damaged("monthly_trends.csv", edit_row(5, survey_response_rate_pct="40.00"),
                     "survey_response_rate_pct in data row 6")

    def test_averages_that_do_not_match_k28_stop_the_page(self):
        self.damaged("branch_performance.csv",
                     lambda f, rows: (f, [dict(r, avg_satisfaction_respondents="4.60") for r in rows]),
                     "do not match K28")

    def test_inconsistent_k27_stops_the_page(self):
        self.damaged("overall_kpis.csv",
                     lambda f, rows: (f, [dict(r, value="40.00") if r["kpi_id"] == "K27" else r for r in rows]),
                     "K27 is not K26 / K02")

    def test_failed_survey_check_stops_the_page(self):
        self.damaged("data_quality_checks.csv",
                     lambda f, rows: (f, [dict(r, passed="False", violations="3") if r["check_id"] == "S30" else r
                                          for r in rows]),
                     "survey check S30 did not pass")

    def test_missing_kpi_stops_the_page(self):
        self.damaged("overall_kpis.csv", lambda f, rows: (f, [r for r in rows if r["kpi_id"] != "K28"]), "K28")


# ------------------------------------------------------------------------------------ data boundary
class ExperienceSourceTests(unittest.TestCase):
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
        self.assertEqual(sorted(set(loaded)), sorted(px.SOURCE_KEYS))
        self.assertTrue(all(data.SOURCES[key].path.startswith("sql/") for key in loaded))

    def test_sources_listed_on_the_page_match_the_registry(self):
        self.assertEqual(px.SOURCES, tuple(f"reports/{data.SOURCES[k].path}" for k in px.SOURCE_KEYS))

    def test_loading_does_not_change_the_cached_frames(self):
        before = data.load("monthly_trends").copy()
        px.load_all()
        pd.testing.assert_frame_equal(data.load("monthly_trends"), before)


# ------------------------------------------------------------------------------------ logic
class ExperienceLogicTests(unittest.TestCase):
    def test_score_and_missing_formatting(self):
        self.assertEqual(px.score(4.38), "4.38 / 5")
        self.assertEqual(px.score(float("nan")), "\u2014")
        self.assertEqual(px.score(None), "\u2014")

    def test_extremes_keep_ties_and_skip_blanks(self):
        rows = pd.DataFrame({"name": ["A", "B", "C", "D"], "average": [4.4, float("nan"), 4.3, 4.4]})
        (low, low_names), (high, high_names) = px.extremes(rows, "average")
        self.assertEqual((low, low_names), (4.3, ["C"]))
        self.assertEqual((high, high_names), (4.4, ["A", "D"]))
        self.assertEqual(px.names(["A", "D"]), "A and D")
        self.assertEqual(px.names(["A", "B", "C"]), "A, B and C")

    def test_spread_sentence_with_equal_values(self):
        rows = pd.DataFrame({"name": ["A", "B"], "average": [4.4, 4.4]})
        self.assertEqual(px.spread_sentence(rows, "branch"), "every branch averaged 4.40 / 5")

    def test_upper_first_keeps_proper_names(self):
        self.assertEqual(px.upper_first("by branch, from 4.36 / 5 (Galle)"), "By branch, from 4.36 / 5 (Galle)")


if __name__ == "__main__":
    unittest.main()
