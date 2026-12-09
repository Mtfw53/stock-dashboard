"""
Stock Dashboard
Type any US ticker to see its price chart, how it moved on any day,
the news around that day, key metrics, and insider trades.

Run it with:  streamlit run app.py
"""

import html
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import api
import theme
from theme import ACCENT, AMBER, DOWN as RED, UP as GREEN

st.set_page_config(page_title="Stock Dashboard", page_icon=":material/candlestick_chart:",
                   layout="wide")
theme.apply()

RANGES = {"1 month": 30, "3 months": 91, "6 months": 182, "1 year": 365, "3 years": 1095}
POOL = ThreadPoolExecutor(max_workers=4)  # independent API calls run side by side


# --- Helpers ---------------------------------------------------------------

def secret(name):
    """A key from .streamlit/secrets.toml or an env variable ("" if missing or a placeholder)."""
    try:
        key = st.secrets.get(name, "")
    except Exception:
        key = ""
    key = (key or os.environ.get(name, "")).strip()
    return "" if "paste" in key else key


def get_api_key():
    """Financial Datasets key from secrets/env, or typed into the sidebar."""
    return secret("FINANCIAL_DATASETS_API_KEY") or st.sidebar.text_input(
        "Financial Datasets API key", type="password").strip()


def num(value):
    """Price digits that fit a card: no cents above 10,000 (BTC), more digits below 1 (small coins)."""
    if abs(value) >= 10_000:
        return f"{value:,.0f}"
    return f"{value:,.2f}" if abs(value) >= 1 else f"{value:.6g}"


def money(value):
    return "—" if value is None else f"${num(value)}"


def big_number(value):
    """1,234,000,000 -> $1.23B"""
    if value is None:
        return "—"
    for size, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if abs(value) >= size:
            return f"${value / size:,.2f}{suffix}"
    return f"${value:,.0f}"


def ratio(value, percent=False):
    if value is None:
        return "—"
    return f"{value * 100:.1f}%" if percent else f"{value:.2f}"


def safe(fetch, *args, **kwargs):
    """Run an API call; return (result, error message)."""
    try:
        return fetch(*args, **kwargs), None
    except api.APIError as err:
        return None, str(err)


# Cache results so changing the date picker doesn't call the API again.
@st.cache_data(ttl=300, show_spinner=False)
def load_prices(ticker, start, end, api_key, tiingo_key):
    prices, error = safe(api.get_prices, ticker, start, end, api_key) if api_key else (None, None)
    if prices is not None and not prices.empty:
        return prices, "Financial Datasets", None
    if tiingo_key:
        backup = api.get_prices_tiingo(ticker, start, end, tiingo_key)
        if not backup.empty:
            return backup, "Tiingo (backup)", error
    return api.get_prices_yfinance(ticker, start, end), "Yahoo Finance (backup)", error


@st.cache_data(ttl=60, show_spinner=False)
def load(name, ticker, api_key, **kwargs):
    fetch = getattr(api, name)
    return safe(fetch, ticker, api_key, **kwargs) if ticker else safe(fetch, api_key, **kwargs)


@st.cache_data(ttl=60, show_spinner=False)
def load_header(ticker, api_key):
    """Company facts and live snapshot, fetched at the same time (coins have no company facts)."""
    if api.is_crypto(ticker):
        return {}, safe(api.get_price_snapshot, ticker, api_key)[0]
    facts = POOL.submit(safe, api.get_company_facts, ticker, api_key)
    snapshot = POOL.submit(safe, api.get_price_snapshot, ticker, api_key)
    return facts.result()[0], snapshot.result()[0]


@st.cache_data(ttl=300, show_spinner=False)
def load_news(api_key, ticker, back_to):
    """Company news and market news, fetched at the same time."""
    company = POOL.submit(safe, api.get_news, api_key, ticker=ticker, back_to=back_to)
    market = POOL.submit(safe, api.get_news, api_key, back_to=back_to)
    return company.result(), market.result()


