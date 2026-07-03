# Phase 2a — Platform Comparison Matrix (World Cup match-winner scope)

Compiled 2026-07-03. **Method caveat:** `docs.kalshi.com`, `help.kalshi.com`, `kalshi.com`, `docs.polymarket.com`, `help.polymarket.com`, and `polymarket.com` all block automated fetching (403), so claims sourced to those URLs were extracted via search-result snippets of the official pages, not direct page reads — they are marked *[primary-ref]*. Directly fetched primary sources (PyPI, GitHub raw) are *[primary]*. Third-party guides are *[secondary]*. Everything volatile (limits, fees, program terms) must be re-verified from an unblocked network before Phase 3 — see "Re-verify before Phase 3" at the end.

## 0. Headline findings

1. **🚨 Polymarket US blocks Illinois.** Polymarket's regulated US product is unavailable in ~8 states including **Illinois** (plus AZ, MA, MD, MI, MT, NV, OH) *[secondary — predscope.com/guide/polymarket-us; startpolymarket.com/countries/united-states — accessed 2026-07-03; no official state list published]*. The international crypto CLOB geoblocks US IPs (`polymarket.com/api/geoblock`) and VPN use violates ToS *[primary-ref — docs.polymarket.com/api-reference/geoblock; help.polymarket.com article 13364163]*. Read-only market data works from US IPs, so recording and research are fine — but **trading Polymarket from Evanston, IL may be impossible regardless of what Phase 1 says about visas.** This becomes a first-order Phase 1 question.
2. **"Someone wins, someone loses" maps to different contracts than the default match market on both venues.** Match-result markets settle at the end of regulation and include a Draw outcome even in knockouts; the true binary is the separate "to advance" contract (§9).
3. Fee math strongly favors maker flow on both venues: maker fills are free on Kalshi (outside a listed maker-fee series set) and free-plus-rebated on Polymarket sports (§7).
4. Both venues are running **World-Cup liquidity incentive programs right now** — Kalshi's retail Liquidity Incentive Program (through 2026-09-01) and Polymarket's WC rewards (through 2026-07-19) (§8).

## 1. Matrix at a glance

| Row | Kalshi | Polymarket (intl. CLOB) |
|---|---|---|
| Regulator / venue type | CFTC DCM (KalshiEx) + own DCO (Kalshi Klear) | Crypto CLOB (non-US) + separate CFTC DCM US stack (QCEX) |
| US/IL access | Yes (US persons; visa Q → Phase 1) | **US product: Illinois blocked**; crypto CLOB: US-geoblocked |
| Auth | API key ID + RSA-PSS request signing | L1 wallet EIP-712 + L2 API key HMAC; CLOB **V2** since 2026-04-28 |
| REST base | `api.elections.kalshi.com/trade-api/v2` | `clob.polymarket.com` + `gamma-api.polymarket.com` (discovery) |
| WebSocket | `…/trade-api/ws/v2`; book channel **requires auth**; 5 conns/user | `ws-subscriptions-clob.polymarket.com/ws/market` public; user channel authed |
| Demo/sandbox | Yes — demo.kalshi.co, own keys | No hosted sandbox found; SDK supports Polygon Amoy (80002) |
| SDK | `kalshi-python-sync` v3.22.0 (2026-06-23, official, Py≥3.13) | `py-clob-client-v2` v1.0.2 (2026-07-02); old client archived |
| Rate limits (order path) | Token bucket by tier; Basic = 100 write tokens/s; order=10, cancel=2 tokens | POST /order 3,500/10s burst, 36k/10min; DELETE 3,000/10s |
| Order types | Limit; GTC/GTT/IOC/FOK; **post-only**; amend; batch (25); STP modes | GTC/GTD/FOK/FAK; **post-only (V2)**; cancel+repost only; batch (15) |
| Taker fee (WC match) | ceil(0.07·C·P·(1−P)) — 1.75¢/contract max @50¢ | sports 0.03·shares·p·(1−p) — 0.75¢/share max @50¢ |
| Maker fee | $0 (unless series on maker-fee list — verify for KXWC*) | $0 + **25% rebate of taker fees** |
| Maker programs | DMM (agreement) + retail Liquidity Incentive Program (no agreement, thru 2026-09-01) | Liquidity rewards, auto-eligible; **WC program thru 2026-07-19**, Pre/Live per game |
| Collateral | USD, fully collateralized, no margin | **pUSD** on Polygon (V2; 1:1 USDC-backed); allowances required |
| Settlement speed | determination 1–12h (≤48h) + ~3h to cash | UMA oracle ~2h undisputed; sports may resolve in minutes (Chainlink-assisted) |
| WC binary contract | **KXWCADVANCE** (advance incl. ET/pens); KXWCGAME = 3-way regulation | "to advance/qualify" binaries; match markets = 3-way with Draw |
| WC discovery | `GET /markets?series_ticker=KXWCGAME\|KXWCADVANCE` | Gamma `GET /events?tag_id=102232&closed=false` |

