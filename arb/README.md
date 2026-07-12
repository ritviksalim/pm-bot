# Phase 2.9 — Kalshi-only arbitrage paper trial (World Cup)

Answers one question: **do net-of-fee arbitrage opportunities exist *within*
Kalshi's World Cup match markets?** Single venue, paper only — no account, no
capital, no orders. Live public Kalshi market data feeds a detector; "trades"
are booked in a local SQLite ledger and settled against real match results.

Run from **your machine** (this cloud container's egress blocks Kalshi).
Remaining window: QF Jul 9–10, SF Jul 14–15, Final Jul 19.

## What counts as an in-platform arb here

Two lock types, both entirely inside Kalshi:

1. **Complete-set lock** — the legs of one market are separate order books:
   - `KXWCGAME` (3-way): buy YES on USA + DRAW + FRA; if the asks sum below
     $1 (net of fees), exactly one pays $1 → locked profit. Mirror: buy NO on
     all three when their YES bids sum above $1.
   - `KXWCADVANCE` (binary): the two teams' "to advance" markets are a
     complete set (exactly one advances) — same logic across the two books.
2. **Structural lock** — across the two series for the same match: winning in
   regulation *implies* advancing, so `ADVANCE YES(team)` + `GAME NO(team)`
   pays ≥ $1 in every branch (win-in-reg 100+0, advance-via-ET/pens 100+100,
   eliminated 0+100). Fires when the two legs cost < $1 net of fees. The
   advance-via-penalties branch is the jackpot (both legs pay) — so a booked
   structural trade's realized P&L is large when a tie goes to penalties and
   small (~the edge) when it's decided in regulation. Either way ≥ the cost.
3. **Upper-bound structural lock** (`arb_structural_ub`) — the other side of
   the constraint `P(win reg) ≤ P(advance) ≤ P(win reg) + P(tie)`: when the
   advance market gets too *expensive*, buy `GAME YES(team)` + `TIE` +
   `ADVANCE NO(team)`. Branches pay 100 / 100 / 200 / 100 (the jackpot is
   tie-then-the-OTHER-team-advances).

Plus one measured **signal** (never booked as an arb — it carries leg risk):

4. **Maker-legged near-lock** (`maker_near_lock`) — a long set that misses at
   taker prices but locks if ONE leg rests at bid+1 with Kalshi's $0 maker
   fee. The ledger tracks each as a resting *trial*: it "fills" when the
   market later trades down to the rest price (proxy: best ask ≤ rest price),
   recording the completion cost of the other legs at that moment. The report's
   fill rate + realized-vs-theoretical edge measure whether patient maker
   pricing is real alpha here — the empirical on-ramp to Phase 4.

**Depth-aware sizing:** with the WebSocket feed, every lock carries the
executable size at the quoted levels (min across legs); paper trades book
`min(--size, executable)`. REST/CSV feeds have no depth → paper size, as before.
**Persistence:** the report shows per-kind episode counts and lifetimes
(median/max seconds a lock stayed visible) — a 0s flash is probably
unfillable; a long-lived lock is real.

## Setup

```bash
cd <this repo>
python3 -m venv .venv && source .venv/bin/activate
pip install httpx cryptography websockets
```

### Optional: WebSocket mode (API key, still read-only)

REST polling (`--watch`) snapshots books every N seconds and misses locks
that appear and vanish in between. With a Kalshi API key, `scan --ws`
streams every book change in real time. No orders are ever sent; the key is
used only to authenticate the market-data WebSocket. The free Basic tier
(200 reads/sec) is far more than this needs — no premium tier required.

1. Create a Kalshi account, then at `kalshi.com/account/profile` → API Keys
   → Create New API Key. Save the private key immediately (shown once).
2. Store the key and set credentials in `.env` at the repo root
   (gitignored, as is `*.pem`):

```bash
# .env
KALSHI_API_KEY_ID=<your key id>
KALSHI_PRIVATE_KEY_PATH=kalshi-key.pem
```

### Optional: ForecastEx (IBKR) cross-venue detection

`scan --forecastex` merges ForecastEx WC quotes into every evaluation,
activating the cross-venue detectors (discrepancy alerts + cross-venue
complete-set/structural locks). ForecastEx fees are $0.01/contract flat —
cheapest exactly where Kalshi's fee curve peaks, so cross-venue locks clear
fees more easily than intra-Kalshi ones. Read-only; no orders.

Needs an IBKR account (no capital required) — there is no public ForecastEx
data feed:
1. Open/log into IBKR, apply for Forecast Contracts trading permission.
2. Install IB Gateway, log in, enable API access
   (Configure → Settings → API → Enable ActiveX and Socket Clients;
   default port 4001 live / 4002 paper).
3. `pip install ib_async`, then `python -m arb scan --ws --forecastex`.

Contract discovery matches FORECASTX descriptions against fixtures already
tracked on Kalshi (same match + date only); unmatched contracts are logged,
never guessed. **Verify the matcher against live contract descriptions on
first connect** — the shapes in `arb/forecastex_feed.py` follow public
ForecastTrader listings and may need a tweak.

### Optional: The Odds API (sportsbook cross-venue signal)

`scan --oddsapi` pulls fixed-odds sportsbook prices (DraftKings, FanDuel,
BetMGM, ...) for the World Cup from [The Odds API](https://the-odds-api.com)
and merges them as **signal-only** quotes. These books are *not*
programmatically tradeable, so an `odds:*` quote can raise a cross-venue
**discrepancy** against Kalshi but is never a booked leg (enforced in
`arb/detect.py`).

Normalization (`arb/oddsapi_feed.py`): each book's three-way decimal odds
become implied probabilities, are **de-vigged** (divided by the overround so
the set sums to ~100), then rounded to integer YES-cents — the same unit every
other feed emits. A book has no order book, so it is stored as a zero-width
point quote at its de-vigged fair probability.

1. Get a free key at `the-odds-api.com` (500 credits/mo covers hours of
   polling; `scan` polls at most every 30s to conserve credits).
2. Add it to `.env` (gitignored, alongside the Kalshi creds):
   ```bash
   ODDS_API_KEY=<your key>
   ```
3. `python -m arb scan --watch --oddsapi` (add `--odds-regions us,uk` to widen).

## Commands

By default `scan` reports **inter-book (cross-venue) opportunities only** —
single-venue (intra-book) locks are suppressed. Pass `--include-intra-book`
to also surface within-one-venue locks.

```bash

```bash
# watch live Kalshi WC books, book paper trades on any lock found
python -m arb scan --watch --interval 30

# same, but streaming every book change over WebSocket (needs .env creds)
python -m arb scan --ws

# one-shot, or replay a saved CSV offline (see format below)
python -m arb scan --once
python -m arb scan --once --kalshi-csv snapshot.csv

# settle automatically from Kalshi's own market results (read-only API)
python -m arb settle --auto

# ...or settle a fixture by hand (advancer incl. ET/pens; regulation = 90-min)
python -m arb settle 2026-07-09 USA FRA --advancer USA --regulation DRAW

# the deliverable
python -m arb report
```

Flags: `--size 100` (paper contracts/leg), `--slippage 1` (pessimistic fill
haircut per leg), `--min-edge 2` (only book ≥2¢ edges), `--db data/paper.db`,
`--oddsapi` (+`--odds-regions`) merge sportsbook signal, `--include-intra-book`
re-enable single-venue locks, `--threshold 3` cross-venue discrepancy cents.

## Reading the report

- `opportunities_by_kind` — `arb_long` / `arb_short` (complete-set) and
  `arb_structural` counts. Zero across a matchday is a real result: Kalshi's
  own books didn't misprice.
- `avg_spread_cents` / `min_spread_cents_seen` — spread context from every
  scan, so "no arbs because books were tight" is distinguishable from "never
  had data." This is why `scan` logs telemetry even when nothing fires.
- `total_pnl_cents` — realized paper P&L on settled locks.

## Offline CSV format (for testing / replay)

```csv
date,team_a,team_b,outcome,kind,yes_bid,yes_ask
2026-07-09,USA,FRA,USA,3way,36,38
2026-07-09,USA,FRA,DRAW,3way,23,25
2026-07-09,USA,FRA,FRA,3way,28,30
2026-07-09,USA,FRA,USA,advance,44,46
```
`kind`: `3way` (KXWCGAME, regulation) or `advance` (KXWCADVANCE, incl.
ET/pens); `outcome`: team code or `DRAW`.

## Gate (PLAN.md Phase 2.9)

Runs through ≥3 knockout matchdays → `report` states whether intra-Kalshi
arbs existed (count, edge distribution, persistence by kind) plus the
observed-spread context. That decides whether Phase 3/4 pursue arbitrage,
market making, or both.

## Shelved (not deleted)

Cross-venue work — Robinhood/Rothera (`research/phase2/robinhood-data-access.md`),
Polymarket, the CSV feed's second-venue use, and the dormant cross-venue
discrepancy detector — stays in the repo for a future two-venue revival
(e.g. if Robinhood's Agentic MCP ships event contracts). The single-venue
detector does not use it.
