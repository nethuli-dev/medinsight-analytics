"""Module 4 tests: no-show model metrics, thresholds, leakage and chronology guards, candidate models,
selection rule, persistence, and reproduction of the committed model and results.

Run from the project root:
    python -m unittest discover -s tests -v
The full Module 4 training run is opt-in (MEDINSIGHT_SLOW_TESTS=1).

Read-only for project files. Module 4 reads the Module 3 split files, which are generated locally and not
tracked, so the tests that need them regenerate them from the committed raw data into a temporary folder.
The committed model in models/noshow/ is only loaded, never written; save/train tests use temporary folders.
"""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score

from helpers import PROJECT_ROOT, SYNTHETIC_DIR, TemporaryDirectoryMixin, sha256_file, slow_test
import module3_pipeline as m3  # noqa: E402  (src/ is added to the import path by helpers)
import noshow_model as m4  # noqa: E402

MODEL_DIR = PROJECT_ROOT / "models" / "noshow"
REPORT_DIR = PROJECT_ROOT / "reports" / "noshow"

# The 24 recommended booking-time features documented in docs/MODULE3_DATA_DICTIONARY.md and
# docs/MODULE4_NOSHOW_PREDICTION.md. Maintained here (not imported from the modules) on purpose.
DOCUMENTED_FEATURES = {
    "lead_time_days", "appointment_hour", "age", "doctor_years_experience", "days_since_registration",
    "prev_appointment_count", "prev_completed_count", "prev_no_show_count", "prev_cancellation_count",
    "prev_no_show_rate", "prev_cancellation_rate", "days_since_last_appointment",
    "appointment_weekday", "age_group", "gender", "insurance_type", "branch_id", "department_id",
    "visit_reason", "doctor_id",
    "is_first_time_patient", "is_same_day_booking", "is_saturday", "booked_at_home_branch",
}
# Facts known only after (or because of) the visit, identifiers, time keys and caution features: none may be
# a model input. Listed independently of m3.LEAKAGE_COLUMNS and m4.EXCLUDED_FEATURES.
FORBIDDEN_INPUTS = {
    "status", "is_completed", "is_no_show", "is_cancelled", "has_visit_details", "no_show",
    "arrival_time", "arrival_deviation_minutes", "consultation_start_time", "consultation_end_time",
    "waiting_time_minutes", "consultation_duration_minutes",
    "payment_id", "payment_method", "payment_status", "billed_amount_lkr", "amount_collected_lkr",
    "satisfaction_id", "satisfaction_score", "feedback_channel",
    "sms_reminder_sent", "patient_booking_count", "booking_frequency",
    "appointment_id", "patient_id", "appointment_date", "booked_date", "split",
    "appointment_month", "observable_history_days",
}
SPLITS = ("train", "validation", "test")


def tracked_hashes(*folders: Path) -> dict[str, str]:
    return {str(p.relative_to(PROJECT_ROOT)): sha256_file(p)
            for folder in folders for p in sorted(folder.rglob("*")) if p.is_file()}


