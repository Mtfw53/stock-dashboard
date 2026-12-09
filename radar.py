"""
Insider Cluster-Buy Radar.

Stores open-market insider purchases (Form 4, code P) in SQLite, flags
clusters (3+ different insiders buying within 14 days, $250k+ in total) and
backtests what the stock did afterwards against SPY.

Command line (run from this folder with the venv's python):
    python radar.py backfill 8   # load the last 8 quarters of SEC bulk data
    python radar.py poll         # read new Form 4s from EDGAR's live feed + alert
"""

import sqlite3
import sys
from datetime import date, timedelta

import pandas as pd
import requests
import yfinance as yf

import edgar

DB = edgar.DATA / "radar.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS filings (
    accession TEXT PRIMARY KEY, cik INTEGER, ticker TEXT, filed_at TEXT);
CREATE TABLE IF NOT EXISTS transactions (
    accession TEXT, cik INTEGER, ticker TEXT, insider TEXT, role TEXT, code TEXT,
    shares REAL, price REAL, value REAL, trade_date TEXT, filed_at TEXT,
    -- A 4/A amendment restating the same trade is ignored instead of double-counted.
    UNIQUE (cik, insider, trade_date, shares, price));
CREATE INDEX IF NOT EXISTS tx_cik_date ON transactions (cik, trade_date);
CREATE TABLE IF NOT EXISTS alerts (cik INTEGER, end_date TEXT, PRIMARY KEY (cik, end_date));
"""

COLUMNS = ["accession", "cik", "ticker", "insider", "role", "code",
           "shares", "price", "value", "trade_date", "filed_at"]


def connect(path=DB):
    if path == DB:
        DB.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return con


def save(con, trades):
    """Insert purchase dicts (only code P ever reaches here) and their filings."""
    with con:
        con.executemany(
            f"INSERT OR IGNORE INTO transactions VALUES ({','.join('?' * len(COLUMNS))})",
            [tuple(t[c] for c in COLUMNS) for t in trades])
        con.executemany(
            "INSERT OR IGNORE INTO filings VALUES (?, ?, ?, ?)",
            {(t["accession"], t["cik"], t["ticker"], t["filed_at"]) for t in trades})


# --- Clusters -----------------------------------------------------------------

CLUSTER_SQL = """
SELECT a.cik,
       MAX(b.ticker)                    AS ticker,
       MIN(b.trade_date)                AS start_date,
       a.trade_date                     AS end_date,
       MAX(b.filed_at)                  AS signal_date,  -- when the public could know
       COUNT(DISTINCT b.insider)        AS insiders,
       SUM(b.value)                     AS total_value,
       MAX(b.role LIKE '%CEO%' OR b.role LIKE '%CFO%' OR b.role LIKE '%chief executive%'
           OR b.role LIKE '%chief financial%') AS ceo_cfo,
       GROUP_CONCAT(DISTINCT b.insider) AS names
FROM (SELECT DISTINCT cik, trade_date FROM transactions WHERE code = 'P') a
JOIN transactions b
  ON b.cik = a.cik AND b.code = 'P'
 AND b.trade_date BETWEEN date(a.trade_date, :back) AND a.trade_date
 -- Pure 10% holders are mostly funds buying in private placements, not executives
 -- spending their own money. A holder who also sits on the board still counts.
 AND (:funds OR NOT ((b.role LIKE '%TenPercentOwner%' OR b.role LIKE '%10~% owner%' ESCAPE '~')
                     AND b.role NOT LIKE '%Director%'))
