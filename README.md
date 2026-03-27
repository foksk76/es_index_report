# es_index_report

`es_index_report` is a small production-ready Python 3.10+ CLI utility that reads the JSON output of Elasticsearch `_cat/indices` from a file, from `stdin`, or directly from a remote Elasticsearch endpoint, aggregates rollover indices like `name-000001` into a single logical index `name`, sums the selected metrics, and prints a sorted report.

## Features

- Reads a JSON array from a file or from `stdin`
- Can fetch `_cat/indices` directly from Elasticsearch over HTTP or HTTPS
- Supports Basic authentication with username and password
- Can prompt for username and password interactively when they are not provided
- Supports Elasticsearch `ApiKey` authentication via `--token`
- Supports bearer token authentication via `--token --token-type bearer`
- Supports insecure HTTPS mode similar to `curl -k`
- Aggregates indices by logical base name
- Treats `name-000001` as `name`
- Sums:
  - `store.size`
  - `pri.store.size`
  - `dataset.size`
  - `docs.count`
- Sorts the final report by `store.size` descending
- Supports `--top` to limit the number of rows
- Prints a plain-text table to the console by default
- Supports `text`, `csv`, and `html` report formats
- Optionally saves the rendered report to a file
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
python3 es_index_report.py -i sample/indices_sample.json --format csv -o report.csv
```

Save HTML report:

```bash
python3 es_index_report.py -i sample/indices_sample.json --format html -o report.html
```

Show only top 10 rows:

```bash
python3 es_index_report.py -i sample/indices_sample.json --top 10
```

Fetch directly from Elasticsearch:

```bash
python3 es_index_report.py \
  --url https://localhost:9200 \
  --username user \
  --password password \
  --insecure
```

Fetch directly from Elasticsearch with interactive username/password prompts:

```bash
python3 es_index_report.py \
  --url https://localhost:9200 \
  --insecure
```

Fetch directly from Elasticsearch using a bearer token:

```bash
python3 es_index_report.py \
  --url https://localhost:9200 \
  --token your-token \
  --token-type bearer \
  --top 10
```

Fetch directly from Elasticsearch using an encoded API key:

```bash
python3 es_index_report.py \
  --url https://localhost:9200 \
  --token your-encoded-api-key \
  --top 10
```

Get an Elasticsearch API key from the CLI:

```bash
curl -k -u user:password -X POST "https://localhost:9200/_security/api_key" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "report-api-key",
    "expiration": "1d"
  }'
```

Use the `encoded` value from the response as the `--token` argument.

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

The same request can now be performed directly by the utility:

```bash
python3 es_index_report.py \
  --url https://localhost:9200 \
  --username user \
  --password password \
  --insecure \
  --format csv \
  -o report.csv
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

## VS Code

The repository includes ready-to-use VS Code configuration files for running tests.

- Test Explorer is configured to use `unittest`
- Default interpreter points to `${workspaceFolder}/.venv/bin/python`
- `Run Task` includes:
  - `Tests: Run unit tests`
  - `Tests: Smoke test sample input`
- `Run and Debug` includes:
  - `Python: Run all unit tests`
  - `Python: Debug current test file`

If the virtual environment does not exist yet:

```bash
python3 -m venv .venv
```

## Output Formats

- `text`: plain console table, also the default
- `csv`: CSV output
- `html`: HTML document with a table

If `--top` is not specified, the utility outputs all aggregated indices.

## Changelog And Releases

- Project history is tracked in `CHANGELOG.md`
- The first release is `v1.0.0`

## Error Handling

The utility returns clear error messages for:

- unreadable input files
- Elasticsearch connection failures
- Elasticsearch HTTP authentication or request errors
- invalid JSON
- non-array JSON payloads
- report write failures

Invalid or empty size values are treated as `0` during aggregation so the report can still be produced.
