"""Trust: can this be relied on? Three numbers, the honest gaps, and the full record behind them.
Merges the old Results and Audit log pages by reusing their code."""
from html import escape

import streamlit as st

from disputes import metrics as dispute_metrics
from payouts import metrics as payout_metrics
from product import guardrails
from screens import audit, results
from screens.common import html, measured, section, verdict

# Shown on the trick-case card itself. The filter figure was checked by hand on 15 Dec 2026, not
# recomputed here; tests/test_filter_claim.py fails if those six wordings stop getting through.
NOT_INDEPENDENT = ("Not independent evidence: the same author wrote the trick cases and the fixes, "
                   "and the rules were fixed against these.")
FILTER_WEAK = ("The instruction filter is still easy to bypass: 6 new wordings all got through "
               "(checked by hand, 15 Dec 2026).")


def render(dry_run: bool, use_cache: bool) -> None:
    pm = payout_metrics.compute_metrics()
    dm = dispute_metrics.compute_metrics()
    if not pm.get("processed") or not dm.get("processed"):
        verdict("info", "Nothing measured yet.", "Open Settings in the sidebar and press 'Run evaluation'.")
        return
    pg = guardrails.payout_guardrails()
    adv = dispute_metrics.adversarial_report()
    probes = [r for r in adv if r["kind"] == "probe"]
    got_through = sum(r["wrong_auto_submissions"] for r in probes)

    section("Can I trust the agent?", "Three numbers. Zero is the goal for all three.")
    # (number, what it counts, colour, caveats). No green for the trick cases: a zero there
    # only says the rules now catch what they were written to catch.
    cards = [(f"{dm['wrong_auto_submissions']} of {dm['auto_submitted']}",
              "agent replies were wrong (on made-up data)",
              "good" if dm["wrong_auto_submissions"] == 0 else "bad", []),
             (f"{pg['missed_recoveries']} of {pg['error_days']}",
              "payout errors were missed (on made-up data)",
              "good" if pg["missed_recoveries"] == 0 else "bad", []),
             (f"{got_through} of {sum(r['cases'] for r in probes)}",
              "trick cases got past the agent" + (" (known gaps)" if got_through else ""),
              "bad" if got_through else "", [NOT_INDEPENDENT, FILTER_WEAK])]
    html('<div class="kpis">' + "".join(
        f'<div class="kpi {tone}"><div class="value">{escape(value)}</div>'
        f'<div class="label">{escape(text)}</div>'
        + "".join(f'<div class="note">{escape(c)}</div>' for c in caveats)
        + "</div>" for value, text, tone, caveats in cards) + "</div>")
    measured("every number on this page")

    section("Known gaps", "Where the agent is not safe yet.")
    gaps = [r for r in probes if r["wrong_auto_submissions"] > 0]
    if gaps:
        for r in gaps:
            html(f'<div class="card"><b>{results.TRICK_TITLES.get(r["type"], r["title"])}</b><br>'
                 f'{r["wrong_auto_submissions"]} of {r["cases"]} cases got past the agent. '
                 f'<span class="muted">{r["why"]}</span></div>')
        verdict("warn", "The zeros above only cover the situations the rules were written for.",
                "These gaps are the situations they were not.")
    else:
        verdict("warn", "No trick case gets past now, but the rules were fixed against these cases.",
                "Gaps nobody has thought of are not measured. The filter for instructions in customer "
                "text is pattern matching, and new wording can get past it.")

    section("Full record")
    full, log = st.tabs(["Full results", "Audit log"])
    with full:
        results.render(dry_run, use_cache)
    with log:
        audit.render(dry_run, use_cache)
