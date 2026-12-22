"""Module 8: validate the Power BI source workbook cell by cell against its source CSV files.

Run from the project root:
    venv/bin/python src/powerbi/validate_workbook.py [path/to/workbook.xlsx]

Read-only: it opens the workbook and the CSVs and writes nothing. Exit code 0 means every check passed.

The checks do not reuse the build script's type detection. Each workbook cell is compared directly with
the raw CSV text of the same row and column:
- blank text            -> the cell must be empty (never 0 or "")
- "True" / "False"      -> the cell must be that boolean
- a whole number        -> the cell must be that exact integer
- a decimal number      -> the cell must be a number exactly equal to float(text), with no tolerance
- YYYY-MM-DD            -> the cell must be that date at midnight
- any other text        -> the cell must be that exact string (IDs such as BR01, labels such as 08:00)

Structure checks: sheet order, one Excel table per sheet named like the sheet, table range equal to the
data range, no stray cells, header names and column order, row count and row order, consistent value kinds
per column, display formats that keep the source decimal places, lookup-table coverage, the manifest's
hashes and sizes, the source_row_order column, and literal headline figures.
"""

from __future__ import annotations

import csv
import hashlib
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_workbook as bw  # noqa: E402  (table list and constants only; no type detection is reused)

NUMBER_RE = re.compile(r"-?\d+(\.\d+)?")
INTEGER_RE = re.compile(r"-?\d+")
LEADING_ZERO_RE = re.compile(r"-?0\d+(\.\d+)?")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
MAX_REPORTED = 20  # mismatches listed per table

# Literal headline figures (Module 7 docs and Module 5 docs). A change on either side is caught.
HEADLINES = {
    ("overall_kpis", "K01"): 100000.0,
    ("overall_kpis", "K05"): 86.89,
    ("overall_kpis", "K06"): 7.72,
    ("overall_kpis", "K08"): 8.16,
    ("overall_kpis", "K20"): 406020084.02,
    ("overall_kpis", "K21"): 381391850.91,
    ("overall_kpis", "K22"): 24628233.11,
    ("overall_kpis", "K23"): 93.93,
    ("overall_kpis", "K25"): 36040512.56,
}
SELECTED_MODEL = "roster_utilisation_4w"
SELECTED_TEST_NETWORK_WAPE_2DP = 3.32


@dataclass
class TableResult:
    name: str
    rows: int = 0
    columns: int = 0
    cells_compared: int = 0
    errors: list[str] = field(default_factory=list)
    mismatch_count: int = 0

    def error(self, message: str) -> None:
        self.mismatch_count += 1
        if len(self.errors) < MAX_REPORTED:
            self.errors.append(message)

    @property
    def passed(self) -> bool:
        return self.mismatch_count == 0


@dataclass
class ValidationReport:
    workbook: Path
    tables: list[TableResult] = field(default_factory=list)
    workbook_errors: list[str] = field(default_factory=list)
    checks_run: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.workbook_errors and all(t.passed for t in self.tables)

    @property
    def total_rows(self) -> int:
        return sum(t.rows for t in self.tables)

    @property
    def total_cells(self) -> int:
        return sum(t.cells_compared for t in self.tables)

    def all_errors(self) -> list[str]:
        out = list(self.workbook_errors)
        for table in self.tables:
            out.extend(f"{table.name}: {message}" for message in table.errors)
        return out


# --------------------------------------------------------------------------------------- helpers
def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_source(path: Path) -> tuple[list[str], list[list[str]]]:
    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    return rows[0], rows[1:]


def value_kind(value) -> str:
    if value is None:
        return "blank"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, datetime):
        return "date"
    if isinstance(value, str):
        return "text"
    return type(value).__name__