def toy_frame(n: int = 400, seed: int = 0) -> pd.DataFrame:
    """A small booking table with the documented feature columns, for fitting and persistence tests."""
    rng = np.random.default_rng(seed)
    df = pd.DataFrame({
        "appointment_id": [f"APT{i:05d}" for i in range(n)],
        "appointment_date": pd.Timestamp("2025-01-01") + pd.to_timedelta(np.arange(n) // 10, unit="D"),
    })
    for col in m4.NUMERIC:
        df[col] = rng.normal(10, 3, n)
    df.loc[rng.random(n) < 0.1, "age"] = np.nan
    for col in m4.CATEGORICAL:
        df[col] = rng.choice(["a", "b", "c"], n)
    for col in m4.BINARY:
        df[col] = rng.integers(0, 2, n)
    df[m4.TARGET] = (rng.random(n) < 0.2 + 0.03 * (df["lead_time_days"] - 10)).astype(int)
    return df


# ------------------------------------------------------------------------------------------- metrics
class TestThresholdMetrics(unittest.TestCase):
    # Hand-worked: at threshold 0.5 the flags are [1,1,1,1,0,0,0,1] (0.5 counts as flagged).
    Y = [1, 0, 1, 0, 0, 1, 0, 0]
    P = [0.9, 0.8, 0.5, 0.5, 0.2, 0.1, 0.05, 0.5]

    def test_hand_computed_confusion_and_rates(self):
        m = m4.threshold_metrics(self.Y, self.P, 0.5)
        self.assertEqual((m["tp"], m["fp"], m["fn"], m["tn"]), (2, 3, 1, 2))
        self.assertAlmostEqual(m["precision"], 2 / 5)
        self.assertAlmostEqual(m["recall"], 2 / 3)
        self.assertAlmostEqual(m["f1"], 2 * (2 / 5) * (2 / 3) / (2 / 5 + 2 / 3))
        self.assertAlmostEqual(m["specificity"], 2 / 5)
        self.assertAlmostEqual(m["accuracy"], 4 / 8)
        self.assertEqual(m["flagged_pct"], 62.5)

    def test_nothing_flagged_gives_zero_precision_not_an_error(self):
        m = m4.threshold_metrics(self.Y, self.P, 0.95)
        self.assertEqual((m["tp"], m["fp"], m["flagged_pct"]), (0, 0, 0.0))
        self.assertEqual((m["precision"], m["recall"], m["f1"]), (0.0, 0.0, 0.0))
        self.assertEqual(m["specificity"], 1.0)


class TestRankingMetrics(unittest.TestCase):
    def test_hand_computed_values(self):
        y, p = [0, 0, 1, 1], [0.1, 0.4, 0.35, 0.8]
        m = m4.ranking_metrics(y, p)
        self.assertAlmostEqual(m["roc_auc"], 3 / 4)            # 3 of the 4 positive/negative pairs are ordered
        self.assertAlmostEqual(m["pr_auc"], 0.5 * 1 + 0.5 * 2 / 3)  # positives found at ranks 1 and 3
        self.assertAlmostEqual(m["brier"], (0.1**2 + 0.4**2 + 0.65**2 + 0.2**2) / 4)
        expected_log_loss = -np.mean([math.log(0.9), math.log(0.6), math.log(0.35), math.log(0.8)])
        self.assertAlmostEqual(m["log_loss"], expected_log_loss)
        self.assertEqual((m["n"], m["positives"], m["prevalence_pct"]), (4, 2, 50.0))
        self.assertEqual(m["mean_predicted_pct"], 41.25)

    def test_single_class_gives_missing_auc_instead_of_an_error(self):
        m = m4.ranking_metrics([0, 0, 0], [0.1, 0.2, 0.3])
        self.assertTrue(np.isnan(m["roc_auc"]) and np.isnan(m["pr_auc"]))


class TestBestF1Threshold(unittest.TestCase):
    def brute_force(self, y, p):
        """Independent reference: try every predicted value as a threshold with plain counting."""
        best = (-1.0, None)
        for t in sorted(set(p)):
            tp = sum(1 for yi, pi in zip(y, p) if pi >= t and yi == 1)
            fp = sum(1 for yi, pi in zip(y, p) if pi >= t and yi == 0)
            fn = sum(1 for yi, pi in zip(y, p) if pi < t and yi == 1)
            f1 = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
            if f1 > best[0]:
                best = (f1, t)
        return best[1]

    def test_hand_computed_example(self):
        # F1 at 0.9, 0.6, 0.3, 0.2, 0.1 = 0.50, 0.80, 0.67, 0.857, 0.75 -> 0.2 is best.
        self.assertEqual(m4.best_f1_threshold([0, 1, 0, 1, 1], [0.1, 0.2, 0.3, 0.6, 0.9]), 0.2)

    def test_matches_brute_force_on_random_data(self):
        rng = np.random.default_rng(7)
        for trial in range(5):
            with self.subTest(trial=trial):
                p = rng.random(300).round(6)
                y = (rng.random(300) < 0.3 * p + 0.05).astype(int)
                self.assertEqual(m4.best_f1_threshold(y, p), self.brute_force(list(y), list(p)))


class TestThresholdTable(unittest.TestCase):
    def test_capacity_rules_flag_the_stated_share(self):
        p = np.linspace(0.001, 0.999, 200)  # distinct scores: "top k%" must flag exactly k% of rows
        y = (np.arange(200) % 5 == 0).astype(int)
        table = m4.threshold_table(y, p).set_index("rule")
        for k in (5, 10, 20, 30, 40):
            with self.subTest(k=k):
                self.assertEqual(table.loc[f"top {k}% risk", "flagged_pct"], k)
        self.assertEqual(len(table), 19 + 5)  # p >= 0.05 ... 0.95, then five capacity rules


# --------------------------------------------------------------------------- features and leakage guards
class TestFeaturesAndLeakageGuards(unittest.TestCase):
    def test_model_features_are_the_documented_booking_time_features(self):
        self.assertEqual(len(m4.FEATURES), 24)
        self.assertEqual(set(m4.FEATURES), DOCUMENTED_FEATURES)
        self.assertEqual(set(m4.FEATURES) & FORBIDDEN_INPUTS, set())

    def test_every_guard_passes_for_the_real_features(self):
        self.assertEqual([c["check"] for c in m4.leakage_feature_checks() if not c["passed"]], [])

    def test_each_guard_catches_its_own_problem(self):
        cases = {
            "waiting_time_minutes": "no Module 3 leakage column used as a feature",
            "appointment_month": "caution features (appointment_month, observable_history_days) not used",
            "patient_id": "identifiers and dates not used as features",
            "sms_reply_count": "no feature name suggests post-appointment information",  # not in any module list
        }
        for extra, guard in cases.items():
            with self.subTest(extra=extra):
                failed = {c["check"] for c in m4.leakage_feature_checks(m4.FEATURES + [extra]) if not c["passed"]}
                self.assertIn(guard, failed)
                self.assertIn("features are exactly the Module 3 recommended set", failed)

    def test_dropping_a_feature_is_detected(self):
        failed = {c["check"] for c in m4.leakage_feature_checks(m4.FEATURES[1:]) if not c["passed"]}
        self.assertEqual(failed, {"features are exactly the Module 3 recommended set"})


class TestChronologyChecks(unittest.TestCase):
    def frame(self, ids, dates):
        return pd.DataFrame({"appointment_id": ids, "appointment_date": pd.to_datetime(dates)})

    def test_ordered_disjoint_splits_pass(self):
        train = self.frame(["A", "B"], ["2025-01-01", "2025-01-02"])
        val = self.frame(["C"], ["2025-01-03"])
        test = self.frame(["D"], ["2025-01-04"])
        self.assertTrue(all(c["passed"] for c in m4.chronology_checks(train, val, test)))
        self.assertEqual(len(m4.chronology_checks(train, val)), 2)

    def test_overlapping_dates_and_shared_ids_fail(self):
        train = self.frame(["A", "B"], ["2025-01-01", "2025-01-03"])
        val = self.frame(["B"], ["2025-01-03"])
        test = self.frame(["A"], ["2025-01-02"])
        failed = {c["check"] for c in m4.chronology_checks(train, val, test) if not c["passed"]}
        self.assertEqual(failed, {"train ends before validation starts", "no appointment shared by train and validation",
                                  "validation ends before test starts", "no appointment shared with test"})


# ------------------------------------------------------------------------------- data and preprocessing
class TestLoadSplit(TemporaryDirectoryMixin, unittest.TestCase):
    def write(self, folder, name, df):
        df.to_csv(folder / f"noshow_{name}.csv", index=False)

    def valid(self, split="train"):
        cols = m3.NOSHOW_KEY_COLUMNS + m3.NOSHOW_RECOMMENDED_FEATURES + m3.NOSHOW_CAUTION_FEATURES
        df = pd.DataFrame({c: [1] for c in cols})
        df["appointment_date"] = df["booked_date"] = "2025-01-01"
        df[m4.TARGET], df["split"] = 0, split
        return df

    def test_valid_file_loads_with_parsed_dates(self):
        folder = self.make_temp_dir()
        self.write(folder, "train", self.valid())
        df = m4.load_split("train", folder)
        self.assertTrue(pd.api.types.is_datetime64_any_dtype(df["appointment_date"]))

    def test_unexpected_schema_is_rejected(self):
        folder = self.make_temp_dir()
        self.write(folder, "train", self.valid().assign(waiting_time_minutes=5))
        with self.assertRaisesRegex(ValueError, "unexpected schema"):
            m4.load_split("train", folder)

    def test_split_label_must_match_the_file(self):
        folder = self.make_temp_dir()
        self.write(folder, "validation", self.valid(split="train"))
        with self.assertRaisesRegex(ValueError, "split column"):
            m4.load_split("validation", folder)


class TestUndersample(unittest.TestCase):
    def setUp(self):
        self.train = toy_frame()

    def test_keeps_every_no_show_and_an_equal_sample_of_completed(self):
        out = m4.undersample(self.train)
        positives = self.train[self.train[m4.TARGET] == 1]
        self.assertEqual(set(out.loc[out[m4.TARGET] == 1, "appointment_id"]), set(positives["appointment_id"]))
        self.assertEqual((out[m4.TARGET] == 0).sum(), len(positives))
        self.assertTrue(out["appointment_id"].is_unique)
        self.assertTrue(set(out["appointment_id"]) <= set(self.train["appointment_id"]))

    def test_is_deterministic_sorted_and_leaves_input_unchanged(self):
        before = self.train.copy()
        a, b = m4.undersample(self.train), m4.undersample(self.train)
        pd.testing.assert_frame_equal(a, b)
        self.assertFalse(set(a["appointment_id"]) == set(m4.undersample(self.train, seed=1)["appointment_id"]))
        keys = a[["appointment_date", "appointment_id"]]
        pd.testing.assert_frame_equal(keys, keys.sort_values(["appointment_date", "appointment_id"]))
        pd.testing.assert_frame_equal(self.train, before)


class TestCandidatesAndFitting(unittest.TestCase):
    def test_candidate_set(self):
        specs = m4.candidate_specs()
        names = [s["name"] for s in specs]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(sum(s["family"].startswith("Baseline") for s in specs), 2)
        self.assertEqual(next(s for s in specs if s["name"] == "baseline_lead_time_only")["features"],
                         ["lead_time_days"])
        for s in specs:
            with self.subTest(model=s["name"]):
                self.assertIn(s["imbalance"], {"none", "class_weight", "undersample"})
                if not s["family"].startswith("Baseline"):
                    self.assertEqual(set(s["features"]), DOCUMENTED_FEATURES)

    @unittest.skipIf(m4.XGBOOST_AVAILABLE, "XGBoost is installed; the supported setup does not include it")
    def test_supported_setup_compares_18_models(self):
        families = pd.Series([s["family"] for s in m4.candidate_specs()]).value_counts().to_dict()
        self.assertEqual(families, {"Baseline (no-skill)": 1, "Baseline (lead time only)": 1,
                                    "Logistic Regression": 5, "Decision Tree": 5, "Random Forest": 3,
                                    "Gradient Boosting (HistGB)": 3})

    def test_fitting_uses_a_copy_of_the_estimator_and_the_right_rows(self):
        train = toy_frame()
        spec = next(s for s in m4.candidate_specs() if s["name"] == "logreg_C1.0_undersample")
        pipe, fit_rows = m4.fit_candidate(spec, train)
        self.assertFalse(hasattr(spec["estimator"], "coef_"))  # the shared spec is never fitted
        pd.testing.assert_frame_equal(fit_rows, m4.undersample(train))
        self.assertEqual(list(pipe.feature_names_in_), m4.FEATURES)

    def test_preprocessing_statistics_come_from_the_fit_rows(self):
        train, validation = toy_frame(seed=1), toy_frame(seed=2)
        validation[m4.NUMERIC] = validation[m4.NUMERIC] + 5  # a clearly different distribution
        spec = next(s for s in m4.candidate_specs() if s["name"] == "logreg_C1.0_none")
        pipe, fit_rows = m4.fit_candidate(spec, train)
        self.assertTrue(all(c["passed"] for c in m4.preprocessing_fit_checks(pipe, fit_rows, validation)))
        leaked, _ = m4.fit_candidate(spec, validation)  # wrongly fitted on validation rows
        failed = {c["check"] for c in m4.preprocessing_fit_checks(leaked, train, validation) if not c["passed"]}
        self.assertIn("imputer medians equal TRAINING medians", failed)
        self.assertIn("fitted statistics differ from validation statistics (sanity: not refitted on validation)",
                      failed)


class TestModelSelection(unittest.TestCase):
    def test_one_standard_error_rule_then_lowest_brier_and_never_a_baseline(self):
        comparison = pd.DataFrame({
            "model": ["baseline_x", "A", "B", "C"],
            "family": ["Baseline (lead time only)", "Logistic Regression", "Random Forest", "Decision Tree"],
            "val_pr_auc": [0.50, 0.200, 0.195, 0.180],
            "val_roc_auc": [0.70, 0.62, 0.61, 0.60],
            "val_brier": [0.01, 0.080, 0.070, 0.050],
        })
        fitted = {name: {"p_val": None} for name in comparison["model"]}
        with mock.patch.object(m4, "pr_auc_standard_error", return_value=0.01):
            chosen, info = m4.select_model(comparison, fitted, pd.DataFrame({m4.TARGET: [0, 1]}))
        # A is best (0.200); B is within 0.01 of it; C is not; B has the lower Brier score.
        self.assertEqual(info["best_val_pr_auc_model"], "A")
        self.assertEqual(info["tied_within_1se"], ["A", "B"])
        self.assertEqual(chosen, "B")

    def test_bootstrap_standard_error_is_reproducible(self):
        rng = np.random.default_rng(3)
        p = rng.random(500)
        y = (rng.random(500) < p * 0.3).astype(int)
        self.assertEqual(m4.pr_auc_standard_error(y, p, n_boot=50), m4.pr_auc_standard_error(y, p, n_boot=50))
        self.assertGreater(m4.pr_auc_standard_error(y, p, n_boot=50), 0)


class TestPersistence(TemporaryDirectoryMixin, unittest.TestCase):
    def setUp(self):
        self.data = toy_frame()
        spec = next(s for s in m4.candidate_specs() if s["name"] == "logreg_C1.0_none")
        self.pipe, _ = m4.fit_candidate(spec, self.data)
        self.folder = self.make_temp_dir()
        self.meta = {"features": m4.FEATURES, "threshold": 0.25}
        self.hashes = m4.save_model(self.pipe, self.meta, self.folder)

    def test_round_trip_reproduces_predictions_and_reports_file_hashes(self):
        loaded, meta = m4.load_model(self.folder)
        self.assertEqual(meta, json.loads(json.dumps(self.meta)))
        np.testing.assert_array_equal(m4.predict_proba(loaded, self.data), m4.predict_proba(self.pipe, self.data))
        self.assertEqual(self.hashes, {name: sha256_file(self.folder / name)
                                       for name in ["noshow_model.joblib", "preprocessor.joblib"]})

    def test_predict_noshow_flags_at_the_saved_threshold(self):
        scored = m4.predict_noshow(self.data, self.folder)
        p = m4.predict_proba(self.pipe, self.data)
        self.assertEqual(scored["appointment_id"].tolist(), self.data["appointment_id"].tolist())
        np.testing.assert_array_equal(scored["no_show_probability"], p)
        np.testing.assert_array_equal(scored["flag_high_risk"], (p >= 0.25).astype(int))

    def test_missing_feature_is_rejected_by_name(self):
        with self.assertRaisesRegex(ValueError, "lead_time_days"):
            m4.predict_noshow(self.data.drop(columns=["lead_time_days"]), self.folder)

    def test_unseen_categories_still_score(self):
        new = self.data.head(3).assign(doctor_id="DOC999", branch_id="BR99")
        p = m4.predict_noshow(new, self.folder)["no_show_probability"]
        self.assertTrue(((p > 0) & (p < 1)).all())


# ------------------------------------------------------------------ the committed model and its results
class TestCommittedArtifacts(unittest.TestCase):
    """Consistency of the committed model, metadata and reports (no data needed)."""

    # Environment scope: loading the committed joblib model is expected to work under the project's locked
    # environment (Python 3.14 with requirements-lock.txt). Other library versions may legitimately fail to load it.

    @classmethod
    def setUpClass(cls):
        cls.meta = json.loads((MODEL_DIR / "model_metadata.json").read_text())
        cls.final = json.loads((REPORT_DIR / "final_test_metrics.json").read_text())
        cls.checks = json.loads((REPORT_DIR / "validation_checks.json").read_text())

    def test_all_25_recorded_validation_checks_passed(self):
        self.assertEqual(len(self.checks), 25)
        self.assertEqual([c["check"] for c in self.checks if not c["passed"]], [])

    def test_model_files_match_the_recorded_hashes(self):
        for name, digest in self.final["model_file_sha256"].items():
            with self.subTest(file=name):
                self.assertEqual(sha256_file(MODEL_DIR / name), digest)

    def test_metadata_and_reports_agree(self):
        selection = self.final["selection"]
        self.assertEqual(self.meta["model_name"], selection["model"])
        self.assertEqual(self.meta["threshold"], selection["threshold"])
        self.assertEqual(self.meta["selection_frozen_sha256"], self.final["selection_frozen_sha256"])
        self.assertEqual(set(self.meta["features"]), DOCUMENTED_FEATURES)
        self.assertEqual(self.meta["tested_on"]["rows"], self.final["test_metrics"]["n"])
        tm = self.final["test_metrics"]
        self.assertEqual(tm["tp"] + tm["fp"] + tm["fn"] + tm["tn"], tm["n"])
        self.assertEqual(tm["tp"] + tm["fn"], tm["positives"])

    def test_saved_pipeline_takes_only_the_documented_features(self):
        pipe, _ = m4.load_model(MODEL_DIR)
        self.assertEqual(list(pipe.feature_names_in_), self.meta["features"])
        self.assertEqual(set(pipe.feature_names_in_) & FORBIDDEN_INPUTS, set())


class TestCommittedModelReproduction(unittest.TestCase):
    """Regenerate the Module 3 split files from the committed raw data (temporary folder) and check that the
    committed model and its reported results follow from them."""

    # Environment scope: the exact file hashes, joblib loading, tight numerical tolerances and byte-identical
    # reports in this class are expected under the project's locked environment (Python 3.14 with
    # requirements-lock.txt). Other platforms or library versions may produce legitimate differences.

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="medinsight-m4-")
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name)
        cls.project_before = tracked_hashes(MODEL_DIR, REPORT_DIR)
        cls.data_dir = root / "module3"
        m3.run_pipeline(raw_dir=SYNTHETIC_DIR, output_dir=cls.data_dir, docs_dir=root / "docs")
        cls.splits = {name: m4.load_split(name, cls.data_dir) for name in SPLITS}
        cls.meta = json.loads((MODEL_DIR / "model_metadata.json").read_text())
        cls.final = json.loads((REPORT_DIR / "final_test_metrics.json").read_text())
        cls.pipe, _ = m4.load_model(MODEL_DIR)
        cls.p_test = m4.predict_proba(cls.pipe, cls.splits["test"])

    def test_regenerated_inputs_are_the_files_the_model_was_trained_on(self):
        recorded = self.meta["input_file_sha256"]
        self.assertEqual(set(recorded), {"noshow_modeling_dataset.csv", "noshow_train.csv",
                                         "noshow_validation.csv", "noshow_test.csv"})
        for name, digest in recorded.items():
            with self.subTest(file=name):
                self.assertEqual(sha256_file(self.data_dir / name), digest)

    def test_split_descriptions_match_the_metadata(self):
        for name, key in zip(SPLITS, ["trained_on", "validated_on", "tested_on"]):
            with self.subTest(split=name):
                self.assertEqual(m4.describe_split(self.splits[name]), self.meta[key])

    def test_committed_model_reproduces_the_reported_test_metrics(self):
        y = self.splits["test"][m4.TARGET].to_numpy()
        tm = self.final["test_metrics"]
        self.assertAlmostEqual(roc_auc_score(y, self.p_test), tm["roc_auc"], places=10)
        self.assertAlmostEqual(average_precision_score(y, self.p_test), tm["pr_auc"], places=10)
        self.assertEqual(round(tm["roc_auc"], 6), 0.594087)
        self.assertEqual(round(tm["pr_auc"], 6), 0.134776)
        flagged = self.p_test >= self.meta["threshold"]
        counts = {"tp": int((flagged & (y == 1)).sum()), "fp": int((flagged & (y == 0)).sum()),
                  "fn": int((~flagged & (y == 1)).sum()), "tn": int((~flagged & (y == 0)).sum())}
        self.assertEqual(counts, {k: tm[k] for k in counts})

    def test_predict_noshow_uses_the_committed_threshold(self):
        scored = m4.predict_noshow(self.splits["test"], MODEL_DIR)
        np.testing.assert_array_equal(scored["flag_high_risk"], (self.p_test >= self.meta["threshold"]).astype(int))

    def test_refitting_the_selected_configuration_gives_the_committed_model(self):
        spec = next(s for s in m4.candidate_specs() if s["name"] == self.meta["model_name"])
        refit, _ = m4.fit_candidate(spec, self.splits["train"])
        np.testing.assert_allclose(m4.predict_proba(refit, self.splits["test"]), self.p_test, rtol=0, atol=1e-9)

    def test_lead_time_baseline_is_as_reported(self):
        # The README states the lead-time-only baseline (0.597) slightly beats the model on test ROC-AUC (0.594).
        x, y = self.splits["train"][["lead_time_days"]], self.splits["train"][m4.TARGET]
        baseline = LogisticRegression(max_iter=1000).fit(x, y)
        test = self.splits["test"]
        auc = roc_auc_score(test[m4.TARGET], baseline.predict_proba(test[["lead_time_days"]])[:, 1])
        self.assertAlmostEqual(auc, self.final["test_baselines"]["baseline_lead_time_only"]["roc_auc"], places=6)
        self.assertGreater(auc, self.final["test_metrics"]["roc_auc"])

    def test_project_model_and_reports_are_unchanged(self):
        self.assertEqual(tracked_hashes(MODEL_DIR, REPORT_DIR), self.project_before)


