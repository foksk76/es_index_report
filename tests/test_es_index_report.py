"""Unit tests for es_index_report."""

from __future__ import annotations

import base64
import unittest
from unittest import mock

from es_index_report import (
    aggregate_indices,
    build_html,
    build_basic_auth_header,
    build_cat_indices_url,
    fetch_remote_rows,
    format_size,
    get_base_index_name,
    limit_report,
    parse_args,
    parse_size,
    render_report,
    resolve_auth_header,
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


class RemoteFetchTests(unittest.TestCase):
    """Tests for remote Elasticsearch fetching helpers."""

    def test_build_cat_indices_url_from_base_url(self) -> None:
        self.assertEqual(
            build_cat_indices_url("https://localhost:9200"),
            "https://localhost:9200/_cat/indices?v=true&s=store.size%3Adesc&format=json",
        )

    def test_build_cat_indices_url_keeps_existing_path(self) -> None:
        self.assertEqual(
            build_cat_indices_url("https://localhost:9200/prefix"),
            "https://localhost:9200/prefix/_cat/indices?v=true&s=store.size%3Adesc&format=json",
        )

    def test_build_basic_auth_header(self) -> None:
        expected_token = base64.b64encode(b"user:password").decode("ascii")
        self.assertEqual(build_basic_auth_header("user", "password"), f"Basic {expected_token}")

    @mock.patch("es_index_report.request.urlopen")
    def test_fetch_remote_rows(self, mock_urlopen: mock.Mock) -> None:
        mock_response = mock.Mock()
        mock_response.read.return_value = (
            b'[{"index":"logs-000001","store.size":"1gb","pri.store.size":"512mb","dataset.size":"512mb","docs.count":"10"}]'
        )
        mock_urlopen.return_value.__enter__.return_value = mock_response

        rows = fetch_remote_rows(
            "https://localhost:9200",
            auth_header=build_basic_auth_header("user", "password"),
            insecure=True,
        )

        self.assertEqual(rows[0]["index"], "logs-000001")
        called_request = mock_urlopen.call_args.args[0]
        self.assertEqual(called_request.full_url, "https://localhost:9200/_cat/indices?v=true&s=store.size%3Adesc&format=json")
        self.assertEqual(called_request.get_header("Authorization"), build_basic_auth_header("user", "password"))
        self.assertIsNotNone(mock_urlopen.call_args.kwargs["context"])


class CliArgumentTests(unittest.TestCase):
    """Tests for CLI argument validation."""

    def test_credentials_require_url(self) -> None:
        with self.assertRaises(SystemExit):
            parse_args(["--username", "user", "--password", "secret"])

    def test_token_requires_url(self) -> None:
        with self.assertRaises(SystemExit):
            parse_args(["--token", "secret-token"])

    def test_remote_args_are_accepted(self) -> None:
        args = parse_args(
            [
                "--url",
                "https://localhost:9200",
                "--username",
                "user",
                "--password",
                "secret",
                "--insecure",
            ]
        )
        self.assertEqual(args.url, "https://localhost:9200")
        self.assertEqual(args.username, "user")
        self.assertEqual(args.password, "secret")
        self.assertTrue(args.insecure)

    def test_token_auth_args_are_accepted(self) -> None:
        args = parse_args(
            [
                "--url",
                "https://localhost:9200",
                "--token",
                "secret-token",
                "--token-type",
                "bearer",
                "--format",
                "html",
                "--top",
                "10",
            ]
        )
        self.assertEqual(args.token, "secret-token")
        self.assertEqual(args.token_type, "bearer")
        self.assertEqual(args.format, "html")
        self.assertEqual(args.top, 10)

    def test_token_cannot_be_combined_with_basic_auth(self) -> None:
        with self.assertRaises(SystemExit):
            parse_args(["--url", "https://localhost:9200", "--token", "secret-token", "--username", "user"])


class OutputTests(unittest.TestCase):
    """Tests for output limiting and rendering."""

    def setUp(self) -> None:
        self.report = aggregate_indices(
            [
                {
                    "index": "logs-000001",
                    "store.size": "10gb",
                    "pri.store.size": "5gb",
                    "dataset.size": "5gb",
                    "docs.count": "1000",
                },
                {
                    "index": "metrics",
                    "store.size": "1gb",
                    "pri.store.size": "512mb",
                    "dataset.size": "512mb",
                    "docs.count": "100",
                },
            ]
        )

    def test_limit_report(self) -> None:
        limited = limit_report(self.report, 1)
        self.assertEqual(len(limited), 1)
        self.assertEqual(limited[0].indexname, "logs")

    def test_render_report_text(self) -> None:
        rendered = render_report(self.report, "text")
        self.assertIn("indexname", rendered)
        self.assertIn("logs", rendered)

    def test_render_report_html(self) -> None:
        rendered = render_report(self.report, "html")
        self.assertIn("<table>", rendered)
        self.assertIn("Elasticsearch Index Report", rendered)

    def test_build_html_empty_report(self) -> None:
        rendered = build_html([])
        self.assertIn("No indices found.", rendered)


class AuthResolutionTests(unittest.TestCase):
    """Tests for remote authentication resolution."""

    def test_resolve_api_key_header_by_default(self) -> None:
        self.assertEqual(
            resolve_auth_header(
                url="https://localhost:9200",
                username=None,
                password=None,
                token="abc",
                token_type="api-key",
            ),
            "ApiKey abc",
        )

    def test_resolve_bearer_token_header(self) -> None:
        self.assertEqual(
            resolve_auth_header(
                url="https://localhost:9200",
                username=None,
                password=None,
                token="abc",
                token_type="bearer",
            ),
            "Bearer abc",
        )

    def test_resolve_basic_auth_header_from_args(self) -> None:
        expected = build_basic_auth_header("user", "password")
        self.assertEqual(
            resolve_auth_header(
                url="https://localhost:9200",
                username="user",
                password="password",
                token=None,
                token_type="api-key",
            ),
            expected,
        )

    @mock.patch("es_index_report.getpass.getpass", return_value="prompt-password")
    @mock.patch("builtins.input", return_value="prompt-user")
    def test_resolve_basic_auth_header_interactively(
        self,
        mock_input: mock.Mock,
        mock_getpass: mock.Mock,
    ) -> None:
        expected = build_basic_auth_header("prompt-user", "prompt-password")
        self.assertEqual(
            resolve_auth_header(
                url="https://localhost:9200",
                username=None,
                password=None,
                token=None,
                token_type="api-key",
            ),
            expected,
        )
        mock_input.assert_called_once()
        mock_getpass.assert_called_once()


if __name__ == "__main__":
    unittest.main()
