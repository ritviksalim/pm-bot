# Prediction-Market HFT Bot — Phased Roadmap

## Context

Ritvik wants to build a high-frequency trading bot focused exclusively on prediction markets, with **market making** as the end-state strategy. Target venues: **Kalshi + Polymarket**, with Robinhood event contracts evaluated as a possible third (likely collapses into Kalshi — Robinhood routes event contracts through Kalshi's exchange and exposes no public trading API; to be confirmed in Phase 2).

Critical constraint: Ritvik is a **Kellogg MMP student on an F1 visa**. Whether he can do this at all — individually, or only through an entity, or not until OPT/H1B — is an open legal question that gates everything else. Hence the phase order: legality first, then platform requirements, then MVP, then speed.

Existing asset: `~/polymarket_nba.py` — a working Polymarket Gamma API reader (events, prices, volume). Reusable as the seed of the Polymarket market-data adapter in Phase 3.

Working preferences that apply here (from memory): **strict TDD** (red-green-refactor) for all code in Phases 3–4.

---

## Phase 1 — Legality & Structure Research

**Deliverable:** a written research memo with a go/no-go recommendation and an "individual vs. entity" decision, with every claim cited.

**Method:** run the `deep-research` skill on the questions below, then produce the memo. Flag clearly that this is research to bring to an immigration attorney, not legal advice — the final go/no-go on visa questions needs a professional.

Research questions:

1. **F1 visa + active trading.** Personal investing/trading is generally permitted for F1 holders (like owning stocks). But where is the line between "passive personal trading" and "unauthorized employment" or being "engaged in a trade or business"? Does high-frequency market making — thousands of trades/day, maker-program participation — cross it? What precedent/guidance exists (USCIS, SEVP, tax court "trader vs investor" doctrine)?
2. **Entity formation on F1.** Can an F1 student own an LLC? (Generally yes — passive ownership is allowed; actively *operating* one is work.) Does routing the bot through an LLC help or hurt the visa analysis? What about post-graduation OPT with a self-owned entity?
3. **Platform eligibility for visa holders.**
   - Kalshi: US-person requirement, SSN/ITIN, KYC — do F1 visa holders qualify? Any ToS restrictions on automated/API trading or non-resident aliens?
   - Polymarket (US): eligibility rules post-US-relaunch, KYC requirements, API trading terms.
   - Robinhood: F1 holders can generally open accounts with SSN — confirm for event contracts specifically.
4. **Tax treatment.** How are Kalshi event-contract and Polymarket gains taxed for a nonresident alien? (Section 1256 treatment question for CFTC contracts, 1099 forms, NRA capital-gains rules, state taxes in Illinois.)
5. **Market-maker program terms.** Kalshi's market-maker/liquidity programs and Polymarket's liquidity rewards — do they impose entity, accreditation, or minimum-capital requirements?

**Gate:** memo reviewed by Ritvik (and ideally an attorney) → decision: proceed as individual / form entity / defer until OPT. No account signups or capital committed before this gate.

---

## Phase 2 — Platform & System Requirements

**Deliverable:** a platform comparison matrix + a written system-requirements doc with a latency budget.

### 2a. Platform research (docs + web)

For each of Kalshi, Polymarket, Robinhood, compile:

- **API surface:** REST + WebSocket endpoints, official SDKs (Kalshi's API, Polymarket's CLOB API / `py-clob-client`), FIX availability, demo/sandbox environments (Kalshi has one).
- **Rate limits & access tiers:** Kalshi's tiered rate limits (basic → advanced → premier and how to qualify), Polymarket CLOB limits, order-per-second and cancel limits — these directly cap a market maker's quote refresh rate.
- **Market data:** order-book depth channels, tick granularity, snapshot vs delta feeds.
- **Fees & incentives:** Kalshi's fee formula and maker fees, Polymarket trading costs (fees, gas/relayer model for the CLOB), both venues' maker/liquidity reward programs — this determines whether market making is even profitable at small size.
- **Order types & mechanics:** limit/post-only support, cancel/replace semantics, self-trade prevention, settlement timing, collateral model (Kalshi USD vs Polymarket USDC on Polygon).
- **Robinhood specifically:** confirm whether event contracts are Kalshi-routed and whether any trading API exists. Expected outcome: drop it as a separate venue.

### 2b. Empirical latency measurement

Write small read-only probe scripts (this is where actual code starts, scratch-quality is fine):

- REST round-trip and WebSocket message-arrival latency to each venue from (a) home machine, (b) an AWS us-east-1 box — venues' infra is almost certainly US-East.
- Order-book update frequency on a few liquid markets (sports, econ data) to see how fast the book actually moves — this calibrates how "HF" the HFT needs to be. Prediction markets move in milliseconds-to-seconds, not microseconds; the doc should state the real latency target, not an equities-derived fantasy number.

### 2c. System requirements doc

- Language choice (recommendation: Python + `asyncio` for MVP and likely forever — venue rate limits, not language speed, will be the bottleneck; revisit only if measurements say otherwise).
- Deployment target (local Mac for dev, small AWS us-east-1 instance for live).
- Data capture: log every book snapshot/trade for replay + backtesting (SQLite or flat Parquet files to start).
- Latency budget table: market event → book update received → decision → order acked, per venue.

**Gate:** venues confirmed (expected: Kalshi + Polymarket), latency budget written, fee math shows market making can clear costs.

---

## Phase 3 — MVP: Order Lifecycle on 2 Venues

**Deliverable:** a bot that can, on both Kalshi (demo first, then small real) and Polymarket, **fetch a book, place a limit order, see the fill, hold a position, and close it** — driven from a CLI. No strategy yet; this is pure plumbing.

Structure (new repo, e.g. `~/code/pm-bot`):

- **`ExchangeAdapter` interface** — one abstraction both venues implement: `get_book()`, `stream_book()`, `place_order()`, `cancel_order()`, `positions()`, `balance()`. This is the load-bearing design decision; the Phase 4 strategy engine only ever talks to this interface.
- **Kalshi adapter** — against the demo environment first; graduates to production with real API keys.
- **Polymarket adapter** — market data seeded from the existing `polymarket_nba.py` Gamma logic; trading via the CLOB API (`py-clob-client`), which needs a wallet + USDC on Polygon (small amount, e.g. $50–100).
- **Safety rails from day one:** hard-coded max position size, max open orders, max orders/minute, and a kill-switch command that cancels everything. These are tested first.
- **CLI:** `pm-bot book <venue> <market>`, `pm-bot buy/sell`, `pm-bot positions`, `pm-bot flatten`.

Process: strict TDD throughout — adapter tests against recorded fixtures, then integration tests against Kalshi demo. Real-money graduation is $50–200 total, only after full lifecycle works in demo, and only after Phase 1's gate cleared it.

**Gate:** complete open→fill→close cycle executed with small real money on both venues, safety rails demonstrated (kill switch actually cancels).

---

## Phase 4 — Market-Making Algorithm & Speed

**Deliverable:** an automated market maker quoting both sides on selected markets, running unattended with monitoring.

Build in this order:

1. **Fair-value engine:** per-market fair-price estimate; for events listed on both venues, use the *other* venue's mid as a signal (cross-venue information is the retail-accessible edge).
2. **Quoting engine:** two-sided quotes around fair value with inventory skew — Avellaneda-Stoikov as the starting framework, simplified for discrete 1¢ tick books.
3. **Risk layer:** inventory caps per market and global, auto-widen/pull quotes on volatility spikes or stale data (adverse-selection guard — in prediction markets the person hitting your quote often just watched the game), event-time awareness (pull quotes near scheduled news/settlement).
4. **Replay backtester:** run the strategy against the book recordings from Phase 2/3 before live deployment.
5. **Speed pass:** persistent WebSocket book state, async cancel/replace pipeline, deploy to us-east-1, measure decision-loop latency against Phase 2 budget. Only optimize what measurements say is slow.
6. **Ops:** PnL/inventory dashboard, alerting, daily loss limit that halts trading.

**Gate (ongoing):** profitable after fees over a multi-week live sample at small size before any capital scale-up.

---

## Verification

- **Phase 1:** memo exists with citations for every claim; the `verify-weekly-report`-style standard — each factual claim traceable to a source; Ritvik signs off on go/no-go.
- **Phase 2:** probe scripts run and produce real latency numbers; comparison matrix filled from primary sources (official API docs), not blog posts.
- **Phase 3:** demonstrated live: place → fill → close on Kalshi demo, then real Kalshi + Polymarket with small money; test suite green; kill switch exercised.
- **Phase 4:** backtest on recorded data first; then live P&L tracking vs. fees over multi-week sample.

## Immediate next step on approval

Kick off Phase 1: run `deep-research` on the five legality questions and produce the memo. No accounts, no capital, no trading code until its gate clears (Phase 2's read-only research can proceed in parallel since it commits nothing).
