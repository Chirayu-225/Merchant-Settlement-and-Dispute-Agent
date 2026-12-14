"""The IDs on the bank's notice must match the records they are about."""
import re

import db
from disputes import graph


def _rewrite(dispute_id, field, value):
    notice = db.one("SELECT notice_text FROM disputes WHERE dispute_id=?", (dispute_id,))["notice_text"]
    changed = re.sub(rf"^{field}:.*$", f"{field}: {value}", notice, count=1, flags=re.MULTILINE)
    assert changed != notice
    db.execute("UPDATE disputes SET notice_text=? WHERE dispute_id=?", (changed, dispute_id))


def _assert_inconsistent(words):
    state = graph.process_dispute("DSP-DEMO-1")
    assert state["decision"] == "escalate"
    check = next(c for c in state["checks"] if c["name"] == "records_consistent")
    assert check["passed"] is False and words in check["detail"]


def test_wrong_merchant_id_and_dispute_id_are_blocked(fresh_db):
    _rewrite("DSP-DEMO-1", "Merchant ID", "MID-9999")
    _rewrite("DSP-DEMO-1", "Dispute ID", "DSP-WRONG-1")
    _assert_inconsistent("MID-9999")


def test_wrong_merchant_id_alone_is_blocked(fresh_db):
    _rewrite("DSP-DEMO-1", "Merchant ID", "MID-9999")
    _assert_inconsistent("Notice merchant ID MID-9999")


def test_wrong_dispute_id_alone_is_blocked(fresh_db):
    _rewrite("DSP-DEMO-1", "Dispute ID", "DSP-WRONG-1")
    _assert_inconsistent("Notice dispute ID DSP-WRONG-1")


def test_order_that_belongs_to_another_merchant_is_blocked(fresh_db):
    notice = db.one("SELECT notice_text FROM disputes WHERE dispute_id='DSP-DEMO-1'")["notice_text"]
    order_id = re.search(r"^Order ID: (\S+)$", notice, re.MULTILINE).group(1)
    db.execute("UPDATE orders SET merchant_id='MID-9999' WHERE order_id=?", (order_id,))
    _assert_inconsistent("MID-9999")


def test_control_matching_ids_still_auto_submit(fresh_db):
    assert graph.process_dispute("DSP-DEMO-1")["decision"] == "auto_submit"
