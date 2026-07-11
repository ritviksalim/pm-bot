# PM Bot hot-path optimization log

Maintained by the pm-bot-latency-loop workflow. Each round appends an entry.
Benchmark: `python -m bench.latency_bench --markets 25 --messages 8000` (median of 3).

## Baseline
- e2e p99: 224.83us (p50 189.65us)
- stage p99 shares: parse 1.2%, apply 0.7%, quotes 24.3%, detect 53.7%, ledger 20%

## Round 1 — detect
- Profiling (cProfile, 2000 replayed frames around `find_opportunities`): the stage
  spends most of its time evaluating locks that don't exist. Per evaluation it made
  ~70 `taker_fee_cents` calls (139k calls total, ~12% of cumtime through the
  venue-dispatch/validate/ceil chain), materialized `Leg` tuples for every complete
  long/short set and every structural pair before checking the edge (the two
  leg-building genexprs were ~29% of cumtime combined), then summed prices/fees back
  off the freshly built `Leg` attributes.
- Change: in `arb/detect.py`, evaluate lock edges on plain integers first and build
  `Leg`/`Opportunity` objects only when edge > 0. Added a module-level
  `_fee1(venue, price)` — an `lru_cache` over `taker_fee_cents(venue, price, 1)`
  (pure function, count=1 is the documented unit for edges) — used by long, short,
  and structural paths. Cheap prechecks skip fee math entirely when a lock is
  impossible even at zero fees (long/structural: cost >= 100; short: sum(bids) <= 100)
  — sound because both venue fee models are non-negative. Output verified
  byte-identical vs the previous implementation over the full 8000-frame bench
  stream (135,463 opportunities). Fee schedules, thresholds, SeqGap, pairing rule,
  and ledger writes untouched.
- Files touched: `arb/detect.py`.
- Before/after numbers:
  - stage p99: 126.42us -> 91.96us
  - e2e p99: 224.83us -> 188.08us (16% better)
  - verdict: ACCEPTED (tests green)

## Round 2 — quotes
- Profiling (cProfile, 3000 `LiveBooks.quotes()` calls over a 25-market book built
  from 2000 replayed frames): ~65% of stage time was re-deriving static ticker
  metadata on every call — `parse_kalshi_ticker` (regex match + `date()` +
  frozen `Fixture` construction, ~42% of cumtime with its dataclass `__init__`)
  plus `kind_for_kalshi_ticker` and their `str.split` calls — even though a
  ticker string always parses to the same result.
- Change: in `arb/kalshi_ws.py`, `LiveBooks` now caches the parsed
  (fixture, outcome, kind) triple per ticker in a `_parsed` dict (None marks a
  non-WC ticker), via a new `_ticker_meta` helper; `quotes()` reads the cache
  instead of re-parsing. Safe because tickers are immutable strings, the cache
  is bounded by the subscription's ticker set, and `Fixture` is a frozen
  dataclass. Quote output verified field-identical (all fields except `ts`) vs
  the uncached reference path over the full 8000-frame bench stream. Parsing
  logic, SeqGap guard, pairing rule, and ledger writes untouched.
- Files touched: `arb/kalshi_ws.py`.
- Before/after numbers:
  - stage p99: 55.29us -> 31.67us
  - e2e p99: 188.08us -> 161.79us (14% better)
  - verdict: ACCEPTED (tests green)

## Round 3 — ledger
- Profiling (cProfile, 4000 `PaperLedger.log_scan` calls over replayed bench
  quotes): ~84% of stage time was `sqlite3.Connection.commit` (~24us/call);
  the INSERT `execute` itself was ~2us and the Python-side spread math was
  noise. In WAL mode the default `PRAGMA synchronous=FULL` fsyncs the WAL
  file on every commit — the stage was fsync-bound, not query-bound.
- Change: in `arb/paper.py` `PaperLedger.__init__`, set
  `PRAGMA synchronous=NORMAL` alongside the existing `journal_mode=WAL`
  (the standard WAL pairing). Commits skip the per-commit WAL fsync; the WAL
  is synced at checkpoints instead. Every ledger write still happens on every
  scan (telemetry unchanged), transactions remain atomic and app-crash-safe,
  schema and all query results are identical; only OS-crash/power-loss
  durability of the most recent commits is relaxed, which is acceptable for
  a paper-trade ledger. SeqGap guard, pairing rule, and detection untouched.
