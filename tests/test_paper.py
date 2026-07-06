"""Paper ledger: books legs at ask, settles against real outcomes, reports P&L."""

from datetime import date

from arb.detect import find_opportunities
from arb.model import Fixture, Quote, SettlementKind
from arb.paper import PaperLedger


def make_arb_quotes():
    fx = Fixture(match_date=date(2026, 7, 6), team_a="USA", team_b="BEL")
    def q(venue, outcome, bid, ask):
        return Quote(venue=venue, market_id=f"{venue}:{outcome}", fixture=fx,
                     outcome=outcome, kind=SettlementKind.ADVANCE_BINARY,
                     yes_bid=bid, yes_ask=ask, ts=1000.0)
    return [q("kalshi", "USA", 60, 62), q("robinhood", "BEL", 28, 30)]


def test_ledger_books_and_settles_locked_arb(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db", size=100)
    opps = find_opportunities(make_arb_quotes())
    booked = [ledger.book(o) for o in opps if o.kind == "arb_long"]
    assert len(booked) == 1

    # Cost: (62 + 30) * 100 + per-contract fees; payoff 100 * 100.
    # Whatever the fees, a locked arb settles profitable with either winner.
    pnl_usa = ledger.preview_settlement("2026-07-06", ["USA", "BEL"], winner="USA")
    pnl_bel = ledger.preview_settlement("2026-07-06", ["USA", "BEL"], winner="BEL")
    assert pnl_usa == pnl_bel  # the whole point of a lock
    assert pnl_usa > 0

    ledger.settle("2026-07-06", ["USA", "BEL"], winner="USA")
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
    assert (haircut.preview_settlement("2026-07-06", teams, winner="USA")
            < plain.preview_settlement("2026-07-06", teams, winner="USA"))


def test_opportunity_log_records_everything_even_unbooked(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.db", size=100)
    for o in find_opportunities(make_arb_quotes()):
        ledger.log_opportunity(o)
    assert ledger.report()["opportunities_seen"] >= 1
