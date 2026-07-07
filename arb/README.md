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

## Setup

```bash
cd <this repo>
python3 -m venv .venv && source .venv/bin/activate
pip install httpx
```

## Commands

```bash
# watch live Kalshi WC books, book paper trades on any lock found
python -m arb scan --watch --interval 30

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
haircut per leg), `--min-edge 2` (only book ≥2¢ edges), `--db data/paper.db`.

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