def price_chart(prices, ticker, ma_window, selected_day):
    """Candlesticks + moving average on top, volume bars underneath."""
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True,
                        row_heights=[0.75, 0.25], vertical_spacing=0.03)
    fig.add_trace(go.Candlestick(
        x=prices.index, open=prices["open"], high=prices["high"],
        low=prices["low"], close=prices["close"], name=ticker,
        increasing=dict(line=dict(color=GREEN, width=1), fillcolor=GREEN),
        decreasing=dict(line=dict(color=RED, width=1), fillcolor=RED),
    ), row=1, col=1)
    if len(prices) >= ma_window:
        fig.add_trace(go.Scatter(
            x=prices.index, y=prices["close"].rolling(ma_window).mean(),
            name=f"MA {ma_window}", line=dict(color=ACCENT, width=1.8),
        ), row=1, col=1)
    bar_colors = [GREEN if c >= o else RED for o, c in zip(prices["open"], prices["close"])]
    fig.add_trace(go.Bar(x=prices.index, y=prices["volume"], name="Volume",
                         marker_color=bar_colors, marker_line_width=0, opacity=0.45),
                  row=2, col=1)
    last = prices["close"].iloc[-1]
    last_color = GREEN if last >= prices["open"].iloc[-1] else RED
    fig.add_hline(y=last, line_dash="dot", line_color=last_color, line_width=1, opacity=0.8,
                  row=1, col=1, annotation_text=f" {num(last)} ",
                  annotation_position="right", annotation_bgcolor=last_color,
                  annotation_font=dict(color="#fff", size=11))
    fig.add_vline(x=selected_day, line_dash="dot", line_color=AMBER, opacity=0.9)
    theme.style_chart(fig, 580)
    # Skip weekends and holidays so candles sit side by side, like TradingView.
    missing = pd.date_range(prices.index[0], prices.index[-1]).difference(prices.index)
    fig.update_xaxes(rangebreaks=[dict(values=missing)])
    fig.update_yaxes(side="right")
    fig.update_layout(xaxis_rangeslider_visible=False, hovermode="x unified", bargap=0.15,
                      margin=dict(l=8, r=64, t=8, b=8),  # room for the last-price tag
                      legend=dict(orientation="h", y=1.03, x=0, bgcolor="rgba(0,0,0,0)"))
    return fig


def show_news(articles, empty_message):
    if not articles:
        st.caption(empty_message)
        return
    for a in articles:
        # Third-party text goes into raw HTML: escape it, and only link http(s) URLs.
        url = str(a.get("url") or "")
        url = html.escape(url if url.startswith(("http://", "https://")) else "#", quote=True)
        title = html.escape(str(a.get("title") or "Untitled"))
        meta = html.escape(f"{a.get('source') or ''} · {str(a.get('date') or '')[:10]}")
        st.markdown(
            f"<div class='news-item'><a href=\"{url}\" target='_blank' rel='noopener noreferrer'>"
            f"{title}</a><br><span class='news-meta'>{meta}</span></div>",
            unsafe_allow_html=True,
        )


# --- Sidebar ---------------------------------------------------------------

st.sidebar.title(":material/candlestick_chart: Stock Dashboard")
ticker = st.sidebar.text_input("Ticker", value="AAPL",
                               help="A stock like AAPL, or a coin like BTC-USD / ETH-USD").strip().upper()
crypto = api.is_crypto(ticker)
range_label = st.sidebar.selectbox("Time range", list(RANGES), index=2)
ma_window = st.sidebar.slider("Moving average (days)", 10, 200, 50, step=10)
api_key = get_api_key()
if st.sidebar.button(f"Bull vs. Bear debate on {ticker or '...'}", width="stretch",
                     icon=":material/balance:", disabled=not ticker or crypto,
                     help="Coins have no 10-K to debate" if crypto else None):
    st.session_state["debate_ticker"] = ticker
    st.session_state.pop("debate_context", None)
    st.switch_page("pages/2_Bull_vs_Bear.py")
tiingo_key = secret("TIINGO_API_KEY")
st.sidebar.caption("Data: Financial Datasets API · backup: Tiingo / Yahoo · Not financial advice.")

if not ticker:
    st.info("Type a ticker in the sidebar to get started, like AAPL or NVDA.")
    st.stop()

