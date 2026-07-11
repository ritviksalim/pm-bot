"""Per-stage latency benchmark for the arb hot path.

Replays synthetic-but-realistic Kalshi WS traffic (deterministic seed)
through the real pipeline and times each stage:

    parse   json.loads of the raw WS frame
    apply   LiveBooks.apply (snapshot/delta bookkeeping)
    quotes  LiveBooks.quotes() (ticker parse + Quote rebuild)
    detect  find_opportunities over the quote set
    ledger  PaperLedger.log_scan (the unconditional SQLite write per eval)
    e2e     one message through all of the above, as `scan --ws` does

Numbers are wall-clock microseconds; report p50/p90/p99/mean per stage.

    python -m bench.latency_bench --markets 25 --messages 8000 --json
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import time
from pathlib import Path

from arb.detect import find_opportunities
from arb.kalshi_ws import LiveBooks
from arb.paper import PaperLedger

_TEAMS = ["USA", "FRA", "BRA", "ARG", "ESP", "BEL", "NOR", "ENG", "GER", "POR",
          "MAR", "COL", "SUI", "EGY", "JPN", "MEX", "NED", "CRO", "URU", "SEN"]


def synth_messages(n_markets: int, n_messages: int, seed: int = 7) -> list[str]:
    """Raw (serialized) WS frames: one snapshot per market, then random
    single-level deltas. Tickers follow the real KXWCGAME/KXWCADVANCE format
    so pairing/detection exercise their real code paths."""
    rng = random.Random(seed)
    tickers: list[str] = []
    fixtures = []
    day = 9
    while len(tickers) < n_markets:
        a, b = rng.sample(_TEAMS, 2)
        event = f"26JUL{day:02d}{a}{b}"
        day = day % 27 + 1
        fixtures.append((a, b))
        tickers += [f"KXWCGAME-{event}-{a}", f"KXWCGAME-{event}-TIE",
                    f"KXWCGAME-{event}-{b}", f"KXWCADVANCE-{event}-{a}",
                    f"KXWCADVANCE-{event}-{b}"]
    tickers = tickers[:n_markets]

    frames: list[str] = []
    seq = 0
    mids = {}
    for t in tickers:
        seq += 1
        mid = rng.randint(15, 85)
        mids[t] = mid
        frames.append(json.dumps({
            "type": "orderbook_snapshot", "sid": 1, "seq": seq,
            "msg": {"market_ticker": t,
                    "yes_dollars_fp": [[f"{(mid - d)/100:.4f}", "50.00"] for d in range(1, 4)],
                    "no_dollars_fp": [[f"{(100 - mid - d)/100:.4f}", "50.00"] for d in range(1, 4)]},
        }))
    while len(frames) < n_messages:
        seq += 1
        t = rng.choice(tickers)
        side = rng.choice(["yes", "no"])
        base = mids[t] if side == "yes" else 100 - mids[t]
        price = min(99, max(1, base + rng.randint(-3, 1)))
        frames.append(json.dumps({
            "type": "orderbook_delta", "sid": 1, "seq": seq,
            "msg": {"market_ticker": t, "side": side,
                    "price_dollars": f"{price/100:.4f}",
                    "delta_fp": f"{rng.choice([10, 25, -10, 50]):.2f}"},
        }))
    return frames


def _percentiles(ns: list[int]) -> dict:
    us = sorted(v / 1000 for v in ns)
    q = statistics.quantiles(us, n=100)
    return {"n": len(us), "mean_us": round(statistics.fmean(us), 2),
            "p50_us": round(q[49], 2), "p90_us": round(q[89], 2),
            "p99_us": round(q[98], 2)}


def run_bench(n_markets: int, n_messages: int, db_path: str | Path,
              seed: int = 7) -> dict:
    frames = synth_messages(n_markets, n_messages, seed)
    ledger = PaperLedger(db_path)
    books = LiveBooks()
    timings: dict[str, list[int]] = {k: [] for k in
                                     ("parse", "apply", "quotes", "detect", "ledger", "e2e")}
    for frame in frames:
        t0 = time.perf_counter_ns()
        raw = json.loads(frame)
        t1 = time.perf_counter_ns()
        books.apply(raw)
        t2 = time.perf_counter_ns()
        quotes = books.quotes()
        t3 = time.perf_counter_ns()
        find_opportunities(quotes)
        t4 = time.perf_counter_ns()
        ledger.log_scan(quotes)
        t5 = time.perf_counter_ns()
        timings["parse"].append(t1 - t0)
        timings["apply"].append(t2 - t1)
        timings["quotes"].append(t3 - t2)
        timings["detect"].append(t4 - t3)
        timings["ledger"].append(t5 - t4)
        timings["e2e"].append(t5 - t0)
    stages = {k: _percentiles(v) for k, v in timings.items()}
    total_p99 = sum(stages[k]["p99_us"] for k in
                    ("parse", "apply", "quotes", "detect", "ledger"))
    for k in ("parse", "apply", "quotes", "detect", "ledger"):
        stages[k]["p99_share_pct"] = round(100 * stages[k]["p99_us"] / total_p99, 1)
    return {"markets": n_markets, "messages": n_messages, "seed": seed,
            "stages": stages}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--markets", type=int, default=25)
    ap.add_argument("--messages", type=int, default=8000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--db", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        db = args.db or str(Path(td) / "bench.db")
        result = run_bench(args.markets, args.messages, db, args.seed)
    if args.json:
        print(json.dumps(result))
    else:
        for stage, s in result["stages"].items():
            share = f"  ({s['p99_share_pct']}% of p99)" if "p99_share_pct" in s else ""
            print(f"{stage:8s} p50={s['p50_us']:>8.1f}us  p90={s['p90_us']:>8.1f}us  "
                  f"p99={s['p99_us']:>8.1f}us  mean={s['mean_us']:>8.1f}us{share}")


if __name__ == "__main__":
    main()
