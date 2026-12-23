"""Forecast Accuracy page tests (src/dashboard/views/forecast_accuracy.py, Phase 4B-7).

Run from the project root:
    python -m unittest discover -s tests -p test_dashboard_forecast_accuracy.py -v

The committed Module 5 outputs are read here independently (json and csv from the standard library, sums in
plain Python), not through the dashboard's loader, and the page is checked against them:
  1 the page renders with the synthetic-data notice, its sources and the backtest-only caveats
  2 the reference figures (3.32 / 6.93 / 9.46 / 18.79 % WAPE, MASE 0.729, bias +0.55 %) match the source
  3 WAPE and bias recomputed from every stored forecast and actual; definitions present in the Module 5 document
  4 every chart's data and hover labels, for each level and a chosen series at each level
  5 wording: no live-service or 2026 claims, no roster-improvement claim, clinic weakness stated, no intervals drawn
  6 missing files, missing fields, invalid values and inconsistent forecast/actual totals stop the page
  7 only the five registered Module 5 outputs are read (no Module 6 optimisation outputs)
Read-only: the committed reports are never written; damaged copies are made in temporary folders.
"""

from __future__ import annotations

import base64
import csv
import html
import json
import re
import shutil
import statistics
import tempfile
import unittest
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import numpy as np

from helpers import PROJECT_ROOT

from dashboard import data  # noqa: E402
from dashboard.views import forecast_accuracy as fa  # noqa: E402

APP = PROJECT_ROOT / "src" / "dashboard" / "app.py"
PAGE = "views/forecast_accuracy.py"
FORECASTING = PROJECT_ROOT / "reports" / "forecasting"
METRICS_FILE = FORECASTING / "final_test_metrics.json"
COMPARISON_FILE = FORECASTING / "model_comparison_test.csv"
SERIES_FILE = FORECASTING / "metrics_by_series_test.csv"
HORIZON_FILE = FORECASTING / "metrics_by_horizon_test.csv"
FORECAST_FILE = FORECASTING / "forecasts_selected_test.csv"
DESIGN_DOC = PROJECT_ROOT / "docs" / "MODULE5_DEMAND_FORECASTING.md"
LEVEL_KEYS = ("total", "branch", "department", "branch_department")

NUMBER = re.compile(r"(?<![A-Za-z_\d.])[-+−]?\d[\d,]*(?:\.\d+)?")
# Fixed wording: Section 7, Modules 1/5/6, horizons 1-7, 4 same weekdays, 4 levels/branches, 8 departments, 32 clinics,
# 11 models, 2% tie rule, 10% / ten in the WAPE example, 80% / 95% interval names, dates (1 Jan, 13/14 Sep, 7/8 Nov,
# 31 Dec, 2025, 2026), and 0.00 (horizon spread).
STATIC = {Decimal(n) for n in ("0", "0.00", "1", "2", "4", "5", "6", "7", "8", "10", "11", "13", "14", "31", "32", "45",
                               "80", "95", "2025", "2026")}


# ------------------------------------------------------------------------------------ helpers
def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def D(value) -> Decimal:
    return Decimal(str(value))


def q(value, places: str) -> Decimal:
    return D(value).quantize(Decimal(places), ROUND_HALF_UP)


def p2(value) -> str:
    return f"{q(value, '0.01')}%"


def s2(value) -> str:
    v = q(value, "0.01")
    return f"{'+' if v > 0 else '−' if v < 0 else ''}{abs(v)}%"


def m3(value) -> str:
    return str(q(value, "0.001"))


def decode(values) -> list:
    if isinstance(values, dict) and "bdata" in values:
        array = np.frombuffer(base64.b64decode(values["bdata"]), dtype=np.dtype(values["dtype"]))
        return array.reshape(values["shape"]).tolist() if "shape" in values else array.tolist()
    return list(values)


def run_page(reports_dir: Path | None = None, level: str | None = None, series: str | None = None):
    from streamlit.testing.v1 import AppTest
    previous = data.REPORTS_DIR
    if reports_dir is not None:
        data.REPORTS_DIR = reports_dir
    try:
        app = AppTest.from_file(str(APP), default_timeout=90).run()
        app.switch_page(PAGE).run()
        if level is not None:
            app.radio(key="fc_level").set_value(fa.LEVELS[level]).run()
            if series is not None:
                app.selectbox(key=f"fc_series_{level}").set_value(series).run()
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


def sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.;:])\s+", text)


def copy_reports(folder: Path) -> Path:
    shutil.copytree(FORECASTING, folder / "forecasting", ignore=shutil.ignore_patterns("figures"))
    return folder


def guard(path: Path) -> None:
    assert not path.resolve().is_relative_to(FORECASTING.resolve()), "refusing to modify a committed report"


def rewrite_json(path: Path, change) -> None:
    guard(path)
    content = json.loads(path.read_text(encoding="utf-8"))
    change(content)
    path.write_text(json.dumps(content), encoding="utf-8")


def rewrite_csv(path: Path, change) -> None:
    guard(path)
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fields, rows = list(reader.fieldnames), list(reader)
    fields, rows = change(fields, rows)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


_METRICS = json.loads(METRICS_FILE.read_text(encoding="utf-8"))
_MODEL = _METRICS["selection"]["selected_model"]


class Sources:
    metrics = _METRICS
    sel = _METRICS["test_selected"]
    fb = _METRICS["test_fallback"]
    model = _MODEL
    comparison = read_rows(COMPARISON_FILE)
    series = [r for r in read_rows(SERIES_FILE) if r["model"] == _MODEL]
    horizon = [r for r in read_rows(HORIZON_FILE) if r["model"] == _MODEL]
    forecasts = read_rows(FORECAST_FILE)

    @classmethod
    def level_series(cls, level):
        return [r for r in cls.series if r["series_level"] == level]

    @classmethod
    def daily(cls, row):
        return float(row["actual_total"]) / float(row["n"])

    @classmethod
    def next_day(cls, series_id):
        rows = [r for r in cls.forecasts if r["series_id"] == series_id and r["horizon"] == "1"]
        return sorted(rows, key=lambda r: r["target_date"])


