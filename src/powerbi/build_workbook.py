"""Module 8: build the Power BI source workbook from the validated Module 7 and Module 5 CSV outputs.

Run from the project root:
    venv/bin/python src/powerbi/build_workbook.py

Output: powerbi/medinsight_powerbi_source.xlsx (one Excel table per sheet; Power BI imports Excel tables).

The workbook is a lossless copy of the source CSVs, not a new analysis:
- Every source CSV is read as raw text with the csv module (no pandas type guessing).
- Column order, row order, identifiers, labels, decimals, dates and blanks are preserved.
- No KPI is recalculated here. The SQL and forecasting outputs remain the single source of truth.
- The source files are only read. Their SHA-256 hashes are checked before and after the build.

Additions, each documented in the source_manifest table and in docs/MODULE8_POWER_BI.md:
- dim_branch and dim_department: lookup tables taken from branch_performance and department_performance.
- no_show_by_factor.source_row_order: 1..46 in the original row order, a dashboard-supporting sort column
  (for example Monday..Saturday). It is not an SQL output, and reports/sql/no_show_by_factor.csv is unchanged.
- source_manifest: one row per table with its source file, hash, sizes and notes.

All data is SYNTHETIC (Module 1 simulation) and does not describe a real hospital.
"""

from __future__ import annotations

import csv
import hashlib
import os
import re
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR_NAME = "powerbi"
DEFAULT_OUTPUT = PROJECT_ROOT / OUTPUT_DIR_NAME / "medinsight_powerbi_source.xlsx"

SYNTHETIC_NOTE = "SYNTHETIC data (Module 1 simulation); not real hospital performance"
BACKTEST_NOTE = "2025 backtest evaluation (Module 5); not a future forecast"
SORT_COLUMN = "source_row_order"
SORT_COLUMN_TABLE = "no_show_by_factor"
MAX_SHEET_NAME = 31          # Excel limit
MAX_SIGNIFICANT_DIGITS = 15  # Excel keeps 15 significant digits; sources must not exceed it
FIXED_TIMESTAMP = datetime(2025, 12, 31, 0, 0, 0)  # fixed workbook and zip dates: rebuilds are byte-identical

# Patterns used to type a column from its raw CSV text.
INT_RE = re.compile(r"-?(0|[1-9]\d*)")
DECIMAL_RE = re.compile(r"-?\d+\.\d+")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
BOOL_VALUES = {"True", "False"}


@dataclass(frozen=True)
class SourceTable:
    """A workbook table copied unchanged from one CSV file."""
    table_name: str
    source_file: str   # relative to the source root
    table_type: str    # sql_output | forecast_backtest
    note: str


