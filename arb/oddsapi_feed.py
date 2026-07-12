"""The Odds API feed: World Cup match odds from many sportsbooks.

The Odds API (the-odds-api.com) is a read-only *aggregator*, not a venue:
it returns fixed-odds bookmaker prices (DraftKings, FanDuel, BetMGM, ...) that
you cannot trade against programmatically. So every quote it produces is a
SIGNAL only — the detector may surface cross-venue *discrepancies* against an
executable venue (Kalshi), but an `odds:*` quote is never a bookable leg.

Normalization ("probability -> comparable"):
  1. Bookmaker decimal odds `d` on an outcome imply probability `1/d`.
  2. A book's three-way h2h (Team A / Draw / Team B) sums to > 1 by the
     overround (the vig). We DE-VIG — divide each implied probability by the
     overround — so the three fair probabilities sum to ~1, directly
     comparable to Kalshi's YES-cent contracts (which also sum to ~100 fair).
  3. Fair probability -> integer YES-cents (round, clamp 1-99), exactly the
     unit every other feed emits. A book has no bid/ask, so we emit a
     zero-width point quote (yes_bid == yes_ask == fair cents).

Only h2h (REGULATION_3WAY) is mapped — sportsbooks don't list Kalshi's
"to advance" market. Events are paired to fixtures Kalshi already tracks
(same team pair); unmatched events are counted, never guessed.
"""

from __future__ import annotations

import time
from datetime import date

from arb.forecastex_feed import TEAM_CODES
from arb.model import DRAW, Fixture, Quote, SettlementKind

ODDS_API_BASE = "https://api.the-odds-api.com/v4"
WORLD_CUP_SPORT = "soccer_fifa_world_cup"


def load_odds_api_key(dotenv_path: str = ".env") -> str:
    """ODDS_API_KEY from the environment or the local .env (same file as the
    Kalshi credentials)."""
    import os

    from arb.kalshi_auth import _load_dotenv

    _load_dotenv(dotenv_path)
    key = os.environ.get("ODDS_API_KEY")
    if not key:
        raise SystemExit(
            "missing ODDS_API_KEY: set it in the environment or a .env file "
            "(get a free key at https://the-odds-api.com — see arb/README.md)"
        )
    return key


def _team_code(name: str) -> str | None:
    return TEAM_CODES.get(name.strip().lower())


def _implied(decimal_odds: float) -> float:
    """Decimal odds -> raw implied probability (includes the book's margin)."""
    return 1.0 / decimal_odds if decimal_odds and decimal_odds > 1.0 else 0.0


def devig_to_cents(raw: dict[str, float]) -> dict[str, int]:
    """Raw implied probabilities per outcome -> de-vigged integer YES-cents.

    Divides out the overround so the outcomes sum to ~100, then rounds and
    clamps to the tradeable 1-99 band. Returns {} if the book's probabilities
    are unusable (any missing/zero, overround not > 0)."""
    if not raw or any(p <= 0.0 for p in raw.values()):
        return {}
    overround = sum(raw.values())
    if overround <= 0.0:
        return {}
    out: dict[str, int] = {}
    for outcome, p in raw.items():
        cents = round(100 * p / overround)
        out[outcome] = min(99, max(1, cents))
    return out


def _fixture_by_pair(fixtures: dict[tuple[str, str], date]) -> dict[frozenset, Fixture]:
    """Index tracked fixtures by their unordered team pair, keeping Kalshi's
    canonical (date, team_a, team_b) so emitted quotes group with Kalshi's."""
    return {frozenset((a, b)): Fixture(d, a, b) for (a, b), d in fixtures.items()}


def parse_odds(
    payload: list,
    fixtures: dict[tuple[str, str], date],
    now: float | None = None,
) -> list[Quote]:
    """Map an Odds API /odds response (h2h, decimal) to signal-only Quotes.

    `payload` is the decoded JSON list of events. Each event carries
    home_team/away_team and a list of bookmakers, each with an h2h market
    whose outcomes give decimal `price`s. One de-vigged 3-way per bookmaker
    becomes three point-quotes on venue `odds:<bookmaker>`."""
    by_pair = _fixture_by_pair(fixtures)
    ts = time.time() if now is None else now
    quotes: list[Quote] = []
    for event in payload:
        home = _team_code(event.get("home_team", ""))
        away = _team_code(event.get("away_team", ""))
        if not home or not away:
            continue
        fixture = by_pair.get(frozenset((home, away)))
        if fixture is None:
            continue
        for book in event.get("bookmakers", []):
            book_key = book.get("key")
            h2h = next((m for m in book.get("markets", [])
                        if m.get("key") == "h2h"), None)
            if not book_key or h2h is None:
                continue
            raw: dict[str, float] = {}
            for oc in h2h.get("outcomes", []):
                name = oc.get("name", "")
                outcome = DRAW if name.strip().lower() == "draw" else _team_code(name)
                price = oc.get("price")
                if outcome and price:
                    raw[outcome] = _implied(float(price))
            # Only book a de-vig when the full 3-way is present.
            if set(raw) != {fixture.team_a, fixture.team_b, DRAW}:
                continue
            cents = devig_to_cents(raw)
            venue = f"odds:{book_key}"
            for outcome, c in cents.items():
                quotes.append(Quote(
                    venue=venue,
                    market_id=f"{venue}:{fixture.key()}:{outcome}",
                    fixture=fixture,
                    outcome=outcome,
                    kind=SettlementKind.REGULATION_3WAY,
                    yes_bid=c,   # point quote at the de-vigged fair probability;
                    yes_ask=c,   # a book has no book — signal only, never booked.
                    ts=ts,
                ))
    return quotes


class OddsApiFeed:
    """Polls The Odds API for World Cup h2h prices. get_quotes() mirrors
    KalshiFeed's interface so the scan loop can merge venues. Read-only."""

    def __init__(self, fixtures: dict[tuple[str, str], date], api_key: str,
                 sport: str = WORLD_CUP_SPORT, regions: str = "us"):
        try:
            import httpx  # noqa: F401
        except ImportError as e:
            raise SystemExit("pip install httpx to use --oddsapi") from e
        self.fixtures = fixtures
        self.api_key = api_key
        self.sport = sport
        self.regions = regions

    def get_quotes(self) -> list[Quote]:
        if not self.fixtures:
            return []
        import httpx

        url = f"{ODDS_API_BASE}/sports/{self.sport}/odds"
        params = {
            "apiKey": self.api_key,
            "regions": self.regions,
            "markets": "h2h",
            "oddsFormat": "decimal",
        }
        try:
            resp = httpx.get(url, params=params, timeout=10.0)
            resp.raise_for_status()
        except httpx.HTTPError as e:
            print(f"oddsapi: request failed ({e})")
            return []
        remaining = resp.headers.get("x-requests-remaining")
        quotes = parse_odds(resp.json(), self.fixtures)
        books = len({q.venue for q in quotes})
        print(f"oddsapi: {len(quotes)} quotes from {books} book(s)"
              + (f", {remaining} credits left" if remaining else ""))
        return quotes
