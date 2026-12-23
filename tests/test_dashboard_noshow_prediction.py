"""No-Show Prediction page tests (src/dashboard/views/noshow_prediction.py, Phase 4B-6).

Run from the project root:
    python -m unittest discover -s tests -p test_dashboard_noshow_prediction.py -v

The committed Module 4 outputs are read here independently (json and csv from the standard library), not
through the dashboard's loader, and the page is checked against them:
  1 the page renders with the synthetic-data notice, its sources and the evaluation-only caveats
  2 the reported comparison (model 0.594 / 0.135, lead-time baseline 0.597 / 0.134) matches the source
  3 metrics recalculated from the confusion matrix; takeaways and a number audit of the page text
  4 every chart's data and hover labels, including each subgroup view; neutral colours for model and baseline
  5 wording: no "outperforms the baseline", deployment, patient-level, prevention, revenue, optimal-threshold
    or causal claims unless negated; ROC-AUC explained as ranking, PR-AUC against prevalence
  6 missing files, missing fields, invalid metric values and inconsistent outputs stop the page
  7 only the four registered evaluation outputs are read; validation rows are never shown as test results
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

from helpers import PROJECT_ROOT

from dashboard import charts, data  # noqa: E402
from dashboard.views import noshow_prediction as nsp  # noqa: E402

APP = PROJECT_ROOT / "src" / "dashboard" / "app.py"
PAGE = "views/noshow_prediction.py"
NOSHOW = PROJECT_ROOT / "reports" / "noshow"
METRICS_FILE = NOSHOW / "final_test_metrics.json"
THRESHOLD_FILE = NOSHOW / "threshold_comparison_test.csv"
SUBGROUP_FILE = NOSHOW / "subgroup_evaluation.csv"
IMPORTANCE_FILE = NOSHOW / "feature_importance_permutation.csv"
DESIGN_DOC = PROJECT_ROOT / "docs" / "MODULE4_NOSHOW_PREDICTION.md"

NUMBER = re.compile(r"(?<![A-Za-z_\d.])-?\d[\d,]*(?:\.\d+)?")
# Fixed wording: Section 6, Module 1/3/4, 0.5 / 1.0 scale ends, 100,000 bookings (Section 3), 95% intervals,
# 500 / 1,000 resamples, 0.05% floor, dates in the design (1 Jan, 15 Sep, 16 Sep, 6 Nov, 7 Nov, 31 Dec 2025).
STATIC_NUMBERS = {Decimal(n) for n in ("0", "0.5", "1.0", "1", "3", "4", "6", "7", "15", "16", "31", "95", "100000",
                                       "500", "1000", "0.05", "2025", "50")}


# ------------------------------------------------------------------------------------ helpers
def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def D(value) -> Decimal:
    return Decimal(str(value))


def q(value, places: str) -> Decimal:
    return D(value).quantize(Decimal(places), ROUND_HALF_UP)


def a3(value) -> str:
    return str(q(value, "0.001"))


def a4(value) -> str:
    return str(q(value, "0.0001"))


def pct1(fraction) -> str:
    return f"{q(D(fraction) * 100, '0.1')}%"


def count(value) -> str:
    return f"{int(D(value)):,}"


def decode(values) -> list:
    if isinstance(values, dict) and "bdata" in values:
        array = np.frombuffer(base64.b64decode(values["bdata"]), dtype=np.dtype(values["dtype"]))
        return array.reshape(values["shape"]).tolist() if "shape" in values else array.tolist()
    return list(values)


def run_page(reports_dir: Path | None = None, group: str | None = None):
    from streamlit.testing.v1 import AppTest
    previous = data.REPORTS_DIR
    if reports_dir is not None:
        data.REPORTS_DIR = reports_dir
    try:
        app = AppTest.from_file(str(APP), default_timeout=60).run()
        app.switch_page(PAGE).run()
        if group is not None:
            app.radio(key="nsp_group").set_value(group).run()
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


def sentences(text: str) -> list[str]:
    return re.split(r"(?<=[.;:])\s+", text)


def copy_reports(folder: Path) -> Path:
    shutil.copytree(NOSHOW, folder / "noshow")
    return folder


def guard(path: Path) -> None:
    assert not path.resolve().is_relative_to(NOSHOW.resolve()), "refusing to modify a committed report"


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


class Sources:
    metrics = json.loads(METRICS_FILE.read_text(encoding="utf-8"))
    test = metrics["test_metrics"]
    lead = metrics["test_baselines"]["baseline_lead_time_only"]
    prior = metrics["test_baselines"]["baseline_prior"]
    selection = metrics["selection"]
    thresholds = read_rows(THRESHOLD_FILE)
    subgroups = [r for r in read_rows(SUBGROUP_FILE) if r["split"] == "test"]
    importance = read_rows(IMPORTANCE_FILE)

    @classmethod
    def group(cls, group_by):
        return [r for r in cls.subgroups if r["group_by"] == group_by]


# ------------------------------------------------------------------------------------ page tests
class PredictionPageTests(unittest.TestCase, Sources):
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
        self.assertEqual(len(self.figs), 5)   # 4 evaluation charts + the permutation-importance chart (redesign)

    def test_synthetic_notice_sources_and_evaluation_only(self):
        self.assertIn("Synthetic data.", self.text)
        self.assertIn(data.SYNTHETIC_NOTE, self.text)
        for path in nsp.SOURCES:
            self.assertIn(path, self.text)
        self.assertIn("Evaluation results only: no patient-level risk scores.", self.text)
        self.assertIn("The model is evaluated, not deployed; no patient-level risk scores are shown.", self.text)

    # ---------------------------------------------------------------- 2 the reported comparison
    def test_reported_comparison_matches_the_source(self):
        self.assertEqual((a3(self.test["roc_auc"]), a3(self.test["pr_auc"])), ("0.594", "0.135"))
        self.assertEqual((a3(self.lead["roc_auc"]), a3(self.lead["pr_auc"])), ("0.597", "0.134"))
        self.assertEqual(self.selection["family"], "Logistic Regression")
        for title, value in (("Model ROC-AUC (test)", "0.594"), ("Lead-time-only baseline ROC-AUC", "0.597"),
                             ("Model PR-AUC (test)", "0.135"), ("Lead-time-only baseline PR-AUC", "0.134")):
            with self.subTest(card=title):
                self.assertIn(f'{title}</div><div class="mi-kpi-value">{value}</div>', self.cards)

    def test_baselines_lie_inside_the_model_intervals(self):
        roc, pr = self.test["roc_auc_ci95"], self.test["pr_auc_ci95"]
        self.assertTrue(roc[0] <= self.lead["roc_auc"] <= roc[1])
        self.assertTrue(pr[0] <= self.lead["pr_auc"] <= pr[1])
        self.assertIn("The model does not outperform the lead-time-only baseline.", self.text)
        self.assertIn(f"Both baseline values lie inside the model's 95% intervals ({a3(roc[0])}–{a3(roc[1])} and "
                      f"{a3(pr[0])}–{a3(pr[1])}), so the two cannot be told apart.", self.text)

    def test_design_quotes_appear_in_the_module4_document(self):
        doc = DESIGN_DOC.read_text(encoding="utf-8")
        for fact in ("When an appointment is booked, how likely is it that the patient will not attend?",
                     "`no_show`: 1 = No Show, 0 = Completed", "Cancelled appointments (removed in Module 3)",
                     "Predictions are made **on the booking date**", "Train (1 Jan – 15 Sep 2025)",
                     "Validation (16 Sep – 6 Nov)", "Test (7 Nov – 31 Dec)", "Loaded **once**"):
            self.assertIn(fact, doc)
        self.assertIn("train 1 Jan – 15 Sep 2025, validation 16 Sep – 6 Nov, test 7 Nov – 31 Dec", self.text)

    # ---------------------------------------------------------------- 3 recalculation and sentences
    def test_threshold_metrics_recalculate_from_the_confusion_matrix(self):
        tp, fp, fn, tn = (self.test[k] for k in ("tp", "fp", "fn", "tn"))
        self.assertEqual(tp + fp + fn + tn, self.test["n"])
        self.assertEqual(tp + fn, self.test["positives"])
        self.assertAlmostEqual(self.test["precision"], tp / (tp + fp))
        self.assertAlmostEqual(self.test["recall"], tp / (tp + fn))
        self.assertEqual(q(100 * D(self.test["positives"]) / D(self.test["n"]), "0.01"), D(self.test["prevalence_pct"]))
        table = self.app.dataframe[1].value
        self.assertEqual(table.to_dict("list"), {"Test bookings": ["Was a no-show", "Was attended"],
                                                 "Flagged": [count(tp), count(fp)], "Not flagged": [count(fn), count(tn)]})

    def test_takeaways_quote_the_sources(self):
        t = self.test
        flagged = t["tp"] + t["fp"]
        for sentence in (
                f"Predictive performance is modest. On {count(t['n'])} held-out test bookings the model's ROC-AUC was "
                f"{a3(t['roc_auc'])}, where 0.5 is chance and 1.0 is perfect.",
                f"PR-AUC was {a3(t['pr_auc'])} against a chance level of {a3(D(t['prevalence_pct']) / 100)}, the share "
                f"of no-shows in the test sample ({t['prevalence_pct']:.2f}%).",
                f"{count(flagged)} bookings ({t['flagged_pct']:.2f}%) were flagged; {count(t['tp'])} of them were "
                f"no-shows (precision {pct1(t['precision'])}). {count(t['fn'])} of the {count(t['positives'])} "
                f"no-shows were not flagged (recall {pct1(t['recall'])}).",
                f"Lower than the {q(100 * D(t['n'] - t['positives']) / D(t['n']), '0.01')}% from predicting that "
                "everyone attends"):
            with self.subTest(sentence=sentence[:50]):
                self.assertIn(sentence, self.text)

    def test_every_number_on_the_page_comes_from_a_source(self):
        allowed = set(STATIC_NUMBERS)

        def add(value):
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                v = D(value)
                allowed.update({v, q(v, "0.001"), q(v, "0.01"), q(v, "0.1"), q(v * 100, "0.1"), q(v * 100, "0.01"),
                                q(v, "1")})
            elif isinstance(value, str):
                allowed.update(D(t.replace(",", "")) for t in NUMBER.findall(value))
            elif isinstance(value, dict):
                for item in value.values():
                    add(item)
            elif isinstance(value, list):
                for item in value:
                    add(item)

        add(self.metrics)
        for rows in (self.thresholds, self.subgroups, self.importance):
            for row in rows:
                for cell in row.values():
                    try:
                        add(float(cell))
                    except ValueError:
                        add(cell)
        t = self.test
        allowed.add(D(t["tp"] + t["fp"]))                                                  # bookings flagged
        allowed.add(q(100 * D(t["n"] - t["positives"]) / D(t["n"]), "0.01"))              # accuracy trap
        allowed.add(q(D(t["prevalence_pct"]) / 100, "0.001"))                              # PR-AUC chance level
        found = NUMBER.findall(self.text)
        self.assertGreater(len(found), 40)
        self.assertEqual([n for n in found if D(n.replace(",", "")) not in allowed], [])

    # ---------------------------------------------------------------- 5 wording
    def test_no_claim_that_the_model_beats_the_baseline(self):
        lowered = self.text.lower()
        for phrase in ("outperforms the", "better than the baseline", "beats the", "improves on the baseline",
                       "stronger than the baseline"):
            self.assertNotIn(phrase, lowered)
        for sentence in sentences(self.text):
            if re.search(r"outperform", sentence, re.IGNORECASE):
                self.assertRegex(sentence, r"(?i)\bnot\b", sentence)

    def test_roc_and_pr_auc_are_explained(self):
        self.assertIn("ROC-AUC measures ranking, not accuracy.", self.text)
        self.assertIn("It is not the share of correct predictions.", self.text)
        self.assertIn("Its chance level is the share of no-shows in the test sample", self.text)

    def test_no_deployment_patient_prevention_revenue_or_causal_claims(self):
        checks = (r"deploy\w*|in use|used by (?:a|the|any) hospital|ready for",
                  r"prevent\w*|reduce[sd]? no-shows|revenue",
                  r"optimal|optimum|best threshold|recommended threshold",
                  r"\bcaus\w*|\bdrives?\b|\bdriven by\b|\bbecause patients\b",
                  r"patient-level|individual patient|risk scores?")
        for sentence in sentences(self.text):
            for pattern in checks:
                if re.search(pattern, sentence, re.IGNORECASE):
                    self.assertRegex(sentence, r"(?i)\b(not|no|never|cannot)\b", sentence)
        self.assertIn("It is not deployed.", self.text)
        self.assertIn("It does not prevent no-shows or change revenue.", self.text)
        self.assertIn("it is not an operational optimum", self.text)

    def test_section3_distinction_is_stated(self):
        self.assertIn("This page differs from Section 3.", self.text)
        self.assertIn("1,132 of 14,164 test bookings (cancellations excluded)", self.text)

    def test_no_patient_level_data_is_shown(self):
        for frame in self.app.dataframe:
            columns = " ".join(map(str, frame.value.columns)).lower()
            self.assertNotRegex(columns, r"patient_id|appointment_id|booking_id|probability_of|risk_score")
            self.assertLessEqual(len(frame.value), 30)

    # ---------------------------------------------------------------- 4 charts
    def assert_comparison(self, title, metric, chance_label):
        fig = self.figs[title]
        bar = fig["data"][0]
        ci = self.test[f"{metric}_ci95"]
        self.assertEqual(decode(bar["y"]), ["Selected model (logistic regression)", "Lead-time-only baseline",
                                            chance_label])
        self.assertEqual(decode(bar["x"]), [self.test[metric], self.lead[metric], self.prior[metric]])
        colours = bar["marker"]["color"]
        self.assertEqual(colours[0], colours[1])                         # model and baseline look the same
        self.assertNotEqual(colours[0], colours[2])
        self.assertEqual(fig["layout"]["xaxis"]["range"], [0, 1])
        # The axis is labelled to its end: 1.0 is a listed tick, so the scale cannot appear to stop at 0.8.
        self.assertEqual(fig["layout"]["xaxis"]["tickvals"][-1], 1.0)
        self.assertEqual(fig["layout"]["xaxis"]["ticktext"][-1], "1.0")
        self.assertNotIn("error_x", bar)
        intervals = [t for t in fig["data"] if t.get("name") == "95% interval"]
        self.assertEqual(len(intervals), 1)                               # no invented baseline interval
        self.assertEqual(decode(intervals[0]["x"]), list(ci))
        self.assertEqual(decode(intervals[0]["y"]), ["Selected model (logistic regression)"] * 2)
        labels = {a["y"]: a["text"] for a in fig["layout"]["annotations"] if a["y"] in decode(bar["y"])}
        self.assertEqual(labels, {n: a3(v) for n, v in zip(decode(bar["y"]), decode(bar["x"]))})
        self.assertEqual([c[2] for c in bar["customdata"]],
                         [f"95% interval {a3(ci[0])}–{a3(ci[1])}", "No interval stored", "Reference level"])

    def test_roc_comparison_chart(self):
        self.assert_comparison("ROC-AUC on the test bookings (ranking; 0.5 = chance)", "roc_auc", "Chance (no information)")

    def test_pr_comparison_chart(self):
        self.assert_comparison("PR-AUC on the test bookings (chance = share of no-shows)", "pr_auc",
                               "Chance (share of no-shows)")
        self.assertAlmostEqual(self.prior["pr_auc"], self.test["positives"] / self.test["n"])

    def test_importance_chart_holds_every_stored_input(self):
        """Added in the redesign: every input's stored mean and standard deviation, largest drop first."""
        fig = self.figs["Drop in validation ROC-AUC when each input is shuffled"]
        rows = sorted(self.importance, key=lambda r: -float(r["roc_auc_drop_mean"]))
        bar = fig["data"][0]
        self.assertEqual(decode(bar["y"]), [r["feature"] for r in rows])
        self.assertEqual(decode(bar["x"]), [float(r["roc_auc_drop_mean"]) for r in rows])
        self.assertEqual(decode(bar["error_x"]["array"]), [float(r["roc_auc_drop_std"]) for r in rows])
        self.assertEqual(len(rows), len(self.importance))          # no input dropped, negatives included

    def test_tradeoff_chart(self):
        fig = self.figs["Precision and recall by share of test bookings flagged"]
        rows = sorted([r for r in self.thresholds if r["rule"].startswith("top ")], key=lambda r: float(r["flagged_pct"]))
        for name, column in (("Precision (flagged bookings that were no-shows)", "precision"),
                             ("Recall (no-shows that were flagged)", "recall")):
            t = next(t for t in fig["data"] if t.get("name") == name)
            self.assertEqual(decode(t["x"]), [float(r["flagged_pct"]) for r in rows])
            self.assertEqual([round(v, 6) for v in decode(t["y"])], [round(100 * float(r[column]), 6) for r in rows])
            self.assertEqual([c[3:] for c in t["customdata"]],
                             [[count(r["tp"]), count(int(r["tp"]) + int(r["fp"]))] for r in rows])
        line = [s for s in fig["layout"]["shapes"] if s["type"] == "line"][0]
        self.assertEqual(line["y0"], self.test["prevalence_pct"])
        for trace in fig["data"]:
            self.assertNotRegex(str(trace.get("name")), r"(?i)best|optimal|selected")

    def assert_subgroups(self, app, label, group_by):
        fig = figures(app)[f"Test ROC-AUC by {label.lower()}, with 95% intervals"]
        t = fig["data"][0]
        rows = self.group(group_by)
        if group_by == "appointment_weekday":
            rows = sorted(rows, key=lambda r: nsp.WEEKDAYS.index(r["group"]))
        self.assertEqual(decode(t["x"]), [float(r["roc_auc"]) for r in rows])
        self.assertEqual(decode(t["y"]), [f"{r['group']}<br>n = {count(r['n'])}, {count(r['positives'])} no-shows"
                                          for r in rows])
        self.assertEqual([c[1:4] for c in t["customdata"]],
                         [[a4(r["roc_auc"]), a4(r["roc_auc_ci_low"]), a4(r["roc_auc_ci_high"])] for r in rows])
        chance = [r["group"] for r in rows if float(r["roc_auc_ci_low"]) <= 0.5]
        text = page_text(app)
        if chance:
            self.assertIn(f"The interval for {', '.join(chance)} includes 0.5", text)
        else:
            self.assertIn("Every interval here excludes 0.5.", text)

    def test_patient_type_view(self):
        self.assert_subgroups(self.app, "Patient type", "patient_type")
        first = self.group("patient_type")[0]
        self.assertEqual(first["group"], "First-time")
        self.assertIn(f"It cannot be shown to rank first-time patients better than chance. Their test ROC-AUC is "
                      f"{a4(first['roc_auc'])} with a 95% interval of {a4(first['roc_auc_ci_low'])}–"
                      f"{a4(first['roc_auc_ci_high'])}, which includes 0.5", self.text)

    def test_age_group_and_weekday_views(self):
        for label, group_by in (("Age group", "age_group"), ("Weekday", "appointment_weekday")):
            with self.subTest(view=label):
                app = run_page(group=label)
                self.assertEqual([e.message for e in app.exception], [])
                self.assert_subgroups(app, label, group_by)

    def test_validation_rows_are_never_shown_as_test(self):
        validation = [r for r in read_rows(SUBGROUP_FILE) if r["split"] == "validation" and r["group_by"] == "patient_type"]
        shown = decode(figures(self.app)["Test ROC-AUC by patient type, with 95% intervals"]["data"][0]["x"])
        self.assertNotEqual(shown, [float(r["roc_auc"]) for r in validation])

    def test_importance_is_described_without_causes(self):
        top = max(self.importance, key=lambda r: float(r["roc_auc_drop_mean"]))
        self.assertEqual(top["feature"], "lead_time_days")
        self.assertIn(f"shuffling lead_time_days lowered the model's ROC-AUC by {a3(top['roc_auc_drop_mean'])}", self.text)
        self.assertIn("This describes the model, not why patients miss appointments.", self.text)
        table = self.app.dataframe[-1].value
        self.assertEqual(list(table["Input"]), [r["feature"] for r in sorted(
            self.importance, key=lambda r: -float(r["roc_auc_drop_mean"]))])


