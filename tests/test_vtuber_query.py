"""Wave 209: vtuber parity composition."""
from __future__ import annotations

import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.show import reset_shows
from nomorals.media.vtuber import reset_all as reset_vtuber
from nomorals.media.vtuber.act import Act
from nomorals.media.vtuber.character import Character
from nomorals.media.vtuber.errors import VtuberError
from nomorals.tools.vtuber import (
    VTUBER_QUERY_ACTIONS, format_vtuber_query, register,
    vtuber_is_write, vtuber_query)


@pytest.fixture(autouse=True)
def _clean_all(monkeypatch):
    monkeypatch.setenv("NM_VTUBER_SAY_TTS", "off")
    from nomorals.media.cloudcam.registry import (
        reset_sessions as reset_cloudcam)
    from nomorals.media.rig.registry import (
        reset_sessions as reset_rig)
    reset_shows()
    reset_cloudcam()
    reset_rig()
    reset_vtuber()
    yield
    reset_shows()
    reset_cloudcam()
    reset_rig()
    reset_vtuber()


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _character_doc():
    return {
        "name": "devon", "rig": "default",
        "expressions": {
            "smile": {"mouthSmileLeft": 0.8,
                      "mouthSmileRight": 0.8}},
        "gestures": {
            "wave": {"shoulder_R": [0.0, 0.0, -120.0]}},
    }


def _act_doc():
    return {
        "name": "opener", "character": "devon", "fps": 15.0,
        "beats": [
            {"at": 0.0, "say": "Hello everyone",
             "expression": "smile"},
            {"at": 1.0, "gesture": "wave", "camera": "close"},
            {"at": 2.0, "expression": "laugh",
             "camera": "face"},
        ],
    }


def _write(tmp_path, name, doc):
    path = tmp_path / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _load_pair(tmp_path, ctx):
    char = _write(tmp_path, "devon.json", _character_doc())
    act = _write(tmp_path, "opener.vtact.json", _act_doc())
    out = vtuber_query("load_character", context=ctx,
                       path=str(char))
    assert out["ok"] and out["character"]["name"] == "devon"
    out = vtuber_query("load_act", context=ctx, path=str(act))
    assert out["ok"] and out["act"]["beats"] == 3
    return char, act


