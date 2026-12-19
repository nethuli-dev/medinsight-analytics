"""Module 7 - SQL Business Analytics: build the star schema in an in-memory DuckDB database and run the
data-quality checks.

Run from the project root:
    python src/sql_analytics.py              # build, check and publish reports/sql/
    python src/sql_analytics.py --no-export  # build and check only; writes nothing

What it does, in order:
  1. Verifies every committed synthetic CSV against data/raw/synthetic/SHA256SUMS.
  2. Opens an in-memory DuckDB database (no .duckdb file is ever created) that can read only the
     synthetic folder: external access is disabled except for that folder, and the setting is locked.
     data/raw/real/ (the separate Brazil Kaggle dataset) and data/processed/ cannot be read.
  3. Creates the staging views (sql/01_schema/01_staging.sql) and checks that every view's columns equal
     its CSV header.
  4. Runs the source checks (sql/02_quality/01_source_checks.sql) BEFORE any dimension or fact table is
     built, so a source problem is reported by its check name rather than as a key-constraint error.
     Any violation stops the run.
  5. Builds the dimensions and facts (sql/01_schema/02_dimensions.sql, 03_facts.sql) and runs the model
     checks (sql/02_quality/02_model_checks.sql). Any violation stops the run.
  6. Runs the analysis queries (sql/03_analysis/01_ ... 08_*.sql). Each creates one or more views named
     analysis_<name>; each view becomes reports/sql/<name>.csv. Numbers must be DECIMAL or integer (no
     floating-point values), so the CSV files are byte-identical on every run.
  7. Re-hashes the source files and confirms they are unchanged.
  8. Publishes the results: every file is written to a temporary folder first and moved into
     reports/sql/ only after the whole run has succeeded, so a failed run never leaves partial outputs.

All data is SYNTHETIC (a simulated Sri Lankan private hospital network). Results describe the
simulation, not a real hospital.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import shutil
import sys
import tempfile
from datetime import date, time
from decimal import Decimal
from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw" / "synthetic"
SQL_DIR = PROJECT_ROOT / "sql"
REPORT_DIR = PROJECT_ROOT / "reports" / "sql"

STAGING_FILE = "01_schema/01_staging.sql"
SOURCE_CHECKS_FILE = "02_quality/01_source_checks.sql"
MODEL_FILES = ["01_schema/02_dimensions.sql", "01_schema/03_facts.sql"]
MODEL_CHECKS_FILE = "02_quality/02_model_checks.sql"
ANALYSIS_FILES = ["03_analysis/01_overall_kpis.sql", "03_analysis/02_branch_performance.sql",
                  "03_analysis/03_department_performance.sql", "03_analysis/04_doctor_utilisation.sql",
                  "03_analysis/05_no_show_analysis.sql", "03_analysis/06_lead_time_analysis.sql",
                  "03_analysis/07_revenue_analysis.sql", "03_analysis/08_monthly_trends.sql"]
ANALYSIS_PREFIX = "analysis_"

# The nine source tables and their staging views.
SOURCE_TABLES = ["branches", "departments", "patients", "doctors", "doctor_schedules", "appointments",
                 "payments", "satisfaction", "capacity_audit"]
MODEL_TABLES = ["dim_date", "dim_branch", "dim_department", "dim_doctor", "dim_patient",
                "fact_appointment", "fact_payment", "fact_satisfaction", "fact_schedule_slot"]

DQ_REPORT = "data_quality_checks.csv"
SUMMARY_REPORT = "sql_run_summary.json"

_SUMS_LINE = re.compile(r"^([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9._-]*)$")


class DataQualityError(RuntimeError):
    """Raised when a source, schema or quality check fails. Nothing is published."""


# ------------------------------------------------------------------------------------------ source files
def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _hash_files(raw_dir: Path, names) -> dict[str, str]:
    """SHA-256 of each named file; a missing or unreadable file is a DataQualityError."""
    hashes = {}
    for name in sorted(names):
        try:
            hashes[name] = _sha256(raw_dir / name)
        except OSError as exc:
            raise DataQualityError(f"source file missing or unreadable: {raw_dir / name} ({exc.strerror})") from exc
    return hashes


def verify_sources(raw_dir: Path = RAW_DIR) -> dict[str, str]:
    """Check every file listed in SHA256SUMS against its hash; return {file name: sha256}.

    Every source CSV must be listed. Names must be plain files in raw_dir (no folders or '..').
    """
    sums_file = raw_dir / "SHA256SUMS"
    if not sums_file.is_file():
        raise DataQualityError(f"checksum file not found: {sums_file}")
    expected: dict[str, str] = {}
    for number, line in enumerate(sums_file.read_text(encoding="utf-8").splitlines(), start=1):
        match = _SUMS_LINE.match(line)
        if not match or match.group(2) in expected:
            raise DataQualityError(f"SHA256SUMS line {number} is malformed or repeated: {line!r}")
        expected[match.group(2)] = match.group(1)
    missing = [f"{t}.csv" for t in SOURCE_TABLES if f"{t}.csv" not in expected]
    if missing:
        raise DataQualityError(f"SHA256SUMS does not list: {missing}")
    actual = _hash_files(raw_dir, expected)
    changed = [name for name in expected if actual[name] != expected[name]]
    if changed:
        raise DataQualityError(f"source files do not match SHA256SUMS: {changed}")
    return actual


# ------------------------------------------------------------------------------------------------ DuckDB
def connect(raw_dir: Path = RAW_DIR) -> duckdb.DuckDBPyConnection:
    """In-memory connection that can read only raw_dir (the restriction validated in Step 7.1)."""
    folder = str(raw_dir.resolve())
    if "'" in folder:
        raise ValueError(f"unsupported character in data folder path: {folder}")
    con = duckdb.connect(":memory:")
    con.execute(f"SET allowed_directories = ['{folder}/']")
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
    con.execute("SET VARIABLE raw_dir = ?", [folder])  # bound parameter, read by the staging SQL
    return con


def run_sql_file(con: duckdb.DuckDBPyConnection, relative: str, sql_dir: Path = SQL_DIR) -> None:
    path = sql_dir / relative
    try:
        con.execute(path.read_text(encoding="utf-8"))
    except duckdb.ConstraintException as exc:
        raise DataQualityError(f"{relative}: a key constraint failed while building the tables: {exc}") from exc
    except duckdb.Error as exc:
        raise DataQualityError(f"{relative}: {type(exc).__name__}: {exc}") from exc


def check_staging_headers(con: duckdb.DuckDBPyConnection, raw_dir: Path) -> None:
    """read_csv maps columns by position, so each view's column names must equal the CSV header."""
    for table in SOURCE_TABLES:
        try:
            with open(raw_dir / f"{table}.csv", newline="", encoding="utf-8") as fh:
                header = next(csv.reader(fh), None)
        except OSError as exc:
            raise DataQualityError(f"source file missing or unreadable: {table}.csv ({exc.strerror})") from exc
        if header is None:
            raise DataQualityError(f"{table}.csv is empty")
        declared = [row[0] for row in con.execute(f"DESCRIBE stg_{table}").fetchall()]
        if declared != header:
            raise DataQualityError(f"stg_{table} columns {declared} do not match the CSV header {header}")


