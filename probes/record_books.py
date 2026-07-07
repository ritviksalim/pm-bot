"""Phase 2b.3 — unattended book recorder for World Cup match markets.

Records every observed book event (snapshots, deltas, trades, polls) to
SQLite for later replay in the Phase 4 backtester. Designed to run for days:
reconnect loops, gap markers, and periodic re-discovery so newly listed
knockout matches get picked up automatically.

TIME-CRITICAL: the tournament ends 2026-07-19. Every un-recorded match is
backtest data lost forever. Start this on a machine that stays on.

Schema (table `events`):
    id INTEGER PRIMARY KEY, venue TEXT, market TEXT, ts_recv REAL,
    type TEXT, payload TEXT (raw JSON)
`type` values: book / price_change / last_trade_price / poll_book /
gap (recorder restarted or reconnected) / discovery (market set snapshot).

Usage:
    python3 record_books.py                      # runs until Ctrl-C
    python3 record_books.py --db data/books.db --rediscover-minutes 30
    python3 record_books.py --self-test
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import time
from pathlib import Path

import httpx
import websockets

from venues import (
    CLOB_WS,
    KALSHI_PROD,
    USER_AGENT,
    discover_wc_markets_kalshi,
    discover_wc_markets_polymarket,
)

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
KALSHI_POLL_SECONDS = 2.0


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS events ("
            "id INTEGER PRIMARY KEY, venue TEXT, market TEXT, ts_recv REAL, type TEXT, payload TEXT)"
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS ix_events ON events(venue, market, ts_recv)")
        self._pending = 0

    def add(self, venue: str, market: str, type_: str, payload) -> None:
        self.db.execute(
            "INSERT INTO events (venue, market, ts_recv, type, payload) VALUES (?,?,?,?,?)",
            (venue, market, time.time(), type_, json.dumps(payload, separators=(",", ":"))),
        )
        self._pending += 1
        if self._pending >= 200:
            self.db.commit()
            self._pending = 0

    def flush(self):
        self.db.commit()
        self._pending = 0


async def record_polymarket(tokens: list[str], store: Store, stop: asyncio.Event, ws_url: str = CLOB_WS) -> None:
    url = f"{ws_url}/market"
    while not stop.is_set():
        try:
            async with websockets.connect(url, user_agent_header=USER_AGENT) as ws:
                await ws.send(json.dumps({"type": "market", "assets_ids": tokens}))
                store.add("polymarket", "*", "gap", {"note": "connected", "tokens": len(tokens)})
                while not stop.is_set():
                    raw = await asyncio.wait_for(ws.recv(), timeout=60)
                    msgs = json.loads(raw)
                    for msg in msgs if isinstance(msgs, list) else [msgs]:
                        store.add(
                            "polymarket",
                            msg.get("asset_id", "?"),
                            msg.get("event_type", "?"),
                            msg,
                        )
        except Exception as e:
            store.add("polymarket", "*", "gap", {"error": type(e).__name__})
            await asyncio.sleep(5)


async def record_kalshi_poll(tickers: list[str], store: Store, stop: asyncio.Event) -> None:
    """REST polling (public). WS needs auth we don't have pre-Phase-1."""
    prev: dict[str, str] = {}
    async with httpx.AsyncClient(timeout=10.0, headers={"User-Agent": USER_AGENT}) as c:
        while not stop.is_set():
            for ticker in tickers:
                try:
                    r = await c.get(f"{KALSHI_PROD}/markets/{ticker}/orderbook", params={"depth": 10})
                    if r.status_code != 200:
                        store.add("kalshi", ticker, "gap", {"http": r.status_code})
                        continue
                    ob = r.json().get("orderbook") or {}
                    sig = json.dumps(ob, sort_keys=True)
                    if prev.get(ticker) != sig:
                        prev[ticker] = sig
                        store.add("kalshi", ticker, "poll_book", ob)
                except httpx.HTTPError as e:
                    store.add("kalshi", ticker, "gap", {"error": type(e).__name__})
            store.flush()
            await asyncio.sleep(KALSHI_POLL_SECONDS)


async def main(args) -> None:
    store = Store(Path(args.db))
    print(f"recording to {args.db} — Ctrl-C to stop")
    while True:  # one discovery cycle per iteration
        kalshi = [m.market_id for m in discover_wc_markets_kalshi()]
        poly = [m.market_id for m in discover_wc_markets_polymarket()]
        store.add("*", "*", "discovery", {"kalshi": kalshi, "polymarket": poly})
        store.flush()
        print(f"[cycle] kalshi={len(kalshi)} polymarket={len(poly)} markets; "
              f"re-discovering in {args.rediscover_minutes} min")
        if not kalshi and not poly:
            print("[cycle] nothing found — check WC_TITLE_RE in venues.py against live listings")
        stop = asyncio.Event()
        tasks = []
        if poly:
            tasks.append(asyncio.create_task(record_polymarket(poly, store, stop)))
        if kalshi:
            tasks.append(asyncio.create_task(record_kalshi_poll(kalshi, store, stop)))
        await asyncio.sleep(args.rediscover_minutes * 60)
        stop.set()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        store.flush()


async def self_test() -> None:
    """Local fake Polymarket feed -> assert rows land in SQLite."""
    async def handler(ws):
        await ws.recv()
        for i in range(15):
            await ws.send(json.dumps([{"event_type": "price_change", "asset_id": "SELFTEST",
                                       "changes": [{"price": "0.4", "size": str(i)}]}]))
            await asyncio.sleep(0.02)
        await asyncio.sleep(1)

    db_path = DATA_DIR / "record_selftest.db"
    db_path.unlink(missing_ok=True)
    async with websockets.serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        store = Store(db_path)
        stop = asyncio.Event()
        task = asyncio.create_task(
            record_polymarket(["SELFTEST"], store, stop, ws_url=f"ws://127.0.0.1:{port}")
        )
        await asyncio.sleep(2)
        stop.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        store.flush()
        n = store.db.execute(
            "SELECT COUNT(*) FROM events WHERE type='price_change'"
        ).fetchone()[0]
        assert n >= 15, f"expected >=15 price_change rows, got {n}"
        print(f"self-test OK ({n} rows in {db_path})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=str(DATA_DIR / "books.db"))
    ap.add_argument("--rediscover-minutes", type=int, default=30)
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    try:
        asyncio.run(self_test() if args.self_test else main(args))
    except KeyboardInterrupt:
        print("stopped")