def cell_matches(source_text: str, value) -> str | None:
    """None if the workbook value faithfully represents the CSV text, else a reason."""
    if source_text == "":
        return None if value is None else f"source is blank but workbook has {value!r}"
    if value is None:
        return f"source is {source_text!r} but workbook cell is blank"
    if source_text in ("True", "False"):
        if isinstance(value, bool) and value == (source_text == "True"):
            return None
        return f"expected boolean {source_text}, found {value!r}"
    if LEADING_ZERO_RE.fullmatch(source_text):
        # A code with leading zeros (for example "007") must stay text, or the zeros are lost.
        return None if value == source_text else f"code {source_text!r} must be stored as text, found {value!r}"
    if NUMBER_RE.fullmatch(source_text):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return f"expected number {source_text}, found {type(value).__name__} {value!r}"
        if INTEGER_RE.fullmatch(source_text):
            if Decimal(source_text) != Decimal(value) or (isinstance(value, float) and not value.is_integer()):
                return f"expected integer {source_text}, found {value!r}"
            return None
        if float(value) != float(source_text):
            return f"expected {source_text}, found {value!r} (difference {float(value) - float(source_text):.10g})"
        return None
    if DATE_RE.fullmatch(source_text):
        if isinstance(value, datetime) and value.time() == datetime.min.time() \
                and value.date() == date.fromisoformat(source_text):
            return None
        return f"expected date {source_text}, found {value!r}"
    if isinstance(value, str) and value == source_text:
        return None
    return f"expected text {source_text!r}, found {type(value).__name__} {value!r}"


def canonical_source(text: str):
    """A comparable form of a CSV value (used only to recognise reordered rows)."""
    if text == "":
        return None
    if text in ("True", "False"):
        return ("bool", text == "True")
    if NUMBER_RE.fullmatch(text) and not LEADING_ZERO_RE.fullmatch(text):
        return ("number", float(text))
    if DATE_RE.fullmatch(text):
        return ("date", text)
    return ("text", text)


def canonical_value(value):
    """The same comparable form for a workbook value."""
    if value is None:
        return None
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, (int, float)):
        return ("number", float(value))
    if isinstance(value, datetime):
        return ("date", value.date().isoformat())
    return ("text", value)


def source_places(values: list[str]) -> int:
    return max((len(v.split(".", 1)[1]) for v in values if "." in v and NUMBER_RE.fullmatch(v)), default=0)


def format_places(fmt: str) -> int | None:
    match = re.fullmatch(r"0(?:\.(0+))?", fmt)
    if not match:
        return None
    return len(match.group(1) or "")


# --------------------------------------------------------------------------------------- table checks
def check_structure(sheet, name: str, n_rows: int, n_cols: int, result: TableResult) -> None:
    tables = list(sheet.tables.values())
    if len(tables) != 1:
        result.error(f"expected exactly 1 Excel table on the sheet, found {len(tables)}")
        return
    table = tables[0]
    if table.displayName != name:
        result.error(f"Excel table is named {table.displayName!r}, expected {name!r}")
    expected_ref = f"A1:{get_column_letter(n_cols)}{n_rows + 1}"
    if table.ref != expected_ref:
        result.error(f"Excel table range is {table.ref}, expected {expected_ref}")
    if sheet.max_row != n_rows + 1 or sheet.max_column != n_cols:
        result.error(f"sheet data range is {sheet.max_row} rows x {sheet.max_column} columns, "
                     f"expected {n_rows + 1} x {n_cols} (stray or missing cells)")


def check_header(found: list, expected: list[str], result: TableResult) -> bool:
    if found == expected:
        return True
    if sorted(map(str, found)) == sorted(expected):
        result.error(f"column order changed: found {found}, expected {expected}")
    else:
        missing = [c for c in expected if c not in found]
        extra = [c for c in found if c not in expected]
        result.error(f"columns differ: missing {missing}, unexpected {extra}")
    return False


