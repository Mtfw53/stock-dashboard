"""Insider Cluster-Buy Radar page: live clusters + backtest vs. SPY."""

from datetime import date

import plotly.graph_objects as go
import streamlit as st

import edgar
import radar
import theme

st.set_page_config(page_title="Insider Radar", page_icon=":material/radar:", layout="wide")
theme.apply()
ACCENT = theme.ACCENT

st.title(":material/radar: Insider Cluster-Buy Radar")
st.caption("Flags companies where several insiders bought shares on the open market "
           "with their own money (Form 4 code P) within a short window. "
           "A learning project, not investment advice: past results don't predict future returns.")

with st.sidebar:
    st.subheader("Cluster rule")
    min_insiders = st.slider("Minimum different insiders", 2, 6, 3)
    window = st.slider("Window (days)", 7, 30, 14)
    min_value = st.number_input("Minimum total bought ($)", 0, 10_000_000, 250_000, step=50_000)
    include_funds = st.toggle(
        "Count 10% holders", False,
        help="Holders of 10%+ who aren't directors are mostly funds buying in private "
             "placements, not executives spending their own money.")
    st.subheader("Data")
    quarters = st.number_input("Quarters of history", 1, 40, 8)
    load_history = st.button("Load SEC history", width="stretch")
    check_now = st.button("Check for new filings now", width="stretch")

con = radar.connect()
try:
    if load_history:
        with st.status("Loading SEC bulk insider data...", expanded=True) as status:
            radar.backfill(con, quarters, progress=status.write)
            status.update(label="History loaded", state="complete")
    if check_now:
        with st.spinner("Reading EDGAR's latest Form 4 filings..."):
            added = radar.poll(con)
            fresh = radar.alert_new_clusters(con, edgar.secret("DISCORD_WEBHOOK_URL"))
        st.toast(f"{added} new purchases stored, {len(fresh)} new clusters.")
except edgar.SECError as err:
    st.error(str(err))

stored, last_trade = con.execute("SELECT COUNT(*), MAX(trade_date) FROM transactions").fetchone()
if not stored:
    st.info("No insider data yet. Click **Load SEC history** in the sidebar (about 20 seconds "
            "for 8 quarters). You need SEC_USER_AGENT in .streamlit/secrets.toml first.")
    st.stop()

found = radar.clusters(con, min_insiders, window, min_value, include_funds)
a, b, c = st.columns(3)
a.metric("Clusters found", f"{len(found):,}")
b.metric("With CEO or CFO buying", f"{int(found['ceo_cfo'].sum()) if len(found) else 0:,}")
c.metric("Purchases stored", f"{stored:,}", help=f"Latest trade date: {last_trade}")

# --- Latest clusters -----------------------------------------------------------

st.subheader("Latest clusters")
if found.empty:
    st.info("No clusters match this rule. Loosen it in the sidebar.")
    st.stop()

table = found.assign(names=found["names"].str.replace(",", ", "))
event = st.dataframe(
    table[["ticker", "signal_date", "start_date", "end_date", "insiders", "total_value",
           "ceo_cfo", "names"]],
    hide_index=True, width="stretch", height=320, on_select="rerun", selection_mode="single-row",
    column_config={
        "ticker": "Ticker",
        "signal_date": st.column_config.TextColumn("Public on", help="Filing date of the last trade"),
        "start_date": "First buy", "end_date": "Last buy",
        "insiders": st.column_config.NumberColumn("Insiders"),
        "total_value": st.column_config.NumberColumn("Total bought", format="dollar"),
        "ceo_cfo": st.column_config.CheckboxColumn("CEO/CFO"),
        "names": "Buyers",
    },
)
rows = event.selection.rows
if rows:
    pick = found.iloc[rows[0]]
    if st.button(f"Run the Bull vs. Bear debate on {pick['ticker']}", type="primary",
                 icon=":material/balance:"):
        st.session_state["debate_ticker"] = pick["ticker"]
        st.session_state["debate_context"] = (
            f"Insider cluster buy: {pick['insiders']} insiders bought ${pick['total_value']:,.0f} "
            f"of {pick['ticker']} on the open market between {pick['start_date']} and "
            f"{pick['end_date']}" + (", including the CEO or CFO." if pick["ceo_cfo"] else "."))
        st.switch_page("pages/2_Bull_vs_Bear.py")
else:
    st.caption("Select a row to debate that company.")

# --- Backtest ------------------------------------------------------------------

st.subheader("Backtest: did the stock beat SPY afterwards?")
st.caption("Bought at the first close after the filing became public, held 30/90/180 days, "
           "return minus SPY's over the same days.")


@st.cache_data(persist="disk", show_spinner="Downloading prices for every cluster (about a minute the first time)...")
def run_backtest(clusters, day):  # `day` refreshes the cache once a day
    return radar.backtest(clusters)


results = run_backtest(found[["ticker", "signal_date"]], date.today().isoformat())
cols = st.columns(len(radar.HORIZONS))
fig = go.Figure()
for col, h in zip(cols, radar.HORIZONS):
    excess = results[f"excess_{h}d"].dropna()
    if excess.empty:
        col.metric(f"{h} days", "—", help="No cluster is old enough yet.")
        continue
    col.metric(f"{h} days: median vs. SPY", f"{excess.median():+.1f}%",
               f"beat SPY {(excess > 0).mean():.0%} of {len(excess)}", delta_color="off",
               delta_arrow="off")
    fig.add_trace(go.Box(
        y=excess, x=[f"{h} days"] * len(excess), name=f"{h} days", boxpoints="all",
        jitter=0.4, pointpos=0, marker=dict(color=ACCENT, size=5, opacity=0.35),
        line=dict(color=ACCENT, width=2), fillcolor="rgba(41,98,255,0.14)",
        text=results.loc[excess.index, "ticker"], showlegend=False,
        hovertemplate="%{text}: %{y:+.1f}% vs. SPY<extra></extra>"))
if fig.data:
    every = results[[f"excess_{h}d" for h in radar.HORIZONS]].stack()
    low, high = every.quantile(0.02), every.quantile(0.98)
    low, high = min(low, 0), max(high, 0)
    pad = (high - low) * 0.05 or 1
    fig.add_hline(y=0, line_dash="dot", line_color=theme.MUTED)
    theme.style_chart(fig, 420)
    fig.update_xaxes(showspikes=False)
    fig.update_yaxes(title="Return minus SPY (%)", range=[low - pad, high + pad])
    st.plotly_chart(fig, width="stretch", config=theme.CHART_CONFIG)
    st.caption("Each dot is one cluster. The axis cuts off the most extreme 2% at each end; "
               "hover for the ticker. Many clusters are small caps, which SPY isn't a "
               "like-for-like benchmark for.")
    with st.expander("Backtest table"):
        st.dataframe(found.join(results.filter(regex=r"_\d+d$")).round(1), hide_index=True, width="stretch")
