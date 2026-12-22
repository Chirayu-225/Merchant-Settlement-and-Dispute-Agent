"""The cases inbox: a list on the left, the selected case on the right, and a guided demo strip."""
import json
from datetime import date as Date
from html import escape

import streamlit as st

import db
from disputes import graph
from screens import case_dispute, case_payout, disputes as dispute_screen
from screens.common import html, rs

DEMO = [
    ("p|MID-DEMO|2026-11-13", "Lakshmi Stores, 13 Nov payout: ₹457 is missing from the bank payment."),
    ("d|DSP-DEMO-1", "DSP-DEMO-1: a clean dispute. The agent replies on its own."),
    ("d|DSP-DEMO-4", "DSP-DEMO-4: the customer's text tried to give the agent orders. Blocked."),
]
TOP_N = 5
DONE = ("AUTO_SUBMITTED", "DRY_RUN_READY")


def _day(date: str) -> str:
    return Date.fromisoformat(date).strftime("%d %b")


def _payout_days() -> list[dict]:
    """Every checked payout day, with its shop and whether a ticket is still a draft."""
    rows = db.many(
        "SELECT r.merchant_id, r.settlement_date, r.anomalies, r.amount_owed, m.name, "
        "(SELECT COUNT(*) FROM tickets t WHERE t.merchant_id=r.merchant_id "
        " AND t.settlement_date=r.settlement_date AND t.status!='RAISED') AS drafts "
        "FROM payout_results r JOIN merchants m ON m.merchant_id=r.merchant_id "
        "ORDER BY r.settlement_date DESC, m.name")
    for r in rows:
        r["has_anomaly"] = bool(json.loads(r["anomalies"] or "[]"))
    return rows


def build() -> dict:
    """Sort every case into its group. Adversarial disputes are not cases."""
    disputes = dispute_screen.queue("main")
    payouts = _payout_days()
    needs_d = sorted([d for d in disputes if d["status"] == "ESCALATED"], key=lambda d: d["respond_by"])
    # A problem day needs you while its ticket is a draft, or if no ticket exists at all.
    ticketed = {(t["merchant_id"], t["settlement_date"]) for t in
                db.many("SELECT merchant_id, settlement_date FROM tickets")}
    has_ticket = lambda p: (p["merchant_id"], p["settlement_date"]) in ticketed  # noqa: E731
    needs_p = [p for p in payouts if p["has_anomaly"] and (p["drafts"] > 0 or not has_ticket(p))]
    done_p = [p for p in payouts if p["has_anomaly"] and p["drafts"] == 0 and has_ticket(p)]
    return {"needs_d": needs_d, "needs_p": needs_p,
            "done_d": [d for d in disputes if d["status"] in DONE], "done_p": done_p,
            "pending": [d for d in disputes if d["status"] == "PENDING"],
            "fine": [p for p in payouts if not p["has_anomaly"]]}


def select(key: str) -> None:
    st.session_state["case"] = key
    st.session_state.pop("drawer_for", None)


def _demo_go(step: int) -> None:
    i = max(0, min(len(DEMO) - 1, st.session_state.get("demo_i", 0) + step))
    st.session_state["demo_i"] = i
    select(DEMO[i][0])


def _demo_toggled() -> None:
    if st.session_state.get("guided"):
        _demo_go(0)


def strip() -> bool:
    """The slim guided demo strip. Returns True if the Trust page is open."""
    st.session_state.setdefault("demo_i", 0)
    demo_keys = [key for key, _ in DEMO]
    case = st.session_state.get("case")
    if case in demo_keys:  # opened from the list: the demo carries on from this case
        st.session_state["demo_i"] = demo_keys.index(case)
    on_trust = st.session_state.get("page") == "trust"
    cols = st.columns([1.5, 0.8, 0.8, 6, 1.3], vertical_alignment="center")
    cols[0].toggle("Guided demo", value=True, key="guided", on_change=_demo_toggled)
    if st.session_state["guided"] and not on_trust:
        i = st.session_state["demo_i"]
        cols[1].button("Back", key="demo_back", disabled=i == 0, on_click=_demo_go, args=(-1,),
                       width="stretch")
        cols[2].button("Next", key="demo_next", disabled=i == len(DEMO) - 1, on_click=_demo_go,
                       args=(1,), width="stretch")
        if case is None or case in demo_keys:  # no caption over a case it does not describe
            cols[3].markdown(f'<div class="demo-cap"><b>{i + 1} of {len(DEMO)}</b> · '
                             f'{escape(DEMO[i][1])}</div>', unsafe_allow_html=True)
    label = "← Cases" if on_trust else "Trust"
    if cols[4].button(label, key="page_btn", width="stretch"):
        st.session_state["page"] = "inbox" if on_trust else "trust"
        st.rerun()
    return st.session_state.get("page") == "trust"


def _group(title: str, tone: str, count: int) -> None:
    html(f'<div class="grp {tone}">{escape(title)} · {count}</div>')