# ------------------------------------------------------------------------------------ failure handling
class PredictionFailureTests(unittest.TestCase):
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
            rewrite_json(root / "noshow" / METRICS_FILE.name, change)
            self.assert_stopped(run_page(root), *fragments)

    def damaged_csv(self, name, change, *fragments):
        with tempfile.TemporaryDirectory() as folder:
            root = copy_reports(Path(folder))
            rewrite_csv(root / "noshow" / name, change)
            self.assert_stopped(run_page(root), *fragments)

    def test_each_missing_output_stops_the_page(self):
        for path in (METRICS_FILE, THRESHOLD_FILE, SUBGROUP_FILE, IMPORTANCE_FILE):
            with self.subTest(source=path.name), tempfile.TemporaryDirectory() as folder:
                root = copy_reports(Path(folder))
                (root / "noshow" / path.name).unlink()
                self.assert_stopped(run_page(root), path.name)

    def test_missing_baseline_stops_the_page(self):
        self.damaged_json(lambda c: c["test_baselines"].pop("baseline_lead_time_only"),
                          "baseline_lead_time_only is missing")

    def test_missing_metric_field_stops_the_page(self):
        self.damaged_json(lambda c: c["test_metrics"].pop("pr_auc"), "test_metrics is missing ['pr_auc']")

    def test_missing_top_level_key_stops_the_page(self):
        self.damaged_json(lambda c: c.pop("test_metrics"), "test_metrics")

    def test_non_numeric_metric_stops_the_page(self):
        self.damaged_json(lambda c: c["test_metrics"].update(roc_auc="high"), "test_metrics.roc_auc", "not a number")

    def test_nan_metric_stops_the_page(self):
        self.damaged_json(lambda c: c["test_baselines"]["baseline_lead_time_only"].update(pr_auc=float("nan")),
                          "baseline_lead_time_only.pr_auc")

    def test_metric_outside_0_1_stops_the_page(self):
        def change(c):
            c["test_metrics"]["roc_auc"] = 1.4
            c["test_metrics"]["roc_auc_ci95"] = [1.3, 1.5]
        self.damaged_json(change, "outside 0-1")

    def test_estimate_outside_its_interval_stops_the_page(self):
        self.damaged_json(lambda c: c["test_metrics"].update(pr_auc_ci95=[0.15, 0.17]), "not inside its 95% interval")

    def test_confusion_counts_that_do_not_add_up_stop_the_page(self):
        self.damaged_json(lambda c: c["test_metrics"].update(tp=c["test_metrics"]["tp"] + 5),
                          "confusion-matrix counts do not add up")

    def test_precision_that_does_not_match_counts_stops_the_page(self):
        self.damaged_json(lambda c: c["test_metrics"].update(precision=0.25), "precision does not match")

    def test_baseline_on_a_different_sample_stops_the_page(self):
        self.damaged_json(lambda c: c["test_baselines"]["baseline_lead_time_only"].update(n=14000),
                          "not scored on the same test sample")

    def test_threshold_not_frozen_selection_stops_the_page(self):
        self.damaged_json(lambda c: c["selection"].update(threshold=0.2), "not the frozen selection threshold")

    def test_threshold_rows_that_do_not_add_up_stop_the_page(self):
        self.damaged_csv(THRESHOLD_FILE.name,
                         lambda f, rows: (f, [dict(r, tn=str(int(r["tn"]) + 1)) if i == 2 else r for i, r in enumerate(rows)]),
                         "threshold_comparison_test.csv", "do not add up")

    def test_blank_threshold_metric_stops_the_page(self):
        self.damaged_csv(THRESHOLD_FILE.name,
                         lambda f, rows: (f, [dict(r, precision="") if i == 20 else r for i, r in enumerate(rows)]),
                         "precision", "data row 21")

    def test_missing_subgroup_view_stops_the_page(self):
        self.damaged_csv(SUBGROUP_FILE.name,
                         lambda f, rows: (f, [r for r in rows if not (r["split"] == "test" and r["group_by"] == "age_group")]),
                         "no test rows for age_group")

    def test_subgroup_estimate_outside_interval_stops_the_page(self):
        self.damaged_csv(SUBGROUP_FILE.name,
                         lambda f, rows: (f, [dict(r, roc_auc="0.7") if r["split"] == "test" and r["group"] == "Returning"
                                              else r for r in rows]),
                         "outside its own interval")

    def test_missing_importance_column_stops_the_page(self):
        self.damaged_csv(IMPORTANCE_FILE.name, lambda f, rows: ([c for c in f if c != "roc_auc_drop_mean"], rows),
                         "roc_auc_drop_mean")