SOURCE_TABLES: tuple[SourceTable, ...] = (
    # Module 7: the 12 analytical outputs and the quality-check log.
    SourceTable("overall_kpis", "reports/sql/overall_kpis.csv", "sql_output", SYNTHETIC_NOTE),
    SourceTable("branch_performance", "reports/sql/branch_performance.csv", "sql_output", SYNTHETIC_NOTE),
    SourceTable("department_performance", "reports/sql/department_performance.csv", "sql_output", SYNTHETIC_NOTE),
    SourceTable("branch_department_matrix", "reports/sql/branch_department_matrix.csv", "sql_output", SYNTHETIC_NOTE),
    SourceTable("doctor_utilisation", "reports/sql/doctor_utilisation.csv", "sql_output", SYNTHETIC_NOTE),
    SourceTable("department_utilisation", "reports/sql/department_utilisation.csv", "sql_output", SYNTHETIC_NOTE),
    SourceTable("no_show_by_factor", "reports/sql/no_show_by_factor.csv", "sql_output",
                SYNTHETIC_NOTE + "; descriptive associations, not causal; adds source_row_order "
                "(1-46, original row order), a dashboard-supporting sort column that is not an SQL output"),
    SourceTable("lead_time_bands", "reports/sql/lead_time_bands.csv", "sql_output", SYNTHETIC_NOTE),
    SourceTable("lead_time_by_department", "reports/sql/lead_time_by_department.csv", "sql_output", SYNTHETIC_NOTE),
    SourceTable("revenue_breakdown", "reports/sql/revenue_breakdown.csv", "sql_output", SYNTHETIC_NOTE),
    SourceTable("est_noshow_billing_by_dept", "reports/sql/estimated_noshow_billing_by_dept.csv", "sql_output",
                SYNTHETIC_NOTE + "; ESTIMATE of potential billing, not confirmed lost revenue; "
                "table renamed because Excel sheet names are limited to 31 characters"),
    SourceTable("monthly_trends", "reports/sql/monthly_trends.csv", "sql_output", SYNTHETIC_NOTE),
    SourceTable("data_quality_checks", "reports/sql/data_quality_checks.csv", "sql_output", SYNTHETIC_NOTE),
    # Module 5: forecast backtest results (the period 8 Nov - 31 Dec 2025 is the test set).
    SourceTable("fc_model_comparison_validation", "reports/forecasting/model_comparison_validation.csv",
                "forecast_backtest", BACKTEST_NOTE + "; " + SYNTHETIC_NOTE),
    SourceTable("fc_model_comparison_test", "reports/forecasting/model_comparison_test.csv",
                "forecast_backtest", BACKTEST_NOTE + "; " + SYNTHETIC_NOTE),
    SourceTable("fc_metrics_by_series_test", "reports/forecasting/metrics_by_series_test.csv",
                "forecast_backtest", BACKTEST_NOTE + "; " + SYNTHETIC_NOTE),
    SourceTable("fc_interval_coverage_test", "reports/forecasting/interval_coverage_test.csv",
                "forecast_backtest", BACKTEST_NOTE + "; " + SYNTHETIC_NOTE),
    SourceTable("fc_example_origin_20251224", "reports/forecasting/forecast_example_origin_2025-12-24.csv",
                "forecast_backtest", BACKTEST_NOTE + "; " + SYNTHETIC_NOTE),
    SourceTable("fc_forecasts_selected_test", "reports/forecasting/forecasts_selected_test.csv",
                "forecast_backtest", BACKTEST_NOTE + "; " + SYNTHETIC_NOTE),
)

# Lookup tables: (table name, source table, key column, name column).
DIMENSIONS: tuple[tuple[str, str, str, str], ...] = (
    ("dim_branch", "branch_performance", "branch_id", "branch_name"),
    ("dim_department", "department_performance", "department_id", "department_name"),
)

MANIFEST_TABLE = "source_manifest"
MANIFEST_COLUMNS = ["table_name", "table_type", "source_file", "source_sha256", "source_rows",
                    "source_columns", "workbook_rows", "workbook_columns", "note"]

SHEET_ORDER: tuple[str, ...] = (
    tuple(t.table_name for t in SOURCE_TABLES) + tuple(d[0] for d in DIMENSIONS) + (MANIFEST_TABLE,)
)


# --------------------------------------------------------------------------------------- reading sources
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_csv_text(path: Path) -> tuple[list[str], list[list[str]]]:
    """Read a CSV as raw text: header and rows, in file order, nothing converted."""
    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    if not rows:
        raise ValueError(f"{path} is empty")
    header, body = rows[0], rows[1:]
    for number, row in enumerate(body, start=2):
        if len(row) != len(header):
            raise ValueError(f"{path} line {number}: {len(row)} fields, header has {len(header)}")
    if len(set(header)) != len(header):
        raise ValueError(f"{path}: duplicate column names")
    return header, body


def significant_digits(text: str) -> int:
    digits = text.lstrip("-").replace(".", "").lstrip("0")
    return len(digits)


def column_kind(values: list[str]) -> str:
    """Type a column from its non-blank raw values: int, decimal, date, bool or text."""
    present = [v for v in values if v != ""]
    if not present:
        return "text"
    if all(v in BOOL_VALUES for v in present):
        return "bool"
    if all(INT_RE.fullmatch(v) for v in present):
        return "int"
    if all(INT_RE.fullmatch(v) or DECIMAL_RE.fullmatch(v) for v in present):
        return "decimal"
    if all(DATE_RE.fullmatch(v) for v in present):
        try:
            for v in present:
                date.fromisoformat(v)
        except ValueError:
            return "text"
        return "date"
    return "text"


def decimal_places(values: list[str]) -> int:
    return max((len(v.split(".", 1)[1]) for v in values if "." in v), default=0)


def convert(value: str, kind: str):
    """Convert one raw CSV value for writing. A blank becomes an empty cell (None), never 0."""
    if value == "":
        return None
    if kind == "int":
        return int(value)
    if kind == "decimal":
        return float(value)
    if kind == "date":
        return datetime.combine(date.fromisoformat(value), datetime.min.time())
    if kind == "bool":
        return value == "True"
    return value


