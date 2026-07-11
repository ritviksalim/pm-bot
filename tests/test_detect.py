"""Detector (single-venue Kalshi): complete-set locks fire net-of-fee,
stay silent otherwise. Two market types:
  - ADVANCE_BINARY: USA-advances + BEL-advances (exactly one pays out).
  - REGULATION_3WAY: USA / DRAW / BEL legs of a KXWCGAME event.
"""

from datetime import date

from arb.detect import find_opportunities
from arb.model import Fixture, Quote, SettlementKind


def q(outcome, bid, ask, kind=SettlementKind.ADVANCE_BINARY,
      team_a="USA", team_b="BEL", d=date(2026, 7, 6),
      bid_qty=None, ask_qty=None):
    return Quote(
        venue="kalshi",
        market_id=f"kalshi:{kind.value}:{outcome}",
        fixture=Fixture(match_date=d, team_a=team_a, team_b=team_b),
        outcome=outcome,
        kind=kind,
        yes_bid=bid,
        yes_ask=ask,
        ts=0.0,
        yes_bid_qty=bid_qty,
        yes_ask_qty=ask_qty,
    )


def test_binary_advance_arb_detected():
    # ADVANCE USA @62 + ADVANCE BEL @34 = 96c for a $1 payoff (one advances).
    # Fees (1 ct): kalshi @62 = ceil(1.649)=2c; @34 = ceil(1.571)=2c. 96+4=100... tie.
    # Drop BEL to 33: 95 + (2 + ceil(0.07*.33*.67=1.547)=2) = 99 -> 1c edge.
    quotes = [q("USA", 60, 62), q("BEL", 31, 33)]
    opps = [o for o in find_opportunities(quotes) if o.kind == "arb_long"]
    assert len(opps) == 1
    assert opps[0].edge_cents == 1
    assert {l.outcome for l in opps[0].legs} == {"USA", "BEL"}


def test_no_arb_when_fees_eat_the_edge():
    # 62 + 37 = 99c raw (1c edge) but fees > 1c -> not an arb.
    quotes = [q("USA", 60, 62), q("BEL", 35, 37)]
    assert [o for o in find_opportunities(quotes) if o.kind.startswith("arb")] == []


def test_three_way_arb_uses_best_ask_per_outcome():
    # Regulation 3-way best asks: USA 38 + DRAW 25 + BEL 30 = 93.
    # Fees: @38=2c, @25=ceil(1.31)=2c, @30=ceil(1.47)=2c => 6. 93+6=99 -> 1c.
    k = SettlementKind.REGULATION_3WAY
    quotes = [
        q("USA", 36, 38, kind=k),
        q("DRAW", 23, 25, kind=k),
        q("BEL", 28, 30, kind=k),
        q("BEL", 29, 31, kind=k),  # worse ask for BEL; best-ask must win
    ]
    opps = [o for o in find_opportunities(quotes) if o.kind == "arb_long"]
    assert len(opps) == 1
    assert opps[0].edge_cents == 1
    assert len(opps[0].legs) == 3


def test_incomplete_outcome_set_is_never_an_arb():
    # Only two legs of a 3-way market visible: cannot lock, must not fire.
    k = SettlementKind.REGULATION_3WAY
    quotes = [q("USA", 10, 12, kind=k), q("BEL", 10, 12, kind=k)]
    assert [o for o in find_opportunities(quotes) if o.kind == "arb_long"] == []


def test_short_side_arb_when_bids_sum_over_one_dollar():
    # Buy NO on both advance markets: yes bids 68 + 42 = 110 > 100 + fees.
    quotes = [q("USA", 68, 70), q("BEL", 42, 44)]
    opps = [o for o in find_opportunities(quotes) if o.kind == "arb_short"]
    assert len(opps) == 1
    assert opps[0].edge_cents == 110 - 100 - opps[0].fees_cents
    assert opps[0].edge_cents > 0


def test_quotes_with_missing_sides_are_skipped():
    quotes = [q("USA", None, None), q("BEL", 31, 33)]
    assert [o for o in find_opportunities(quotes) if o.kind.startswith("arb")] == []


def test_lock_max_size_is_min_across_legs():
    # Long lock legs consume asks: executable size = min ask qty, floored.
    quotes = [q("USA", 60, 62, ask_qty=250.0), q("BEL", 31, 33, ask_qty=80.5)]
    (opp,) = [o for o in find_opportunities(quotes) if o.kind == "arb_long"]
    assert opp.max_size == 80


def test_short_lock_max_size_uses_bid_quantities():
    quotes = [q("USA", 68, 70, bid_qty=40.0), q("BEL", 42, 44, bid_qty=120.0)]
    (opp,) = [o for o in find_opportunities(quotes) if o.kind == "arb_short"]
    assert opp.max_size == 40


def test_max_size_none_when_any_leg_depth_unknown():
    quotes = [q("USA", 60, 62, ask_qty=250.0), q("BEL", 31, 33)]  # BEL no depth
    (opp,) = [o for o in find_opportunities(quotes) if o.kind == "arb_long"]
    assert opp.max_size is None
