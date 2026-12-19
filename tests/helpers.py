"""Shared helpers for the MedInsight Analytics test suite (standard library only).

- Project paths, with `src/` added to the import path.
- SHA-256 helpers for checksum tests.
- The MEDINSIGHT_SLOW_TESTS switch for slow, opt-in tests.
- A temporary copy of the synthetic data, so tests that change data never touch project files.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
SYNTHETIC_DIR = PROJECT_ROOT / "data" / "raw" / "synthetic"
REAL_DIR = PROJECT_ROOT / "data" / "raw" / "real"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

# ------------------------------------------------------------------ slow tests
# Only the exact value "1" (surrounding spaces ignored) enables slow tests.
# Unset, empty, "0", "true", "yes" and any other value leave them disabled.
# The variable is read once, when the tests are loaded.
SLOW_TESTS_ENV = "MEDINSIGHT_SLOW_TESTS"
SLOW_TESTS_ENABLED = os.environ.get(SLOW_TESTS_ENV, "").strip() == "1"


def slow_test(reason: str):
    """Skip a test (or test class) unless MEDINSIGHT_SLOW_TESTS=1 is set (only "1" enables it)."""
    return unittest.skipUnless(
        SLOW_TESTS_ENABLED, f"slow test skipped ({reason}); set {SLOW_TESTS_ENV}=1 to run it")


# ------------------------------------------------------------------- checksums
# A checksum entry names a plain file in the same folder: no folders, no "..", no absolute
# paths, no wildcards and no hidden (dot) files.
SAFE_FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_SUMS_LINE = re.compile(r"^([0-9a-f]{64})  (\S+)$")


def is_safe_filename(name: str) -> bool:
    return SAFE_FILENAME.fullmatch(name) is not None and Path(name).name == name


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def parse_sha256sums(path: Path) -> dict[str, str]:
    """Read a `shasum -a 256` file ('<hash>  <name>' per line) into {name: hash}.

    Raises ValueError on a malformed line, an unsafe file name or a repeated file name.
    """
    sums: dict[str, str] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        match = _SUMS_LINE.match(line)
        if not match:
            raise ValueError(f"{path.name} line {number} is not '<sha256>  <file>': {line!r}")
        digest, name = match.groups()
        if not is_safe_filename(name):
            raise ValueError(f"{path.name} line {number} names an unsafe path: {name!r}")
        if name in sums:
            raise ValueError(f"{path.name} lists {name} twice")
        sums[name] = digest
    return sums


# -------------------------------------------------------------- temporary data
def copy_synthetic_data(destination: Path, source: Path = SYNTHETIC_DIR) -> Path:
    """Copy the synthetic CSV/JSON files into `destination` (which must already exist) and return it."""
    for path in sorted(source.iterdir()):
        if path.is_file() and path.suffix in {".csv", ".json"}:
            shutil.copy2(path, destination / path.name)
    return destination


class TemporaryDirectoryMixin:
    """Gives a test class `self.make_temp_dir()`; every folder is deleted after its test."""

    def make_temp_dir(self) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix="medinsight-test-")
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)