def check_rows(values: list[list], source_rows: list[list[str]], header: list[str], sheet,
               result: TableResult) -> None:
    if len(values) != len(source_rows):
        result.error(f"row count {len(values)}, source has {len(source_rows)}")
    # Row order (checked first, so the message is never crowded out by the cell mismatches it causes):
    # if the rows are the same multiset but in a different sequence, say so explicitly.
    source_keys = [tuple(canonical_source(text) for text in row) for row in source_rows]
    workbook_keys = [tuple(canonical_value(value) for value in row) for row in values]
    if workbook_keys != source_keys and Counter(workbook_keys) == Counter(source_keys):
        result.error("row order differs from the source CSV (same rows, different order)")
    n = min(len(values), len(source_rows))
    for r in range(n):
        for c, column in enumerate(header):
            result.cells_compared += 1
            reason = cell_matches(source_rows[r][c], values[r][c])
            if reason:
                result.error(f"row {r + 1} ({get_column_letter(c + 1)}{r + 2}) column {column}: {reason}")
    # Each column holds one kind of value, so Power BI types it consistently.
    for c, column in enumerate(header):
        kinds = {value_kind(row[c]) for row in values} - {"blank"}
        if len(kinds) > 1:
            result.error(f"column {column} mixes value kinds {sorted(kinds)}")
        # Display format keeps the source's decimal places.
        places = source_places([row[c] for row in source_rows])
        if kinds == {"number"} and places:
            fmt = sheet.cell(row=2, column=c + 1).number_format
            if format_places(fmt) != places:
                result.error(f"column {column}: display format {fmt!r} does not show {places} decimal places")


def check_source_table(workbook, spec: bw.SourceTable, source_root: Path) -> TableResult:
    result = TableResult(spec.table_name)
    if spec.table_name not in workbook.sheetnames:
        result.error("sheet missing")
        return result
    sheet = workbook[spec.table_name]
    header, source_rows = read_source(source_root / spec.source_file)
    expected_header = header + ([bw.SORT_COLUMN] if spec.table_name == bw.SORT_COLUMN_TABLE else [])
    data = [list(row) for row in sheet.iter_rows(values_only=True)]
    found_header, values = (data[0] if data else []), data[1:]
    result.rows, result.columns = len(values), len(found_header)
    check_structure(sheet, spec.table_name, len(source_rows), len(expected_header), result)
    if not check_header(list(found_header), expected_header, result):
        return result
    original = [row[:len(header)] for row in values]
    check_rows(original, source_rows, header, sheet, result)
    if spec.table_name == bw.SORT_COLUMN_TABLE:
        order = [row[len(header)] for row in values]
        result.cells_compared += len(order)
        if order != list(range(1, len(source_rows) + 1)) or not all(type(v) is int for v in order):
            result.error(f"{bw.SORT_COLUMN} must be the integers 1..{len(source_rows)} in source row order")
    return result


def check_dimension(workbook, name: str, source_name: str, key: str, label: str,
                    source_root: Path) -> TableResult:
    result = TableResult(name)
    spec = next(s for s in bw.SOURCE_TABLES if s.table_name == source_name)
    header, source_rows = read_source(source_root / spec.source_file)
    expected = [[row[header.index(key)], row[header.index(label)]] for row in source_rows]
    sheet = workbook[name]
    data = [list(row) for row in sheet.iter_rows(values_only=True)]
    result.rows, result.columns = len(data) - 1, len(data[0])
    check_structure(sheet, name, len(expected), 2, result)
    if check_header(data[0], [key, label], result):
        check_rows(data[1:], expected, [key, label], sheet, result)
    keys = [row[0] for row in data[1:]]
    if len(set(keys)) != len(keys):
        result.error(f"duplicate {key} values")
    return result


