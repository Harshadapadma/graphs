"""
scripts/update_live_data.py
Run by GitHub Actions daily to refresh bond yield, Nifty PE, and Nifty close.
Writes to:
  data/live/bond_daily_live.csv
  data/live/nifty_pe_history.csv
  cache/nifty_close.csv
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from data.fetcher import fetch_bond_yield, fetch_nifty, fetch_pe_history

print("\n=== Daily Live Data Update ===\n")
failures = []

print("[1/3] Bond yield (India 10Y G-sec)...")
try:
    bond, status = fetch_bond_yield(start_date="2000-01-01")
    msg = status.get("message", str(status)) if isinstance(status, dict) else str(status)
    live_ok = isinstance(status, dict) and status.get("live_ok", False)
    print(f"  {'OK' if live_ok else 'STALE'}  rows={len(bond)}  {msg}")
    if not live_ok:
        failures.append("Bond yield had no successful live source")
except Exception as e:
    print(f"  FAILED: {e}")
    failures.append(f"Bond yield: {e}")

print("[2/3] Nifty 50 close price...")
try:
    nifty, status = fetch_nifty()
    msg = status.get("message", str(status)) if isinstance(status, dict) else str(status)
    live_ok = isinstance(status, dict) and status.get("live_ok", False)
    print(f"  {'OK' if live_ok else 'STALE'}  rows={len(nifty)}  {msg}")
    if not live_ok:
        failures.append("Nifty 50 close had no recent live/archive data")
except Exception as e:
    print(f"  FAILED: {e}")
    failures.append(f"Nifty 50 close: {e}")

print("[3/3] Nifty PE history...")
try:
    pe, status = fetch_pe_history(start_date="2000-01-01")
    msg = status.get("message", str(status)) if isinstance(status, dict) else str(status)
    print(f"  OK  rows={len(pe)}  {msg}")
    if isinstance(status, dict) and not status.get("success", True):
        failures.append("Nifty PE history fetch fell back to synthetic values")
except Exception as e:
    print(f"  FAILED: {e}")
    failures.append(f"Nifty PE history: {e}")

if failures:
    print("\nUpdate incomplete:")
    for failure in failures:
        print(f"  - {failure}")
    sys.exit(1)

print("\nAll Yield Gap source checks passed.")
