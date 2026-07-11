"""Live Kalshi feed: public (unauthenticated) REST — WC match markets only.

Reuses discovery from probes/venues.py (KXWCGAME + KXWCADVANCE) and polls
GET /markets/{ticker}/orderbook. Runs on an unblocked machine; this dev
container's egress denies Kalshi hosts (probes/README.md).
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from probes.venues import KALSHI_PROD, USER_AGENT, discover_wc_markets_kalshi  # noqa: E402

from arb.model import Quote  # noqa: E402
from arb.pairing import kind_for_kalshi_ticker, parse_kalshi_ticker  # noqa: E402


def _book_to_bid_ask(orderbook: dict) -> tuple[int | None, int | None]:
    """Kalshi books are two bid ladders: YES bids and NO bids.
    Implied YES ask = 100 - best NO bid."""
    yes = orderbook.get("yes") or []
    no = orderbook.get("no") or []
    yes_bid = max((lvl[0] for lvl in yes), default=None)
    best_no_bid = max((lvl[0] for lvl in no), default=None)
    yes_ask = 100 - best_no_bid if best_no_bid is not None else None
    return yes_bid, yes_ask


def _fp_book_to_bid_ask(orderbook_fp: dict) -> tuple[int | None, int | None]:
    """Current API shape (observed 2026-07-06): `orderbook_fp` ladders of
    [price_dollars_str, size_str], e.g. ["0.5900", "121512.58"]."""
    def cents(ladder) -> list[list[int]]:
        return [[round(float(price) * 100), 0] for price, _size in (ladder or [])]
    return _book_to_bid_ask({
        "yes": cents(orderbook_fp.get("yes_dollars")),
        "no": cents(orderbook_fp.get("no_dollars")),
    })


def _response_to_bid_ask(payload: dict) -> tuple[int | None, int | None]:
    """Accept either the legacy `orderbook` or the current `orderbook_fp`."""
    if payload.get("orderbook"):
        return _book_to_bid_ask(payload["orderbook"])
    if payload.get("orderbook_fp"):
        return _fp_book_to_bid_ask(payload["orderbook_fp"])
    return None, None


class KalshiFeed:
    def __init__(self, base: str = KALSHI_PROD, rediscover_seconds: int = 1800):
        self.base = base
        self.rediscover_seconds = rediscover_seconds
        self._tickers: list[str] = []
        self._discovered_at = 0.0
        self._client = httpx.Client(timeout=10.0, headers={"User-Agent": USER_AGENT})

    def _tickers_fresh(self) -> list[str]:
        if time.time() - self._discovered_at > self.rediscover_seconds:
            self._tickers = [m.market_id for m in discover_wc_markets_kalshi(self.base)]
            self._discovered_at = time.time()
        return self._tickers

    def get_quotes(self) -> list[Quote]:
        quotes: list[Quote] = []
        for ticker in self._tickers_fresh():
            parsed = parse_kalshi_ticker(ticker)
            kind = kind_for_kalshi_ticker(ticker)
            if not parsed or not kind:
                continue  # unknown format; skip rather than mis-pair
            fixture, outcome = parsed
            r = self._client.get(f"{self.base}/markets/{ticker}/orderbook",
                                 params={"depth": 1})
            if r.status_code != 200:
                continue
            yes_bid, yes_ask = _response_to_bid_ask(r.json())
            quotes.append(Quote(
                venue="kalshi", market_id=ticker, fixture=fixture, outcome=outcome,
                kind=kind, yes_bid=yes_bid, yes_ask=yes_ask, ts=time.time(),
            ))
        return quotes