if not api_key:
    st.warning(
        "Add your Financial Datasets API key to `.streamlit/secrets.toml` "
        "(or paste it in the sidebar). Prices will use the free backup source until then."
    )

# --- Load data -------------------------------------------------------------

end = date.today()
start = end - timedelta(days=RANGES[range_label])

with st.spinner(f"Loading {ticker}..."):
    prices, price_source, price_error = load_prices(ticker, start, end, api_key, tiingo_key)
    facts, snapshot = load_header(ticker, api_key) if api_key else ({}, {})

if prices.empty:
    st.error(f"No price data found for **{ticker}**. Check the ticker and try again.")
    if price_error:
        st.caption(price_error)
    st.stop()

# --- Header ----------------------------------------------------------------

facts = facts or {}
name = facts.get("name")
st.title(f"{name} ({ticker})" if name and name.upper() != ticker else ticker)
details = " · ".join(filter(None, [facts.get("sector"), facts.get("industry"),
                                   facts.get("exchange"), facts.get("location")]))
if details:
    st.markdown(f"<p class='company-sub'>{details}</p>", unsafe_allow_html=True)

latest, previous = prices.iloc[-1], prices.iloc[-2] if len(prices) > 1 else prices.iloc[-1]
if snapshot and snapshot.get("price") is not None:
    price_now = snapshot["price"]
    change, change_pct = snapshot.get("day_change") or 0, snapshot.get("day_change_percent") or 0
else:
    price_now = latest["close"]
    change = latest["close"] - previous["close"]
    change_pct = change / previous["close"] * 100

first_close = prices["close"].iloc[0]
period_pct = (latest["close"] - first_close) / first_close * 100

cols = st.columns([1.3, 1, 1, 1.6, 1.1])  # price (with its delta) and day range are the longest
cols[0].metric("Price", money(price_now), f"{change:+,.2f} ({change_pct:+.2f}%)")
cols[1].metric("Open", money(latest["open"]))
cols[2].metric("Close", money(latest["close"]))
cols[3].metric("Day range", f"{money(latest['low'])} – {money(latest['high'])}")
cols[4].metric(f"{range_label} change", f"{period_pct:+.2f}%")

# --- Pick a day ------------------------------------------------------------

trading_days = [d.date() for d in prices.index]
selected_day = st.select_slider(
    "Pick a trading day to see how the stock moved and what was in the news",
    options=trading_days, value=trading_days[-1],
    format_func=lambda d: d.strftime("%b %d, %Y"),
)

day = prices.loc[prices.index.date == selected_day].iloc[0]
position = trading_days.index(selected_day)
prev_close = prices["close"].iloc[position - 1] if position > 0 else day["open"]
points = day["close"] - prev_close
pct = points / prev_close * 100
intraday = day["close"] - day["open"]

chart_col, day_col = st.columns([2.2, 1])

with chart_col:
    st.plotly_chart(price_chart(prices, ticker, ma_window, selected_day),
                    width="stretch", config=theme.CHART_CONFIG)
    st.caption(f"Prices from {price_source}. Amber line = selected day. "
               "Scroll to zoom, double-click to reset."
               + (f" Main source failed: {price_error}" if price_error else ""))

with day_col:
    direction = "move-up" if points >= 0 else "move-down"
    arrow = "▲" if points >= 0 else "▼"
    st.subheader(selected_day.strftime("%A, %b %d"))
    st.markdown(
        f"<h2 class='{direction} day-move'>{arrow} {points:+,.2f} pts "
        f"({pct:+.2f}%)</h2><span class='news-meta'>vs. previous close {money(prev_close)}</span>",
        unsafe_allow_html=True,
    )
    a, b = st.columns(2)
    a.metric("Open", money(day["open"]))
    b.metric("Close", money(day["close"]))
    a.metric("High", money(day["high"]))
    b.metric("Low", money(day["low"]))
    a.metric("Open → close", f"{intraday:+,.2f}")
    has_volume = pd.notna(day["volume"]) and day["volume"]
    b.metric("Volume", big_number(day["volume"]).lstrip("$") if has_volume else "—")

