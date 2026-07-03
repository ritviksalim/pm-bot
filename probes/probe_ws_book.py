"""Phase 2b.2 — order-book update-rate probe for World Cup match markets.

Answers: how fast does the book actually move on the target contracts?
Outputs one CSV row per observed book event:

    venue,market,ts_recv,msg_type,best_bid,best_ask,inter_arrival_ms

- Polymarket: real WebSocket market channel (public, no auth):
  book snapshots + price_change deltas.
- Kalshi: tries the public WebSocket first; Kalshi's WS has historically
  required authentication, and no accounts exist pre-Phase-1-gate, so on
  auth failure it falls back to polling GET /markets/{ticker}/orderbook at
  a fixed cadence. Polling measures book-change frequency but NOT message
  latency — the summary marks which mode produced the data.

Markets are auto-discovered (World Cup match markets) unless passed
explicitly with --kalshi-tickers / --poly-tokens.

Usage:
    python3 probe_ws_book.py --duration 3600 --location home-mac
    python3 probe_ws_book.py --venue polymarket --poly-tokens <token_id,...>
    python3 probe_ws_book.py --self-test
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import socket
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import websockets

from venues import (
    CLOB_WS,
    KALSHI_PROD,
    KALSHI_WS,
    USER_AGENT,
    discover_wc_markets_kalshi,
    discover_wc_markets_polymarket,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
KALSHI_POLL_SECONDS = 2.0  # per market; keep well under public rate limits


class BookLog:
    def __init__(self, path: Path):
        self._f = path.open("w", newline="")
        self._w = csv.writer(self._f)
        self._w.writerow(["venue", "market", "ts_recv", "msg_type", "best_bid", "best_ask", "inter_arrival_ms"])
        self._last: dict[str, float] = {}
        self.counts: dict[str, int] = {}

    def event(self, venue: str, market: str, msg_type: str, best_bid, best_ask) -> None:
        now = time.time()
        key = f"{venue}:{market}"
        gap = (now - self._last[key]) * 1000 if key in self._last else ""
        self._last[key] = now
        self.counts[key] = self.counts.get(key, 0) + 1
        self._w.writerow([venue, market, f"{now:.6f}", msg_type, best_bid, best_ask, f"{gap:.1f}" if gap else ""])

    def close(self):
        self._f.close()


async def poly_ws(tokens: list[str], log: BookLog, deadline: float, ws_url: str = CLOB_WS) -> None:
    url = f"{ws_url}/market"
    while time.time() < deadline:
        try:
            async with websockets.connect(url, user_agent_header=USER_AGENT) as ws:
                await ws.send(json.dumps({"type": "market", "assets_ids": tokens}))
                while time.time() < deadline:
                    raw = await asyncio.wait_for(ws.recv(), timeout=30)
                    for msg in json.loads(raw) if raw.strip().startswith("[") else [json.loads(raw)]:
                        et = msg.get("event_type", "?")
                        aid = msg.get("asset_id", "?")
                        bb = ba = ""
                        if et == "book":
                            bids, asks = msg.get("bids") or [], msg.get("asks") or []
                            bb = max((b["price"] for b in bids), default="")
                            ba = min((a["price"] for a in asks), default="")
                        log.event("polymarket", aid, et, bb, ba)
        except asyncio.TimeoutError:
            log.event("polymarket", "*", "ws_idle_30s", "", "")
        except Exception as e:  # reconnect with note; scratch probe, not prod
            log.event("polymarket", "*", f"ws_error:{type(e).__name__}", "", "")
            await asyncio.sleep(2)


async def kalshi_ws_or_poll(tickers: list[str], log: BookLog, deadline: float) -> None:
    # Attempt unauthenticated WS once; expected to fail (auth required) pre-Phase-1.
    try:
        async with websockets.connect(KALSHI_WS, user_agent_header=USER_AGENT, open_timeout=10) as ws:
            await ws.send(json.dumps({
                "id": 1, "cmd": "subscribe",
                "params": {"channels": ["orderbook_delta"], "market_tickers": tickers},
            }))
            while time.time() < deadline:
                raw = await asyncio.wait_for(ws.recv(), timeout=30)
                msg = json.loads(raw)
                t = msg.get("type", "?")
                ticker = (msg.get("msg") or {}).get("market_ticker", "?")
                log.event("kalshi", ticker, f"ws:{t}", "", "")
            return
    except Exception as e:
        print(f"[kalshi] WS unavailable unauthenticated ({type(e).__name__}) — falling back to REST polling")
        log.event("kalshi", "*", f"ws_unavailable:{type(e).__name__}", "", "")

    prev: dict[str, str] = {}
    async with httpx.AsyncClient(timeout=10.0, headers={"User-Agent": USER_AGENT}) as c:
        while time.time() < deadline:
            for ticker in tickers:
                try:
                    r = await c.get(f"{KALSHI_PROD}/markets/{ticker}/orderbook", params={"depth": 5})
                    if r.status_code != 200:
                        log.event("kalshi", ticker, f"poll_http_{r.status_code}", "", "")
                        continue
                    ob = r.json().get("orderbook") or {}
                    yes = ob.get("yes") or []
                    no = ob.get("no") or []
                    # Kalshi books are YES-buy / NO-buy ladders; best YES bid and
                    # implied YES ask (= 100 - best NO bid) frame the spread.
                    best_bid = max((lvl[0] for lvl in yes), default="")
                    best_ask = 100 - max((lvl[0] for lvl in no), default=0) if no else ""
                    sig = json.dumps(ob, sort_keys=True)
                    if prev.get(ticker) != sig:
                        prev[ticker] = sig
                        log.event("kalshi", ticker, "poll_book_changed", best_bid, best_ask)
                except httpx.HTTPError as e:
                    log.event("kalshi", ticker, f"poll_error:{type(e).__name__}", "", "")
            await asyncio.sleep(KALSHI_POLL_SECONDS)


async def main(args) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    log = BookLog(DATA_DIR / f"ws_book_{args.location}_{stamp}.csv")
    deadline = time.time() + args.duration
    tasks = []

    if args.venue in ("all", "kalshi"):
        tickers = [t.strip() for t in args.kalshi_tickers.split(",") if t.strip()] or [
            m.market_id for m in discover_wc_markets_kalshi()[:10]
        ]
        print(f"[kalshi] markets: {tickers or 'NONE FOUND'}")
        if tickers:
            tasks.append(kalshi_ws_or_poll(tickers, log, deadline))
    if args.venue in ("all", "polymarket"):
        tokens = [t.strip() for t in args.poly_tokens.split(",") if t.strip()] or [
            m.market_id for m in discover_wc_markets_polymarket()[:10]
        ]
        print(f"[polymarket] tokens: {tokens or 'NONE FOUND'}")
        if tokens:
            tasks.append(poly_ws(tokens, log, deadline))

    if tasks:
        await asyncio.gather(*tasks)
    log.close()
    for key, n in sorted(log.counts.items()):
        print(f"{key}: {n} events over {args.duration}s -> {n / max(args.duration, 1):.3f} events/s")


async def self_test() -> None:
    """Serve fake Polymarket market-channel messages locally and consume them."""
    async def handler(ws):
        await ws.recv()  # subscribe msg
        for i in range(20):
            await ws.send(json.dumps([{
                "event_type": "book", "asset_id": "SELFTEST",
                "bids": [{"price": "0.40", "size": "100"}],
                "asks": [{"price": "0.42", "size": "80"}],
            }]))
            await asyncio.sleep(0.02)
        await asyncio.sleep(1)

    async with websockets.serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        DATA_DIR.mkdir(exist_ok=True)
        log = BookLog(DATA_DIR / "ws_book_selftest.csv")
        await poly_ws(["SELFTEST"], log, deadline=time.time() + 3, ws_url=f"ws://127.0.0.1:{port}")
        log.close()
        n = log.counts.get("polymarket:SELFTEST", 0)
        assert n >= 20, f"expected >=20 events, got {n}"
        print(f"self-test OK ({n} events)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--venue", choices=["all", "kalshi", "polymarket"], default="all")
    ap.add_argument("--duration", type=int, default=3600, help="seconds to record")
    ap.add_argument("--kalshi-tickers", default="", help="comma list; default = auto-discover WC matches")
    ap.add_argument("--poly-tokens", default="", help="comma list of CLOB token ids; default = auto-discover")
    ap.add_argument("--location", default=socket.gethostname())
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    asyncio.run(self_test() if args.self_test else main(args))
