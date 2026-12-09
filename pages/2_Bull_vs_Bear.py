"""Bull vs. Bear page: two AI agents debate a 10-K, a judge picks the winner."""

import html

import anthropic
import pandas as pd
import streamlit as st

import debate
import edgar
import theme

st.set_page_config(page_title="Bull vs. Bear", page_icon=":material/balance:", layout="wide")
theme.apply()
st.markdown("""<style>
  .unverified {color:#ef5350; font-weight:700; text-decoration: underline dotted;}
  .verified {color:#26a69a;}
  .argument {line-height:1.6;}
</style>""", unsafe_allow_html=True)

st.title(":material/balance: Bull vs. Bear")
st.caption("Two AI agents argue for and against the stock using only the company's latest "
           "10-K and its reported financials. A judge scores evidence quality, not opinion. "
           "Not investment advice.")

ticker = st.text_input("Ticker", st.session_state.get("debate_ticker", "AAPL")).strip().upper()
context = (st.session_state.get("debate_context", "")
           if ticker == st.session_state.get("debate_ticker") else "")
if context:
    st.info(context)
billing = ("your claude.ai plan, through Claude Code (no API key needed)"
           if debate.uses_subscription() else "your Anthropic API key")
st.caption(f"Model: `{debate.MODEL}` (set DEBATE_MODEL in secrets.toml) · "
           f"5 Claude calls per debate, using {billing}.")

debates = st.session_state.setdefault("debates", {})
key = (ticker, context, debate.MODEL)
if ticker and st.button("Run debate", type="primary"):
    with st.status(f"Debating {ticker}...", expanded=True) as status:
        try:
            debates[key] = debate.run(ticker, context, progress=status.write)
            status.update(label="Debate finished", state="complete", expanded=False)
        except edgar.SECError as err:
            status.update(label="SEC data problem", state="error")
            st.error(str(err))
        except anthropic.AuthenticationError:
            status.update(label="No Claude access", state="error")
            st.error("Claude rejected the credentials. Add ANTHROPIC_API_KEY to "
                     ".streamlit/secrets.toml, or run `ant auth login`.")
        except (anthropic.APIError, RuntimeError) as err:
            status.update(label="Claude request failed", state="error")
            st.error(f"Claude request failed: {err}")
        except TypeError as err:  # the SDK raises this when it finds no credentials at all
            if "api_key" not in str(err) and "auth" not in str(err).lower():
                raise
            status.update(label="No Claude access", state="error")
            st.error("Couldn't find Claude Code or an API key. Install Claude Code "
                     "(it uses your claude.ai plan), or add ANTHROPIC_API_KEY to "
                     ".streamlit/secrets.toml.")

result = debates.get(key)
if not result:
    st.stop()


def highlight(text, checks):
    """Escape the model's text and colour each $/% figure by its fact-check."""
    out, pos = [], 0
    for c in checks:
        out.append(html.escape(text[pos:c["start"]]))
        css = "verified" if c["verified"] else "unverified"
        tip = "Found in the evidence" if c["verified"] else "NOT found in the 10-K or XBRL data"
        out.append(f"<span class='{css}' title='{tip}'>{html.escape(c['text'])}</span>")
        pos = c["end"]
    out.append(html.escape(text[pos:]))
    # &#36; stops Streamlit from reading "$...$" as a maths formula.
    return "".join(out).replace("$", "&#36;")


# --- Verdict -------------------------------------------------------------------

v = result["verdict"]
label = {"bull": ":green[:material/trending_up: Bull wins]", "bear": ":red[:material/trending_down: Bear wins]",
         "draw": ":material/balance: Draw"}[v["winner"]]
with st.container(border=True):
    left, right = st.columns([1, 3])
    left.markdown(f"## {label}")
    left.progress(min(max(v["confidence"], 0), 100) / 100, text=f"Confidence {v['confidence']}/100")
    right.markdown(f"**Why:** {html.escape(v['reasoning']).replace('$', '&#36;')}",
                   unsafe_allow_html=True)
    b1, b2 = right.columns(2)
    b1.markdown(f"**Strongest bull point**  \n{html.escape(v['strongest_bull_point']).replace('$', '&#36;')}",
                unsafe_allow_html=True)
    b2.markdown(f"**Strongest bear point**  \n{html.escape(v['strongest_bear_point']).replace('$', '&#36;')}",
                unsafe_allow_html=True)
    if v["unsupported_claims"]:
        with right.expander(f"Unsupported claims ({len(v['unsupported_claims'])})"):
            for claim in v["unsupported_claims"]:
                st.markdown("- " + html.escape(claim).replace("$", "&#36;"), unsafe_allow_html=True)

# --- Arguments -----------------------------------------------------------------

flagged = sum(not c["verified"] for side in result["checks"].values() for part in side for c in part)
checked = sum(len(part) for side in result["checks"].values() for part in side)
st.caption(f"Fact-check: {checked - flagged} of {checked} dollar and percent figures were found "
           "in the evidence (green). Red figures were not, so treat them as unsupported.")

for col, side, title in zip(st.columns(2), ("bull", "bear"), (":green[:material/trending_up:] Bull case", ":red[:material/trending_down:] Bear case")):
    with col:
        st.subheader(title)
        for label, text, checks in zip(("Opening", "Rebuttal"), result["rounds"][side],
                                       result["checks"][side]):
            st.markdown(f"**{label}**")
            st.markdown(f"<div class='argument'>\n\n{highlight(text, checks)}\n\n</div>",
                        unsafe_allow_html=True)

# --- Sources -------------------------------------------------------------------

ev = result["evidence"]
with st.expander("Sources: everything the agents were allowed to use"):
    st.markdown(f"**{ev['name']}**: [Form 10-K filed {ev['filing']['date']}]({ev['filing']['url']})")
    if ev["financials"]:
        st.dataframe(pd.DataFrame(ev["financials"]).map(lambda x: x / 1e9).round(2),
                     width="stretch")
        st.caption("XBRL financials in $ billions, by fiscal year end.")
    for k, val in {**ev["market"], **ev["derived"]}.items():
        st.markdown(f"- {k}: **{val}**".replace("$", "&#36;"), unsafe_allow_html=True)
    for title, body in ev["sections"].items():
        st.text_area(title, body[:debate.SECTION_CHARS] or "(not found in this filing)",
                     height=250, disabled=True)
