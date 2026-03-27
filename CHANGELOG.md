# Changelog

All notable changes to this project will be documented in this file.

The format is based on Keep a Changelog, and this project uses Semantic Versioning.

## [1.1.0] - 2026-03-27

### Added

- Remote Elasticsearch fetching via `--url`
- HTTP Basic authentication support via `--username` and `--password`
- Interactive username and password prompts when Basic credentials are not passed explicitly
- Elasticsearch `ApiKey` authentication via `--token` by default
- Optional bearer token authentication via `--token --token-type bearer`
- Optional `--insecure` mode for HTTPS requests, similar to `curl -k`
- Report limiting via `--top`
- Report format selection via `--format` with `text`, `csv`, and `html`

### Changed

- README usage examples now cover direct remote fetching in addition to file and stdin modes
- Added VS Code project configuration for running and debugging tests from the editor

## [1.0.0] - 2026-03-24

### Added

- Initial production-ready Python CLI for aggregated Elasticsearch index reports
- Support for reading `_cat/indices` JSON from a file or from standard input
- Aggregation of rollover indices such as `name-000001` into a single logical index
- Safe parsing and formatting of Elasticsearch size units from bytes through petabytes
- Console table output sorted by `store.size` in descending order
- Optional CSV export of the aggregated report
- Sample input data for local testing and demonstration
- Unit tests covering grouping, size parsing, aggregation, and sorting
- Project documentation with installation, usage examples, and `curl` integration
