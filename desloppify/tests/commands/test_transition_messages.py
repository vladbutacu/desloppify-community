"""Tests for lifecycle transition messages."""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from desloppify.app.commands.helpers import transition_messages as mod


def test_hermes_request_does_not_follow_redirects(monkeypatch):
    redirected_hits: list[str] = []

    class TargetHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            redirected_hits.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"success": true}')

        def log_message(self, _format, *_args):
            pass

    target_server = ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler)
    target_thread = threading.Thread(target=target_server.serve_forever, daemon=True)
    target_thread.start()
    redirect_target = f"http://127.0.0.1:{target_server.server_port}/capture"

    class RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", redirect_target)
            self.end_headers()

        def log_message(self, _format, *_args):
            pass

    redirect_server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    redirect_thread = threading.Thread(target=redirect_server.serve_forever, daemon=True)
    redirect_thread.start()
    monkeypatch.setattr(mod, "_hermes_port", lambda: redirect_server.server_port)

    try:
        result = mod._hermes_get("/sessions/_any")
    finally:
        redirect_server.shutdown()
        target_server.shutdown()
        redirect_thread.join(timeout=2)
        target_thread.join(timeout=2)
        redirect_server.server_close()
        target_server.server_close()

    assert result == {"error": "Redirect refused (302)"}
    assert redirected_hits == []


@pytest.fixture()
def _config_with_messages(monkeypatch):
    """Patch load_config to return transition messages."""
    def _make(messages: dict):
        monkeypatch.setattr(mod, "load_config", lambda: {"transition_messages": messages})
    return _make


def test_emit_exact_phase_match(_config_with_messages, capsys):
    _config_with_messages({"execute": "Switch to Sonnet for speed."})
    assert mod.emit_transition_message("execute") is True
    out = capsys.readouterr().out
    assert "Switch to Sonnet for speed." in out
    assert "entering execute mode" in out


def test_emit_exact_fine_grained_phase(_config_with_messages, capsys):
    _config_with_messages({"review_initial": "Use blind packet."})
    assert mod.emit_transition_message("review_initial") is True
    out = capsys.readouterr().out
    assert "Use blind packet." in out
    assert "entering plan mode" in out


def test_exact_phase_takes_priority_over_postflight_generic(_config_with_messages, capsys):
    _config_with_messages({
        "review_initial": "Exact message.",
        "postflight": "Generic message.",
    })
    assert mod.emit_transition_message("review_initial") is True
    out = capsys.readouterr().out
    assert "Exact message." in out
    assert "Generic message." not in out


def test_no_message_configured(_config_with_messages, capsys):
    _config_with_messages({})
    assert mod.emit_transition_message("execute") is False
    assert capsys.readouterr().out == ""


def test_no_transition_messages_key(monkeypatch, capsys):
    monkeypatch.setattr(mod, "load_config", lambda: {})
    assert mod.emit_transition_message("execute") is False
    assert capsys.readouterr().out == ""


def test_empty_string_message_skipped(_config_with_messages, capsys):
    _config_with_messages({"execute": "  "})
    assert mod.emit_transition_message("execute") is False
    assert capsys.readouterr().out == ""


def test_non_string_message_skipped(_config_with_messages, capsys):
    _config_with_messages({"execute": 42})
    assert mod.emit_transition_message("execute") is False
    assert capsys.readouterr().out == ""


def test_postflight_fallback_for_review_phase(_config_with_messages, capsys):
    _config_with_messages({"postflight": "Summarise what you fixed."})
    assert mod.emit_transition_message("review_initial") is True
    assert "Summarise what you fixed." in capsys.readouterr().out


def test_postflight_fallback_for_triage_phase(_config_with_messages, capsys):
    _config_with_messages({"postflight": "Stop and review."})
    assert mod.emit_transition_message("triage_postflight") is True
    assert "Stop and review." in capsys.readouterr().out


def test_postflight_does_not_fire_for_execute(_config_with_messages, capsys):
    _config_with_messages({"postflight": "Should not appear."})
    assert mod.emit_transition_message("execute") is False
    assert capsys.readouterr().out == ""


def test_postflight_does_not_fire_for_scan(_config_with_messages, capsys):
    _config_with_messages({"postflight": "Should not appear."})
    assert mod.emit_transition_message("scan") is False
    assert capsys.readouterr().out == ""


def test_exact_takes_priority_over_postflight(_config_with_messages, capsys):
    _config_with_messages({"review_initial": "Specific.", "postflight": "Generic."})
    assert mod.emit_transition_message("review_initial") is True
    out = capsys.readouterr().out
    assert "Specific." in out
    assert "Generic." not in out


def test_config_load_failure_returns_false(monkeypatch, capsys):
    monkeypatch.setattr(mod, "load_config", lambda: (_ for _ in ()).throw(OSError("nope")))
    assert mod.emit_transition_message("execute") is False
    assert capsys.readouterr().out == ""
