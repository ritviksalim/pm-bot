# Phase 2.9 — Arb-detection paper trial (Kalshi × Robinhood, World Cup)

Answers one question: **do net-of-fee arbitrage opportunities exist between
Kalshi and Robinhood on World Cup match markets?** Paper only — no accounts,
no capital, no orders.

Run from **your machine** (this cloud container's egress blocks venue hosts).
Remaining window: QF Jul 9–10, SF Jul 14–15, Final Jul 19.

## Setup

```bash
cd <this repo>
python3 -m venv .venv && source .venv/bin/activate
pip install httpx websockets
```

## The two feeds

- **Kalshi**: live, automatic — public REST, no account. Discovers `KXWCGAME`
  (match result, 3-way) and `KXWCADVANCE` (advance, true binary) markets and
  polls their books.
- **Robinhood**: see `research/phase2/robinhood-data-access.md` for the data
  path decision. The always-works fallback is a **manual CSV** you fill from
  the app while watching a match:

```csv
date,team_a,team_b,outcome,kind,yes_bid,yes_ask
2026-07-09,USA,FRA,USA,advance,44,46
2026-07-09,USA,FRA,FRA,advance,53,55
2026-07-09,USA,FRA,USA,3way,38,40
2026-07-09,USA,FRA,DRAW,3way,27,29
2026-07-09,USA,FRA,FRA,3way,32,34
```

`kind`: `advance` = settles on who progresses (incl. ET/pens) — Robinhood's
"To Advance" market; `3way` = settles on the 90-minute result (Draw is an
outcome, even in knockouts) — Robinhood's "Match Winner". Confirmed: Robinhood
lists **both** per knockout match, so **enter the kind matching the market you
priced** — the detector refuses to pair mismatched kinds because they are
different underlyings. Robinhood displays full country names; use the same
3-letter codes as Kalshi (USA, BEL, FRA, …) in the CSV so fixtures pair.
The app shows a single price, not bid/ask — get executable prices from the
order ticket ("bid if selling, ask if buying") rather than the display price.

Programmatic Robinhood/Rothera feeds: two promising untested paths (legacy
LedgerX public API; RH web-page JSON) with test commands in
`research/phase2/robinhood-data-access.md` — if one works, it plugs in behind
the same feed interface and replaces the CSV.

## Commands

```bash
# one scan against live Kalshi + your manual Robinhood prices
python -m arb scan --once --rh-csv rh.csv

# continuous during a match (re-reads the CSV every 30s; keep updating it)
python -m arb scan --watch --interval 30 --rh-csv rh.csv

# after the match, settle with the real result (winner = team code or DRAW)
python -m arb settle 2026-07-09 USA FRA --winner USA

# the deliverable: opportunity counts, edge sizes, paper P&L
python -m arb report
```

Useful flags: `--min-edge 2` (book only ≥2¢ edges), `--slippage 1`
(pessimistic fill haircut per leg), `--size 100` (paper contracts per leg),
`--threshold 3` (mid-divergence alert level), `--db data/paper.db`.

## Reading the output

- `arb_long` / `arb_short` — a true lock: every outcome covered, edge is
  **net of taker fees** (Kalshi `ceil(0.07·C·P·(1−P))`; Robinhood
  `ceil(10%·p·(1−p)·C)` + 1¢/contract exchange fee per side — the higher of
  two conflicting published readings, i.e. conservative; ~3.5¢/contract at
  50¢. See `research/phase2/robinhood-data-access.md` §fees).
- `discrepancy` — venues disagree on the same outcome's mid by ≥ threshold
  but no executable lock exists. Not arbitrage; it's the market-making /
  fair-value signal, logged separately.
- Booked paper trades settle via `arb settle`; a lock's P&L is identical
  whichever team wins (that's the test that it was a real lock).

## Gate (from PLAN.md Phase 2.9)

Detector runs through ≥3 knockout matchdays → `arb report` states whether
net-of-fee arbs existed (count, edge distribution, persistence) and the paper
P&L. That result decides whether Phase 3/4 build toward arb, market making,
or both.
