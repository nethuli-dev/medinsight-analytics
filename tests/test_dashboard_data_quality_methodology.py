"""Data Quality & Methodology page tests (src/dashboard/views/data_quality_methodology.py, Phase 4B-8).

Run from the project root:
    python -m unittest discover -s tests -p test_dashboard_data_quality_methodology.py -v

The committed sources are read here independently (csv, json and hashlib from the standard library), not
through the dashboard's loader, and the page is checked against them:
  1 the page renders with the synthetic-data notice and its sources
  2 check counts, statuses, groups and the full check table match data_quality_checks.csv and the run summary
  3 row counts and SHA-256 values match the run summary; the recorded hashes equal SHA256SUMS and the files on disk
  4 every quoted provenance, workflow, tool and limitation fact appears in the committed file it is quoted from
  5 wording: no realism, representativeness, "all issues" or real-hospital claims; tests vs checks vs evaluation;
    the Brazil dataset not analysed; Module 6 not presented as a result
  6 missing sources, missing fields and inconsistent check results stop the page; a consistent failed check is
    shown as failed, never as success
  7 the page reads exactly its five registered sources; the landing page lists all eight sections
Read-only: committed files are never written; damaged copies are made in temporary folders.
"""

from __future__ import annotations

import csv
import hashlib
import html
import json
import re
import shutil
import tempfile
import unittest
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from helpers import PROJECT_ROOT

from dashboard import data  # noqa: E402
from dashboard.views import data_quality_methodology as dq  # noqa: E402

APP = PROJECT_ROOT / "src" / "dashboard" / "app.py"
PAGE = "views/data_quality_methodology.py"
REPORTS = PROJECT_ROOT / "reports"
CHECKS_FILE = REPORTS / "sql" / "data_quality_checks.csv"
SUMMARY_FILE = REPORTS / "sql" / "sql_run_summary.json"
SYNTHETIC = PROJECT_ROOT / "data" / "raw" / "synthetic"
NUMBER = re.compile(r"(?<![A-Za-z_\d.])[-+−]?\d[\d,]*(?:\.\d+)?")


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def half_up(value, places: str) -> str:
    return str(Decimal(str(value)).quantize(Decimal(places), ROUND_HALF_UP))


def run_page(reports_dir: Path | None = None, view: str | None = None):
    from streamlit.testing.v1 import AppTest
    previous = data.REPORTS_DIR
    if reports_dir is not None:
        data.REPORTS_DIR = reports_dir
    try:
        app = AppTest.from_file(str(APP), default_timeout=90).run()
        app.switch_page(PAGE).run()
        if view is not None:
            app.radio(key="dq_view").set_value(view).run()
    finally:
        data.REPORTS_DIR = previous
    return app


def page_text(app) -> str:
    blocks = [m.value for m in app.markdown if "<style>" not in m.value]
    inline = re.sub(r"</?(?:strong|em|b)>", "", " ".join(blocks))
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", inline)))


def sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.;:])\s+", text)


def frames_by_header(app) -> dict[str, object]:
    return {tuple(d.value.columns)[0]: d.value for d in list(app.dataframe) + list(app.table)}


def copy_reports(folder: Path) -> Path:
    for sub in ("sql", "noshow", "forecasting"):
        shutil.copytree(REPORTS / sub, folder / sub, ignore=shutil.ignore_patterns("figures"))
    return folder


def guard(path: Path) -> None:
    assert not path.resolve().is_relative_to(REPORTS.resolve()), "refusing to modify a committed report"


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


CHECKS = read_rows(CHECKS_FILE)
SUMMARY = json.loads(SUMMARY_FILE.read_text(encoding="utf-8"))
METADATA = json.loads((SYNTHETIC / "dataset_metadata.json").read_text(encoding="utf-8"))
SHA256SUMS = dict(reversed(line.split()) for line in (SYNTHETIC / "SHA256SUMS").read_text().splitlines() if line)
SOURCE_MD = (PROJECT_ROOT / "data" / "raw" / "real" / "SOURCE.md").read_text(encoding="utf-8")
README = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
MODULE7 = (PROJECT_ROOT / "docs" / "MODULE7_SQL_ANALYTICS.md").read_text(encoding="utf-8")
MODULE3 = (PROJECT_ROOT / "docs" / "MODULE3_VALIDATION_REPORT.md").read_text(encoding="utf-8")
REQUIREMENTS = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")