@slow_test("re-runs the full Module 4 training (18 models) in a temporary folder, approximately 2-3 minutes")
class TestFullTrainingRun(unittest.TestCase):
    # Environment scope: the exact file hashes, joblib loading, tight numerical tolerances and byte-identical
    # reports in this class are expected under the project's locked environment (Python 3.14 with
    # requirements-lock.txt). Other platforms or library versions may produce legitimate differences.
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="medinsight-m4-run-")
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name)
        cls.project_before = tracked_hashes(MODEL_DIR, REPORT_DIR)
        m3.run_pipeline(raw_dir=SYNTHETIC_DIR, output_dir=root / "module3", docs_dir=root / "docs")
        cls.model_dir, cls.report_dir = root / "model", root / "reports"
        cls.out = m4.run(data_dir=root / "module3", model_dir=cls.model_dir, report_dir=cls.report_dir,
                         verbose=False)

    def test_all_checks_pass(self):
        self.assertEqual([c["check"] for c in self.out["checks"] if not c["passed"]], [])

    def test_selection_and_test_metrics_match_the_committed_results(self):
        committed = json.loads((REPORT_DIR / "final_test_metrics.json").read_text())
        fresh = json.loads((self.report_dir / "final_test_metrics.json").read_text())
        for key in ["selection", "selection_frozen_sha256", "test_metrics", "validation_metrics", "test_baselines"]:
            with self.subTest(key=key):
                self.assertEqual(fresh[key], committed[key])

    def test_report_tables_match_the_committed_reports(self):
        for name in ["model_comparison.csv", "threshold_comparison_test.csv", "subgroup_evaluation.csv",
                     "validation_checks.json"]:
            with self.subTest(report=name):
                self.assertEqual(sha256_file(self.report_dir / name), sha256_file(REPORT_DIR / name))

    def test_project_model_and_reports_are_unchanged(self):
        self.assertEqual(tracked_hashes(MODEL_DIR, REPORT_DIR), self.project_before)


if __name__ == "__main__":
    unittest.main()
