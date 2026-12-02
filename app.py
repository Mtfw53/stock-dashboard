"""
Stock Dashboard
Type any US ticker to see its price chart, how it moved on any day,
the news around that day, key metrics, and insider trades.

Run it with:  streamlit run app.py
"""

import os
from datetime import date, timedelta

import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import api

st.set_page_config(page_title="Stock Dashboard", page_icon="📈", layout="wide")

GREEN, RED, ACCENT = "#22c55e", "#ef4444", "#60a5fa"
RANGES = {"1 month": 30, "3 months": 91, "6 months": 182, "1 year": 365, "3 years": 1095}

st.markdown(
    """
    <style>
      .block-container {padding-top: 2rem; max-width: 1300px;}
      [data-testid="stMetric"] {
          background: rgba(148,163,184,0.08);
          border: 1px solid rgba(148,163,184,0.2);
          border-radius: 12px; padding: 14px 16px;
      }
      .company-sub {color: #94a3b8; margin-top: -0.8rem; font-size: 0.95rem;}
      .news-item {padding: 10px 0; border-bottom: 1px solid rgba(148,163,184,0.15);}
      .news-item a {text-decoration: none; font-weight: 600;}
      .news-meta {color: #94a3b8; font-size: 0.8rem;}
      .move-up {color: #22c55e;} .move-down {color: #ef4444;}
    </style>
    """,
    unsafe_allow_html=True,
)


# --- Helpers ---------------------------------------------------------------

def get_api_key():
    """Read the key from .streamlit/secrets.toml, an env variable, or the sidebar."""
    try:
        key = st.secrets.get("FINANCIAL_DATASETS_API_KEY", "")
    except Exception:
        key = ""
    key = key or os.environ.get("FINANCIAL_DATASETS_API_KEY", "")
    key = key.strip()
    if key and "paste" not in key:
        return key
    return st.sidebar.text_input("Financial Datasets API key", type="password").strip()


def money(value):
    return "—" if value is None else f"${value:,.2f}"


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
def load_prices(ticker, start, end, api_key):
    prices, error = safe(api.get_prices, ticker, start, end, api_key)
    if prices is not None and not prices.empty:
        return prices, "Financial Datasets", None
    backup = api.get_prices_yfinance(ticker, start, end)
    return backup, "Yahoo Finance (backup)", error


@st.cache_data(ttl=60, show_spinner=False)
def load(name, ticker, api_key, **kwargs):
    fetch = getattr(api, name)
    return safe(fetch, ticker, api_key, **kwargs) if ticker else safe(fetch, api_key, **kwargs)


@st.cache_data(ttl=300, show_spinner=False)
def load_news(api_key, ticker, back_to):
    return safe(api.get_news, api_key, ticker=ticker, back_to=back_to)


def price_chart(prices, ticker, ma_window, selected_day):
    """Candlesticks + moving average on top, volume bars underneath."""
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True,
                        row_heights=[0.75, 0.25], vertical_spacing=0.03)
    fig.add_trace(go.Candlestick(
        x=prices.index, open=prices["open"], high=prices["high"],
        low=prices["low"], close=prices["close"], name=ticker,
        increasing_line_color=GREEN, decreasing_line_color=RED,
    ), row=1, col=1)
    if len(prices) >= ma_window:
        fig.add_trace(go.Scatter(
            x=prices.index, y=prices["close"].rolling(ma_window).mean(),
            name=f"{ma_window}-day average", line=dict(color=ACCENT, width=2),
        ), row=1, col=1)
    bar_colors = [GREEN if c >= o else RED for o, c in zip(prices["open"], prices["close"])]
    fig.add_trace(go.Bar(x=prices.index, y=prices["volume"], name="Volume",
                         marker_color=bar_colors, opacity=0.5), row=2, col=1)
    fig.add_vline(x=selected_day, line_dash="dot", line_color="#eab308", opacity=0.8)
    fig.update_layout(
        template="plotly_dark", height=560, margin=dict(l=10, r=10, t=10, b=10),
        xaxis_rangeslider_visible=False, hovermode="x unified",
        legend=dict(orientation="h", y=1.04, x=0),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    )
    fig.update_yaxes(title_text="Price (USD)", row=1, col=1)
    fig.update_yaxes(title_text="Volume", row=2, col=1)
    return fig


