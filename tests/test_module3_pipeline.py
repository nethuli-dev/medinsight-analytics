"""Module 3 tests: data cleaning, quality checks, feature engineering, patient history, leakage
prevention, chronological splits, preprocessing and the end-to-end pipeline.

Run from the project root:
    python -m unittest discover -s tests -v

Read-only for project files. Unit tests use small hand-made tables or a 150-patient subset of the
committed synthetic data held in memory. The end-to-end test writes only to temporary folders.
"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from helpers import (PROJECT_ROOT, SYNTHETIC_DIR, TemporaryDirectoryMixin, copy_synthetic_data,
                     parse_sha256sums, sha256_file)
import module3_pipeline as m3  # noqa: E402  (src/ is added to the import path by helpers)

DOCS = ("MODULE3_DATA_DICTIONARY.md", "MODULE3_VALIDATION_REPORT.md")
# The 31 columns of noshow_modeling_dataset.csv as documented in docs/MODULE3_DATA_DICTIONARY.md.
# Maintained here on purpose (not imported from the module), so a silent change to the feature
# constants in src/module3_pipeline.py makes the tests fail. The exported files add a 32nd column, "split".
DOCUMENTED_NOSHOW_COLUMNS = [
    # identifiers / time keys
    "appointment_id", "patient_id", "appointment_date", "booked_date",
    # recommended features
    "lead_time_days", "appointment_hour", "age", "doctor_years_experience", "days_since_registration",
    "prev_appointment_count", "prev_completed_count", "prev_no_show_count", "prev_cancellation_count",
    "prev_no_show_rate", "prev_cancellation_rate", "days_since_last_appointment",
    "appointment_weekday", "age_group", "gender", "insurance_type", "branch_id", "department_id",
    "visit_reason", "doctor_id",
    "is_first_time_patient", "is_same_day_booking", "is_saturday", "booked_at_home_branch",
    # use with caution
    "appointment_month", "observable_history_days",
    # target
    "no_show",
]

# Facts that are only known after (or because of) the visit, listed independently of the module's
# LEAKAGE_COLUMNS: the appointment outcome, visit timings, payment and satisfaction records, the
# untimestamped SMS flag and whole-year EDA aggregates. None may appear in the no-show data.
POST_APPOINTMENT_FIELDS = {
    "status", "is_completed", "is_no_show", "is_cancelled", "has_visit_details",
    "arrival_time", "arrival_deviation_minutes", "consultation_start_time", "consultation_end_time",
    "waiting_time_minutes", "consultation_duration_minutes",
    "payment_id", "payment_method", "payment_status", "billed_amount_lkr", "amount_collected_lkr",
    "satisfaction_id", "satisfaction_score", "feedback_channel",
    "sms_reminder_sent", "patient_booking_count", "booking_frequency",
}

# Operational fields recorded only for completed visits, as documented in docs/MODULE3_DATA_DICTIONARY.md
# ("POST-APPOINTMENT ... completed visits only"). Maintained here rather than imported from the module,
# so a narrower production constant cannot silently shrink what the missing-value tests check.
COMPLETED_VISIT_ONLY_FIELDS = [
    "arrival_time", "arrival_deviation_minutes", "consultation_start_time", "consultation_end_time",
    "waiting_time_minutes", "consultation_duration_minutes",
]

OUTPUT_FILES = ["cleaned_appointments.csv", "data_dictionary.csv", "data_quality_summary.csv",
                "demand_forecasting_dataset.csv", "noshow_modeling_dataset.csv", "noshow_test.csv",
                "noshow_train.csv", "noshow_validation.csv", "validation_results.json"]


def raw_subset(n_patients: int = 150) -> dict[str, pd.DataFrame]:
    """All lookup tables plus every appointment of the first `n_patients` patients (in memory)."""
    tables = m3.load_raw_tables(SYNTHETIC_DIR)
    patients = tables["appointments"]["patient_id"].drop_duplicates().iloc[:n_patients]
    tables["appointments"] = tables["appointments"][tables["appointments"]["patient_id"].isin(patients)]
    tables["appointments"] = tables["appointments"].reset_index(drop=True)
    return tables


def copy_tables(tables: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    return {name: df.copy() for name, df in tables.items()}


def history_frame(rows) -> pd.DataFrame:
    """Hand-made appointments with only the columns patient history needs."""
    df = pd.DataFrame(rows, columns=["appointment_id", "patient_id", "appointment_date", "booked_date", "status"])
    df["appointment_date"] = pd.to_datetime(df["appointment_date"])
    df["booked_date"] = pd.to_datetime(df["booked_date"])
    return df


# --------------------------------------------------------------------------------- loading and cleaning
class TestLoading(TemporaryDirectoryMixin, unittest.TestCase):
    def test_missing_raw_file_raises_clear_error(self):
        folder = copy_synthetic_data(self.make_temp_dir())
        (folder / "payments.csv").unlink()
        with self.assertRaisesRegex(FileNotFoundError, "payments"):
            m3.load_raw_tables(folder)


class TestStandardizeCategories(unittest.TestCase):
    def test_strips_whitespace_without_changing_case_or_input(self):
        df = pd.DataFrame({"gender": [" Male", "Female ", "Male"], "age": [30, 40, 50]})
        original = df.copy()
        cleaned, log = m3.standardize_categories(df)
        self.assertEqual(cleaned["gender"].tolist(), ["Male", "Female", "Male"])
        self.assertEqual(cleaned["age"].tolist(), [30, 40, 50])
        self.assertEqual(log.set_index("column").loc["gender", "values_changed"], 2)
        pd.testing.assert_frame_equal(df, original)  # the input is not modified

    def test_case_variants_are_kept(self):
        cleaned, _ = m3.standardize_categories(pd.DataFrame({"gender": ["male", "Male"]}))
        self.assertEqual(cleaned["gender"].tolist(), ["male", "Male"])


class TestCleanAppointments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = raw_subset()
        cls.cleaned, cls.log = m3.clean_appointments(copy_tables(cls.tables))

    def test_row_count_is_preserved(self):
        self.assertEqual(len(self.cleaned), len(self.tables["appointments"]))
        self.assertTrue(self.cleaned["appointment_id"].is_unique)

    def test_rows_are_sorted_chronologically(self):
        keys = self.cleaned[["appointment_date", "scheduled_minute_of_day", "appointment_id"]]
        pd.testing.assert_frame_equal(keys, keys.sort_values(list(keys.columns)).reset_index(drop=True))

    def test_outcome_indicators_match_status(self):
        flags = self.cleaned[["is_completed", "is_no_show", "is_cancelled"]]
        self.assertTrue(flags.sum(axis=1).eq(1).all())
        self.assertTrue(self.cleaned["is_no_show"].eq(self.cleaned["status"].eq("No Show")).all())
        self.assertTrue(self.cleaned["has_visit_details"].eq(self.cleaned["is_completed"]).all())

    def test_structural_missing_values_are_not_imputed(self):
        not_completed = self.cleaned["is_completed"].eq(0)
        self.assertTrue(not_completed.any())
        self.assertTrue(self.cleaned.loc[not_completed, COMPLETED_VISIT_ONLY_FIELDS].isna().all().all())
        self.assertTrue(self.cleaned.loc[~not_completed, COMPLETED_VISIT_ONLY_FIELDS].notna().all().all())

    def test_types_and_replaced_columns(self):
        self.assertTrue(pd.api.types.is_datetime64_any_dtype(self.cleaned["appointment_date"]))
        self.assertTrue(pd.api.types.is_datetime64_any_dtype(self.cleaned["booked_date"]))
        self.assertEqual(self.cleaned["sms_reminder_sent"].dtype, bool)
        for column in ["weekday_name", "month", "day_type"]:
            self.assertNotIn(column, self.cleaned.columns)

    def test_whitespace_in_categories_is_removed(self):
        tables = copy_tables(self.tables)
        tables["appointments"].loc[0, "status"] = " Completed "
        tables["patients"].loc[0, "gender"] = "Female "
        cleaned, _ = m3.clean_appointments(tables)
        self.assertEqual(set(cleaned["status"]), set(m3.STATUSES))
        self.assertNotIn("Female ", set(cleaned["gender"].dropna()))

    def test_duplicate_patient_id_is_rejected(self):
        tables = copy_tables(self.tables)
        tables["patients"] = pd.concat([tables["patients"], tables["patients"].iloc[[0]]], ignore_index=True)
        with self.assertRaises(pd.errors.MergeError):
            m3.clean_appointments(tables)

    def test_badly_formatted_date_is_rejected(self):
        tables = copy_tables(self.tables)
        tables["appointments"]["appointment_date"] = tables["appointments"]["appointment_date"].astype(object)
        tables["appointments"].loc[0, "appointment_date"] = "2025/01/05"
        with self.assertRaises(ValueError):
            m3.clean_appointments(tables)

    def test_unknown_doctor_keeps_the_row_with_missing_attributes(self):
        # The left join never drops an appointment; the validator's FK check reports the orphan upstream.
        tables = copy_tables(self.tables)
        tables["appointments"].loc[0, "doctor_id"] = "DOC999"
        cleaned, _ = m3.clean_appointments(tables)
        self.assertEqual(len(cleaned), len(tables["appointments"]))
        row = cleaned[cleaned["appointment_id"] == tables["appointments"].loc[0, "appointment_id"]]
        self.assertTrue(row["doctor_years_experience"].isna().all())

    def test_empty_appointments_table_fails_loudly(self):
        tables = copy_tables(self.tables)
        tables["appointments"] = tables["appointments"].iloc[0:0]
        with self.assertRaises(Exception):
            m3.clean_appointments(tables)


# ------------------------------------------------------------------------------------- quality checks
class TestQualityChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tables = raw_subset()

    def violations(self, tables) -> pd.Series:
        return m3.invalid_value_checks(tables).set_index("rule")["violations"]

    def test_committed_subset_has_no_violations(self):
        self.assertEqual(self.violations(copy_tables(self.tables)).sum(), 0)

    def test_each_injected_problem_is_counted_once(self):
        cases = {
            "booked_date after appointment_date": ("appointments", "booked_date", "2025-12-31"),
            "scheduled_time not HH:MM": ("appointments", "scheduled_time", "25:00"),
            "status not in {Completed, No Show, Cancelled}": ("appointments", "status", "Rescheduled"),
            "age outside 0-110": ("patients", "age", 130),
        }
        for rule, (table, column, value) in cases.items():
            with self.subTest(rule=rule):
                tables = copy_tables(self.tables)
                if tables[table][column].dtype != object and isinstance(value, str):
                    tables[table][column] = tables[table][column].astype(object)
                tables[table].loc[0, column] = value
                self.assertEqual(self.violations(tables)[rule], 1)

    def test_missing_operational_values_are_explained_by_status(self):
        table = m3.missing_by_status(self.tables["appointments"])
        self.assertTrue(table.loc["Completed", COMPLETED_VISIT_ONLY_FIELDS].eq(0).all())
        for status in ["No Show", "Cancelled"]:
            self.assertTrue(table.loc[status, COMPLETED_VISIT_ONLY_FIELDS].eq(table.loc[status, "appointments"]).all())

    def test_duplicates_are_counted(self):
        tables = copy_tables(self.tables)
        tables["appointments"] = pd.concat([tables["appointments"], tables["appointments"].iloc[[0]]],
                                           ignore_index=True)
        summary = m3.duplicate_summary(tables)
        appts = summary[summary["table"] == "appointments"].set_index("check")["count"]
        self.assertEqual(appts["exact duplicate rows"], 1)
        self.assertEqual(appts["duplicate primary key ['appointment_id']"], 1)

    def test_whitespace_and_case_variants_are_reported(self):
        frame = pd.DataFrame({"gender": ["Male", "male", "Male "]})
        row = m3.categorical_consistency({"patients": frame}).iloc[0]
        self.assertEqual(row["values_with_extra_whitespace"], 1)
        self.assertEqual(row["case_or_whitespace_variants"], 2)


# -------------------------------------------------------------------------------- feature engineering
class TestCalendarAndBookingFeatures(unittest.TestCase):
    def test_hand_computed_values(self):
        df = pd.DataFrame({
            "appointment_date": pd.to_datetime(["2025-01-04", "2025-01-06"]),  # Saturday, Monday
            "booked_date": pd.to_datetime(["2025-01-04", "2024-12-27"]),
            "scheduled_time": ["08:30", "14:00"],
            "branch_id": ["BR01", "BR02"], "home_branch_id": ["BR01", "BR01"],
            "patient_created_date": pd.to_datetime(["2024-12-01", "2024-12-27"]),
        })
        out = m3.add_booking_features(m3.add_calendar_features(df))
        self.assertEqual(out["scheduled_minute_of_day"].tolist(), [510, 840])
        self.assertEqual(out["appointment_hour"].tolist(), [8, 14])
        self.assertEqual(out["appointment_weekday"].tolist(), ["Saturday", "Monday"])
        self.assertEqual(out["is_saturday"].tolist(), [1, 0])
        self.assertEqual(out["lead_time_days"].tolist(), [0, 10])
        self.assertEqual(out["is_same_day_booking"].tolist(), [1, 0])
        self.assertEqual(out["booked_at_home_branch"].tolist(), [1, 0])
        self.assertEqual(out["days_since_registration"].tolist(), [34, 0])


class TestPatientHistory(unittest.TestCase):
    """History = the patient's appointments dated strictly before the current booking date."""

    ROWS = [
        ("A1", "P1", "2025-01-06", "2025-01-01", "Completed"),
        ("A2", "P1", "2025-01-10", "2025-01-06", "No Show"),    # A1 is on the booking date: not yet known
        ("A3", "P1", "2025-01-20", "2025-01-11", "Cancelled"),  # A1 and A2 are known
        ("A4", "P1", "2025-01-25", "2025-01-02", "Completed"),  # booked before any visit happened
        ("B1", "P2", "2025-01-08", "2025-01-08", "Completed"),  # same-day booking, first visit
    ]

    def setUp(self):
        self.df = history_frame(self.ROWS)
        self.out = m3.add_patient_history_features(self.df).set_index("appointment_id")

    def test_hand_computed_history(self):
        expected = {"A1": (0, 0, 0, 0), "A2": (0, 0, 0, 0), "A3": (2, 1, 1, 0), "A4": (0, 0, 0, 0), "B1": (0, 0, 0, 0)}
        cols = ["prev_appointment_count", "prev_completed_count", "prev_no_show_count", "prev_cancellation_count"]
        for appointment, counts in expected.items():
            with self.subTest(appointment=appointment):
                self.assertEqual(tuple(self.out.loc[appointment, cols]), counts)
        self.assertEqual(self.out.loc["A3", "prev_no_show_rate"], 0.5)
        self.assertEqual(self.out.loc["A3", "days_since_last_appointment"], 1.0)  # Jan 11 - Jan 10

    def test_first_time_patients_have_no_rates(self):
        first = self.out[self.out["prev_appointment_count"] == 0]
        self.assertTrue(first["is_first_time_patient"].eq(1).all())
        self.assertTrue(first[["prev_no_show_rate", "prev_cancellation_rate", "days_since_last_appointment"]]
                        .isna().all().all())

    def test_future_outcomes_never_change_history(self):
        changed = self.df.copy()
        changed.loc[changed["appointment_id"] == "A3", "status"] = "No Show"  # A3 is after every other booking
        out = m3.add_patient_history_features(changed).set_index("appointment_id")
        history = [c for c in out.columns if c.startswith(("prev_", "days_since_last", "is_first"))]
        pd.testing.assert_frame_equal(out[history], self.out[history])  # includes A3's own row

    def test_matches_naive_recomputation_on_real_subset(self):
        # recompute_history_naive is a separate reference algorithm (a plain per-appointment loop) that
        # lives in the module, so it shares the author's definition of history. It confirms the fast
        # as-of-join implementation on 1,201 real appointments; test_hand_computed_history is the
        # independent correctness check.
        cleaned, _ = m3.clean_appointments(raw_subset())
        naive = m3.recompute_history_naive(cleaned, cleaned["appointment_id"])
        fast = cleaned.set_index("appointment_id").loc[naive.index, naive.columns]
        pd.testing.assert_frame_equal(fast.astype(float), naive.astype(float))


