"""
scripts/update_valuation.py
Daily PE / PB / Div-Yield update for Nifty 50, Next 50, Midcap 150,
Smallcap 250, Microcap 250 and Nifty 500  →  data/live/valuation/*.csv

Usage:
    python scripts/update_valuation.py          # incremental (first run = full backfill)
    python scripts/update_valuation.py --full   # re-download whole history from 2000
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from data.valuation import update_all  # noqa: E402

full = "--full" in sys.argv
print(f"\n=== Valuation update ({'FULL' if full else 'incremental'}) ===\n")
res = update_all(full=full)
for r in res:
    flag = "OK " if r["ok"] else "FAIL"
    print(f"[{flag}] {r['label']:<20} +{r['added']:<5} {r['source']:<28} {r['message']}")
sys.exit(0 if any(r["ok"] for r in res) else 1)