def show_news(articles, empty_message):
    if not articles:
        st.caption(empty_message)
        return
    for a in articles:
        st.markdown(
            f"<div class='news-item'><a href='{a.get('url', '#')}' target='_blank'>"
            f"{a.get('title', 'Untitled')}</a><br>"
            f"<span class='news-meta'>{a.get('source', '')} · {a.get('date', '')[:10]}</span></div>",
            unsafe_allow_html=True,
        )


# --- Sidebar ---------------------------------------------------------------

st.sidebar.title("📈 Stock Dashboard")
ticker = st.sidebar.text_input("Ticker", value="AAPL").strip().upper()
range_label = st.sidebar.selectbox("Time range", list(RANGES), index=2)
ma_window = st.sidebar.slider("Moving average (days)", 10, 200, 50, step=10)
api_key = get_api_key()
st.sidebar.caption("Data: Financial Datasets API · Not financial advice.")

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
    prices, price_source, price_error = load_prices(ticker, start, end, api_key)
    facts, _ = load("get_company_facts", ticker, api_key) if api_key else ({}, None)
    snapshot, _ = load("get_price_snapshot", ticker, api_key) if api_key else ({}, None)

if prices.empty:
    st.error(f"No price data found for **{ticker}**. Check the ticker and try again.")
    if price_error:
        st.caption(price_error)
    st.stop()

# --- Header ----------------------------------------------------------------

facts = facts or {}
st.title(f"{facts.get('name') or ticker} ({ticker})")
details = " · ".join(filter(None, [facts.get("sector"), facts.get("industry"),
                                   facts.get("exchange"), facts.get("location")]))
if details:
    st.markdown(f"<p class='company-sub'>{details}</p>", unsafe_allow_html=True)

latest, previous = prices.iloc[-1], prices.iloc[-2] if len(prices) > 1 else prices.iloc[-1]
if snapshot and snapshot.get("price") is not None:
    price_now = snapshot["price"]
    change, change_pct = snapshot.get("day_change", 0), snapshot.get("day_change_percent", 0)
else:
    price_now = latest["close"]
    change = latest["close"] - previous["close"]
    change_pct = change / previous["close"] * 100

first_close = prices["close"].iloc[0]
period_pct = (latest["close"] - first_close) / first_close * 100

cols = st.columns(5)
cols[0].metric("Price", money(price_now), f"{change:+.2f} ({change_pct:+.2f}%)")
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
                    width="stretch")
    st.caption(f"Prices from {price_source}. Yellow line = selected day.")

with day_col:
    direction = "move-up" if points >= 0 else "move-down"
    arrow = "▲" if points >= 0 else "▼"
    st.subheader(selected_day.strftime("%A, %b %d"))
    st.markdown(
        f"<h2 class='{direction}' style='margin:0'>{arrow} {points:+.2f} pts "
        f"({pct:+.2f}%)</h2><span class='news-meta'>vs. previous close {money(prev_close)}</span>",
        unsafe_allow_html=True,
    )
    a, b = st.columns(2)
    a.metric("Open", money(day["open"]))
    b.metric("Close", money(day["close"]))
    a.metric("High", money(day["high"]))
    b.metric("Low", money(day["low"]))
    a.metric("Open → close", f"{intraday:+.2f}")
    b.metric("Volume", f"{day['volume'] / 1e6:,.1f}M" if day["volume"] else "—")

# --- Tabs ------------------------------------------------------------------

news_tab, metrics_tab, insiders_tab, data_tab = st.tabs(
    ["📰 What moved the market", "📊 Key metrics", "🧑‍💼 Insider trades", "🗂️ Price data"]
)

with news_tab:
    if not api_key:
        st.info("Add your API key to see news.")
    else:
        company_news, company_err = load_news(api_key, ticker, selected_day)
        market_news, market_err = load_news(api_key, None, selected_day)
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