# ------------------------------------------------------------------------------------ page tests
class ForecastPageTests(unittest.TestCase, Sources):
    @classmethod
    def setUpClass(cls):
        cls.app = run_page()
        cls.text = page_text(cls.app)
        cls.cards = " ".join(m.value for m in cls.app.markdown if "mi-kpi" in m.value)
        cls.figs = figures(cls.app)

    # ---------------------------------------------------------------- 1 rendering
    def test_renders_without_errors(self):
        self.assertEqual([e.message for e in self.app.exception], [])
        self.assertEqual([e.value for e in self.app.error], [])
        self.assertEqual(len(self.figs), 5)

    def test_synthetic_notice_sources_and_backtest_label(self):
        self.assertIn("Synthetic data.", self.text)
        self.assertIn(data.SYNTHETIC_NOTE, self.text)
        for path in fa.SOURCES:
            self.assertIn(path, self.text)
        self.assertIn("A historical backtest, not a live forecast and not a prediction for 2026.", self.text)
        self.assertIn("Nothing here predicts 2026.", self.text)

    # ---------------------------------------------------------------- 2 reference figures
    def test_reference_figures_match_the_source_and_cards(self):
        expected = {"Network WAPE": ("wape_pct_total", "3.32%"), "Branch WAPE": ("wape_pct_branch", "6.93%"),
                    "Department WAPE": ("wape_pct_department", "9.46%"),
                    "Clinic WAPE": ("wape_pct_branch_department", "18.79%")}
        for label, (field, shown) in expected.items():
            with self.subTest(card=label):
                self.assertEqual(p2(self.sel[field]), shown)
                self.assertIn(f'{label}</div><div class="mi-kpi-value">{shown}</div>', self.cards)
        self.assertEqual(m3(self.sel["level_balanced_mase"]), "0.729")
        self.assertIn('Level-balanced MASE</div><div class="mi-kpi-value">0.729</div>', self.cards)
        self.assertEqual(s2(self.sel["network_bias_pct"]), "+0.55%")
        self.assertIn('Network bias</div><div class="mi-kpi-value">+0.55%</div>', self.cards)

    def test_clinic_wape_card_is_highlighted_in_the_first_row(self):
        self.assertIn("mi-hero mi-n6 mi-lead4", self.cards)
        order = [self.cards.index(f"{label}</div>") for label in
                 ("Network WAPE", "Branch WAPE", "Department WAPE", "Clinic WAPE", "Level-balanced MASE")]
        self.assertEqual(order, sorted(order))                    # clinic is the fourth card: end of row one
        clinic = self.cards[self.cards.rindex('<div class="mi-kpi ', 0, self.cards.index("Clinic WAPE</div>")):]
        clinic = clinic[:clinic.index("Clinic WAPE")]
        self.assertIn("mi-highlight", clinic)
        self.assertIn(f"--mi-accent: {fa.LEVEL_COLOURS['branch_department']}", self.cards)
        self.assertEqual(self.cards.count('mi-highlight" style='), 1)          # one card only (CSS aside)

    # ---------------------------------------------------------------- 3 recalculation and definitions
    def test_level_wape_and_bias_recompute_from_every_forecast(self):
        absolute, signed, actual = defaultdict(float), defaultdict(float), defaultdict(float)
        for r in self.forecasts:
            error = float(r["forecast"]) - float(r["actual"])
            absolute[r["series_level"]] += abs(error)
            signed[r["series_level"]] += error
            actual[r["series_level"]] += float(r["actual"])
        for level in LEVEL_KEYS:
            self.assertAlmostEqual(100 * absolute[level] / actual[level], self.sel[f"wape_pct_{level}"], places=3)
        self.assertAlmostEqual(100 * signed["total"] / actual["total"], self.sel["network_bias_pct"], places=3)
        network = [r for r in self.forecasts if r["series_level"] == "total"]
        mae = sum(abs(float(r["forecast"]) - float(r["actual"])) for r in network) / len(network)
        self.assertAlmostEqual(mae, self.sel["network_mae"], places=3)

    def test_forecasts_are_the_same_at_every_horizon(self):
        by_target = defaultdict(set)
        for r in self.forecasts:
            by_target[(r["series_id"], r["target_date"])].add(r["forecast"])
        self.assertTrue(all(len(v) == 1 for v in by_target.values()))
        self.assertIn("This model gives the same forecast for a date at every horizon from 1 to 7 days", self.text)

    def test_definitions_appear_in_the_module5_document(self):
        doc = DESIGN_DOC.read_text(encoding="utf-8")
        for fact in ("| WAPE | Σ\\|error\\| ÷ Σactual |", "Σ(forecast − actual) ÷ Σactual | Systematic over- (+) or "
                     "under- (−) forecasting", "MAE ÷ MAE of the 7-day seasonal naive on the training period (per series)",
                     "**< 1 means better than \"same as last week\"**", "| Train | 2025-01-01 → 09-13",
                     "| Validation | 09-14 → 11-07", "| Test | 11-08 → 12-31", "Only network operating days are scored.",
                     "each branch–department clinic", "**number of bookings for a date, whatever happened later**",
                     "**The selected rule did worse on test than on validation.**",
                     "**The selection was not changed after seeing the test results.**"):
            with self.subTest(fact=fact[:40]):
                self.assertIn(fact, doc)
        self.assertIn("Train 1 Jan – 13 Sep 2025, validation 14 Sep – 7 Nov, test 8 Nov – 31 Dec.", self.text)

    def test_takeaways_quote_the_sources(self):
        clinics = self.level_series("branch_department")
        low = min(clinics, key=lambda r: float(r["wape_pct"]))
        high = max(clinics, key=lambda r: float(r["wape_pct"]))
        worst = max(self.series, key=lambda r: float(r["mase"]))
        ordered = sorted(self.comparison, key=lambda r: float(r["level_balanced_mase"]))
        rank = [r["model"] for r in ordered].index(self.model) + 1
        fb_rank = [r["model"] for r in ordered].index(self.fb["model"]) + 1
        self.assertEqual((rank, fb_rank), (7, 3))
        self.assertTrue(all(float(r["mase"]) < 1 for r in self.series))
        for sentence in (
                f"WAPE {p2(self.sel['network_wape_pct'])}, an average miss of {q(self.sel['network_mae'], '0.1')} "
                f"bookings a day, with a bias of {s2(self.sel['network_bias_pct'])}.",
                f"Individual clinics ranged from {p2(low['wape_pct'])} ({low['series_name']}) to {p2(high['wape_pct'])} "
                f"({high['series_name']}).",
                f"Every one of the {len(self.series)} series beat the same-weekday-last-week benchmark (MASE below 1; "
                f"highest {m3(worst['mase'])}, {worst['series_name']}).",
                f"The selected roster rule did worse on test than its fallback. Level-balanced MASE "
                f"{m3(self.sel['level_balanced_mase'])} against {m3(self.fb['level_balanced_mase'])}",
                f"it ranked 7th of {len(self.comparison)} models on test",
                f"behind its fallback ({self.fb['model']}, 3rd)"):
            with self.subTest(sentence=sentence[:50]):
                self.assertIn(sentence, self.text)

    def test_every_number_on_the_page_comes_from_a_source(self):
        allowed = set(STATIC)

        def add(value):
            v = D(value)
            allowed.update({v, q(v, "0.01"), q(v, "0.001"), q(v, "0.1"), q(v, "1")})

        def walk(item):
            if isinstance(item, dict):
                for value in item.values():
                    walk(value)
            elif isinstance(item, (int, float)) and not isinstance(item, bool):
                add(item)

        walk(self.metrics)
        for rows in (self.comparison, self.series, self.horizon):
            for row in rows:
                for cell in row.values():
                    try:
                        add(float(cell))
                    except ValueError:
                        pass
        for level in LEVEL_KEYS:
            add(statistics.median(self.daily(r) for r in self.level_series(level)))
        allowed.update({Decimal(len(self.next_day("ALL"))), Decimal(3)})            # 45 days; "3rd"
        found = [n.replace("−", "-").replace("+", "") for n in NUMBER.findall(self.text)]
        self.assertGreater(len(found), 40)
        self.assertEqual([n for n in found if D(n.replace(",", "")) not in allowed], [])

    # ---------------------------------------------------------------- 5 wording
    def test_no_live_or_future_claims(self):
        for sentence in sentences(self.text):
            if re.search(r"2026|live|future", sentence, re.IGNORECASE):
                self.assertRegex(sentence, r"(?i)\b(not|nothing|no)\b", sentence)

    def test_roster_rule_is_not_presented_as_an_improvement(self):
        self.assertIn("this is not evidence that using the roster improves forecasts", self.text)
        for sentence in sentences(self.text):
            if re.search(r"improv|outperform|better than its fallback|best model", sentence, re.IGNORECASE):
                self.assertRegex(sentence, r"(?i)\b(not|worse|behind)\b", sentence)

    def test_clinic_weakness_is_stated(self):
        self.assertIn("A low network error does not mean every clinic is forecast well.", self.text)
        self.assertIn("for clinics", self.text)

    def test_no_intervals_are_drawn(self):
        rows = self.next_day("ALL")
        bounds = [[float(r[c]) for r in rows] for c in ("lower_80", "upper_80", "lower_95", "upper_95")]
        for fig in self.figs.values():
            for t in fig["data"]:
                self.assertNotRegex(str(t.get("name")), r"(?i)interval|band|lower|upper")
                self.assertNotIn(t.get("fill"), ("tonexty", "toself", "tozeroy"))
                self.assertNotIn("error_y", t)
                self.assertNotIn(decode(t.get("y", [])), bounds)
        cover = self.metrics["test_interval_coverage_selected"]
        self.assertIn(f"on test they contained {p2(cover['coverage_80_pct'])} and {p2(cover['coverage_95_pct'])} of "
                      "actual values, below their stated levels", self.text)

    # ---------------------------------------------------------------- 4 charts
    def test_level_chart(self):
        fig = self.figs["WAPE by level (test; lower is better)"]
        t = trace(fig, "WAPE")
        self.assertEqual(decode(t["x"]), ["Network", "Branch", "Department", "Clinic<br>(branch × dept.)"])
        self.assertEqual([c[0] for c in t["customdata"]], list(fa.LEVELS.values()))
        self.assertEqual(decode(t["y"]), [self.sel[f"wape_pct_{lv}"] for lv in LEVEL_KEYS])
        # Only the clinic bar is singled out, in the clinic colour of the size chart; the other three match.
        colours = t["marker"]["color"]
        self.assertEqual(len(set(colours[:3])), 1)
        self.assertEqual(colours[3], fa.LEVEL_COLOURS["branch_department"])
        self.assertNotEqual(colours[3], colours[0])
        h1 = {r["series_level"]: r for r in self.horizon if r["horizon"] == "1"}
        self.assertEqual([c[2:5] for c in t["customdata"]],
                         [[s2(h1[lv]["bias_pct"]), m3(h1[lv]["mean_mase"]), str(len(self.level_series(lv)))]
                          for lv in LEVEL_KEYS])

    def test_size_chart(self):
        fig = self.figs["Smaller series, larger % errors (one dot per series)"]
        for level, name in fa.LEVELS.items():
            t = trace(fig, name)
            rows = self.level_series(level)
            self.assertEqual([round(v, 9) for v in decode(t["x"])], [round(self.daily(r), 9) for r in rows])
            self.assertEqual(decode(t["y"]), [float(r["wape_pct"]) for r in rows])
            self.assertEqual([c[0] for c in t["customdata"]], [r["series_name"] for r in rows])
        self.assertEqual(fig["layout"]["xaxis"]["type"], "log")

    def assert_series_charts(self, figs, row):
        rows = self.next_day(row["series_id"])
        name = "Network" if row["series_level"] == "total" else row["series_name"]
        fig = figs[f"Actual vs forecast: {name}"]
        actual = trace(fig, "Actual bookings")
        forecast = trace(fig, "Forecast (made the day before)")
        self.assertEqual(decode(actual["x"]), [r["target_date"] for r in rows])
        self.assertEqual(decode(actual["y"]), [float(r["actual"]) for r in rows])
        self.assertEqual(decode(forecast["y"]), [float(r["forecast"]) for r in rows])
        self.assertEqual(actual["customdata"], [[r["target_date"], f"{int(float(r['actual'])):,}",
                                                  f"{q(r['forecast'], '0.1')}"] for r in rows])
        self.assertEqual([c[1] for c in figs[f"Forecast − actual: {name}"]["data"][0]
                          ["customdata"]],
                         [f"{float(e) + 0.0:+.1f}" for e in
                          (q(D(r["forecast"]) - D(r["actual"]), "0.1") for r in rows)])
        self.assertNotEqual(actual["line"]["color"], forecast["line"]["color"])
        self.assertEqual(forecast["line"]["dash"], "dash")              # distinguishable without colour
        error = figs[f"Forecast − actual: {name}"]["data"][0]
        expected = [float(r["forecast"]) - float(r["actual"]) for r in rows]
        self.assertEqual([round(v, 6) for v in decode(error["y"])], [round(v, 6) for v in expected])

    def test_network_forecast_versus_actual(self):
        self.assertEqual(len(self.next_day("ALL")), 45)
        self.assert_series_charts(self.figs, self.level_series("total")[0])

    def test_each_level_and_a_chosen_series(self):
        picks = {"branch": "Negombo", "department": "ENT", "branch_department": "Negombo - Neurology"}
        for level, name in picks.items():
            with self.subTest(level=level):
                app = run_page(level=level, series=name)
                self.assertEqual([e.message for e in app.exception], [])
                figs = figures(app)
                row = next(r for r in self.level_series(level) if r["series_name"] == name)
                self.assert_series_charts(figs, row)
                text = page_text(app)
                self.assertIn(f"Over the whole test (all horizons) WAPE {p2(row['wape_pct'])}, bias "
                              f"{s2(row['bias_pct'])}, MASE {m3(row['mase'])}.", text)
                bars = next(f for t, f in figs.items() if t.startswith("WAPE of every"))["data"][0]
                ordered = sorted(self.level_series(level), key=lambda r: float(r["wape_pct"]))
                self.assertEqual(decode(bars["x"]), [float(r["wape_pct"]) for r in ordered])
                self.assertEqual([c[0] for c in bars["customdata"]], [r["series_name"] for r in ordered])
                self.assertEqual(decode(bars["text"]), [p2(r["wape_pct"]) for r in ordered])

    def test_clinic_selector_offers_all_32_clinics(self):
        app = run_page(level="branch_department")
        options = list(app.selectbox(key="fc_series_branch_department").options)
        self.assertEqual(sorted(options), sorted(r["series_name"] for r in self.level_series("branch_department")))
        self.assertEqual(len(options), 32)

    def test_model_chart(self):
        fig = self.figs["All 11 models on test (lower MASE is better)"]
        t = trace(fig, "Level-balanced MASE")
        ordered = sorted(self.comparison, key=lambda r: float(r["level_balanced_mase"]))
        role = {self.model: " (selected)", self.fb["model"]: " (fallback)"}
        self.assertEqual(decode(t["y"]), [r["model"] + role.get(r["model"], "") for r in ordered])
        self.assertEqual(decode(t["x"]), [float(r["level_balanced_mase"]) for r in ordered])
        self.assertEqual(len(set(t["marker"]["color"] if isinstance(t["marker"]["color"], list) else [t["marker"]["color"]])), 1)
        line = [s for s in fig["layout"]["shapes"] if s["type"] == "line"][0]
        self.assertEqual(line["x0"], 1.0)


