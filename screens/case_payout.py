"""A payout day as a case: one verdict, one money bridge, everything else in the drawer."""
import json
from datetime import date as Date
from html import escape

import streamlit as st

import config
import db
from payouts import pipeline, tickets
from product import events
from screens import case_common
from screens.common import (assumption, html, measured, needs_testing, pill, rs)

SAYS = {"missing_bank_credit": "is missing from your bank payment.",
        "short_bank_credit": "is missing from your bank payment.",
        "settlement_failed": "was never paid out to your bank.",
        "gross_mismatch": "of your sales is missing from the settlement.",
        "net_mismatch": "is missing from your settlement.",
        "fee_overcharge": "too much was taken in fees and tax.",
        "duplicate_refund": "was refunded to customers twice."}


def case_key(merchant_id: str, date: str) -> str:
    return f"p|{merchant_id}|{date}"


def _bridge(b: dict, owed: float, pending: bool, resolved: bool) -> str:
    """Sales -> deductions -> should reach bank -> reached bank, with the gap in red."""
    gross = b["gross_sales"] or 1.0
    expected = b["expected_net"]
    pct = lambda v: max(0.0, min(100.0, v / gross * 100))  # noqa: E731

    def row(label, amount_text, left, width, bar="", cls="", tip=""):
        width = max(width, 1.2) if width > 0 else 0
        return (f'<div class="brow {cls}" title="{escape(tip)}"><div>{escape(label)}</div>'
                f'<div class="track"><div class="bar {bar}" style="left:{left:.2f}%;width:{width:.2f}%">'
                f'</div></div><div class="amt">{amount_text}</div></div>')

    rows = [row("Sales", rs(b["gross_sales"]), 0, 100, "dark", tip=f"{b['txn_count']} payments")]
    left = 100.0
    for item in b["deductions"]:
        if item["amount"] > 0:
            width = pct(item["amount"])
            left -= width
            rows.append(row(item["label"], "−" + rs(item["amount"]), left, width,
                            tip=", ".join(item["record_ids"][:4])))
    rows.append(row("Should reach your bank", rs(expected), 0, pct(expected), "dark", "total"))
    if pending:
        rows.append(row("Reached your bank", "On its way", 0, 0))
    else:
        rows.append(row("Reached your bank", rs(b["received"]), 0, pct(b["received"]), "dark"))
    if owed > 0:
        tone = "green" if resolved else "red"
        rows.append(row("Gap", rs(owed), pct(max(expected - owed, 0)), pct(owed), tone, f"gap {tone}"))
    return f'<div class="bridge">{"".join(rows)}</div>'


def _thumbs(merchant_id: str, date: str) -> None:
    """A small thumbs up/down in the corner. A thumbs down asks why, so the answer points at a fix."""
    key = f"fb_{merchant_id}_{date}"
    if st.session_state.get(key + "_done"):
        st.caption("Thanks, recorded.")
        return
    up, down = st.columns(2)
    if up.button("", icon=":material/thumb_up:", key=key + "_yes", help="This explanation made sense"):
        events.record_feedback(merchant_id, date, True)
        st.session_state[key + "_done"] = True
        st.rerun()
    with down.popover("", icon=":material/thumb_down:", help="This explanation did not make sense"):
        reason = st.radio("What was the problem?", list(events.FEEDBACK_REASONS),
                          format_func=events.FEEDBACK_REASONS.get, key=key + "_reason")
        if st.button("Send", key=key + "_send"):
            events.record_feedback(merchant_id, date, False, reason)
            st.session_state[key + "_done"] = True
            st.rerun()


