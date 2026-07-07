# Phase 2b probes — run these from YOUR machine

## Why you have to run these (not the cloud session)

The remote dev container's egress policy **blocks the venue API hosts**
(`api.elections.kalshi.com`, `demo-api.kalshi.co`, `gamma-api.polymarket.com`,
`clob.polymarket.com`) and does not support WebSockets at all. The scripts were
therefore validated here with local `--self-test` modes only; the real
measurements must come from your Mac (and ideally also an AWS us-east-1 box,
per PLAN.md §2b).

Everything here is **public, unauthenticated market data** — no account, no
keys, no orders. That keeps it inside the Phase 1 gate ("no signups, no
capital").

## ⚠️ Deadline

The World Cup ends **2026-07-19**. `record_books.py` data on real WC matches
is the input to the Phase 4 backtester and cannot be re-captured afterward.
Start the recorder first, today, on a machine that stays awake.

## Setup (once)

```bash
cd <this repo>
python3 -m venv .venv && source .venv/bin/activate
pip install httpx websockets
```

## 1. Start the recorder (long-running — do this first)

```bash
python3 probes/record_books.py            # writes data/books.db, Ctrl-C to stop
```

- Re-discovers World Cup markets every 30 min (new knockout matches get picked up).
- On a Mac, prevent sleep: `caffeinate -is python3 probes/record_books.py`
- If discovery finds nothing, the match-title patterns in `probes/venues.py`
  (`WC_TITLE_RE` / `FUTURES_HINT_RE`) need tuning against live listings —
  check `research/phase2/comparison-matrix.md` for the actual ticker/slug
  formats found during research.

## 2. REST latency probe (~10 min per run)

```bash
python3 probes/probe_rest_latency.py --n 1000 --location home-mac
```

Repeat on ≥3 different days/times, and once from an AWS us-east-1 instance
with `--location aws-use1`. Prints p50/p90/p99 per venue and writes
`data/rest_latency_*_summary.csv`.

## 3. Book update-rate probe (1 hour)

```bash
python3 probes/probe_ws_book.py --duration 3600 --location home-mac
```

Best run **during a live World Cup match** — that's when the book moves and
the events/s number means something. Note: Kalshi's WebSocket requires
authentication; until Phase 1 clears (no accounts yet), the script falls back
to REST polling for Kalshi, which measures book-change frequency but not push
latency. The output marks which mode produced each row.

## 4. Self-tests (what was verified in the cloud session)

```bash
python3 probes/probe_rest_latency.py --self-test
python3 probes/probe_ws_book.py --self-test
python3 probes/record_books.py --self-test
```

## Getting results back into the project

Drop the produced `data/*_summary.csv` files (and keep `data/books.db`
somewhere safe — it will grow to a few hundred MB over the tournament) and
paste the summary numbers into `research/phase2/requirements.md` §latency-budget.

## Known limitations (by design, scratch-quality per PLAN.md §2b)

- Kalshi via REST polling every 2s until authenticated WS is allowed (post-Phase-1).
- No Parquet; SQLite (stdlib) keeps dependencies to two packages.
- Discovery regexes are heuristics; verify the matched market list it prints.
