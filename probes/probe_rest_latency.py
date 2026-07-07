"""Phase 2b.1 — REST round-trip latency probe (public, unauthenticated).

Measures sequential GET round-trips to each venue's lightest public
market-data endpoint and writes one CSV row per request:

    venue,endpoint,run_location,ts_sent,ts_recv,rtt_ms,http_status

plus a percentile summary (p50/p90/p99) per venue to stdout and a
`*_summary.csv` next to the raw file.

Run from the machine you actually care about (home, AWS us-east-1) — numbers
from other locations are only comparative. Per PLAN.md: >=1,000 requests per
venue per run, >=3 runs on different days/times.

Usage:
    python3 probe_rest_latency.py --n 1000 --location home-mac
    python3 probe_rest_latency.py --venues kalshi,gamma --n 200 --location aws-use1
    python3 probe_rest_latency.py --self-test
"""

from __future__ import annotations

import argparse
import csv
import socket
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from venues import CLOB, GAMMA, KALSHI_DEMO, KALSHI_PROD, USER_AGENT

# venue -> lightest public GET that exercises the trading-API stack
TARGETS = {
    "kalshi": f"{KALSHI_PROD}/exchange/status",
    "kalshi-demo": f"{KALSHI_DEMO}/exchange/status",
    "gamma": f"{GAMMA}/events?limit=1",
    "clob": f"{CLOB}/ok",
}

PACE_SECONDS = 0.05  # polite: 20 req/s max, far under public rate limits
DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def run_probe(venues: list[str], n: int, location: str, targets: dict[str, str]) -> Path:
    DATA_DIR.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = DATA_DIR / f"rest_latency_{location}_{stamp}.csv"
    rows_by_venue: dict[str, list[float]] = {v: [] for v in venues}

    with out.open("w", newline="") as f, httpx.Client(
        timeout=10.0, headers={"User-Agent": USER_AGENT}
    ) as client:
        w = csv.writer(f)
        w.writerow(["venue", "endpoint", "run_location", "ts_sent", "ts_recv", "rtt_ms", "http_status"])
        for i in range(n):
            for venue in venues:
                url = targets[venue]
                ts_sent = time.time()
                try:
                    r = client.get(url)
                    status = r.status_code
                except httpx.HTTPError as e:
                    status = f"ERR:{type(e).__name__}"
                ts_recv = time.time()
                rtt_ms = (ts_recv - ts_sent) * 1000
                w.writerow([venue, url, location, f"{ts_sent:.6f}", f"{ts_recv:.6f}", f"{rtt_ms:.2f}", status])
                if status == 200:
                    rows_by_venue[venue].append(rtt_ms)
                if status == 429:
                    time.sleep(2.0)  # back off hard; this probe must never look abusive
                time.sleep(PACE_SECONDS)
            if (i + 1) % 100 == 0:
                print(f"  {i + 1}/{n} rounds done")

    summary = DATA_DIR / f"{out.stem}_summary.csv"
    with summary.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["venue", "run_location", "n_ok", "p50_ms", "p90_ms", "p99_ms"])
        for venue, rtts in rows_by_venue.items():
            if not rtts:
                print(f"{venue:12s} no successful requests — check connectivity/geo-blocking")
                w.writerow([venue, location, 0, "", "", ""])
                continue
            qs = statistics.quantiles(rtts, n=100)
            p50, p90, p99 = qs[49], qs[89], qs[98]
            print(f"{venue:12s} n={len(rtts):5d}  p50={p50:7.1f}ms  p90={p90:7.1f}ms  p99={p99:7.1f}ms")
            w.writerow([venue, location, len(rtts), f"{p50:.1f}", f"{p90:.1f}", f"{p99:.1f}"])
    print(f"raw: {out}\nsummary: {summary}")
    return out


def self_test() -> None:
    """Run the probe loop against a local HTTP server to validate the plumbing."""
    import http.server
    import threading

    class Ok(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Ok)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    out = run_probe(["selftest"], 50, "self-test", {"selftest": url})
    with out.open() as f:
        n = sum(1 for _ in f) - 1
    assert n == 50, f"expected 50 rows, got {n}"
    print("self-test OK")
    srv.shutdown()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--n", type=int, default=1000, help="requests per venue")
    ap.add_argument("--venues", default=",".join(TARGETS), help="comma list of: " + ",".join(TARGETS))
    ap.add_argument("--location", default=socket.gethostname(), help="label for where this runs")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        self_test()
    else:
        run_probe([v.strip() for v in args.venues.split(",") if v.strip()], args.n, args.location, TARGETS)
