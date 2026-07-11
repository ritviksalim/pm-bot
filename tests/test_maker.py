"""Maker-legged near-locks (paper measurement of D):

A complete set that misses being an arb at taker prices can still lock if ONE
leg rests inside the spread at bid+1 with Kalshi's $0 maker fee, and the other
legs are takered on its fill. Detection emits `maker_near_lock` (signal, never
booked as an arb trade — it carries leg risk); the ledger tracks each as a
resting trial and marks it filled when the market trades down to the rest
price (proxy: best ask <= rest price), recording the realized completion edge.
"""

from datetime import date

from arb.detect import find_opportunities
from arb.model import Fixture, Quote, SettlementKind
from arb.paper import PaperLedger

FX = Fixture(match_date=date(2026, 7, 6), team_a="USA", team_b="BEL")


def q(outcome, bid, ask, ts=1000.0):
    return Quote(venue="kalshi", market_id=f"kalshi:adv:{outcome}", fixture=FX,
                 outcome=outcome, kind=SettlementKind.ADVANCE_BINARY,
                 yes_bid=bid, yes_ask=ask, ts=ts)


def near_lock_quotes():
    # Taker: 62 + 37 = 99 + fees (2+2) = 103 -> no arb_long.
    # Maker: rest BEL (widest spread, 34/37) at 35: 62 + 35 = 97 + taker fee
    # on USA only (2) = 99 -> 1c edge if the rest fills.
    return [q("USA", 60, 62), q("BEL", 34, 37)]


def test_maker_near_lock_detected_with_rest_leg():
    opps = find_opportunities(near_lock_quotes())
    assert [o.kind for o in opps] == ["maker_near_lock"]
    (opp,) = opps
    assert opp.edge_cents == 1
    rest = [l for l in opp.legs if l.role == "maker_rest"]
    takers = [l for l in opp.legs if l.role == ""]
    assert len(rest) == 1 and len(takers) == 1
    assert rest[0].outcome == "BEL"
    assert rest[0].price_cents == 35          # bid + 1
    assert rest[0].fee_cents_per_contract == 0  # kalshi maker fee
    assert takers[0].outcome == "USA" and takers[0].price_cents == 62


def test_no_maker_signal_when_real_arb_exists():
    quotes = [q("USA", 60, 62), q("BEL", 31, 33)]  # true arb_long
    kinds = {o.kind for o in find_opportunities(quotes)}
    assert "arb_long" in kinds and "maker_near_lock" not in kinds


def test_no_maker_signal_when_even_resting_cannot_lock():
    quotes = [q("USA", 60, 70), q("BEL", 27, 37)]  # 70 + 28 = 98 + 2 fee = 100
    assert find_opportunities(quotes) == []


def test_no_maker_signal_when_spread_too_tight_to_improve():
    quotes = [q("USA", 61, 62), q("BEL", 36, 37)]  # both spreads 1: bid+1 == ask
    assert [o for o in find_opportunities(quotes) if o.kind == "maker_near_lock"] == []


def test_trial_fills_when_market_trades_down_to_rest_price(tmp_path):
    ledger = PaperLedger(tmp_path / "p.db")
    (opp,) = find_opportunities(near_lock_quotes())
    assert ledger.open_maker_trial(opp) is not None
    assert ledger.open_maker_trial(opp) is None  # dedupe while resting

    # Ask still above the rest price: no fill.
    assert ledger.update_maker_trials([q("USA", 60, 61), q("BEL", 34, 36)]) == 0
    # BEL ask drops to 35 = our rest price -> filled. Complete USA at its
    # current ask 61: realized = 100 - 35 - 61 - fee@61 (2c) = 2.
    assert ledger.update_maker_trials([q("USA", 60, 61), q("BEL", 34, 35)]) == 1
    rep = ledger.report()["maker_trials"]
    assert rep["trials"] == 1
    assert rep["filled"] == 1
    assert rep["avg_theoretical_edge_cents"] == 1.0
    assert rep["avg_realized_edge_cents"] == 2.0


def test_trial_expires_on_settlement_and_report_counts_it(tmp_path):
    ledger = PaperLedger(tmp_path / "p.db")
    (opp,) = find_opportunities(near_lock_quotes())
    ledger.open_maker_trial(opp)
    ledger.settle("2026-07-06", ["USA", "BEL"], {"advance": "USA"})
    rep = ledger.report()["maker_trials"]
    assert rep == {"trials": 1, "filled": 0, "expired": 1, "resting": 0,
                   "fill_rate": 0.0, "avg_theoretical_edge_cents": 1.0,
                   "avg_realized_edge_cents": None}
