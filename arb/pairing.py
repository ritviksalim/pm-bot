"""Cross-venue fixture pairing.

The one hard rule: quotes only ever group within the same SettlementKind.
A regulation-time leg (draw possible) and an advance leg (no draw) are
different underlyings; mixing them manufactures false arbitrage.
"""

from __future__ import annotations

import re
from datetime import date

from arb.model import DRAW, Fixture, Quote, SettlementKind

# KXWCADVANCE-26JUL06USABEL-USA -> event part "26JUL06USABEL", leg "USA".
# Leg format observed on kalshi.com URLs; re-verify against live API responses
# (see research/phase2/comparison-matrix.md §9).
_EVENT_RE = re.compile(r"^(\d{2})([A-Z]{3})(\d{2})([A-Z]{3})([A-Z]{3})$")
_MONTHS = {m: i + 1 for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}

KALSHI_SERIES_KIND = {
    "KXWCGAME": SettlementKind.REGULATION_3WAY,
    "KXWCADVANCE": SettlementKind.ADVANCE_BINARY,
}


def parse_kalshi_ticker(ticker: str) -> tuple[Fixture, str] | None:
    """Parse a WC market ticker into (fixture, outcome); None if not a WC
    match-market ticker we understand."""
    parts = ticker.split("-")
    if len(parts) != 3 or parts[0] not in KALSHI_SERIES_KIND:
        return None
    m = _EVENT_RE.match(parts[1])
    if not m:
        return None
    yy, mon, dd, team_a, team_b = m.groups()
    if mon not in _MONTHS:
        return None
    fixture = Fixture(
        match_date=date(2000 + int(yy), _MONTHS[mon], int(dd)),
        team_a=team_a,
        team_b=team_b,
    )
    leg = parts[2]
    outcome = DRAW if leg in ("TIE", "DRAW") else leg
    if outcome != DRAW and outcome not in (team_a, team_b):
        return None  # leg doesn't belong to this fixture; format drifted
    return fixture, outcome


def kind_for_kalshi_ticker(ticker: str) -> SettlementKind | None:
    return KALSHI_SERIES_KIND.get(ticker.split("-")[0])


def group_quotes(quotes: list[Quote]) -> dict[tuple[str, SettlementKind], list[Quote]]:
    """Group by (fixture key, settlement kind) — never across kinds."""
    groups: dict[tuple[str, SettlementKind], list[Quote]] = {}
    for q in quotes:
        groups.setdefault((q.fixture.key(), q.kind), []).append(q)
    return groups
