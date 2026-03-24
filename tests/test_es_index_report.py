"""Unit tests for es_index_report."""

from __future__ import annotations

import unittest

from es_index_report import (
    aggregate_indices,
    format_size,
    get_base_index_name,
    parse_size,
    sort_report,
)


class BaseIndexNameTests(unittest.TestCase):
    """Tests for logical index grouping."""

    def test_regular_name_stays_unchanged(self) -> None:
        self.assertEqual(get_base_index_name("indexname"), "indexname")

    def test_rollover_name_is_collapsed(self) -> None:
        self.assertEqual(get_base_index_name("anotherindexname-000001"), "anotherindexname")


class SizeParsingTests(unittest.TestCase):
    """Tests for size parsing and formatting."""

    def test_parse_decimal_size(self) -> None:
        self.assertEqual(parse_size("1.5gb"), int(1.5 * 1024**3))

    def test_parse_plain_bytes(self) -> None:
        self.assertEqual(parse_size("42b"), 42)

    def test_parse_invalid_values_safely(self) -> None:
        self.assertEqual(parse_size("invalid"), 0)
        self.assertEqual(parse_size(""), 0)
        self.assertEqual(parse_size(None), 0)

    def test_format_size(self) -> None:
        self.assertEqual(format_size(1024), "1kb")
        self.assertEqual(format_size(1536), "1.5kb")


class AggregationTests(unittest.TestCase):
    """Tests for aggregation and sorting."""

    def setUp(self) -> None:
        self.rows = [
            {
                "index": "logs-000001",
                "store.size": "10gb",
                "pri.store.size": "5gb",
                "dataset.size": "5gb",
                "docs.count": "1000",
            },
            {
                "index": "logs-000002",
                "store.size": "15gb",
                "pri.store.size": "7.5gb",
                "dataset.size": "7.5gb",
                "docs.count": "2000",
            },
            {
                "index": "metrics",
                "store.size": "1gb",
                "pri.store.size": "512mb",
                "dataset.size": "512mb",
                "docs.count": "100",
            },
            {
                "index": "broken-000001",
                "store.size": "oops",
                "pri.store.size": "",
                "dataset.size": None,
                "docs.count": "not-a-number",
            },
        ]

    def test_aggregate_sums_fields(self) -> None:
        report = aggregate_indices(self.rows)
        logs = next(item for item in report if item.indexname == "logs")
        self.assertEqual(logs.store_size_bytes, 25 * 1024**3)
        self.assertEqual(logs.pri_store_size_bytes, int(12.5 * 1024**3))
        self.assertEqual(logs.dataset_size_bytes, int(12.5 * 1024**3))
        self.assertEqual(logs.docs_count, 3000)

    def test_invalid_values_do_not_break_aggregation(self) -> None:
        report = aggregate_indices(self.rows)
        broken = next(item for item in report if item.indexname == "broken")
        self.assertEqual(broken.store_size_bytes, 0)
        self.assertEqual(broken.pri_store_size_bytes, 0)
        self.assertEqual(broken.dataset_size_bytes, 0)
        self.assertEqual(broken.docs_count, 0)

    def test_sorting_is_descending_by_store_size(self) -> None:
        report = aggregate_indices(self.rows)
        self.assertEqual([item.indexname for item in report], ["logs", "metrics", "broken"])

    def test_sort_report_keeps_descending_order(self) -> None:
        report = aggregate_indices(self.rows)
        reversed_report = list(reversed(report))
        resorted = sort_report(reversed_report)
        self.assertEqual([item.indexname for item in resorted], ["logs", "metrics", "broken"])


if __name__ == "__main__":
    unittest.main()
