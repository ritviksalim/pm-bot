"""Kalshi WebSocket order-book feed (authenticated, read-only).

Maintains live books from `orderbook_snapshot` / `orderbook_delta` messages
(docs.kalshi.com/websockets, accessed 2026-07-06; prices arrive as dollar
strings, e.g. "0.5900"). A seq gap means a missed delta — the book would be
silently wrong and could manufacture false arbs — so we raise and the caller
reconnects for a fresh snapshot.
"""

from __future__ import annotations

import json
import time

from arb.model import Fixture, Quote, SettlementKind
from arb.pairing import kind_for_kalshi_ticker, parse_kalshi_ticker


class SeqGap(Exception):
    """A WS message was missed; book state is untrustworthy. Reconnect."""


def _cents(price_dollars: str) -> int:
    return round(float(price_dollars) * 100)


class LiveBooks:
    """Book state per market ticker: two bid ladders {price_cents: qty}."""

    def __init__(self) -> None:
        self._books: dict[str, dict[str, dict[int, float]]] = {}
        self._last_seq: dict[int, int] = {}  # per sid
        # Ticker strings are immutable, so parse each one once and reuse the
        # (fixture, outcome, kind) triple; None marks a non-WC ticker.
        self._parsed: dict[str, tuple[Fixture, str, SettlementKind] | None] = {}

    def apply(self, raw: dict) -> str | None:
        """Apply one WS message; returns the ticker whose book changed,
        None for non-book messages. Raises SeqGap on a missed message."""
        msg_type = raw.get("type")
        if msg_type not in ("orderbook_snapshot", "orderbook_delta"):
            return None
        sid, seq = raw.get("sid"), raw.get("seq")
        last = self._last_seq.get(sid)
        if last is not None and seq != last + 1:
            raise SeqGap(f"sid={sid} expected seq {last + 1}, got {seq}")
        self._last_seq[sid] = seq

        msg = raw["msg"]
        ticker = msg["market_ticker"]
        if msg_type == "orderbook_snapshot":
            self._books[ticker] = {
                side: {_cents(p): float(q)
                       for p, q in (msg.get(f"{side}_dollars_fp") or [])}
                for side in ("yes", "no")
            }
        else:
            book = self._books.setdefault(ticker, {"yes": {}, "no": {}})
            ladder = book[msg["side"]]
            price = _cents(msg["price_dollars"])
            qty = ladder.get(price, 0.0) + float(msg["delta_fp"])
            if qty > 0:
                ladder[price] = qty
            else:
                ladder.pop(price, None)
        return ticker

    def best(self, ticker: str) -> tuple[int | None, int | None]:
        """(yes_bid, implied yes_ask) in cents; ask = 100 - best NO bid."""
        bid, _, ask, _ = self.best_depth(ticker)
        return bid, ask

    def best_depth(self, ticker: str) -> tuple[int | None, float | None,
                                               int | None, float | None]:
        """(yes_bid, bid_qty, yes_ask, ask_qty); the ask and its qty come
        from the best NO bid that implies it."""
        book = self._books.get(ticker)
        if not book:
            return None, None, None, None
        yes_bid = max(book["yes"], default=None)
        bid_qty = book["yes"][yes_bid] if yes_bid is not None else None
        best_no_bid = max(book["no"], default=None)
        if best_no_bid is not None:
            yes_ask, ask_qty = 100 - best_no_bid, book["no"][best_no_bid]
        else:
            yes_ask, ask_qty = None, None
        return yes_bid, bid_qty, yes_ask, ask_qty

    def _ticker_meta(self, ticker: str) -> tuple[Fixture, str, SettlementKind] | None:
        if ticker not in self._parsed:
            parsed = parse_kalshi_ticker(ticker)
            kind = kind_for_kalshi_ticker(ticker)
            self._parsed[ticker] = (*parsed, kind) if parsed and kind else None
        return self._parsed[ticker]

    def quotes(self) -> list[Quote]:
        out: list[Quote] = []
        now = time.time()
        for ticker in self._books:
            meta = self._ticker_meta(ticker)
            if meta is None:
                continue
            fixture, outcome, kind = meta
            yes_bid, bid_qty, yes_ask, ask_qty = self.best_depth(ticker)
            out.append(Quote(venue="kalshi", market_id=ticker, fixture=fixture,
                             outcome=outcome, kind=kind, yes_bid=yes_bid,
                             yes_ask=yes_ask, ts=now,
                             yes_bid_qty=bid_qty, yes_ask_qty=ask_qty))
        return out


async def stream_quotes(tickers, signer, on_books, url=None,
                        min_eval_interval: float = 0.25):
    """Connect, subscribe to orderbook_delta for `tickers`, and call
    `on_books(live_books)` after each book change (throttled). Reconnects on
    seq gaps and connection drops; runs until cancelled."""
    import asyncio

    import websockets

    from arb.kalshi_auth import WS_URL
    url = url or WS_URL
    while True:
        try:
            async with websockets.connect(url, additional_headers=signer.ws_headers()) as ws:
                await ws.send(json.dumps({
                    "id": 1, "cmd": "subscribe",
                    "params": {"channels": ["orderbook_delta"],
                               "market_tickers": list(tickers)},
                }))
                books = LiveBooks()
                last_eval = 0.0
                async for raw in ws:
                    if books.apply(json.loads(raw)) is None:
                        continue
                    now = time.monotonic()
                    if now - last_eval >= min_eval_interval:
                        last_eval = now
                        on_books(books)
        except SeqGap as e:
            print(f"ws: {e}; reconnecting for a fresh snapshot")
        except (OSError, websockets.WebSocketException) as e:
            print(f"ws: connection lost ({e}); reconnecting in 3s")
            await asyncio.sleep(3)
