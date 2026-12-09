# Stock Dashboard

An interactive stock market dashboard built with Python and Streamlit. Type any US ticker to see its price history, how it moved on a specific day, the news around that day, key financial metrics, and recent insider trades.

## Features

- **Candlestick price chart** with an adjustable moving average and volume bars (Plotly)
- **Day explorer**: pick any trading day to see its open, close, high, low, volume, and point/percent move
- **"What moved the market"**: company and market headlines published on the selected day
- **Key metrics**: valuation, profitability, growth, and balance-sheet ratios
- **Insider trades** from SEC Form 4 filings
- **Price data table** with daily % change and CSV download
- **Crypto**: type a coin like `BTC-USD` or `ETH-USD`. Prices come from Financial Datasets' crypto endpoints; the stock-only tabs (metrics, insider trades) and the debate are hidden for coins
- **Backup data sources**: when Financial Datasets can't serve prices (no key, out of credits), the app uses Tiingo if `TIINGO_API_KEY` is in `.streamlit/secrets.toml` (free key at tiingo.com), then Yahoo Finance (yfinance) as a last resort
- **🛰️ Insider Cluster-Buy Radar**: flags companies where 3+ insiders bought on the open market (Form 4 code P) within 14 days for $250k+, backtested against SPY at 30/90/180 days
- **⚖️ Bull vs. Bear AI debate**: two Claude agents argue a company's latest 10-K, rebut each other, and a judge returns a structured verdict. Every $ and % figure they quote is checked against the filing and flagged red if it isn't there

## Insider Radar

Data comes straight from the SEC: the quarterly [Insider Transactions Data Sets](https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets) for history and EDGAR's live Form 4 feed for new filings. It's stored in SQLite (`data/radar.db`).

- Only code **P** counts: open-market purchases with the insider's own money. Awards (A), option exercises (M) and sales (S) are ignored.
- A 4/A amendment restating a trade isn't double-counted; "Smith, John" and "SMITH JOHN" are the same insider; joint filings (a fund and its GP) count once.
- Holders of 10%+ who aren't directors are left out by default: they're mostly funds buying in private placements. There's a toggle to include them.
- A cluster becomes "public" on the filing date of its last trade. The backtest buys at the **next** close, so it never uses information from before the filing was out.

```bash
venv\Scripts\python radar.py backfill 8   # last 8 quarters (~20 s)
venv\Scripts\python radar.py poll         # new Form 4s + Discord alerts
```

To check every 15 minutes on Windows, schedule `radar_poll.bat`:

```bat
schtasks /create /tn "Insider Radar" /sc minute /mo 15 /tr "\"%CD%\radar_poll.bat\""
adar_poll.bat\""
```

**Result so far (Q4 2024 - Q3 2026, 749 clusters):** clusters trailed SPY: median -1.2% after 30 days, -5.3% after 90 and -8.2% after 180, beating SPY 44% / 39% / 37% of the time. Many of these are small caps, which SPY isn't a like-for-like benchmark for.

## Bull vs. Bear debate

1. **Evidence pack:** the latest 10-K from EDGAR (Item 1A Risk Factors and Item 7 MD&A, about 9k tokens each), XBRL financials for 3 fiscal years, and price/market cap from Yahoo.
2. **Openings** (Bull and Bear in parallel, 300 words each), then **one rebuttal each** (200 words). Both sides get the same word cap, so the judge can't favour the longer argument.
3. **Fact-check:** every $ amount and % is matched against the evidence at the precision quoted ("$391B" covers 390.5-391.5 billion).
4. **Judge:** returns `{winner, confidence, strongest_bull_point, strongest_bear_point, unsupported_claims, reasoning}` as validated JSON and is told which figures failed the fact-check.

All five calls share the same system prompt and evidence block, so after the first call the evidence comes from Claude's prompt cache. A debate costs a few cents on Sonnet. Set `DEBATE_MODEL = "claude-haiku-5-5"` to make it cheaper while testing. SEC responses are cached in `data/sec_cache`.

Start a debate from the Radar (select a cluster) or with the sidebar button on the main dashboard.

## Tech stack

Python · Streamlit · pandas · Plotly · yfinance · requests · [Financial Datasets API](https://financialdatasets.ai)

## Project structure

| File | Purpose |
|---|---|
| `app.py` | Streamlit interface: sidebar, charts, tabs, caching |
| `api.py` | Data layer: every API call, pagination, error handling, yfinance fallback |
| `edgar.py` | SEC EDGAR client: rate limit, disk cache, 10-K sections, XBRL, Form 4 parsing |
| `radar.py` | Insider Radar: SQLite storage, cluster query, backtest, live polling, alerts |
| `debate.py` | Bull vs. Bear agents, fact-check and judge (Claude API) |
| `pages/` | The Radar and Bull vs. Bear pages |
| `tests/` | Offline tests: `venv\Scripts\python -m unittest discover -s tests` |
| `requirements.txt` | Python dependencies |
| `setup.bat` / `run.bat` | One-click setup and launch on Windows |

## Run it locally

```bash
git clone https://github.com/Mtfw53/stock-dashboard.git
cd stock-dashboard
python -m venv venv
venv\Scripts\activate        # macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

On Windows you can also double-click `setup.bat`, then `run.bat`.

### API key (optional)

Prices work without a key using the yfinance backup. For news, metrics, and insider trades, get a key from [financialdatasets.ai](https://financialdatasets.ai) and create `.streamlit/secrets.toml`:

```toml
FINANCIAL_DATASETS_API_KEY = "your-key-here"
```

This file is in `.gitignore`, so your key never gets committed.

The Radar and the debate need two more entries in the same file:

```toml
SEC_USER_AGENT = "Your Name your@email.com"   # the SEC requires a contact
ANTHROPIC_API_KEY = "sk-ant-..."              # for the debate (or run `ant auth login`)
DISCORD_WEBHOOK_URL = ""                      # optional: cluster alerts
```

## Roadmap

- Technical indicators (RSI, MACD, Bollinger Bands)
- AI-generated summaries of the news behind each price move
- Watchlists and comparing multiple tickers

---

*For learning purposes only. Not financial advice. A backtest, good or bad, doesn't predict future returns.*
