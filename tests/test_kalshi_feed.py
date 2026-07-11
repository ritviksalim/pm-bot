"""Kalshi orderbook response parsing — covers both API shapes:
the legacy integer-cent `orderbook` and the current `orderbook_fp`
(string dollar prices), observed live 2026-07-06."""

from arb.kalshi_feed import _book_to_bid_ask, _response_to_bid_ask


def test_legacy_cents_book():
    book = {"yes": [[36, 100], [38, 50]], "no": [[60, 100], [61, 25]]}
    assert _book_to_bid_ask(book) == (38, 39)  # ask = 100 - best NO bid 61


def test_legacy_empty_sides():
    assert _book_to_bid_ask({"yes": [], "no": []}) == (None, None)
    assert _book_to_bid_ask({}) == (None, None)


def test_fp_dollars_book():
    # Live shape as of 2026-07-06: string dollars, ladders of [price, size].
    resp = {"orderbook_fp": {
        "yes_dollars": [["0.5900", "121512.58"], ["0.6000", "494450.98"]],
        "no_dollars": [["0.3600", "233526.00"], ["0.3800", "633750.80"]],
    }}
    # yes_bid = best (max) yes bid = 60; yes_ask = 100 - best no bid 38 = 62
    assert _response_to_bid_ask(resp) == (60, 62)


def test_fp_empty_book():
    assert _response_to_bid_ask({"orderbook_fp": {"yes_dollars": [], "no_dollars": None}}) == (None, None)
    assert _response_to_bid_ask({}) == (None, None)


def test_legacy_response_still_parses():
    resp = {"orderbook": {"yes": [[36, 100]], "no": [[61, 25]]}}
    assert _response_to_bid_ask(resp) == (36, 39)
