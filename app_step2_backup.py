"""
Stock Dashboard
Step 2: download stock prices and show them as an interactive line chart.
"""

import plotly.express as px
import yfinance as yf

# --- Settings (change these to look at a different stock or time range) ---
TICKER = "AAPL"   # e.g. "NVDA", "TSLA", "MSFT"
PERIOD = "6mo"    # e.g. "6mo", "1y", "5y"


def get_prices(ticker, period):
    """Download daily price history for a stock."""
    return yf.Ticker(ticker).history(period=period)


def make_chart(data, ticker):
    """Build a line chart of the closing price."""
    fig = px.line(
        data,
        x=data.index,
        y="Close",
        title=f"{ticker} Closing Price",
        labels={"x": "Date", "Close": "Price (USD)"},
    )
    return fig


data = get_prices(TICKER, PERIOD)

if data.empty:
    print(f"No data found for {TICKER}. Check the ticker symbol and try again.")
else:
    print(data.tail())  # show the last 5 days in the terminal
    make_chart(data, TICKER).show()
