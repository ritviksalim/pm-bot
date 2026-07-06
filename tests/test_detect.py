"""Detector: fires on a planted net-of-fee arb, stays silent otherwise."""

from datetime import date

from arb.detect import find_opportunities
from arb.model import Fixture, Quote, SettlementKind


def q(venue, outcome, bid, ask, kind=SettlementKind.ADVANCE_BINARY,
      team_a="USA", team_b="BEL", d=date(2026, 7, 6)):
    return Quote(
        venue=venue,
        market_id=f"{venue}:{outcome}",
        fixture=Fixture(match_date=d, team_a=team_a, team_b=team_b),
        outcome=outcome,
        kind=kind,
        yes_bid=bid,
        yes_ask=ask,
        ts=0.0,
    )


def test_cross_venue_binary_arb_detected():
    # USA @62 ask on kalshi + BEL @30 ask on robinhood = 92c for a $1 payoff.
    # Fees (1 contract): kalshi taker @62 = ceil(1.649c) = 2c;
    # RH @30 = ceil(0.10*.30*.70 = 2.1c) = 3c + 1c exchange = 4c.
    # Total 98c < 100c -> 2c edge.
    quotes = [
        q("kalshi", "USA", 60, 62),
        q("kalshi", "BEL", 36, 38),
        q("robinhood", "USA", 63, 65),
        q("robinhood", "BEL", 28, 30),
    ]
    opps = [o for o in find_opportunities(quotes) if o.kind == "arb_long"]
    assert len(opps) == 1
    opp = opps[0]
    assert opp.edge_cents == 2
    legs = {(l.venue, l.outcome) for l in opp.legs}
    assert legs == {("kalshi", "USA"), ("robinhood", "BEL")}


def test_no_arb_when_fees_eat_the_edge():
    # 62 + 37 = 99c raw (1c edge) but 2c fees -> not an arb.
    quotes = [
        q("kalshi", "USA", 60, 62),
        q("robinhood", "BEL", 35, 37),
    ]
    assert [o for o in find_opportunities(quotes) if o.kind.startswith("arb")] == []


def test_three_way_arb_uses_best_ask_per_outcome_across_venues():
    # Regulation 3-way best asks: USA 38 (kalshi) + DRAW 22 (rh) + BEL 28 (rh) = 88.
    # Fees: kalshi @38 = 2c; rh @22 = ceil(1.716)+1 = 3c; rh @28 = ceil(2.016)+1 = 4c.
    # 88 + 9 = 97 < 100 -> 3c edge.
    k = SettlementKind.REGULATION_3WAY
    quotes = [
        q("kalshi", "USA", 36, 38, kind=k),
        q("kalshi", "DRAW", 26, 28, kind=k),
        q("kalshi", "BEL", 31, 33, kind=k),
        q("robinhood", "DRAW", 20, 22, kind=k),
        q("robinhood", "BEL", 26, 28, kind=k),
    ]
    opps = [o for o in find_opportunities(quotes) if o.kind == "arb_long"]
    assert len(opps) == 1
    assert opps[0].edge_cents == 3
    assert len(opps[0].legs) == 3


def test_incomplete_outcome_set_is_never_an_arb():
    # Only two legs of a 3-way market visible: cannot lock, must not fire.
    k = SettlementKind.REGULATION_3WAY
    quotes = [
        q("kalshi", "USA", 10, 12, kind=k),
        q("kalshi", "BEL", 10, 12, kind=k),
    ]
    assert [o for o in find_opportunities(quotes) if o.kind.startswith("arb")] == []


def test_short_side_arb_when_bids_sum_over_one_dollar():
    # Sell (buy NO) both sides: yes bids 68 + 42 = 110 > 100 + fees.
    quotes = [
        q("kalshi", "USA", 68, 70),
        q("robinhood", "BEL", 42, 44),
    ]
    opps = [o for o in find_opportunities(quotes) if o.kind == "arb_short"]
    assert len(opps) == 1
    assert opps[0].edge_cents == 110 - 100 - opps[0].fees_cents
    assert opps[0].edge_cents > 0


def test_discrepancy_alert_without_lock():
    # Same outcome, mids differ by 5c, but no executable lock -> discrepancy only.
    quotes = [
        q("kalshi", "USA", 60, 62),      # mid 61
        q("robinhood", "USA", 55, 57),   # mid 56
        q("robinhood", "BEL", 42, 44),   # complement ask too dear for a lock
    ]
    opps = find_opportunities(quotes, discrepancy_threshold_cents=3)
    kinds = {o.kind for o in opps}
    assert "discrepancy" in kinds
    assert not any(k.startswith("arb") for k in kinds)


def test_quotes_with_missing_sides_are_skipped():
    quotes = [
        q("kalshi", "USA", None, None),
        q("robinhood", "BEL", 31, 33),
    ]
    assert find_opportunities(quotes) == []
