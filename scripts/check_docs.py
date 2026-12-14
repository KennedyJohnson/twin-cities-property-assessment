#!/usr/bin/env python3
"""Fail when the README backtest table disagrees with site/data/summary.json.

summary.json is written by the pipeline (pipeline/model.py -> build_site.py); the
README table is typed by hand. This compares them cell by cell so a monthly
refresh that moves a number is caught until the README matches. Stdlib only:

    python3 scripts/check_docs.py

Exit status 0 when every row matches, 1 with expected vs actual on drift.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
SUMMARY = ROOT / "site" / "data" / "summary.json"

# README column header -> (summary.json backtest field, format)
COLUMNS = [
    ("Sales tested", "test_sales", "count"),
    ("Model's typical error", "model_median_abs_pct_error", "pct"),
    ("City's typical error", "assessor_median_abs_pct_error", "pct"),
    ("In the 90% range", "interval_coverage", "pct"),
    ("In the 50% range", "likely_range_coverage", "pct"),
]


def cells(line):
    return [c.strip().strip("*") for c in line.strip().strip("|").split("|")]


def expected(field, kind, value):
    if kind == "count":
        return f"{value:,}"
    return f"{value * 100:.1f}%"


def main():
    backtest = json.loads(SUMMARY.read_text())["backtest"]
    text = README.read_text()
    problems = []

    rows = [line for line in text.splitlines() if line.strip().startswith("|")]
    header_at = next((i for i, line in enumerate(rows) if cells(line)[0] == "Assessment year"), None)
    if header_at is None:
        sys.exit("FAIL: no backtest table found in README.md")

    header = cells(rows[header_at])
    for name, _, _ in COLUMNS:
        if name not in header:
            sys.exit(f"FAIL: README backtest table has no {name!r} column (header: {header})")

    checked = 0
    seen = set()
    for line in rows[header_at + 2:]:  # skip the header and the |---| separator
        row = cells(line)
        year = row[0]
        if not re.fullmatch(r"\d{4}", year):
            break  # the next table in the README (data sources)
        if year not in backtest:
            problems.append(f"README row {year!r} has no matching backtest in summary.json")
            continue
        seen.add(year)
        for name, field, kind in COLUMNS:
            cell = row[header.index(name)]
            value = backtest[year].get(field)
            if value is None:
                problems.append(f"{year} {name}: summary.json has no {field}")
                continue
            want = expected(field, kind, value)
            checked += 1
            if cell != want:
                problems.append(f"{year} {name}: README {cell}, summary.json {want} (raw {value})")
    for year in sorted(set(backtest) - seen):
        problems.append(f"summary.json has a {year} backtest that the README table omits")

    print(f"README backtest table: {len(seen)} years, {checked} numbers compared")

    for p in problems:
        print(f"FAIL: {p}")
    if problems:
        print(f"\nFAIL: {len(problems)} README number(s) drift from site/data/summary.json")
        return 1
    print("\nPASS: README backtest matches site/data/summary.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