# ------------------------------------------------------------------------------------ failure handling
class ForecastFailureTests(unittest.TestCase):
    def assert_stopped(self, app, *fragments):
        self.assertEqual([e.message for e in app.exception], [])
        self.assertEqual(len(app.error), 1)
        for fragment in fragments:
            self.assertIn(fragment, app.error[0].value)
        self.assertEqual(len(app.get("plotly_chart")), 0)
        self.assertEqual(len(app.dataframe), 0)
        self.assertIn("Synthetic data.", page_text(app))

    def damaged_json(self, change, *fragments):
        with tempfile.TemporaryDirectory() as folder:
            root = copy_reports(Path(folder))
            rewrite_json(root / "forecasting" / METRICS_FILE.name, change)
            self.assert_stopped(run_page(root), *fragments)

    def damaged_csv(self, path, change, *fragments):
        with tempfile.TemporaryDirectory() as folder:
            root = copy_reports(Path(folder))
            rewrite_csv(root / "forecasting" / path.name, change)
            self.assert_stopped(run_page(root), *fragments)

    def test_each_missing_output_stops_the_page(self):
        for path in (METRICS_FILE, COMPARISON_FILE, SERIES_FILE, HORIZON_FILE, FORECAST_FILE):
            with self.subTest(source=path.name), tempfile.TemporaryDirectory() as folder:
                root = copy_reports(Path(folder))
                (root / "forecasting" / path.name).unlink()
                self.assert_stopped(run_page(root), path.name)

    def test_missing_metric_field_stops_the_page(self):
        self.damaged_json(lambda c: c["test_selected"].pop("wape_pct_branch"), "test_selected is missing 'wape_pct_branch'")

    def test_non_numeric_metric_stops_the_page(self):
        self.damaged_json(lambda c: c["test_selected"].update(level_balanced_mase="low"), "level_balanced_mase",
                          "not a number")

    def test_negative_wape_stops_the_page(self):
        self.damaged_json(lambda c: c["test_fallback"].update(wape_pct_department=-1.0), "is negative")

    def test_coverage_outside_0_100_stops_the_page(self):
        self.damaged_json(lambda c: c["test_interval_coverage_selected"].update(coverage_95_pct=120.0), "outside 0-100")

    def test_selected_block_for_another_model_stops_the_page(self):
        self.damaged_json(lambda c: c["selection"].update(selected_model="gradient_boosting_roster"),
                          "not the gradient_boosting_roster model")

    def test_headline_that_disagrees_with_the_forecasts_stops_the_page(self):
        self.damaged_json(lambda c: c["test_selected"].update(wape_pct_branch_department=12.0), "does not match")

    def test_comparison_that_disagrees_stops_the_page(self):
        self.damaged_csv(COMPARISON_FILE,
                         lambda f, rows: (f, [dict(r, network_wape_pct="2.9") if r["model"] == "roster_utilisation_4w"
                                              else r for r in rows]),
                         "network_wape_pct for roster_utilisation_4w does not match")

    def test_series_level_missing_stops_the_page(self):
        self.damaged_csv(SERIES_FILE,
                         lambda f, rows: (f, [r for r in rows if not (r["model"] == "roster_utilisation_4w"
                                                                       and r["series_level"] == "department")]),
                         "all four levels")

    def test_missing_horizon_stops_the_page(self):
        self.damaged_csv(HORIZON_FILE,
                         lambda f, rows: (f, [r for r in rows if not (r["model"] == "roster_utilisation_4w"
                                                                       and r["horizon"] == "7" and r["series_level"] == "branch")]),
                         "horizons 1-7 are not all present for level branch")

    def test_blank_forecast_stops_the_page(self):
        self.damaged_csv(FORECAST_FILE, lambda f, rows: (f, [dict(r, forecast="") if i == 10 else r
                                                              for i, r in enumerate(rows)]),
                         "forecast", "data row 11")

    def test_negative_forecast_stops_the_page(self):
        self.damaged_csv(FORECAST_FILE, lambda f, rows: (f, [dict(r, forecast="-3.0") if i == 0 else r
                                                              for i, r in enumerate(rows)]),
                         "negative actual or forecast")

    def test_inflated_network_forecasts_stop_the_page(self):
        self.damaged_csv(FORECAST_FILE,
                         lambda f, rows: (f, [dict(r, forecast=str(float(r["forecast"]) + 40)) if r["series_level"] == "total"
                                              and r["horizon"] == "1" else r for r in rows]),
                         "forecasts_selected_test.csv", "the total forecasts give a WAPE")

    def test_actual_totals_that_disagree_stop_the_page(self):
        # One booking added to both the actual and the forecast of one clinic row: its error is unchanged, so the
        # pooled clinic WAPE moves by under 0.001 points, but the clinic's actual total no longer matches.
        def change(fields, rows):
            target = next(i for i, r in enumerate(rows) if r["series_id"] == "BR01|DEP05")
            rows[target] = dict(rows[target], actual=str(float(rows[target]["actual"]) + 1),
                                forecast=str(float(rows[target]["forecast"]) + 1))
            return fields, rows
        self.damaged_csv(FORECAST_FILE, change, "do not match metrics_by_series_test.csv")

    def test_rows_from_another_model_stop_the_page(self):
        self.damaged_csv(FORECAST_FILE, lambda f, rows: (f, [dict(r, model="seasonal_naive") if i == 5 else r
                                                              for i, r in enumerate(rows)]),
                         "rows from a model other than the selected one")