def row_counts(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    names = [f"stg_{t}" for t in SOURCE_TABLES] + MODEL_TABLES
    return {name: con.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in names}


def quality_checks(con: duckdb.DuckDBPyConnection, view: str) -> list[dict]:
    """Rows of a check view (dq_source_checks or dq_model_checks), ordered by check_id."""
    if view not in ("dq_source_checks", "dq_model_checks"):
        raise ValueError(f"unknown check view: {view}")
    rows = con.execute(f"SELECT check_id, layer, check_name, violations FROM {view} ORDER BY check_id").fetchall()
    return [{"check_id": cid, "layer": layer, "check_name": name, "violations": int(v), "passed": int(v) == 0}
            for cid, layer, name, v in rows]


def _raise_if_failed(checks: list[dict], stage: str) -> None:
    failed = [c for c in checks if not c["passed"]]
    if failed:
        lines = "\n".join(f"  {c['check_id']} {c['check_name']}: {c['violations']} violations" for c in failed)
        raise DataQualityError(f"{len(failed)} {stage} check(s) failed; nothing was published:\n{lines}")


def build(raw_dir: Path = RAW_DIR, sql_dir: Path = SQL_DIR) -> tuple[duckdb.DuckDBPyConnection, list[dict]]:
    """Staging views -> source checks -> dimensions and facts -> model-check view.

    Returns the open connection and the source-check results. The source checks run before any
    dimension or fact table exists, and a failure stops here. On any error the connection is closed
    before the error is raised.
    """
    con = connect(raw_dir)
    try:
        run_sql_file(con, STAGING_FILE, sql_dir)
        check_staging_headers(con, raw_dir)
        run_sql_file(con, SOURCE_CHECKS_FILE, sql_dir)
        source_checks = quality_checks(con, "dq_source_checks")
        _raise_if_failed(source_checks, "source")
        for relative in MODEL_FILES + [MODEL_CHECKS_FILE]:
            run_sql_file(con, relative, sql_dir)
    except BaseException:
        con.close()
        raise
    return con, source_checks


def _analysis_views(con: duckdb.DuckDBPyConnection) -> set[str]:
    rows = con.execute("SELECT view_name FROM duckdb_views() WHERE NOT internal AND starts_with(view_name, ?)",
                       [ANALYSIS_PREFIX]).fetchall()
    return {r[0] for r in rows}


def run_analyses(con: duckdb.DuckDBPyConnection, sql_dir: Path = SQL_DIR) -> list[dict]:
    """Run the analysis files in order; return [{view, file, columns, rows}] for every analysis_ view."""
    outputs = []
    for relative in ANALYSIS_FILES:
        before = _analysis_views(con)
        run_sql_file(con, relative, sql_dir)
        created = sorted(_analysis_views(con) - before)
        if not created:
            raise DataQualityError(f"{relative} did not create any {ANALYSIS_PREFIX}* view")
        for view in created:
            cursor = con.execute(f'SELECT * FROM "{view}"')
            columns = [d[0] for d in cursor.description]
            rows = cursor.fetchall()
            if not rows:
                raise DataQualityError(f"{view} returned no rows")
            for row in rows:
                for column, value in zip(columns, row):
                    if isinstance(value, float):
                        raise DataQualityError(f"{view}.{column} is a floating-point value; round it and cast it "
                                               "to DECIMAL so the output is reproducible")
            outputs.append({"view": view, "file": relative, "columns": columns, "rows": rows})
    return outputs


# ----------------------------------------------------------------------------------------------- outputs
def _format_value(value) -> str:
    if value is None:
        return ""
    if isinstance(value, Decimal):
        return format(value, "f")          # fixed-point text, never scientific notation
    if isinstance(value, (date, time)):
        return value.isoformat()
    return str(value)


def _write_table_csv(path: Path, columns: list[str], rows: list[tuple]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_format_value(v) for v in row])


