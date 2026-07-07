"""Fixture pairing: match markets across venues; never mix settlement kinds."""

from datetime import date

from arb.model import Fixture, Quote, SettlementKind
from arb.pairing import group_quotes, parse_kalshi_ticker


def q(venue, team_a, team_b, outcome, kind, bid, ask, d=date(2026, 7, 6)):
    return Quote(
        venue=venue,
        market_id=f"{venue}:{team_a}{team_b}:{outcome}",
        fixture=Fixture(match_date=d, team_a=team_a, team_b=team_b),
        outcome=outcome,
        kind=kind,
        yes_bid=bid,
        yes_ask=ask,
        ts=0.0,
    )


def test_fixture_key_is_order_agnostic():
    a = Fixture(match_date=date(2026, 7, 6), team_a="USA", team_b="BEL")
    b = Fixture(match_date=date(2026, 7, 6), team_a="BEL", team_b="USA")
    assert a.key() == b.key()


def test_parse_kalshi_advance_ticker():
    fixture, outcome = parse_kalshi_ticker("KXWCADVANCE-26JUL06USABEL-USA")
    assert fixture.match_date == date(2026, 7, 6)
    assert {fixture.team_a, fixture.team_b} == {"USA", "BEL"}
    assert outcome == "USA"


def test_parse_kalshi_game_tie_leg():
    fixture, outcome = parse_kalshi_ticker("KXWCGAME-26JUL02PORCRO-TIE")
    assert fixture.match_date == date(2026, 7, 2)
    assert outcome == "DRAW"  # normalized


def test_parse_kalshi_ticker_rejects_unknown_format():
    assert parse_kalshi_ticker("KXMENWORLDCUP-26-FRA") is None


def test_group_quotes_same_fixture_same_kind_groups_across_venues():
    quotes = [
        q("kalshi", "USA", "BEL", "USA", SettlementKind.ADVANCE_BINARY, 60, 62),
        q("robinhood", "BEL", "USA", "BEL", SettlementKind.ADVANCE_BINARY, 35, 37),
    ]
    groups = group_quotes(quotes)
    assert len(groups) == 1
    (key, grouped), = groups.items()
    assert len(grouped) == 2


def test_group_quotes_never_mixes_settlement_kinds():
    # A regulation-time leg and an advance leg for the same fixture are
    # different underlyings — grouping them would manufacture false arbs.
    quotes = [
        q("kalshi", "USA", "BEL", "USA", SettlementKind.REGULATION_3WAY, 55, 57),
        q("robinhood", "USA", "BEL", "USA", SettlementKind.ADVANCE_BINARY, 60, 62),
    ]
    groups = group_quotes(quotes)
    assert len(groups) == 2
