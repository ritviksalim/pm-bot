"""Cross-venue (inter-book) detection: signal-only venues never become a
booked leg, and cross_venue_only drops single-venue locks."""

from datetime import date

from arb.detect import find_opportunities
from arb.model import DRAW, Fixture, Quote, SettlementKind

K = SettlementKind.REGULATION_3WAY
FX = Fixture(match_date=date(2026, 7, 14), team_a="USA", team_b="FRA")


def q(venue, outcome, bid, ask):
    return Quote(venue=venue, market_id=f"{venue}:{outcome}", fixture=FX,
                 outcome=outcome, kind=K, yes_bid=bid, yes_ask=ask, ts=0.0)


def test_cross_venue_only_drops_single_venue_lock():
    # A clean intra-Kalshi 3-way long lock (38+25+30=93, +~6 fees -> ~1c).
    quotes = [q("kalshi", "USA", 36, 38), q("kalshi", DRAW, 23, 25),
              q("kalshi", "FRA", 28, 30)]
    assert any(o.kind == "arb_long" for o in find_opportunities(quotes))
    assert [o for o in find_opportunities(quotes, cross_venue_only=True)
            if o.kind.startswith("arb")] == []


def test_cross_venue_lock_survives_the_filter():
    # Cheapest ask per outcome spans two venues -> a genuine inter-book lock.
    quotes = [q("kalshi", "USA", 36, 38), q("kalshi", DRAW, 23, 25),
              q("kalshi", "FRA", 28, 30),
              q("forecastex", "FRA", 26, 27)]  # cheaper FRA on the other venue
    opps = [o for o in find_opportunities(quotes, cross_venue_only=True)
            if o.kind == "arb_long"]
    assert len(opps) == 1
    assert {l.venue for l in opps[0].legs} == {"kalshi", "forecastex"}


def test_signal_venue_never_becomes_a_lock_leg():
    # Odds book quotes an outcome absurdly cheap; still must not form a lock.
    quotes = [q("kalshi", "USA", 36, 38), q("kalshi", DRAW, 23, 25),
              q("kalshi", "FRA", 28, 30),
              q("odds:draftkings", "FRA", 1, 1)]  # signal-only, not tradeable
    for o in find_opportunities(quotes):
        assert all(not l.venue.startswith("odds:") for l in o.legs
                   if o.kind.startswith("arb"))
    # And no lock is manufactured from the 1c book leg.
    assert not any(o.kind == "arb_long" and any(l.venue.startswith("odds:")
                   for l in o.legs) for o in find_opportunities(quotes))


def test_signal_venue_raises_cross_venue_discrepancy():
    # Book fair prob for USA (60c) diverges from Kalshi mid (~37c) -> alert.
    quotes = [q("kalshi", "USA", 36, 38), q("odds:draftkings", "USA", 60, 60)]
    disc = [o for o in find_opportunities(quotes, cross_venue_only=True)
            if o.kind == "discrepancy"]
    assert len(disc) == 1
    assert {l.venue for l in disc[0].legs} == {"kalshi", "odds:draftkings"}
    assert disc[0].edge_cents >= 3
