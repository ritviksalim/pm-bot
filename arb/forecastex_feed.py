"""ForecastEx (IBKR) feed: World Cup event contracts over the TWS API.

Requires IB Gateway (or TWS) running locally with API access enabled and an
IBKR login — there is no public ForecastEx market-data endpoint (the website
runs through IBKR's authenticated portal). Read-only: this module only ever
requests contract details and quotes.

Contract discovery matches FORECASTX contract descriptions against fixtures
we already track on Kalshi, so cross-venue pairing can only happen on the
same match + date. Descriptions that don't match are logged, never guessed.
NOTE: the description shapes in `match_wc_contract` follow ForecastTrader's
public listings; verify against live contractDetails on first connect.
"""

from __future__ import annotations

import re
import time
from datetime import date, datetime

from arb.model import DRAW, Fixture, Quote, SettlementKind

# 2026 WC knockout-stage teams; extend as needed. Lowercase name -> FIFA code.
TEAM_CODES = {
    "usa": "USA", "united states": "USA", "france": "FRA", "brazil": "BRA",
    "argentina": "ARG", "spain": "ESP", "belgium": "BEL", "norway": "NOR",
    "england": "ENG", "germany": "GER", "portugal": "POR", "morocco": "MAR",
    "colombia": "COL", "switzerland": "SUI", "egypt": "EGY", "japan": "JPN",
    "mexico": "MEX", "netherlands": "NED", "croatia": "CRO", "uruguay": "URU",
}

_DATE_RE = re.compile(r"on ([A-Z][a-z]{2}) (\d{1,2}), (\d{4})")


def match_wc_contract(
    description: str,
    fixtures: dict[tuple[str, str], date],
) -> tuple[Fixture, str, SettlementKind] | None:
    """Map a FORECASTX contract description to (fixture, outcome, kind);
    None when it isn't a WC match contract for a fixture we track."""
    m = _DATE_RE.search(description)
    if not m:
        return None
    try:
        when = datetime.strptime(" ".join(m.groups()), "%b %d %Y").date()
    except ValueError:
        return None
    text = description.lower()
    if "world cup" not in text:
        return None

    mentioned: dict[str, int] = {}  # code -> earliest position in text
    for name, code in TEAM_CODES.items():
        pos = text.find(name)
        if pos >= 0 and (code not in mentioned or pos < mentioned[code]):
            mentioned[code] = pos
    fixture = next(
        (Fixture(d, a, b) for (a, b), d in fixtures.items()
         if d == when and mentioned and set(mentioned) <= {a, b}),
        None,
    )
    if fixture is None:
        return None
    by_position = sorted(mentioned, key=mentioned.get)

    if "advance" in text and len(by_position) == 1:
        return fixture, by_position[0], SettlementKind.ADVANCE_BINARY
    if "draw" in text:
        return fixture, DRAW, SettlementKind.REGULATION_3WAY
    if "beats" in text or "regulation" in text:
        return fixture, by_position[0], SettlementKind.REGULATION_3WAY
    return None


class ForecastExFeed:
    """Polls FORECASTX quotes through IB Gateway. get_quotes() mirrors
    KalshiFeed's interface so the scan loop can merge venues."""

    def __init__(self, fixtures: dict[tuple[str, str], date],
                 host: str = "127.0.0.1", port: int = 4001, client_id: int = 7):
        try:
            from ib_async import IB
        except ImportError as e:
            raise SystemExit("pip install ib_async to use --forecastex") from e
        self.fixtures = fixtures
        self._ib = IB()
        try:
            self._ib.connect(host, port, clientId=client_id, timeout=10)
        except Exception as e:
            raise SystemExit(
                f"cannot reach IB Gateway at {host}:{port} — start Gateway/TWS,"
                f" enable API access (Configure > Settings > API), and retry"
                f" ({e})") from e
        self._contracts = self._discover()

    def _discover(self) -> list[tuple[object, Fixture, str, SettlementKind]]:
        from ib_async import Contract
        matched, unmatched = [], 0
        for sym in self._ib.reqMatchingSymbols("World Cup"):
            c = sym.contract
            if c.exchange != "FORECASTX" and "FORECASTX" not in (
                    getattr(sym, "derivativeSecTypes", None) or []):
                continue
            for det in self._ib.reqContractDetails(
                    Contract(secType="OPT", exchange="FORECASTX",
                             symbol=c.symbol, currency="USD")):
                desc = det.longName or det.contract.description or ""
                hit = match_wc_contract(desc, self.fixtures)
                if hit:
                    matched.append((det.contract, *hit))
                else:
                    unmatched += 1
        print(f"forecastex: matched {len(matched)} WC contracts"
              f" ({unmatched} others ignored)")
        return matched

    def get_quotes(self) -> list[Quote]:
        if not self._contracts:
            return []
        tickers = self._ib.reqTickers(*(c for c, *_ in self._contracts))
        now = time.time()
        quotes = []
        for (contract, fixture, outcome, kind), t in zip(self._contracts, tickers):
            bid = round(t.bid * 100) if t.bid and t.bid > 0 else None
            ask = round(t.ask * 100) if t.ask and t.ask > 0 else None
            quotes.append(Quote(
                venue="forecastex", market_id=f"fx:{contract.conId}",
                fixture=fixture, outcome=outcome, kind=kind,
                yes_bid=bid, yes_ask=ask, ts=now,
                yes_bid_qty=t.bidSize or None, yes_ask_qty=t.askSize or None,
            ))
        return quotes