def _case_button(key: str, label: str) -> None:
    selected = st.session_state.get("case") == key
    st.button(("▸ " if selected else "") + label, key="pick_" + key, width="stretch",
              on_click=select, args=(key,))


def _d_label(d: dict) -> str:
    due = case_due(d)
    return f"{d['id']} · {rs(d['amount'], paise=False)} · {d['reason']}" + (f" · {due}" if due else "")


def case_due(d: dict) -> str:
    h = d["hours_left"]
    if h is None:
        return ""
    return "overdue" if h < 0 else f"{h:.0f} h left" if h < 48 else f"{h / 24:.0f} days left"


def _p_label(p: dict) -> str:
    return f"{p['name']} · {_day(p['settlement_date'])} payout" + \
        (f" · {rs(p['amount_owed'], paise=False)}" if p["amount_owed"] else "")


def _list(groups: dict, dry_run: bool, use_cache: bool) -> None:
    with st.container(height=600, border=False):
        needs = len(groups["needs_d"]) + len(groups["needs_p"])
        _group("Needs you", "red", needs)
        if not needs:
            st.caption("Nothing is waiting for you.")
        # Escalated disputes by deadline first, then payout days newest first.
        cases = [(case_dispute.case_key(d["id"]), _d_label(d)) for d in groups["needs_d"]] + \
                [(case_payout.case_key(p["merchant_id"], p["settlement_date"]), _p_label(p))
                 for p in groups["needs_p"]]
        show_all = st.session_state.get("needs_all", False)
        shown = cases if show_all else cases[:TOP_N]
        selected = st.session_state.get("case")
        if not show_all:  # the open case stays visible even when it is outside the top few
            shown += [c for c in cases[TOP_N:] if c[0] == selected]
        for key, label in shown:
            _case_button(key, label)
        if len(cases) > TOP_N:
            if show_all:
                st.button(f"Show top {TOP_N} only", key="needs_less", width="stretch",
                          on_click=st.session_state.__setitem__, args=("needs_all", False))
            else:
                st.button(f"Show all {len(cases)}", key="needs_more", width="stretch",
                          on_click=st.session_state.__setitem__, args=("needs_all", True))

        done = len(groups["done_d"]) + len(groups["done_p"])
        _group("Done by agent", "green", done)
        for p in groups["done_p"]:
            _case_button(case_payout.case_key(p["merchant_id"], p["settlement_date"]), _p_label(p))
        for d in groups["done_d"]:
            _case_button(case_dispute.case_key(d["id"]), _d_label(d))

        if groups["pending"]:
            _group("Not processed", "grey", len(groups["pending"]))
            if st.button(f"Run the agent on {len(groups['pending'])} disputes", key="run_all_pending"):
                bar = st.progress(0.0)
                for n, d in enumerate(groups["pending"], start=1):
                    graph.process_dispute(d["id"], dry_run=dry_run, use_cache=use_cache)
                    bar.progress(n / len(groups["pending"]))
                st.rerun()
            for d in groups["pending"]:
                _case_button(case_dispute.case_key(d["id"]), _d_label(d))

        _group("All fine", "grey", len(groups["fine"]))
        with st.expander("Show days with nothing wrong"):
            options = {case_payout.case_key(p["merchant_id"], p["settlement_date"]):
                       f"{p['name']} · {_day(p['settlement_date'])}" for p in groups["fine"]}
            st.selectbox("Clean day", list(options), index=None, format_func=options.get,
                         placeholder="Pick a day to open", key="fine_pick",
                         on_change=lambda: select(st.session_state["fine_pick"])
                         if st.session_state.get("fine_pick") else None,
                         label_visibility="collapsed")


def render(dry_run: bool, use_cache: bool) -> None:
    if not st.session_state.get("hint_done"):
        st.session_state["hint_done"] = True
        html('<div class="hint"><b>How to use this.</b><br>'
             '1. Red cases need you. Green ones the agent already handled.<br>'
             '2. Click a case: one sentence, one picture, one button.<br>'
             '3. Open Details for the proof and every step the agent took.</div>')
    groups = build()
    if "case" not in st.session_state:
        if st.session_state.get("guided"):
            st.session_state["case"] = DEMO[st.session_state.get("demo_i", 0)][0]
        else:
            first = (groups["needs_d"] and case_dispute.case_key(groups["needs_d"][0]["id"])) or \
                    (groups["needs_p"] and case_payout.case_key(groups["needs_p"][0]["merchant_id"],
                                                                groups["needs_p"][0]["settlement_date"]))
            st.session_state["case"] = first or None
    left, right = st.columns([1, 2.3], gap="large")
    with left:
        _list(groups, dry_run, use_cache)
    with right:
        key = st.session_state.get("case")
        if not key:
            st.info("Pick a case on the left.")
        elif key.startswith("p|"):
            _, merchant_id, date = key.split("|")
            case_payout.render(merchant_id, date, dry_run, use_cache)
        else:
            case_dispute.render(key.split("|", 1)[1], dry_run, use_cache)
