"""End-to-end (intra-book path): scan a CSV with a planted 3-way lock AND a
planted structural lock -> both booked -> settle -> report shows locked P&L.
Scan now defaults to inter-book only, so this exercises --include-intra-book."""

import json
import pathlib
import subprocess
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_scan_settle_report_with_planted_locks(tmp_path):
    # Fixture 1 (USA/FRA): 3-way complete-set lock, asks 38+25+30=93.
    # Fixture 2 (BRA/ARG): structural lock, ADVANCE BRA ask 38 + GAME BRA NO
    # (100-44=56) = 94; only the GAME BRA leg is quoted so no 3-way lock fires.
    kalshi_csv = tmp_path / "kalshi.csv"
    kalshi_csv.write_text(
        "date,team_a,team_b,outcome,kind,yes_bid,yes_ask\n"
        "2026-07-09,USA,FRA,USA,3way,36,38\n"
        "2026-07-09,USA,FRA,DRAW,3way,23,25\n"
        "2026-07-09,USA,FRA,FRA,3way,28,30\n"
        "2026-07-10,BRA,ARG,BRA,advance,36,38\n"
        "2026-07-10,BRA,ARG,BRA,3way,44,46\n"
    )
    db = tmp_path / "paper.db"
    run = lambda *args: subprocess.run(
        [sys.executable, "-m", "arb", *args, "--db", str(db)],
        capture_output=True, text=True, cwd=REPO_ROOT,
    )

    scan = run("scan", "--once", "--include-intra-book", "--kalshi-csv", str(kalshi_csv))
    assert scan.returncode == 0, scan.stderr
    assert "arb_long" in scan.stdout
    assert "arb_structural" in scan.stdout

    # Fixture 1: FRA won in regulation. Fixture 2: BRA advanced via pens (draw).
    s1 = run("settle", "2026-07-09", "USA", "FRA", "--regulation", "FRA")
    assert s1.returncode == 0, s1.stderr
    s2 = run("settle", "2026-07-10", "BRA", "ARG", "--advancer", "BRA", "--regulation", "DRAW")
    assert s2.returncode == 0, s2.stderr

    report = run("report", "--json")
    assert report.returncode == 0, report.stderr
    rep = json.loads(report.stdout)
    assert rep["settled_trades"] >= 2
    assert rep["total_pnl_cents"] > 0
    assert rep["opportunities_by_kind"].get("arb_structural", 0) >= 1