# ------------------------------------------------------------------------------------ data boundary
class ForecastSourceTests(unittest.TestCase):
    def test_page_reads_exactly_its_five_module5_outputs(self):
        loaded = []
        original = data.load

        def recording_load(key, *args, **kwargs):
            loaded.append(key)
            return original(key, *args, **kwargs)

        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(APP), default_timeout=90).run()
        data.load = recording_load
        try:
            app.switch_page(PAGE).run()
        finally:
            data.load = original
        self.assertEqual([e.message for e in app.exception], [])
        # The app shell's sidebar also reads its own source on every page (data.SHELL_SOURCE_KEYS).
        self.assertEqual(sorted(set(loaded)), sorted(set(fa.SOURCE_KEYS) | set(data.SHELL_SOURCE_KEYS)))
        self.assertTrue(all(data.SOURCES[key].path.startswith("forecasting/")
                            for key in set(loaded) - set(data.SHELL_SOURCE_KEYS)))

    def test_sources_listed_on_the_page_match_the_registry(self):
        self.assertEqual(fa.SOURCES, tuple(f"reports/{data.SOURCES[k].path}" for k in fa.SOURCE_KEYS))

    def test_loading_does_not_change_the_cached_frames(self):
        before = data.load("fc_forecasts_selected_test").copy()
        fa.load_all()
        self.assertEqual(list(data.load("fc_forecasts_selected_test").columns), list(before.columns))


