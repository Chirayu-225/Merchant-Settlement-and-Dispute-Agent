"""Merchant Settlement and Dispute Agent.

Run:  streamlit run app.py

One inbox of cases. A case is a payout day with a problem, or a customer dispute. Each case has
one verdict, one picture and a drawer with everything else. The Trust page holds the results.
"""
import streamlit as st

import config
import db
import evaluate
import generate_data
import llm
import snapshot
from screens import common, inbox, trust

st.set_page_config(page_title="Merchant Settlement & Dispute Agent", page_icon="₹", layout="wide",
                   initial_sidebar_state="collapsed")
common.style()

if not db.exists():
    # A saved, still-true measurement opens instantly. If the code changed since it was saved,
    # it is ignored and everything is measured fresh below.
    if not snapshot.restore():
        generate_data.generate()
db.init_schema()

# Offline measurement is quick and needs no keys, so the app shows real numbers on first load.
# With keys set, evaluation calls an AI model, so it waits for a click.
if evaluate.last_stamp() is None and llm.provider_order()[0] == "offline":
    with st.spinner("First load: checking every payout day and dispute in the demo data..."):
        evaluate.run_all()

with st.sidebar:
    st.markdown("### Settings")
    dry_run = st.checkbox("Dry run", value=config.DRY_RUN,
                          help="On: the agent drafts dispute replies but never sends them.")
    use_cache = st.checkbox("Reuse saved AI answers", value=True,
                            help="Reuses answers from earlier runs so free-tier AI credits are not "
                                 "spent twice. Does nothing in offline mode.")
    if st.button("Reset demo data", width="stretch",
                 help="Rebuilds the made-up data and fills the results with the offline "
                      "stand-in. No AI model is called."):
        generate_data.generate()
        with st.spinner("Filling in results with the offline stand-in..."), llm.offline_only():
            evaluate.run_all()
        st.rerun()
    if st.button("Run evaluation", width="stretch",
                 help="Re-checks every payout day and dispute and updates the Trust page."):
        with st.spinner("Checking every payout day and dispute..."):
            evaluate.run_all(use_cache=use_cache)
        st.rerun()
    st.caption(f"AI model: {llm.provider_status()}  \n"
               f"Dispute amount limit: ₹{config.AMOUNT_LIMIT:,.0f}  \n"
               f"Deadline buffer: {config.DEADLINE_SLACK_HOURS:.0f} hours  \n"
               f"Demo clock: {db.now().strftime('%d %b %Y, %H:%M')}  \n"
               "All shops, payouts and disputes are made up. Paytm systems and support tickets "
               "are simulated.")

mode = "Offline mode" if llm.provider_order()[0] == "offline" else llm.provider_status()
common.html(f'<div class="topbar"><div class="name">Merchant Settlement &amp; Dispute Agent</div>'
            f'<div class="badge">{mode} · demo data</div></div>')

# With an AI model configured, say so when what is on screen did not come from it.
stamp = evaluate.last_stamp()
if llm.provider_order()[0] != "offline" and stamp and stamp.get("mode") == "offline":
    common.html('<div class="hint">Results from the offline stand-in, not an AI model. '
                'Press "Run evaluation" in the sidebar to check them with the AI.</div>')

if inbox.strip():
    trust.render(dry_run, use_cache)
else:
    inbox.render(dry_run, use_cache)
