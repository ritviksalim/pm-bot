# Prediction-Market HFT Bot — Phased Roadmap

## Context

Ritvik wants to build a high-frequency trading bot focused exclusively on prediction markets, with **market making** as the end-state strategy. Target venues: **Kalshi + Polymarket**, with Robinhood event contracts evaluated as a possible third (likely collapses into Kalshi — Robinhood routes event contracts through Kalshi's exchange and exposes no public trading API; to be confirmed in Phase 2).

Critical constraint: Ritvik is a **Kellogg MMP student on an F1 visa**. Whether he can do this at all — individually, or only through an entity, or not until OPT/H1B — is an open legal question that gates everything else. Hence the phase order: legality first, then platform requirements, then MVP, then speed.

Existing asset: `~/polymarket_nba.py` — a working Polymarket Gamma API reader (events, prices, volume). Reusable as the seed of the Polymarket market-data adapter in Phase 3.

Working preferences that apply here (from memory): **strict TDD** (red-green-refactor) for all code in Phases 3–4.

> **Current focus (updated 2026-07-07):** Scoped down to a **single venue, Kalshi**, and to **in-platform (intra-Kalshi) arbitrage detection** — no cross-venue anything. Mode: **paper trades via a simulated ledger** (Ritvik's choice — live public Kalshi market data + local SQLite bookkeeping; no account, no demo signup, fully inside the Phase 1 gate). Robinhood and Polymarket are shelved, not deleted (code + research retained for a future two-venue revival). Scope stays **FIFA World Cup 2026 match markets** (knockout stage live through July 19). The detector finds two intra-Kalshi lock types: complete-set locks within a `KXWCGAME` 3-way or `KXWCADVANCE` binary, and structural locks across the two series (advance-YES + game-NO on the same team). This remote dev container's egress blocks Kalshi, so the trial runs from Ritvik's machine (`arb/README.md`).

**How to read this document:** each phase is a numbered list of tasks. Every task states what to do, where to look or what to produce, and what "done" means. A phase's gate must clear before the next phase commits anything irreversible (money, accounts, live orders). Volatile facts — rate-limit numbers, fee values, program terms — are deliberately written as *things to find*, not answers; anything stated as fact here (URLs, SDK names, the existence of Kalshi's demo env) was true as of writing and gets re-verified in Phase 2.

---

## Phase 1 — Legality & Structure Research

**Deliverable:** a written research memo with a go/no-go recommendation and an "individual vs. entity" decision, with every claim cited.

**Method:** run the `deep-research` skill once per task below (1.1–1.5), each pass producing a cited findings section; then assemble the memo (1.6) and take it to an attorney (1.7). Flag clearly throughout: this is research to bring to an immigration attorney, not legal advice — the final go/no-go on visa questions needs a professional.

### Tasks

**1.1 — F1 visa + active trading.**
*Question:* Personal investing is generally permitted for F1 holders, but where is the line between "passive personal trading" and "unauthorized employment" / being "engaged in a trade or business"? Does high-frequency market making — thousands of trades/day, maker-program participation — cross it?
*Sources to consult:* 8 CFR 214.2(f) (F1 employment restrictions); USCIS Policy Manual chapters on F1 employment; SEVP guidance and DSO-facing FAQs on passive income; tax-court "trader vs. investor" doctrine (the cases that define "trade or business" for trading activity — e.g., the factors: frequency, continuity, holding period, intent); any published USCIS/SEVP statements or reputable immigration-firm analyses on day trading / algorithmic trading on F1.
*Feeds memo section:* "Visa analysis — trading as employment."
*Done when:* the memo can state the governing rule, the factors that distinguish passive from active, and how HF market making maps onto each factor, all with citations.

**1.2 — Entity formation on F1.**
*Question:* Can an F1 student own an LLC (generally yes — passive ownership is allowed; actively *operating* one is work)? Does routing the bot through an LLC help or hurt the visa analysis? What changes post-graduation on OPT with a self-owned entity (including the OPT "employment related to field of study" requirement)?
*Sources:* USCIS guidance on F1/OPT self-employment; SEVP OPT policy guidance; immigration-firm analyses of founder-on-F1 structures (passive member vs. manager); Illinois LLC formation basics (cost, annual report, registered agent) for the cost side of the decision matrix.
*Feeds memo section:* "Entity options."
*Done when:* the memo has a side-by-side of {trade as individual now, form LLC now, defer to OPT/H1B} with the visa risk, cost, and operational burden of each, cited.

**1.3 — Platform eligibility for visa holders.**
*Question per venue:*
- **Kalshi:** US-person / residency requirement, SSN vs. ITIN acceptance, KYC documents required — do F1 visa holders qualify? Any ToS restrictions on automated/API trading, on non-resident aliens, or on market-making specifically?
- **Polymarket (US):** post-US-relaunch eligibility rules, state availability (Illinois specifically), KYC requirements, API/automated-trading terms.
- **Robinhood:** F1 holders can generally open brokerage accounts with an SSN — confirm this extends to event contracts. Also: does read-only use of the *unofficial* Robinhood API on one's own account breach the ToS, and with what consequence (account closure risk)? Needed by the Phase 2.9 trial if no public data path exists.
*Sources:* each venue's current Terms of Service, eligibility/FAQ pages, and account-opening flows (read, don't sign up); venue support articles on non-citizen accounts.
*Feeds memo section:* "Platform eligibility."
*Done when:* per venue: eligible / ineligible / ambiguous, with the ToS clause quoted and dated.