# ------------------------------------------------------------------------------------ logic
class ForecastLogicTests(unittest.TestCase):
    def test_formatting(self):
        self.assertEqual(fa.signed_pct(0.5495621888741636), "+0.55%")
        self.assertEqual(fa.signed_pct(-0.12862647002098154), "−0.13%")
        self.assertEqual(fa.signed_pct(0.0), "0.00%")
        self.assertEqual(fa.mase(0.7286650482565209), "0.729")

    def test_one_decimal_rounds_half_up(self):
        self.assertEqual([fa.one_dp(v) for v in (370.25, 3.25, -2.75, 24.2499)], [370.3, 3.3, -2.8, 24.2])
        self.assertEqual(f"{fa.one_dp(-0.04):+.1f}", "+0.0")

    def test_percentages_round_half_up(self):
        self.assertEqual((fa.pct(21.705), fa.signed_pct(-0.005), fa.signed_pct(0.004), fa.mase(0.6925)),
                         ("21.71%", "−0.01%", "0.00%", "0.693"))

    def test_ordinals(self):
        self.assertEqual([fa.ordinal(n) for n in (1, 2, 3, 4, 7, 11, 12, 13, 21, 22)],
                         ["1st", "2nd", "3rd", "4th", "7th", "11th", "12th", "13th", "21st", "22nd"])


if __name__ == "__main__":
    unittest.main()