Detail + sources below. Section numbers match the research protocol.

## 2. Auth

**Kalshi:** sign `timestamp_ms + METHOD + path` (path includes `/trade-api/v2`, excludes query string) with RSA-PSS (SHA-256, MGF1-SHA256, salt=32); headers `KALSHI-ACCESS-KEY`, `KALSHI-ACCESS-TIMESTAMP`, `KALSHI-ACCESS-SIGNATURE`. Key pair generated in account profile; private key shown once. Public market data (markets, orderbook, candlesticks) needs **no auth**; `/portfolio/*` does. *[primary-ref — docs.kalshi.com/getting_started/api_keys and quick_start_authenticated_requests, accessed 2026-07-03]*

**Polymarket (CLOB V2):** L1 = EIP-712 signature ("ClobAuthDomain", v1, chainId 137) to create/derive API creds; L2 = HMAC-SHA256 with key/secret/passphrase on trade endpoints (`POLY_ADDRESS`, `POLY_SIGNATURE`, `POLY_TIMESTAMP`, `POLY_API_KEY`, `POLY_PASSPHRASE`). `signature_type`: 0=EOA, 1=Magic proxy, 2=Gnosis Safe proxy (+ new type 3 "Deposit Wallet"). Pre-first-order: fund Polygon wallet (native USDC/USDC.e → wrapped to pUSD), set allowances (collateral, CTF, Exchange). **V2 cutover 2026-04-28, no backward compat:** order struct dropped nonce/feeRateBps/taker/expiration, added timestamp/metadata/builder; EIP-712 order domain v1→v2; all open orders wiped at cutover; REST/WS URLs unchanged. *[primary — github.com/Polymarket/agent-skills authentication.md (raw, fetched); primary-ref — help.polymarket.com article 14762452; secondary — tradoxvps.com/polymarket-v2-migration-guide, laikalabs.ai; all accessed 2026-07-03]* ⚠️ agent-skills repo partially predates V2 (still lists USDC.e-era contract addresses) — V2 Exchange addresses UNVERIFIED, reconcile against docs.polymarket.com/v2-migration.

## 3. API surface

**Kalshi:** REST `https://api.elections.kalshi.com/trade-api/v2` (pinned by the official SDK *[primary — pypi.org/project/kalshi-python-sync, fetched 2026-07-03]*); docs also show `external-api.kalshi.com` and demo `external-api.demo.kalshi.co` *[primary-ref]*. WS `wss://api.elections.kalshi.com/trade-api/ws/v2` (demo: `demo-api.kalshi.co`); channels: public `ticker`, `trade`, `market_lifecycle_v2`; **authed** `orderbook_delta` (+`orderbook_snapshot`), `fill`, `market_positions`; subscribe `{"id":n,"cmd":"subscribe","params":{"channels":[…],"market_tickers":[…]}}`; **5 WS connections/user**. FIX 4.4 available via institutional@kalshi.com (shares rate buckets with REST). Demo env: demo.kalshi.co with its own keys. SDKs: `kalshi-python-sync`/`-async` v3.22.0 (official, proprietary license, **requires Python 3.13+**); legacy `kalshi-python` deprecated. *[primary-ref — docs.kalshi.com quick_start_websockets, fix, demo_env; primary — PyPI; accessed 2026-07-03]*

**Polymarket:** REST `clob.polymarket.com` (V2-unchanged); Gamma `gamma-api.polymarket.com` (no auth; `/events`, `/markets`, `/tags`, `/sports`; limit≤500); Data-API `data-api.polymarket.com` (trades/positions, no auth); relayer `relayer-v2.polymarket.com`. WS market channel (public, subscribe by token ids), user channel (authed, by condition ids), sports channel `wss://sports-api.polymarket.com/ws` (all live games, no subscribe). Market-channel events: `book` (snapshot), `price_change` (delta), `last_trade_price`, `tick_size_change`, opt-in `best_bid_ask`. Heartbeats: client PING/10s (market/user); sports: server ping/5s, PONG within 10s. SDK: `py-clob-client-v2` v1.0.2 (2026-07-02) *[primary — PyPI, fetched]*; old `py-clob-client` archived 2026-05-11; Polymarket recommends unified `py-sdk` for new work. *[primary — github.com/Polymarket/agent-skills websocket.md, market-data.md (raw, fetched 2026-07-03)]*

