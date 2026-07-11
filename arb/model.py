"""Normalized market types shared by feeds, detector, and paper ledger.

Prices are integer cents on the YES side (1-99); contracts settle at 100 or 0.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum


class SettlementKind(Enum):
    # Match-result market: Team A / Draw / Team B, settles on the score after
    # regulation (Kalshi KXWCGAME and equivalents). Draws exist in knockouts.
    REGULATION_3WAY = "3way"
    # "To advance" market: binary, settles on actual progression incl. extra
    # time and penalties (Kalshi KXWCADVANCE and equivalents).
    ADVANCE_BINARY = "advance"


DRAW = "DRAW"


@dataclass(frozen=True)
class Fixture:
    match_date: date
    team_a: str  # 3-letter code, e.g. "USA"
    team_b: str

    def key(self) -> str:
        return f"{self.match_date.isoformat()}|{'-'.join(sorted((self.team_a, self.team_b)))}"

    def teams(self) -> tuple[str, str]:
        return (self.team_a, self.team_b)

    def expected_outcomes(self, kind: SettlementKind) -> frozenset[str]:
        outcomes = {self.team_a, self.team_b}
        if kind is SettlementKind.REGULATION_3WAY:
            outcomes.add(DRAW)
        return frozenset(outcomes)


@dataclass(frozen=True)
class Quote:
    venue: str
    market_id: str
    fixture: Fixture
    outcome: str  # team code, or DRAW for the tie leg of a 3-way
    kind: SettlementKind
    yes_bid: int | None  # cents; None when the side is empty/unknown
    yes_ask: int | None
    ts: float
    # Contracts available at the best level; None when the feed has no depth
    # (CSV/REST top-of-book). yes_ask_qty is the size of the best NO bid that
    # implies the ask.
    yes_bid_qty: float | None = None
    yes_ask_qty: float | None = None

    @property
    def mid(self) -> float | None:
        if self.yes_bid is None or self.yes_ask is None:
            return None
        return (self.yes_bid + self.yes_ask) / 2


@dataclass(frozen=True)
class Leg:
    venue: str
    market_id: str
    outcome: str
    side: str  # "buy_yes" | "buy_no"
    price_cents: int  # per contract, before slippage
    fee_cents_per_contract: int
    # SettlementKind.value for THIS leg — structural locks span two kinds
    # (an advance leg + a regulation-time leg on the same fixture), so
    # settlement resolves per leg, not per trade.
    kind: str = ""
    # "maker_rest" on the leg of a maker_near_lock that rests inside the
    # spread (fee $0, fill not guaranteed); "" for plain taker legs.
    role: str = ""


@dataclass(frozen=True)
class Opportunity:
    kind: str  # "arb_long" | "arb_short" | "discrepancy"
    fixture: Fixture
    settlement: SettlementKind
    legs: tuple[Leg, ...]
    edge_cents: int  # per contract, net of fees (discrepancy: mid gap, gross)
    fees_cents: int  # per contract, total across legs
    ts: float
    # Contracts executable at the quoted best levels (min across legs);
    # None when any leg's feed carries no depth.
    max_size: int | None = None

    def dedupe_key(self) -> str:
        legs = ",".join(f"{l.venue}:{l.outcome}:{l.side}" for l in sorted(
            self.legs, key=lambda l: (l.venue, l.outcome)))
        return f"{self.kind}|{self.fixture.key()}|{self.settlement.value}|{legs}"