def check_references(workbook, result: TableResult) -> None:
    """Every branch and department used anywhere exists in the lookup tables, with the same name."""
    lookups = {}
    for name, _, key, label in bw.DIMENSIONS:
        rows = [row[:2] for row in workbook[name].iter_rows(min_row=2, values_only=True) if row[0] is not None]
        lookups[key] = {k: v for k, v in rows}
        lookups[label] = set(lookups[key].values())
    for sheet_name in workbook.sheetnames:
        sheet = workbook[sheet_name]
        header = [c.value for c in sheet[1]]
        for _, _, key, label in bw.DIMENSIONS:
            if key in header and not sheet_name.startswith("dim_"):
                ki = header.index(key)
                li = header.index(label) if label in header else None
                for row in sheet.iter_rows(min_row=2, values_only=True):
                    result.cells_compared += 1
                    if row[ki] not in lookups[key]:
                        result.error(f"{sheet_name}.{key} value {row[ki]!r} is not in the lookup table")
                    elif li is not None and lookups[key][row[ki]] != row[li]:
                        result.error(f"{sheet_name}: {row[ki]} is named {row[li]!r}, lookup says "
                                     f"{lookups[key][row[ki]]!r}")
    for sheet_name, dim_col, mapping in (("no_show_by_factor", "factor", {"Branch": "branch_name",
                                                                           "Department": "department_name"}),
                                         ("revenue_breakdown", "dimension", {"Branch": "branch_name",
                                                                             "Department": "department_name"})):
        sheet = workbook[sheet_name]
        header = [c.value for c in sheet[1]]
        for row in sheet.iter_rows(min_row=2, values_only=True):
            group = row[header.index(dim_col)]
            if group in mapping:
                result.cells_compared += 1
                if row[header.index("category")] not in lookups[mapping[group]]:
                    result.error(f"{sheet_name}: {group} category {row[header.index('category')]!r} "
                                 f"is not in the lookup table")
    series_ok = set(lookups["branch_id"]) | set(lookups["department_id"]) | {"ALL"} | {
        f"{b}|{d}" for b in lookups["branch_id"] for d in lookups["department_id"]}
    for sheet_name in ("fc_metrics_by_series_test", "fc_example_origin_20251224", "fc_forecasts_selected_test"):
        sheet = workbook[sheet_name]
        si = [c.value for c in sheet[1]].index("series_id")
        found = {row[si] for row in sheet.iter_rows(min_row=2, values_only=True)}
        result.cells_compared += len(found)
        if found - series_ok:
            result.error(f"{sheet_name}: unknown series_id values {sorted(found - series_ok)[:5]}")


def check_manifest(workbook, source_root: Path) -> TableResult:
    result = TableResult(bw.MANIFEST_TABLE)
    sheet = workbook[bw.MANIFEST_TABLE]
    data = [list(row) for row in sheet.iter_rows(values_only=True)]
    expected_tables = [n for n in bw.SHEET_ORDER if n != bw.MANIFEST_TABLE]
    result.rows, result.columns = len(data) - 1, len(data[0])
    check_structure(sheet, bw.MANIFEST_TABLE, len(expected_tables), len(bw.MANIFEST_COLUMNS), result)
    if not check_header(data[0], bw.MANIFEST_COLUMNS, result):
        return result
    rows = {row[0]: dict(zip(bw.MANIFEST_COLUMNS, row)) for row in data[1:]}
    if [row[0] for row in data[1:]] != expected_tables:
        result.error(f"manifest tables {[row[0] for row in data[1:]]} differ from {expected_tables}")
    for name in expected_tables:
        entry = rows.get(name)
        if entry is None:
            continue
        source = source_root / entry["source_file"]
        result.cells_compared += len(bw.MANIFEST_COLUMNS)
        if not source.is_file():
            result.error(f"{name}: source file {entry['source_file']} not found")
            continue
        if entry["source_sha256"] != sha256_file(source):
            result.error(f"{name}: {entry['source_file']} has changed since the workbook was built (SHA-256)")
        header, body = read_source(source)
        if (entry["source_rows"], entry["source_columns"]) != (len(body), len(header)):
            result.error(f"{name}: manifest source size {entry['source_rows']}x{entry['source_columns']}, "
                         f"file is {len(body)}x{len(header)}")
        sheet_rows = workbook[name].max_row - 1
        sheet_cols = workbook[name].max_column
        if (entry["workbook_rows"], entry["workbook_columns"]) != (sheet_rows, sheet_cols):
            result.error(f"{name}: manifest workbook size differs from the sheet ({sheet_rows}x{sheet_cols})")
        if "SYNTHETIC" not in (entry["note"] or ""):
            result.error(f"{name}: note does not label the data as SYNTHETIC")
        if name.startswith("fc_") and "not a future forecast" not in entry["note"]:
            result.error(f"{name}: note does not say it is a backtest, not a future forecast")
    return result


