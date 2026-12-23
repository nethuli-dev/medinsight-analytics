"""Executive dashboard foundation tests (src/dashboard, Phase 4A).

Run from the project root:
    python -m unittest discover -s tests -p test_dashboard.py -v

Read-only for project files: the loader tests use files written to a temporary folder, and the
committed reports/ are only read. Areas covered:
  1 report path resolution (repository root, traversal and Module 6 exclusion)
  2 CSV and JSON loading, with missing-file, missing-column and malformed-file errors
  3 the registered sources match the committed reports
  4 formatting edge cases (0-100 percentages, LKR, missing values, pooled rates)
  5 chart theme and the landing page (headless Streamlit run)
"""

from __future__ import annotations

import json
import math
import os
import tempfile
import unittest
from pathlib import Path

from helpers import PROJECT_ROOT, sha256_file

from dashboard import charts, data, formatting as fmt, ui  # noqa: E402  (helpers puts src/ on the path)

REPORTS = PROJECT_ROOT / "reports"


def hash_reports() -> dict[str, str]:
    return {str(p.relative_to(PROJECT_ROOT)): sha256_file(p)
            for p in sorted(REPORTS.rglob("*")) if p.is_file() and p.name != ".DS_Store"}


class TemporaryReports(unittest.TestCase):
    """Each test gets an empty temporary reports folder."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.reports = Path(self._tmp.name) / "reports"
        (self.reports / "sql").mkdir(parents=True)
        self.addCleanup(self._tmp.cleanup)

    def write(self, relative: str, text: str) -> Path:
        path = self.reports / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


# ------------------------------------------------------------------------------- 1 paths
class PathResolutionTests(TemporaryReports):
    def test_default_root_is_repository_reports_folder(self):
        self.assertEqual(data.REPO_ROOT, PROJECT_ROOT)
        self.assertEqual(data.resolve_report_path("sql/overall_kpis.csv"), REPORTS / "sql" / "overall_kpis.csv")

    def test_resolution_does_not_depend_on_working_directory(self):
        previous = os.getcwd()
        try:
            os.chdir(self._tmp.name)
            self.assertEqual(data.resolve_report_path("sql/overall_kpis.csv"), REPORTS / "sql" / "overall_kpis.csv")
            self.assertTrue(data.resolve_report_path("sql/overall_kpis.csv").is_file())
        finally:
            os.chdir(previous)

    def test_backslashes_are_accepted(self):
        self.assertEqual(data.resolve_report_path("sql\\overall_kpis.csv", self.reports),
                         self.reports.resolve() / "sql" / "overall_kpis.csv")

    def test_paths_outside_reports_are_refused(self):
        for bad in ("../README.md", "sql/../../data/raw/synthetic/appointments.csv", "/etc/passwd", ""):
            with self.subTest(path=bad), self.assertRaises(ValueError):
                data.resolve_report_path(bad, self.reports)

    def test_module6_optimisation_outputs_are_refused(self):
        with self.assertRaisesRegex(ValueError, "Module 6"):
            data.resolve_report_path("optimization/scenario_comparison_test.csv")
        self.assertFalse(any(s.path.startswith("optimization/") for s in data.SOURCES.values()))


# ------------------------------------------------------------------------------- 2 loading
class LoadingTests(TemporaryReports):
    KPI_HEADER = "kpi_id,kpi,value,unit,definition\n"

    def test_valid_csv_loads_with_values_unchanged(self):
        self.write("sql/overall_kpis.csv", self.KPI_HEADER + 'K06,No-show rate,7.72,%,"No-shows / all bookings"\n')
        frame = data.load("overall_kpis", self.reports, use_cache=False)
        self.assertEqual(list(frame.columns), ["kpi_id", "kpi", "value", "unit", "definition"])
        self.assertEqual(frame.loc[0, "value"], 7.72)  # 0-100 scale preserved, not divided by 100

    def test_text_like_missing_markers_are_kept_as_text(self):
        # pandas would normally turn "NA" or "None" into missing values; report text must stay as written.
        self.write("sql/overall_kpis.csv", self.KPI_HEADER + "K99,NA,1.0,count,None\nK98,x,,count,y\n")
        frame = data.load("overall_kpis", self.reports, use_cache=False)
        self.assertEqual(frame.loc[0, "kpi"], "NA")
        self.assertEqual(frame.loc[0, "definition"], "None")
        self.assertTrue(math.isnan(frame.loc[1, "value"]))  # a truly empty cell is still missing

    def test_valid_json_loads(self):
        payload = {"selection": {}, "validation_metrics": {}, "test_metrics": {"roc_auc": 0.5},
                   "test_baselines": {}}
        self.write("noshow/final_test_metrics.json", json.dumps(payload))
        self.assertEqual(data.load("ns_final_test_metrics", self.reports, use_cache=False), payload)

    def test_missing_file_raises_and_names_the_file(self):
        with self.assertRaises(data.MissingSourceError) as caught:
            data.load("overall_kpis", self.reports, use_cache=False)
        self.assertIn("overall_kpis.csv", str(caught.exception))
        self.assertIn("never substitutes", str(caught.exception))

    def test_missing_column_raises_and_lists_it(self):
        self.write("sql/overall_kpis.csv", "kpi_id,kpi,value,unit\nK01,Total bookings,100000,count\n")
        with self.assertRaisesRegex(data.SchemaError, r"missing expected columns \['definition'\]"):
            data.load("overall_kpis", self.reports, use_cache=False)

    def test_header_only_csv_is_an_error(self):
        self.write("sql/overall_kpis.csv", self.KPI_HEADER)
        with self.assertRaisesRegex(data.SchemaError, "no data rows"):
            data.load("overall_kpis", self.reports, use_cache=False)

    def test_empty_csv_is_an_error(self):
        self.write("sql/overall_kpis.csv", "")
        with self.assertRaises(data.SchemaError):
            data.load("overall_kpis", self.reports, use_cache=False)

    def test_missing_json_key_raises(self):
        self.write("noshow/final_test_metrics.json", json.dumps({"selection": {}, "test_metrics": {}}))
        with self.assertRaisesRegex(data.SchemaError, "validation_metrics"):
            data.load("ns_final_test_metrics", self.reports, use_cache=False)

    def test_malformed_json_and_non_object_json_raise(self):
        for text in ("{not json", "[1, 2, 3]"):
            with self.subTest(text=text):
                self.write("noshow/final_test_metrics.json", text)
                with self.assertRaises(data.SchemaError):
                    data.load("ns_final_test_metrics", self.reports, use_cache=False)

    def test_unknown_source_key_raises(self):
        with self.assertRaises(KeyError):
            data.load("not_a_source", self.reports)

    def test_errors_share_one_base_class(self):
        self.assertTrue(issubclass(data.MissingSourceError, data.DataSourceError))
        self.assertTrue(issubclass(data.SchemaError, data.DataSourceError))

    def test_check_sources_reports_every_problem_without_raising(self):
        results = data.check_sources(self.reports)
        self.assertEqual(len(results), len(data.SOURCES))
        self.assertFalse(any(r["ok"] for r in results))

    def test_get_kpi_returns_stored_values_and_rejects_duplicates(self):
        self.write("sql/overall_kpis.csv", self.KPI_HEADER + "K06,No-show rate,7.72,%,def\nK07,A,1,%,d\nK07,B,2,%,d\n")
        frame = data.load("overall_kpis", self.reports, use_cache=False)
        self.assertEqual(data.get_kpi(frame, "K06"),
                         {"kpi_id": "K06", "name": "No-show rate", "value": 7.72, "unit": "%", "definition": "def"})
        for missing_or_duplicated in ("K07", "K99"):
            with self.subTest(kpi=missing_or_duplicated), self.assertRaises(KeyError):
                data.get_kpi(frame, missing_or_duplicated)


# ------------------------------------------------------------------------------- 3 committed reports
class CommittedReportTests(unittest.TestCase):
    def test_every_registered_source_loads(self):
        before = hash_reports()
        failures = [r for r in data.check_sources() if not r["ok"]]
        self.assertEqual(failures, [])
        self.assertEqual(hash_reports(), before, "loading must not change any report file")

    def test_registered_columns_are_the_full_committed_headers(self):
        for spec in data.SOURCES.values():
            if spec.kind != "csv":
                continue
            with self.subTest(source=spec.key):
                header = (REPORTS / spec.path).read_text(encoding="utf-8").splitlines()[0].split(",")
                self.assertEqual(tuple(header), spec.required)

    def test_kpi_units_are_all_known_to_the_formatter(self):
        frame = data.load("overall_kpis", use_cache=False)
        self.assertEqual(set(frame["unit"]) - set(fmt.KPI_UNITS), set())
        self.assertEqual(len(frame), 28)

    def test_headline_values_are_read_exactly(self):
        frame = data.load("overall_kpis", use_cache=False)
        self.assertEqual(data.get_kpi(frame, "K06")["value"], 7.72)
        self.assertEqual(data.get_kpi(frame, "K25")["value"], 36040512.56)
        metrics = data.load("ns_final_test_metrics", use_cache=False)
        self.assertEqual(round(metrics["test_metrics"]["roc_auc"], 3), 0.594)
        self.assertEqual(round(metrics["test_baselines"]["baseline_lead_time_only"]["roc_auc"], 3), 0.597)

    def test_cached_load_matches_uncached_load(self):
        self.assertTrue(data.load("branch_performance").equals(data.load("branch_performance", use_cache=False)))


# ------------------------------------------------------------------------------- 4 formatting
class FormattingTests(unittest.TestCase):
    def test_percentages_are_not_rescaled(self):
        self.assertEqual(fmt.format_pct(7.72), "7.7%")
        self.assertEqual(fmt.format_pct(7.72, 2), "7.72%")
        self.assertEqual(fmt.format_pct(100), "100.0%")
        self.assertEqual(fmt.format_pct(0.5), "0.5%")  # 0.5 means half a percent, not 50 %
        self.assertEqual(fmt.format_pct(0), "0.0%")

    def test_negative_zero_is_not_shown(self):
        self.assertEqual(fmt.format_pct(-0.0001), "0.0%")
        self.assertEqual(fmt.format_number(-0.4), "0")
        self.assertEqual(fmt.format_pp(-0.01), "0.0 pp")

    def test_percentage_points_are_signed(self):
        self.assertEqual(fmt.format_pp(0.5), "+0.5 pp")
        self.assertEqual(fmt.format_pp(-1.25, 2), "-1.25 pp")

    def test_numbers(self):
        self.assertEqual(fmt.format_number(100000), "100,000")
        self.assertEqual(fmt.format_number(324.68, 2), "324.68")
        self.assertEqual(fmt.format_number(-1234.5, 1), "-1,234.5")

    def test_lkr_full_and_compact(self):
        self.assertEqual(fmt.format_lkr(406020084.02), "LKR 406,020,084")
        self.assertEqual(fmt.format_lkr(406020084.02, 2), "LKR 406,020,084.02")
        self.assertEqual(fmt.format_lkr(406020084.02, compact=True), "LKR 406.0 M")
        self.assertEqual(fmt.format_lkr(4672.97, compact=True), "LKR 4.7 K")
        self.assertEqual(fmt.format_lkr(1.5e9, compact=True), "LKR 1.5 B")
        self.assertEqual(fmt.format_lkr(950, compact=True), "LKR 950")
        self.assertEqual(fmt.format_lkr(-2_500_000, compact=True), "LKR -2.5 M")

    def test_missing_values_show_a_dash_not_zero(self):
        for formatter in (fmt.format_number, fmt.format_pct, fmt.format_pp, fmt.format_lkr):
            for missing in (None, float("nan")):
                with self.subTest(formatter=formatter.__name__, value=missing):
                    self.assertEqual(formatter(missing), fmt.MISSING)
        self.assertEqual(fmt.format_kpi(None, "minutes"), fmt.MISSING)

    def test_invalid_inputs_are_rejected(self):
        for bad in ("7.72", True, [1]):
            with self.subTest(value=bad), self.assertRaises(TypeError):
                fmt.format_pct(bad)
        with self.assertRaises(ValueError):
            fmt.format_number(float("inf"))

    def test_numpy_values_are_accepted(self):
        import numpy as np
        self.assertEqual(fmt.format_number(np.int64(100000)), "100,000")
        self.assertEqual(fmt.format_pct(np.float64(45.74), 2), "45.74%")

    def test_kpi_formatting_keeps_stored_units_and_precision(self):
        cases = {("count", 100000.0): "100,000", ("%", 7.72): "7.72%", ("LKR", 36040512.56): "LKR 36,040,512.56",
                 ("days", 12.7): "12.70 days", ("minutes", 4.29): "4.29 min", ("score 1-5", 4.38): "4.38 / 5"}
        for (unit, value), expected in cases.items():
            with self.subTest(unit=unit):
                self.assertEqual(fmt.format_kpi(value, unit), expected)
        self.assertEqual(fmt.format_kpi(406020084.02, "LKR", compact=True), "LKR 406.0 M")
        # Whole counts and day totals drop decimals; a stored ratio keeps them.
        self.assertEqual(fmt.format_kpi(324.68, "count"), "324.68")
        self.assertEqual(fmt.format_kpi(308.0, "days"), "308 days")
        with self.assertRaises(ValueError):
            fmt.format_kpi(1, "percent")

    def test_every_committed_kpi_formats(self):
        frame = data.load("overall_kpis", use_cache=False)
        for row in frame.itertuples():
            with self.subTest(kpi=row.kpi_id):
                self.assertNotEqual(fmt.format_kpi(row.value, row.unit), fmt.MISSING)

    def test_pooled_rate_is_not_the_mean_of_rates(self):
        # 1 no-show in 10 bookings (10 %) and 1 in 1,000 (0.1 %): pooled 0.198 %, mean of rates 5.05 %.
        self.assertAlmostEqual(fmt.pooled_rate_pct([1, 1], [10, 1000]), 2 / 1010 * 100)
        self.assertNotAlmostEqual(fmt.pooled_rate_pct([1, 1], [10, 1000]), (10 + 0.1) / 2)

    def test_pooled_rate_reproduces_the_network_no_show_rate(self):
        branches = data.load("branch_performance", use_cache=False)
        kpi = data.get_kpi(data.load("overall_kpis", use_cache=False), "K06")["value"]
        pooled = fmt.pooled_rate_pct(list(branches["no_shows"]), list(branches["bookings"]))
        self.assertAlmostEqual(round(pooled, 2), kpi)

    def test_pooled_rate_input_checks(self):
        for numerators, denominators, error in (([], [], ValueError), ([1], [1, 2], ValueError),
                                                ([1], [0], ZeroDivisionError), ([-1], [5], ValueError),
                                                ([None], [5], ValueError)):
            with self.subTest(n=numerators, d=denominators), self.assertRaises(error):
                fmt.pooled_rate_pct(numerators, denominators)


# ------------------------------------------------------------------------------- 5 theme and app
class ChartThemeTests(unittest.TestCase):
    def test_template_registers_and_styles_a_figure(self):
        import plotly.graph_objects as go
        name = charts.register_template()
        self.assertEqual(name, charts.register_template())  # idempotent
        figure = charts.style_figure(go.Figure(), title="Check", height=300)
        self.assertEqual(figure.layout.height, 300)
        self.assertEqual(figure.layout.title.text, "Check")
        self.assertEqual(list(figure.layout.template.layout.colorway), list(charts.CATEGORICAL))

    def test_long_titles_wrap_and_get_room(self):
        import plotly.graph_objects as go
        short = charts.style_figure(go.Figure(), title="Bookings per month")
        self.assertEqual((short.layout.title.text, short.layout.margin.t), ("Bookings per month", 56))
        self.assertEqual(short.layout.modebar.orientation, "v")
        text = "Share of bookings and share of no-shows by lead time band"
        long = charts.style_figure(go.Figure([go.Bar(name="a"), go.Bar(name="b")]), title=text)
        lines = long.layout.title.text.split("<br>")
        self.assertEqual(" ".join(lines), text)                       # nothing lost or reordered
        self.assertTrue(all(len(line) <= charts.TITLE_LINE_CHARS for line in lines))
        self.assertEqual(long.layout.margin.t, 92 + charts.TITLE_LINE_PX * (len(lines) - 1))
        self.assertEqual(long.layout.title.pad.t, charts.TITLE_LINE_SHIFT_PX * (len(lines) - 1))
        self.assertEqual(short.layout.title.pad.t, 0)
        again = charts.style_figure(long, height=300)                  # restyling keeps the same wrap
        self.assertEqual(again.layout.title.text, long.layout.title.text)
        self.assertEqual(charts.wrap_title("a<br>b"), "a<br>b")
        hidden = go.Figure([go.Bar(name="a"), go.Bar(name="b")])
        hidden.update_layout(showlegend=False)
        self.assertEqual(charts.style_figure(hidden, title="Short").layout.margin.t, 56)   # no legend, no room

    def test_palette_is_fixed_and_distinct(self):
        self.assertEqual(len(set(charts.CATEGORICAL)), 8)
        self.assertNotIn(charts.STATUS["critical"], charts.CATEGORICAL)

    def test_colour_map_is_stable_and_capped(self):
        self.assertEqual(charts.colour_map(["B", "A", "B"]), {"B": charts.CATEGORICAL[0], "A": charts.CATEGORICAL[1]})
        with self.assertRaises(ValueError):
            charts.colour_map([str(i) for i in range(9)])

    def test_streamlit_theme_uses_the_same_palette(self):
        import tomllib
        config = tomllib.loads((PROJECT_ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
        self.assertEqual(config["theme"]["base"], "dark")
        self.assertEqual(config["theme"]["backgroundColor"], charts.PAGE_BG)
        self.assertEqual(tuple(config["theme"]["chartCategoricalColors"]), charts.CATEGORICAL)
        self.assertFalse(config["browser"]["gatherUsageStats"])


class LandingPageTests(unittest.TestCase):
    """The former landing page, now the hidden "About this dashboard" page (Home is the default page)."""

    @classmethod
    def setUpClass(cls):
        from streamlit.testing.v1 import AppTest
        cls.app = AppTest.from_file(str(PROJECT_ROOT / "src" / "dashboard" / "app.py"), default_timeout=60).run()
        cls.app.switch_page("views/about.py").run()
        cls.text = " ".join(m.value for m in cls.app.markdown)

    def test_runs_without_errors(self):
        self.assertEqual([e.message for e in self.app.exception], [])
        self.assertEqual([e.value for e in self.app.error], [])

    def test_synthetic_notice_is_prominent(self):
        self.assertIn("Synthetic data.", self.text)
        self.assertIn("not live data", self.text)

    def test_planned_sections_and_safeguards_are_listed(self):
        for title in ("Executive Summary", "Operations &amp; Capacity", "No-Show Prediction",
                      "Forecast Accuracy", "Data Quality &amp; Methodology"):
            self.assertIn(title, self.text)
        for phrase in ("historical backtests", "is an estimate", "survey respondents only", "Module 6"):
            self.assertIn(phrase, self.text)

    def test_model_caveat_uses_report_values(self):
        metrics = data.load("ns_final_test_metrics", use_cache=False)
        self.assertIn(f'{metrics["test_metrics"]["roc_auc"]:.3f}', self.text)
        self.assertIn(f'{metrics["test_baselines"]["baseline_lead_time_only"]["roc_auc"]:.3f}', self.text)

    def test_no_charts_or_metric_cards_yet(self):
        self.assertEqual(len(self.app.get("plotly_chart")), 0)
        self.assertEqual(len(self.app.metric), 0)

    def test_all_sources_reported_present(self):
        self.assertEqual(len(self.app.success), 1)
        self.assertIn(f"All {len(data.SOURCES)} report files", self.app.success[0].value)



class DataStatusTests(unittest.TestCase):
    """The sidebar's data-status card: counts come from data_quality_checks.csv, never from fixed text."""

    def test_summary_matches_the_csv_read_independently(self):
        import csv
        with (PROJECT_ROOT / "reports" / "sql" / "data_quality_checks.csv").open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        status = data.quality_status(data.load("data_quality_checks", use_cache=False))
        self.assertEqual(status, {"total": len(rows), "passed": sum(r["passed"] == "True" for r in rows),
                                  "failed": sum(r["passed"] == "False" for r in rows),
                                  "violations": sum(int(r["violations"]) for r in rows)})

    def test_a_failed_check_is_reported_as_failed(self):
        checks = data.load("data_quality_checks", use_cache=False).copy()
        checks.loc[0, ["passed", "violations"]] = [False, 12]
        status = data.quality_status(checks)
        self.assertEqual((status["failed"], status["violations"]), (1, 12))
        card = ui.status_card(status)
        self.assertIn(f"1 of {len(checks)} SQL checks failed", card)
        self.assertIn("12 violations recorded", card)
        self.assertNotIn("passed", card)

    def test_contradictory_or_incomplete_results_are_refused(self):
        good = data.load("data_quality_checks", use_cache=False)
        broken = {"flag disagrees": good.assign(violations=[3] + list(good["violations"][1:])),
                  "flag not boolean": good.assign(passed=["yes"] + list(good["passed"][1:])),
                  "negative count": good.assign(violations=[-1] + list(good["violations"][1:])),
                  "column missing": good.drop(columns="violations"), "no rows": good.iloc[0:0]}
        for label, frame in broken.items():
            with self.subTest(label), self.assertRaises(data.SchemaError):
                data.quality_status(frame)
        self.assertIn("could not be read", ui.status_card(None))

    def test_sidebar_shows_the_recorded_counts(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(PROJECT_ROOT / "src" / "dashboard" / "app.py"), default_timeout=60).run()
        status = data.quality_status(data.load("data_quality_checks", use_cache=False))
        sidebar = " ".join(h.proto.body for h in app.sidebar.get("html"))
        self.assertIn(f"{status['passed']} of {status['total']} SQL checks passed", sidebar)
        self.assertIn(f"{status['violations']:,} violations recorded", sidebar)
        self.assertIn("not live", sidebar)
        self.assertNotRegex(sidebar, r"(?i)updated|20\d\d-\d\d")   # no invented last-updated date



