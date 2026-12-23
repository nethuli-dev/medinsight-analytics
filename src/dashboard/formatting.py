"""Display formatting for the executive dashboard. Formatting only: no analytical calculation.

Conventions carried over from the SQL outputs and the Power BI report:
- Percentages are stored on a 0-100 scale (7.72 means 7.72 %). They are never multiplied by 100.
- Rates are never added up or averaged across rows. A combined rate must be recomputed from its
  counts, which is what ``pooled_rate_pct`` does.
- A missing value is shown as an em dash, never as zero.
- Unknown units raise an error instead of being guessed.
"""

from __future__ import annotations

import math
import numbers
from collections.abc import Sequence

MISSING = "\u2014"  # em dash, shown for a missing value

# Units used in reports/sql/overall_kpis.csv, with the decimals the source stores
# (whole counts and whole day totals are shown without decimals).
KPI_UNITS = {"count": 0, "%": 2, "LKR": 2, "days": 2, "minutes": 2, "score 1-5": 2}


def _number(value) -> float | None:
    """Return value as a float, None if it is missing. Text and booleans are rejected."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise TypeError(f"expected a number, got {type(value).__name__}: {value!r}")
    number = float(value)
    if math.isnan(number):
        return None
    if math.isinf(number):
        raise ValueError("infinite values cannot be displayed")
    return number


def _fixed(number: float, decimals: int) -> str:
    text = f"{number:,.{decimals}f}"
    # Avoid "-0.0" when a tiny negative value rounds to zero.
    return text[1:] if text.startswith("-") and float(text[1:].replace(",", "")) == 0 else text


def format_number(value, decimals: int = 0) -> str:
    """Thousands separators: 100000 -> '100,000'."""
    number = _number(value)
    return MISSING if number is None else _fixed(number, decimals)


def format_pct(value, decimals: int = 1) -> str:
    """A 0-100 percentage: 7.72 -> '7.7%'. The value is not rescaled."""
    number = _number(value)
    return MISSING if number is None else f"{_fixed(number, decimals)}%"


def format_pp(value, decimals: int = 1) -> str:
    """A difference in percentage points, always signed: 0.5 -> '+0.5 pp'."""
    number = _number(value)
    if number is None:
        return MISSING
    text = _fixed(number, decimals)
    return f"{text if text.startswith('-') or float(text.replace(',', '')) == 0 else '+' + text} pp"


_SCALES = ((1e9, "B"), (1e6, "M"), (1e3, "K"))


def format_lkr(value, decimals: int = 0, compact: bool = False) -> str:
    """Sri Lankan rupees. Full: 'LKR 406,020,084'. Compact: 'LKR 406.0 M' (one decimal by default)."""
    number = _number(value)
    if number is None:
        return MISSING
    if compact:
        for size, suffix in _SCALES:
            if abs(number) >= size:
                places = decimals if decimals else 1
                return f"LKR {_fixed(number / size, places)} {suffix}"
    return f"LKR {_fixed(number, decimals)}"


def format_kpi(value, unit: str, compact: bool = False) -> str:
    """Format a value from overall_kpis.csv by its stored unit, keeping the source precision."""
    if unit not in KPI_UNITS:
        raise ValueError(f"unknown KPI unit {unit!r}; known units: {sorted(KPI_UNITS)}")
    decimals = KPI_UNITS[unit]
    number = _number(value)
    if number is None:
        return MISSING
    if unit in ("count", "days"):
        # Whole counts and day totals show no decimals; a stored ratio such as 324.68 keeps its two.
        decimals = 0 if number.is_integer() else 2
    if unit == "count":
        return format_number(value, decimals)
    if unit == "%":
        return format_pct(value, decimals)
    if unit == "LKR":
        return format_lkr(value, compact=True) if compact else format_lkr(value, decimals)
    if unit == "score 1-5":
        return f"{_fixed(number, decimals)} / 5"
    return f"{_fixed(number, decimals)} {'min' if unit == 'minutes' else 'days'}"


def pooled_rate_pct(numerators: Sequence, denominators: Sequence) -> float:
    """Combine rates correctly: sum of numerators / sum of denominators x 100.

    Use this instead of averaging percentages: the mean of row rates weights every row equally and
    gives the wrong network figure when rows differ in size.
    """
    if len(numerators) != len(denominators) or not numerators:
        raise ValueError("numerators and denominators must be non-empty and the same length")
    top = [_number(n) for n in numerators]
    bottom = [_number(d) for d in denominators]
    if any(v is None for v in top + bottom):
        raise ValueError("cannot pool rates when a count is missing")
    if any(v < 0 for v in top + bottom):
        raise ValueError("counts cannot be negative")
    total = sum(bottom)
    if total == 0:
        raise ZeroDivisionError("the denominators add up to zero")
    return sum(top) / total * 100
