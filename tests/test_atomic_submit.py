"""A dispute can be really submitted only once, even when two runs arrive together."""
import threading
import time

import config
import db
from disputes import tools


def test_two_threads_submitting_together_record_one_submission(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "race.db")
    db.init_schema()
    real_now = db.now

    def slow_now():
        time.sleep(0.3)  # widens the gap between "already submitted?" and the write
        return real_now()

    monkeypatch.setattr(db, "now", slow_now)
    start = threading.Barrier(2)
    results = []

    def submit(text):
        start.wait()
        results.append(tools.submit_dispute_response("DSP-RACE", text, dry_run=False))

    threads = [threading.Thread(target=submit, args=(text,)) for text in ("first", "second")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(r["status"] for r in results) == ["ALREADY_SUBMITTED", "SUBMITTED"]
    assert len(db.many("SELECT * FROM submissions")) == 1


def test_control_a_dry_run_row_is_replaced_but_a_real_one_never(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "order.db")
    db.init_schema()

    def submit(text, dry_run):
        return tools.submit_dispute_response("DSP-1", text, dry_run)["status"]

    assert submit("draft", True) == "DRY_RUN_OK"
    assert submit("real", False) == "SUBMITTED"
    assert submit("later dry run", True) == "ALREADY_SUBMITTED"
    assert submit("later real", False) == "ALREADY_SUBMITTED"
    [row] = db.many("SELECT * FROM submissions")
    assert (row["response_text"], row["dry_run"]) == ("real", 0)
