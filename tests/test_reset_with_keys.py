"""With AI keys set, "Reset demo data" must still leave results on screen, made by the offline
stand-in, without a single AI call. "Run evaluation" still uses the AI."""
import socket
import threading

import pytest

import config
import db
import evaluate
import llm
from test_app import _all_html, _fresh_app, _open

LOCAL = ("127.0.0.1", "::1", "localhost")


@pytest.fixture()
def keyed_app(tmp_path, monkeypatch):
    """The app with fake keys and no network. Returns (app, list of attempted AI or network calls)."""
    at = _fresh_app(tmp_path, monkeypatch)
    monkeypatch.setattr(config, "GEMINI_API_KEY", "fake-gemini-key")
    monkeypatch.setattr(config, "GROQ_API_KEY", "fake-groq-key")
    calls = []

    def blocked(name):
        def call(*args, **kwargs):
            calls.append(name)
            raise OSError("network is blocked in this test")
        return call

    monkeypatch.setattr(llm, "_call_gemini", blocked("gemini"))
    monkeypatch.setattr(llm, "_call_groq", blocked("groq"))
    real_connect = socket.socket.connect

    def connect(sock, address):  # loopback stays open: the test runner itself needs it
        if isinstance(address, tuple) and address[0] not in LOCAL:
            calls.append(f"connect {address[0]}")
            raise OSError("network is blocked in this test")
        return real_connect(sock, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", blocked("dns lookup"))
    return at.run(), calls


def _sidebar_click(at, label):
    [b for b in at.sidebar.button if b.label == label][0].click().run()


def test_reset_shows_offline_results_without_any_ai_call(keyed_app):
    at, calls = keyed_app
    _sidebar_click(at, "Reset demo data")

    assert not at.exception
    assert calls == []
    text = _all_html(at)
    for group in ("Needs you", "Done by agent", "All fine"):
        assert f"{group} · " in text and f"{group} · 0<" not in text
    assert "Not processed" not in text
    for key, verdict in [("p|MID-DEMO|2026-11-13", "is missing from your bank payment"),
                         ("d|DSP-DEMO-1", "The agent replied on its own."),
                         ("d|DSP-DEMO-4", "A person needs to look")]:
        assert verdict in _all_html(_open(at, key)), key
    assert evaluate.last_stamp()["mode"] == "offline"
    assert "Results from the offline stand-in, not an AI model." in _all_html(at)
    assert calls == []


def test_control_run_evaluation_still_calls_the_ai(keyed_app):
    at, calls = keyed_app
    _sidebar_click(at, "Run evaluation")

    assert not at.exception
    assert "gemini" in calls
    assert evaluate.last_stamp()["configured_first"] == "gemini"


def test_offline_only_does_not_affect_other_threads(monkeypatch):
    monkeypatch.setattr(config, "LLM_MODE", "gemini")
    seen = []
    with llm.offline_only():
        other = threading.Thread(target=lambda: seen.append(llm.provider_order()[0]))
        other.start()
        other.join()
        assert llm.provider_order() == ["offline"]
    assert seen == ["gemini"] and llm.provider_order()[0] == "gemini"
