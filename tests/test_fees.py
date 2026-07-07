"""Fee math must reproduce research/phase2/comparison-matrix.md §7 exactly."""

import pytest

from arb.fees import kalshi_maker_fee_cents, kalshi_taker_fee_cents, robinhood_fee_cents


# Matrix §7: taker fee per 100 contracts at 10/30/50/70/90c (dollars -> cents)
@pytest.mark.parametrize(
    "price_cents,expected_cents",
    [(10, 63), (30, 147), (50, 175), (70, 147), (90, 63)],
)
def test_kalshi_taker_fee_matches_matrix(price_cents, expected_cents):
    assert kalshi_taker_fee_cents(price_cents, 100) == expected_cents


def test_kalshi_taker_fee_rounds_up_to_next_cent():
    # 1 contract @ 50c: 0.07 * 0.25 = $0.0175 -> ceil to 2 cents
    assert kalshi_taker_fee_cents(50, 1) == 2
    # 1 contract @ 1c: 0.07 * 0.0099 = $0.000693 -> ceil to 1 cent
    assert kalshi_taker_fee_cents(1, 1) == 1


def test_kalshi_maker_fee_is_zero():
    assert kalshi_maker_fee_cents(50, 100) == 0


def test_robinhood_fee_probability_weighted_plus_exchange_fee():
    # Non-Gold k=10%: 100ct @50c -> commission 0.10*0.25*100 = $2.50 (250c)
    # + $0.01/ct exchange fee (100c) = 350c per side.
    assert robinhood_fee_cents(50, 100) == 350
    # At the extremes commission collapses: 1ct @99c -> ceil(0.0099c)=1c + 1c.
    assert robinhood_fee_cents(99, 1) == 2


def test_robinhood_gold_halves_commission():
    # Gold k=5%: 100ct @50c -> 125c commission + 100c exchange = 225c.
    assert robinhood_fee_cents(50, 100, gold=True) == 225


def test_fee_functions_reject_out_of_range_prices():
    with pytest.raises(ValueError):
        kalshi_taker_fee_cents(0, 1)
    with pytest.raises(ValueError):
        robinhood_fee_cents(100, 1)