GROUP BY a.cik, a.trade_date
HAVING insiders >= :min_insiders AND total_value >= :min_value
ORDER BY a.cik, a.trade_date
"""


def clusters(con, min_insiders=3, window_days=14, min_value=250_000, include_funds=False):
    """One row per cluster. A cluster that keeps qualifying for several days in a
    row is reported once, on the first day it qualified."""
    rows = pd.read_sql(CLUSTER_SQL, con, params={
        "back": f"-{window_days} days", "min_insiders": min_insiders,
        "min_value": min_value, "funds": int(include_funds)})
    rows = rows[~rows["ticker"].isin(["", "NONE", "N/A", "NA"]) & rows["ticker"].notna()]
    if rows.empty:
        return rows
    ends = pd.to_datetime(rows["end_date"])
    new_cik = rows["cik"] != rows["cik"].shift()
    gap = (ends - ends.shift()).dt.days > window_days
    rows = rows[new_cik | gap].copy()
    rows["ceo_cfo"] = rows["ceo_cfo"].astype(bool)
    # Extra weight when the CEO or CFO is one of the buyers.
    rows["score"] = rows["insiders"] + 2 * rows["ceo_cfo"]
    return rows.sort_values("signal_date", ascending=False).reset_index(drop=True)


# --- Backtest -----------------------------------------------------------------

HORIZONS = (30, 90, 180)


def forward_returns(found, prices):
    """
    Add ret_<h>d (stock) and excess_<h>d (stock minus SPY) columns, in percent.
    Entry is the first close AFTER the signal date (filings often land after the
    close); exit is the first close at least h calendar days later.
    """
    out = found.copy()
    spy = prices["SPY"].dropna()
    for h in HORIZONS:
        out[f"ret_{h}d"] = out[f"excess_{h}d"] = float("nan")
    for i, row in out.iterrows():
        if row["ticker"] not in prices:
            continue
        stock = prices[row["ticker"]].dropna()
        after = stock.index[stock.index > pd.Timestamp(row["signal_date"])]
        if after.empty:
            continue
        entry = after[0]
        for h in HORIZONS:
            exits = stock.index[stock.index >= entry + pd.Timedelta(days=h)]
            spy_exits = spy.index[spy.index >= entry + pd.Timedelta(days=h)]
            if exits.empty or spy_exits.empty or entry not in spy.index:
                continue
            ret = stock[exits[0]] / stock[entry] - 1
            bench = spy[spy_exits[0]] / spy[entry] - 1
            out.at[i, f"ret_{h}d"] = ret * 100
            out.at[i, f"excess_{h}d"] = (ret - bench) * 100
    return out


def backtest(found):
    """forward_returns() with prices for every cluster ticker + SPY from Yahoo."""
    tickers = sorted({t for t in found["ticker"] if t and t != "NONE"})
    start = pd.to_datetime(found["signal_date"]).min() - timedelta(days=5)
    data = yf.download(tickers + ["SPY"], start=start, auto_adjust=True,
                       progress=False, threads=True)["Close"]
    if isinstance(data, pd.Series):
        data = data.to_frame()
    data.index = data.index.tz_localize(None)
    return forward_returns(found, data)


# --- Live mode ----------------------------------------------------------------

def poll(con):
    """Read EDGAR's live Form 4 feed and store any purchases. Returns how many."""
    known = {row[0] for row in con.execute("SELECT accession FROM filings")}
    added = 0
    for accession, (folder, filed) in edgar.recent_form4_filings().items():
        if accession in known:
            continue
        trades = edgar.form4_trades(folder, accession, filed)
        save(con, trades)
        with con:  # remember filings with no purchases too, so they aren't re-read
            con.execute("INSERT OR IGNORE INTO filings VALUES (?, ?, ?, ?)",
                        (accession, trades[0]["cik"] if trades else None,
                         trades[0]["ticker"] if trades else None, filed))
        added += len(trades)
    return added


def alert_new_clusters(con, webhook, recent_days=7):
    """Post clusters that formed in the last week and weren't alerted yet."""
    found = clusters(con)
    if found.empty:
        return []
    since = (date.today() - timedelta(days=recent_days)).isoformat()
    sent = {(c, d) for c, d in con.execute("SELECT cik, end_date FROM alerts")}
    fresh = found[(found["signal_date"] >= since)
                  & ~found.apply(lambda r: (r["cik"], r["end_date"]) in sent, axis=1)]
    for _, c in fresh.iterrows():
        message = (f"**Insider cluster buy: {c['ticker']}** - {c['insiders']} insiders bought "
                   f"${c['total_value']:,.0f} between {c['start_date']} and {c['end_date']}"
                   + (" (incl. CEO/CFO)" if c["ceo_cfo"] else "")
                   + ". Open the dashboard's Bull vs. Bear page to debate it. Not investment advice.")
        if webhook:
            requests.post(webhook, json={"content": message}, timeout=15).raise_for_status()
        print(message)
        with con:
            con.execute("INSERT OR IGNORE INTO alerts VALUES (?, ?)", (int(c["cik"]), c["end_date"]))
    return fresh


def backfill(con, quarters=8, progress=print):
    """Load the last N quarters of SEC bulk insider data (about 9 MB each)."""
    total = 0
    for url in edgar.quarterly_dataset_urls()[:quarters]:
        trades = edgar.quarterly_purchases(url)
        save(con, trades)
        total += len(trades)
        progress(f"{url.rsplit('/', 1)[-1]}: {len(trades):,} purchases")
    return total


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "poll"
    db = connect()
    if command == "backfill":
        backfill(db, int(sys.argv[2]) if len(sys.argv) > 2 else 8)
    elif command == "poll":
        print(f"{poll(db)} new purchases stored")
        alert_new_clusters(db, edgar.secret("DISCORD_WEBHOOK_URL"))
    else:
        sys.exit(__doc__)