# --- Tabs ------------------------------------------------------------------

tab_labels = [":material/newspaper: What moved the market", ":material/analytics: Key metrics",
              ":material/badge: Insider trades", ":material/table_rows: Price data"]
tabs = st.tabs([tab_labels[0], tab_labels[3]] if crypto else tab_labels)  # coins: no metrics or insiders
news_tab, data_tab = tabs[0], tabs[-1]

with news_tab:
    if not api_key:
        st.info("Add your API key to see news.")
    else:
        (company_news, company_err), (market_news, market_err) = load_news(
            api_key, ticker, selected_day)
        left, right = st.columns(2)
        with left:
            st.markdown(f"#### {ticker} news on {selected_day:%b %d}")
            if company_err:
                st.caption(company_err)
            else:
                show_news(api.news_on(company_news, selected_day),
                          "No company headlines found for this day.")
                with st.expander("Latest company headlines"):
                    show_news(company_news[:10], "No recent headlines.")
        with right:
            st.markdown(f"#### Market news on {selected_day:%b %d}")
            if market_err:
                st.caption(market_err)
            else:
                show_news(api.news_on(market_news, selected_day),
                          "No market headlines found for this day "
                          "(market news only goes back a short time).")
                with st.expander("Latest market headlines"):
                    show_news(market_news[:10], "No recent headlines.")
        st.caption("Headlines published that day. They give context for the move, "
                   "but one headline rarely explains a price change on its own.")

if not crypto:
    metrics_tab, insiders_tab = tabs[1], tabs[2]
    with metrics_tab:
        metrics, metrics_err = load("get_financial_metrics", ticker, api_key) if api_key else (None, "Add your API key to see metrics.")
        if metrics_err or not metrics:
            st.info(metrics_err or "No metrics available for this ticker.")
        else:
            groups = {
                "Valuation": [("Market cap", big_number(metrics.get("market_cap"))),
                              ("P/E ratio", ratio(metrics.get("price_to_earnings_ratio"))),
                              ("Price / sales", ratio(metrics.get("price_to_sales_ratio"))),
                              ("EV / EBITDA", ratio(metrics.get("enterprise_value_to_ebitda_ratio")))],
                "Profitability": [("Gross margin", ratio(metrics.get("gross_margin"), True)),
                                  ("Operating margin", ratio(metrics.get("operating_margin"), True)),
                                  ("Net margin", ratio(metrics.get("net_margin"), True)),
                                  ("Return on equity", ratio(metrics.get("return_on_equity"), True))],
                "Growth & health": [("Revenue growth", ratio(metrics.get("revenue_growth"), True)),
                                    ("EPS growth", ratio(metrics.get("earnings_per_share_growth"), True)),
                                    ("Debt / equity", ratio(metrics.get("debt_to_equity"))),
                                    ("Current ratio", ratio(metrics.get("current_ratio")))],
            }
            for title, items in groups.items():
                st.markdown(f"#### {title}")
                for col, (label, value) in zip(st.columns(4), items):
                    col.metric(label, value)

    with insiders_tab:
        trades, trades_err = load("get_insider_trades", ticker, api_key) if api_key else (None, "Add your API key to see insider trades.")
        if trades_err or not trades:
            st.info(trades_err or "No recent insider trades.")
        else:
            rows = [{
                "Date": t.get("transaction_date"),
                "Insider": t.get("name"),
                "Title": t.get("title"),
                "Shares": t.get("transaction_shares"),
                "Price": t.get("transaction_price_per_share"),
                "Value ($)": t.get("transaction_value"),
            } for t in trades]
            st.dataframe(rows, width="stretch", hide_index=True)
            st.caption("Negative shares = the insider sold. From SEC Form 4 filings.")

with data_tab:
    table = prices.sort_index(ascending=False).copy()
    table["change %"] = prices["close"].pct_change().mul(100).round(2)
    st.dataframe(table.round(2), width="stretch")
    st.download_button("Download CSV", table.to_csv().encode(),
                       file_name=f"{ticker}_prices.csv", mime="text/csv")
