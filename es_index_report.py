#!/usr/bin/env python3
"""Build an aggregated report for Elasticsearch index sizes."""

from __future__ import annotations

import argparse
import base64
import csv
import getpass
import html
import json
import re
import ssl
import sys
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from typing import Any, Iterable, TextIO
from urllib import error, parse, request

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
CAT_INDICES_PATH = "/_cat/indices"
CAT_INDICES_QUERY = {
    "v": "true",
    "s": "store.size:desc",
    "format": "json",
}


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

    def to_csv_row(self) -> dict[str, str]:
        """Convert bytes to string values for CSV output."""
        return {key: str(value) for key, value in self.to_display_row().items()}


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


def validate_rows(data: Any) -> list[dict[str, Any]]:
    """Validate that the payload is a list of JSON objects."""
    if not isinstance(data, list):
        raise ValueError("Expected a JSON array from Elasticsearch _cat/indices output.")

    rows: list[dict[str, Any]] = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"Expected JSON objects in the array, but item #{index} has type {type(item).__name__}.")
        rows.append(item)
    return rows


def load_rows_from_json(payload: str) -> list[dict[str, Any]]:
    """Decode a JSON payload and validate its structure."""
    if not payload.strip():
        raise ValueError("Input is empty. Provide a JSON array via -i/--input, --url, or stdin.")

    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON input: {exc}") from exc

    return validate_rows(data)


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

    return load_rows_from_json(payload)


def build_cat_indices_url(base_url: str) -> str:
    """Build the Elasticsearch ``_cat/indices`` JSON endpoint URL."""
    parsed_url = parse.urlparse(base_url)
    if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
        raise ValueError("Remote URL must include an http:// or https:// scheme and a host.")

    path = parsed_url.path.rstrip("/")
    if path.endswith(CAT_INDICES_PATH):
        request_path = path
    elif path:
        request_path = f"{path}{CAT_INDICES_PATH}"
    else:
        request_path = CAT_INDICES_PATH

    query_items = parse.parse_qsl(parsed_url.query, keep_blank_values=True)
    query_map = dict(query_items)
    for key, value in CAT_INDICES_QUERY.items():
        query_map.setdefault(key, value)

    return parse.urlunparse(
        (
            parsed_url.scheme,
            parsed_url.netloc,
            request_path,
            parsed_url.params,
            parse.urlencode(query_map),
            parsed_url.fragment,
        )
    )


def build_basic_auth_header(username: str, password: str) -> str:
    """Create an HTTP Basic Authorization header value."""
    token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def fetch_remote_rows(
    base_url: str,
    *,
    auth_header: str,
    insecure: bool = False,
    timeout: int = 30,
) -> list[dict[str, Any]]:
    """Fetch Elasticsearch ``_cat/indices`` output from a remote cluster."""
    request_url = build_cat_indices_url(base_url)
    http_request = request.Request(
        request_url,
        headers={
            "Accept": "application/json",
            "Authorization": auth_header,
        },
        method="GET",
    )

    ssl_context: ssl.SSLContext | None = None
    if request_url.startswith("https://"):
        ssl_context = ssl._create_unverified_context() if insecure else ssl.create_default_context()

    try:
        with request.urlopen(http_request, timeout=timeout, context=ssl_context) as response:
            payload = response.read().decode("utf-8")
    except error.HTTPError as exc:
        message = exc.read().decode("utf-8", errors="replace").strip()
        details = f": {message}" if message else ""
        raise ValueError(f"Elasticsearch request failed with HTTP {exc.code}{details}") from exc
    except error.URLError as exc:
        reason = exc.reason if exc.reason else "unknown network error"
        raise ValueError(f"Unable to connect to Elasticsearch: {reason}") from exc
    except (OSError, HTTPException, TimeoutError) as exc:
        raise ValueError(f"Unable to fetch Elasticsearch response: {exc}") from exc

    return load_rows_from_json(payload)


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


def build_html(report: Iterable[AggregatedIndex]) -> str:
    """Build an HTML report table."""
    rows = [item.to_display_row() for item in report]
    header_html = "".join(f"<th>{html.escape(header)}</th>" for header in REPORT_HEADERS)
    if rows:
        body_html = "\n".join(
            "<tr>"
            + "".join(f"<td>{html.escape(str(row[header]))}</td>" for header in REPORT_HEADERS)
            + "</tr>"
            for row in rows
        )
    else:
        body_html = f'<tr><td colspan="{len(REPORT_HEADERS)}">No indices found.</td></tr>'

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        "  <title>Elasticsearch Index Report</title>\n"
        "  <style>\n"
        "    body { font-family: sans-serif; margin: 2rem; }\n"
        "    table { border-collapse: collapse; width: 100%; }\n"
        "    th, td { border: 1px solid #d1d5db; padding: 0.5rem; text-align: left; }\n"
        "    th { background: #f3f4f6; }\n"
        "  </style>\n"
        "</head>\n"
        "<body>\n"
        "  <h1>Elasticsearch Index Report</h1>\n"
        "  <table>\n"
        f"    <thead><tr>{header_html}</tr></thead>\n"
        f"    <tbody>\n{body_html}\n    </tbody>\n"
        "  </table>\n"
        "</body>\n"
        "</html>\n"
    )


