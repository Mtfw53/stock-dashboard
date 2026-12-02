# Stock Dashboard

An interactive stock market dashboard built with Python and Streamlit. Type any US ticker to see its price history, how it moved on a specific day, the news around that day, key financial metrics, and recent insider trades.

## Features

- **Candlestick price chart** with an adjustable moving average and volume bars (Plotly)
- **Day explorer**: pick any trading day to see its open, close, high, low, volume, and point/percent move
- **"What moved the market"**: company and market headlines published on the selected day
- **Key metrics**: valuation, profitability, growth, and balance-sheet ratios
- **Insider trades** from SEC Form 4 filings
- **Price data table** with daily % change and CSV download
- **Backup data source**: falls back to Yahoo Finance (yfinance) when the API can't serve prices

## Tech stack

Python · Streamlit · pandas · Plotly · yfinance · requests · [Financial Datasets API](https://financialdatasets.ai)

## Project structure

| File | Purpose |
|---|---|
| `app.py` | Streamlit interface: sidebar, charts, tabs, caching |
| `api.py` | Data layer: every API call, pagination, error handling, yfinance fallback |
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

## Roadmap

- Technical indicators (RSI, MACD, Bollinger Bands)
- AI-generated summaries of the news behind each price move
- Watchlists and comparing multiple tickers

---

*For learning purposes only. Not financial advice.*
