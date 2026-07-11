"""Paper ledger: books legs at ask, settles against real outcomes, reports P&L.
Single-venue (Kalshi): a 3-way complete-set lock across KXWCGAME legs."""

from datetime import date

from arb.detect import find_opportunities
from arb.model import Fixture, Quote, SettlementKind
from arb.paper import PaperLedger

REG = {SettlementKind.REGULATION_3WAY.value: "USA"}  # default settle result


def make_arb_quotes(ask_qty=None):
    """Kalshi 3-way with asks summing under $1 net of fees: USA 40 + DRAW 27
    + BEL 30 = 97; fees ~6c... too tight, use cheaper: 38 + 25 + 30 = 93."""
    fx = Fixture(match_date=date(2026, 7, 6), team_a="USA", team_b="BEL")
    def q(outcome, bid, ask):
        return Quote(venue="kalshi", market_id=f"kalshi:{outcome}", fixture=fx,
                     outcome=outcome, kind=SettlementKind.REGULATION_3WAY,
                     yes_bid=bid, yes_ask=ask, ts=1000.0, yes_ask_qty=ask_qty)
    return [q("USA", 36, 38), q("DRAW", 23, 25), q("BEL", 28, 30)]


def test_ledger_books_and_settles_locked_arb(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db", size=100)
    opps = find_opportunities(make_arb_quotes())
    booked = [ledger.book(o) for o in opps if o.kind == "arb_long"]
    assert len(booked) == 1

    # A locked 3-way arb pays out the same no matter which outcome wins.
    pnl_usa = ledger.preview_settlement("2026-07-06", ["USA", "BEL"], {"3way": "USA"})
    pnl_draw = ledger.preview_settlement("2026-07-06", ["USA", "BEL"], {"3way": "DRAW"})
    assert pnl_usa == pnl_draw  # the whole point of a lock
    assert pnl_usa > 0

    ledger.settle("2026-07-06", ["USA", "BEL"], {"3way": "USA"})
    rep = ledger.report()
    assert rep["settled_trades"] == 1
    assert rep["open_trades"] == 0
    assert rep["total_pnl_cents"] == pnl_usa


def test_ledger_dedupes_repeat_of_same_opportunity(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db", size=100)
    opps = [o for o in find_opportunities(make_arb_quotes()) if o.kind == "arb_long"]
    assert ledger.book(opps[0]) is not None
    assert ledger.book(opps[0]) is None  # same fixture+legs while open -> no re-book
    assert ledger.report()["open_trades"] == 1


def test_slippage_haircut_reduces_pnl(tmp_path):
    plain = PaperLedger(tmp_path / "a.db", size=100, slippage_cents=0)
    haircut = PaperLedger(tmp_path / "b.db", size=100, slippage_cents=1)
    opp = [o for o in find_opportunities(make_arb_quotes()) if o.kind == "arb_long"][0]
    plain.book(opp)
    haircut.book(opp)
    teams = ["USA", "BEL"]
    assert (haircut.preview_settlement("2026-07-06", teams, {"3way": "USA"})
            < plain.preview_settlement("2026-07-06", teams, {"3way": "USA"}))


def test_booked_size_capped_by_executable_depth(tmp_path):
    # Paper size 100 but only 35 contracts at the quoted asks -> book 35.
    ledger = PaperLedger(tmp_path / "paper.db", size=100)
    opp = [o for o in find_opportunities(make_arb_quotes(ask_qty=35.0))
           if o.kind == "arb_long"][0]
    assert opp.max_size == 35
    ledger.book(opp)
    (size,) = ledger.db.execute("SELECT size FROM trades").fetchone()
    assert size == 35


def test_booked_size_defaults_to_paper_size_without_depth(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db", size=100)
    opp = [o for o in find_opportunities(make_arb_quotes())
           if o.kind == "arb_long"][0]
    ledger.book(opp)
    (size,) = ledger.db.execute("SELECT size FROM trades").fetchone()
    assert size == 100


def test_opportunity_log_records_everything_even_unbooked(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db", size=100)
    for o in find_opportunities(make_arb_quotes()):
        ledger.log_opportunity(o)
    assert ledger.report()["opportunities_seen"] >= 1


def test_persistence_telemetry_tracks_opportunity_lifetimes(tmp_path):
    """Same lock observed across evaluations = one episode whose lifetime is
    last_seen - first_seen; a reappearance after a >30s gap is a new episode."""
    from dataclasses import replace
    ledger = PaperLedger(tmp_path / "paper.db", size=100)
    opp = [o for o in find_opportunities(make_arb_quotes()) if o.kind == "arb_long"][0]
    for ts in (1000.0, 1005.0, 1010.0):   # one 10s-long episode
        ledger.log_opportunity(replace(opp, ts=ts))
    ledger.log_opportunity(replace(opp, ts=1100.0))  # gap 90s: second episode
    rep = ledger.report()
    stats = rep["persistence_by_kind"]["arb_long"]
    assert stats["episodes"] == 2
    assert stats["max_lifetime_s"] == 10.0
    assert stats["median_lifetime_s"] == 5.0  # lifetimes: [10.0, 0.0]


def test_report_has_no_persistence_for_empty_ledger(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db", size=100)
    assert ledger.report()["persistence_by_kind"] == {}


def test_log_scan_records_spread_telemetry(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db", size=100)
    ledger.log_scan(make_arb_quotes())
    rep = ledger.report()
    assert rep["scans"] == 1
    assert rep["avg_two_sided_quotes_per_scan"] == 3
    assert rep["min_spread_cents_seen"] == 2  # tightest of 2/2/2