def build_csv(report: Iterable[AggregatedIndex]) -> str:
    """Build CSV content as a string."""
    rows = [item.to_csv_row() for item in report]
    lines = [",".join(REPORT_HEADERS)]
    for row in rows:
        lines.append(",".join(row[header] for header in REPORT_HEADERS))
    return "\n".join(lines)


def write_csv(report: Iterable[AggregatedIndex], output_path: str) -> None:
    """Write the report to a CSV file."""
    try:
        with Path(output_path).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=REPORT_HEADERS)
            writer.writeheader()
            for item in report:
                writer.writerow(item.to_csv_row())
    except OSError as exc:
        raise ValueError(f"Unable to write CSV report: {exc}") from exc


def write_text(content: str, output_path: str) -> None:
    """Write a text report to a file."""
    try:
        if content.endswith("\n"):
            Path(output_path).write_text(content, encoding="utf-8")
        else:
            Path(output_path).write_text(f"{content}\n", encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Unable to write report: {exc}") from exc


def write_html(report: Iterable[AggregatedIndex], output_path: str) -> None:
    """Write the HTML report to a file."""
    try:
        Path(output_path).write_text(build_html(report), encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Unable to write HTML report: {exc}") from exc


def limit_report(report: list[AggregatedIndex], top: int | None) -> list[AggregatedIndex]:
    """Limit the report to top N entries when requested."""
    if top is None:
        return report
    if top <= 0:
        raise ValueError("--top must be greater than 0.")
    return report[:top]


def resolve_auth_header(
    *,
    url: str | None,
    username: str | None,
    password: str | None,
    token: str | None,
    token_type: str,
) -> str | None:
    """Resolve remote Elasticsearch authentication."""
    if not url:
        return None

    if token:
        if token_type == "api-key":
            return f"ApiKey {token}"
        if token_type == "bearer":
            return f"Bearer {token}"
        raise ValueError(f"Unsupported token type: {token_type}")

    resolved_username = username
    resolved_password = password

    if not resolved_username:
        resolved_username = input("Elasticsearch username: ").strip()
    if resolved_password is None:
        resolved_password = getpass.getpass("Elasticsearch password: ")

    if not resolved_username or not resolved_password:
        raise ValueError("Username and password must not be empty.")

    return build_basic_auth_header(resolved_username, resolved_password)


def render_report(report: list[AggregatedIndex], report_format: str) -> str:
    """Render the report in the selected format."""
    if report_format == "text":
        return build_table(report)
    if report_format == "csv":
        return build_csv(report)
    if report_format == "html":
        return build_html(report)
    raise ValueError(f"Unsupported report format: {report_format}")


def write_report(report: list[AggregatedIndex], report_format: str, output_path: str) -> None:
    """Write the report in the selected format."""
    if report_format == "csv":
        write_csv(report, output_path)
        return
    if report_format == "text":
        write_text(build_table(report), output_path)
        return
    if report_format == "html":
        write_html(report, output_path)
        return
    raise ValueError(f"Unsupported report format: {report_format}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Aggregate Elasticsearch index metrics by logical index name."
    )
    input_group = parser.add_mutually_exclusive_group()
    input_group.add_argument(
        "-i",
        "--input",
        help="Path to a JSON file. If omitted, JSON is read from stdin.",
    )
    input_group.add_argument(
        "--url",
        help="Elasticsearch base URL or direct _cat/indices URL for remote fetching.",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="Optional path to save the aggregated report.",
    )
    parser.add_argument(
        "--format",
        choices=("text", "csv", "html"),
        default="text",
        help="Report format: text, csv, or html. Defaults to text.",
    )
    parser.add_argument(
        "--top",
        type=int,
        help="Limit the output to the top N indices by store.size. Defaults to all indices.",
    )
    parser.add_argument(
        "--username",
        help="Username for Elasticsearch Basic authentication. If omitted with --url, it is requested interactively.",
    )
    parser.add_argument(
        "--password",
        help="Password for Elasticsearch Basic authentication. If omitted with --url, it is requested interactively.",
    )
    parser.add_argument(
        "--token",
        help="Elasticsearch token value. By default it is sent as an ApiKey token.",
    )
    parser.add_argument(
        "--token-type",
        choices=("api-key", "bearer"),
        default="api-key",
        help="Token authorization scheme for --token. Defaults to api-key.",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Disable TLS certificate verification for HTTPS requests, similar to curl -k.",
    )
    args = parser.parse_args(argv)

    if args.token and (args.username or args.password):
        parser.error("--token cannot be used together with --username or --password.")

    if (args.username or args.password or args.token) and not args.url:
        parser.error("--username, --password, and --token can only be used together with --url.")

    return args


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = parse_args(argv)

    try:
        if args.url:
            auth_header = resolve_auth_header(
                url=args.url,
                username=args.username,
                password=args.password,
                token=args.token,
                token_type=args.token_type,
            )
            rows = fetch_remote_rows(
                args.url,
                auth_header=auth_header or "",
                insecure=args.insecure,
            )
        else:
            rows = load_rows(args.input)
        report = limit_report(aggregate_indices(rows), args.top)
        rendered_report = render_report(report, args.format)
        print(rendered_report)
        if args.output:
            write_report(report, args.format, args.output)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
