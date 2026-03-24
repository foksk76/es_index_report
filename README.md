# es_index_report

`es_index_report` is a small production-ready Python 3.10+ CLI utility that reads the JSON output of Elasticsearch `_cat/indices`, aggregates rollover indices like `name-000001` into a single logical index `name`, sums the selected metrics, and prints a sorted report.

## Features

- Reads a JSON array from a file or from `stdin`
- Aggregates indices by logical base name
- Treats `name-000001` as `name`
- Sums:
  - `store.size`
  - `pri.store.size`
  - `dataset.size`
  - `docs.count`
- Sorts the final report by `store.size` descending
- Prints a plain-text table to the console
- Optionally saves the same report to CSV
- Safely handles empty or invalid size values

## Requirements

- Python 3.10+
- No third-party dependencies

## Installation

```bash
git clone <your-repository-url>
cd es_index_report
python3 -m venv .venv
source .venv/bin/activate
```

No package installation is required. `requirements.txt` is intentionally empty.

## Input Format

The utility expects a JSON array like the output of:

```bash
curl -k -u user:password -X GET "https://localhost:9200/_cat/indices?v&s=store.size:desc&format=json"
```

Each item should be an object containing at least:

- `index`
- `store.size`
- `pri.store.size`
- `dataset.size`
- `docs.count`

## Usage

Read from a file:

```bash
python3 es_index_report.py -i sample/indices_sample.json
```

Read from `stdin`:

```bash
cat sample/indices_sample.json | python3 es_index_report.py
```

Save CSV in addition to console output:

```bash
python3 es_index_report.py -i sample/indices_sample.json -o report.csv
```

## Example Usage With curl

```bash
curl -k -u user:password -X GET "https://localhost:9200/_cat/indices?v&s=store.size:desc&format=json" \
  | python3 es_index_report.py
```

Or save the Elasticsearch response first:

```bash
curl -k -u user:password -X GET "https://localhost:9200/_cat/indices?v&s=store.size:desc&format=json" \
  -o indices.json

python3 es_index_report.py -i indices.json -o report.csv
```

## Aggregation Rules

- `indexname` stays `indexname`
- `anotherindexname-000001` becomes `anotherindexname`

This means rollover indices in the format `name-000001` are aggregated into one logical index `name`.

## Example Output

```text
indexname     store.size  pri.store.size  dataset.size  docs.count
------------  ----------  --------------  ------------  ----------
metrics-prod  219.6gb     109.8gb         109.8gb       2550000
app-logs      30.8gb      15.4gb          15.4gb        345500
audit         4.2gb       2.1gb           2.1gb         11000
tmp-index     900mb       450mb           450mb         1250
```

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

## Changelog And Releases

- Project history is tracked in `CHANGELOG.md`
- The first release is `v1.0.0`

## Error Handling

The utility returns clear error messages for:

- unreadable input files
- invalid JSON
- non-array JSON payloads
- CSV write failures

Invalid or empty size values are treated as `0` during aggregation so the report can still be produced.