class CardOptionTests(unittest.TestCase):
    """The opt-in card options used for emphasis and layout."""

    def test_highlight_needs_an_accent_and_keeps_label_before_value(self):
        card = ui.kpi_card("Clinic WAPE", "18.79%", accent="#D28E05", icon_name="layers", highlight=True)
        self.assertIn('style="border-top-color: #D28E05; --mi-accent: #D28E05"', card)
        self.assertIn('class="mi-kpi mi-has-icon mi-highlight"', card)
        self.assertIn('Clinic WAPE</div><div class="mi-kpi-value">18.79%</div>', card)
        with self.assertRaises(ValueError):
            ui.kpi_card("a", "1", highlight=True)
        self.assertNotIn("mi-highlight", ui.kpi_card("a", "1", accent="#D28E05"))

    def test_hero_layouts_are_validated(self):
        from unittest import mock
        with mock.patch.object(ui, "html") as render:
            ui.kpi_cards(["x", "y"], hero=True, layout="two", fill=True)
        self.assertIn('class="mi-kpis mi-hero mi-n2 mi-two mi-fill"', render.call_args.args[0])
        for kwargs in ({"hero": True, "layout": "grid"}, {"layout": "two"}):
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                ui.kpi_cards(["x"], **kwargs)

if __name__ == "__main__":
    unittest.main()
