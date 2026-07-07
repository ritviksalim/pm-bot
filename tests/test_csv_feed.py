"""CSV feed: the manual-entry fallback for Robinhood app prices."""

from datetime import date

from arb.csv_feed import read_quotes
from arb.model import SettlementKind


def test_read_quotes_from_manual_csv(tmp_path):
    p = tmp_path / "rh.csv"
    p.write_text(
        "date,team_a,team_b,outcome,kind,yes_bid,yes_ask\n"
        "2026-07-06,USA,BEL,USA,advance,60,62\n"
        "2026-07-06,USA,BEL,DRAW,3way,25,27\n"
    )
    quotes = read_quotes(p, venue="robinhood")
    assert len(quotes) == 2
    q0 = quotes[0]
    assert q0.venue == "robinhood"
    assert q0.fixture.match_date == date(2026, 7, 6)
    assert q0.kind == SettlementKind.ADVANCE_BINARY
    assert (q0.yes_bid, q0.yes_ask) == (60, 62)
    assert quotes[1].kind == SettlementKind.REGULATION_3WAY


def test_blank_prices_become_none(tmp_path):
    p = tmp_path / "rh.csv"
    p.write_text(
        "date,team_a,team_b,outcome,kind,yes_bid,yes_ask\n"
        "2026-07-06,USA,BEL,USA,advance,,\n"
    )
    (q,) = read_quotes(p, venue="robinhood")
    assert q.yes_bid is None and q.yes_ask is None
