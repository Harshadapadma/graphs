
## Valuation Quintiles page (PE / PB)

Sidebar → **Valuation Quintiles**. Shows Current PE / PB and Q1–Q5 ranges for
Nifty 50, Next 50, Midcap 150, Smallcap 250, Microcap 250 and Nifty 500
(history from 2000, or from the index's own start date if later).
Q1 = cheapest 20% of trading days, Q5 = most expensive 20%.

Data is fetched online (niftyindices.com historical PE/PB API, with NSE
`ind_close_all` daily archives as top-up/fallback) into `data/live/valuation/*.csv`.

First run (needs internet):
    python scripts/update_valuation.py --full
After that the GitHub Action runs `scripts/update_valuation.py` every weekday,
or press **Refresh latest** / **Download full history** on the page.
# Yield Gap Dashboard

Streamlit dashboard for the yield gap, market breadth, return spreads, and daily
PE/PB valuation quintiles.

## Run locally

```bash
python -m pip install -r requirements.txt
streamlit run app.py
```

Open the local URL printed by Streamlit (normally `http://localhost:8501`) and
choose **Valuation Quintiles** from the dashboard navigation.

## Valuation history and updates

The supplied Nifty 50, Next 50, Midcap 150, Smallcap 250, and Microcap 250
histories are bundled in `data/seed/valuation/`. They are normalized daily CSVs;
seed rows merge with `data/live/valuation/` by date, with live rows taking
precedence. Nifty 500 has no supplied source folder, so the scheduled updater
backfills it from niftyindices.com when it has fewer than 50 observations.

The GitHub Actions workflow at `.github/workflows/update_data.yml` runs on
weekdays, updates PE/PB from niftyindices.com with NSE archive fallback, and
commits new rows to `data/live/valuation/`. Enable Actions for the repository
to keep a deployed copy current. **Valuation Quintiles** also has controls for
manual latest refresh and full backfill.

To normalize a replacement set of supplied source folders:

```bash
python scripts/import_valuation_history.py /path/to/folder-containing-index-folders
```

The quintile rows use the same five fixed colours across all indexes, matched
to the supplied sheet reference. A white inset outline and TODAY labels mark
the current PE/PB quintile. The historical chart has all-history, 10Y, 5Y,
3Y, 1Y, and custom date-range controls; changing the chart window does not
change the full-history quintile calculation.