## 4. Rate limits

**Kalshi** (token bucket; sustained rate = budget ÷ cost; 429 has no penalty; `GET /account/limits` shows yours): tiers Basic → Advanced (self-serve upgrade endpoint) → Expert/Premier/Paragon/Prime/Prestige (earned from trailing-30-day volume share, reviewed daily). Budgets (tokens/s, read/write): Basic 200/100, Advanced 300/300, Premier 1000/1000, Paragon 2000/2000, Prime 4000/4000 (Expert/Prestige unverified). Costs: default read 10; **create order 10/order; cancel 2/order**; batches billed per item and must fit the bucket whole (25-order batch = 250 tokens). Bucket capacity ≈1–2s of budget → burst ≈2×. Practical MM ceiling at **Basic: ~10 new orders/s or ~50 cancels/s** (shared write bucket); Advanced: 30/s. *[primary-ref — docs.kalshi.com/getting_started/rate_limits; secondary — zuplo.com/learning-center/kalshi-api; accessed 2026-07-03]*

**Polymarket** (Cloudflare, sliding windows, throttled-not-rejected): CLOB general 9,000/10s; **POST /order 3,500/10s burst, 36,000/10min sustained (~60/s)**; DELETE /order 3,000/10s, 30,000/10min; batch endpoints 1,000/10s; book/price/midpoint reads 1,500/10s; Gamma soft ~30 req/s. WS ~500 subscriptions/connection (undocumented; >500 → snapshots silently missing; nautilus_trader caps 200). *[primary-ref — docs.polymarket.com/api-reference/rate-limits via snippets; secondary — nautilus_trader Polymarket integration doc (raw, fetched), as of 2026-05-06; accessed 2026-07-03]*

**Comparison:** Polymarket's order-path headroom (~60 orders/s) dwarfs Kalshi Basic (~10/s). On Kalshi, tier upgrades are the scaling path; quote-refresh economy (amend > cancel+create; cancel costs 2 vs create 10) matters from day one.

## 5. Market data

**Kalshi:** REST `GET /markets/{ticker}/orderbook?depth=N` (0=full book, 1–100=top-N). Book is **two bid ladders** — YES bids and NO bids; implied YES ask = 100 − best NO bid. New fixed-point fields (`orderbook_fp`, `price_level_structure`: `deci_cent`, `tapered_deci_cent` = $0.001 ticks below 10¢/above 90¢ on flagged markets). WS `orderbook_delta`: snapshot on subscribe, then deltas with `sid`+monotonic `seq`; on gap, resubscribe. Candlesticks (1m/1h/1d) via `GET /series/{s}/markets/{t}/candlesticks` for backfill. *[primary-ref — docs.kalshi.com get-market-orderbook, orderbook_responses, websockets/orderbook-updates, get-market-candlesticks; accessed 2026-07-03]*

**Polymarket:** REST `/book?token_id=`, `/price`, `/midpoint`, `/spread`, batch (≤500 tokens). WS `book` snapshots + `price_change` deltas + `last_trade_price` + `tick_size_change`. Price history per token with fidelity param for backfill. *[primary — agent-skills market-data.md, websocket.md; accessed 2026-07-03]*

## 6. Order types & mechanics

**Kalshi:** limit orders (market = aggressive limit); TIF `good_till_canceled` (+`expiration_ts` → GTT), `immediate_or_cancel`, `fill_or_kill`; **`post_only: true`** (cancels instead of taking). **Amend** = `POST /portfolio/events/orders/{id}/amend` (price and/or count; queue position kept only on size decrease); Decrease Order for pure size-down. Batch create/cancel (25; cancel now GA). **STP modes:** `taker_at_cross` / `maker` on the order. No cancel fee. *[primary-ref — docs.kalshi.com create-order, amend-order-v2, batch endpoints, create-order-v2; accessed 2026-07-03]*

**Polymarket:** GTC / GTD (min ~60s effective) / FOK / FAK; **post-only supported under V2** (GTC/GTD only). **No atomic amend — cancel + repost.** Batch create ≤15/request. **Heartbeat keepalive: miss the 10s (+5s grace) client heartbeat → ALL open orders auto-cancel** (safety feature; the bot must run the heartbeat loop). **Sports markets auto-cancel all resting orders at kickoff** — quotes must be re-placed for the Live phase. Tick sizes 0.1/0.01/0.001 (+0.005/0.0025 in SDK), regime flips near 0.96/0.04 (`tick_size_change` event; stale-tick orders rejected). No documented STP (self-trade prevention) — UNVERIFIED. *[primary — agent-skills order-patterns.md; secondary — nautilus_trader doc; accessed 2026-07-03]*

