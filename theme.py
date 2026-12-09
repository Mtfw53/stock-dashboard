"""Shared look for every page: glass cards, tabular numbers, TradingView-style charts."""

import streamlit as st

UP, DOWN, ACCENT, AMBER = "#26a69a", "#ef5350", "#2962ff", "#f7a600"
MUTED, GRID, CARD = "#8b93a7", "rgba(139,147,167,0.10)", "#151a24"

CSS = """
<style>
  [data-testid="stApp"] {
    background:
      radial-gradient(1100px 520px at 15% -12%, rgba(41,98,255,0.13), transparent 60%),
      radial-gradient(900px 480px at 100% 0%, rgba(38,166,154,0.07), transparent 55%),
      #0b0e14;
  }
  .block-container {padding-top: 2.2rem; max-width: 1600px;}
  h1 {letter-spacing: -0.03em; font-weight: 700 !important;}
  h2, h3, h4 {letter-spacing: -0.02em;}

  /* Glass cards: metrics and charts */
  [data-testid="stMetric"], [data-testid="stPlotlyChart"] {
    background: linear-gradient(180deg, rgba(255,255,255,0.045), rgba(255,255,255,0.012));
    border: 1px solid rgba(255,255,255,0.07);
    border-radius: 16px;
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.06), 0 10px 30px rgba(0,0,0,0.28);
    backdrop-filter: blur(14px);
    transition: border-color .2s ease, transform .2s ease, box-shadow .2s ease;
  }
  [data-testid="stMetric"] {padding: 14px 16px;}
  [data-testid="stMetric"]:hover {
    border-color: rgba(41,98,255,0.45); transform: translateY(-1px);
    box-shadow: inset 0 1px 0 rgba(255,255,255,0.08), 0 14px 34px rgba(41,98,255,0.12);
  }
  [data-testid="stPlotlyChart"] {padding: 8px 6px 2px;}
  /* Rows of cards wrap on narrow windows instead of cutting numbers off */
  [data-testid="stHorizontalBlock"]:has([data-testid="stMetric"]) {flex-wrap: wrap;}
  [data-testid="stHorizontalBlock"]:has([data-testid="stMetric"]) > [data-testid="stColumn"] {min-width: 120px;}
  @media (max-width: 1280px) {  /* too narrow for one line: wrap long values instead of "..." */
    [data-testid="stMetricValue"] *, [data-testid="stMetricDelta"] * {
      white-space: normal !important; text-overflow: clip !important; overflow: visible !important;}
  }
  h2.day-move {margin: 0; padding: 0; font-size: clamp(1.35rem, 2.1vw, 2.1rem) !important; line-height: 1.2;}
  [data-testid="stMetricLabel"] {color: #8b93a7; font-size: .8rem; font-weight: 500;}
  [data-testid="stMetricValue"] {font-size: clamp(1.1rem, 1.45vw, 1.6rem);
    font-weight: 600; letter-spacing: -0.02em; font-variant-numeric: tabular-nums;}

  /* Tabs: TradingView-style underline */
  [data-baseweb="tab-list"] {gap: 4px;}
  [data-baseweb="tab"] {border-radius: 10px 10px 0 0; padding: 8px 14px;
    transition: background .15s ease, color .15s ease;}
  [data-baseweb="tab"]:hover {background: rgba(41,98,255,0.08);}
  [data-baseweb="tab-highlight"] {background: #2962ff; height: 2px;}

  /* Buttons */
  .stButton button, .stDownloadButton button {transition: all .18s ease; font-weight: 500;}
  .stButton button[kind="primary"] {
    background: linear-gradient(180deg, #3d73ff, #2962ff); border: 0;
    box-shadow: 0 6px 20px rgba(41,98,255,0.35), inset 0 1px 0 rgba(255,255,255,0.25);
  }
  .stButton button:hover {transform: translateY(-1px);}

  /* Text helpers used by the pages */
  .company-sub {color: #8b93a7; margin-top: -0.6rem; font-size: 0.95rem;}
  .news-item {padding: 12px 12px; margin: 0 -12px; border-radius: 10px;
    border-bottom: 1px solid rgba(139,147,167,0.12); transition: background .15s ease;}
  .news-item:hover {background: rgba(255,255,255,0.03);}
  .news-item a {text-decoration: none; font-weight: 600; color: #e6e9ef;}
  .news-item a:hover {color: #5b8cff;}
  .news-meta {color: #8b93a7; font-size: 0.8rem;}
  .move-up {color: #26a69a; font-variant-numeric: tabular-nums;}
  .move-down {color: #ef5350; font-variant-numeric: tabular-nums;}

  @media (prefers-reduced-motion: reduce) {
    * {transition: none !important; transform: none !important;}
  }
</style>
"""


def apply():
    st.markdown(CSS, unsafe_allow_html=True)


def style_chart(fig, height):
    """Dark, borderless, crosshair hover: the TradingView feel."""
    axis = dict(gridcolor=GRID, zeroline=False, showline=False, tickfont=dict(color=MUTED),
                showspikes=True, spikemode="across", spikesnap="cursor",
                spikedash="dot", spikecolor=MUTED, spikethickness=1)
    fig.update_layout(
        template="plotly_dark", height=height, margin=dict(l=8, r=8, t=8, b=8),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, sans-serif", color="#c3c8d4", size=12),
        hoverlabel=dict(bgcolor="#1e2430", bordercolor="#2f3647",
                        font=dict(family="Inter, sans-serif", color="#e6e9ef")),
    )
    fig.update_xaxes(**axis)
    fig.update_yaxes(**axis)
    return fig


CHART_CONFIG = {"displaylogo": False, "scrollZoom": True,
                "modeBarButtonsToRemove": ["lasso2d", "select2d"]}
