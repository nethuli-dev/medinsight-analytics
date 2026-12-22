"""Module 8 tests: the Power BI source workbook (src/powerbi/build_workbook.py and validate_workbook.py).

Run from the project root:
    python -m unittest discover -s tests -p test_powerbi_workbook.py -v

Read-only for project files: every workbook is built in a temporary folder, and the tests confirm that
reports/ and data/raw/ are unchanged. They never write powerbi/medinsight_powerbi_source.xlsx.

Areas covered:
  1 build + validate round trip, sheet/table inventory and value types
  2 planted mistakes, each of which the validator must detect
  3 safety: output-path guard, all-or-nothing build, determinism, source files unchanged
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from datetime import datetime, time
from pathlib import Path

from helpers import PROJECT_ROOT, sha256_file

sys.path.insert(0, str(PROJECT_ROOT / "src" / "powerbi"))
import build_workbook as bw  # noqa: E402
import validate_workbook as vw  # noqa: E402

from openpyxl import load_workbook  # noqa: E402

PROTECTED_DIRS = (PROJECT_ROOT / "reports", PROJECT_ROOT / "data" / "raw")
COMMITTED_WORKBOOK = PROJECT_ROOT / "powerbi" / "medinsight_powerbi_source.xlsx"


def hash_tree(*roots: Path) -> dict[str, str]:
    return {str(p.relative_to(PROJECT_ROOT)): sha256_file(p)
            for root in roots for p in sorted(root.rglob("*")) if p.is_file() and p.name != ".DS_Store"}


def copy_sources(target: Path) -> Path:
    """Copy just the source CSVs of the workbook into a temporary source root."""
    for spec in bw.SOURCE_TABLES:
        destination = target / spec.source_file
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PROJECT_ROOT / spec.source_file, destination)
    return target


def row_of(sheet, column_name: str, value) -> int:
    """Worksheet row number of the first data row whose column equals value."""
    header = [c.value for c in sheet[1]]
    index = header.index(column_name)
    for r, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
        if row[index] == value:
            return r
    raise KeyError(value)


def col_of(sheet, column_name: str) -> int:
    return [c.value for c in sheet[1]].index(column_name) + 1


class WorkbookTestCase(unittest.TestCase):
    """Builds one workbook from the real sources into a temporary folder for the whole class."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="medinsight_m8_"))
        cls.protected_before = hash_tree(*PROTECTED_DIRS)
        cls.workbook_path = bw.build_workbook(cls.tmp / "built.xlsx")
        cls.report = vw.validate_workbook(cls.workbook_path)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)


