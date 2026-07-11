"""ForecastEx (IBKR) venue pieces that are testable without an account:
the fee model and the contract-description -> fixture matcher. The live
feed itself (arb/forecastex_feed.py) needs IB Gateway + an IBKR login and
is exercised only in integration runs."""

from datetime import date

import pytest

from arb.fees import forecastex_fee_cents, taker_fee_cents
from arb.forecastex_feed import match_wc_contract
from arb.model import DRAW, SettlementKind


def test_forecastex_flat_fee():
    # $0.01/contract embedded in the spread (YES + NO = $1.01), price-flat —
    # cheapest exactly where Kalshi's 0.07*P*(1-P) peaks.
    assert forecastex_fee_cents(50, 1) == 1
    assert forecastex_fee_cents(1, 1) == 1
    assert forecastex_fee_cents(99, 3) == 3
    with pytest.raises(ValueError):
        forecastex_fee_cents(0, 1)


def test_taker_dispatch_knows_forecastex():
    assert taker_fee_cents("forecastex", 50, 1) == 1
    # kalshi unchanged: ceil(0.07 * 50 * 50 / 100) = ceil(1.75) = 2
    assert taker_fee_cents("kalshi", 50, 1) == 2


# Descriptions are synthetic but follow the shapes seen on ForecastTrader
# listings; the matcher must verify itself against live contractDetails on
# first connect (unmatched contracts are logged, never guessed).
FIXTURES = {("USA", "FRA"): date(2026, 7, 9)}


def test_match_regulation_winner_contract():
    m = match_wc_contract("World Cup: USA beats France in regulation on Jul 9, 2026", FIXTURES)
    assert m is not None
    fixture, outcome, kind = m
    assert (fixture.team_a, fixture.team_b) == ("USA", "FRA")
    assert outcome == "USA"
    assert kind is SettlementKind.REGULATION_3WAY


def test_match_draw_contract():
    m = match_wc_contract("World Cup: USA vs France ends in a draw on Jul 9, 2026", FIXTURES)
    assert m is not None
    _, outcome, kind = m
    assert outcome == DRAW
    assert kind is SettlementKind.REGULATION_3WAY


def test_match_advance_contract():
    m = match_wc_contract("World Cup: France to advance to Semifinals on Jul 9, 2026", FIXTURES)
    assert m is not None
    _, outcome, kind = m
    assert outcome == "FRA"
    assert kind is SettlementKind.ADVANCE_BINARY


def test_unknown_contract_returns_none():
    assert match_wc_contract("Fed funds rate above 4.5% at Dec 2026 meeting", FIXTURES) is None
    # right teams, wrong date -> not our fixture
    assert match_wc_contract("World Cup: USA beats France in regulation on Jul 20, 2026", FIXTURES) is None