def number_format(kind: str, places: int) -> str:
    if kind == "int":
        return "0"
    if kind == "decimal":
        return "0." + "0" * places if places else "0"
    if kind == "date":
        return "yyyy-mm-dd"
    if kind == "text":
        return "@"
    return "General"


# --------------------------------------------------------------------------------------- building tables
@dataclass
class TableData:
    name: str
    header: list[str]
    rows: list[list]          # converted values, ready to write
    formats: list[str]        # one Excel number format per column
    manifest_row: list


def load_source_table(spec: SourceTable, source_root: Path) -> tuple[TableData, list[str], list[list[str]]]:
    path = source_root / spec.source_file
    header, body = read_csv_text(path)
    kinds, formats = [], []
    for index, column in enumerate(header):
        values = [row[index] for row in body]
        kind = column_kind(values)
        if kind in ("int", "decimal"):
            too_long = [v for v in values if v and significant_digits(v) > MAX_SIGNIFICANT_DIGITS]
            if too_long:
                raise ValueError(f"{spec.source_file}.{column}: more than {MAX_SIGNIFICANT_DIGITS} "
                                 f"significant digits ({too_long[0]}); Excel would lose precision")
        kinds.append(kind)
        formats.append(number_format(kind, decimal_places(values)))
    rows = [[convert(value, kind) for value, kind in zip(row, kinds)] for row in body]

    out_header = list(header)
    if spec.table_name == SORT_COLUMN_TABLE:
        if SORT_COLUMN in header:
            raise ValueError(f"{spec.source_file} already has a {SORT_COLUMN} column")
        out_header.append(SORT_COLUMN)
        formats.append("0")
        rows = [row + [position] for position, row in enumerate(rows, start=1)]

    manifest_row = [spec.table_name, spec.table_type, spec.source_file, sha256_file(path), len(body),
                    len(header), len(rows), len(out_header), spec.note]
    return TableData(spec.table_name, out_header, rows, formats, manifest_row), header, body


def build_dimension(name: str, source: SourceTable, header: list[str], body: list[list[str]],
                    key: str, label: str, source_root: Path) -> TableData:
    key_i, label_i = header.index(key), header.index(label)
    pairs = [(row[key_i], row[label_i]) for row in body]
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys) or any(k == "" for k in keys):
        raise ValueError(f"{name}: {key} in {source.source_file} is not unique and non-blank")
    note = (f"Lookup table: {key} and {label} of {source.source_file}, in source row order; "
            f"derived for Power BI relationships; " + SYNTHETIC_NOTE)
    manifest_row = [name, "derived_dimension", source.source_file,
                    sha256_file(source_root / source.source_file), len(body), len(header), len(pairs), 2, note]
    return TableData(name, [key, label], [list(p) for p in pairs], ["@", "@"], manifest_row)


def collect_tables(source_root: Path = PROJECT_ROOT) -> list[TableData]:
    """Load every source table, the lookup tables and the manifest, in workbook sheet order."""
    tables: list[TableData] = []
    raw: dict[str, tuple[list[str], list[list[str]]]] = {}
    specs = {spec.table_name: spec for spec in SOURCE_TABLES}
    for spec in SOURCE_TABLES:
        table, header, body = load_source_table(spec, source_root)
        tables.append(table)
        raw[spec.table_name] = (header, body)
    for name, source_name, key, label in DIMENSIONS:
        header, body = raw[source_name]
        tables.append(build_dimension(name, specs[source_name], header, body, key, label, source_root))
    manifest_rows = [table.manifest_row for table in tables]
    manifest_formats = ["@", "@", "@", "@", "0", "0", "0", "0", "@"]
    tables.append(TableData(MANIFEST_TABLE, list(MANIFEST_COLUMNS), manifest_rows, manifest_formats, []))
    names = [table.name for table in tables]
    if tuple(names) != SHEET_ORDER:
        raise AssertionError(f"unexpected table order: {names}")
    for name in names:
        if len(name) > MAX_SHEET_NAME:
            raise ValueError(f"sheet name {name!r} is longer than {MAX_SHEET_NAME} characters")
    return tables


