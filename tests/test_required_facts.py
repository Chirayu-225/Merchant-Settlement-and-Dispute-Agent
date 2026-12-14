"""The facts a reply must contain are fixed in code per reason code. A model may add to them,
never leave one out."""
import pytest

import config
import db
from disputes import graph, llm_steps, rules, tools, verify

def _failed(state):
    return [check["name"] for check in state["checks"] if check["passed"] is False]


def _case(reason):
    """A main-suite case of this reason that the agent closes on its own."""
    for row in db.many("SELECT dispute_id, notice_text FROM disputes WHERE suite='main' AND "
                       "scenario='clean' ORDER BY dispute_id DESC"):
        if f"Reason Code: {reason}\n" in row["notice_text"]:
            bundle = tools.collect_evidence(rules.parse_notice(row["notice_text"]))
            if graph.process_dispute(row["dispute_id"])["decision"] == "auto_submit":
                db.execute("DELETE FROM submissions WHERE dispute_id=?", (row["dispute_id"],))
                return row["dispute_id"], bundle
    raise AssertionError(f"no clean {reason} case")


def _choosing(pick):
    """A model stand-in that chooses its own claims; code writes the reply from them."""
    class Steps:
        assess = staticmethod(llm_steps.assess)

        @staticmethod
        def draft(parsed, bundle, feedback=None, use_cache=True):
            full, meta = llm_steps.draft(parsed, bundle, None, use_cache)
            claims = pick(full["claims"], bundle)
            return {"response_text": " ".join(verify.compose(claims, bundle)), "claims": claims}, meta
    return Steps


def _record(claim, bundle):
    ids = {bundle["order"]["order_id"]: "order", bundle["payment"]["txn_id"]: "payment"}
    if bundle["delivery"]:
        ids[bundle["delivery"]["delivery_id"]] = "delivery"
    return ids.get(claim["record_id"], "earlier order")


def _assert_blocked_after_one_retry(dispute_id, steps):
    state = graph.process_dispute(dispute_id, steps=steps)
    assert state["decision"] == "escalate"
    assert _failed(state) == ["citations_valid"]
    assert state["draft_attempts"] == config.MAX_DRAFT_RETRIES + 1 == 2
    assert db.one("SELECT * FROM submissions WHERE dispute_id=?", (dispute_id,)) is None


@pytest.mark.parametrize("reason", ["GNR", "UNAUTH"])
def test_a_draft_with_only_the_amount_claim_escalates(fresh_db, reason):
    dispute_id, _ = _case(reason)
    _assert_blocked_after_one_retry(
        dispute_id, _choosing(lambda claims, _: [c for c in claims if c["field"] == "amount"]))


@pytest.mark.parametrize("reason, record, field", [
    ("GNR", "order", "amount"),
    ("GNR", "payment", "status"),
    ("GNR", "delivery", "status"),
    ("GNR", "delivery", "delivered_at"),
    ("GNR", "delivery", "proof_type"),
    ("UNAUTH", "order", "amount"),
    ("UNAUTH", "payment", "status"),
    ("UNAUTH", "payment", "auth_method"),
    ("UNAUTH", "payment", "auth_verified"),
    ("UNAUTH", "earlier order", "device_id"),
])
def test_leaving_out_any_one_required_fact_escalates(fresh_db, reason, record, field):
    dispute_id, _ = _case(reason)

    def drop(claims, bundle):
        kept = [c for c in claims if (_record(c, bundle), c["field"]) != (record, field)]
        assert len(kept) == len(claims) - 1
        return kept

    _assert_blocked_after_one_retry(dispute_id, _choosing(drop))


@pytest.mark.parametrize("reason", ["GNR", "UNAUTH"])
def test_a_complete_draft_with_an_extra_fact_is_sent(fresh_db, reason):
    dispute_id, _ = _case(reason)

    def add(claims, bundle):
        order = bundle["order"]
        return claims + [{"record_id": order["order_id"], "field": "item", "value": order["item"]}]

    state = graph.process_dispute(dispute_id, steps=_choosing(add))
    assert state["decision"] == "auto_submit", state["verify_problems"]
    assert "shows item:" in state["draft"]["response_text"]


def test_the_retry_is_told_what_is_missing_and_can_recover(fresh_db):
    seen = []

    class SecondTime:
        assess = staticmethod(llm_steps.assess)

        @staticmethod
        def draft(parsed, bundle, feedback=None, use_cache=True):
            seen.append(feedback)
            full, meta = llm_steps.draft(parsed, bundle, None, use_cache)
            claims = full["claims"] if feedback else full["claims"][:1]
            return {"response_text": " ".join(verify.compose(claims, bundle)), "claims": claims}, meta

    state = graph.process_dispute("DSP-DEMO-1", steps=SecondTime)
    assert state["decision"] == "auto_submit" and state["draft_attempts"] == 2
    assert any("delivery proof type" in problem for problem in seen[1])