def _drawer(result: dict, b: dict, found: list, handoffs: list, merchant_id: str, date: str,
            dry_run: bool, use_cache: bool, key: str) -> None:
    with st.expander(case_common.drawer_label("Details: records, explanation and audit steps", key),
                     expanded=case_common.drawer_open(key)):
        st.markdown("**Explanation**")
        source = result["explanation_source"].replace("cache:", "")
        who = {"offline": "Written by a fixed template (no AI key set).",
               "template_fallback": "Fixed template. The AI's text failed the number check."}.get(
                   source, f"Written by {source}. Every number was checked against the records.")
        st.write(result["explanation"])
        st.caption(who)

        st.markdown("**Records**")
        if found:
            for a in found:
                st.write(f"{a['label']}. {a['detail']}  \nRecords: {', '.join(a['record_ids'])}")
        else:
            st.caption("No errors were found in this day's records.")
        for item in handoffs:
            word = "Agent replied" if item["status"] in ("AUTO_SUBMITTED", "DRY_RUN_READY") else "Needs a person"
            html(f'<div class="tagline">{pill(word, "grey")} Chargeback {escape(item["chargeback_id"])} · '
                 f'{rs(item["amount"])} → dispute {escape(item["dispute_id"])}. '
                 f'{escape(item["what_happened"])}</div>')
        for ticket in db.many("SELECT * FROM tickets WHERE merchant_id=? AND settlement_date=? "
                              "ORDER BY ticket_id", (merchant_id, date)):
            st.caption(f"Ticket {ticket['ticket_id']} ({ticket['status'].lower()}): {ticket['summary']}")

        st.markdown("**Audit steps for this day**")
        case_common.audit_steps("payout", f"{merchant_id}|{date}")

        st.markdown("**How sure are these figures?**")
        measured("figures for this day, from synthetic records")
        assumption("Fee rates (UPI 0%, card 1.8%, wallet 1.5%, GST 18%) are demo values, "
                   "not Paytm pricing. Source: product/assumptions.py.")
        needs_testing("Explanations in Hindi and Tamil are not offered until a native speaker has "
                      "checked them.")
        if st.button("Check this day again", key=f"recheck_{key}"):
            events.log_event("why_clicked", "merchant", merchant_id, date)
            with st.spinner("Checking the day's records..."):
                pipeline.run(merchant_id, date, "English", use_cache, dry_run=dry_run)
            st.rerun()


def render(merchant_id: str, date: str, dry_run: bool, use_cache: bool) -> None:
    key = case_key(merchant_id, date)
    shop = db.one("SELECT name FROM merchants WHERE merchant_id=?", (merchant_id,))["name"]
    day = Date.fromisoformat(date).strftime("%a %d %b %Y")
    seen = st.session_state.setdefault("seen_days", set())
    if (merchant_id, date) not in seen:
        seen.add((merchant_id, date))
        events.log_event("payout_viewed", "merchant", merchant_id, date)

    result = db.one("SELECT * FROM payout_results WHERE merchant_id=? AND settlement_date=?",
                    (merchant_id, date))
    head, thumbs = st.columns([8, 1.6], vertical_alignment="center")
    head.markdown(f'<div class="case-head">Payout · {escape(shop)} · {day}</div>', unsafe_allow_html=True)
    if not result:
        case_common.verdict_block("grey", "–", "This day has not been checked yet.")
        if st.button("Check this day", type="primary", key=f"check_{key}"):
            events.log_event("why_clicked", "merchant", merchant_id, date)
            with st.spinner("Checking the day's records..."):
                pipeline.run(merchant_id, date, "English", use_cache, dry_run=dry_run)
            st.rerun()
        return
    with thumbs:
        _thumbs(merchant_id, date)

    b = json.loads(result["breakdown"])
    found = json.loads(result["anomalies"])
    handoffs = json.loads(result["handoffs"] or "[]")
    pending = (b["settlement"] or {}).get("status") == "PENDING"
    owed = result["amount_owed"] or 0.0
    drafts = db.many("SELECT * FROM tickets WHERE merchant_id=? AND settlement_date=? AND status!='RAISED' "
                     "ORDER BY ticket_id", (merchant_id, date))
    resolved = bool(found) and not drafts

    # Layer 1: one sentence, one number, one button.
    if found and not resolved:
        say = SAYS.get(found[0]["type"], "may be owed to you.") if len(found) == 1 else \
            f"may be owed to you ({len(found)} problems found)."
        if owed <= 0:
            say = "is owed, but the settlement does not match the records."
        case_common.verdict_block("red", rs(owed), say)
        if st.button("Raise ticket", type="primary", key=f"raise_{key}"):
            for ticket in drafts:
                tickets.raise_ticket(ticket["ticket_id"])
                events.log_event("ticket_raised", "merchant", merchant_id, date,
                                 {"ticket_id": ticket["ticket_id"], "anomaly_type": ticket["anomaly_type"],
                                  "amount": ticket["amount"]})
            st.rerun()
    elif resolved:
        case_common.verdict_block("green", rs(owed), "Ticket raised. Support has the records.")
    elif pending:
        case_common.verdict_block("grey", rs(b["expected_net"]), "Not settled yet. Nothing is wrong. "
                                  "This is on its way to your bank.")
    elif abs(b["expected_net"] - b["received"]) > config.TOLERANCE:
        case_common.verdict_block("grey", rs(b["received"]), "reached your bank, which does not "
                                  "match the records. Open Details and ask support.")
    else:
        deducted = sum(d["amount"] for d in b["deductions"] if d["amount"] > 0)
        case_common.verdict_block("grey", rs(deducted), "was deducted from your sales, all of it "
                                  "accounted for. Nothing is wrong.")

    # Layer 2: one picture.
    html(_bridge(b, owed, pending, resolved))

    # Layer 3: the drawer.
    _drawer(result, b, found, handoffs, merchant_id, date, dry_run, use_cache, key)