**1.4 — Tax treatment.**
*Question:* How are Kalshi event-contract and Polymarket gains taxed for a nonresident alien? Specifically: does Section 1256 (60/40 treatment for certain CFTC-regulated contracts) apply to Kalshi event contracts; what 1099s does each venue issue; NRA capital-gains rules (the 183-day rule, effectively-connected-income risk — note this interacts with 1.1's "trade or business" question); Illinois state tax; substantial-presence-test status as an F1 student (exempt individual years).
*Sources:* IRS Pub 519 (US Tax Guide for Aliens); Section 1256 and its definition of covered contracts; Kalshi's published tax documentation/FAQ; Polymarket tax guidance; reputable tax-practitioner analyses of event-contract taxation.
*Feeds memo section:* "Tax."
*Done when:* the memo states the expected tax character and filing obligations for each venue under both "investor" and "trader/ECI" characterizations, cited.

**1.5 — Market-maker program terms.**
*Question:* Kalshi's market-maker / liquidity-provider programs and Polymarket's liquidity-rewards program — do they impose entity, accreditation, minimum-capital, or application requirements? Does *joining* one strengthen the "this is a business" characterization from 1.1?
*Sources:* each venue's published MM/LP program pages and terms; any application forms' stated requirements.
*Feeds memo sections:* "Visa analysis" (business-characterization angle) and "Economics" (handed to Phase 2).
*Done when:* per program: entry requirements listed, and the memo flags whether program participation changes the 1.1 analysis.

**1.6 — Memo assembly.**
Fixed template:
1. Facts (who, visa status, intended activity, venues)
2. Per-question findings (1.1–1.5), every claim cited with source + date
3. Risk table: each risk × severity × likelihood × mitigation
4. Decision matrix: individual now / LLC now / defer to OPT — scored on visa risk, cost, capability
5. Recommendation (go/no-go + structure)
6. Open questions that only an attorney can answer
*Done when:* memo complete, no uncited claims.

**1.7 — Attorney review.**
Bring the memo to an immigration attorney (Kellogg's international-student office can likely refer one; many offer free initial consults). Questions the attorney must answer — the memo can't: (a) is this activity level defensible as passive on F1, (b) does the LLC structure help or hurt, (c) any SEVIS/DSO disclosure obligations.
*Done when:* attorney's answers recorded as an addendum to the memo.

**Gate:** memo reviewed by Ritvik (and ideally an attorney) → decision: proceed as individual / form entity / defer until OPT. **No account signups or capital committed before this gate.**

---

## Phase 2 — Platform & System Requirements

**Deliverable:** a platform comparison matrix + probe-measurement dataset + a written system-requirements doc with a latency budget and fee-clearance math.

### 2a. Platform comparison matrix

Build a matrix — rows below × columns {Kalshi, Polymarket, Robinhood} — filled **only from primary sources** (official docs/ToS), each cell carrying a source link and access date.

Primary source anchors (verified live as of this writing; re-verify values, not just existence):
- Kalshi API docs: `https://docs.kalshi.com` — rate limits/tiers at `https://docs.kalshi.com/getting_started/rate_limits`; demo environment: `https://demo-api.kalshi.co/trade-api/v2`
- Polymarket CLOB docs: `https://docs.polymarket.com/developers/CLOB/introduction`; official SDK: `https://github.com/Polymarket/py-clob-client`. **Caution:** Polymarket cut over to CLOB **V2** in April 2026 with no V1 backward compatibility — confirm current API version and that the SDK version installed targets it.

Matrix rows (one task each; done = cell filled + sourced):
1. **Auth model** — Kalshi: API key + request signing (confirm current scheme); Polymarket: API key + wallet-based order signing (EIP-712 via Polygon proxy wallet). What credentials must exist before the first API call?
2. **API surface** — REST + WebSocket endpoints, official SDKs, FIX availability, demo/sandbox environments.
3. **Rate limits & tiers** — Kalshi's token-bucket budgets per tier (Basic → Advanced → the earned tiers) and *how to qualify for upgrades*; Polymarket order-rate and connection limits (orders/min, WS connections per IP, subscriptions per connection). Record the numbers with dates — these directly cap quote-refresh rate and are the likely system bottleneck.
4. **Market data** — order-book depth channels, snapshot vs. delta feeds, tick granularity, documented staleness/heartbeat behavior.
5. **Order types & mechanics** — limit/post-only support, cancel/replace semantics, self-trade prevention, order expiration/TIF options.
6. **Fees** — Kalshi's fee formula **worked out numerically at 1¢–99¢ prices** (fees are price-dependent; tabulate, don't summarize); Polymarket trading costs (taker/maker fees, gas/relayer model under the current CLOB version); maker rebates on both.
7. **Maker / liquidity programs** — entry requirements, quoting obligations, reward mechanics (from 1.5, refreshed).
8. **Settlement & collateral** — Kalshi USD balances vs. Polymarket USDC-on-Polygon; settlement timing after event resolution; withdrawal friction.
9. **Robinhood disposition** — confirm event contracts are Kalshi-routed and that no public trading API exists (check developer docs + help center). Expected outcome: **drop as a separate venue**; record the confirmation and close the column.

### 2b. Empirical measurement (first code — scratch-quality is fine, but outputs are schema'd)

**2b.1 — `probe_rest_latency.py`.** Timestamped REST round-trips (public market-data endpoints only — no auth, no orders) to each venue. ≥1,000 requests per venue per run, ≥3 runs on different days/times, from (a) home machine and (b) an AWS us-east-1 box. Output CSV: `venue, endpoint, run_location, ts_sent, ts_recv, rtt_ms, http_status`. *Done when:* p50/p90/p99 per venue×location tabulated.

**2b.2 — `probe_ws_book.py`.** Connect to each venue's order-book WebSocket on live **World Cup match markets** (plus 1–2 non-WC liquid markets for baseline), log message inter-arrival times and book-change magnitude for ≥1 hour per market. Output: `venue, market, ts, msg_type, best_bid, best_ask, depth_change`. *Done when:* we can state how often the book actually moves — this calibrates how "HF" the bot must be. Prediction markets move in milliseconds-to-seconds, not microseconds; the requirements doc must state the *measured* latency target, not an equities-derived fantasy number.

**2b.3 — `record_books.py` (book-recording harness).** Continuous capture of full book snapshots + trades on **all live World Cup match markets** per venue to Parquet (or SQLite), designed to run for days unattended (reconnect logic, gap markers). Time-critical: the tournament ends July 19, 2026 — every un-recorded knockout match is training/backtest data lost forever. **This dataset is a named dependency of Phase 4.4's backtester** — start recording early and keep it running through Phases 3–4. *Done when:* ≥1 week of clean recordings per venue with documented schema.

### 2c. System-requirements doc

Template to fill:
1. **Venue decision** — from 2a: which venues proceed (expected: Kalshi + Polymarket).
2. **Latency budget table** — per venue: market event → feed message received → decision computed → order acked; fill "received" and "acked" columns from 2b measurements, set targets for the decision column.
3. **Language & runtime decision record** — recommendation: Python + `asyncio` for MVP and likely forever; venue rate limits, not language speed, will bind. Record the 2b evidence for/against; revisit only if measurements say otherwise.
4. **Deployment target** — local machine for dev; small AWS us-east-1 instance for live (venues' infra is almost certainly US-East; 2b confirms the location advantage).
5. **Data capture plan** — 2b.3 harness promoted to a permanent component; retention and storage-size estimate.
6. **Fee-clearance worksheet** — the go/no-go math: for each venue, using 2a row 6 fees and 2a row 7 rebates, compute the minimum captured spread (in ¢) needed to break even at realistic size and fill-rate assumptions, across the 1¢–99¢ price range. State the numeric threshold: if typical observed spreads on target markets (from 2b.2 data) don't exceed breakeven spread with margin, market making at retail size fails here and the plan stops or pivots.

**Gate:** venues confirmed (expected: Kalshi + Polymarket); latency budget written from measured numbers; fee-clearance worksheet shows market making can clear costs on at least one venue. All three artifacts (matrix, measurements, requirements doc) exist and are sourced.

---

## Phase 2.9 — In-Platform Arb-Detection Paper Trial (Kalshi only, World Cup)

**Question it answers:** do net-of-fee arbitrage opportunities exist *within* Kalshi's own World Cup match markets — how big, how often, how long-lived? The answer decides whether Phase 3/4 build toward arbitrage, market making, or both.

**Mode:** paper only, **simulated ledger** — live Kalshi market data in, local SQLite bookkeeping out. No capital, no orders. *Gate relaxation (Ritvik, 2026-07-06):* a Kalshi account + API key is permitted for **read-only** market-data access (`scan --ws` streams the order-book WebSocket, which requires auth); order placement stays behind the Phase 1 gate.

**Three intra-Kalshi lock types + one measured signal** (separate order books misprice relative to each other):
1. **Complete-set lock** — `KXWCGAME` 3-way (USA/DRAW/FRA) or `KXWCADVANCE` binary (the two teams' advance markets): buy YES on every outcome when asks sum < $1 − fees (long); buy NO on every outcome when YES bids sum > $1 + fees (short).
2. **Structural lock** — across the two series: winning in regulation implies advancing, so `ADVANCE YES(team)` + `GAME NO(team)` pays ≥ $1 in every branch (win-reg 100+0, advance-via-pens 100+100, out 0+100). Fires when the pair costs < $1 − fees. The penalties branch is a jackpot (both legs pay), so a structural trade's realized P&L is large on a tie-then-pens and ~the edge otherwise — always ≥ cost.
3. **Upper-bound structural lock** — the mirror constraint (P(advance) ≤ P(win reg) + P(tie)): `GAME YES(team)` + `TIE` + `ADVANCE NO(team)` pays 100/100/200/100 across the four branches; fires when the advance book is overpriced vs the game book.
4. **Maker-legged near-lock** *(signal, never booked)* — a long set that locks only if one leg rests at bid+1 at Kalshi's $0 maker fee; tracked as fill-or-expire paper trials measuring fill rate and realized edge (the empirical bridge to Phase 4's maker strategy). Locks are sized by executable depth from the WS ladders, and the report tracks per-kind opportunity persistence (lifetime of each lock).

Components (in `arb/`, strict TDD, 37 tests green):
- **Quote model + pairing** with the settlement-kind guard: regulation 3-way legs never mix with advance binaries when forming a complete set (different underlyings). Kalshi WC discovery reuses `probes/venues.py` (`KXWCGAME`, `KXWCADVANCE`).
- **Detector** (`arb/detect.py`): the two lock types above; fees via `arb/fees.py` (Kalshi `ceil(0.07·C·P·(1−P))`, maker $0). The cross-venue discrepancy path remains in code but is inert with single-venue data.
- **Paper ledger** (`arb/paper.py`): logs every opportunity + per-scan spread telemetry (so "no arbs, books were tight" is a reportable answer), books locks at displayed ask (+slippage haircut), settles per-leg by settlement kind. `settle --auto` reads Kalshi's own market results (`arb/results.py`); manual `--advancer/--regulation` is the fallback.

**Run:** from Ritvik's machine (`python -m arb scan --watch` during live matches; container egress blocks Kalshi). Remaining knockout schedule: QF Jul 9–10, SF Jul 14–15, Final Jul 19.

**Gate:** detector runs through **≥3 knockout matchdays**; `report` states whether intra-Kalshi arbs existed (count, edge distribution, persistence by kind) plus observed-spread context, and paper P&L. Outcome feeds the Phase 3/4 strategy choice.

**Shelved (retained in repo):** Robinhood/Rothera spike (`research/phase2/robinhood-data-access.md`) and Polymarket. **Un-shelved (2026-07-07):** the cross-venue detector — ForecastEx (IBKR's CFTC-regulated DCM, flat $0.01/contract fee) added as a second venue via `scan --forecastex` (TWS API through IB Gateway, read-only; needs an IBKR account + Forecast Contracts permission on Ritvik's side).

---

## Phase 3 — MVP: Order Lifecycle on 2 Venues

**Deliverable:** a bot that can, on both Kalshi (demo first, then small real) and Polymarket, **fetch a book, place a limit order, see the fill, hold a position, and close it** — driven from a CLI. No strategy yet; this is pure plumbing.

Process: **strict TDD throughout** — red-green-refactor; adapter unit tests against recorded fixtures, then integration tests against Kalshi demo. Milestones in order, each with a done-criterion:

**3.0 — Repo scaffold.** New repo `~/code/pm-bot`: `pyproject.toml`, `pytest`, `src/pm_bot/` layout, `ruff`/`mypy`, `.env`-based secrets (never committed). *Done when:* `pytest` runs green on a trivial test and a `make test` (or equivalent) loop exists.

**3.1 — Core models + `ExchangeAdapter` interface.** Venue-agnostic types: `Market`, `Book` (bids/asks as price→size), `Order` (id, market, side, price, size, status), `Fill`, `Position`, `Balance`; prices as integer cents / probability ticks — **no floats for money**. The interface both venues implement:

```python
class ExchangeAdapter(Protocol):
    async def get_book(self, market_id: str) -> Book: ...
    async def stream_book(self, market_id: str) -> AsyncIterator[Book]: ...
    async def place_order(self, order: OrderRequest) -> Order: ...
    async def cancel_order(self, order_id: str) -> None: ...
    async def cancel_all(self) -> None: ...
    async def get_positions(self) -> list[Position]: ...
    async def get_balance(self) -> Balance: ...
```

This is the load-bearing design decision; the Phase 4 strategy engine only ever talks to this interface. *Done when:* models + interface are unit-tested (serialization, price arithmetic) and frozen.

**3.2 — Safety rails (built and tested BEFORE any live adapter).** A `RiskGuard` wrapper that every adapter call passes through — no code path can bypass it: hard-coded max position size per market, max total exposure, max open orders, max orders/minute, and a **kill switch** (`flatten`) that cancels all orders and optionally closes positions. *Done when:* tests prove each limit blocks the violating call and the kill switch cancels everything, including under simulated partial-failure (some cancels error).

**3.3 — Kalshi adapter (demo first).** Implement `ExchangeAdapter` against `https://demo-api.kalshi.co/trade-api/v2` (auth per 2a row 1). Unit tests against recorded response fixtures; then a live integration test suite against demo: fetch book → place deep out-of-the-money limit → confirm resting → cancel → place crossing order → confirm fill → close. *Done when:* the full open→fill→close cycle passes repeatedly against demo, and the same code runs against production endpoints behind a config flag (not yet exercised with money).

**3.4 — Polymarket adapter.** Market data seeded from the existing `~/polymarket_nba.py` Gamma-API logic; trading via the CLOB API using `py-clob-client` (confirm the installed version targets the current CLOB version per 2a). Explicit setup sub-steps: (a) create a dedicated wallet, (b) fund with small USDC on Polygon (~$50–100 total, plus a few dollars of POL for gas), (c) set token allowances for the exchange contracts, (d) generate API creds from the wallet. Polymarket has no demo env — its integration tests use tiny real orders at prices that can't fill, then one deliberate small fill. *Done when:* same lifecycle cycle as 3.3 demonstrated with minimal real size.

**3.5 — CLI.** `pm-bot book <venue> <market>`, `pm-bot buy|sell <venue> <market> <price> <size>`, `pm-bot orders`, `pm-bot positions`, `pm-bot flatten [venue]`. Thin layer over the adapters — no logic in the CLI. *Done when:* every Phase 3 acceptance action can be driven from the CLI.

**3.6 — Real-money graduation checklist.** Preconditions, all required: Phase 1 gate cleared with the chosen structure in place; Kalshi demo lifecycle green for a week of repeated runs; risk limits reviewed and set to graduation values (total budget $50–200 across both venues); kill switch drilled. Then execute the acceptance cycle with real money on both venues.

**Gate:** complete open→fill→close cycle executed with small real money on both venues; safety rails demonstrated (kill switch actually cancels, live); test suite green.

---

## Phase 4 — Market-Making Algorithm & Speed

**Deliverable:** an automated market maker quoting both sides on selected markets, running unattended with monitoring.

Build in this order — each milestone has acceptance criteria and lands behind the 3.2 risk layer:

**4.1 — Fair-value engine.** Inputs: own venue's book + the *other* venue's book for cross-listed events (cross-venue information is the retail-accessible edge). Output: per-market fair price + confidence/staleness indicator. *Accepted when:* on recorded data (2b.3), fair-value tracks subsequent mid-price moves better than naive own-mid — measured, not asserted.

**4.2 — Quoting engine.** Two-sided quotes around fair value with inventory skew — Avellaneda-Stoikov as the starting framework, simplified for discrete 1¢ tick books. Explicit parameters: base half-spread, inventory-skew coefficient, quote size, requote threshold (don't churn cancels for sub-tick fair-value moves — rate limits from 2a are the budget). *Accepted when:* in replay (4.4), quotes respect tick constraints, never cross, skew correctly with inventory, and stay within the venue's measured rate budget.

**4.3 — Risk layer (strategy-level, on top of 3.2).** Named triggers, each individually tested: per-market and global inventory caps; stale-data pull (no book update for N seconds → cancel quotes — in prediction markets the person hitting a stale quote often just watched the game); volatility widen/pull on book-velocity spikes; event-time blackout windows (pull quotes near scheduled news, game end, settlement). *Accepted when:* each trigger fires in replayed scenarios engineered to trip it.

**4.4 — Replay backtester.** Replays 2b.3/Phase 3 recordings through the full 4.1–4.3 stack with a fill model (queue-position-naive is fine to start; be pessimistic). Metrics: PnL after fees (fee formulas from 2a), fill rate, adverse-selection markout (mid-move N seconds after our fills). *Accepted when:* strategy is profitable after fees on recorded data across multiple markets and weeks, and the markout number is understood. **No live deployment before this.**

**4.5 — Speed pass.** Persistent WebSocket book state (no REST polling in the hot path), async cancel/replace pipeline, deploy to AWS us-east-1. Measure the decision loop (feed msg → order sent) against the Phase 2 latency budget. Optimize **only** what measurements say is slow. *Accepted when:* measured loop meets the budget.

**4.6 — Ops.** PnL + inventory dashboard, alerting (fill anomalies, connectivity loss, risk-trigger fires), and a **daily loss limit that automatically halts trading and flattens**. *Accepted when:* halt has been exercised live (deliberately triggered at a tiny threshold).

**Gate (ongoing):** profitable after fees over a multi-week live sample at small size — concretely: ≥3 weeks live, a predefined minimum fill count for significance (set it before starting, e.g. ≥500 fills), PnL after fees > 0 with no single-day blowup exceeding the daily loss limit — **before any capital scale-up.**

---

## Verification

- **Phase 1:** memo exists with a citation for every claim (each factual claim traceable to a source with date); decision matrix filled; attorney addendum recorded; Ritvik signs off on go/no-go.
- **Phase 2:** matrix cells all filled from primary sources (official docs/ToS, not blog posts) with access dates; probe CSVs/Parquet exist with the schemas above and real numbers; fee-clearance worksheet computes a breakeven spread and compares it to observed spreads.
- **Phase 3:** test suite green; demonstrated live: place → fill → close on Kalshi demo, then real Kalshi + Polymarket with small money (3.6 checklist); kill switch exercised live.
- **Phase 4:** backtest (4.4) profitable on recorded data before live; each risk trigger unit-exercised; live P&L after fees tracked over the multi-week sample against the gate's predefined criteria.

## Immediate next step on approval

Kick off Phase 1: run `deep-research` passes on tasks 1.1–1.5 and assemble the memo (1.6). No accounts, no capital, no trading code until its gate clears — with two exceptions that commit nothing: Phase 2's read-only doc research (2a) may proceed in parallel, and the 2b probe/recording scripts may run since they touch only public market-data endpoints.
