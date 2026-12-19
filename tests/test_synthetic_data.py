"""Module 1 tests: integrity, checksums, metadata and provenance of the committed raw data.

Run from the project root:
    python -m unittest discover -s tests -v
    MEDINSIGHT_SLOW_TESTS=1 python -m unittest discover -s tests -v   # also regenerates the data

Only MEDINSIGHT_SLOW_TESTS=1 enables the slow test; unset, empty, "0" or "true" leave it skipped.

Read-only for project files. Tests that change data work on copies in temporary folders.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from helpers import (PROJECT_ROOT, REAL_DIR, SYNTHETIC_DIR, TemporaryDirectoryMixin, copy_synthetic_data,
                     parse_sha256sums, sha256_file, slow_test)
import validate_synthetic_data as vsd  # noqa: E402  (src/ is added to the import path by helpers)

EXPECTED_CHECK_COUNT = 72
SUMS_FILE = SYNTHETIC_DIR / "SHA256SUMS"
METADATA_FILE = SYNTHETIC_DIR / "dataset_metadata.json"
KAGGLE_CSV = REAL_DIR / "KaggleV2-May-2016.csv"
SOURCE_MD = REAL_DIR / "SOURCE.md"
PROVENANCE = "SYNTHETIC_SIMULATION"
VALID_STATUSES = {"Completed", "No Show", "Cancelled"}


def failed_checks(results) -> list[str]:
    return [name for name, ok, _ in results if not ok]


class TestValidatorOnCommittedData(unittest.TestCase):
    """The 72 checks in src/validate_synthetic_data.py must all pass on the committed data."""

    @classmethod
    def setUpClass(cls):
        cls.results = vsd.run_checks(SYNTHETIC_DIR)

    def test_expected_number_of_checks(self):
        self.assertEqual(len(self.results), EXPECTED_CHECK_COUNT)

    def test_all_checks_pass(self):
        self.assertEqual(failed_checks(self.results), [])

    def test_checks_return_name_flag_detail(self):
        for name, ok, detail in self.results:
            self.assertIsInstance(name, str)
            self.assertIsInstance(ok, bool)
            self.assertIsInstance(detail, str)


class TestChecksums(unittest.TestCase):
    def test_sha256sums_lists_exactly_the_synthetic_files(self):
        sums = parse_sha256sums(SUMS_FILE)
        on_disk = {p.name for p in SYNTHETIC_DIR.iterdir()
                   if p.is_file() and not p.name.startswith(".") and p.name != SUMS_FILE.name}
        self.assertNotIn(SUMS_FILE.name, sums, "SHA256SUMS must not list itself")
        self.assertEqual(len(sums), 10)
        self.assertEqual(set(sums), on_disk)

    def test_every_synthetic_checksum_matches(self):
        for name, expected in parse_sha256sums(SUMS_FILE).items():
            with self.subTest(file=name):
                self.assertEqual(sha256_file(SYNTHETIC_DIR / name), expected)

    def test_kaggle_csv_matches_documented_checksum(self):
        documented = re.findall(r"\b[0-9a-f]{64}\b", SOURCE_MD.read_text(encoding="utf-8"))
        self.assertEqual(len(set(documented)), 1, "SOURCE.md should document exactly one SHA-256")
        self.assertEqual(sha256_file(KAGGLE_CSV), documented[0])

    def _parse_line(self, line: str) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            sums = Path(tmp) / "SHA256SUMS"
            sums.write_text(line + "\n", encoding="utf-8")
            return parse_sha256sums(sums)

    def test_parser_accepts_plain_filenames(self):
        digest = "a" * 64
        for name in ["appointments.csv", "dataset_metadata.json", "doctor-schedules_v2.csv", "a..b.csv"]:
            with self.subTest(name=name):
                self.assertEqual(self._parse_line(f"{digest}  {name}"), {name: digest})

    def test_parser_rejects_malformed_lines(self):
        digest = "a" * 64
        for line in ["not-a-hash  file.csv", "A" * 64 + "  file.csv", digest + " file.csv",
                     digest[:-1] + "  file.csv", digest + "  ", ""]:
            with self.subTest(line=line):
                with self.assertRaises(ValueError):
                    self._parse_line(line)

    def test_parser_rejects_unsafe_paths(self):
        digest = "a" * 64
        for name in ["/etc/passwd", "../appointments.csv", "../../etc/passwd", "..", "sub/file.csv",
                     "sub\\file.csv", "*.csv", "file?.csv", "*bin.csv", ".hidden.csv", ".", "~/file.csv"]:
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    self._parse_line(f"{digest}  {name}")

    def test_parser_rejects_repeated_names(self):
        digest = "a" * 64
        with self.assertRaises(ValueError):
            self._parse_line(f"{digest}  x.csv\n{digest}  x.csv")


class TestMetadataAndProvenance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.metadata = json.loads(METADATA_FILE.read_text(encoding="utf-8"))
        cls.tables = {p.stem: pd.read_csv(p) for p in sorted(SYNTHETIC_DIR.glob("*.csv"))}

    def test_metadata_identifies_synthetic_seeded_data(self):
        self.assertEqual(self.metadata["dataset_type"], "synthetic_simulation")
        self.assertEqual(self.metadata["random_seed"], 42)
        self.assertEqual(self.metadata["currency"], "LKR")
        self.assertIn("not real hospital data", self.metadata["country_context"])

    def test_metadata_table_list_matches_files(self):
        self.assertEqual(sorted(self.metadata["tables"]), sorted(f"{name}.csv" for name in self.tables))

    def test_metadata_counts_and_dates_match_appointments(self):
        appts = self.tables["appointments"]
        self.assertEqual(self.metadata["appointment_count"], len(appts))
        self.assertEqual(self.metadata["date_start"], appts.appointment_date.min())
        self.assertEqual(self.metadata["date_end"], appts.appointment_date.max())

    def test_expected_table_sizes(self):
        expected = {"appointments": 100_000, "patients": 25_000, "doctors": 49, "branches": 4,
                    "departments": 8, "capacity_audit": 32}
        for name, rows in expected.items():
            with self.subTest(table=name):
                self.assertEqual(len(self.tables[name]), rows)

    def test_every_record_table_is_labelled_synthetic(self):
        for name, df in self.tables.items():
            if name == "capacity_audit":
                continue
            with self.subTest(table=name):
                self.assertIn("data_provenance", df.columns)
                self.assertTrue(df.data_provenance.eq(PROVENANCE).all())

    def test_capacity_audit_is_the_documented_exception(self):
        # Documented in README.md: a summary table with no row-level provenance column.
        self.assertNotIn("data_provenance", self.tables["capacity_audit"].columns)
        self.assertIn("capacity_audit.csv", self.metadata["tables"])

    def test_status_values_are_the_documented_three(self):
        self.assertEqual(set(self.tables["appointments"].status.unique()), VALID_STATUSES)

    def test_kaggle_original_is_unlabelled_and_complete(self):
        real = pd.read_csv(KAGGLE_CSV)
        self.assertEqual(real.shape, (110_527, 14))
        self.assertNotIn("data_provenance", real.columns)  # the original stays untouched


class TestValidatorDetectsInvalidData(TemporaryDirectoryMixin, unittest.TestCase):
    """Mutation tests: break one rule in a temporary copy and confirm the validator reports it.

    Before each mutation, the unmodified table is written back and must match the committed file
    byte for byte, so a failure can only come from the mutation, not from rewriting the file.
    """

    MUTATED_TABLES = ("appointments", "doctor_schedules")
    FK_DOCTOR = "FK doctor_id -> doctor_id valid"  # used by two checks: appointments and doctor_schedules

    @classmethod
    def setUpClass(cls):
        # Read every value as text so that writing a table back can reproduce the file exactly.
        cls.tables = {name: pd.read_csv(SYNTHETIC_DIR / f"{name}.csv", dtype=str,
                                        keep_default_na=False, na_filter=False)
                      for name in cls.MUTATED_TABLES}
        cls._fk_cache = {}

    @staticmethod
    def _write(frame: pd.DataFrame, path: Path) -> None:
        frame.to_csv(path, index=False, lineterminator="\n")

    def _validate_with(self, table: str, mutate) -> list:
        """Copy the data, prove the unmodified round-trip is byte-identical, then mutate and validate."""
        folder = copy_synthetic_data(self.make_temp_dir())
        target = folder / f"{table}.csv"
        self._write(self.tables[table], target)
        self.assertEqual(sha256_file(target), sha256_file(SYNTHETIC_DIR / f"{table}.csv"),
                         f"control failed: rewriting unmodified {table}.csv is not byte-identical")
        mutated = self.tables[table].copy()
        mutate(mutated)
        self._write(mutated, target)
        self.assertNotEqual(sha256_file(target), sha256_file(SYNTHETIC_DIR / f"{table}.csv"))
        return vsd.run_checks(folder)

    def _fk_doctor_flags(self, results) -> list[bool]:
        flags = [ok for name, ok, _ in results if name == self.FK_DOCTOR]
        self.assertEqual(len(flags), 2, f"expected two checks named {self.FK_DOCTOR!r}")
        return flags

    def _orphan_doctor(self, table: str) -> list[bool]:
        """Pass/fail flags of the two same-named checks after one orphan doctor_id in `table` (cached)."""
        if table not in self._fk_cache:
            def mutate(frame):
                self.assertNotIn("DOC999", set(frame.doctor_id))
                frame.loc[0, "doctor_id"] = "DOC999"
            type(self)._fk_cache[table] = self._fk_doctor_flags(self._validate_with(table, mutate))
        return self._fk_cache[table]

    def test_duplicate_appointment_id_is_detected(self):
        def mutate(frame):
            frame.loc[1, "appointment_id"] = frame.loc[0, "appointment_id"]
        results = self._validate_with("appointments", mutate)
        self.assertIn("PK unique & non-null: appointments.appointment_id", failed_checks(results))

    def test_invalid_status_is_detected(self):
        def mutate(frame):
            row = frame.index[frame.status.eq("No Show")][0]  # not Completed, so payments stay consistent
            frame.loc[row, "status"] = "Rescheduled"
        self.assertIn("status values valid", failed_checks(self._validate_with("appointments", mutate)))

    def test_orphan_doctor_in_appointments_fails_exactly_one_fk_check(self):
        self.assertEqual(self._orphan_doctor("appointments").count(False), 1)

    def test_orphan_doctor_in_schedules_fails_exactly_one_fk_check(self):
        self.assertEqual(self._orphan_doctor("doctor_schedules").count(False), 1)

    def test_same_named_fk_checks_are_distinguished_by_their_responses(self):
        # No assumption about which position belongs to which table: the two mutations must each
        # fail exactly one of the two checks, and they must fail different ones.
        baseline = self._fk_doctor_flags(vsd.run_checks(SYNTHETIC_DIR))
        self.assertEqual(baseline, [True, True])
        in_appointments = self._orphan_doctor("appointments")
        in_schedules = self._orphan_doctor("doctor_schedules")
        self.assertEqual(in_appointments.count(False), 1, "appointments mutation must fail exactly one check")
        self.assertEqual(in_schedules.count(False), 1, "schedules mutation must fail exactly one check")
        self.assertNotEqual(in_appointments.index(False), in_schedules.index(False))
        self.assertEqual(sorted(in_appointments + in_schedules), [False, False, True, True])

    def test_mutations_never_touch_project_files(self):
        expected = parse_sha256sums(SUMS_FILE)
        for table in self.MUTATED_TABLES:
            with self.subTest(table=table):
                self.assertEqual(sha256_file(SYNTHETIC_DIR / f"{table}.csv"), expected[f"{table}.csv"])


@slow_test("re-runs notebook 01 in a temporary copy, under 2 minutes")
class TestSyntheticDataReproducibility(unittest.TestCase):
    """Re-run notebook 01 in a temporary copy and compare its outputs with SHA256SUMS.

    The notebook finds the project root from its working directory, so it is given a temporary
    folder that mirrors the project layout. Only the notebook and the Kaggle file are copied;
    nothing is written inside the project.
    """

    def test_notebook_01_regenerates_byte_identical_data(self):
        import nbformat
        from nbclient import NotebookClient

        with tempfile.TemporaryDirectory(prefix="medinsight-regen-") as tmp:
            root = Path(tmp)
            (root / "notebooks").mkdir()
            (root / "data" / "raw" / "real").mkdir(parents=True)
            shutil.copy2(PROJECT_ROOT / "notebooks" / "01_data_generation.ipynb", root / "notebooks")
            shutil.copy2(KAGGLE_CSV, root / "data" / "raw" / "real")

            project_notebook = PROJECT_ROOT / "notebooks" / "01_data_generation.ipynb"
            notebook_hash_before = sha256_file(project_notebook)
            expected = parse_sha256sums(SUMS_FILE)

            notebook = nbformat.read(root / "notebooks" / "01_data_generation.ipynb", as_version=4)
            NotebookClient(notebook, timeout=1200, kernel_name="python3",
                           resources={"metadata": {"path": str(root / "notebooks")}}).execute()

            generated = root / "data" / "raw" / "synthetic"
            self.assertEqual({p.name for p in generated.iterdir()}, set(expected))
            for name, digest in expected.items():
                with self.subTest(file=name):
                    self.assertEqual(sha256_file(generated / name), digest)

            # Safety: the project's own data and notebook must be untouched by the run.
            self.assertEqual(sha256_file(project_notebook), notebook_hash_before)
            for name, digest in expected.items():
                with self.subTest(project_file=name):
                    self.assertEqual(sha256_file(SYNTHETIC_DIR / name), digest)


if __name__ == "__main__":
    unittest.main()