# ------------------------------------------------------------------------------------ page tests
class DataQualityPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = run_page()
        cls.text = page_text(cls.app)
        cls.cards = " ".join(m.value for m in cls.app.markdown if "mi-kpi" in m.value)
        cls.tables = frames_by_header(cls.app)

    # ---------------------------------------------------------------- 1 rendering
    def test_renders_without_errors(self):
        self.assertEqual([e.message for e in self.app.exception], [])
        self.assertEqual([e.value for e in self.app.error], [])
        self.assertEqual(len(self.app.get("plotly_chart")), 0)

    def test_synthetic_notice_and_sources(self):
        self.assertIn("Synthetic data.", self.text)
        self.assertIn(data.SYNTHETIC_NOTE, self.text)
        for path in dq.SOURCES + dq.PROVENANCE_DOCS:
            self.assertIn(path, self.text)
            self.assertTrue((PROJECT_ROOT / path).is_file(), path)

    # ---------------------------------------------------------------- 2 checks
    def test_check_counts_match_the_sources(self):
        passed = [r for r in CHECKS if r["passed"] == "True"]
        source = [r for r in CHECKS if r["layer"] == "source"]
        model = [r for r in CHECKS if r["layer"] == "model"]
        totals = SUMMARY["quality_checks"]
        self.assertEqual((len(CHECKS), len(passed), totals["total"], totals["passed"], totals["failed"]),
                         (67, 67, 67, 67, 0))
        self.assertEqual((len(source), len(model)), (52, 15))
        self.assertTrue(all(int(r["violations"]) == 0 for r in CHECKS))
        for label, value in (("SQL checks passed", "67 of 67"), ("Source-file checks", "52 of 52"),
                             ("Built-table checks", "15 of 15"), ("Source files hash-checked", "10"),
                             ("Appointments", "100,000")):
            self.assertIn(f'{label}</div><div class="mi-kpi-value">{value}</div>', self.cards)
        self.assertIn("0 failed · committed Module 7 run", self.cards)
        self.assertIn("All 67 SQL checks found no violations in the committed run (52 on the source files before "
                      "any table was built, 15 on the built tables).", self.text)

    def test_full_check_table(self):
        table = self.tables["Check"]
        self.assertEqual(list(table["Check"]), [r["check_id"] for r in CHECKS])
        self.assertEqual(list(table["What is checked"]), [r["check_name"] for r in CHECKS])
        self.assertEqual(list(table["Violations"]), [int(r["violations"]) for r in CHECKS])
        self.assertEqual(list(table["Result"]), ["Passed" if r["passed"] == "True" else "Failed" for r in CHECKS])
        self.assertEqual(list(table["Layer"]), [r["layer"].capitalize() for r in CHECKS])

    def test_groups_cover_every_check_once_and_are_documented(self):
        ids = [f"{prefix}{n:02d}" for _, _, numbers, prefix, _ in dq.GROUPS for n in numbers]
        self.assertEqual(sorted(ids), sorted(r["check_id"] for r in CHECKS))
        self.assertEqual(len(ids), len(set(ids)))
        for name, label, *_ in dq.GROUPS:
            self.assertRegex(MODULE7, rf"\| {re.escape(name)} \| {re.escape(label)} \|")
        table = self.tables["Group"]
        by_id = {r["check_id"]: r for r in CHECKS}
        for (_, _, numbers, prefix, _), passed, violations in zip(dq.GROUPS, table["Passed"], table["Violations"]):
            rows = [by_id[f"{prefix}{n:02d}"] for n in numbers]
            self.assertEqual(passed, f"{sum(r['passed'] == 'True' for r in rows)} of {len(rows)}")
            self.assertEqual(violations, sum(int(r["violations"]) for r in rows))

    def test_full_check_list_is_collapsed_when_nothing_failed(self):
        self.assertEqual([e.label for e in self.app.expander], ["Every check, one per row (67)"])
        self.assertFalse(self.app.expander[0].proto.expanded)

    def test_failed_only_view_says_nothing_failed(self):
        app = run_page(view="Failed checks only")
        self.assertEqual([e.message for e in app.exception], [])
        self.assertNotIn("Check", frames_by_header(app))
        self.assertIn("No check failed in the committed run.", page_text(app))

    # ---------------------------------------------------------------- 3 rows and hashes
    def test_row_counts_match_the_run_summary(self):
        table = self.tables["Table"]
        self.assertEqual(list(table["Rows"]), [f"{SUMMARY['row_counts'][t]:,}" for _, t in dq.TABLES])
        self.assertEqual(SUMMARY["row_counts"]["stg_appointments"], METADATA["appointment_count"])
        self.assertEqual(SUMMARY["row_counts"]["dim_date"], 365)
        k09 = next(r for r in read_rows(REPORTS / "sql" / "overall_kpis.csv") if r["kpi_id"] == "K09")
        self.assertEqual(k09["definition"], "Distinct patients with at least one booking in 2025")
        self.assertIn(f"Patient records include every registered patient; K09 on the Executive Summary counts the "
                      f"{int(float(k09['value'])):,} who had at least one booking in 2025.", self.text)
        self.assertEqual(list(table["Table"])[1], "Patient records")

    def test_recorded_hashes_match_sha256sums_and_the_files_on_disk(self):
        self.assertEqual(len(self.app.code), 1)
        recorded = {name: value for value, name in
                    (line.split("  ") for line in self.app.code[0].value.splitlines())}
        self.assertEqual(self.app.code[0].value, (SYNTHETIC / "SHA256SUMS").read_text().strip())
        self.assertEqual(recorded, SUMMARY["source_file_sha256"])
        self.assertEqual(recorded, SHA256SUMS)
        for name, value in SHA256SUMS.items():
            digest = hashlib.sha256((SYNTHETIC / name).read_bytes()).hexdigest()
            self.assertEqual(digest, value, name)

    def test_checksum_rule_is_documented(self):
        self.assertIn("hashes every committed synthetic file and compares it with `data/raw/synthetic/SHA256SUMS`. "
                      "Any difference stops the run.", MODULE7)
        self.assertIn("**Re-hash the sources** and confirm they did not change during the run.", MODULE7)
        self.assertIn("This page does not re-hash the files", self.text)

    # ---------------------------------------------------------------- 4 quoted facts
    def test_synthetic_facts_come_from_the_metadata_and_readme(self):
        self.assertEqual(METADATA["dataset_type"], "synthetic_simulation")
        self.assertEqual(METADATA["random_seed"], 42)
        self.assertEqual((METADATA["date_start"], METADATA["date_end"]), ("2025-01-01", "2025-12-31"))
        self.assertEqual(METADATA["currency"], "LKR")
        self.assertIn("Sri Lanka-inspired", METADATA["country_context"])
        self.assertIn("not real hospital data", METADATA["country_context"])
        self.assertIn("Generation is seeded (seed 42), so the data can be recreated exactly.", README)
        self.assertIn("`data_provenance = SYNTHETIC_SIMULATION`", README)
        self.assertIn("`capacity_audit.csv`, a small synthetic capacity summary", README)
        for fact in ("Random seed 42", "Period 1 Jan – 31 Dec 2025", "amounts in LKR", "SYNTHETIC_SIMULATION",
                     "not representative of Sri Lankan hospitals"):
            self.assertIn(fact, self.text)

    def test_brazil_facts_come_from_source_md(self):
        for fact in ("110,527 appointments, 14 columns, Brazil, 2016", "CC BY-NC-SA 4.0", "Joni Hoppen",
                     "Aquarela Analytics", "**unchanged original** file",
                     "prepared but **not yet analysed**, and it is never combined with the synthetic hospital data"):
            self.assertIn(fact, SOURCE_MD)
        for fact in ("110,527 appointments", "Brazil, 2016; 14 columns", "CC BY-NC-SA 4.0", "Prepared, not analysed",
                     "It is never combined with the synthetic data and no figure in this dashboard comes from it."):
            self.assertIn(fact, self.text)

    def test_other_checks_are_documented(self):
        self.assertIn("the 72 validator checks on the committed files", README)
        self.assertIn("Module 3 checks passed: **54/54**", MODULE3)
        self.assertIn("Tests that need Module 3 outputs regenerate them in a temporary folder", README)
        self.assertIn("Module 3 pipeline 54 checks", self.text)
        self.assertIn("so this page cannot check them", self.text)

    def test_workflow_and_tools_are_documented(self):
        for notebook in ("01_data_generation.ipynb", "02_data_cleaning.ipynb",
                         "03_data_cleaning_feature_engineering.ipynb", "04_noshow_prediction.ipynb",
                         "05_demand_forecasting.ipynb", "06_operations_optimization.ipynb"):
            self.assertIn(f"`{notebook}`", README)
        self.assertIn("| 6. Operations optimisation (experimental) |", README)
        self.assertIn("runs 67 data-quality checks", README)
        for package in ("numpy", "pandas", "scipy", "scikit-learn", "matplotlib", "seaborn", "duckdb", "jupyter",
                        "openpyxl", "streamlit", "plotly"):
            self.assertRegex(REQUIREMENTS, rf"(?m)^{package}==")
        self.assertIn("Power BI Service", README)

    def test_limitations_use_the_stored_figures(self):
        kpis = {r["kpi_id"]: r for r in read_rows(REPORTS / "sql" / "overall_kpis.csv")}
        noshow = json.loads((REPORTS / "noshow" / "final_test_metrics.json").read_text())
        forecast = json.loads((REPORTS / "forecasting" / "final_test_metrics.json").read_text())
        for sentence in (
                f"the model's ROC-AUC was {half_up(noshow['test_metrics']['roc_auc'], '0.001')} against "
                f"{half_up(noshow['test_baselines']['baseline_lead_time_only']['roc_auc'], '0.001')}",
                f"Test WAPE was {half_up(forecast['test_selected']['wape_pct_total'], '0.01')}% for the network but "
                f"{half_up(forecast['test_selected']['wape_pct_branch_department'], '0.01')}% across clinics",
                f"(level-balanced MASE {half_up(forecast['test_selected']['level_balanced_mase'], '0.001')} against "
                f"{half_up(forecast['test_fallback']['level_balanced_mase'], '0.001')})",
                f"Satisfaction comes from {half_up(kpis['K27']['value'], '0.01')}% of completed visits"):
            with self.subTest(sentence=sentence[:40]):
                self.assertIn(sentence, self.text)
        for caveat in ("30-minute slot assumption", "Estimates are not losses", "no payment dates",
                       "Descriptive comparisons"):
            self.assertIn(caveat, MODULE7)

    def test_every_number_on_the_page_comes_from_a_source(self):
        allowed = {Decimal(n) for n in ("0", "1", "2", "3", "4", "5", "6", "7", "8", "01", "15", "30", "31", "42",
                                        "52", "54", "67", "72", "90", "110527", "2016", "2025", "256", "4.0",
                                        "10", "14", "12", "13", "29", "44", "50", "21", "22", "26", "39", "40",
                                        "43", "45", "47", "49", "11", "25")}
        allowed |= {Decimal(str(v)) for v in SUMMARY["row_counts"].values()}
        allowed.add(Decimal("22195"))                      # K09, traced by test_row_counts_match_the_run_summary
        found = [n.replace("−", "-").replace("+", "").replace(",", "") for n in NUMBER.findall(self.text)]
        limits = re.findall(r"\d+\.\d+", " ".join(s for s in sentences(self.text)
                                                  if re.search(r"ROC-AUC|WAPE|MASE|Satisfaction comes", s)))
        allowed |= {Decimal(v) for v in limits}            # traced by test_limitations_use_the_stored_figures
        self.assertGreater(len(found), 30)
        self.assertEqual([n for n in found if Decimal(n) not in allowed], [])

    # ---------------------------------------------------------------- 5 wording
    def test_no_realism_or_real_hospital_claims(self):
        for sentence in re.split(r"(?<=[.;])\s+", self.text):       # whole sentences: a colon keeps its lead-in
            if re.search(r"(?i)realistic|representative|real hospital|real patient|every possible|eliminat", sentence):
                self.assertRegex(sentence, r"(?i)\b(not|no|cannot|neither|nothing)\b", sentence)

    def test_tests_checks_and_evaluation_are_distinguished(self):
        for phrase in ("Descriptive analysis (Sections 1–5).", "Model evaluation (Section 6).",
                       "Historical backtesting (Section 7).", "Automated software tests are a different thing again.",
                       "neither shows that the simulated data is realistic", "It measures a model, not the data"):
            self.assertIn(phrase, self.text)

    def test_module6_is_not_presented_as_a_result(self):
        for sentence in sentences(self.text):
            if re.search(r"(?i)optimi[sz]", sentence):
                self.assertRegex(sentence, r"(?i)experimental|not validated|not shown|not included", sentence)
        self.assertNotIn("optimization/", self.text)

    # ---------------------------------------------------------------- 7 boundary
    def test_page_reads_exactly_its_registered_sources(self):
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
        self.assertEqual(sorted(set(loaded)), sorted(set(dq.SOURCE_KEYS) | set(data.SHELL_SOURCE_KEYS)))
        self.assertFalse(any(data.SOURCES[k].path.startswith("optimization/") for k in loaded))


