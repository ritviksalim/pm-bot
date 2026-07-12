"""The Odds API feed: odds -> de-vigged YES-cents, and response parsing."""

from datetime import date

from arb.model import DRAW, SettlementKind
from arb.oddsapi_feed import _implied, devig_to_cents, parse_odds

FIXTURES = {("USA", "FRA"): date(2026, 7, 14)}


def _event(book="draftkings", usa=2.5, fra=3.0, draw=3.2,
           home="United States", away="France"):
    return {
        "home_team": home,
        "away_team": away,
        "commence_time": "2026-07-14T19:00:00Z",
        "bookmakers": [{
            "key": book,
            "markets": [{"key": "h2h", "outcomes": [
                {"name": "United States", "price": usa},
                {"name": "France", "price": fra},
                {"name": "Draw", "price": draw},
            ]}],
        }],
    }


def test_implied_probability_from_decimal_odds():
    assert _implied(2.0) == 0.5
    assert _implied(4.0) == 0.25
    assert _implied(1.0) == 0.0   # degenerate / no real price
    assert _implied(0) == 0.0


def test_devig_removes_the_overround_and_sums_to_100():
    # A raw book overround > 1; de-vig normalizes to ~100c across the set.
    raw = {"USA": _implied(2.5), "FRA": _implied(3.0), DRAW: _implied(3.2)}
    cents = devig_to_cents(raw)
    assert cents == {"USA": 38, "FRA": 32, DRAW: 30}
    assert sum(cents.values()) == 100


def test_devig_rejects_incomplete_or_zero_probabilities():
    assert devig_to_cents({}) == {}
    assert devig_to_cents({"USA": 0.5, "FRA": 0.0}) == {}


def test_devig_clamps_into_the_tradeable_band():
    # A near-certain favorite must not round to 100 or 0.
    cents = devig_to_cents({"USA": 0.995, "FRA": 0.004, DRAW: 0.001})
    assert cents["USA"] == 99 and cents["FRA"] >= 1 and cents[DRAW] >= 1


def test_parse_odds_emits_signal_only_point_quotes():
    quotes = parse_odds([_event()], FIXTURES, now=123.0)
    assert len(quotes) == 3
    for q in quotes:
        assert q.venue == "odds:draftkings"
        assert q.kind is SettlementKind.REGULATION_3WAY
        assert q.yes_bid == q.yes_ask  # zero-width point quote
        assert q.ts == 123.0
        assert q.fixture.team_a == "USA" and q.fixture.team_b == "FRA"
    by_outcome = {q.outcome: q.yes_ask for q in quotes}
    assert by_outcome == {"USA": 38, "FRA": 32, DRAW: 30}


def test_parse_odds_uses_kalshi_canonical_fixture_regardless_of_home_away():
    # Odds API lists France at home; the quote still pairs to Kalshi's USA-FRA.
    quotes = parse_odds([_event(home="France", away="United States")], FIXTURES)
    assert quotes and all(q.fixture.key() == "2026-07-14|FRA-USA" for q in quotes)


def test_parse_odds_skips_untracked_fixtures():
    other = {("BRA", "ARG"): date(2026, 7, 14)}
    assert parse_odds([_event()], other) == []


def test_parse_odds_requires_the_full_three_way():
    # A two-outcome market (missing Draw) can't be de-vigged into a set.
    ev = _event()
    ev["bookmakers"][0]["markets"][0]["outcomes"].pop()  # drop Draw
    assert parse_odds([ev], FIXTURES) == []


def test_parse_odds_separates_multiple_books():
    quotes = parse_odds([{
        "home_team": "United States", "away_team": "France",
        "bookmakers": [
            {"key": "draftkings", "markets": [{"key": "h2h", "outcomes": [
                {"name": "United States", "price": 2.5},
                {"name": "France", "price": 3.0},
                {"name": "Draw", "price": 3.2}]}]},
            {"key": "fanduel", "markets": [{"key": "h2h", "outcomes": [
                {"name": "United States", "price": 2.6},
                {"name": "France", "price": 2.9},
                {"name": "Draw", "price": 3.1}]}]},
        ],
    }], FIXTURES)
    assert {q.venue for q in quotes} == {"odds:draftkings", "odds:fanduel"}
    assert len(quotes) == 6