# --------------------------------------------------------------------------- leakage and modelling data
class TestNoShowDataset(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cleaned, _ = m3.clean_appointments(raw_subset())
        cls.data = m3.build_noshow_dataset(cls.cleaned)

    def test_excludes_cancellations_and_sets_target(self):
        self.assertEqual(len(self.data), int(self.cleaned["status"].isin(["Completed", "No Show"]).sum()))
        merged = self.data.merge(self.cleaned[["appointment_id", "status"]], on="appointment_id")
        self.assertTrue(merged[m3.NOSHOW_TARGET].eq(merged["status"].eq("No Show").astype(int)).all())

    def test_columns_are_exactly_the_documented_set(self):
        self.assertEqual(len(DOCUMENTED_NOSHOW_COLUMNS), 31)
        self.assertEqual(list(self.data.columns), DOCUMENTED_NOSHOW_COLUMNS)

    def test_no_post_appointment_fields(self):
        self.assertEqual(set(self.data.columns) & POST_APPOINTMENT_FIELDS, set())

    def test_leakage_guard_raises_if_a_leaky_column_is_configured(self):
        leaky = m3.NOSHOW_CAUTION_FEATURES + ["waiting_time_minutes"]
        with mock.patch.object(m3, "NOSHOW_CAUTION_FEATURES", leaky):
            with self.assertRaisesRegex(ValueError, "Leakage"):
                m3.build_noshow_dataset(self.cleaned)


class TestChronologicalSplits(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(0)
        days = pd.date_range("2025-01-01", "2025-06-30", freq="D")
        self.dates = pd.Series(np.repeat(days, rng.integers(1, 30, len(days))))
        self.bounds = m3.chronological_split_boundaries(self.dates)
        self.split = m3.assign_split(self.dates, self.bounds)

    def test_boundaries_are_ordered(self):
        b = self.bounds
        self.assertLessEqual(b["train_start"], b["train_end"])
        self.assertLess(b["train_end"], b["validation_start"])
        self.assertLessEqual(b["validation_start"], b["validation_end"])
        self.assertLess(b["validation_end"], b["test_start"])
        self.assertLessEqual(b["test_start"], b["test_end"])

    def test_no_date_is_shared_between_partitions(self):
        self.assertTrue(pd.DataFrame({"d": self.dates, "s": self.split}).groupby("d")["s"].nunique().eq(1).all())

    def test_partitions_follow_time_order(self):
        by = pd.DataFrame({"d": self.dates, "s": self.split}).groupby("s")["d"]
        self.assertLess(by.max()["train"], by.min()["validation"])
        self.assertLess(by.max()["validation"], by.min()["test"])

    def test_row_shares_are_close_to_70_15_15(self):
        shares = self.split.value_counts(normalize=True)
        largest_day = self.dates.value_counts(normalize=True).max()  # whole dates limit the precision
        for name, target in zip(["train", "validation", "test"], m3.SPLIT_FRACTIONS):
            with self.subTest(split=name):
                self.assertAlmostEqual(shares[name], target, delta=largest_day + 1e-9)


class TestPreprocessor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cleaned, _ = m3.clean_appointments(raw_subset())
        cls.data = m3.build_noshow_dataset(cleaned)
        cls.features = m3.NOSHOW_RECOMMENDED_FEATURES

    def test_imputer_learns_training_medians_only(self):
        train = self.data.iloc[: len(self.data) // 2]
        pre = m3.build_preprocessor().fit(train[self.features])
        medians = pre.named_transformers_["numeric"].named_steps["impute"].statistics_
        expected = train[m3.NOSHOW_NUMERIC_FEATURES].median().to_numpy()
        np.testing.assert_allclose(medians, expected)

    def test_unseen_categories_and_missing_numbers_are_handled(self):
        pre = m3.build_preprocessor().fit(self.data[self.features])
        new = self.data[self.features].iloc[:2].copy()
        new["doctor_id"] = "DOC999"
        new.loc[new.index[0], "age"] = np.nan
        out = pre.transform(new)
        self.assertEqual(out.shape, (2, pre.transform(self.data[self.features].iloc[:2]).shape[1]))
        self.assertTrue(np.isfinite(out).all())
        encoder = pre.named_transformers_["categorical"]
        doctor_block = [i for i, name in enumerate(encoder.get_feature_names_out()) if name.startswith("doctor_id_")]
        start = len(m3.NOSHOW_NUMERIC_FEATURES)
        self.assertTrue((out[:, [start + i for i in doctor_block]] == 0).all())


class TestExportSafety(TemporaryDirectoryMixin, unittest.TestCase):
    def test_export_refuses_to_write_into_the_raw_folder(self):
        fake_raw = self.make_temp_dir()  # stands in for data/raw/synthetic; the real folder is never used
        with mock.patch.object(m3, "RAW_DIR", fake_raw):
            with self.assertRaises(AssertionError):
                m3.export_outputs({}, output_dir=fake_raw)
        self.assertEqual(list(fake_raw.iterdir()), [])


# ---------------------------------------------------------------------------------------- end to end
class TestPipelineEndToEnd(unittest.TestCase):
    """Run the full Module 3 pipeline on the committed raw data, writing only to temporary folders."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="medinsight-m3-")
        cls.addClassCleanup(cls._tmp.cleanup)
        root = Path(cls._tmp.name)
        cls.out_dir, cls.docs_dir = root / "out", root / "docs"
        cls.project_docs_before = {name: sha256_file(PROJECT_ROOT / "docs" / name) for name in DOCS}
        cls.artifacts = m3.run_pipeline(raw_dir=SYNTHETIC_DIR, output_dir=cls.out_dir, docs_dir=cls.docs_dir)
        cls.noshow = pd.read_csv(cls.out_dir / "noshow_modeling_dataset.csv", parse_dates=["appointment_date"])
        cls.demand = pd.read_csv(cls.out_dir / "demand_forecasting_dataset.csv", parse_dates=["date"])

    def test_all_checks_pass_and_match_the_documented_count(self):
        checks = self.artifacts["validation"]
        self.assertEqual([c["check"] for c in checks if not c["passed"]], [])
        report = (PROJECT_ROOT / "docs" / "MODULE3_VALIDATION_REPORT.md").read_text(encoding="utf-8")
        documented = re.search(r"Module 3 checks passed: \*\*(\d+)/(\d+)\*\*", report)
        self.assertEqual(len(checks), int(documented.group(2)))

    def test_raw_data_is_unchanged(self):
        self.assertTrue(self.artifacts["raw_unchanged"])
        for name, digest in parse_sha256sums(SYNTHETIC_DIR / "SHA256SUMS").items():
            with self.subTest(file=name):
                self.assertEqual(sha256_file(SYNTHETIC_DIR / name), digest)

    def test_outputs_are_written_only_to_the_temporary_folders(self):
        self.assertEqual(sorted(p.name for p in self.out_dir.iterdir()), OUTPUT_FILES)
        self.assertEqual(sorted(p.name for p in self.docs_dir.iterdir()), sorted(DOCS))
        for name, digest in self.project_docs_before.items():
            with self.subTest(doc=name):
                self.assertEqual(sha256_file(PROJECT_ROOT / "docs" / name), digest)

    def test_generated_docs_match_the_committed_docs(self):
        # The committed docs are pipeline output: a fresh run must reproduce them exactly.
        for name in DOCS:
            with self.subTest(doc=name):
                self.assertEqual(sha256_file(self.docs_dir / name), sha256_file(PROJECT_ROOT / "docs" / name))

    def test_dataset_sizes(self):
        status = self.artifacts["tables"]["appointments"]["status"]
        self.assertEqual(len(self.artifacts["cleaned"]), 100_000)
        self.assertEqual(len(self.noshow), int(status.isin(["Completed", "No Show"]).sum()))
        dates = self.artifacts["cleaned"]["appointment_date"]
        calendar_days = (dates.max() - dates.min()).days + 1  # every calendar date, including closed days
        self.assertEqual(len(self.demand), 45 * calendar_days)  # 1 network + 4 branches + 8 departments + 32 clinics

    def test_split_files_partition_the_modelling_dataset_in_time_order(self):
        parts = {name: pd.read_csv(self.out_dir / f"noshow_{name}.csv", parse_dates=["appointment_date"])
                 for name in ["train", "validation", "test"]}
        self.assertEqual(sum(len(p) for p in parts.values()), len(self.noshow))
        ids = [set(p["appointment_id"]) for p in parts.values()]
        self.assertEqual(len(set.union(*ids)), len(self.noshow))
        self.assertEqual(set.union(*ids), set(self.noshow["appointment_id"]))  # the same IDs, not just as many
        self.assertLess(parts["train"]["appointment_date"].max(), parts["validation"]["appointment_date"].min())
        self.assertLess(parts["validation"]["appointment_date"].max(), parts["test"]["appointment_date"].min())

    def test_exported_modelling_data_has_no_post_appointment_fields(self):
        self.assertEqual(list(self.noshow.columns), DOCUMENTED_NOSHOW_COLUMNS + ["split"])
        self.assertEqual(set(self.noshow.columns) & POST_APPOINTMENT_FIELDS, set())

    def test_demand_hierarchy_adds_up(self):
        level = self.demand.set_index(["series_level", "date"])["scheduled_appointments"]
        total = level.loc["total"]
        for name in ["branch", "department", "branch_department"]:
            with self.subTest(level=name):
                pd.testing.assert_series_equal(level.loc[name].groupby("date").sum(), total, check_names=False)

    def test_demand_lags_are_values_from_earlier_dates(self):
        # Expected values are looked up by calendar date (not by row position) for one clinic series.
        clinic = self.demand[self.demand["series_id"] == "BR01|DEP01"].set_index("date").sort_index()
        self.assertEqual(clinic["series_level"].unique().tolist(), ["branch_department"])
        # One row for every calendar date of the appointment period, with no gaps or duplicates; the
        # first-seven-days checks below rely on this.
        appointment_dates = self.artifacts["cleaned"]["appointment_date"]
        self.assertEqual(clinic.index.name, "date")
        self.assertTrue(clinic.index.is_unique)
        self.assertTrue(clinic.index.equals(pd.date_range(appointment_dates.min(), appointment_dates.max(),
                                                          freq="D", name="date")))
        value = clinic["scheduled_appointments"].astype(float)
        day = pd.Timedelta(days=1)

        def on(date):
            return value.get(date, np.nan)  # NaN before the first date

        expected = pd.DataFrame(index=clinic.index)
        for k in (7, 14, 28):
            expected[f"lag_{k}"] = [on(d - k * day) for d in clinic.index]
        expected["rolling_mean_7_lag_7"] = [np.mean([on(d - k * day) for k in range(7, 14)])
                                            for d in clinic.index]  # dates d-13 .. d-7; NaN if any missing
        for column in expected.columns:
            with self.subTest(column=column):
                np.testing.assert_allclose(clinic[column].to_numpy(dtype=float), expected[column].to_numpy(),
                                           equal_nan=True)
        self.assertTrue(clinic["lag_7"].iloc[:7].isna().all())
        self.assertTrue(clinic["lag_7"].iloc[7:].notna().all())


if __name__ == "__main__":
    unittest.main()
