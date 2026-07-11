"""SQLite paper-trade ledger: log every opportunity, book locks, settle on
real match results, report P&L. No venue interaction whatsoever."""

from __future__ import annotations

import json
import statistics
import time
from pathlib import Path
import sqlite3

from arb.fees import taker_fee_cents
from arb.model import Opportunity


def _fixture_key(date_iso: str, teams: list[str]) -> str:
    return f"{date_iso}|{'-'.join(sorted(teams))}"


class PaperLedger:
    def __init__(self, path: Path | str, size: int = 100, slippage_cents: int = 0):
        self.size = size
        self.slippage_cents = slippage_cents
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        # WAL + NORMAL: commits skip the per-commit WAL fsync (it happens at
        # checkpoints instead). Writes stay atomic and app-crash-safe; profiling
        # showed the fsync was ~85% of the per-scan ledger cost.
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS opportunities (
                id INTEGER PRIMARY KEY, ts REAL, kind TEXT, fixture TEXT,
                settlement TEXT, edge_cents INTEGER, fees_cents INTEGER, legs TEXT,
                dedupe_key TEXT, max_size INTEGER);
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
            CREATE TABLE IF NOT EXISTS maker_trials (
                id INTEGER PRIMARY KEY, created_ts REAL, dedupe_key TEXT,
                fixture TEXT, rest_market TEXT, rest_outcome TEXT,
                rest_price_cents INTEGER, other_legs TEXT,
                theoretical_edge_cents INTEGER,
                status TEXT DEFAULT 'resting',  -- resting | filled | expired
                filled_ts REAL, realized_edge_cents INTEGER);
            """
        )
        # Columns added after first deploy; ALTER is a no-op error on new DBs.
        for ddl in ("ALTER TABLE opportunities ADD COLUMN dedupe_key TEXT",
                    "ALTER TABLE opportunities ADD COLUMN max_size INTEGER"):
            try:
                self.db.execute(ddl)
            except sqlite3.OperationalError:
                pass

    # -- recording ---------------------------------------------------------

    def log_opportunity(self, opp: Opportunity) -> None:
        self.db.execute(
            "INSERT INTO opportunities (ts, kind, fixture, settlement, edge_cents,"
            " fees_cents, legs, dedupe_key, max_size) VALUES (?,?,?,?,?,?,?,?,?)",
            (opp.ts, opp.kind, opp.fixture.key(), opp.settlement.value,
             opp.edge_cents, opp.fees_cents, json.dumps([l.__dict__ for l in opp.legs]),
             opp.dedupe_key(), opp.max_size),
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
        # Depth-aware sizing: never book more than the quoted levels can fill.
        size = self.size if opp.max_size is None else min(self.size, opp.max_size)
        cur = self.db.execute(
            "INSERT INTO trades (booked_ts, dedupe_key, fixture, settlement, kind,"
            " size, slippage_cents, legs) VALUES (?,?,?,?,?,?,?,?)",
            (time.time(), key, opp.fixture.key(), opp.settlement.value, opp.kind,
             size, self.slippage_cents,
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

    # -- maker trials (D: measure the maker-legged near-lock pool) ----------
    # A trial "rests" one leg at its detection price; it fills when the
    # market later trades down to that price (proxy: best ask <= rest price)
    # and the realized edge is computed from the OTHER legs' asks at fill
    # time — leg risk made visible. Unfilled trials expire at settlement.

    def open_maker_trial(self, opp: Opportunity) -> int | None:
        if opp.kind != "maker_near_lock":
            return None
        key = opp.dedupe_key()
        if self.db.execute("SELECT 1 FROM maker_trials WHERE dedupe_key=?"
                           " AND status='resting'", (key,)).fetchone():
            return None
        rest = next(l for l in opp.legs if l.role == "maker_rest")
        others = [l.__dict__ for l in opp.legs if l.role != "maker_rest"]
        cur = self.db.execute(
            "INSERT INTO maker_trials (created_ts, dedupe_key, fixture,"
            " rest_market, rest_outcome, rest_price_cents, other_legs,"
            " theoretical_edge_cents) VALUES (?,?,?,?,?,?,?,?)",
            (opp.ts, key, opp.fixture.key(), rest.market_id, rest.outcome,
             rest.price_cents, json.dumps(others), opp.edge_cents),
        )
        self.db.commit()
        return cur.lastrowid

    def update_maker_trials(self, quotes) -> int:
        """Check resting trials against current quotes; returns fills."""
        by_market = {q.market_id: q for q in quotes}
        filled = 0
        rows = self.db.execute(
            "SELECT id, rest_market, rest_price_cents, other_legs"
            " FROM maker_trials WHERE status='resting'").fetchall()
        for trial_id, rest_market, rest_price, other_legs in rows:
            rest_q = by_market.get(rest_market)
            if rest_q is None or rest_q.yes_ask is None or rest_q.yes_ask > rest_price:
                continue
            realized = None
            completion = [by_market.get(l["market_id"])
                          for l in json.loads(other_legs)]
            if all(q is not None and q.yes_ask is not None for q in completion):
                realized = (100 - rest_price
                            - sum(q.yes_ask for q in completion)
                            - sum(taker_fee_cents(q.venue, q.yes_ask, 1)
                                  for q in completion))
            self.db.execute(
                "UPDATE maker_trials SET status='filled', filled_ts=?,"
                " realized_edge_cents=? WHERE id=?",
                (time.time(), realized, trial_id),
            )
            filled += 1
        if filled:
            self.db.commit()
        return filled

    def _expire_maker_trials(self, fixture_key: str) -> None:
        self.db.execute(
            "UPDATE maker_trials SET status='expired'"
            " WHERE fixture=? AND status='resting'", (fixture_key,))

    def _maker_report(self) -> dict:
        rows = self.db.execute(
            "SELECT status, theoretical_edge_cents, realized_edge_cents"
            " FROM maker_trials").fetchall()
        filled = [r for r in rows if r[0] == "filled"]
        realized = [r[2] for r in filled if r[2] is not None]
        return {
            "trials": len(rows),
            "filled": len(filled),
            "expired": sum(1 for r in rows if r[0] == "expired"),
            "resting": sum(1 for r in rows if r[0] == "resting"),
            "fill_rate": round(len(filled) / len(rows), 3) if rows else None,
            "avg_theoretical_edge_cents":
                round(statistics.fmean(r[1] for r in rows), 2) if rows else None,
            "avg_realized_edge_cents":
                round(statistics.fmean(realized), 2) if realized else None,
        }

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
        self._expire_maker_trials(key)
        self.db.commit()
        return len(rows)

    def settle_auto(self, fetch_result) -> int:
        """Settle open trades from per-market results. fetch_result(market_id)
        returns "yes" / "no" for a settled market, or None if not settled yet.
        A trade settles only when EVERY leg's market has a result."""
        settled = 0
        rows = self.db.execute(
            "SELECT id, legs, size, slippage_cents, fixture FROM trades"
            " WHERE status='open'"
        ).fetchall()
        for trade_id, legs_json, size, slip, fixture_key in rows:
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
            self._expire_maker_trials(fixture_key)
            settled += 1
        self.db.commit()
        return settled

    # -- reporting ---------------------------------------------------------

    _EPISODE_GAP_S = 30.0  # same key seen again after this gap = new episode

    def _persistence_by_kind(self) -> dict:
        """Lifetime of each distinct opportunity: how long a lock stayed
        observable. A one-tick flash (lifetime 0) is likely unfillable; a
        long-lived lock is real, executable alpha."""
        rows = self.db.execute(
            "SELECT kind, dedupe_key, ts FROM opportunities"
            " WHERE dedupe_key IS NOT NULL ORDER BY dedupe_key, ts").fetchall()
        lifetimes: dict[str, list[float]] = {}
        prev_key, prev_kind, start, last = None, None, 0.0, 0.0
        for kind, key, ts in rows:
            if key != prev_key or ts - last > self._EPISODE_GAP_S:
                if prev_key is not None:
                    lifetimes.setdefault(prev_kind, []).append(last - start)
                start = ts
            prev_key, prev_kind, last = key, kind, ts
        if prev_key is not None:
            lifetimes.setdefault(prev_kind, []).append(last - start)
        return {kind: {"episodes": len(v),
                       "median_lifetime_s": round(statistics.median(v), 2),
                       "max_lifetime_s": round(max(v), 2)}
                for kind, v in lifetimes.items()}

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
            "persistence_by_kind": self._persistence_by_kind(),
            "maker_trials": self._maker_report(),
            "scans": one("SELECT COUNT(*) FROM scans"),
            "avg_two_sided_quotes_per_scan": one(
                "SELECT COALESCE(AVG(n_two_sided),0) FROM scans"),
            "avg_spread_cents": one(
                "SELECT ROUND(COALESCE(AVG(avg_spread_cents),0),2) FROM scans"),
            "min_spread_cents_seen": one(
                "SELECT MIN(min_spread_cents) FROM scans"),
        }