# ------------------------------------------------------------------------------------ data boundary
class PredictionSourceTests(unittest.TestCase):
    def test_page_reads_exactly_its_four_module4_outputs(self):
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
        self.assertEqual(sorted(set(loaded)), sorted(set(nsp.SOURCE_KEYS) | set(data.SHELL_SOURCE_KEYS)))
        self.assertTrue(all(data.SOURCES[key].path.startswith("noshow/")
                            for key in set(loaded) - set(data.SHELL_SOURCE_KEYS)))

    def test_sources_listed_on_the_page_match_the_registry(self):
        self.assertEqual(nsp.SOURCES, tuple(f"reports/{data.SOURCES[k].path}" for k in nsp.SOURCE_KEYS))

    def test_used_outputs_hold_no_patient_level_rows(self):
        for path in (THRESHOLD_FILE, SUBGROUP_FILE, IMPORTANCE_FILE):
            with path.open(newline="", encoding="utf-8") as handle:
                header = next(csv.reader(handle))
            self.assertFalse([c for c in header if re.search(r"patient_id|appointment_id|booking_id", c)], path.name)
        self.assertNotIn("predictions", json.loads(METRICS_FILE.read_text(encoding="utf-8")))

    def test_loading_does_not_change_the_cached_json(self):
        before = json.dumps(data.load("ns_final_test_metrics"), sort_keys=True)
        nsp.load_all()
        self.assertEqual(json.dumps(data.load("ns_final_test_metrics"), sort_keys=True), before)


