"""Live order-book state driven by Kalshi WS messages: orderbook_snapshot
replaces a market's book, orderbook_delta mutates one price level, seq gaps
must be detected (missed delta = silently wrong book = false arbs)."""

import pytest

from arb.kalshi_ws import LiveBooks, SeqGap
from arb.model import SettlementKind


def snap(ticker, seq, yes=(), no=(), sid=1, qty=10.0):
    return {"type": "orderbook_snapshot", "sid": sid, "seq": seq,
            "msg": {"market_ticker": ticker,
                    "yes_dollars_fp": [[f"{p/100:.4f}", f"{qty:.2f}"] for p in yes],
                    "no_dollars_fp": [[f"{p/100:.4f}", f"{qty:.2f}"] for p in no]}}


def delta(ticker, seq, side, price_cents, qty, sid=1):
    return {"type": "orderbook_delta", "sid": sid, "seq": seq,
            "msg": {"market_ticker": ticker, "side": side,
                    "price_dollars": f"{price_cents/100:.4f}",
                    "delta_fp": f"{qty:.2f}"}}


TICKER = "KXWCGAME-26JUL09FRAMAR-FRA"


def test_snapshot_sets_best_bid_ask():
    books = LiveBooks()
    changed = books.apply(snap(TICKER, 1, yes=(58, 59), no=(36, 38)))
    assert changed == TICKER
    # yes_bid = best YES bid 59; yes_ask = 100 - best NO bid 38 = 62
    assert books.best(TICKER) == (59, 62)


def test_delta_adds_and_removes_levels():
    books = LiveBooks()
    books.apply(snap(TICKER, 1, yes=(59,), no=(38,)))
    books.apply(delta(TICKER, 2, "yes", 60, 25))       # new best YES bid
    assert books.best(TICKER) == (60, 62)
    books.apply(delta(TICKER, 3, "no", 38, -10))       # zero out best NO level
    assert books.best(TICKER) == (60, None)            # NO side now empty


def test_empty_sides_are_none():
    books = LiveBooks()
    books.apply(snap(TICKER, 1))
    assert books.best(TICKER) == (None, None)
    assert books.best("UNKNOWN-TICKER") == (None, None)


def test_seq_gap_raises():
    books = LiveBooks()
    books.apply(snap(TICKER, 1, yes=(59,)))
    with pytest.raises(SeqGap):
        books.apply(delta(TICKER, 3, "yes", 59, 5))    # seq 2 missing


def test_non_book_messages_ignored():
    books = LiveBooks()
    assert books.apply({"type": "subscribed", "id": 2}) is None


def test_quotes_built_from_books():
    books = LiveBooks()
    books.apply(snap(TICKER, 1, yes=(59,), no=(38,)))
    books.apply(snap("KXWCADVANCE-26JUL09FRAMAR-FRA", 2, yes=(70,), no=(25,)))
    quotes = books.quotes()
    assert len(quotes) == 2
    by_kind = {q.kind: q for q in quotes}
    game = by_kind[SettlementKind.REGULATION_3WAY]
    assert (game.yes_bid, game.yes_ask, game.outcome) == (59, 62, "FRA")
    assert by_kind[SettlementKind.ADVANCE_BINARY].yes_bid == 70


def test_quotes_carry_best_level_quantities():
    books = LiveBooks()
    books.apply(snap(TICKER, 1, yes=(59,), no=(38,), qty=42.0))
    books.apply(delta(TICKER, 2, "yes", 59, 8))       # top up best YES level
    (quote,) = books.quotes()
    assert quote.yes_bid_qty == 50.0                   # 42 + 8 at the best bid
    assert quote.yes_ask_qty == 42.0                   # size of the best NO bid
