"""
data/valuation.py
─────────────────
Daily PE / PB / Dividend-Yield history for the NSE broad-market indices,
fetched ONLINE and stored as incremental CSVs in data/live/valuation/.

Sources (in order)
  1. niftyindices.com  BackPage/getpepbHistoricaldataDBtoString
       → full daily history, requested in 350-day chunks (backfill + gap fill).
  2. archives.nseindia.com  ind_close_all_DDMMYYYY.csv
       → ONE file per trading day that carries P/E, P/B and Div-Yield for
         ALL indices, so it is the cheapest way to top-up the latest days.

History start: 2000-01-01. If an index began after that, whatever the
source returns (from the index's own start) is used.

Public API
  update_all(full=False)      fetch/top-up every index, returns status dict
  load_valuation(key)         DataFrame[pe, pb, dy] indexed by date (from cache)
  compute_quintiles(series)   -> list of 5 dicts (lo, hi, count)
  current_quintile(series)    -> (q_number, percentile_rank)
"""
from __future__ import annotations

import io
import json
import logging
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

ROOT    = Path(__file__).resolve().parent.parent
VAL_DIR = ROOT / "data" / "live" / "valuation"
SEED_DIR = ROOT / "data" / "seed" / "valuation"
VAL_DIR.mkdir(parents=True, exist_ok=True)

HISTORY_START = date(2000, 1, 1)

# key → (display name, niftyindices.com name, NSE archive "Index Name")
INDICES: dict[str, dict] = {
    "nifty50":     {"label": "Nifty 50",         "ni": "NIFTY 50",           "arch": "Nifty 50"},
    "niftynext50": {"label": "Nifty Next 50",    "ni": "NIFTY NEXT 50",      "arch": "Nifty Next 50"},
    "midcap150":   {"label": "Nifty Midcap 150", "ni": "NIFTY MIDCAP 150",   "arch": "Nifty Midcap 150"},
    "smallcap250": {"label": "Nifty Smallcap 250", "ni": "NIFTY SMLCAP 250", "arch": "Nifty Smallcap 250"},
    "microcap250": {"label": "Nifty Microcap 250", "ni": "NIFTY MICROCAP250", "arch": "Nifty Microcap 250"},
    "nifty500":    {"label": "Nifty 500",        "ni": "NIFTY 500",          "arch": "Nifty 500"},
}

# Colours match the Google-Sheet screenshot (Q1 cheapest → Q5 dearest)
# Fixed, high-contrast colours used for every index (cool → hot).
QUINTILE_COLORS = ["#62D6E3", "#9DAA98", "#F0DE68", "#E99E3D", "#D86247"]
QUINTILE_LABELS = ["Q1 (least expensive)", "Q2", "Q3", "Q4", "Q5 (most expensive)"]

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


# ══════════════════════════════════════════════════════════════════════════════
# Storage
# ══════════════════════════════════════════════════════════════════════════════

def _csv_path(key: str) -> Path:
    return VAL_DIR / f"{key}.csv"


def load_valuation(key: str) -> pd.DataFrame:
    """Cached daily history → DataFrame(index=date, cols=pe,pb,dy). Empty if none."""
    p = _csv_path(key)
    seed_path = SEED_DIR / f"{key}.csv"
    if not p.exists() and not seed_path.exists():
        return pd.DataFrame(columns=["pe", "pb", "dy"], dtype=float)
    frames = []
    for source in (seed_path, p):
        if source.exists():
            part = pd.read_csv(source, parse_dates=["date"]).set_index("date").sort_index()
            frames.append(part)
    df = pd.concat(frames).sort_index()
    df = df[~df.index.duplicated(keep="last")]
    return df[df.index >= pd.Timestamp(HISTORY_START)]


def _save(key: str, df: pd.DataFrame) -> None:
    df = df.sort_index()
    df = df[~df.index.duplicated(keep="last")]
    df.index.name = "date"
    df.round(4).to_csv(_csv_path(key))


