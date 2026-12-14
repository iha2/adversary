# Widget export

**Goal:** `widget export` writes every widget as CSV.
**Architecture:** one module.

## Global constraints

- Stdlib only.
- No network calls.

## Core

### T1 csv writer · Complexity 2 · Est. context 10k
**Owns:** src/csv_out.py, tests/test_csv_out.py
**Tests:** fast
**Produces:** csv_out.write(rows: list[dict], path: str) -> int
**Notes:** Quote every field.

### T2 cli command · Complexity 2 · Est. context 8k
**Owns:** src/cli.py
**Produces:** cli `widget export <path>`

```
  %% taskgraph
  T1 --> T2
```
