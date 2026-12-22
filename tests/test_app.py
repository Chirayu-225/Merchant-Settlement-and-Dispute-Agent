"""The app boots from a fresh folder with no keys, opens on the cases inbox, and the main journeys work."""
from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def _fresh_app(tmp_path, monkeypatch):
    for key in ("GEMINI_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LLM_MODE", "auto")
    monkeypatch.setenv("DB_PATH", str(tmp_path / "boot.db"))
    import config
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    monkeypatch.setattr(config, "GROQ_API_KEY", "")
    monkeypatch.setattr(config, "LLM_MODE", "auto")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "boot.db")
    return AppTest.from_file(APP, default_timeout=300)


def _all_html(at) -> str:
    return " ".join(e.proto.body for e in at.get("html"))


def _open(at, key):
    """Open a case, as a click on the inbox list would."""
    at.session_state["case"] = key
    return at.run()


def _trust(at):
    at.session_state["page"] = "trust"
    return at.run()


def test_no_keys_boot_shows_inbox_and_all_three_labels(tmp_path, monkeypatch):
    at = _fresh_app(tmp_path, monkeypatch).run()
    assert not at.exception
    assert len(at.tabs) == 0  # the four tabs are gone
    text = _all_html(at)
    assert "Needs you" in text and "Done by agent" in text and "All fine" in text
    # The three figure labels now live in the case drawer.
    assert "MEASURED" in text and "offline stand-in" in text
    assert "ASSUMPTION" in text and "NEEDS TESTING" in text
    assert "gemini" not in text.split("MEASURED", 1)[1][:80].lower()


def test_developer_settings_stay_in_the_sidebar(tmp_path, monkeypatch):
    at = _fresh_app(tmp_path, monkeypatch).run()
    assert [c.label for c in at.sidebar.checkbox] == ["Dry run", "Reuse saved AI answers"]
    assert {b.label for b in at.sidebar.button} == {"Reset demo data", "Run evaluation"}


def test_payout_journey_feedback_and_ticket(tmp_path, monkeypatch):
    at = _fresh_app(tmp_path, monkeypatch).run()
    import db
    # Guided demo opens on the Lakshmi Stores 13 Nov payout (Rs 457 missing).
    assert at.session_state["case"] == "p|MID-DEMO|2026-11-13"
    assert "is missing from your bank payment" in _all_html(at)
    assert 'class="bridge"' in _all_html(at)
    [b for b in at.button if b.key == "fb_MID-DEMO_2026-11-13_yes"][0].click().run()
    [b for b in at.button if b.label == "Raise ticket"][0].click().run()
    assert not at.exception
    assert db.one("SELECT COUNT(*) AS n FROM feedback")["n"] == 1
    assert db.one("SELECT COUNT(*) AS n FROM events WHERE event='ticket_raised'")["n"] == 1
    assert "Ticket raised" in _all_html(at)


def test_thumbs_down_records_a_reason(tmp_path, monkeypatch):
    at = _fresh_app(tmp_path, monkeypatch).run()
    import db
    [b for b in at.button if b.key == "fb_MID-DEMO_2026-11-13_send"][0].click().run()
    assert not at.exception
    row = db.one("SELECT helpful, reason FROM feedback")
    assert row["helpful"] == 0 and row["reason"] == "number_looks_wrong"


def test_pending_day_does_not_look_like_lost_money(tmp_path, monkeypatch):
    at = _fresh_app(tmp_path, monkeypatch).run()
    import db
    day = db.one("SELECT settlement_date FROM settlements WHERE merchant_id='MID-DEMO' "
                 "AND status='PENDING'")
    if day:
        _open(at, f"p|MID-DEMO|{day['settlement_date']}")
        assert "Not settled yet. Nothing is wrong." in _all_html(at)


def test_dispute_case_shows_seven_dots_and_seven_checks_in_words(tmp_path, monkeypatch):
    at = _fresh_app(tmp_path, monkeypatch).run()
    _open(at, "d|DSP-DEMO-1")
    assert not at.exception
    text = _all_html(at)
    assert "The agent replied on its own." in text
    assert text.count('class="dot ') == 7
    assert "Goods not received" in text or "Unauthorised payment" in text
    assert "GNR</td>" not in text
    assert text.count('class="check"') >= 7
    _open(at, "d|DSP-DEMO-4")
    assert "A person needs to look" in _all_html(at)