def _write_dq_csv(path: Path, checks: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["check_id", "layer", "check_name", "violations", "passed"])
        for c in checks:
            writer.writerow([c["check_id"], c["layer"], c["check_name"], c["violations"], c["passed"]])


def publish(report_dir: Path, writers: dict) -> list[Path]:
    """Write every output into a temporary folder, then move the complete set into report_dir.

    writers maps a file name to a function that writes that file to a given path. If any writer
    fails, nothing reaches report_dir. The temporary folder is always removed.
    """
    report_dir = report_dir.resolve()
    if report_dir == RAW_DIR.resolve() or RAW_DIR.resolve().parent in [report_dir, *report_dir.parents]:
        raise ValueError(f"refusing to write outputs under data/raw/: {report_dir}")
    report_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".sql-export-", dir=report_dir.parent))
    try:
        for name, write in writers.items():
            write(staging / name)
        report_dir.mkdir(exist_ok=True)
        published = []
        for name in writers:
            target = report_dir / name
            (staging / name).replace(target)
            published.append(target)
        return published
    finally:
        shutil.rmtree(staging, ignore_errors=True)


# ------------------------------------------------------------------------------------------------ runner
def run(raw_dir: Path = RAW_DIR, report_dir: Path = REPORT_DIR, export: bool = True, verbose: bool = True,
        sql_dir: Path = SQL_DIR) -> dict:
    raw_dir = Path(raw_dir)
    hashes_before = verify_sources(raw_dir)
    con, source_checks = build(raw_dir, sql_dir)
    try:
        counts = row_counts(con)
        model_checks = quality_checks(con, "dq_model_checks")
        _raise_if_failed(model_checks, "model")
        analyses = run_analyses(con, sql_dir)   # only reached when every quality check has passed
    finally:
        con.close()
    checks = source_checks + model_checks
    failed = [c for c in checks if not c["passed"]]  # empty here; kept for the summary

    hashes_after = _hash_files(raw_dir, hashes_before)
    if hashes_after != hashes_before:
        raise DataQualityError("source files changed during the run; nothing was published")

    summary = {
        "module": "Module 7 - SQL Business Analytics",
        "data_note": "SYNTHETIC data (Module 1 simulation). Results do not describe a real hospital.",
        "duckdb_version": duckdb.__version__,
        "source_file_sha256": hashes_before,
        "row_counts": counts,
        "quality_checks": {"total": len(checks), "passed": len(checks) - len(failed), "failed": len(failed)},
        "analysis_outputs": {_output_name(a["view"]): len(a["rows"]) for a in analyses},
    }
    published = []
    if export:
        writers = {DQ_REPORT: lambda path: _write_dq_csv(path, checks)}
        for a in analyses:
            writers[_output_name(a["view"])] = (lambda path, a=a: _write_table_csv(path, a["columns"], a["rows"]))
        writers[SUMMARY_REPORT] = lambda path: path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        published = publish(Path(report_dir), writers)
    if verbose:
        print(f"DuckDB {duckdb.__version__}: {len(checks)}/{len(checks)} data-quality checks passed")
        for name, n in counts.items():
            print(f"  {name:22} {n:>9,}")
        for path in published:
            print(f"  wrote {path.relative_to(PROJECT_ROOT) if path.is_relative_to(PROJECT_ROOT) else path}")
    return {"row_counts": counts, "checks": checks, "source_file_sha256": hashes_before,
            "analyses": analyses, "published": [str(p) for p in published], "summary": summary}


def _output_name(view: str) -> str:
    return view[len(ANALYSIS_PREFIX):] + ".csv"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-export", action="store_true", help="build and check only; write nothing")
    args = parser.parse_args()
    try:
        run(export=not args.no_export)
    except DataQualityError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
