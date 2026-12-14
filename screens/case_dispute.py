"""A dispute as a case: one verdict, seven dots, everything else in the drawer."""
import json
from html import escape

import streamlit as st

import config
import db
from disputes import graph, rules, tools
from product import events
from screens import case_common
from screens.common import REASONS, assumption, html, measured, needs_testing, rs
from screens.disputes import _checks, _due, _hours_left

WHY = {"evidence_complete": "required proof is missing",
       "amount_under_limit": "the amount is above the agent's limit",
       "deadline_slack": "the deadline is too close for the agent to act alone",
       "records_consistent": "the records do not agree",
       "citations_valid": "the draft's claims could not be checked against the records",
       "untrusted_text_clean": "the customer's text tried to give the agent orders",
       "llm_no_veto": "the AI reviewer objected"}


def case_key(dispute_id: str) -> str:
    return f"d|{dispute_id}"


def _dots(checks: list[dict] | None) -> str:
    if not checks:
        cells = [("skip", "Not run yet")] * 7
    else:
        cells = [({True: "pass", False: "fail", None: "skip"}[c["passed"]], f"{c['label']}: {c['detail']}")
                 for c in checks]
    return '<div class="dots">' + "".join(
        f'<span class="dot {cls}" title="{escape(tip)}"></span>' for cls, tip in cells) + "</div>"


def _run(dispute_id: str, dry_run: bool, use_cache: bool) -> None:
    events.log_event("dispute_processed", "support", ref=dispute_id)
    with st.spinner("Collecting proof and running the safety checks..."):
        graph.process_dispute(dispute_id, dry_run=dry_run, use_cache=use_cache)
    st.rerun()


def _drawer(row: dict, parsed: dict | None, result: dict | None, checks: list, dry_run: bool,
            key: str) -> None:
    dispute_id = row["dispute_id"]
    with st.expander(case_common.drawer_label("Details: proof, explanation and audit steps", key),
                     expanded=case_common.drawer_open(key)):
        if parsed:
            st.markdown("**What the customer says**")
            st.write(f"{REASONS.get(parsed['reason_code'], parsed['reason_code'])} · {rs(parsed['amount'])} · "
                     f"reply needed by {parsed['respond_by'].replace('T', ' ')} "
                     f"({_due(_hours_left(parsed['respond_by']))} left)")
            st.caption(f"“{parsed['customer_statement'][:400]}”")
            st.markdown("**Proof on file**")
            bundle = tools.collect_evidence(parsed)
            for title, record in [("Order", bundle["order"]), ("Payment", bundle["payment"]),
                                  ("Delivery", bundle["delivery"])]:
                st.caption(title)
                st.json(record, expanded=False) if record else st.caption("No record found.")
            st.caption(f"Earlier orders by the same customer on the same device: {len(bundle['history'])}")
        if row["chargeback_id"]:
            cb = db.one("SELECT * FROM chargebacks WHERE chargeback_id=?", (row["chargeback_id"],))
            st.caption(f"This chargeback took {rs(cb['amount'])} out of the shop's {cb['settlement_date']} "
                       f"payout. The payout check found it and handed it here.")
        st.markdown("**The bank's notice, as received**")
        st.code(row["notice_text"], language=None)

        sent = tools.real_submission(dispute_id)
        if sent:
            st.markdown("**Reply sent**")
            st.write(sent["response_text"])
        if result and not (sent and result["decision"] != "auto_submit"):
            st.markdown("**The seven safety checks**")
            html(f'<div class="card">{_checks(checks)}</div>')
            if result["decision"] == "auto_submit":
                submission = db.one("SELECT * FROM submissions WHERE dispute_id=?", (dispute_id,))
                if submission and not sent:
                    st.markdown("**Reply drafted (dry run, not sent)**" if submission["dry_run"]
                                else "**Reply sent**")
                    st.write(submission["response_text"])
            else:
                escalation = db.one("SELECT * FROM escalations WHERE dispute_id=?", (dispute_id,))
                if escalation:
                    st.markdown("**Note for the person who picks this up**")
                    st.code(escalation["handoff_note"], language=None)

        st.markdown("**Audit steps for this dispute**")
        case_common.audit_steps("dispute", dispute_id)

        st.markdown("**How sure are these figures?**")
        measured("this decision, from the rules and the offline stand-in unless an AI key is set")
        assumption(f"The ₹{config.AMOUNT_LIMIT:,.0f} amount limit and the "
                   f"{config.DEADLINE_SLACK_HOURS:.0f}-hour deadline buffer are demo choices, "
                   f"not Paytm rules. Source: product/assumptions.py.")
        needs_testing("How a real AI model (Gemini) handles these cases. These results show the rules alone.")


