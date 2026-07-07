# Robinhood/Rothera read-only price data — spike findings

Researched 2026-07-06. Full sourcing in the notes below; venue doc sites
block automated fetching, so [primary-ref] = official page content obtained
via search index; verify the flagged items from an unblocked machine.

## Bottom line

There is **no documented programmatic path to Robinhood event-contract
prices today** — but two promising untested ones, and a decisive detail:
Rothera is literally **LedgerX/MIAXdx renamed** (Robinhood+Susquehanna bought
~90% Jan 2026), and LedgerX's old public market-data API infrastructure is
still online. Until one of the paths below is verified, the arb trial runs on
**manual CSV entry** (already shipped in `arb/csv_feed.py`).

## Ranked paths (test in this order from your machine)

### Path 1 — Rothera's legacy LedgerX/MIAXdx public API ⭐ best odds
LedgerX historically served **unauthenticated** REST market data + a
WebSocket book feed; docs.miaxdx.com still documents "REST API... and a
WebSocket API for receiving real-time market data", the support center is
already Rothera-branded, and `data.ledgerx.com` / `app.ledgerx.com` still
resolve. If those endpoints now carry the soccer contracts, we get real
executable book prices with no account. Test:

```bash
curl -s https://api.ledgerx.com/trading/contracts | head -c 2000
curl -s "https://api.ledgerx.com/trading/contracts?after_ts=2026-07-01" | head -c 2000
# book state (historical path shape):
curl -s https://trade.ledgerx.com/api/book-states/<contract_id>
# current docs + rebranded-host probes:
open https://docs.miaxdx.com/reference/overview
open https://data.ledgerx.com/
curl -s https://api.rothera.io/ ; curl -s https://data.rothera.io/
```

### Path 2 — Robinhood public per-market web pages
Robinhood publishes a **public, indexed event page per market**, e.g.
`https://robinhood.com/us/en/prediction-markets/soccer/events/round-of-16-usa-vs-belgium-jul-06-2026/`
(also `...-to-advance-...`, `...-spread-...`, `...-halftime-...`). The JSON
behind them is undocumented; likely embedded `__NEXT_DATA__` or an XHR to
`api.robinhood.com` / `bonfire.robinhood.com` (a known RH aggregation host).
Test in browser devtools on an event page (Network tab), then replay the XHR
without cookies. Caveat: the consumer UI shows a single price (likely
last/mid) and hides the order book — though RH's own support doc says limit
tickets default to "bid if selling, ask if buying", so best-bid/ask exists
server-side. **Displayed mid is NOT executable — don't feed mids into the
arb detector as if they were asks.**

### Path 3 — ground truth documents (do regardless)
- Rothera soccer contract specs (self-certified 2026-05-27; templates:
  Soccer Outcome / Spread / Total Goals / Achievement): PDFs linked from
  `https://www.rothera.io/reg-notices` (Webflow CDN), or via the CFTC DCM
  filings page for org 40473.
- **`https://cdn.robinhood.com/assets/robinhood/legal/RHD_Fee_Schedule.pdf`**
  — resolves the fee conflict below.

### Path 4 — Agentic Trading MCP (sanctioned, not yet)
Beta since 2026-05-27, equities-only; event contracts "coming soon", no date,
access by staged rollout email (no waitlist URL). Watch it, don't plan on it
before Jul 19.

### Path 5 — unofficial account API (last resort)
No library supports event contracts (robin_stocks last released 2023,
crypto/options/stocks only; no public reverse-engineering of prediction-market
endpoints exists). Would require devtools endpoint discovery anyway (= Path
2), plus login+MFA automation and ToS/account-flag risk → folded into Phase 1
as a legal/ToS question. Not recommended.

## Contract structure (pairing-critical, confirmed from RH's own pages)

Per knockout match, Robinhood/Rothera lists **both**:
- **Match Winner — 3-way** (Team A / tie / Team B): settles on the score at
  the end of **regulation (90' + stoppage)**; extra time and penalties do NOT
  count. → pairs with Kalshi `KXWCGAME` (SettlementKind.REGULATION_3WAY).
- **To Advance — binary**: settles on actual progression **including ET and
  penalties**. → pairs with Kalshi `KXWCADVANCE` (SettlementKind.ADVANCE_BINARY).

Also listed (out of scope): Spread, Regulation Time Spread, Total Goals,
Both Teams To Score, Halftime. Naming uses **full country names** ("USA vs
Belgium"), not FIFA codes — when entering manual CSV rows, map names to the
same 3-letter codes Kalshi uses so pairing works.

## Fees (drives `arb/fees.py`)

Effective 2026-06-01, probability-weighted commission **per side**:
`ceil_to_cent(k × p × (1−p) × contracts)` with **k = 10% (5% with Gold)**,
plus an exchange fee (~$0.01/contract/side). At p=$0.50 non-Gold that is
2.5¢ + 1¢ = **3.5¢/contract per side** — a much higher arb hurdle than
Kalshi's 1.75¢ max, and it makes Gold's 50% commission cut material.

⚠️ Unresolved conflict: press coverage claimed fees "never exceed
$0.01/contract"; the k-formula clearly exceeds that at mid prices. Until
`RHD_Fee_Schedule.pdf` is read, `arb/fees.py` charges the **higher** reading
(k=10% + 1¢ exchange) — conservative for arb detection.

## Consequence for the Phase 2.9 trial

1. Start immediately with **manual CSV** during matches (works today).
2. Test **Path 1** (LedgerX API) and **Path 2** (web page JSON) with the
   commands above; if either works, a `RotheraFeed`/`RobinhoodFeed` drops into
   `arb/` behind the same `get_quotes()` interface as the CSV feed.
3. Fetch the two PDFs (Path 3); if the fee schedule shows the 1¢ cap is real,
   loosen `robinhood_fee_cents` — marginal arbs get bigger, never smaller.
