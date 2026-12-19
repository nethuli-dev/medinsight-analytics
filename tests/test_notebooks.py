"""Opt-in notebook tests: execute the Module 2-4 notebooks end to end in a temporary copy of the project.

    02_data_cleaning.ipynb                     -> data/processed/eda/, reports/figures/
    03_data_cleaning_feature_engineering.ipynb -> data/processed/module3/, docs/MODULE3_*.md, reports/figures/module3/
    04_noshow_prediction.ipynb                 -> models/noshow/, reports/noshow/ (needs notebook 03's output)

Run from the project root (approximately 3 minutes; notebook 04 retrains all 18 models):
    MEDINSIGHT_SLOW_TESTS=1 python -m unittest discover -s tests -p test_notebooks.py -v

Every notebook writes relative to its own project folder (the working folder's parent, or the location of the
copied src/ modules), so the temporary copy holds src/, the three notebooks and data/raw/synthetic/ only; no
processed data, models, reports or docs are copied, which also proves the notebooks do not depend on them.
A guard cell, added to the in-memory copy of each notebook (the notebook files are never modified), stops
execution unless the working folder and the imported src/ modules are inside the temporary copy.

Environment scope: the byte-identical comparisons below are expected under the project's locked environment
(Python 3.14 with requirements-lock.txt). Other platforms or library versions may produce legitimate differences.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from helpers import PROJECT_ROOT, sha256_file, slow_test

NOTEBOOKS = ["02_data_cleaning", "03_data_cleaning_feature_engineering", "04_noshow_prediction"]
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CELL_TIMEOUT_SECONDS = 1200
# Project folders the notebooks would write to (or read from) if they were not isolated. data/processed is
# local and untracked, but it is included so a stray write to the real project would still be detected.
PROTECTED = ["notebooks", "src", "data/raw", "data/processed", "docs", "models", "reports"]
# final_test_metrics.json fields produced by the training run (all except the joblib file hashes).
RUN_RESULT_FIELDS = ["selection", "selection_frozen_sha256", "validation_metrics", "test_metrics", "test_baselines"]

GUARD_CELL = '''\
# Test guard (added in memory by tests/test_notebooks.py): refuse to run outside the temporary project copy.
import sys as _sys
from pathlib import Path as _Path
_root = _Path({root!r}).resolve()
assert _Path.cwd().resolve() == _root / "notebooks", f"unexpected working folder: {{_Path.cwd()}}"
_sys.path.insert(0, str(_root / "src"))
import module3_pipeline as _m3, noshow_model as _nm
for _module in (_m3, _nm):
    assert _Path(_module.__file__).resolve().is_relative_to(_root), f"{{_module.__name__}} imported from outside the copy"
del _sys, _Path, _root, _m3, _nm, _module
'''


def folder_hashes(root: Path, folders) -> dict[str, str]:
    """SHA-256 of every file under the given folders (paths relative to root)."""
    hashes = {}
    for folder in folders:
        for path in sorted((root / folder).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                hashes[str(path.relative_to(root))] = sha256_file(path)
    return hashes


def tracked_pngs(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.glob("*.png"))


@slow_test("executes notebooks 02, 03 and 04 in a temporary project copy, approximately 3 minutes")
class TestModule2To4Notebooks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import nbformat
        from nbclient import NotebookClient

        cls.project_before = folder_hashes(PROJECT_ROOT, PROTECTED)
        cls._tmp = tempfile.TemporaryDirectory(prefix="medinsight-notebooks-")
        cls.addClassCleanup(cls._tmp.cleanup)  # registered first: removed even if a notebook fails
        cls.root = Path(cls._tmp.name)
        shutil.copytree(PROJECT_ROOT / "src", cls.root / "src", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(PROJECT_ROOT / "data" / "raw" / "synthetic", cls.root / "data" / "raw" / "synthetic")
        (cls.root / "notebooks").mkdir()
        for name in NOTEBOOKS:
            shutil.copy2(PROJECT_ROOT / "notebooks" / f"{name}.ipynb", cls.root / "notebooks")

        cls.errors: dict[str, str] = {}
        for name in NOTEBOOKS:
            if cls.errors:  # later notebooks depend on earlier outputs
                cls.errors[name] = "not run: an earlier notebook failed"
                continue
            nb = nbformat.read(cls.root / "notebooks" / f"{name}.ipynb", as_version=4)
            nb.cells.insert(0, nbformat.v4.new_code_cell(GUARD_CELL.format(root=str(cls.root))))
            client = NotebookClient(nb, kernel_name="python3", timeout=CELL_TIMEOUT_SECONDS,
                                    resources={"metadata": {"path": str(cls.root / "notebooks")}})
            try:
                client.execute()
            except Exception as exc:  # CellExecutionError, timeout or kernel failure
                cls.errors[name] = f"{type(exc).__name__}: {str(exc).strip()[-2000:]}"

    def require(self, name):
        if name in self.errors:
            self.fail(f"{name} did not complete: {self.errors[name]}")

    def assert_pngs(self, folder: Path, expected: list[str]):
        self.assertEqual(tracked_pngs(folder), expected)
        for name in expected:
            with self.subTest(figure=name):
                self.assertEqual((folder / name).read_bytes()[:8], PNG_SIGNATURE)

    # ------------------------------------------------------------------------------------- execution
    def test_every_notebook_runs_without_errors(self):
        for name in NOTEBOOKS:
            with self.subTest(notebook=name):
                self.assertNotIn(name, self.errors, self.errors.get(name))

    # --------------------------------------------------------------------------------- notebook 02
    def test_eda_tables_are_written_and_listed_in_the_manifest(self):
        self.require("02_data_cleaning")
        folder = self.root / "data" / "processed" / "eda"
        manifest = json.loads((folder / "eda_manifest.json").read_text())
        written = {p.name for p in folder.glob("*.csv")}
        self.assertEqual(len(written), 32)  # 31 manifest-listed tables + 12_key_findings.csv
        self.assertLessEqual(set(manifest["tables"]), written)
        # Known notebook behaviour: the manifest is written (cell 65) before the last table, 12_key_findings.csv,
        # is exported (cell 67), so that table is missing from the manifest. Tolerated, not required.
        self.assertLessEqual(written - set(manifest["tables"]), {"12_key_findings.csv"})
        self.assertIn("12_key_findings.csv", written)
        for name in written:
            with self.subTest(table=name):
                self.assertGreater((folder / name).stat().st_size, 0)
        with open(folder / "appointments_enriched.csv", encoding="utf-8") as f:
            self.assertEqual(sum(1 for _ in f) - 1, 100_000)  # one row per appointment

    def test_eda_figures_are_the_committed_set(self):
        self.require("02_data_cleaning")
        expected = tracked_pngs(PROJECT_ROOT / "reports" / "figures")
        self.assertEqual(len(expected), 18)
        self.assert_pngs(self.root / "reports" / "figures", expected)
        manifest = json.loads((self.root / "data" / "processed" / "eda" / "eda_manifest.json").read_text())
        self.assertEqual(sorted(manifest["figures"]), expected)

    # --------------------------------------------------------------------------------- notebook 03
    def test_module3_split_files_are_the_ones_the_committed_model_was_trained_on(self):
        self.require("03_data_cleaning_feature_engineering")
        folder = self.root / "data" / "processed" / "module3"
        self.assertEqual(len(list(folder.iterdir())), 9)
        recorded = json.loads((PROJECT_ROOT / "models" / "noshow" / "model_metadata.json").read_text())
        for name, digest in recorded["input_file_sha256"].items():
            with self.subTest(file=name):
                self.assertEqual(sha256_file(folder / name), digest)

    def test_module3_generated_docs_match_the_committed_docs(self):
        self.require("03_data_cleaning_feature_engineering")
        for name in ["MODULE3_DATA_DICTIONARY.md", "MODULE3_VALIDATION_REPORT.md"]:
            with self.subTest(doc=name):
                self.assertEqual(sha256_file(self.root / "docs" / name), sha256_file(PROJECT_ROOT / "docs" / name))

    def test_module3_figures_are_the_committed_set(self):
        self.require("03_data_cleaning_feature_engineering")
        expected = tracked_pngs(PROJECT_ROOT / "reports" / "figures" / "module3")
        self.assertEqual(len(expected), 4)
        self.assert_pngs(self.root / "reports" / "figures" / "module3", expected)

    # --------------------------------------------------------------------------------- notebook 04
    def test_module4_results_match_the_committed_results(self):
        self.require("04_noshow_prediction")
        fresh = json.loads((self.root / "reports" / "noshow" / "final_test_metrics.json").read_text())
        committed = json.loads((PROJECT_ROOT / "reports" / "noshow" / "final_test_metrics.json").read_text())
        for key in RUN_RESULT_FIELDS:
            with self.subTest(field=key):
                self.assertEqual(fresh[key], committed[key])

    def test_module4_report_tables_match_the_committed_reports(self):
        self.require("04_noshow_prediction")
        committed = sorted(p.name for p in (PROJECT_ROOT / "reports" / "noshow").iterdir()
                           if p.suffix in {".csv", ".json"} and p.name != "final_test_metrics.json")
        self.assertEqual(len(committed), 13)
        for name in committed:
            with self.subTest(report=name):
                self.assertEqual(sha256_file(self.root / "reports" / "noshow" / name),
                                 sha256_file(PROJECT_ROOT / "reports" / "noshow" / name))

    def test_module4_model_files_and_figures_are_written(self):
        self.require("04_noshow_prediction")
        model_dir = self.root / "models" / "noshow"
        self.assertEqual(sorted(p.name for p in model_dir.iterdir()),
                         ["model_metadata.json", "noshow_model.joblib", "preprocessor.joblib"])
        fresh = json.loads((model_dir / "model_metadata.json").read_text())
        committed = json.loads((PROJECT_ROOT / "models" / "noshow" / "model_metadata.json").read_text())
        for key in ["model_name", "threshold", "features", "selection_frozen_sha256", "input_file_sha256",
                    "trained_on", "validated_on", "tested_on"]:
            with self.subTest(metadata=key):
                self.assertEqual(fresh[key], committed[key])
        expected = tracked_pngs(PROJECT_ROOT / "reports" / "noshow" / "figures")
        self.assertEqual(len(expected), 10)
        self.assert_pngs(self.root / "reports" / "noshow" / "figures", expected)

    # ------------------------------------------------------------------------------------ isolation
    def test_project_files_are_unchanged(self):
        self.assertEqual(folder_hashes(PROJECT_ROOT, PROTECTED), self.project_before)


if __name__ == "__main__":
    unittest.main()