# ------------------------------------------------------------------------------------ failure handling
class DataQualityFailureTests(unittest.TestCase):
    def assert_stopped(self, app, *fragments):
        self.assertEqual([e.message for e in app.exception], [])
        self.assertEqual(len(app.error), 1)
        for fragment in fragments:
            self.assertIn(fragment, app.error[0].value)
        text = page_text(app)
        self.assertNotIn("SQL checks passed", text)
        self.assertNotIn("found no violations", text)
        self.assertEqual(len(app.dataframe), 0)
        self.assertEqual(len(app.table), 0)
        self.assertEqual(len(app.code), 0)
        self.assertIn("Synthetic data.", text)

    def damaged(self, relative: str, change, *fragments):
        with tempfile.TemporaryDirectory() as folder:
            root = copy_reports(Path(folder))
            path = root / relative
            (rewrite_json if path.suffix == ".json" else rewrite_csv)(path, change)
            self.assert_stopped(run_page(root), *fragments)

    def test_each_missing_source_stops_the_page(self):
        for key in dq.SOURCE_KEYS:
            relative = data.SOURCES[key].path
            with self.subTest(source=relative), tempfile.TemporaryDirectory() as folder:
                root = copy_reports(Path(folder))
                (root / relative).unlink()
                self.assert_stopped(run_page(root), Path(relative).name)

    def test_missing_column_stops_the_page(self):
        self.damaged("sql/data_quality_checks.csv",
                     lambda f, rows: ([c for c in f if c != "violations"], rows), "violations")

    def test_missing_summary_field_stops_the_page(self):
        self.damaged("sql/sql_run_summary.json", lambda c: c["quality_checks"].pop("failed"), "quality_checks.failed")

    def test_pass_flag_that_disagrees_with_violations_stops_the_page(self):
        self.damaged("sql/data_quality_checks.csv",
                     lambda f, rows: (f, [dict(r, violations="3") if r["check_id"] == "S12" else r for r in rows]),
                     "check S12 is marked passed=True with 3 violation(s)")

    def test_totals_that_disagree_with_the_check_list_stop_the_page(self):
        self.damaged("sql/sql_run_summary.json", lambda c: c["quality_checks"].update(total=68, passed=68),
                     "do not match the 67 checks")

    def test_missing_check_stops_the_page(self):
        def change(fields, rows):
            return fields, [r for r in rows if r["check_id"] != "M09"]
        with tempfile.TemporaryDirectory() as folder:
            root = copy_reports(Path(folder))
            rewrite_csv(root / "sql" / "data_quality_checks.csv", change)
            rewrite_json(root / "sql" / "sql_run_summary.json",
                         lambda c: c["quality_checks"].update(total=66, passed=66))
            self.assert_stopped(run_page(root), "missing ['M09']")

    def test_duplicate_or_mislabelled_check_stops_the_page(self):
        self.damaged("sql/data_quality_checks.csv",
                     lambda f, rows: (f, [dict(r, layer="model") if r["check_id"] == "S01" else r for r in rows]),
                     "check id 'S01' with layer 'model'")

    def test_invalid_values_stop_the_page(self):
        for check_id, change, fragment in (
                ("S05", {"violations": "-1"}, "whole numbers of at least 0"),
                ("S05", {"violations": "x"}, "violations"),
                ("S05", {"passed": "yes"}, "'passed' must be True or False")):
            with self.subTest(change=change):
                self.damaged("sql/data_quality_checks.csv",
                             lambda f, rows: (f, [dict(r, **change) if r["check_id"] == check_id else r for r in rows]),
                             fragment)

    def test_row_counts_that_contradict_a_passed_check_stop_the_page(self):
        self.damaged("sql/sql_run_summary.json", lambda c: c["row_counts"].update(fact_payment=86886),
                     "fact_payment has 86886 rows and stg_payments 86887, but check M06 is marked passed")

    def test_bad_hash_record_stops_the_page(self):
        self.damaged("sql/sql_run_summary.json",
                     lambda c: c["source_file_sha256"].update({"payments.csv": "not-a-hash"}), "source_file_sha256")

    def test_missing_limitation_figure_stops_the_page(self):
        self.damaged("noshow/final_test_metrics.json", lambda c: c["test_baselines"].pop("baseline_lead_time_only"),
                     "limitation figure")

    def test_a_consistent_failed_check_is_shown_as_failed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = copy_reports(Path(folder))
            rewrite_csv(root / "sql" / "data_quality_checks.csv",
                        lambda f, rows: (f, [dict(r, violations="4", passed="False") if r["check_id"] == "S33" else r
                                             for r in rows]))
            rewrite_json(root / "sql" / "sql_run_summary.json",
                         lambda c: c["quality_checks"].update(passed=66, failed=1))
            app = run_page(root, view="Failed checks only")
        self.assertEqual([e.message for e in app.exception], [])
        self.assertEqual(len(app.error), 1)
        self.assertIn("1 of 67 data-quality checks failed", app.error[0].value)
        text = page_text(app)
        self.assertIn("1 of 67 SQL checks failed (S33).", text)
        self.assertNotIn("found no violations", text)
        self.assertIn('SQL checks passed</div><div class="mi-kpi-value">66 of 67</div>',
                      " ".join(m.value for m in app.markdown))
        self.assertTrue(app.expander[0].proto.expanded)                 # opened when a check failed
        failed = frames_by_header(app)["Check"]
        self.assertEqual((list(failed["Check"]), list(failed["Violations"]), list(failed["Result"])),
                         (["S33"], [4], ["Failed"]))
        group = frames_by_header(app)["Group"]
        self.assertEqual(list(group.loc[group["Group"] == "Dates and times", "Passed"]), ["8 of 9"])


