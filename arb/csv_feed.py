"""Manual-entry CSV feed — the always-works fallback for venues without a
programmatic path (Robinhood app prices, hand-copied).

CSV header: date,team_a,team_b,outcome,kind,yes_bid,yes_ask
  kind: "advance" (binary, incl. ET/pens) or "3way" (regulation time)
  outcome: team code or DRAW; blank bid/ask -> None (side unknown).
"""

from __future__ import annotations

import csv
import time
from datetime import date
from pathlib import Path

from arb.model import Fixture, Quote, SettlementKind

_KINDS = {
    "advance": SettlementKind.ADVANCE_BINARY,
    "3way": SettlementKind.REGULATION_3WAY,
}


def read_quotes(path: Path | str, venue: str) -> list[Quote]:
    quotes: list[Quote] = []
    now = time.time()
    with open(path, newline="") as f:
        for i, row in enumerate(csv.DictReader(f)):
            fixture = Fixture(
                match_date=date.fromisoformat(row["date"].strip()),
                team_a=row["team_a"].strip().upper(),
                team_b=row["team_b"].strip().upper(),
            )
            quotes.append(
                Quote(
                    venue=venue,
                    market_id=f"{venue}-csv:{fixture.key()}:{row['outcome'].strip().upper()}:{i}",
                    fixture=fixture,
                    outcome=row["outcome"].strip().upper(),
                    kind=_KINDS[row["kind"].strip().lower()],
                    yes_bid=int(row["yes_bid"]) if row["yes_bid"].strip() else None,
                    yes_ask=int(row["yes_ask"]) if row["yes_ask"].strip() else None,
                    ts=now,
                )
            )
    return quotes
