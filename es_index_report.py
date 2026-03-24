#!/usr/bin/env python3
"""Build an aggregated report for Elasticsearch index sizes."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, TextIO

ROLL_OVER_RE = re.compile(r"^(?P<base>.+)-\d{6}$")
SIZE_RE = re.compile(r"^\s*(?P<number>\d+(?:\.\d+)?)\s*(?P<unit>[kmgtp]?b)?\s*$", re.IGNORECASE)
SIZE_UNITS: dict[str, int] = {
    "b": 1,
    "kb": 1024,
    "mb": 1024**2,
    "gb": 1024**3,
    "tb": 1024**4,
    "pb": 1024**5,
}
REPORT_HEADERS = ["indexname", "store.size", "pri.store.size", "dataset.size", "docs.count"]


@dataclass(slots=True)
class AggregatedIndex:
    """Aggregated metrics for a logical Elasticsearch index."""

    indexname: str
    store_size_bytes: int = 0
    pri_store_size_bytes: int = 0
    dataset_size_bytes: int = 0
    docs_count: int = 0

    def to_display_row(self) -> dict[str, str | int]:
        """Convert bytes to formatted strings for table and CSV output."""
        return {
            "indexname": self.indexname,
            "store.size": format_size(self.store_size_bytes),
            "pri.store.size": format_size(self.pri_store_size_bytes),
            "dataset.size": format_size(self.dataset_size_bytes),
            "docs.count": self.docs_count,
        }


def get_base_index_name(index_name: str) -> str:
    """Return the logical index name, collapsing rollover suffixes like ``-000001``."""
    match = ROLL_OVER_RE.match(index_name)
    return match.group("base") if match else index_name


def parse_size(value: Any) -> int:
    """Safely convert Elasticsearch size strings such as ``105.6gb`` to bytes."""
    if value is None:
        return 0

    raw_value = str(value).strip().lower()
    if raw_value in {"", "-", "null", "none"}:
        return 0

    match = SIZE_RE.match(raw_value)
    if not match:
        return 0

    unit = match.group("unit") or "b"
    multiplier = SIZE_UNITS.get(unit)
    if multiplier is None:
        return 0

    number = float(match.group("number"))
    return int(number * multiplier)


def format_size(num_bytes: int) -> str:
    """Format a byte count using Elasticsearch-like units."""
    if num_bytes <= 0:
        return "0b"

    if num_bytes < 1024:
        return f"{num_bytes}b"

    ordered_units = ["kb", "mb", "gb", "tb", "pb"]
    for index, unit in enumerate(ordered_units):
        factor = SIZE_UNITS[unit]
        next_factor = SIZE_UNITS[ordered_units[index + 1]] if index + 1 < len(ordered_units) else None
        if next_factor is None or num_bytes < next_factor:
            value = num_bytes / factor
            if value >= 100 or value.is_integer():
                return f"{value:.0f}{unit}"
            return f"{value:.1f}{unit}"

    return f"{num_bytes}b"


def parse_docs_count(value: Any) -> int:
    """Safely parse ``docs.count`` values, accepting separators and empty values."""
    if value is None:
        return 0

    raw_value = str(value).strip()
    if raw_value.lower() in {"", "-", "null", "none"}:
        return 0

    try:
        return int(raw_value.replace(",", ""))
    except ValueError:
        return 0


def load_rows(input_path: str | None, stdin: TextIO | None = None) -> list[dict[str, Any]]:
    """Load the JSON array either from a file path or from standard input."""
    source = stdin or sys.stdin

    try:
        if input_path:
            payload = Path(input_path).read_text(encoding="utf-8")
        else:
            payload = source.read()
    except OSError as exc:
        raise ValueError(f"Unable to read input data: {exc}") from exc

    if not payload.strip():
        raise ValueError("Input is empty. Provide a JSON array via -i/--input or stdin.")

    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON input: {exc}") from exc

    if not isinstance(data, list):
        raise ValueError("Expected a JSON array from Elasticsearch _cat/indices output.")

    rows: list[dict[str, Any]] = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"Expected JSON objects in the array, but item #{index} has type {type(item).__name__}.")
        rows.append(item)
    return rows


def aggregate_indices(rows: Iterable[dict[str, Any]]) -> list[AggregatedIndex]:
    """Aggregate index rows by logical base name and sum selected metrics."""
    aggregated: dict[str, AggregatedIndex] = {}

    for row in rows:
        index_name = str(row.get("index", "")).strip()
        if not index_name:
            continue

        base_name = get_base_index_name(index_name)
        target = aggregated.setdefault(base_name, AggregatedIndex(indexname=base_name))
        target.store_size_bytes += parse_size(row.get("store.size"))
        target.pri_store_size_bytes += parse_size(row.get("pri.store.size"))
        target.dataset_size_bytes += parse_size(row.get("dataset.size"))
        target.docs_count += parse_docs_count(row.get("docs.count"))

    return sort_report(list(aggregated.values()))


def sort_report(report: list[AggregatedIndex]) -> list[AggregatedIndex]:
    """Sort aggregated rows by total store size in descending order."""
    return sorted(report, key=lambda item: item.store_size_bytes, reverse=True)


def build_table(report: Iterable[AggregatedIndex]) -> str:
    """Build a plain-text table for terminal output."""
    rows = [item.to_display_row() for item in report]
    if not rows:
        return "No indices found."

    widths = {header: len(header) for header in REPORT_HEADERS}
    for row in rows:
        for header in REPORT_HEADERS:
            widths[header] = max(widths[header], len(str(row[header])))

    separator = "  "
    header_line = separator.join(header.ljust(widths[header]) for header in REPORT_HEADERS)
    rule_line = separator.join("-" * widths[header] for header in REPORT_HEADERS)
    data_lines = [
        separator.join(str(row[header]).ljust(widths[header]) for header in REPORT_HEADERS)
        for row in rows
    ]
    return "\n".join([header_line, rule_line, *data_lines])


def write_csv(report: Iterable[AggregatedIndex], output_path: str) -> None:
    """Write the report to a CSV file."""
    try:
        with Path(output_path).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=REPORT_HEADERS)
            writer.writeheader()
            for item in report:
                writer.writerow(item.to_display_row())
    except OSError as exc:
        raise ValueError(f"Unable to write CSV report: {exc}") from exc


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Aggregate Elasticsearch index metrics by logical index name."
    )
    parser.add_argument(
        "-i",
        "--input",
        help="Path to a JSON file. If omitted, JSON is read from stdin.",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="Optional path to save the aggregated CSV report.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = parse_args(argv)

    try:
        rows = load_rows(args.input)
        report = aggregate_indices(rows)
        print(build_table(report))
        if args.output:
            write_csv(report, args.output)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