# ------------------------------------------------------------------------------------ logic
class PredictionLogicTests(unittest.TestCase):
    def metrics(self, lead_roc, lead_pr):
        return {"test": {"roc_auc": 0.594, "pr_auc": 0.135, "roc_ci": (0.575, 0.613), "pr_ci": (0.123, 0.150)},
                "lead": {"roc_auc": lead_roc, "pr_auc": lead_pr}}

    def test_comparison_sentence_follows_the_intervals_not_the_larger_number(self):
        self.assertIn("does not outperform", nsp.comparison_sentence(self.metrics(0.597, 0.134)))
        self.assertIn("does not outperform", nsp.comparison_sentence(self.metrics(0.580, 0.125)))   # model higher
        other = nsp.comparison_sentence(self.metrics(0.700, 0.134))
        self.assertIn("differ beyond", other)
        self.assertIn("not a formal test", other)
        self.assertNotIn("outperform", other)

    def test_formatting(self):
        self.assertEqual(nsp.auc(0.5940873728598481), "0.594")
        self.assertEqual(nsp.share(0.17935142289874256), "17.9%")
        self.assertEqual(nsp.interval((0.5752992088453858, 0.6130868437421847)), "0.575–0.613")

    def test_cannot_points_without_a_weak_group(self):
        import pandas as pd
        rows = pd.DataFrame({"group_by": ["patient_type"], "group": ["Returning"], "roc_auc": [0.6],
                             "roc_auc_ci_low": [0.58], "roc_auc_ci_high": [0.62]})
        self.assertEqual(nsp.cannot_points(rows), nsp.CANNOT)

    def test_palette_is_neutral(self):
        self.assertEqual(nsp.RANKER, charts.CATEGORICAL[0])
        self.assertNotIn(nsp.RANKER, (charts.STATUS["good"], charts.STATUS["critical"]))


if __name__ == "__main__":
    unittest.main()
