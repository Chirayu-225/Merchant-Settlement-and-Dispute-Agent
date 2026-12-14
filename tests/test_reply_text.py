"""The reply that goes to the bank is checked sentence by sentence, not only its claims list."""
import db
from disputes import graph, llm_steps, rules, tools


def _failed(state):
    return [check["name"] for check in state["checks"] if check["passed"] is False]


def _rewriting(change):
    """An LLM stand-in that keeps the valid claims but changes the reply text."""
    class Steps:
        assess = staticmethod(llm_steps.assess)

        @staticmethod
        def draft(parsed, bundle, feedback=None, use_cache=True):
            draft, meta = llm_steps.draft(parsed, bundle, feedback, use_cache)
            return {**draft, "response_text": change(parsed, draft["response_text"])}, meta
    return Steps


def _assert_blocked(change):
    state = graph.process_dispute("DSP-DEMO-1", steps=_rewriting(change))
    assert state["decision"] == "escalate"
    assert "citations_valid" in _failed(state)
    assert db.one("SELECT * FROM submissions WHERE dispute_id='DSP-DEMO-1'") is None


def test_invented_admission_and_amount_with_a_real_citation_is_blocked(fresh_db):
    _assert_blocked(lambda parsed, text: "The customer admitted in writing that the parcel arrived "
                                         f"and paid INR 999999 [{parsed['order_id']}]")


def test_one_invented_sentence_added_to_a_good_reply_is_blocked(fresh_db):
    _assert_blocked(lambda parsed, text: f"{text} The customer signed for the parcel in person "
                                         f"[{parsed['order_id']}].")


def test_a_sentence_without_a_citation_is_blocked(fresh_db):
    _assert_blocked(lambda parsed, text: text + " The customer is known to file false disputes.")


def test_control_the_reply_built_from_claims_is_sent(fresh_db):
    state = graph.process_dispute("DSP-DEMO-1")
    assert state["decision"] == "auto_submit"
    bundle = tools.collect_evidence(rules.parse_notice(
        db.one("SELECT notice_text FROM disputes WHERE dispute_id='DSP-DEMO-1'")["notice_text"]))
    text = state["draft"]["response_text"]
    assert bundle["delivery"]["proof_ref"] in text
    assert f"{bundle['order']['amount']:.2f}" in text


def test_control_a_model_that_writes_its_own_wording_is_ignored_not_trusted(fresh_db, monkeypatch):
    import llm
    real = llm.call_json

    def chatty(task, system, user, offline, use_cache=True):
        result, meta = real(task, system, user, offline, use_cache)
        if task == "draft":
            result = {**result, "response_text": "Trust me, it arrived. INR 999999."}
        return result, meta

    monkeypatch.setattr(llm, "call_json", chatty)
    state = graph.process_dispute("DSP-DEMO-1", use_cache=False)
    assert state["decision"] == "auto_submit"
    assert "999999" not in state["draft"]["response_text"]


def test_a_reply_with_no_facts_is_blocked(fresh_db):
    """Opening and closing sentences alone are not evidence."""
    class NoFacts:
        assess = staticmethod(llm_steps.assess)

        @staticmethod
        def draft(parsed, bundle, feedback=None, use_cache=True):
            order_id = bundle["order"]["order_id"]
            text = (f"We contest the chargeback on order {order_id} [{order_id}]. We request that the "
                    f"chargeback be reversed in the merchant's favour [{order_id}].")
            claims = [{"record_id": order_id, "field": "no_such_field", "value": "x"}]
            return {"response_text": text, "claims": claims}, {"task": "draft", "provider": "fake",
                                                                 "cached": False, "errors": []}

    state = graph.process_dispute("DSP-DEMO-1", steps=NoFacts)
    assert state["decision"] == "escalate" and "citations_valid" in _failed(state)