def _merge(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    if old.empty:
        return new
    if new.empty:
        return old
    # fresh values win; keep older columns where fresh is NaN
    return new.combine_first(old)


# ══════════════════════════════════════════════════════════════════════════════
# HTTP helpers (plain requests, curl_cffi as fallback)
# ══════════════════════════════════════════════════════════════════════════════

def _http(method: str, url: str, *, headers=None, json_body=None,
          timeout: int = 25, retries: int = 3):
    import requests
    hdrs = {"User-Agent": _UA, "Accept": "*/*"}
    if headers:
        hdrs.update(headers)
    last = None
    for attempt in range(retries):
        try:
            r = requests.request(method, url, headers=hdrs, json=json_body, timeout=timeout)
            if r.status_code == 200:
                return r
            last = f"HTTP {r.status_code}"
        except Exception as exc:                       # noqa: BLE001
            last = str(exc)
        # curl_cffi (Chrome TLS fingerprint) gets past some WAF blocks
        try:
            from curl_cffi import requests as cfr      # type: ignore
            r = cfr.request(method, url, headers=hdrs, json=json_body,
                            impersonate="chrome", timeout=timeout)
            if r.status_code == 200:
                return r
            last = f"HTTP {r.status_code}"
        except Exception as exc:                       # noqa: BLE001
            last = str(exc)
        time.sleep(1.5 * (attempt + 1))
    log.debug("GET/POST %s failed: %s", url, last)
    return None


# ══════════════════════════════════════════════════════════════════════════════
# Source 1 — niftyindices.com historical PE/PB/DY
# ══════════════════════════════════════════════════════════════════════════════

_NI_URL = "https://www.niftyindices.com/BackPage/getpepbHistoricaldataDBtoString"
_NI_HDR = {
    "Content-Type": "application/json; charset=UTF-8",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Referer": "https://www.niftyindices.com/reports/historical-data",
    "Origin": "https://www.niftyindices.com",
    "X-Requested-With": "XMLHttpRequest",
}


def _num(v) -> float:
    try:
        return float(str(v).replace(",", "").strip())
    except Exception:                                   # noqa: BLE001
        return float("nan")


def _ni_chunk(ni_name: str, d0: date, d1: date,
              index_name: str | None = None) -> list[dict]:
    # This is the same request used by the current NSE Indices history page.
    # The current endpoint accepts at most one year per request and parses the
    # dates as MM/DD/YYYY (despite the page UI formatting them locale-wise).
    cinfo = (f"{{'name':'{ni_name}','startDate':'{d0.strftime('%m/%d/%Y')}',"
             f"'endDate':'{d1.strftime('%m/%d/%Y')}','indexName':'{index_name or ni_name}'}}")
    r = _http("POST", _NI_URL, headers=_NI_HDR, json_body={"cinfo": cinfo})
    if r is None:
        return []
    try:
        payload = r.json()
        d = payload.get("d", "[]") if isinstance(payload, dict) else payload
        rows = json.loads(d) if isinstance(d, str) else d
        return rows if isinstance(rows, list) else []
    except Exception as exc:                            # noqa: BLE001
        log.debug("niftyindices parse error %s: %s", ni_name, exc)
        return []


def _rows_to_df(rows: list[dict]) -> pd.DataFrame:
    out: dict[pd.Timestamp, tuple[float, float, float]] = {}
    for row in rows:
        low = {str(k).strip().lower(): v for k, v in row.items()}
        dt_raw = low.get("date") or low.get("historicaldate") or low.get("timestamp")
        if not dt_raw:
            continue
        try:
            ts = pd.Timestamp(str(dt_raw).strip()).normalize()
        except Exception:                               # noqa: BLE001
            continue
        pe = _num(low.get("pe") or low.get("p/e"))
        pb = _num(low.get("pb") or low.get("p/b"))
        dy = _num(low.get("divyield") or low.get("div yield") or low.get("dy"))
        # sanity filters (index PE/PB are never <=0 or absurd)
        pe = pe if 3 < pe < 150 else np.nan
        pb = pb if 0.3 < pb < 30 else np.nan
        dy = dy if 0 <= dy < 15 else np.nan
        if np.isnan(pe) and np.isnan(pb):
            continue
        out[ts] = (pe, pb, dy)
    if not out:
        return pd.DataFrame(columns=["pe", "pb", "dy"], dtype=float)
    df = pd.DataFrame.from_dict(out, orient="index", columns=["pe", "pb", "dy"])
    df.index.name = "date"
    return df.sort_index()


def fetch_from_niftyindices(ni_name: str, start: date, end: date | None = None,
                            chunk_days: int = 350,
                            index_name: str | None = None) -> pd.DataFrame:
    end = end or date.today()
    frames, cur, empty_run = [], start, 0
    while cur <= end:
        nxt = min(cur + timedelta(days=chunk_days), end)
        rows = _ni_chunk(ni_name, cur, nxt, index_name=index_name)
        df = _rows_to_df(rows)
        if df.empty:
            empty_run += 1
        else:
            empty_run = 0
            frames.append(df)
        cur = nxt + timedelta(days=1)
        time.sleep(0.4)
    if not frames:
        return pd.DataFrame(columns=["pe", "pb", "dy"], dtype=float)
    return pd.concat(frames).sort_index()


# ══════════════════════════════════════════════════════════════════════════════
# Source 2 — NSE archives: one CSV/day containing every index
# ══════════════════════════════════════════════════════════════════════════════

_ARCH = "https://archives.nseindia.com/content/indices/ind_close_all_{d}.csv"


def fetch_archive_day(d: date) -> dict[str, tuple[float, float, float]]:
    """{archive index name (lower): (pe, pb, dy)} for one trading day."""
    r = _http("GET", _ARCH.format(d=d.strftime("%d%m%Y")),
              headers={"Referer": "https://archives.nseindia.com/"},
              timeout=15, retries=2)
    if r is None or "P/E" not in r.text:
        return {}
    try:
        df = pd.read_csv(io.StringIO(r.text))
        df.columns = [c.strip() for c in df.columns]
        name_col = "Index Name"
        res = {}
        for _, row in df.iterrows():
            res[str(row[name_col]).strip().lower()] = (
                _num(row.get("P/E")), _num(row.get("P/B")), _num(row.get("Div Yield")))
        return res
    except Exception as exc:                            # noqa: BLE001
        log.debug("archive parse %s: %s", d, exc)
        return {}


def topup_from_archives(start: date, end: date | None = None) -> dict[str, pd.DataFrame]:
    """Fetch day files for [start, end]; returns {key: DataFrame}."""
    end = end or date.today()
    acc: dict[str, dict] = {k: {} for k in INDICES}
    d = start
    while d <= end:
        if d.weekday() < 5:
            day = fetch_archive_day(d)
            for key, meta in INDICES.items():
                v = day.get(meta["arch"].lower())
                if v and not (np.isnan(v[0]) and np.isnan(v[1])):
                    acc[key][pd.Timestamp(d)] = v
            time.sleep(0.25)
        d += timedelta(days=1)
    out = {}
    for key, rows in acc.items():
        if rows:
            df = pd.DataFrame.from_dict(rows, orient="index", columns=["pe", "pb", "dy"])
            df.index.name = "date"
            out[key] = df.sort_index()
    return out


# ══════════════════════════════════════════════════════════════════════════════
# Orchestration
# ══════════════════════════════════════════════════════════════════════════════

def update_index(key: str, full: bool = False) -> dict:
    meta = INDICES[key]
    old = load_valuation(key)
    status = {"key": key, "label": meta["label"], "ok": False, "added": 0,
              "source": "", "message": ""}

    # A short recent cache is not a usable valuation history (not enough data
    # for quintiles). Backfill it once even when incremental mode is requested.
    if full or old.empty or len(old) < 50:
        start = HISTORY_START
    else:
        start = (old.index.max() - pd.Timedelta(days=7)).date()

    fresh = fetch_from_niftyindices(meta["ni"], start, index_name=meta["label"])
    status["source"] = "niftyindices.com"

    # Fallback / top-up: NSE archives for the last few days
    if fresh.empty or fresh.index.max() < pd.Timestamp(date.today() - timedelta(days=4)):
        tail_from = (fresh.index.max().date() + timedelta(days=1)) if not fresh.empty \
            else (old.index.max().date() + timedelta(days=1) if not old.empty
                  else date.today() - timedelta(days=30))
        # cap archive walk to 45 days; larger gaps are niftyindices' job
        tail_from = max(tail_from, date.today() - timedelta(days=45))
        arch = topup_from_archives(tail_from).get(key, pd.DataFrame())
        if not arch.empty:
            fresh = _merge(fresh, arch) if not fresh.empty else arch
            status["source"] += " + NSE archives"

    if fresh.empty:
        status["message"] = "no data returned by any source" + (
            " (kept existing cache)" if not old.empty else "")
        status["ok"] = not old.empty
        return status

    before = len(old)
    merged = _merge(old, fresh)
    _save(key, merged)
    status.update(ok=True, added=len(merged) - before,
                  message=f"{len(merged)} rows  {merged.index.min().date()} → {merged.index.max().date()}")
    return status


def update_all(full: bool = False, keys: list[str] | None = None) -> list[dict]:
    """Fetch/top-up every index. Never raises; returns per-index status."""
    results = []
    for key in (keys or INDICES):
        try:
            results.append(update_index(key, full=full))
        except Exception as exc:                         # noqa: BLE001
            results.append({"key": key, "label": INDICES[key]["label"],
                            "ok": False, "added": 0, "source": "", "message": f"error: {exc}"})
    return results


def update_latest_only() -> list[dict]:
    """Cheap daily refresh: only the NSE archive files since the last cached day."""
    results = []
    frames = {}
    # find oldest "last date" among indices to know how far back to walk
    lasts = []
    for k in INDICES:
        df = load_valuation(k)
        lasts.append(df.index.max().date() if not df.empty else None)
    if any(l is None for l in lasts):
        return update_all(full=False)           # nothing cached yet → full backfill
    start = max(min(lasts) + timedelta(days=1), date.today() - timedelta(days=45))
    frames = topup_from_archives(start)
    for key in INDICES:
        new = frames.get(key, pd.DataFrame())
        if new.empty:
            results.append({"key": key, "label": INDICES[key]["label"], "ok": True,
                            "added": 0, "source": "NSE archives", "message": "already up to date"})
            continue
        old = load_valuation(key)
        merged = _merge(old, new)
        _save(key, merged)
        results.append({"key": key, "label": INDICES[key]["label"], "ok": True,
                        "added": len(merged) - len(old), "source": "NSE archives",
                        "message": f"{len(merged)} rows → {merged.index.max().date()}"})
    return results


# ══════════════════════════════════════════════════════════════════════════════
# Quintile maths
# ══════════════════════════════════════════════════════════════════════════════

def compute_quintiles(s: pd.Series) -> list[dict]:
    """
    Split the full history into 5 equal-count buckets (20/40/60/80th percentiles).
    Q1 = lowest 20% of readings (least expensive) … Q5 = highest 20% (most expensive).
    Q1.lo = historical min, Q5.hi = historical max (same as the Google Sheet).
    """
    s = s.dropna()
    if len(s) < 50:
        return []
    edges = np.concatenate([[s.min()], s.quantile([.2, .4, .6, .8]).values, [s.max()]])
    out = []
    for i in range(5):
        lo, hi = float(edges[i]), float(edges[i + 1])
        mask = (s >= lo) & (s <= hi) if i == 4 else (s >= lo) & (s < hi)
        out.append({"q": i + 1, "lo": lo, "hi": hi, "count": int(mask.sum())})
    return out


def current_quintile(s: pd.Series) -> tuple[int | None, float | None]:
    s = s.dropna()
    if s.empty or len(s) < 50:
        return None, None
    cur = float(s.iloc[-1])
    pct = float((s <= cur).mean() * 100)
    q = min(5, int(np.ceil(pct / 20.0))) if pct > 0 else 1
    return max(q, 1), pct
