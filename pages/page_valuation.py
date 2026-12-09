"""
pages/page_valuation.py
───────────────────────
Valuation Quintiles — PE & PB history (2000 → today, or from index start)
split into 5 equal-count buckets for:
  Nifty 50 · Nifty Next 50 · Nifty Midcap 150 ·
  Nifty Smallcap 250 · Nifty Microcap 250 · Nifty 500

Layout mirrors the Google-Sheet screenshot: a header (Current PE / Current PB)
and a Q1…Q5 table (PE range, PB range) per index, with the quintile the index
is in right now highlighted.
"""
from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from data.valuation import (
    INDICES, QUINTILE_COLORS, QUINTILE_LABELS,
    compute_quintiles, load_valuation, update_all, update_latest_only,
)

_CSS = """
<style>
.vq-card{background:#0D1117;border:1px solid #21262D;border-radius:6px;padding:10px;margin-bottom:14px}
.vq-head{display:flex;gap:6px;align-items:stretch;margin-bottom:8px}
.vq-name{flex:1;background:#161B22;border:1px solid #30363D;border-radius:3px;
         display:flex;align-items:center;justify-content:center;font-weight:600;
         font-size:14px;color:#E6EDF3;padding:6px}
.vq-cur{width:92px;text-align:center;border:1px solid #30363D;border-radius:3px;overflow:hidden}
.vq-cur .t{background:#000;color:#fff;font-size:11px;font-weight:600;padding:3px 0}
.vq-cur .v{background:#161B22;color:#E6EDF3;font-family:'IBM Plex Mono',monospace;
           font-size:14px;padding:4px 0}
.vq-tbl{width:100%;border-collapse:collapse;font-size:12.5px}
.vq-tbl th{background:#000;color:#fff;padding:4px 6px;text-align:center;font-weight:600;border:1px solid #30363D}
.vq-tbl td{padding:5px 6px;text-align:center;color:#111;border:1px solid #30363D;
           font-family:'IBM Plex Mono',monospace}
.vq-tbl td.ql{text-align:left;font-family:Inter,sans-serif;font-weight:500}
.vq-tbl tr.current td{box-shadow:inset 0 0 0 3px #fff;font-weight:700}
.vq-tbl .today{display:inline-block;margin-left:5px;padding:1px 4px;border-radius:3px;
               background:#111;color:#fff;font:700 9px Inter,sans-serif;letter-spacing:.3px}
.vq-tbl .today-value{font-size:9px;font-weight:700;color:#111}
.vq-foot{font-size:10.5px;color:#6E7681;margin-top:6px}
.vq-na{color:#8B949E;font-size:12px;padding:14px;text-align:center}
</style>
"""


def _fmt(lo: float, hi: float) -> str:
    return f"{lo:.2f} – {hi:.2f}"


def _bucket(value: float, qs: list[dict]) -> int | None:
    if not qs or pd.isna(value):
        return None
    for q in qs:
        if value < q["hi"] or q["q"] == 5:
            return q["q"]
    return 5


def _card_html(key: str, df: pd.DataFrame) -> str:
    label = INDICES[key]["label"]
    if df.empty:
        return (f"<div class='vq-card'><div class='vq-head'><div class='vq-name'>{label}</div></div>"
                f"<div class='vq-na'>No data cached yet — press <b>Download full history</b>.</div></div>")

    pe, pb = df["pe"].dropna(), df["pb"].dropna()
    cur_pe = float(pe.iloc[-1]) if len(pe) else float("nan")
    cur_pb = float(pb.iloc[-1]) if len(pb) else float("nan")
    q_pe, q_pb = compute_quintiles(pe), compute_quintiles(pb)
    now_pe, now_pb = _bucket(cur_pe, q_pe), _bucket(cur_pb, q_pb)

    rows = ""
    for i in range(5):
        pe_txt = _fmt(q_pe[i]["lo"], q_pe[i]["hi"]) if q_pe else "—"
        pb_txt = _fmt(q_pb[i]["lo"], q_pb[i]["hi"]) if q_pb else "—"
        hl_pe = "outline:2px solid #fff;outline-offset:-2px;font-weight:700;" if now_pe == i + 1 else ""
        hl_pb = "outline:2px solid #fff;outline-offset:-2px;font-weight:700;" if now_pb == i + 1 else ""
        c = QUINTILE_COLORS[i]
        pe_now = now_pe == i + 1
        pb_now = now_pb == i + 1
        current = "current" if pe_now or pb_now else ""
        markers = ("<span class='today'>TODAY</span>" if pe_now or pb_now else "")
        pe_marker = " <span class='today-value'>PE TODAY</span>" if pe_now else ""
        pb_marker = " <span class='today-value'>PB TODAY</span>" if pb_now else ""
        rows += (f"<tr class='{current}'><td class='ql' style='background:{c}'>{QUINTILE_LABELS[i]}{markers}</td>"
                 f"<td style='background:{c};{hl_pe}'>{pe_txt}{pe_marker}</td>"
                 f"<td style='background:{c};{hl_pb}'>{pb_txt}{pb_marker}</td></tr>")

    d0, d1 = df.index.min().date(), df.index.max().date()
    return (
        f"<div class='vq-card'>"
        f"<div class='vq-head'><div class='vq-name'>{label}</div>"
        f"<div class='vq-cur'><div class='t'>Current PE</div><div class='v'>{cur_pe:.2f}</div></div>"
        f"<div class='vq-cur'><div class='t'>Current PB</div><div class='v'>{cur_pb:.2f}</div></div></div>"
        f"<table class='vq-tbl'><tr><th>Quintiles</th><th>PE Range</th><th>PB Range</th></tr>{rows}</table>"
        f"<div class='vq-foot'>{len(df):,} daily readings · {d0:%d %b %Y} → {d1:%d %b %Y}</div>"
        f"</div>"
    )


