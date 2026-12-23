"""Revenue & Collections page tests (src/dashboard/views/revenue_collections.py, Phase 4B-4).

Run from the project root:
    python -m unittest discover -s tests -p test_dashboard_revenue_collections.py -v

The committed CSVs are read here independently (standard library csv and Decimal), not through the
dashboard's loader, and the page is checked against them:
  1 the page renders with the synthetic-data notice, its sources and its financial caveats
  2 KPI values and definitions, in consistent LKR formatting
  3 the takeaway sentences and a number audit of the whole page text
  4 every chart's data and hover labels, for every breakdown dimension
  5 wording: pending is never overdue or certain to be collected; the estimate is never lost revenue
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
from dashboard.views import revenue_collections as rc  # noqa: E402

APP = PROJECT_ROOT / "src" / "dashboard" / "app.py"
PAGE = "views/revenue_collections.py"
SQL = PROJECT_ROOT / "reports" / "sql"
FILES = {key: SQL / f"{key}.csv" for key in rc.SOURCE_KEYS}

# Numbers in the page's fixed wording: "Section 4", "Module 1/7", "2025", "0%" (axis start).
STATIC_NUMBERS = {Decimal(n) for n in ("0", "1", "4", "7", "2025")}
NUMBER = re.compile(r"(?<![A-Za-z_\d.])-?\d[\d,]*(?:\.\d+)?")
LKR_TOKEN = re.compile(r"LKR [^ ,.;)]*[\d,.]*\d(?: [KMB]\b)?")
LKR_VALID = re.compile(r"LKR (?:\d{1,3}(?:,\d{3})*\.\d{2}|\d{1,3}\.\d [MB])$")


# ------------------------------------------------------------------------------------ helpers
def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def D(text) -> Decimal:
    return Decimal(str(text))


def lkr(value) -> str:
    return f"LKR {D(value).quantize(Decimal('0.01'), ROUND_HALF_UP):,}"


def lkr_m(value) -> str:
    return f"LKR {(D(value) / 1_000_000).quantize(Decimal('0.1'), ROUND_HALF_UP)} M"


def pct2(value) -> str:
    return f"{D(value).quantize(Decimal('0.01'), ROUND_HALF_UP)}%"


def count(text) -> str:
    return f"{int(D(text)):,}"


def floats(rows, column) -> list[float]:
    return [float(r[column]) for r in rows]


def decode(values) -> list:
    if isinstance(values, dict) and "bdata" in values:
        array = np.frombuffer(base64.b64decode(values["bdata"]), dtype=np.dtype(values["dtype"]))
        return array.reshape(values["shape"]).tolist() if "shape" in values else array.tolist()
    return list(values)


def run_page(reports_dir: Path | None = None, dimension: str | None = None):
    from streamlit.testing.v1 import AppTest
    previous = data.REPORTS_DIR
    if reports_dir is not None:
        data.REPORTS_DIR = reports_dir
    try:
        app = AppTest.from_file(str(APP), default_timeout=60).run()
        app.switch_page(PAGE).run()
        if dimension is not None:
            app.selectbox(key="rev_dimension").set_value(dimension).run()
    finally:
        data.REPORTS_DIR = previous
    return app


def page_text(app) -> str:
    blocks = [m.value for m in app.markdown if "<style>" not in m.value]
    inline = re.sub(r"</?(?:strong|em|b)>", "", " ".join(blocks))       # bold text stays inside its sentence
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


class Sources:
    rows = {key: read_rows(path) for key, path in FILES.items()}
    kpis = {r["kpi_id"]: r for r in rows["overall_kpis"]}
    breakdown = rows["revenue_breakdown"]
    estimate = rows["estimated_noshow_billing_by_dept"]
    monthly = rows["monthly_trends"]
    dimensions = list(dict.fromkeys(r["dimension"] for r in breakdown))

    @classmethod
    def dimension_rows(cls, dimension):
        return [r for r in cls.breakdown if r["dimension"] == dimension]

    @classmethod
    def value(cls, kpi_id):
        return D(cls.kpis[kpi_id]["value"])

    @staticmethod
    def category_hover(r) -> list[str]:
        return [r["category"], lkr(r["billed_lkr"]), lkr(r["collected_lkr"]), lkr(r["pending_billed_lkr"]),
                pct2(r["collection_rate_pct"]), pct2(r["share_of_billed_pct"]), count(r["completed_visits"]),
                lkr(r["avg_bill_per_visit_lkr"])]


# ------------------------------------------------------------------------------------ page tests
class RevenuePageTests(unittest.TestCase, Sources):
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
        self.assertIn("Billing, collections and pending balances", self.text)
        self.assertEqual(len(self.figs), 6)

    def test_synthetic_notice_and_sources_are_shown(self):
        self.assertIn("Synthetic data.", self.text)
        self.assertIn("not live data", self.text)
        self.assertIn(data.SYNTHETIC_NOTE, self.text)
        for path in rc.SOURCES:
            self.assertIn(path, self.text)

    def test_financial_caveats_are_stated(self):
        for phrase in (
                "not an overdue-receivables figure",                               # K22's stored definition
                "Pending is not overdue.",
                "it cannot say how old a pending balance is, whether it is late, or how much of it will be collected",
                "The no-show figure is an estimate, not lost revenue.",
                "ESTIMATE, not confirmed lost revenue",                            # K25's stored definition
                "ESTIMATE: potential billing, not confirmed lost revenue",         # the CSV note column
                "Cancellations are not included.",
                "It is not part of the billed, collected or pending amounts above.",
                "They are shown one at a time and never added together",
                "collection rates are stored values, never averages of other rates",
                "No recommendations are made.",
                "Collected (", ") plus pending (", ") equals billed (",
                "no payment dates exist"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    # ---------------------------------------------------------------- 5 wording
    def test_pending_is_never_called_overdue_or_certain(self):
        for sentence in sentences(self.text):
            lowered = sentence.lower()
            if "overdue" in lowered:
                self.assertRegex(lowered, r"\bnot\b", sentence)
        lowered = self.text.lower()
        for phrase in ("recoverable", "will be recovered", "will be collected", "fully collectable", "bad debt",
                       "write-off", "written off", "in arrears"):
            if phrase == "will be collected":
                self.assertNotRegex(lowered, r"(?<!how much of it )will be collected")
            else:
                self.assertNotIn(phrase, lowered)

    def test_estimate_is_never_called_lost_revenue(self):
        for sentence in sentences(self.text):
            if re.search(r"lost revenue|money that was lost|revenue loss|lost income", sentence, re.IGNORECASE):
                self.assertRegex(sentence, r"\bnot\b", sentence)
        for title in self.figs:
            if "no-shows" in title:
                self.assertIn("estimate, not lost revenue", title)

    def test_no_financial_recommendations(self):
        for sentence in sentences(self.text):
            if re.search(r"\b(recommend\w*|should (?:increase|reduce|raise|cut|chase)|we advise)\b", sentence,
                         re.IGNORECASE):
                self.assertRegex(sentence, r"(?i)\b(no|not)\b", sentence)

    # ---------------------------------------------------------------- 2 KPIs and LKR formatting
    def test_amount_cards_show_compact_and_full_values_with_definitions(self):
        for kpi_id in ("K20", "K21", "K22", "K25"):
            row = self.kpis[kpi_id]
            with self.subTest(kpi=kpi_id):
                self.assertIn(f'<div class="mi-kpi-value">{lkr_m(row["value"])}</div>', self.cards)
                self.assertIn(f"{lkr(row['value'])}. {row['definition']}", self.text)
                self.assertIn(html.escape(row["kpi"]), self.cards)

    def test_small_amount_and_rate_cards_keep_full_values(self):
        self.assertIn(f'<div class="mi-kpi-value">{lkr(self.kpis["K24"]["value"])}</div>', self.cards)
        self.assertIn(f'<div class="mi-kpi-value">{pct2(self.kpis["K23"]["value"])}</div>', self.cards)
        self.assertNotIn(" K</div>", self.cards)

    def test_every_lkr_amount_uses_one_of_the_two_formats(self):
        amounts = LKR_TOKEN.findall(self.text)
        self.assertGreater(len(amounts), 15)
        self.assertEqual([a for a in amounts if not LKR_VALID.match(a)], [])

    def test_composition_chart_splits_billed_into_collected_and_pending(self):
        fig = self.figs["Billed amount, split into collected and pending"]
        self.assertEqual(decode(trace(fig, "Collected")["x"]), [float(self.value("K21"))])
        self.assertEqual(decode(trace(fig, "Pending")["x"]), [float(self.value("K22"))])
        self.assertEqual(self.value("K21") + self.value("K22"), self.value("K20"))
        self.assertEqual(trace(fig, "Pending")["customdata"],
                         [["Pending", lkr(self.value("K22")), lkr(self.value("K20"))]])
        self.assertEqual(fig["layout"]["barmode"], "stack")

    # ---------------------------------------------------------------- 3 sentences and number audit
    def test_takeaways_quote_the_sources(self):
        departments = self.dimension_rows("Department")
        top_share = max(departments, key=lambda r: D(r["share_of_billed_pct"]))
        top_bill = max(departments, key=lambda r: D(r["avg_bill_per_visit_lkr"]))
        comparable = [r for r in self.breakdown if r["dimension"] != rc.STATUS_DIMENSION]
        low, high = (min(comparable, key=lambda r: D(r["collection_rate_pct"])),
                     max(comparable, key=lambda r: D(r["collection_rate_pct"])))
        low_m = min(self.monthly, key=lambda r: D(r["collection_rate_pct"]))
        high_m = max(self.monthly, key=lambda r: D(r["collection_rate_pct"]))
        expected = [
            f"{lkr_m(self.value('K20'))} was billed for completed visits and {pct2(self.value('K23'))} of it was "
            f"collected ({lkr(self.value('K21'))}). The remaining {lkr(self.value('K22'))} is pending: billed but not "
            "yet collected, not an overdue amount.",
            f"collection rates ranged from {pct2(low['collection_rate_pct'])} ({low['category']}) to "
            f"{pct2(high['collection_rate_pct'])} ({high['category']}), and by month from "
            f"{pct2(low_m['collection_rate_pct'])} ({low_m['month_name']}) to {pct2(high_m['collection_rate_pct'])} "
            f"({high_m['month_name']}).",
            f"{top_share['category']} had the largest share of billing ({pct2(top_share['share_of_billed_pct'])})",
            f"{top_bill['category']} had the highest average bill per visit ({lkr(top_bill['avg_bill_per_visit_lkr'])}), "
            f"against {lkr(self.value('K24'))} for the network.",
            f"No-shows are linked to an estimated {lkr(self.value('K25'))} of potential billing.",
        ]
        for sentence in expected:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, self.text)

    def test_monthly_and_estimate_captions_quote_the_sources(self):
        low = min(self.monthly, key=lambda r: D(r["billed_lkr"]))
        high = max(self.monthly, key=lambda r: D(r["billed_lkr"]))
        self.assertIn(f"Monthly billing ranged from {lkr(low['billed_lkr'])} ({low['month_name']}) to "
                      f"{lkr(high['billed_lkr'])} ({high['month_name']}).", self.text)
        rows_total = sum(D(r["estimated_potential_billing_lkr"]) for r in self.estimate)
        self.assertIn(f"add up to {lkr(rows_total)}, against {lkr(self.value('K25'))} in K25", self.text)
        self.assertLessEqual(abs(rows_total - self.value("K25")), Decimal("0.01"))

    def test_every_number_on_the_page_comes_from_a_source(self):
        allowed = set(STATIC_NUMBERS)
        for rows in self.rows.values():
            for row in rows:
                for cell in row.values():
                    try:
                        allowed.add(Decimal(cell))
                    except ArithmeticError:
                        allowed.update(Decimal(t.replace(",", "")) for t in NUMBER.findall(cell))
        for kpi_id in ("K20", "K21", "K22", "K25"):                            # compact card values
            allowed.add((self.value(kpi_id) / 1_000_000).quantize(Decimal("0.1"), ROUND_HALF_UP))
        allowed.add(sum(D(r["estimated_potential_billing_lkr"]) for r in self.estimate))   # rounded-row total
        allowed.add(Decimal(len(self.dimension_rows(self.dimensions[0]))))     # "The 4 rows"
        found = NUMBER.findall(self.text)
        self.assertGreater(len(found), 30)
        unexplained = [t for t in found if Decimal(t.replace(",", "")) not in allowed]
        self.assertEqual(unexplained, [])

    # ---------------------------------------------------------------- 4 charts
    def test_monthly_amounts_chart(self):
        fig = self.figs["Billed per month, split into collected and pending (LKR)"]
        for name, column in (("Collected", "collected_lkr"), ("Pending", "pending_billed_lkr")):
            t = trace(fig, name)
            self.assertEqual(decode(t["x"]), [r["month_name"][:3] for r in self.monthly])
            self.assertEqual(decode(t["y"]), floats(self.monthly, column))
            self.assertEqual(t["customdata"], [[f"{r['month_name']} {r['month_start'][:4]}", lkr(r[column]),
                                                lkr(r["billed_lkr"])] for r in self.monthly])

    def test_monthly_rate_chart_uses_the_stored_rates(self):
        fig = self.figs["Collection rate by month"]
        t = trace(fig, "Collection rate")
        self.assertEqual(decode(t["y"]), floats(self.monthly, "collection_rate_pct"))
        self.assertEqual([h[1:] for h in t["customdata"]],
                         [[pct2(r["collection_rate_pct"]), lkr(r["collected_lkr"]), lkr(r["billed_lkr"])]
                          for r in self.monthly])
        line = reference_line(fig)
        self.assertEqual((line["y0"], line["y1"]), (float(self.value("K23")),) * 2)
        self.assertEqual(fig["layout"]["yaxis"]["range"], [0, 100])

    def test_estimate_chart(self):
        fig = self.figs["Estimated potential billing linked to no-shows, by department (estimate, not lost revenue)"]
        t = trace(fig, "Estimated potential billing")
        ordered = sorted(self.estimate, key=lambda r: -D(r["estimated_potential_billing_lkr"]))
        self.assertEqual(decode(t["y"]), [r["department_name"] for r in ordered])
        self.assertEqual(decode(t["x"]), floats(ordered, "estimated_potential_billing_lkr"))
        self.assertEqual(t["customdata"], [[r["department_name"], lkr(r["estimated_potential_billing_lkr"]),
                                            count(r["no_shows"]), lkr(r["avg_bill_per_completed_visit_lkr"]),
                                            pct2(r["share_of_estimate_pct"])] for r in ordered])
        self.assertTrue(t["hovertemplate"].startswith("%{customdata[0]}<br>ESTIMATE:"))
        self.assertEqual(t["marker"]["pattern"]["shape"], "/")    # hatched: visibly not an actual amount

    def test_tables_hold_the_stored_values(self):
        monthly, breakdown, estimate = (frame.value for frame in self.app.dataframe)
        self.assertEqual(list(monthly["Pending (LKR)"]), floats(self.monthly, "pending_billed_lkr"))
        rows = self.dimension_rows(self.dimensions[0])
        self.assertEqual(list(breakdown["Collection rate %"]), floats(rows, "collection_rate_pct"))
        self.assertEqual(list(estimate["ESTIMATED potential billing (LKR)"]),
                         sorted(floats(self.estimate, "estimated_potential_billing_lkr"), reverse=True))
        self.assertTrue(all(note.startswith("ESTIMATE") for note in estimate["Note"]))


class RevenueDimensionTests(unittest.TestCase, Sources):
    def assert_dimension(self, app, dimension):
        self.assertEqual([e.message for e in app.exception], [])
        figs, text = figures(app), page_text(app)
        rows = self.dimension_rows(dimension)
        amounts = figs[f"Billed by {dimension}, split into collected and pending (LKR)"]
        for name, column in (("Collected", "collected_lkr"), ("Pending", "pending_billed_lkr")):
            t = trace(amounts, name)
            self.assertEqual(decode(t["y"]), [r["category"] for r in rows])
            self.assertEqual(decode(t["x"]), floats(rows, column))
            self.assertEqual(t["customdata"], [self.category_hover(r) for r in rows])
        rates = figs[f"Collection rate by {dimension}"]
        t = trace(rates, "Collection rate")
        self.assertEqual(decode(t["x"]), floats(rows, "collection_rate_pct"))
        line = reference_line(rates)
        self.assertEqual((line["x0"], line["x1"]), (float(self.value("K23")),) * 2)
        self.assertIn(f"The {len(rows)} rows add up to the network billed total of {lkr(self.value('K20'))} (K20)",
                      text)
        self.assertIn(rc.DIMENSION_NOTES[dimension], text)

    def test_every_dimension_can_be_selected(self):
        for dimension in self.dimensions:
            with self.subTest(dimension=dimension):
                self.assert_dimension(run_page(dimension=dimension), dimension)

    def test_each_dimension_adds_up_to_the_network_totals(self):
        for dimension in self.dimensions:
            rows = self.dimension_rows(dimension)
            for column, kpi_id in (("billed_lkr", "K20"), ("collected_lkr", "K21"), ("pending_billed_lkr", "K22")):
                self.assertEqual(sum(D(r[column]) for r in rows), self.value(kpi_id), (dimension, column))

    def test_payment_status_and_insurance_captions(self):
        text = page_text(run_page(dimension=rc.STATUS_DIMENSION))
        self.assertIn("100% and 0% by definition, not a finding", text)
        text = page_text(run_page(dimension=rc.INSURANCE_DIMENSION))
        self.assertIn("It is not the same as the 'Insurance claim' payment method", text)


# ------------------------------------------------------------------------------------ failure handling
class RevenueFailureTests(unittest.TestCase):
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
        for key in rc.SOURCE_KEYS:
            with self.subTest(source=key), tempfile.TemporaryDirectory() as folder:
                root = copy_reports(Path(folder))
                (root / "sql" / f"{key}.csv").unlink()
                self.assert_stopped(run_page(root), f"{key}.csv")

    def test_blank_amount_stops_the_page(self):
        self.damaged("revenue_breakdown.csv",
                     lambda f, rows: (f, [dict(r, billed_lkr="" if i == 3 else r["billed_lkr"]) for i, r in enumerate(rows)]),
                     "revenue_breakdown.csv", "billed_lkr", "data row 4")

    def test_non_numeric_estimate_stops_the_page(self):
        self.damaged("estimated_noshow_billing_by_dept.csv",
                     lambda f, rows: (f, [dict(r, estimated_potential_billing_lkr="about 6M") if i == 0 else r
                                          for i, r in enumerate(rows)]),
                     "estimated_noshow_billing_by_dept.csv", "estimated_potential_billing_lkr")

    def test_missing_column_stops_the_page(self):
        self.damaged("monthly_trends.csv", lambda f, rows: ([c for c in f if c != "collected_lkr"], rows),
                     "monthly_trends.csv", "collected_lkr")

    def test_dimension_that_does_not_add_up_stops_the_page(self):
        def change(fields, rows):
            first = next(i for i, r in enumerate(rows) if r["dimension"] == "Department")
            r = rows[first]
            rows[first] = dict(r, billed_lkr=f"{D(r['billed_lkr']) + 100:.2f}", pending_billed_lkr=f"{D(r['pending_billed_lkr']) + 100:.2f}")
            return fields, rows
        self.damaged("revenue_breakdown.csv", change, "revenue_breakdown.csv (Department)", "billed_lkr", "K20")

    def test_pending_that_is_not_billed_minus_collected_stops_the_page(self):
        def change(fields, rows):          # totals still match; only the row identity breaks
            a, b = 0, 1
            rows[a] = dict(rows[a], collected_lkr=f"{D(rows[a]['collected_lkr']) + 5:.2f}")
            rows[b] = dict(rows[b], collected_lkr=f"{D(rows[b]['collected_lkr']) - 5:.2f}")
            return fields, rows
        self.damaged("revenue_breakdown.csv", change, "pending is not billed minus collected", "data row")

    def test_months_that_do_not_add_up_stop_the_page(self):
        self.damaged("monthly_trends.csv", lambda f, rows: (f, rows[:-1]), "monthly_trends.csv", "K20")

    def test_estimate_that_does_not_match_k25_stops_the_page(self):
        self.damaged("estimated_noshow_billing_by_dept.csv",
                     lambda f, rows: (f, [dict(r, estimated_potential_billing_lkr=f"{D(r['estimated_potential_billing_lkr']) + 10:.2f}")
                                          if i == 0 else r for i, r in enumerate(rows)]),
                     "estimated_noshow_billing_by_dept.csv", "K25")

    def test_completed_visits_that_do_not_add_up_stop_the_page(self):
        self.damaged("revenue_breakdown.csv",
                     lambda f, rows: (f, [dict(r, completed_visits=str(int(r["completed_visits"]) + 1)) if i == 0 else r
                                          for i, r in enumerate(rows)]),
                     "completed visits do not add up to K02")

    def test_missing_kpi_stops_the_page(self):
        self.damaged("overall_kpis.csv", lambda f, rows: (f, [r for r in rows if r["kpi_id"] != "K25"]), "K25")


# ------------------------------------------------------------------------------------ data boundary
class RevenueSourceTests(unittest.TestCase):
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
        self.assertEqual(sorted(set(loaded)), sorted(set(rc.SOURCE_KEYS) | set(data.SHELL_SOURCE_KEYS)))
        self.assertTrue(all(data.SOURCES[key].path.startswith("sql/") for key in loaded))

    def test_sources_listed_on_the_page_match_the_registry(self):
        self.assertEqual(rc.SOURCES, tuple(f"reports/{data.SOURCES[k].path}" for k in rc.SOURCE_KEYS))


# ------------------------------------------------------------------------------------ logic and formatting
def kpis(**values):
    return {kpi_id: {"value": float(v), "unit": "LKR", "name": kpi_id, "definition": ""} for kpi_id, v in values.items()}


class RevenueLogicTests(unittest.TestCase):
    def test_lkr_formats(self):
        self.assertEqual(rc.lkr(406020084.02), "LKR 406,020,084.02")
        self.assertEqual(rc.lkr(0), "LKR 0.00")
        self.assertEqual(rc.lkr_short(406020084.02), "LKR 406.0 M")
        self.assertEqual(rc.lkr_short(4672.97), "LKR 4,672.97")     # below a million: never "LKR 4.7 K"
        self.assertEqual(rc.lkr_short(999999.99), "LKR 999,999.99")
        self.assertEqual(rc.lkr(float("nan")), "\u2014")

    def test_rounding_tolerance_is_half_a_cent_per_row(self):
        self.assertTrue(rc._close(100.00, 100.01, 2))
        self.assertTrue(rc._close(100.00, 100.00, 1))
        self.assertFalse(rc._close(100.00, 100.02, 2))
        self.assertFalse(rc._close(100.00, 100.01, 1))

    def test_check_amounts(self):
        k = kpis(K20=150, K21=140, K22=10)
        good = pd.DataFrame([{"billed_lkr": 100, "collected_lkr": 95, "pending_billed_lkr": 5},
                             {"billed_lkr": 50, "collected_lkr": 45, "pending_billed_lkr": 5}])
        rc.check_amounts(good, k, "x")
        swapped = good.assign(collected_lkr=[96, 44])           # same total, broken rows
        with self.assertRaisesRegex(data.SchemaError, "pending is not billed minus collected in data row 1"):
            rc.check_amounts(swapped, k, "x")
        short = good.iloc[:1]
        with self.assertRaisesRegex(data.SchemaError, "billed_lkr add up to LKR 100.00, not the LKR 150.00 in K20"):
            rc.check_amounts(short, k, "x")

    def test_estimate_order_is_descending_and_stable(self):
        rows = pd.DataFrame([{"department_name": n, "estimated_potential_billing_lkr": v} for n, v in
                             (("A", 1.0), ("B", 3.0), ("C", 1.0))])
        self.assertEqual(list(rc.estimate_order(rows)["department_name"]), ["B", "A", "C"])

    def test_dimension_caption_quotes_k20_not_a_resum(self):
        rows = pd.DataFrame([{"billed_lkr": 1.0}, {"billed_lkr": 2.0}])
        text = rc.dimension_caption(rows, "Branch", kpis(K20=406020084.02))
        self.assertIn("The 2 rows add up to the network billed total of LKR 406,020,084.02 (K20)", text)
        self.assertTrue(text.startswith(rc.DIMENSION_NOTES["Branch"]))

    def test_every_dimension_in_the_data_has_a_note(self):
        self.assertEqual(set(Sources.dimensions), set(rc.DIMENSION_NOTES))


if __name__ == "__main__":
    unittest.main()