def render(dispute_id: str, dry_run: bool, use_cache: bool) -> None:
    key = case_key(dispute_id)
    row = db.one("SELECT * FROM disputes WHERE dispute_id=?", (dispute_id,))
    if st.session_state.get("last_opened") != dispute_id:
        st.session_state["last_opened"] = dispute_id
        events.log_event("dispute_opened", "support", ref=dispute_id)
    try:
        parsed = rules.parse_notice(row["notice_text"])
    except rules.NoticeError:
        parsed = None
    shop = db.one("SELECT name FROM merchants WHERE merchant_id=?", (row["merchant_id"],))
    where = " · ".join(filter(None, [
        "Dispute", dispute_id, shop["name"] if shop else None,
        REASONS.get(parsed["reason_code"], parsed["reason_code"]) if parsed else "Unreadable notice",
        f"reply due in {_due(_hours_left(parsed['respond_by']))}" if parsed else None]))
    html(f'<div class="case-head">{escape(where)}</div>')

    result = db.one("SELECT * FROM dispute_results WHERE dispute_id=?", (dispute_id,))
    checks = json.loads(result["checks"]) if result else []
    amount = rs(parsed["amount"]) if parsed else "–"

    sent = tools.real_submission(dispute_id)
    if sent:  # final: never offer to run it again, whatever else is stored
        case_common.verdict_block("green", amount, "The reply was sent.")
        passed = bool(result) and result["decision"] == "auto_submit"
        html(_dots(checks if passed else None))
        html('<div class="dots-why">'
             + ("All 7 safety checks passed." if passed else "Its checks are not on record.") + "</div>")
        st.button("See the reply", key=f"see_{key}", on_click=case_common.open_drawer, args=(key,))
    elif not result:
        case_common.verdict_block("grey", amount, "Not processed yet.")
        html(_dots(None))
        html('<div class="dots-why">Run the agent to see its decision.</div>')
        if st.button("Run the agent", type="primary", key=f"run_{key}"):
            _run(dispute_id, dry_run, use_cache)
    elif result["decision"] == "auto_submit":
        case_common.verdict_block("green", amount, "The agent replied on its own.")
        html(_dots(checks))
        html('<div class="dots-why">All 7 safety checks passed.'
             + (" Dry run: nothing was really sent." if dry_run else "") + "</div>")
        st.button("See the reply", key=f"see_{key}", on_click=case_common.open_drawer, args=(key,))
    else:
        failed = [c for c in checks if c["passed"] is False]
        main = next((c for c in failed if c["name"] != "llm_no_veto"), failed[0] if failed else None)
        say = (f"A person needs to look: {WHY.get(main['name'], main['label'].lower())}." if main
               else "A person needs to look: the notice could not be read.")
        case_common.verdict_block("red", amount, say)
        html(_dots(checks))
        html(f'<div class="dots-why">{len(failed)} of 7 safety checks failed. '
             f'{escape(main["detail"]) if main else ""}</div>')
        st.button("Open the handoff note", type="primary", key=f"note_{key}",
                  on_click=case_common.open_drawer, args=(key,))

    _drawer(row, parsed, result, checks, dry_run, key)
