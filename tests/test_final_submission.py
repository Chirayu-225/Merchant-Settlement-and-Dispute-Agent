"""Once a reply has really been sent, AUTO_SUBMITTED is final. A dry run is still free to re-run."""
import config
import db
from disputes import graph, llm_steps, tools
from test_app import _all_html, _fresh_app, _open

CASE = "DSP-DEMO-1"


def _status():
    return db.one("SELECT status FROM disputes WHERE dispute_id=?", (CASE,))["status"]


def _submission():
    return db.one("SELECT * FROM submissions WHERE dispute_id=?", (CASE,))


def _escalations():
    return db.many("SELECT * FROM escalations WHERE dispute_id=?", (CASE,))


def _result():
    return db.one("SELECT * FROM dispute_results WHERE dispute_id=?", (CASE,))


def test_a_sent_dispute_is_not_run_again(fresh_db, monkeypatch):
    graph.process_dispute(CASE, dry_run=False)
    sent, stored = _submission(), _result()
    monkeypatch.setattr(config, "AMOUNT_LIMIT", 100.0)  # a check would now fail

    for dry_run in (False, True):
        state = graph.process_dispute(CASE, dry_run=dry_run)
        assert state["decision"] == "auto_submit"
        assert state["outcome"]["status"] == "ALREADY_SUBMITTED"
        assert state["draft"]["response_text"] == sent["response_text"]

    assert _status() == "AUTO_SUBMITTED"
    assert _submission() == sent and _result() == stored
    assert _escalations() == []


def test_a_run_already_under_way_cannot_escalate_a_sent_dispute(fresh_db):
    """Another run sends the reply after this one has passed the check at the start."""
    class SentMeanwhile:
        draft = staticmethod(llm_steps.draft)

        @staticmethod
        def assess(parsed, bundle, checklist, contradictions, use_cache=True):
            tools.submit_dispute_response(CASE, "sent by the other run", dry_run=False)
            db.execute("UPDATE disputes SET status='AUTO_SUBMITTED' WHERE dispute_id=?", (CASE,))
            assessment, meta = llm_steps.assess(parsed, bundle, checklist, contradictions, use_cache)
            return {**assessment, "veto": True}, meta

    state = graph.process_dispute(CASE, dry_run=False, steps=SentMeanwhile)
    assert state["decision"] == "auto_submit"
    assert _status() == "AUTO_SUBMITTED"
    assert _escalations() == []
    assert _submission()["response_text"] == "sent by the other run"
    assert _result() is None or _result()["decision"] == "auto_submit"


def test_control_a_dry_run_dispute_can_still_be_run_again(fresh_db, monkeypatch):
    graph.process_dispute(CASE, dry_run=True)
    assert _status() == "DRY_RUN_READY"
    monkeypatch.setattr(config, "AMOUNT_LIMIT", 100.0)

    state = graph.process_dispute(CASE, dry_run=True)

    assert state["decision"] == "escalate" and _status() == "ESCALATED"
    assert len(_escalations()) == 1 and _submission() is None


def test_the_screen_does_not_offer_to_run_a_sent_dispute(tmp_path, monkeypatch):
    """Even with no stored result, as when a run stopped right after sending."""
    at = _fresh_app(tmp_path, monkeypatch).run()
    db.execute("DELETE FROM dispute_results WHERE dispute_id=?", (CASE,))
    db.execute("DELETE FROM submissions WHERE dispute_id=?", (CASE,))
    tools.submit_dispute_response(CASE, "Sent for real.", dry_run=False)
    db.execute("UPDATE disputes SET status='AUTO_SUBMITTED' WHERE dispute_id=?", (CASE,))

    at = _open(at, f"d|{CASE}")

    assert not at.exception
    assert "Run the agent" not in [b.label for b in at.button]
    text = _all_html(at)
    assert "The reply was sent." in text
    assert "Not processed yet" not in text and "nothing was really sent" not in text