## 7. Fees (worked numerically)

**Kalshi** (schedule effective 2026-06-29): taker `fee = ceil_cent(0.07 · C · P · (1−P))`; **maker $0** except series on the schedule's maker-fee list (where maker = 25% of taker, coefficient 0.0175); no settlement fee; no cancel fee. WC/sports appear to use the standard 0.07 (S&P/Nasdaq series use 0.035) — **whether any KXWC\* series is on the maker-fee list is UNVERIFIED (fee-schedule PDF blocked); check before quoting.** *[primary-ref — kalshi.com/docs/kalshi-fee-schedule.pdf via snippets; help article 13823805; secondary — pm.wiki, marketmath.io; accessed 2026-07-03]*

Taker fee per 100 contracts (0.07 formula): 10¢→$0.63 · 30¢→$1.47 · **50¢→$1.75** · 70¢→$1.47 · 90¢→$0.63.

**Polymarket** ("Fee Structure V2" effective 2026-03-30 — zero-fee era over): taker `fee = shares · rate · p · (1−p)` with **sports rate 0.03** (crypto 0.07, finance/politics 0.04, econ/culture 0.05, geopolitics free); **makers pay $0 and receive a 25% rebate of taker fees** (daily USDC, stacks with liquidity rewards); sells not taker-charged. Gas: relayer covers proxy-wallet ops; EOA self-pays (<$0.01). *[secondary — startpolymarket.com/learn/polymarket-fees, zenhodl.net, corroborating primary-ref help article 13364478; accessed 2026-07-03]*

Taker fee per 100 shares (sports 0.03): 10¢→$0.27 · 30¢→$0.63 · **50¢→$0.75** · 70¢→$0.63 · 90¢→$0.27.

**Round-trip cost for a market maker (per 100 contracts @ ~50¢, the worst case):**

| Flow | Kalshi | Polymarket (sports) |
|---|---|---|
| Maker in, maker out | **$0** | **$0** (+ rebate + rewards income) |
| Maker in, taker out (hedge/flatten) | $1.75 (1.75¢/ct) | $0.75 (0.75¢/sh) |
| Taker both ways | $3.50 | $1.50 |

