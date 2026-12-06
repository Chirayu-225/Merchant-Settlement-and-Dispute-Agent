"""Small pieces shared by both kinds of case: the verdict block, the drawer switch and the
per-case audit steps. Colours mean one thing: red = needs action, green = done, grey = the rest."""
import json
from html import escape

import streamlit as st

import db
from screens.audit import STEP_NAMES
from screens.common import html


def verdict_block(tone: str, number: str, sentence: str) -> None:
    """One number and one sentence. tone is red, green or grey."""
    html(f'<div class="vd {tone}"><div class="num">{escape(number)}</div>'
         f'<div class="say">{escape(sentence)}</div></div>')


def drawer_open(case_key: str) -> bool:
    return st.session_state.get("drawer_for") == case_key


def open_drawer(case_key: str) -> None:
    st.session_state["drawer_for"] = case_key


def audit_steps(feature: str, ref: str) -> None:
    """This case's own audit steps, in order. No nested expanders: the drawer is one already."""
    entries = db.many("SELECT * FROM audit_log WHERE feature=? AND ref=? ORDER BY id", (feature, ref))
    if not entries:
        st.caption("No steps logged for this case yet.")
        return
    st.caption(f"{len(entries)} steps logged. All carry the demo clock, so only their order matters.")
    for n, entry in enumerate(entries, start=1):
        st.markdown(f"**{n}. {STEP_NAMES.get(entry['step'], entry['step'])}**")
        st.json(json.loads(entry["detail"]), expanded=False)


def drawer_label(label: str, case_key: str) -> str:
    """A button that opens the drawer changes its label by an invisible character, so the
    browser treats it as a new expander and honours expanded=True instead of its old state."""
    return label + ("​" if drawer_open(case_key) else "")
