"""SQLite paper-trade ledger: log every opportunity, book locks, settle on
real match results, report P&L. No venue interaction whatsoever."""

from __future__ import annotations

import json
import time
from pathlib import Path
import sqlite3

from arb.model import Opportunity


def _fixture_key(date_iso: str, teams: list[str]) -> str:
    return f"{date_iso}|{'-'.join(sorted(teams))}"


class PaperLedger:
    def __init__(self, path: Path | str, size: int = 100, slippage_cents: int = 0):
        self.size = size
        self.slippage_cents = slippage_cents
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS opportunities (
                id INTEGER PRIMARY KEY, ts REAL, kind TEXT, fixture TEXT,
                settlement TEXT, edge_cents INTEGER, fees_cents INTEGER, legs TEXT);
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY, booked_ts REAL, dedupe_key TEXT,
                fixture TEXT, settlement TEXT, kind TEXT, size INTEGER,
                slippage_cents INTEGER, legs TEXT,
                status TEXT DEFAULT 'open', winner TEXT, pnl_cents INTEGER);
            CREATE INDEX IF NOT EXISTS ix_trades_open
                ON trades(dedupe_key) WHERE status='open';
            CREATE TABLE IF NOT EXISTS scans (
                id INTEGER PRIMARY KEY, ts REAL, n_quotes INTEGER,
                n_two_sided INTEGER, avg_spread_cents REAL, min_spread_cents INTEGER);
            """
        )

    # -- recording ---------------------------------------------------------

    def log_opportunity(self, opp: Opportunity) -> None:
        self.db.execute(
            "INSERT INTO opportunities (ts, kind, fixture, settlement, edge_cents,"
            " fees_cents, legs) VALUES (?,?,?,?,?,?,?)",
            (opp.ts, opp.kind, opp.fixture.key(), opp.settlement.value,
             opp.edge_cents, opp.fees_cents, json.dumps([l.__dict__ for l in opp.legs])),
        )
        self.db.commit()

    def book(self, opp: Opportunity) -> int | None:
        """Book a paper trade for an arb opportunity; None if an identical
        opportunity is already held open (avoid re-booking every scan tick)."""
        if not opp.kind.startswith("arb"):
            return None
        key = opp.dedupe_key()
        open_same = self.db.execute(
            "SELECT 1 FROM trades WHERE dedupe_key=? AND status='open'", (key,)
        ).fetchone()
        if open_same:
            return None
        cur = self.db.execute(
            "INSERT INTO trades (booked_ts, dedupe_key, fixture, settlement, kind,"
            " size, slippage_cents, legs) VALUES (?,?,?,?,?,?,?,?)",
            (time.time(), key, opp.fixture.key(), opp.settlement.value, opp.kind,
             self.size, self.slippage_cents,
             json.dumps([l.__dict__ for l in opp.legs])),
        )
        self.db.commit()
        return cur.lastrowid

    def log_scan(self, quotes) -> None:
        """Per-scan telemetry: even a zero-arb trial needs to report the
        spreads it saw ('no arbs, books never crossed' is itself the answer)."""
        spreads = [q.yes_ask - q.yes_bid for q in quotes
                   if q.yes_bid is not None and q.yes_ask is not None]
        self.db.execute(
            "INSERT INTO scans (ts, n_quotes, n_two_sided, avg_spread_cents,"
            " min_spread_cents) VALUES (?,?,?,?,?)",
            (time.time(), len(quotes), len(spreads),
             sum(spreads) / len(spreads) if spreads else None,
             min(spreads, default=None)),
        )
        self.db.commit()

    # -- settlement --------------------------------------------------------
    # winners maps SettlementKind.value -> winning outcome for that kind,
    # e.g. {"advance": "USA", "3way": "DRAW"}: USA advanced on pens after a
    # 90-minute draw. Structural trades carry legs of BOTH kinds.

    def _leg_pnl_cents(self, leg: dict, slippage: int, payoff: int) -> int:
        return payoff - (leg["price_cents"] + slippage) - leg["fee_cents_per_contract"]

    def _trade_pnl_cents(self, legs: list[dict], size: int, slippage: int,
                         winners: dict[str, str]) -> int:
        pnl = 0
        for leg in legs:
            if leg.get("kind") not in winners:
                raise ValueError(
                    f"settlement needs a result for kind {leg.get('kind')!r} "
                    f"(got {sorted(winners)}); pass --regulation/--advancer")
            winner = winners[leg["kind"]]
            hit = leg["outcome"] == winner
            payoff = 100 if (hit if leg["side"] == "buy_yes" else not hit) else 0
            pnl += self._leg_pnl_cents(leg, slippage, payoff) * size
        return pnl

    def _open_trades_for(self, fixture_key: str):
        return self.db.execute(
            "SELECT id, legs, size, slippage_cents FROM trades"
            " WHERE fixture=? AND status='open'", (fixture_key,)
        ).fetchall()

    def preview_settlement(self, date_iso: str, teams: list[str],
                           winners: dict[str, str]) -> int:
        key = _fixture_key(date_iso, teams)
        return sum(
            self._trade_pnl_cents(json.loads(legs), size, slip, winners)
            for _, legs, size, slip in self._open_trades_for(key)
        )

    def settle(self, date_iso: str, teams: list[str], winners: dict[str, str]) -> int:
        """Settle all open trades on a fixture. winners: kind -> outcome,
        e.g. {"advance": "USA", "3way": "DRAW"}. Returns count settled."""
        key = _fixture_key(date_iso, teams)
        rows = self._open_trades_for(key)
        for trade_id, legs, size, slip in rows:
            pnl = self._trade_pnl_cents(json.loads(legs), size, slip, winners)
            self.db.execute(
                "UPDATE trades SET status='settled', winner=?, pnl_cents=? WHERE id=?",
                (json.dumps(winners), pnl, trade_id),
            )
        self.db.commit()
        return len(rows)

    def settle_auto(self, fetch_result) -> int:
        """Settle open trades from per-market results. fetch_result(market_id)
        returns "yes" / "no" for a settled market, or None if not settled yet.
        A trade settles only when EVERY leg's market has a result."""
        settled = 0
        rows = self.db.execute(
            "SELECT id, legs, size, slippage_cents FROM trades WHERE status='open'"
        ).fetchall()
        for trade_id, legs_json, size, slip in rows:
            legs = json.loads(legs_json)
            results = [fetch_result(leg["market_id"]) for leg in legs]
            if any(r not in ("yes", "no") for r in results):
                continue  # some market not settled yet
            pnl = 0
            for leg, result in zip(legs, results):
                won = (result == "yes") if leg["side"] == "buy_yes" else (result == "no")
                pnl += self._leg_pnl_cents(leg, slip, 100 if won else 0) * size
            self.db.execute(
                "UPDATE trades SET status='settled', winner='auto', pnl_cents=? WHERE id=?",
                (pnl, trade_id),
            )
            settled += 1
        self.db.commit()
        return settled

    # -- reporting ---------------------------------------------------------

    def report(self) -> dict:
        one = lambda sql, *p: self.db.execute(sql, p).fetchone()[0]
        edges = [r[0] for r in self.db.execute(
            "SELECT edge_cents FROM opportunities WHERE kind LIKE 'arb%'")]
        by_kind = dict(self.db.execute(
            "SELECT kind, COUNT(*) FROM opportunities GROUP BY kind"))
        return {
            "opportunities_seen": one("SELECT COUNT(*) FROM opportunities"),
            "opportunities_by_kind": by_kind,
            "arb_opportunities": len(edges),
            "max_edge_cents": max(edges, default=0),
            "discrepancy_alerts": by_kind.get("discrepancy", 0),
            "open_trades": one("SELECT COUNT(*) FROM trades WHERE status='open'"),
            "settled_trades": one("SELECT COUNT(*) FROM trades WHERE status='settled'"),
            "total_pnl_cents": one(
                "SELECT COALESCE(SUM(pnl_cents),0) FROM trades WHERE status='settled'"),
            "scans": one("SELECT COUNT(*) FROM scans"),
            "avg_two_sided_quotes_per_scan": one(
                "SELECT COALESCE(AVG(n_two_sided),0) FROM scans"),
            "avg_spread_cents": one(
                "SELECT ROUND(COALESCE(AVG(avg_spread_cents),0),2) FROM scans"),
            "min_spread_cents_seen": one(
                "SELECT MIN(min_spread_cents) FROM scans"),
        }
