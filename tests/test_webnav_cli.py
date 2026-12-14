"""`nm browse webnav` / `nm browse tree` — arg parsing + output (fake driver)."""
from __future__ import annotations

import contextlib
import io
from types import SimpleNamespace

import pytest

from nomorals.cmdline.commands.browse import _cmd_browse
from nomorals.cmdline.parser import _parser


def _args(task, *, proxy="", insecure=False, json=False):
    return SimpleNamespace(task=task, proxy=proxy, insecure=insecure,
                           json=json, session="", out="")


def _canned(**over):
    result = {"ok": True, "url": "https://example.com",
              "title": "Example Domain",
              "steps": [{"step": {"action": "observe"}, "ok": True,
                         "source": "ax", "node_count": 35,
                         "actionable_count": 2, "wall": "",
                         "text": "heading \"Example Domain\""}],
              "text": "webnav: https://example.com — Example Domain\n"
                      "  ✓ observe: 35 nodes, 2 actionable (source ax)"}
    result.update(over)
    return result


def test_browse_webnav_runs_steps_in_order(monkeypatch, capsys):
    import nomorals.tools.webnav as wv

    seen: dict = {}

    def fake_run(url, steps, **kwargs):
        seen["url"] = url
        seen["steps"] = steps
        seen.update(kwargs)
        return _canned()

    monkeypatch.setattr(wv, "webnav_run", fake_run)
    rc = _cmd_browse(_args(["webnav", "https://example.com",
                            "extract", "tables",
                            "find", "link", "Learn more"]), None)
    assert rc == 0
    assert seen["url"] == "https://example.com"
    assert [s["action"] for s in seen["steps"]] == ["extract", "find"]
    out = capsys.readouterr().out
    assert "Example Domain" in out
    assert "35 nodes" in out


def test_browse_webnav_defaults_to_observe(monkeypatch):
    import nomorals.tools.webnav as wv

    seen: dict = {}

    def fake_run(url, steps, **kwargs):
        seen["steps"] = steps
        return _canned()

    monkeypatch.setattr(wv, "webnav_run", fake_run)
    assert _cmd_browse(_args(["webnav", "https://example.com"]), None) == 0
    assert seen["steps"] == [{"action": "observe"}]


def test_browse_webnav_json_output(monkeypatch, capsys):
    import json

    import nomorals.tools.webnav as wv

    monkeypatch.setattr(wv, "webnav_run", lambda *a, **k: _canned())
    rc = _cmd_browse(_args(["webnav", "https://example.com"], json=True),
                     None)
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["url"] == "https://example.com"


def test_browse_webnav_passes_proxy_and_insecure(monkeypatch):
    import nomorals.tools.webnav as wv

    seen: dict = {}

    def fake_run(url, steps, **kwargs):
        seen.update(kwargs)
        return _canned()

    monkeypatch.setattr(wv, "webnav_run", fake_run)
    _cmd_browse(_args(["webnav", "https://example.com"],
                      proxy="http://127.0.0.1:18080", insecure=True), None)
    assert seen["proxy"] == "http://127.0.0.1:18080"
    assert seen["ignore_https_errors"] is True


def test_browse_tree_is_observe_only(monkeypatch):
    import nomorals.tools.webnav as wv

    seen: dict = {}

    def fake_run(url, steps, **kwargs):
        seen["steps"] = steps
        return _canned()

    monkeypatch.setattr(wv, "webnav_run", fake_run)
    assert _cmd_browse(_args(["tree", "https://example.com"]), None) == 0
    assert seen["steps"] == [{"action": "observe"}]


def test_browse_webnav_no_url_is_usage_error(capsys):
    rc = _cmd_browse(_args(["webnav"]), None)
    assert rc == 2
    assert "usage: nm browse webnav" in capsys.readouterr().err


def test_browse_webnav_failed_run_exits_1(monkeypatch, capsys):
    import nomorals.tools.webnav as wv

    monkeypatch.setattr(
        wv, "webnav_run",
        lambda *a, **k: {"ok": False, "url": "https://example.com",
                         "title": "", "steps": [],
                         "error": "the page never loaded",
                         "text": "webnav: https://example.com\n"
                                 "failed: the page never loaded"})
    rc = _cmd_browse(_args(["webnav", "https://example.com"]), None)
    assert rc == 1
    assert "the page never loaded" in capsys.readouterr().out


def test_browse_webnav_help_mentions_verbs():
    parser = _parser()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), pytest.raises(SystemExit):
        parser.parse_args(["browse", "--help"])
    text = buf.getvalue()
    assert "nm browse webnav <url>" in text
    assert "nm browse tree <url>" in text
    assert "--insecure" in text