def _chart(key: str, df: pd.DataFrame, metric: str,
           start: date | None = None, end: date | None = None,
           monthly_ticks: bool = False):
    import plotly.graph_objects as go

    history = df[metric].dropna()
    qs = compute_quintiles(history)
    s = history
    if start is not None:
        s = s[s.index >= pd.Timestamp(start)]
    if end is not None:
        s = s[s.index <= pd.Timestamp(end)]
    fig = go.Figure()
    for q in qs:
        fig.add_hrect(y0=q["lo"], y1=q["hi"], fillcolor=QUINTILE_COLORS[q["q"] - 1],
                      opacity=1, line_width=0, layer="below")
        fig.add_annotation(
            x=1.01, xref="paper", y=(q["lo"] + q["hi"]) / 2, yref="y",
            text=f"Q{q['q']}  {q['lo']:.2f}-{q['hi']:.2f}",
            xanchor="left", yanchor="middle", showarrow=False,
            font=dict(color="#C9D1D9", size=11),
        )
    # Keep the plot to the actual daily observations, with no smoothing or
    # resampling. The latest point is highlighted separately below.
    fig.add_trace(go.Scatter(x=s.index, y=s.values, mode="lines", name=metric.upper(),
                             connectgaps=False,
                             line=dict(color="#0D1117", width=1.3, shape="linear"),
                             hovertemplate="%{x|%d %b %Y}<br>%{y:.2f}<extra></extra>"))
    if not s.empty:
        fig.add_trace(go.Scatter(
            x=[s.index[-1]], y=[s.iloc[-1]], mode="markers", name="Latest value",
            marker=dict(size=8, color="#0D1117", line=dict(color="#FFFFFF", width=2)),
            hovertemplate="%{x|%d %b %Y}<br>%{y:.2f}<extra></extra>",
            showlegend=False,
        ))
        fig.add_annotation(
            x=s.index[-1], y=float(s.iloc[-1]), text=f"{float(s.iloc[-1]):.2f}",
            xref="x", yref="y", xshift=-9, yshift=9, xanchor="right",
            showarrow=False, font=dict(color="#0D1117", size=10),
            bgcolor="rgba(255,255,255,0.85)", borderpad=2,
        )
    xaxis = dict(showgrid=False, rangeslider=dict(visible=False))
    if monthly_ticks:
        xaxis.update(dtick="M1", tickformat="%b", ticklabelmode="period")
    fig.update_layout(
        height=430, margin=dict(l=10, r=130, t=30, b=10),
        paper_bgcolor="#0D1117", plot_bgcolor="#0D1117",
        font=dict(color="#C9D1D9", family="Inter"),
        hoverlabel=dict(bgcolor="#0D1117", bordercolor="#C9D1D9",
                        font=dict(color="#FFFFFF")),
        xaxis=xaxis,
        yaxis=dict(gridcolor="rgba(255,255,255,0.08)", title=metric.upper(),
                   range=[qs[0]["lo"], qs[-1]["hi"]] if qs else None),
        showlegend=False, hovermode="x unified",
    )
    return fig


def _show_status(results: list[dict]) -> None:
    ok = [r for r in results if r["ok"]]
    bad = [r for r in results if not r["ok"]]
    if ok:
        st.success("  |  ".join(f"{r['label']}: {r['message']}" for r in ok))
    if bad:
        st.warning("Could not fetch: " + "; ".join(f"{r['label']} ({r['message']})" for r in bad))