- Files touched: `arb/paper.py`.
- Before/after numbers:
  - stage p99: 43.96us -> 12.88us
  - e2e p99: 161.79us -> 129.29us (20% better)
  - verdict: ACCEPTED (tests green)

## Round 4 — parse
- Profiling (cProfile + timeit, 160k `json.loads` calls over the 8000 replayed
  bench frames, 166-275 bytes each): 100% of stage time is inside stdlib
  `json` (`loads` -> `decoder.decode` -> `raw_decode` -> C `scan_once`);
  the `_json` C accelerator is active (`c_scanstring`/`c_make_scanner` both
  present). Per-frame cost is ~0.9us (delta) to ~1.3us (snapshot) — the
  stdlib floor for frames this size. No project code executes in this stage;
  it is a single `json.loads` call both in the bench (line 98) and in
  `stream_quotes` (`arb/kalshi_ws.py`).
- Change: none. The only real lever is a third-party parser (orjson/msgspec),
  which would add a binary runtime dependency and require editing the
  benchmark's own timed line to register — all to recover ~1-1.4us of a
  ~128us e2e p99 (~1%). Binding `JSONDecoder().decode` directly was measured
  at ~0.1us saved — cosmetic. Declared no realistic win per the round rules.
- Files touched: none (this log only).
- Before/after numbers: n/a (no change); stage p99 remains 1.8us, 1.3% of p99.
  Tests: 55 passed.

## Round 5 — apply
- Profiling (cProfile + wall-clock, 160k `LiveBooks.apply` calls over the 8000
  replayed bench frames): mean ~390ns/call with no hotspot — ~59% of cumtime is
  the function body's own bytecode, the rest is five C-level `dict.get`s (type/
  sid/seq/last_seq/ladder), one `_cents` (~55ns: `float()` parse + `round()`),
  and a `setdefault`. The delta path is already O(1) dict ops; snapshots are
  25 of 8000 frames and irrelevant to p50/p99.
- Change: none. The best-case variant (memoized price-string->cents dict +
  inlined `_cents` + single-lookup seq check, all at once) was measured at only
  ~20-33ns/call saved (~0.02-0.03us) — the apply stage's own p99 jitter across
  bench runs is larger (0.92-0.96us), and e2e p99 run-to-run noise is ~7us
  (129.3-136.8us), so the win is unmeasurable at both stage and e2e level.
  A price-memo dict would also grow unboundedly on live (non-bench) price
  strings for nothing observable. Declared no realistic win per the round
  rules rather than land a cosmetic change.
- Files touched: none (this log only).
- Before/after numbers: pending verify (no change expected); stage p99 remains
  ~0.96us, 0.7% of p99. Tests: 55 passed.

## Summary
Baseline e2e p99 224.83us -> final 129.29us (~42% improvement).
Final test run: `pytest -q` — 55 passed.

- Round 1 — detect (accepted): cached per-(venue, price) taker fees via a
  module-level lru_cache, evaluated edges on plain integers, and deferred
  Leg/Opportunity construction until edge > 0; stage p99 126.42us -> 91.96us,
  e2e p99 -> 188.08us.
- Round 2 — quotes (accepted): cached the parsed (fixture, outcome, kind)
  triple per ticker in LiveBooks instead of re-parsing static ticker metadata
  on every call; stage p99 55.29us -> 31.67us, e2e p99 -> 161.79us.
- Round 3 — ledger (accepted): added PRAGMA synchronous=NORMAL to pair with
  WAL, moving the per-commit fsync to checkpoint time; stage p99 43.96us ->
  12.88us, e2e p99 -> 129.29us.
- Round 4 — parse (no change): stage is a single stdlib json.loads at the C
  floor (~1.8us p99, 1.3% of e2e); only lever is a third-party parser for ~1%
  e2e gain — declined.
- Round 5 — apply (no change): ~390ns/call of O(1) dict ops with no hotspot;
  best-case micro-optimizations saved ~20-33ns, below run-to-run jitter —
  declined.

Network latency (WS inter-arrival, RTT to Kalshi) is environmental and not
addressable in code — see PLAN.md Phase 4.5 (us-east-1 deployment).
