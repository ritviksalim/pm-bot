# Phase 2c — System Requirements (World Cup match-winner scope)

Status: DRAFT — research-derived sections filled 2026-07-03; measurement
sections await probe runs from Ritvik's machine (container egress blocks the
venue APIs — see `probes/README.md`).

## 1. Venue decision

- **Kalshi: proceed** (pending the Phase 1 legality gate before any account or
  dollar). Demo env exists → Phase 3 starts here regardless.
- **Polymarket: proceed for market data & research only; trading is in doubt** —
  the US product is reported blocked in **Illinois**, and the international
  CLOB geoblocks US IPs (VPN violates ToS). See matrix §0.1. Escalated to
  Phase 1 as a research question (official state list, whether the QCEX US
  gateway offers any path). Cross-venue *data* (fair-value signal from
  Polymarket's mid) remains usable even if trading there never opens.
- **Robinhood: dropped** — no public trading API; WC contracts now route via
  Rothera anyway (matrix §10).

### Target contract set (the "someone wins, someone loses" markets)

**Kalshi `KXWCADVANCE` + Polymarket "to advance" binaries.** Both settle on
actual progression (ET/pens included) — the same underlying, so they pair
cleanly for cross-venue fair value. The default match markets (Kalshi
`KXWCGAME`, Polymarket match-outcome) are **3-way with a Draw leg** settling
on regulation time — a different underlying; excluded from scope for now and
never cross-hedged 1:1 against advance markets. (Matrix §9.)

## 2. Latency budget (TO FILL from probe runs)

| Stage | Kalshi | Polymarket | Source |
|---|---|---|---|
| Market event → feed message received | _pending_ | _pending_ | `probe_ws_book.py` |
| REST round-trip (p50 / p99) | _pending_ | _pending_ | `probe_rest_latency.py` summary CSVs |
| Decision compute target | ≤ 10 ms | ≤ 10 ms | set by us; trivial vs. network |
| Order sent → acked (p50 / p99) | _pending (needs auth, post-Phase-1)_ | _pending_ | Phase 3 integration tests |

Run instructions: `probes/README.md`. Record location per run (`--location`);
home-Mac numbers and us-east-1 numbers are kept as separate rows when filled.

## 3. Book update rate — how "HF" does this need to be? (TO FILL)

From `probe_ws_book.py` during a live WC match: events/s per market, burst
behavior around goals/cards. Expectation to validate: milliseconds-to-seconds,
not microseconds — quote-refresh cadence will be bounded by venue rate limits,
not by compute or network.

## 4. Language & runtime decision record

**Python 3.11+ / `asyncio`** for MVP and likely forever.
Rationale: venue rate limits cap order actions at rates any runtime can
saturate; the cross-venue edge (Phase 4 fair-value from the other venue's mid)
is seconds-scale. Revisit only if §3 measurements contradict this.
Dependencies policy: minimal (`httpx`, `websockets`; `py-clob-client` in
Phase 3).

## 5. Deployment target

Dev: local Mac. Live: small AWS **us-east-1** instance (venue infra is
US-East; validate the delta with the two `--location` runs of the REST probe).

## 6. Data capture plan

`probes/record_books.py` (SQLite, WAL, gap markers, 30-min re-discovery) is
promoted to a permanent component. **Hard deadline: WC ends 2026-07-19** —
recordings of real WC match books are the Phase 4 backtester's input and are
unrecoverable afterward. Storage estimate: low hundreds of MB for the
remainder of the tournament.

## 7. Fee-clearance worksheet (go/no-go math)

Sources and formulas: comparison matrix §7 (fee values dated 2026-07-03;
re-verify the Kalshi maker-fee series list before quoting).

### Kalshi (taker ceil(0.07·C·P·(1−P)); maker $0 on general markets)

Breakeven **captured spread** per contract, by exit style, at price P:

| P | maker-in / maker-out | maker-in / taker-out | taker both ways |
|---|---|---|---|
| 10¢ / 90¢ | 0¢ (any 1¢ spread clears) | 0.63¢ → 1¢ tick clears | 1.26¢ → needs ≥2¢ |
| 30¢ / 70¢ | 0¢ | 1.47¢ → needs ≥2¢ | 2.94¢ → needs ≥3¢ |
| 50¢ | 0¢ | 1.75¢ → needs ≥2¢ | 3.50¢ → needs ≥4¢ |

### Polymarket (sports taker 0.03·shares·p·(1−p); maker $0 + 25% taker-fee rebate)

| p | maker-in / maker-out | maker-in / taker-out | taker both ways |
|---|---|---|---|
| 0.10 / 0.90 | <0¢ (rebate + rewards = net income) | 0.27¢ → 1¢ tick clears | 0.54¢ → 1¢ clears |
| 0.30 / 0.70 | <0¢ | 0.63¢ → 1¢ tick clears | 1.26¢ → needs ≥2¢ |
| 0.50 | <0¢ | 0.75¢ → 1¢ tick clears | 1.50¢ → needs ≥2¢ |

Plus program income while quoting (both venues, live now): Kalshi Liquidity
Incentive Program (daily $10–$1,000 pools/market, through 2026-09-01);
Polymarket WC rewards (per-game Pre/Live pools, through 2026-07-19).

### Verdict — fees clear ✅ (conditionally)

- Pure maker flow is **free on Kalshi and rebate-positive on Polymarket**:
  any 1-tick captured spread is gross-profitable on both venues. Anecdotal
  top-of-book spreads on active WC match legs are ~1–2¢, so the fee hurdle
  is not the constraint.
- The real economics question is **adverse selection** (getting hit by
  someone who watched the goal happen), which fees don't capture — that's
  measured from `record_books.py` markout data and owned by Phase 4.
- Conditions attached to the ✅: (a) confirm no KXWC\* series is on Kalshi's
  maker-fee list; (b) Polymarket trading access from Illinois is unresolved
  (§1) — if it stays closed, the plan degrades to Kalshi-only execution with
  Polymarket as a data venue, which this worksheet still supports.

## Gate checklist (from PLAN.md Phase 2)

- [x] Venues confirmed at research level: Kalshi execution + Polymarket
      data-and-maybe-execution; Robinhood dropped. (Final confirmation =
      Phase 1: visa + Illinois access.)
- [ ] Latency budget filled from measured numbers — **blocked on running
      `probes/` from Ritvik's machine** (container egress denies venue hosts).
- [x] Fee math shows market making can clear costs on ≥1 venue (see §7 —
      clears on both, conditions noted).