@st.cache_data(ttl=300, show_spinner=False)
def _load_all(stamp: float) -> dict[str, pd.DataFrame]:
    return {k: load_valuation(k) for k in INDICES}


def _stamp() -> float:
    from data.valuation import VAL_DIR, SEED_DIR
    files = list(VAL_DIR.glob("*.csv")) + list(SEED_DIR.glob("*.csv"))
    return max((f.stat().st_mtime for f in files), default=0.0)


def render() -> None:
    st.markdown(_CSS, unsafe_allow_html=True)
    st.markdown(
        "<div class='pg-header'><span class='pg-title'>Valuation Quintiles</span>"
        "<span class='pg-sub'>Daily PE &amp; PB · 2000 → today (or index start) · "
        "Q1 = cheapest 20% of days, Q5 = most expensive 20%</span></div>",
        unsafe_allow_html=True,
    )

    # ── Buttons ───────────────────────────────────────────────────────────────
    b1, b2, _ = st.columns([1, 1.3, 4])
    if b1.button("🔄 Refresh latest", use_container_width=True, key="val_refresh",
                 help="Fetch only the days missing since the last update"):
        with st.spinner("Fetching latest PE/PB online…"):
            res = update_latest_only()
        _load_all.clear()
        _show_status(res)
    if b2.button("⬇️ Download full history", use_container_width=True, key="val_full",
                 help="Re-download everything from 2000 for all 6 indices (takes a few minutes)"):
        with st.spinner("Downloading full PE/PB history from niftyindices.com … (a few minutes)"):
            res = update_all(full=True)
        _load_all.clear()
        _show_status(res)

    data = _load_all(_stamp())

    # ── 3 × 2 grid of cards (same arrangement as the sheet) ──────────────────
    order = [["nifty50", "niftynext50", "midcap150"],
             ["smallcap250", "microcap250", "nifty500"]]
    for row in order:
        cols = st.columns(3)
        for col, key in zip(cols, row):
            col.markdown(_card_html(key, data[key]), unsafe_allow_html=True)

    stale = [INDICES[k]["label"] for k, d in data.items()
             if not d.empty and (date.today() - d.index.max().date()).days > 5]
    if stale:
        st.caption("⚠️ Older than 5 days: " + ", ".join(stale) + " — press **Refresh latest**.")

    # ── Drill-down chart ──────────────────────────────────────────────────────
    st.markdown("---")
    c1, c2, c3 = st.columns([2, 1, 2])
    key = c1.selectbox("Index", list(INDICES), format_func=lambda k: INDICES[k]["label"],
                       key="val_idx")
    metric = c2.radio("Metric", ["pe", "pb"], format_func=str.upper, horizontal=True,
                      key="val_metric")
    period = c3.selectbox("Chart period", [
        "MAX", "10 years", "5 years", "3 years", "1 year",
        "6 months", "3 months", "1 month", "Custom",
    ],
                          key="val_period")
    df = data[key]
    if df.empty or df[metric].dropna().empty:
        st.info("No data cached for this index yet.")
        return
    end = df.index.max().date()
    start = None
    if period != "MAX":
        if period == "Custom":
            first = df.index.min().date()
            selected = st.date_input("Custom chart dates", value=(max(first, end - pd.Timedelta(days=365)), end),
                                     min_value=first, max_value=end, key="val_custom_dates")
            if isinstance(selected, (tuple, list)) and len(selected) == 2:
                start, end = selected
            elif isinstance(selected, (tuple, list)) and len(selected) == 1:
                start = selected[0]
        else:
            # Normalize both bounds to Python dates before choosing the later
            # one. Comparing ordinals avoids pandas Timestamp/date coercion.
            first_date = pd.Timestamp(df.index.min()).date()
            offsets = {
                "10 years": pd.DateOffset(years=10),
                "5 years": pd.DateOffset(years=5),
                "3 years": pd.DateOffset(years=3),
                "1 year": pd.DateOffset(years=1),
                "6 months": pd.DateOffset(months=6),
                "3 months": pd.DateOffset(months=3),
                "1 month": pd.DateOffset(months=1),
            }
            period_start = (pd.Timestamp(end) - offsets[period]).date()
            start = (first_date if first_date.toordinal() > period_start.toordinal()
                     else period_start)
    st.caption("The selected period changes the chart view; quintile ranges always use the full available history.")
    st.plotly_chart(
        _chart(key, df, metric, start=start, end=end, monthly_ticks=period == "1 year"),
        use_container_width=True,
    )

    with st.expander("Raw daily data"):
        st.dataframe(df.sort_index(ascending=False).rename(
            columns={"pe": "PE", "pb": "PB", "dy": "Div Yield %"}), use_container_width=True)