# ============================================================================ 1 round trip and inventory
class TestRoundTrip(WorkbookTestCase):
    def test_validation_passes_with_zero_mismatches(self):
        self.assertTrue(self.report.passed, "\n".join(self.report.all_errors()))
        self.assertEqual(sum(t.mismatch_count for t in self.report.tables), 0)

    def test_every_source_cell_is_compared(self):
        expected = 0
        for spec in bw.SOURCE_TABLES:
            header, rows = vw.read_source(PROJECT_ROOT / spec.source_file)
            expected += len(header) * len(rows)
        compared = sum(t.cells_compared for t in self.report.tables if t.name in
                       {s.table_name for s in bw.SOURCE_TABLES})
        sort_cells = 46  # source_row_order values, checked separately
        self.assertEqual(compared, expected + sort_cells)
        self.assertEqual(self.report.total_rows, 15390)

    def test_sheet_and_table_inventory(self):
        workbook = load_workbook(self.workbook_path)
        self.assertEqual(tuple(workbook.sheetnames), bw.SHEET_ORDER)
        self.assertEqual(len(workbook.sheetnames), 22)
        for name in workbook.sheetnames:
            self.assertLessEqual(len(name), 31)
            self.assertEqual(list(workbook[name].tables), [name])

    def test_value_types_survive(self):
        workbook = load_workbook(self.workbook_path)
        branch = workbook["branch_performance"]
        self.assertEqual(branch["A2"].value, "BR01")
        self.assertIsInstance(branch.cell(2, col_of(branch, "bookings")).value, int)
        self.assertEqual(branch.cell(2, col_of(branch, "billed_lkr")).value, 186361764.07)

        factors = workbook["no_show_by_factor"]
        self.assertEqual(factors.cell(row_of(factors, "category", "08:00"), 2).value, "08:00")
        self.assertEqual(factors.cell(row_of(factors, "category", "0-17"), 2).value, "0-17")

        monthly = workbook["monthly_trends"]
        self.assertEqual(monthly["A2"].value, datetime(2025, 1, 1))
        self.assertEqual(monthly["A2"].number_format, "yyyy-mm-dd")
        change = col_of(monthly, "bookings_change_vs_previous_month")
        moving = col_of(monthly, "bookings_3_month_moving_avg")
        self.assertIsNone(monthly.cell(2, change).value)       # January: blank, not 0
        self.assertIsNone(monthly.cell(2, moving).value)       # January
        self.assertIsNone(monthly.cell(3, moving).value)       # February
        self.assertEqual(monthly.cell(3, change).value, -1011)

        self.assertIs(workbook["data_quality_checks"]["E2"].value, True)
        fc = workbook["fc_forecasts_selected_test"]
        self.assertIs(fc.cell(2, col_of(fc, "forced_zero")).value, False)
        self.assertEqual(fc.cell(2, col_of(fc, "target_date")).value, datetime(2025, 11, 8))

        kpis = workbook["overall_kpis"]
        self.assertEqual(kpis.cell(row_of(kpis, "kpi_id", "K01"), 3).number_format, "0.00")

    def test_source_row_order_column(self):
        workbook = load_workbook(self.workbook_path)
        sheet = workbook["no_show_by_factor"]
        header = [c.value for c in sheet[1]]
        source_header, _ = vw.read_source(PROJECT_ROOT / "reports/sql/no_show_by_factor.csv")
        self.assertEqual(header, source_header + ["source_row_order"])
        order = [row[-1] for row in sheet.iter_rows(min_row=2, values_only=True)]
        self.assertEqual(order, list(range(1, 47)))
        weekdays = [row[1] for row in sheet.iter_rows(min_row=2, values_only=True) if row[0] == "Weekday"]
        self.assertEqual(weekdays, ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"])

    def test_lookup_tables(self):
        workbook = load_workbook(self.workbook_path)
        branches = list(workbook["dim_branch"].iter_rows(min_row=2, values_only=True))
        self.assertEqual(branches, [("BR01", "Colombo"), ("BR02", "Kandy"), ("BR03", "Galle"), ("BR04", "Negombo")])
        departments = list(workbook["dim_department"].iter_rows(min_row=2, values_only=True))
        self.assertEqual(len(departments), 8)
        self.assertEqual(departments[0], ("DEP01", "General Medicine"))

    def test_manifest_labels_and_hashes(self):
        workbook = load_workbook(self.workbook_path)
        rows = list(workbook["source_manifest"].iter_rows(min_row=2, values_only=True))
        self.assertEqual(len(rows), 21)
        for row in rows:
            entry = dict(zip(bw.MANIFEST_COLUMNS, row))
            self.assertIn("SYNTHETIC", entry["note"])
            self.assertEqual(entry["source_sha256"], sha256_file(PROJECT_ROOT / entry["source_file"]))
        notes = {row[0]: row[-1] for row in rows}
        self.assertIn("not a future forecast", notes["fc_forecasts_selected_test"])
        self.assertIn("not an SQL output", notes["no_show_by_factor"])
        self.assertIn("not confirmed lost revenue", notes["est_noshow_billing_by_dept"])


# ============================================================================ 2 planted mistakes
class TestPlantedMistakes(WorkbookTestCase):
    """Each test damages a copy of the workbook in one way; the validator must fail with a clear reason."""

    def plant(self, mutate, source_root: Path = PROJECT_ROOT) -> vw.ValidationReport:
        path = self.tmp / f"planted_{self._testMethodName}.xlsx"
        workbook = load_workbook(self.workbook_path)
        mutate(workbook)
        workbook.save(path)
        return vw.validate_workbook(path, source_root)

    def assertDetected(self, report: vw.ValidationReport, fragment: str):
        self.assertFalse(report.passed, "the planted mistake was not detected")
        errors = "\n".join(report.all_errors())
        self.assertIn(fragment, errors)

    def test_value_changed_by_one_cent(self):
        def mutate(wb):
            sheet = wb["overall_kpis"]
            cell = sheet.cell(row_of(sheet, "kpi_id", "K20"), 3)
            cell.value = cell.value + 0.01
        self.assertDetected(self.plant(mutate), "expected 406020084.02")

    def test_rounded_decimal(self):
        def mutate(wb):
            sheet = wb["fc_forecasts_selected_test"]
            cell = sheet.cell(2, col_of(sheet, "forecast"))
            cell.value = round(cell.value, 2)
        self.assertDetected(self.plant(mutate), "expected 123.5691")

    def test_blank_turned_into_zero(self):
        def mutate(wb):
            sheet = wb["monthly_trends"]
            sheet.cell(2, col_of(sheet, "bookings_change_vs_previous_month")).value = 0
        self.assertDetected(self.plant(mutate), "source is blank but workbook has 0")

    def test_value_turned_into_blank(self):
        def mutate(wb):
            wb["department_utilisation"]["C2"].value = None
        self.assertDetected(self.plant(mutate), "workbook cell is blank")

    def test_identifier_changed(self):
        def mutate(wb):
            wb["branch_performance"]["A2"].value = "BR1"
        self.assertDetected(self.plant(mutate), "expected text 'BR01'")

    def test_text_label_converted_to_time(self):
        def mutate(wb):
            sheet = wb["no_show_by_factor"]
            sheet.cell(row_of(sheet, "category", "08:00"), 2).value = time(8, 0)
        self.assertDetected(self.plant(mutate), "expected text '08:00'")

    def test_date_shifted(self):
        def mutate(wb):
            wb["monthly_trends"]["A2"].value = datetime(2025, 1, 2)
        self.assertDetected(self.plant(mutate), "expected date 2025-01-01")

    def test_boolean_stored_as_text(self):
        def mutate(wb):
            wb["data_quality_checks"]["E2"].value = "True"
        self.assertDetected(self.plant(mutate), "expected boolean True")

    def test_missing_row(self):
        def mutate(wb):
            wb["lead_time_bands"].delete_rows(3)
        self.assertDetected(self.plant(mutate), "row count 3, source has 4")

    def test_renamed_column(self):
        def mutate(wb):
            wb["branch_performance"]["I1"].value = "noshow_rate"
        self.assertDetected(self.plant(mutate), "columns differ")

    def test_swapped_columns(self):
        def mutate(wb):
            sheet = wb["overall_kpis"]
            for r in range(1, sheet.max_row + 1):
                b, c = sheet.cell(r, 2), sheet.cell(r, 3)
                b.value, c.value = c.value, b.value
        self.assertDetected(self.plant(mutate), "column order changed")

    def test_swapped_rows(self):
        def mutate(wb):
            sheet = wb["lead_time_bands"]
            for c in range(1, sheet.max_column + 1):
                a, b = sheet.cell(2, c), sheet.cell(3, c)
                a.value, b.value = b.value, a.value
        self.assertDetected(self.plant(mutate), "row order differs from the source CSV")

    def test_stray_cell_outside_table(self):
        def mutate(wb):
            wb["dim_branch"]["D10"].value = "note"
        self.assertDetected(self.plant(mutate), "stray or missing cells")

    def test_source_row_order_altered(self):
        def mutate(wb):
            sheet = wb["no_show_by_factor"]
            sheet.cell(2, col_of(sheet, "source_row_order")).value = 2
        self.assertDetected(self.plant(mutate), "source_row_order must be the integers 1..46")

    def test_missing_sheet(self):
        def mutate(wb):
            del wb["lead_time_by_department"]
        self.assertDetected(self.plant(mutate), "differ from")

    def test_lookup_table_missing_branch(self):
        def mutate(wb):
            wb["dim_branch"]["A5"].value = "BR99"
        self.assertDetected(self.plant(mutate), "is not in the lookup table")

    def test_source_csv_edited_after_build(self):
        source_root = copy_sources(self.tmp / "edited_sources")
        csv_path = source_root / "reports/sql/lead_time_bands.csv"
        text = csv_path.read_text(encoding="utf-8")
        csv_path.write_text(text.replace("16.98", "16.99", 1), encoding="utf-8")
        report = self.plant(lambda wb: None, source_root)
        self.assertDetected(report, "has changed since the workbook was built (SHA-256)")
        self.assertDetected(report, "expected 16.99")


# ============================================================================ 3 safety and determinism
class TestSafety(WorkbookTestCase):
    def test_output_path_guard(self):
        refused = [PROJECT_ROOT / "reports/sql/out.xlsx", PROJECT_ROOT / "data/raw/out.xlsx",
                   PROJECT_ROOT / "out.xlsx", PROJECT_ROOT / "powerbi/sub/out.xlsx",
                   PROJECT_ROOT / "src/powerbi/out.xlsx"]
        for path in refused:
            with self.assertRaises(PermissionError, msg=str(path)):
                bw.check_output_path(path)
        with self.assertRaises(ValueError):
            bw.check_output_path(self.tmp / "out.csv")
        self.assertEqual(bw.check_output_path(bw.DEFAULT_OUTPUT), bw.DEFAULT_OUTPUT.resolve())
        self.assertEqual(bw.check_output_path(self.tmp / "ok.xlsx"), (self.tmp / "ok.xlsx").resolve())

    def test_rebuild_is_byte_identical(self):
        second = bw.build_workbook(self.tmp / "second.xlsx")
        self.assertEqual(sha256_file(second), sha256_file(self.workbook_path))

    def test_failed_build_publishes_nothing(self):
        source_root = copy_sources(self.tmp / "bad_sources")
        csv_path = source_root / "reports/sql/lead_time_bands.csv"
        text = csv_path.read_text(encoding="utf-8")
        csv_path.write_text(text.replace("16.98", "16.9812345678901234", 1), encoding="utf-8")
        target = self.tmp / "should_not_exist.xlsx"
        with self.assertRaises(ValueError):
            bw.build_workbook(target, source_root=source_root)
        self.assertFalse(target.exists())
        self.assertEqual([p.name for p in self.tmp.glob(".tmp_build_*")], [])

    def test_ragged_csv_is_refused(self):
        source_root = copy_sources(self.tmp / "ragged_sources")
        csv_path = source_root / "reports/sql/lead_time_bands.csv"
        csv_path.write_text(csv_path.read_text(encoding="utf-8") + "extra,row\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            bw.build_workbook(self.tmp / "ragged.xlsx", source_root=source_root)

    def test_validator_reports_missing_workbook(self):
        report = vw.validate_workbook(self.tmp / "missing.xlsx")
        self.assertFalse(report.passed)

    @unittest.skipUnless(COMMITTED_WORKBOOK.is_file(), "powerbi/medinsight_powerbi_source.xlsx not built yet")
    def test_project_workbook_is_current_and_valid(self):
        report = vw.validate_workbook(COMMITTED_WORKBOOK)
        self.assertTrue(report.passed, "\n".join(report.all_errors()))
        self.assertEqual(sha256_file(COMMITTED_WORKBOOK), sha256_file(self.workbook_path),
                         "the project workbook differs from a fresh build; rebuild it")

    def test_zz_reports_and_raw_data_unchanged(self):
        self.assertEqual(hash_tree(*PROTECTED_DIRS), self.protected_before)


if __name__ == "__main__":
    unittest.main()