# --------------------------------------------------------------------------------------- writing
def check_output_path(output_path: Path, project_root: Path = PROJECT_ROOT) -> Path:
    """Refuse to write anywhere in the project except powerbi/, and anything but an .xlsx file.

    Paths outside the project (for example a test's temporary folder) are allowed.
    """
    resolved = Path(output_path).resolve()
    if resolved.suffix.lower() != ".xlsx":
        raise ValueError(f"refusing to write {resolved}: the output must be an .xlsx file")
    root = Path(project_root).resolve()
    allowed = root / OUTPUT_DIR_NAME
    if resolved.is_relative_to(root) and resolved.parent != allowed:
        raise PermissionError(f"refusing to write {resolved}: inside the project only {allowed}/ is allowed")
    return resolved


def write_sheet(workbook: Workbook, table: TableData) -> None:
    sheet = workbook.create_sheet(title=table.name)
    sheet.append(table.header)
    for row in table.rows:
        sheet.append(row)
    for col_index, fmt in enumerate(table.formats, start=1):
        for row_index in range(2, len(table.rows) + 2):
            sheet.cell(row=row_index, column=col_index).number_format = fmt
        width = max(len(table.header[col_index - 1]) + 2, 10)
        sheet.column_dimensions[get_column_letter(col_index)].width = min(width, 45)
    sheet.freeze_panes = "A2"
    ref = f"A1:{get_column_letter(len(table.header))}{len(table.rows) + 1}"
    excel_table = Table(displayName=table.name, ref=ref)
    excel_table.tableStyleInfo = TableStyleInfo(name="TableStyleLight9", showRowStripes=True)
    sheet.add_table(excel_table)


def normalise_zip(path: Path) -> None:
    """Rewrite the .xlsx zip with fixed entry dates and order, so identical content gives identical bytes."""
    with zipfile.ZipFile(path) as source:
        entries = [(info.filename, source.read(info.filename)) for info in source.infolist()]
    fixed = FIXED_TIMESTAMP.timetuple()[:6]
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for name, data in entries:
            if name == "docProps/core.xml":
                # openpyxl stamps the save time into dcterms:modified; replace it with the fixed date.
                stamp = FIXED_TIMESTAMP.strftime("%Y-%m-%dT%H:%M:%SZ").encode()
                data = re.sub(rb"(<dcterms:modified[^>]*>)[^<]*(</dcterms:modified>)",
                              rb"\g<1>" + stamp + rb"\g<2>", data)
            info = zipfile.ZipInfo(name, date_time=fixed)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            target.writestr(info, data)


def source_hashes(source_root: Path) -> dict[str, str]:
    return {spec.source_file: sha256_file(source_root / spec.source_file) for spec in SOURCE_TABLES}


def build_workbook(output_path: Path = DEFAULT_OUTPUT, source_root: Path = PROJECT_ROOT,
                   project_root: Path = PROJECT_ROOT) -> Path:
    """Build the workbook. It is written to a temporary file and moved into place only when complete."""
    output = check_output_path(output_path, project_root)
    source_root = Path(source_root).resolve()
    before = source_hashes(source_root)
    tables = collect_tables(source_root)

    workbook = Workbook()
    workbook.remove(workbook.active)
    for table in tables:
        write_sheet(workbook, table)
    props = workbook.properties
    props.creator = "MedInsight Analytics - src/powerbi/build_workbook.py"
    props.lastModifiedBy = props.creator
    props.title = "MedInsight Analytics - Power BI source workbook (SYNTHETIC data)"
    props.description = SYNTHETIC_NOTE
    props.created = FIXED_TIMESTAMP
    props.modified = FIXED_TIMESTAMP

    output.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(suffix=".xlsx", dir=output.parent, prefix=".tmp_build_")
    os.close(handle)
    temp_path = Path(temp_name)
    try:
        workbook.save(temp_path)
        normalise_zip(temp_path)
        if source_hashes(source_root) != before:
            raise RuntimeError("a source file changed during the build; nothing was published")
        os.chmod(temp_path, 0o644)  # mkstemp creates 0600; give the workbook normal file permissions
        os.replace(temp_path, output)
    finally:
        if temp_path.exists():
            temp_path.unlink()
    return output


def main() -> int:
    output = build_workbook()
    print(f"Wrote {output.relative_to(PROJECT_ROOT)} ({len(SHEET_ORDER)} tables). "
          f"Run src/powerbi/validate_workbook.py to check it against the source CSVs.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