def check_headlines(workbook, result: TableResult) -> None:
    kpis = {row[0]: row[2] for row in workbook["overall_kpis"].iter_rows(min_row=2, values_only=True)}
    for (_, kpi_id), expected in HEADLINES.items():
        result.cells_compared += 1
        if kpis.get(kpi_id) != expected:
            result.error(f"headline {kpi_id} is {kpis.get(kpi_id)!r}, expected {expected}")
    branch = workbook["branch_performance"]
    header = [c.value for c in branch[1]]
    total = sum(row[header.index("bookings")] for row in branch.iter_rows(min_row=2, values_only=True))
    result.cells_compared += 1
    if total != 100000:
        result.error(f"branch bookings add up to {total}, expected 100000")
    fc = workbook["fc_model_comparison_test"]
    header = [c.value for c in fc[1]]
    wape = {row[0]: row[header.index("network_wape_pct")] for row in fc.iter_rows(min_row=2, values_only=True)}
    result.cells_compared += 1
    if round(wape.get(SELECTED_MODEL, -1), 2) != SELECTED_TEST_NETWORK_WAPE_2DP:
        result.error(f"selected model test network WAPE is {wape.get(SELECTED_MODEL)!r}, "
                     f"expected {SELECTED_TEST_NETWORK_WAPE_2DP}% (2 dp)")


# --------------------------------------------------------------------------------------- entry points
def validate_workbook(workbook_path: Path = bw.DEFAULT_OUTPUT,
                      source_root: Path = bw.PROJECT_ROOT) -> ValidationReport:
    workbook_path, source_root = Path(workbook_path), Path(source_root)
    report = ValidationReport(workbook_path)
    if not workbook_path.is_file():
        report.workbook_errors.append(f"workbook not found: {workbook_path}")
        return report
    workbook = load_workbook(workbook_path)  # not read-only: Excel tables are only visible this way
    if tuple(workbook.sheetnames) != bw.SHEET_ORDER:
        report.workbook_errors.append(f"sheets {workbook.sheetnames} differ from {list(bw.SHEET_ORDER)}")
    long_names = [n for n in workbook.sheetnames if len(n) > bw.MAX_SHEET_NAME]
    if long_names:
        report.workbook_errors.append(f"sheet names over {bw.MAX_SHEET_NAME} characters: {long_names}")
    for spec in bw.SOURCE_TABLES:
        report.tables.append(check_source_table(workbook, spec, source_root))
    report.checks_run.append("source tables: structure, header and column order, row count and order, every cell")
    missing = [n for n in bw.SHEET_ORDER if n not in workbook.sheetnames]
    if missing:
        report.workbook_errors.append(f"missing sheets: {missing}")
        return report
    for name, source_name, key, label in bw.DIMENSIONS:
        report.tables.append(check_dimension(workbook, name, source_name, key, label, source_root))
    report.checks_run.append("lookup tables: equal to the source key/name columns, unique keys")
    report.tables.append(check_manifest(workbook, source_root))
    report.checks_run.append("manifest: hashes, sizes, SYNTHETIC and backtest labels")
    integrity = TableResult("cross-table checks")
    check_references(workbook, integrity)
    check_headlines(workbook, integrity)
    report.tables.append(integrity)
    report.checks_run.append("references to the lookup tables; literal headline figures")
    return report


def print_report(report: ValidationReport) -> None:
    print(f"Workbook: {report.workbook}")
    print(f"{'table':34} {'rows':>7} {'cols':>5} {'cells':>9}  result")
    for table in report.tables:
        status = "PASS" if table.passed else f"FAIL ({table.mismatch_count})"
        print(f"{table.name:34} {table.rows:>7} {table.columns:>5} {table.cells_compared:>9}  {status}")
    print(f"Total: {len(report.tables)} checks, {report.total_rows:,} data rows, "
          f"{report.total_cells:,} cells/values compared")
    for message in report.all_errors():
        print(f"  ERROR {message}")
    print("RESULT:", "PASS - every check passed" if report.passed else "FAIL")


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else bw.DEFAULT_OUTPUT
    report = validate_workbook(path)
    print_report(report)
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
