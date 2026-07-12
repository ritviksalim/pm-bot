"""Per-venue fee models. Sources: research/phase2/comparison-matrix.md §7.

All functions take YES-side price in cents (1-99) and contract count, and
return the fee in whole cents (venues bill in cents, rounded up).
"""

from __future__ import annotations

import math


def _check_price(price_cents: int) -> None:
    if not 1 <= price_cents <= 99:
        raise ValueError(f"price must be 1-99 cents, got {price_cents}")


def kalshi_taker_fee_cents(price_cents: int, count: int) -> int:
    """ceil_to_cent(0.07 * C * P * (1-P)) — schedule effective 2026-06-29."""
    _check_price(price_cents)
    return math.ceil(7 * count * price_cents * (100 - price_cents) / 10_000)


def kalshi_maker_fee_cents(price_cents: int, count: int) -> int:
    """$0 on general markets. CAVEAT: a few series carry maker fees (25% of
    taker); whether any KXWC* series is listed is unverified — matrix §7."""
    _check_price(price_cents)
    return 0


def robinhood_fee_cents(price_cents: int, count: int, gold: bool = False,
                        exchange_fee_cents_per_contract: int = 1) -> int:
    """Probability-weighted commission (effective 2026-06-01), per side:
    ceil_to_cent(k * p * (1-p) * c) with k = 10% (5% for Gold), plus an
    exchange fee (~$0.01/contract/side on Rothera-routed contracts).

    Sources conflict (press said "never exceeds $0.01/contract"; reviewers
    quote the k formula, which is 2.5c at p=0.50) — we charge the HIGHER
    reading until RHD_Fee_Schedule.pdf is read: overstating fees can only
    hide marginal arbs, never invent them.
    See research/phase2/robinhood-data-access.md §6.
    """
    _check_price(price_cents)
    k_permille = 50 if gold else 100  # k as tenths of a percent
    commission = math.ceil(k_permille * count * price_cents * (100 - price_cents) / 100_000)
    return commission + exchange_fee_cents_per_contract * count


def forecastex_fee_cents(price_cents: int, count: int) -> int:
    """ForecastEx (IBKR): $0.01/contract embedded in the spread — YES + NO
    asks sum to $1.01 (interactivebrokers.com/en/pricing/commissions-events.php,
    accessed 2026-07-07). Price-flat, so cheapest at mid prices where Kalshi's
    0.07*P*(1-P) formula peaks."""
    _check_price(price_cents)
    return count


# Taker-fee dispatch by venue label used in Quote.venue.
_TAKER = {
    "kalshi": kalshi_taker_fee_cents,
    "robinhood": robinhood_fee_cents,
    "forecastex": forecastex_fee_cents,
}


def taker_fee_cents(venue: str, price_cents: int, count: int) -> int:
    # Signal-only sportsbook prices (The Odds API) are never a booked leg;
    # their margin lives in the odds, so there is no separate fee.
    if venue.startswith("odds:"):
        return 0
    # Unknown venues get the conservative 1c/contract cap.
    return _TAKER.get(venue, robinhood_fee_cents)(price_cents, count)
