"""JobForge bridge: /jobforge primary, /jobs intent delegation,
meaning-label buttons, external host preferred when JOBFORGE_URL
is set, embedded rung otherwise (test_jobforge_embedded_desk),
honest unavailable with JOBFORGE_EMBED=off. No network."""
import io
import json
import urllib.error

from nomorals.social.chat import control
from nomorals.social.chat.jobforge_bridge import (
    call_bridge, is_bridge_intent, render_reply, split_profile)


def _opener(payload, capture):
    def open_fn(req, timeout=None):
        capture["url"] = req.full_url
        capture["body"] = json.loads(req.data.decode())
        capture["auth"] = req.headers.get("Authorization")
        return io.BytesIO(json.dumps(payload).encode())
    return open_fn


def test_registered_personal_with_help_everywhere():
    assert "jobforge" in control.CONTROL_COMMANDS
    assert control.command_scope("jobforge") == "personal"
    assert "jobforge" in control.COMMAND_DETAILS
    grouped = [c for _g, cmds in control._HELP_GROUPS for c in cmds]
    listed = [c for _g, cmds in control.LIST_GROUPS for c in cmds]
    assert grouped.count("jobforge") == 1
    assert listed.count("jobforge") == 1


def test_intents_delegate_board_forms_do_not():
    for tail in ("search accountant", "list", "draft 3", "onboard",
                 "answer Ada Lovelace", "skip", "digest"):
        assert is_bridge_intent(tail), tail
    for tail in ("", "cancel abc123", "collect abc123", "all", "abc123"):
        assert not is_bridge_intent(tail), tail


def test_profile_split():
    assert split_profile("profile=partner list", {}) == ("partner", "list")
    assert split_profile("list", {}) == ("owner", "list")
    assert split_profile("list", {"JOBFORGE_PROFILE": "partner"}) == (
        "partner", "list")


def test_bridge_call_shape_and_meaning_labels():
    cap = {}
    out = call_bridge("profile=partner search accountant",
                      env={"JOBFORGE_URL": "http://127.0.0.1:8765"},
                      opener=_opener({
                          "text": "[94] Accountant @ Bakery (Ibadan)",
                          "buttons": [
                              {"label": "Draft application",
                               "payload": "/jobs draft 3"},
                              {"label": "Save it",
                               "payload": "/jobs save 3"},
                              {"label": "Evil", "payload": "/quit"}],
                          "profile": "partner", "intent": "list"}, cap))
    assert cap["url"] == "http://127.0.0.1:8765/bridge"
    assert cap["body"] == {"text": "/jobs search accountant",
                           "profile": "partner", "platform": "telegram"}
    assert "Accountant @ Bakery" in out
    assert "• Draft application: `/jobs draft 3`" in out
    assert "• Save it: `/jobs save 3`" in out
    assert "/quit" not in out


def test_host_down_honest_unavailable():
    def boom(req, timeout=None):
        raise urllib.error.URLError("Connection refused")
    out = call_bridge("list", env={"JOBFORGE_URL": "http://127.0.0.1:9",
                                   "JOBFORGE_EMBED": "off"},
                      opener=boom)
    assert "host not running" in out
    assert "nothing was faked" in out
    assert "python -m jobforge.jobsearch serve" in out
    assert "bare `/jobs`" in out


def test_401_names_token_wall():
    def denied(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, None)
    out = call_bridge("list", env={"JOBFORGE_URL": "http://127.0.0.1:8765",
                                   "JOBFORGE_EMBED": "off"},
                      opener=denied)
    assert "JOBFORGE_API_TOKEN" in out


def test_render_reply_buttons_only_bridge_payloads():
    out = render_reply({"text": "hi", "buttons": [
        {"label": "My top matches", "payload": "/jobs list"}]})
    assert out == "hi\n\n• My top matches: `/jobs list`"