# ------------------------------------------------------------------------------------ landing page
class LandingPageTests(unittest.TestCase):
    """The former landing page, now the hidden "About this dashboard" page (Home is the default page)."""

    @classmethod
    def setUpClass(cls):
        from streamlit.testing.v1 import AppTest
        cls.app = AppTest.from_file(str(APP), default_timeout=90).run()
        cls.app.switch_page("views/about.py").run()
        cls.raw = " ".join(m.value for m in cls.app.markdown)

    def test_all_eight_sections_are_built_and_navigable(self):
        source = APP.read_text(encoding="utf-8")
        titles = re.findall(r'title="(\d) · ([^"]+)"', source)
        self.assertEqual([n for n, _ in titles], [str(n) for n in range(1, 9)])
        self.assertIn('url_path="data-quality-methodology"', source)
        self.assertEqual(self.raw.count("mi-badge mi-live"), 8)
        self.assertNotIn('<span class="mi-badge">Planned</span>', self.raw)
        self.assertNotIn("Coming next", " ".join(c.value for c in self.app.caption))
        self.assertNotIn("Sections marked Planned", self.raw)
        for view in re.findall(r'"(views/[a-z_]+\.py)"', source):
            self.assertTrue((APP.parent / view).is_file(), view)
        self.assertEqual([e.message for e in self.app.exception], [])

    def test_landing_sources_match_what_each_page_loads(self):
        import ast
        from streamlit.testing.v1 import AppTest
        tree = ast.parse(APP.read_text(encoding="utf-8"))
        literal = {t.id: node.value for node in tree.body if isinstance(node, ast.Assign)
                   for t in node.targets if isinstance(t, ast.Name)}
        sections = ast.literal_eval(literal["PLANNED_SECTIONS"])
        pages = ast.literal_eval(literal["BUILT_PAGES"])
        self.assertEqual([title for title, _, _ in sections], list(pages))
        by_path = {spec.path: key for key, spec in data.SOURCES.items()}
        original = data.load
        for title, _, listed in sections:
            with self.subTest(section=title):
                self.assertTrue(all(path in by_path for path in listed), listed)
                loaded = []

                def recording_load(key, *args, **kwargs):
                    loaded.append(key)
                    return original(key, *args, **kwargs)

                app = AppTest.from_file(str(APP), default_timeout=90).run()
                data.load = recording_load
                try:
                    app.switch_page(pages[title]).run()
                finally:
                    data.load = original
                self.assertEqual([e.message for e in app.exception], [])
                shell = {data.SOURCES[k].path for k in data.SHELL_SOURCE_KEYS}
                self.assertEqual(sorted({data.SOURCES[k].path for k in loaded}), sorted(set(listed) | shell))

    def test_section_eight_card_lists_the_page_sources(self):
        for path in dq.SOURCES:
            self.assertIn(path.replace("/", "/<wbr>").replace("_", "_<wbr>"), self.raw)
        self.assertIn("unanalysed Brazil dataset", self.raw)


if __name__ == "__main__":
    unittest.main()
