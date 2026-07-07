"""CLI: Kalshi-only World Cup arbitrage paper trial — scan, settle, report.

    python -m arb scan --watch --interval 30        # live public Kalshi feed
    python -m arb scan --once --kalshi-csv k.csv    # offline/testing
    python -m arb settle --auto                     # from Kalshi's own results
    python -m arb settle 2026-07-09 USA FRA --advancer USA --regulation DRAW
    python -m arb report --json
"""

from __future__ import annotations

import argparse
import json
import time

from arb.csv_feed import read_quotes
from arb.detect import find_opportunities
from arb.model import SettlementKind
from arb.paper import PaperLedger


def _gather(args) -> list:
    if args.kalshi_csv:
        return read_quotes(args.kalshi_csv, venue="kalshi")
    from arb.kalshi_feed import KalshiFeed  # network import only when needed
    if not hasattr(args, "_kalshi_feed"):
        args._kalshi_feed = KalshiFeed()
    return args._kalshi_feed.get_quotes()


def cmd_scan(args) -> None:
    ledger = PaperLedger(args.db, size=args.size, slippage_cents=args.slippage)
    while True:
        quotes = _gather(args)
        ledger.log_scan(quotes)
        opps = find_opportunities(quotes, discrepancy_threshold_cents=args.threshold)
        for opp in opps:
            ledger.log_opportunity(opp)
            line = (f"{opp.kind} {opp.fixture.key()} [{opp.settlement.value}] "
                    f"edge={opp.edge_cents}c fees={opp.fees_cents}c :: "
                    + " + ".join(f"{l.side}@{l.price_cents}c {l.outcome}[{l.kind}]"
                                 for l in opp.legs))
            if opp.kind.startswith("arb") and opp.edge_cents >= args.min_edge:
                trade_id = ledger.book(opp)
                line += f"  -> booked paper trade #{trade_id}" if trade_id else "  (already held)"
            print(line)
        if not opps:
            print(f"no opportunities across {len(quotes)} quotes")
        if args.once:
            break
        time.sleep(args.interval)


def cmd_settle(args) -> None:
    ledger = PaperLedger(args.db)
    if args.auto:
        from arb.results import fetch_market_result
        n = ledger.settle_auto(fetch_market_result)
        print(f"auto-settled {n} trade(s) from Kalshi market results")
        return
    winners = {}
    if args.advancer:
        winners[SettlementKind.ADVANCE_BINARY.value] = args.advancer.upper()
    if args.regulation:
        winners[SettlementKind.REGULATION_3WAY.value] = args.regulation.upper()
    if not winners:
        raise SystemExit("provide --advancer and/or --regulation, or use --auto")
    n = ledger.settle(args.date, [args.team_a, args.team_b], winners)
    print(f"settled {n} trade(s) on {args.date} {args.team_a}-{args.team_b} "
          f"with {winners}")


def cmd_report(args) -> None:
    rep = PaperLedger(args.db).report()
    if args.json:
        print(json.dumps(rep))
    else:
        for k, v in rep.items():
            print(f"{k:22s} {v}")
        print(f"{'total_pnl_dollars':22s} {rep['total_pnl_cents'] / 100:.2f}")


def main() -> None:
    ap = argparse.ArgumentParser(prog="arb", description=__doc__)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", default="data/paper.db")
    sub = ap.add_subparsers(dest="cmd", required=True)

    scan = sub.add_parser("scan", help="detect arbs and book paper trades", parents=[common])
    g = scan.add_mutually_exclusive_group(required=True)
    g.add_argument("--once", action="store_true")
    g.add_argument("--watch", action="store_true")
    scan.add_argument("--interval", type=int, default=30, help="seconds between scans")
    scan.add_argument("--kalshi-csv", help="CSV instead of live Kalshi feed")
    scan.add_argument("--size", type=int, default=100, help="paper contracts per leg")
    scan.add_argument("--slippage", type=int, default=0, help="cents added per leg")
    scan.add_argument("--min-edge", type=int, default=1, help="min cents edge to book")
    scan.add_argument("--threshold", type=int, default=3,
                      help="discrepancy alert cents (inert single-venue)")
    scan.set_defaults(fn=cmd_scan)

    settle = sub.add_parser("settle", help="settle a fixture (auto from Kalshi, or manual)",
                            parents=[common])
    settle.add_argument("date", nargs="?", help="YYYY-MM-DD (omit with --auto)")
    settle.add_argument("team_a", nargs="?")
    settle.add_argument("team_b", nargs="?")
    settle.add_argument("--auto", action="store_true",
                        help="settle open trades from Kalshi's own market results")
    settle.add_argument("--advancer", help="team that advanced (incl. ET/pens)")
    settle.add_argument("--regulation", help="90-min result: team code or DRAW")
    settle.set_defaults(fn=cmd_settle)

    report = sub.add_parser("report", help="opportunity + paper P&L summary", parents=[common])
    report.add_argument("--json", action="store_true")
    report.set_defaults(fn=cmd_report)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