At a 1¢ tick, capturing one full spread earns $1.00 per 100 contracts. So: **maker-maker flow is profitable at any spread ≥1¢ on both venues; a maker-taker round trip needs ≥2¢ captured at mid prices on Kalshi (≥1¢ on Polymarket).** Adverse selection, not fees, is the real cost (Phase 4's problem).

## 8. Maker / liquidity programs

**Kalshi:** (a) Designated Market Maker — requires executed MM Agreement, review of financials/experience, two-sided quoting obligations; benefits: rebates, position limits, cancel-on-disconnect, throughput. (b) Liquidity Provider Program on incentivized series (needs MM agreement). (c) **Retail Liquidity Incentive Program — no agreement needed:** randomized per-second book snapshots score resting orders (must rest the full second); daily pools $10–$1,000/market, pro-rata; **runs through 2026-09-01**; US members only, excludes existing MMs. ~$35k/day paid exchange-wide (secondary estimate). *[primary-ref — help.kalshi.com articles 13823819, 15410219, 13823851; CFTC filings; accessed 2026-07-03]*

**Polymarket:** liquidity rewards, auto-eligible by posting qualifying orders: per-market `max_spread` (distance from mid) and `min_size`; quadratic spread score, per-minute random sampling both sides; two-sided quoting boosted (`Qmin` formula), single-sided scores at 1/c and is ineligible when mid is outside 0.10–0.90; daily payout ~00:00 UTC, $1 minimum. **WC 2026 program: >$5M across sports, per-game Pre and Live reward periods, 2026-06-11 → 2026-07-19.** *[primary-ref — docs.polymarket.com/market-makers/liquidity-rewards + help article 13364466 via snippets; secondary — laikalabs.ai, medium.com/@wanguolin postmortem; accessed 2026-07-03]*

## 9. World Cup contract structure — what "someone wins, someone loses" actually is

**Kalshi series (URL-verified):**
- **`KXWCGAME`** — "World Cup Game", the match-result market: a **3-way event** (Team A / Tie / Team B legs, each leg a YES/NO binary) settling on the score **after 90' + stoppage — extra time and penalties do NOT count**. A knockout match that's level at 90' resolves the Tie leg YES even though someone advances.
- **`KXWCADVANCE`** — "World Cup Advance": the **true win/lose binary** — resolves on which team actually progresses, however it happens (regulation, ET, pens). Example event: `KXWCADVANCE-26JUN30FRASWE`.
- Ticker pattern: `KXWCGAME-26<MON><DD><AAA><BBB>` (e.g. `KXWCGAME-26JUL06USABEL`, USA–Belgium R16 on 2026-07-06). Related series (out of scope): `KXMENWORLDCUP-26` (winner), `KXWCGROUPWIN`, `KXWCMATCHUP`, `KXWCFIRSTGOAL`, `KXWC2HSPREAD`.
- Settlement source: FIFA official results (ESPN et al. as backup); cancelled/rescheduled-beyond-two-weeks → fair-price resolution. Rulebook verbatim: UNVERIFIED (page blocked) — pull the rules PDF from any KXWCGAME page.
*[primary — kalshi.com market URLs surfaced via search; secondary — metamask.io/news WC explainer, cbssports.com; accessed 2026-07-03]*

**Polymarket:** identical split — (a) match-outcome markets settle **at end of regulation with Draw listed** even in knockouts; (b) separate **"to advance"/"to qualify" binaries** settle on actual progression. Multi-outcome events (winner, group markets) are negRisk; match/advance markets are standard CTF binary pairs. Enumerate via **Gamma `GET /events?tag_id=102232&closed=false`** (tag = FIFA World Cup; use numeric tag_id, slugs unreliable); each market carries `clobTokenIds` for book/WS subscription. Slug examples: `world-cup-matches`, `world-cup-winner`; sports events may carry auto-generated timestamp suffixes. ⚠️ Verify each market's `description` field before quoting — regulation-time vs advance semantics differ market-by-market. *[secondary — metamask.io/news explainer, firecrawl.dev Gamma index; primary — agent-skills market-data.md; accessed 2026-07-03]*

**Decision for the bot:** the target contract set = **KXWCADVANCE (Kalshi) + "to advance" binaries (Polymarket)** — these are the literal "someone wins, someone loses" markets and settle identically across venues (actual progression), making them clean cross-venue fair-value pairs for Phase 4. KXWCGAME/match-outcome markets are 3-way and settle on a *different underlying* (regulation-time result) — tradeable later, but NOT interchangeable with advance markets and never to be cross-hedged 1:1 against them.

**Liquidity reality check (group-stage sample, KXWCGAME-26JUN13QATSUI):** legs traded 318k / 184k / 28k contracts at 7¢/14¢/81¢, 1¢ ticks, ~1–2¢ top-of-book spreads (anecdotal). Kalshi June 2026 volume $31.5B, WC-driven; Kalshi+Polymarket June combined ≈$45B; Polymarket WC-winner event >$3.7B lifetime. Knockout schedule remaining: R16 through Jul 7, QF Jul 9–10, SF Jul 14–15, Final Jul 19 (MetLife). *[secondary — github wc26-kalshi-board report (raw, fetched), theblock.co, deadspin.com, cbssports.com; accessed 2026-07-03]*

## 10. Robinhood — dropped

Confirmed: no public trading API (app-only). Event-contract routing: originally through Kalshi (since 2025); **as of June 2026 Robinhood routes WC match/spread/total contracts through Rothera** (LedgerX successor co-owned with Susquehanna), with only player-prop/combo WC markets still Kalshi-routed. Either way: not API-accessible → **dropped as a venue.** *[primary — robinhood.com newsroom "The World Cup is now trading on Robinhood and Rothera"; secondary — alphascope.app, cryptobriefing.com; accessed 2026-07-03]*

## Re-verify before Phase 3 (blocked-page items)

1. Kalshi fee-schedule PDF: confirm 0.07 applies to KXWC\* and that no KXWC\* series is on the **maker-fee list**.
2. Kalshi rate-limit page: Expert/Prestige budgets; amend token cost; volume-share tier thresholds.
3. Canonical Kalshi WS host (`api.elections` vs `external-api-ws`); confirm empirically.
4. Polymarket V2 Exchange contract addresses + `docs.polymarket.com/v2-migration` (agent-skills repo is partially stale).
5. Polymarket US state list from an official source; whether the QCEX gateway (US, FIX) is retail-reachable at all.
6. KXWCGAME / Polymarket match-market rulebook verbatim text (ET/pens language) per market before quoting.
7. Polymarket min order size and self-trade behavior under V2.
8. Per-market WC reward parameters (`max_spread`, `min_size`, daily pot) at polymarket.com/rewards; Kalshi incentivized-series list.
