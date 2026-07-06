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

    # -- settlement --------------------------------------------------------

    def _trade_pnl_cents(self, legs: list[dict], size: int, slippage: int, winner: str) -> int:
        pnl = 0
        for leg in legs:
            price = leg["price_cents"] + slippage  # we always pay up to enter
            fee = leg["fee_cents_per_contract"]
            if leg["side"] == "buy_yes":
                payoff = 100 if leg["outcome"] == winner else 0
            else:  # buy_no
                payoff = 100 if leg["outcome"] != winner else 0
            pnl += (payoff - price - fee) * size
        return pnl

    def _open_trades_for(self, fixture_key: str):
        return self.db.execute(
            "SELECT id, legs, size, slippage_cents FROM trades"
            " WHERE fixture=? AND status='open'", (fixture_key,)
        ).fetchall()

    def preview_settlement(self, date_iso: str, teams: list[str], winner: str) -> int:
        key = _fixture_key(date_iso, teams)
        return sum(
            self._trade_pnl_cents(json.loads(legs), size, slip, winner)
            for _, legs, size, slip in self._open_trades_for(key)
        )

    def settle(self, date_iso: str, teams: list[str], winner: str) -> int:
        """Settle all open trades on a fixture; winner is a team code or DRAW
        (DRAW only valid for regulation 3-way trades). Returns count settled."""
        key = _fixture_key(date_iso, teams)
        rows = self._open_trades_for(key)
        for trade_id, legs, size, slip in rows:
            pnl = self._trade_pnl_cents(json.loads(legs), size, slip, winner)
            self.db.execute(
                "UPDATE trades SET status='settled', winner=?, pnl_cents=? WHERE id=?",
                (winner, pnl, trade_id),
            )
        self.db.commit()
        return len(rows)

    # -- reporting ---------------------------------------------------------

    def report(self) -> dict:
        one = lambda sql, *p: self.db.execute(sql, p).fetchone()[0]
        edges = [r[0] for r in self.db.execute(
            "SELECT edge_cents FROM opportunities WHERE kind LIKE 'arb%'")]
        return {
            "opportunities_seen": one("SELECT COUNT(*) FROM opportunities"),
            "arb_opportunities": len(edges),
            "max_edge_cents": max(edges, default=0),
            "discrepancy_alerts": one(
                "SELECT COUNT(*) FROM opportunities WHERE kind='discrepancy'"),
            "open_trades": one("SELECT COUNT(*) FROM trades WHERE status='open'"),
            "settled_trades": one("SELECT COUNT(*) FROM trades WHERE status='settled'"),
            "total_pnl_cents": one(
                "SELECT COALESCE(SUM(pnl_cents),0) FROM trades WHERE status='settled'"),
        }
