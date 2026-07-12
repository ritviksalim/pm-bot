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


_FX_POLL_SECONDS = 5.0  # IB Gateway snapshot cadence; reqTickers is not free


def _forecastex_quotes(args, kalshi_quotes) -> list:
    """Merge-in ForecastEx quotes (cross-venue detection). Lazy: the feed
    connects to IB Gateway on first use, pairing only fixtures Kalshi already
    tracks; quotes are polled at most every _FX_POLL_SECONDS."""
    if not getattr(args, "forecastex", False):
        return []
    if not hasattr(args, "_fx_feed"):
        from arb.forecastex_feed import ForecastExFeed
        fixtures = {(q.fixture.team_a, q.fixture.team_b): q.fixture.match_date
                    for q in kalshi_quotes}
        args._fx_feed = ForecastExFeed(fixtures)
        args._fx_cache, args._fx_at = [], 0.0
    if time.time() - args._fx_at >= _FX_POLL_SECONDS:
        args._fx_cache, args._fx_at = args._fx_feed.get_quotes(), time.time()
    return args._fx_cache


def _oddsapi_quotes(args, kalshi_quotes) -> list:
    """Merge-in The Odds API sportsbook prices (signal-only cross-venue
    detection). Lazy: builds the feed from the fixtures Kalshi already tracks
    and polls at most every --odds-interval seconds. The Odds API is
    credit-metered (1 credit/poll), so this cadence is decoupled from the
    Kalshi scan interval and defaults far slower to conserve the free tier."""
    if not getattr(args, "oddsapi", False):
        return []
    if not hasattr(args, "_odds_feed"):
        from arb.oddsapi_feed import OddsApiFeed, load_odds_api_key
        fixtures = {(q.fixture.team_a, q.fixture.team_b): q.fixture.match_date
                    for q in kalshi_quotes}
        args._odds_feed = OddsApiFeed(fixtures, load_odds_api_key(),
                                      regions=args.odds_regions)
        args._odds_cache, args._odds_at = [], 0.0
    if time.time() - args._odds_at >= args.odds_interval:
        args._odds_cache, args._odds_at = args._odds_feed.get_quotes(), time.time()
    return args._odds_cache


def _evaluate(quotes, ledger, args, quiet: bool = False) -> None:
    ledger.log_scan(quotes)
    opps = find_opportunities(
        quotes, discrepancy_threshold_cents=args.threshold,
        cross_venue_only=not args.include_intra_book)
    for opp in opps:
        ledger.log_opportunity(opp)
        line = (f"{opp.kind} {opp.fixture.key()} [{opp.settlement.value}] "
                f"edge={opp.edge_cents}c fees={opp.fees_cents}c :: "
                + " + ".join(f"{l.side}@{l.price_cents}c {l.outcome}[{l.kind}]"
                             for l in opp.legs))
        if opp.kind.startswith("arb") and opp.edge_cents >= args.min_edge:
            trade_id = ledger.book(opp)
            line += f"  -> booked paper trade #{trade_id}" if trade_id else "  (already held)"
        elif opp.kind == "maker_near_lock":
            trial_id = ledger.open_maker_trial(opp)
            line += (f"  -> resting maker trial #{trial_id}" if trial_id
                     else "  (trial already resting)")
        print(line)
    filled = ledger.update_maker_trials(quotes)
    if filled:
        print(f"maker trial fill: {filled} resting leg(s) traded through")
    if not opps and not quiet:
        print(f"no opportunities across {len(quotes)} quotes")


def _scan_ws(args, ledger) -> None:
    """Stream books over the authenticated WS; evaluate on every change."""
    import asyncio

    from arb.kalshi_auth import KalshiSigner, load_credentials
    from arb.kalshi_ws import stream_quotes
    from probes.venues import KALSHI_PROD, discover_wc_markets_kalshi
    from arb.pairing import parse_kalshi_ticker

    signer = KalshiSigner(*load_credentials())
    tickers = [m.market_id for m in discover_wc_markets_kalshi(KALSHI_PROD)
               if parse_kalshi_ticker(m.market_id)]
    if not tickers:
        raise SystemExit("no live WC markets discovered")
    print(f"streaming {len(tickers)} markets over WebSocket (ctrl-C to stop)")

    def on_books(books):
        quotes = books.quotes()
        merged = quotes + _forecastex_quotes(args, quotes) + _oddsapi_quotes(args, quotes)
        _evaluate(merged, ledger, args, quiet=True)

    asyncio.run(stream_quotes(tickers, signer, on_books))


def cmd_scan(args) -> None:
    ledger = PaperLedger(args.db, size=args.size, slippage_cents=args.slippage)
    if args.ws:
        _scan_ws(args, ledger)
        return
    while True:
        quotes = _gather(args)
        merged = quotes + _forecastex_quotes(args, quotes) + _oddsapi_quotes(args, quotes)
        _evaluate(merged, ledger, args)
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
    g.add_argument("--ws", action="store_true",
                   help="stream books over authenticated WebSocket (needs API key; "
                        "still read-only) and evaluate on every book change")
    scan.add_argument("--interval", type=int, default=30, help="seconds between scans")
    scan.add_argument("--kalshi-csv", help="CSV instead of live Kalshi feed")
    scan.add_argument("--forecastex", action="store_true",
                      help="also poll ForecastEx (IBKR) via IB Gateway and run"
                           " cross-venue detection (read-only; needs Gateway"
                           " running with API enabled)")
    scan.add_argument("--oddsapi", action="store_true",
                      help="also pull sportsbook prices from The Odds API"
                           " (signal-only cross-venue discrepancies; needs"
                           " ODDS_API_KEY in the environment or .env)")
    scan.add_argument("--odds-regions", default="us",
                      help="Odds API regions (comma-separated: us,us2,uk,eu,au)")
    scan.add_argument("--odds-interval", type=int, default=300,
                      help="seconds between Odds API polls (credit-metered:"
                           " 1 credit/poll; default 300 = ~288 credits/day)")
    scan.add_argument("--include-intra-book", action="store_true",
                      help="also surface single-venue (intra-book) locks;"
                           " by default scan reports only inter-book"
                           " (cross-venue) opportunities")
    scan.add_argument("--size", type=int, default=100, help="paper contracts per leg")
    scan.add_argument("--slippage", type=int, default=0, help="cents added per leg")
    scan.add_argument("--min-edge", type=int, default=1, help="min cents edge to book")
    scan.add_argument("--threshold", type=int, default=3,
                      help="discrepancy alert cents (cross-venue)")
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