def test_guided_demo_steps_through_three_cases(tmp_path, monkeypatch):
    at = _fresh_app(tmp_path, monkeypatch).run()
    [b for b in at.button if b.key == "demo_next"][0].click().run()
    assert at.session_state["case"] == "d|DSP-DEMO-1"
    [b for b in at.button if b.key == "demo_next"][0].click().run()
    assert at.session_state["case"] == "d|DSP-DEMO-4"
    assert [b for b in at.button if b.key == "demo_next"][0].disabled
    assert not at.exception


def test_trust_page_reports_trick_cases_per_type(tmp_path, monkeypatch):
    at = _trust(_fresh_app(tmp_path, monkeypatch).run())
    assert not at.exception
    frames = [d.value for d in at.dataframe]
    trick = next(f for f in frames if "Situation" in f.columns)
    assert len(trick) == 8 and set(trick["Type"]) == {"Gap", "Control"}


def test_trust_page_has_the_audit_log(tmp_path, monkeypatch):
    at = _trust(_fresh_app(tmp_path, monkeypatch).run())
    assert "steps logged" in " ".join(c.value for c in at.caption)


def _pick_buttons(at):
    return [b for b in at.button if b.key and b.key.startswith("pick_") and "|" in b.key]


def test_needs_you_shows_top_five_then_all(tmp_path, monkeypatch):
    at = _fresh_app(tmp_path, monkeypatch).run()
    needs = lambda: [b for b in _pick_buttons(at) if b.key.startswith(("pick_d|", "pick_p|"))]  # noqa: E731
    more = [b for b in at.button if b.key == "needs_more"][0]
    assert "Show all" in more.label
    # Demo case 1 (a payout day) is outside the top 5, so it is kept visible as a sixth row.
    assert len([b for b in needs() if b.key != "pick_p|MID-DEMO|2026-11-13"]) >= 5
    top = len(needs())
    more.click().run()
    assert len(needs()) > top
    assert any(b.key == "needs_less" for b in at.button)


def _force_a_gap(monkeypatch):
    """The real trick cases are all caught now, so make one slip to test how a gap is shown."""
    from disputes import metrics
    real = metrics.adversarial_report

    def with_gap():
        report = real()
        report[0] = {**report[0], "wrong_auto_submissions": 1}
        return report
    monkeypatch.setattr(metrics, "adversarial_report", with_gap)


def test_trust_headline_numbers_say_what_they_mean(tmp_path, monkeypatch):
    _force_a_gap(monkeypatch)
    at = _trust(_fresh_app(tmp_path, monkeypatch).run())
    text = _all_html(at)
    assert "agent replies were wrong (on made-up data)" in text
    assert "trick cases got past the agent (known gaps)" in text
    assert 'class="kpi bad"' in text


def test_trust_page_with_no_gaps_is_green_and_does_not_overclaim(tmp_path, monkeypatch):
    at = _trust(_fresh_app(tmp_path, monkeypatch).run())
    text = _all_html(at)
    assert "the rules were fixed against these" in text and "(known gaps)" not in text
    assert 'class="kpi bad"' not in text
    assert "Gaps nobody has thought of are not measured." in text


def test_demo_caption_shows_only_on_a_demo_case(tmp_path, monkeypatch):
    at = _fresh_app(tmp_path, monkeypatch).run()
    caption = lambda: " ".join(m.value for m in at.markdown if 'class="demo-cap"' in m.value)  # noqa: E731
    for _ in range(2):
        [b for b in at.button if b.key == "demo_next"][0].click().run()
    assert "3 of 3" in caption()
    [b for b in _pick_buttons(at) if b.key != "pick_d|DSP-DEMO-4"][0].click().run()
    assert caption() == ""
    at = _open(at, "d|DSP-DEMO-1")  # back on a demo case: its own caption, not the last one
    assert "2 of 3" in caption()


def test_trick_case_note_says_expectations_were_updated(tmp_path, monkeypatch):
    at = _trust(_fresh_app(tmp_path, monkeypatch).run())
    assert "before the first run and updated on 15 December after the rules were fixed" in _all_html(at)
