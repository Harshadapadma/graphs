"""Normalize the supplied yearly niftyindices CSV files into bundled seed files.

Usage:
    python scripts/import_valuation_history.py /path/to/history-folders

The source root should contain folders named for the index (for example
"Nifty 50" and "Nifty Next 50"). The normalized files are committed under
data/seed/valuation and merged with later online updates at runtime.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from data.valuation import INDICES, SEED_DIR  # noqa: E402

FOLDERS = {
    "nifty50": "Nifty 50",
    "niftynext50": "Nifty Next 50",
    "midcap150": "Nifty Midcap 150",
    "smallcap250": "Nifty Smallcap 250",
    "microcap250": "Nifty Microcap 250",
}


def normalize_file(path: Path) -> pd.DataFrame:
    raw = pd.read_csv(path)
    raw.columns = [str(c).strip().lower() for c in raw.columns]
    aliases = {"date": "date", "p/e": "pe", "p/b": "pb",
               "div yield %": "dy", "div yield": "dy"}
    raw = raw.rename(columns=aliases)
    if not {"date", "pe", "pb"}.issubset(raw.columns):
        return pd.DataFrame(columns=["date", "pe", "pb", "dy"])
    if "dy" not in raw:
        raw["dy"] = float("nan")
    raw["date"] = pd.to_datetime(raw["date"], errors="coerce", dayfirst=True).dt.normalize()
    for col in ("pe", "pb", "dy"):
        raw[col] = pd.to_numeric(raw[col].astype(str).str.replace(",", "", regex=False), errors="coerce")
    # Match the upstream fetcher's guards against corrupt index observations.
    raw.loc[~raw.pe.between(3, 150, inclusive="neither"), "pe"] = float("nan")
    raw.loc[~raw.pb.between(0.3, 30, inclusive="neither"), "pb"] = float("nan")
    raw.loc[~raw.dy.between(0, 15), "dy"] = float("nan")
    raw = raw.dropna(subset=["date"])
    raw = raw[(raw.pe > 0) | (raw.pb > 0)]
    raw["date"] = raw["date"].dt.strftime("%Y-%m-%d")
    return raw[["date", "pe", "pb", "dy"]]


def main(source_root: Path) -> None:
    SEED_DIR.mkdir(parents=True, exist_ok=True)
    for key, folder in FOLDERS.items():
        candidates = list((source_root / folder).glob("*.csv"))
        if not candidates:
            raise SystemExit(f"No CSV history files found in {source_root / folder}")
        combined = pd.concat((normalize_file(p) for p in candidates), ignore_index=True)
        combined = combined.drop_duplicates("date", keep="last").sort_values("date")
        target = SEED_DIR / f"{key}.csv"
        combined.to_csv(target, index=False, float_format="%.4f")
        print(f"{INDICES[key]['label']}: {len(combined):,} rows, "
              f"{combined.date.iloc[0]} to {combined.date.iloc[-1]} -> {target}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Pass the folder containing the five supplied index folders")
    main(Path(sys.argv[1]).expanduser())
