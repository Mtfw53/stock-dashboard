"""
Data layer for the stock dashboard.

Every call to the Financial Datasets API lives here, so app.py only deals
with showing data. Docs: https://docs.financialdatasets.ai
"""

from datetime import date, timedelta

import pandas as pd
import requests
import yfinance as yf

BASE_URL = "https://api.financialdatasets.ai"
TIINGO_URL = "https://api.tiingo.com/tiingo"
TIMEOUT = 15  # seconds
_session = requests.Session()  # keep-alive: reuses the TLS connection across calls


class APIError(Exception):
    """Raised when the API returns an error we want to show to the user."""


def _get(path, api_key, params=None, url=None):
    """Send one GET request and return the JSON body, or raise APIError."""
    headers = {"X-API-KEY": api_key}
    try:
        response = _session.get(
            url or f"{BASE_URL}{path}", headers=headers, params=params, timeout=TIMEOUT
        )
    except requests.RequestException as err:
        raise APIError(f"Could not reach Financial Datasets: {err}") from err

    if response.status_code == 200:
        return response.json()

    messages = {
        401: "Your API key was rejected. Check it in .streamlit/secrets.toml.",
        402: "Out of Financial Datasets credits (or this data needs a paid plan).",
        404: "Ticker not found.",
        429: "Too many requests. Wait a minute and try again.",
    }
    raise APIError(messages.get(response.status_code, f"API error {response.status_code}."))


# --- Prices -----------------------------------------------------------------

def is_crypto(ticker):
    """BTC-USD, ETH-USDT... are coins; AAPL or BRK-B are stocks."""
    # shortcut: only USD/stablecoin pairs count; add quote currencies here if you need EUR or BTC pairs.
    return ticker.endswith(("-USD", "-USDT", "-USDC"))


def get_prices(ticker, start, end, api_key):
    """Daily open/high/low/close/volume, following pagination to the end."""
    body = _get(
        "/crypto/prices/" if is_crypto(ticker) else "/prices/",
        api_key,
        {"ticker": ticker, "interval": "day", "interval_multiplier": 1,
         "start_date": start.isoformat(), "end_date": end.isoformat()},
    )
    rows = body.get("prices", [])
    while body.get("next_page_url"):
        body = _get("", api_key, url=body["next_page_url"])
        rows += body.get("prices", [])
    return _to_price_frame(rows)


def get_prices_tiingo(ticker, start, end, token):
    """Free backup with clean daily history (stocks and crypto). Empty frame on any failure."""
    params = {"startDate": start.isoformat(), "endDate": end.isoformat(), "token": token}
    try:
        if is_crypto(ticker):
            params.update(tickers=ticker.replace("-", "").lower(), resampleFreq="1day")
            response = _session.get(f"{TIINGO_URL}/crypto/prices", params=params, timeout=TIMEOUT)
            body = response.json() if response.ok else []
            rows = body[0].get("priceData", []) if body else []
        else:
            response = _session.get(f"{TIINGO_URL}/daily/{ticker.replace('.', '-')}/prices",
                                    params=params, timeout=TIMEOUT)
            rows = response.json() if response.ok else []
    except (requests.RequestException, ValueError):
        return pd.DataFrame()
    return _to_price_frame(rows, time_key="date") if isinstance(rows, list) else pd.DataFrame()


def get_prices_yfinance(ticker, start, end):
    """Last-resort backup (free, no key, unofficial: can break without warning)."""
    try:
        data = yf.Ticker(ticker).history(start=start, end=end + timedelta(days=1))  # end is exclusive
    except Exception:  # yfinance raises many types on network/ticker errors
        return pd.DataFrame()
    if data.empty:
        return pd.DataFrame()
    data.index = data.index.tz_localize(None).normalize()
    data.index.name = "date"
    return data.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]]


def _to_price_frame(rows, time_key="time"):
    """Turn a list of price dicts into a DataFrame indexed by date."""
    if not rows:
        return pd.DataFrame()
    frame = pd.DataFrame(rows)
    frame["date"] = pd.to_datetime(frame[time_key]).dt.tz_localize(None).dt.normalize()
    frame = frame.drop_duplicates("date").set_index("date").sort_index()
    return frame[["open", "high", "low", "close", "volume"]]


def get_price_snapshot(ticker, api_key):
    """Latest real-time price with the day's change and change percent."""
    path = "/crypto/prices/snapshot" if is_crypto(ticker) else "/prices/snapshot"
    return _get(path, api_key, {"ticker": ticker}).get("snapshot", {})


# --- Company information ---------------------------------------------------

def get_company_facts(ticker, api_key):
    """Name, sector, industry, exchange, location."""
    return _get("/company/facts", api_key, {"ticker": ticker}).get("company_facts", {})


def get_financial_metrics(ticker, api_key):
    """Current ratios: market cap, P/E, margins, growth, and more."""
    return _get("/financial-metrics/snapshot", api_key, {"ticker": ticker}).get("snapshot", {})


def get_insider_trades(ticker, api_key, limit=10):
    """Most recent buys and sells by company insiders (SEC Form 4)."""
    return _get("/insider-trades", api_key, {"ticker": ticker, "limit": limit}).get(
        "insider_trades", []
    )


# --- News ------------------------------------------------------------------

def get_news(api_key, ticker=None, back_to=None, max_pages=6):
    """
    News articles, newest first. With a ticker you get company news;
    without one you get broad market news.

    The API returns at most 10 articles per page, so when back_to is set we
    keep following next_page_url until we reach that date (or max_pages).
    """
    params = {"limit": 10}
    if ticker:
        params["ticker"] = ticker

    body = _get("/news", api_key, params)
    articles = body.get("news", [])
    pages = 1
    while (
        back_to
        and body.get("next_page_url")
        and pages < max_pages
        and articles
        and _article_date(articles[-1]) > back_to
    ):
        body = _get("", api_key, url=body["next_page_url"])
        articles += body.get("news", [])
        pages += 1
    return articles


def _article_date(article):
    try:
        return date.fromisoformat(str(article.get("date", ""))[:10])
    except ValueError:
        return date.min


def news_on(articles, day):
    """Only the articles published on one specific day."""
    return [a for a in articles if _article_date(a) == day]