def test_catalogue_home_status_paged_touch_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    out = vtuber_query("actions", context=ctx, limit=7)
    assert out["ok"] and out["count"] == 7
    assert out["total"] == len(VTUBER_QUERY_ACTIONS) == 19
    assert out["has_more"]
    assert out["post_only"] == [
        "load_character", "load_act", "perform", "cue",
        "live", "live_detach", "tick", "stop", "drop",
        "drop_character", "drop_act"]
    names = []
    for offset in (0, 7, 14):
        page = vtuber_query("actions", context=ctx, limit=7,
                            offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(VTUBER_QUERY_ACTIONS)
    shots = vtuber_query("shots", context=ctx, limit=2,
                         offset=2)
    assert shots["total"] == 4 and shots["count"] == 2
    assert [r["name"] for r in shots["shots"]] == [
        "close", "face"]
    home = vtuber_query("home", context=ctx)
    assert home["home"] == str(tmp_path)
    assert home["characters"] == home["acts"] == 0
    status = vtuber_query("status", context=ctx)
    assert status["characters"] == status["acts"] == 0
    assert status["shows"] == 0 and status["performing"] == []
    for action, key in (("characters", "characters"),
                        ("acts", "acts"), ("shows", "shows")):
        out = vtuber_query(action, context=ctx)
        assert out["ok"] and out["total"] == 0
        assert out[key] == []
    missing = vtuber_query("beats", context=ctx, name="ghost-act")
    assert missing["error_kind"] == "not_found"
    assert "ghost-act" not in missing["error"]
    missing = vtuber_query("status", context=ctx, name="ghost")
    assert missing["error_kind"] == "not_found"
    assert list(tmp_path.iterdir()) == []


def test_validation_before_anything_touched(tmp_path):
    ctx = _ctx(tmp_path)
    char = _write(tmp_path, "devon.json", _character_doc())
    bad = [
        dict(action=42), dict(action="dance-secret"),
        dict(action="characters", limit=True),
        dict(action="characters", limit=1.5),
        dict(action="characters", limit=0),
        dict(action="characters", offset=-1),
        dict(action="characters", offset="1"),
        dict(action="status", query=42),
        dict(action="status", path=str(char)),
        dict(action="characters", name="x"),
        dict(action="load_character"),
        dict(action="load_character", path=42),
        dict(action="load_act", path=str(tmp_path)),
        dict(action="perform", act="opener"),
        dict(action="perform", act=42, character="devon"),
        dict(action="cue", kind="dance", value="x"),
        dict(action="cue", kind="say", value=""),
        dict(action="cue", kind="say", value="hi",
             duration_s=0),
        dict(action="cue", kind="say", value="hi",
             duration_s=-1),
        dict(action="cue", kind="say", value="hi",
             duration_s=True),
        dict(action="cue", kind="say", value="hi",
             duration_s=float("nan")),
        dict(action="live", detach="false"),
        dict(action="live"),
        dict(action="beats"),
        dict(action="drop_character"),
        dict(action="status", home=42),
        dict(action="status", home="  "),
    ]
    for kwargs in bad:
        out = vtuber_query(context=ctx, **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] in (
            "bad_input", "refused", "not_found"), kwargs
    # A perform naming missing pieces creates no show.
    out = vtuber_query("perform", context=ctx, name="demo",
                       act="ghost", character="devon")
    assert out["error_kind"] == "not_found"
    assert "ghost" not in out["error"]
    assert vtuber_query("shows", context=ctx)["total"] == 0
    assert vtuber_query("characters", context=ctx)["total"] == 0
    assert vtuber_query("acts", context=ctx)["total"] == 0


def test_load_perform_cue_tick_stop_drop_flow(tmp_path):
    ctx = _ctx(tmp_path)
    _load_pair(tmp_path, ctx)
    characters = vtuber_query("characters", context=ctx)
    assert characters["total"] == 1
    row = characters["characters"][0]
    assert row["name"] == "devon" and "smile" in row[
        "expressions"] and "wave" in row["gestures"]
    acts = vtuber_query("acts", context=ctx)
    assert acts["acts"][0] == {
        "name": "opener", "character": "devon", "fps": 15.0,
        "beats": 3}
    beats = vtuber_query("beats", context=ctx, name="opener",
                         limit=2, offset=2)
    assert beats["total"] == 3 and beats["count"] == 1
    assert beats["beats"][0]["camera"] == "face"
    performed = vtuber_query(
        "perform", context=ctx, name="demo", act="opener",
        character="devon")
    assert performed["ok"] and performed["state"] == "live"
    assert performed["act"] == "opener"
    assert "performing opener as devon" in performed["reply"]
    ticked = vtuber_query("tick", context=ctx, name="demo")
    assert ticked["ok"]
    assert ticked["receipt"]["state"] == "live"
    cued = vtuber_query("cue", context=ctx, name="demo",
                        kind="expression", value="laugh",
                        duration_s=3)
    assert cued["ok"] and cued["cues_applied"] == 1
    assert cued["state"]["expression"] == "laugh"
    status = vtuber_query("status", context=ctx, name="demo")
    assert status["show"]["attached"] is True
    assert status["show"]["beats_total"] == 3
    overview = vtuber_query("status", context=ctx)
    assert overview["performing"] == ["demo"]
    stopped = vtuber_query("stop", context=ctx, name="demo")
    assert stopped["ok"] and stopped["state"] == "done"
    dropped = vtuber_query("drop", context=ctx, name="demo")
    assert dropped["ok"] and dropped["show"] == "demo"
    assert vtuber_query(
        "drop_character", context=ctx,
        name="devon")["ok"]
    assert vtuber_query(
        "drop_act", context=ctx, name="opener")["ok"]
    gone = vtuber_query("drop_act", context=ctx, name="opener")
    assert gone["error_kind"] == "not_found"


def test_error_kinds_and_no_partial_perform(tmp_path):
    ctx = _ctx(tmp_path)
    damaged = tmp_path / "broken.json"
    damaged.write_text("{not json", encoding="utf-8")
    out = vtuber_query("load_character", context=ctx,
                       path=str(damaged))
    assert out["error_kind"] == "refused"
    assert str(damaged) not in out["error"]
    missing = vtuber_query(
        "load_act", context=ctx,
        path=str(tmp_path / "nope.vtact.json"))
    assert missing["error_kind"] == "not_found"
    _load_pair(tmp_path, ctx)
    # Act written for devon, performed as someone else: refused
    # before any show exists.
    other = _character_doc()
    other["name"] = "other"
    other_path = _write(tmp_path, "other.json", other)
    assert vtuber_query("load_character", context=ctx,
                        path=str(other_path))["ok"]
    out = vtuber_query("perform", context=ctx, name="demo",
                       act="opener", character="other")
    assert out["error_kind"] == "refused"
    assert vtuber_query("shows", context=ctx)["total"] == 0
    # Cue/live on a show that performs nothing / has no live.
    assert vtuber_query(
        "perform", context=ctx, name="demo", act="opener",
        character="devon")["ok"]
    assert vtuber_query("stop", context=ctx,
                        name="demo")["ok"]
    out = vtuber_query("cue", context=ctx, name="demo",
                       kind="say", value="hello")
    assert out["error_kind"] == "refused"
    out = vtuber_query("live", context=ctx, name="demo",
                       receiver="ghost-receiver")
    assert out["error_kind"] == "not_found"
    assert "ghost-receiver" not in out["error"]
    out = vtuber_query("live_detach", context=ctx, name="demo")
    assert out["error_kind"] == "refused"
    out = vtuber_query("cue", context=ctx, name="demo",
                       kind="camera", value="balcony")
    assert out["error_kind"] == "not_found"


def test_organ_garbage_types_root_fixed(tmp_path, monkeypatch):
    from nomorals.media.rig import default_rig
    from nomorals.media.show.registry import get_show
    from nomorals.media.vtuber.player import ActPlayer
    from nomorals.media.vtuber.registry import load_character

    rig = default_rig()
    for doc in (
            {"name": 42},
            {"name": "x", "rig": 42},
            {"name": "x", "expressions": []},
            {"name": "x", "expressions": False},
            {"name": "x", "gestures": ""},
            {"name": "x", "expressions": {
                "smile": {"mouthSmileLeft": True}}},
            {"name": "x", "expressions": {
                "smile": {"mouthSmileLeft": "0.5"}}},
            {"name": "x", "gestures": {
                "wave": {"shoulder_R": [0, 0, float("nan")]}}},
            {"name": "x", "gestures": {
                "wave": {"shoulder_R": [0, 0, "90"]}}},
    ):
        with pytest.raises(VtuberError):
            Character.from_dict(doc, rig)
    for doc in (
            {"name": 42, "character": "devon", "beats": []},
            {"name": "a", "character": "devon", "fps": 0,
             "beats": []},
            {"name": "a", "character": "devon", "fps": "15",
             "beats": []},
            {"name": "a", "character": "devon", "fps": True,
             "beats": []},
            {"name": "a", "character": "devon",
             "fps": float("inf"), "beats": []},
            {"name": "a", "character": "devon", "beats": [
                {"at": "1", "say": "hi"}]},
            {"name": "a", "character": "devon", "beats": [
                {"at": float("nan"), "say": "hi"}]},
            {"name": "a", "character": "devon", "beats": [
                {"at": 0, "expression": ""}]},
            {"name": "a", "character": "devon", "beats": [
                {"at": 0, "say": 42}]},
            {"name": "a", "character": "devon", "beats": [
                {"at": 0, "say": "hi", "duration_s": 0}]},
    ):
        with pytest.raises(VtuberError):
            Act.from_dict(doc)
    character = Character.from_dict(_character_doc(), rig)
    act = Act.from_dict(_act_doc())
    player = ActPlayer(act, character, rig)
    for args in (("expression", "laugh", 0),
                 ("expression", "laugh", -1),
                 ("expression", "laugh", True),
                 ("expression", "laugh", math.inf),
                 (42, "laugh", None),
                 ("say", 42, None)):
        with pytest.raises(VtuberError):
            player.cue(*args)
    monkeypatch.setenv("NM_VTUBER_SAY_TTS", "banana")
    with pytest.raises(VtuberError):
        ActPlayer(act, character, rig)
    monkeypatch.setenv("NM_VTUBER_SAY_TTS", "off")
    with pytest.raises(VtuberError):
        load_character(42, str(tmp_path / "x.json"))
    with pytest.raises(Exception):
        get_show(42)


def test_home_seam_explicit_context_nm_home(tmp_path,
                                            monkeypatch):
    explicit = tmp_path / "explicit"
    out = vtuber_query("home", home=str(explicit),
                       context=_ctx(tmp_path))
    assert out["home"] == str(explicit)
    monkeypatch.setenv("NM_HOME", str(tmp_path / "env-home"))
    out = vtuber_query("home", context=_ctx(tmp_path))
    assert out["home"] == str(tmp_path)
    out = vtuber_query("home")
    assert out["home"] == str(tmp_path / "env-home")
    monkeypatch.setenv("NM_HOME", "   ")
    out = vtuber_query("home")
    assert out["home"] == str(Path("~/.nomorals").expanduser())
    assert not explicit.exists()


def test_endpoint_brain_chat_cli_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    char = _write(tmp_path, "devon.json", _character_doc())
    act = _write(tmp_path, "opener.vtact.json", _act_doc())
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    for body in ({"action": "load_character",
                  "path": str(char)},
                 {"action": "load_act", "path": str(act)},
                 {"action": "perform", "name": "demo",
                  "act": "opener", "character": "devon"},
                 {"action": "cue", "name": "demo",
                  "kind": "expression", "value": "laugh",
                  "duration_s": 2}):
        status, _ctype, raw = svc.h_devon_vtuber(
            req(body=body, command="POST"))
        assert status == 200 and json.loads(raw)["ok"], body
    status, _ctype, raw = svc.h_devon_vtuber(req(
        {"action": "characters", "limit": "1"}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] == 1
    status, _ctype, raw = svc.h_devon_vtuber(req(
        {"action": "status", "name": "demo"}))
    assert json.loads(raw)["show"]["attached"] is True
    for query, body, command, code in (
            ({"action": "perform", "name": "demo"}, None,
             "GET", 400),
            ({"action": "cue", "name": "demo"}, None,
             "GET", 400),
            ({"action": "load_act", "path": str(act)}, None,
             "GET", 400),
            ({"action": "characters", "path": str(char)},
             None, "GET", 400),
            (None, {"action": "load_act",
                    "path": "/nope/missing.vtact.json"},
             "POST", 404),
            (None, {"action": "beats", "name": "ghost"},
             "POST", 404),
            (None, {"action": "characters", "limit": True},
             "POST", 400),
            (None, {"action": "live", "name": "demo",
                    "detach": "false"}, "POST", 400),
            (None, {"action": "cue", "name": "demo",
                    "kind": "say", "value": "hi",
                    "duration_s": 0}, "POST", 400),
            (None, {"action": "status", "bogus": 1},
             "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_vtuber(req(query, body=body,
                                   command=command))
        assert exc.value.status == code, (query, body)

    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/vtuber", "devon_vtuber") in ROUTES
    assert ("POST", "/v1/devon/vtuber",
            "devon_vtuber") in ROUTES
    assert "GET /v1/devon/vtuber" in ROUTE_DOCS
    assert "POST /v1/devon/vtuber" in ROUTE_DOCS
    assert vtuber_is_write("cue")
    assert vtuber_is_write("load-act")
    assert not vtuber_is_write("shows")

    tools = {}

    class _Registry:
        context = _ctx(tmp_path)

        def register(self, name, fn=None, **kwargs):
            def deco(func):
                tools[name] = func
                return func
            return deco(fn) if fn else deco

    register(_Registry())
    # Bare-string sources is one path, never char-split.
    loaded = tools["vtuber"](action="character",
                             sources=str(char), node="brain")
    assert loaded["name"] == "brain"
    assert tools["vtuber"](action="act")["acts"] == ["opener"]
    status = tools["vtuber"](action="status", node="demo")
    assert status["act"] == "opener"
    with pytest.raises(ValueError, match="unknown vtuber"):
        tools["vtuber"](action="dance")
    with pytest.raises(ValueError, match="detach"):
        tools["vtuber"](action="live", node="demo",
                        params={"detach": "false"})

    from nomorals.agents.partner.runtime_mocap import (
        RuntimeMocapMixin)
    mixin = RuntimeMocapMixin()
    assert "characters:" in mixin._control_vtuber("list", "t")
    assert '"act": "opener"' in mixin._control_vtuber(
        "status demo", "t")
    assert "cue" in mixin._control_vtuber(
        "cue demo gesture wave", "t")

    import argparse

    from nomorals.cmdline.commands.vtuber import _cmd_vtuber

    def cli_args(**kwargs):
        base = {"vtuber_action": "status", "session": "demo",
                "json": True, "character": "", "act": "",
                "path": "", "kind": "", "value": "",
                "duration": 0.0, "receiver": "", "name": "",
                "detach": False}
        base.update(kwargs)
        return argparse.Namespace(**base)

    assert _cmd_vtuber(cli_args(), None) == 0
    assert _cmd_vtuber(cli_args(vtuber_action="stop"),
                       None) == 0
    assert _cmd_vtuber(cli_args(vtuber_action="drop"),
                       None) == 0
    assert _cmd_vtuber(cli_args(vtuber_action="bogus"),
                       None) == 2
    assert format_vtuber_query(
        {"ok": False, "error": "nope"}) == "vtuber: nope"
