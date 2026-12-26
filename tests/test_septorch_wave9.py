"""Wave9: runtime bridge bind + live event route (sticky owner
stop, degraded observe-only), buybot/redeem commerce, dashboard
web surface, first-download provisioning rehearsal."""
import hashlib

from nomorals.arena.septorch_floor import FLOOR_COMMANDS, Floor


def _f(tmp_path, **kw):
    return Floor(tmp_path, price_fn=lambda: {"_NGN": 1395.4},
                 ngn_fn=lambda: 1395.4, **kw)


def _rich(f, m="ada", amt=100_000_000, now=1000.0, tenant="g"):
    f.dispatch(tenant, m, "grant", [str(amt)],
               role="group_owner", now=now,
               op_id=f"g:{tenant}:{m}:{now}")


class _Adapter:
    name = "whatsapp"

    def __init__(self):
        self.calls = []

    def reject_call(self, call_id, from_jid):
        self.calls.append(("reject_call", call_id, from_jid))
        return {"ok": True}

    def admin_delete(self, chat, message_id):
        self.calls.append(("admin_delete", chat.chat_id,
                           message_id))
        return {"ok": True}

    def send(self, chat, text, **kw):
        self.calls.append(("send", chat.chat_id, text))

        class R:
            ok = True
            message_id = "M-sent"
            error = ""
        return R()

    def group_members_update(self, chat, action, participants):
        self.calls.append(("members", chat, action,
                           tuple(participants)))
        return {"ok": True}

    def history(self, chat, limit=20, **kw):
        self.calls.append(("history", chat.chat_id, limit))

        class M:
            def __init__(self, mid, ts, own):
                self.message_id = mid
                self.ts = ts
                self.meta = {"own_message": own}
                self.incoming = not own
        return [M("old", 0.0, True), M("new1", 9_999_999.0, True),
                M("theirs", 9_999_999.0, False),
                M("new2", 9_999_999.0, True)]


def test_whatsapp_executor_maps_real_adapter_verbs(tmp_path):
    from nomorals.arena.floor_bridge import whatsapp_executor
    ad = _Adapter()
    ex = whatsapp_executor(ad)
    assert ex({"cmd": "reject_call", "call_id": "C1",
               "from": "234@s.whatsapp.net",
               "chat": "120@g.us"})["ok"]
    assert ex({"cmd": "message_delete", "chat": "120@g.us",
               "message_id": "M1"})["ok"]
    out = ex({"cmd": "send_message", "chat": "120@g.us",
              "text": "hi"})
    assert out["ok"] and out["message_id"] == "M-sent"
    assert ex({"cmd": "member_remove", "chat": "120@g.us",
               "member": "234@s.whatsapp.net"})["ok"]
    # purge: history window -> delete in-window only
    out = ex({"cmd": "message_purge", "chat": "120@g.us",
              "window_hours": 4, "now": 10_000_000.0})
    assert out["ok"] and out["deleted"] == 3, out
    # clean: last N own messages only
    out = ex({"cmd": "message_clean", "chat": "120@g.us",
              "count": 1, "now": 10_000_000.0})
    assert out["ok"] and out["deleted"] == 1, out
    # unknown verb / missing id named, never fake-ok
    assert not ex({"cmd": "teleport", "chat": "x"})["ok"]
    bad = ex({"cmd": "message_delete", "chat": "120@g.us"})
    assert not bad["ok"] and "message" in bad["error"]


def test_route_bridge_event_live_shapes_and_gates(tmp_path):
    from nomorals.arena.floor_bridge import bind_runtime_bridge, route_bridge_event
    f = _f(tmp_path)
    _rich(f)
    for cmd in ("anticall", "antichannel", "antigroupstatus"):
        f.dispatch("g", "ada", cmd, ["on"], role="admin",
                   now=1001.0)
    ad = _Adapter()
    router = bind_runtime_bridge(f, ad)
    # ChatMessage-shaped call_offer (adapter service meta)
    class Chat:
        platform = "whatsapp"
        chat_id = "234@s.whatsapp.net"
        kind = "dm"
        peer = "234@s.whatsapp.net"
    class Msg:
        chat = Chat()
        sender_id = "234@s.whatsapp.net"
        sender = "X"
        text = ""
        message_id = ""
        ts = 1010.0
        meta = {"service": "call_offer", "call_id": "CALL9"}
    out = router("g", Msg(), now=1010.0)
    assert out["action"] == "reject_call" and out["ok"], out
    assert ad.calls[-1][0] == "reject_call"
    # channel forward + status post queue deletes, drain executes
    out = route_bridge_event(f, "g", {
        "type": "message", "id": "M9",
        "chat": {"id": "120@g.us", "kind": "group"},
        "from": {"id": "120@newsletter"}, "text": "promo"},
        now=1011.0)
    assert out["action"] == "delete_warn", out
    out = route_bridge_event(f, "g", {
        "type": "status_post", "id": "S1",
        "chat": {"id": "status@broadcast"},
        "from": {"id": "234@s.whatsapp.net"}, "text": "st"},
        now=1012.0)
    assert out["action"] == "delete_warn", out
    drain = f.dispatch("g", "ada", "bridgedrain", [],
                       role="admin", now=1013.0)
    assert drain["result"]["done"] == 2, drain
    # sticky owner stop: observe-only, no adapter call, no queue
    calls_before = len(ad.calls)
    out = route_bridge_event(
        f, "g", {"type": "call_offer", "id": "CALL10",
                 "from": {"id": "234@s.whatsapp.net"}},
        owner_stopped=True, now=1014.0)
    assert out["action"] == "observed" and \
        "owner" in out["reason"], out
    assert len(ad.calls) == calls_before
    # degraded brain: observe-only
    out = route_bridge_event(
        f, "g", {"type": "message", "id": "M10",
                 "chat": {"id": "120@g.us"},
                 "from": {"id": "120@newsletter"},
                 "text": "promo"},
        brain_ok=False, now=1015.0)
    assert out["action"] == "observed" and \
        "degraded" in out["reason"], out
    q = f.dispatch("g", "ada", "bridgequeue", [], now=1016.0)
    assert not [r for r in q["result"]["all"]
                if r["status"] == "queued"]
    # ordinary message untouched
    assert route_bridge_event(f, "g", {
        "type": "message", "id": "M11",
        "chat": {"id": "120@g.us"},
        "from": {"id": "234@s.whatsapp.net"},
        "text": "hello"}, now=1017.0) is None


def test_binding_binds_bridge_from_context(tmp_path):
    """handle_arena_command floor leg binds whatsapp adapter
    from context.extras so .bridgedrain executes live."""
    from nomorals.arena.binding import ArenaCommandContext, handle_arena_command
    from nomorals.arena.septorch_floor import Floor as _Floor
    f = _Floor(tmp_path, price_fn=lambda: {"_NGN": 1.0},
               ngn_fn=lambda: 1.0)
    _rich(f, tenant="whatsapp:120@g.us")
    f.dispatch("whatsapp:120@g.us", "ada", "clean", ["1"],
               role="admin", now=1001.0)
    ad = _Adapter()

    class Arena:
        data_dir = tmp_path
    class Ctx:
        extras = {"whatsapp_adapter": ad,
                  "owner_stopped": lambda platform: False,
                  "brain_ok": lambda: True}
    ctx = ArenaCommandContext(
        platform="whatsapp", chat_id="120@g.us",
        chat_key="whatsapp:120@g.us", chat_kind="group",
        sender_id="ada", is_group_admin=True,
        message_id="mm1")
    out = handle_arena_command(
        "arena_floor_bridgedrain", "", ctx, context=Ctx(),
        arena=Arena(), now=1002.0)
    assert out is not None and out.ok, out
    assert any(c[0] == "history" for c in ad.calls), ad.calls


def test_buybot_redeem_commerce(tmp_path):
    f = _f(tmp_path)
    _rich(f, amt=10_000_000)
    plans = f.dispatch("g", "ada", "buybot", [], now=1001.0)
    assert plans["ok"] and plans["result"]["plans"], plans
    poor = f.dispatch("g", "bob", "buybot", ["pro"],
                      now=1002.0)
    assert not poor["ok"] and "₦" in poor["reply"]
    buy = f.dispatch("g", "ada", "buybot", ["pro"], now=1003.0)
    assert buy["ok"], buy
    code = buy["result"]["code"]
    assert code and buy["result"]["plan"] == "pro"
    assert buy["result"]["wallet"] == 10_000_000 - \
        buy["result"]["price"]
    # redeem in another group activates there, one-shot
    red = f.dispatch("h", "ada", "redeem", [code], now=1004.0)
    assert red["ok"] and red["result"]["plan"] == "pro", red
    again = f.dispatch("h", "ada", "redeem", [code],
                       now=1005.0)
    assert not again["ok"] and "already" in again["reply"]
    bad = f.dispatch("h", "ada", "redeem", ["DEVON-XXXX-XXXX"],
                     now=1006.0)
    assert not bad["ok"]
    status = f.dispatch("h", "ada", "buybot", ["status"],
                        now=1007.0)
    assert status["result"]["active"] is True
    assert status["result"]["plan"] == "pro"
    # expired code refused by name
    buy2 = f.dispatch("g", "ada", "buybot", ["starter"],
                      now=1008.0)
    late = f.dispatch(
        "h", "ada", "redeem", [buy2["result"]["code"]],
        now=1008.0 + 31 * 86400)
    assert not late["ok"] and "expired" in late["reply"]


def test_dashboard_web_surface_real_data(tmp_path):
    from nomorals.arena.floor_dashboard import dashboard_data, dashboard_wsgi, render_dashboard_html
    f = _f(tmp_path)
    _rich(f, amt=20_000_000)
    f.dispatch("g", "ada", "register", [], now=1001.0)
    f.dispatch("g", "ada", "buyland", ["nigeria", "3"],
               now=1002.0)
    data = dashboard_data(f, "g", "ada", now=1003.0)
    assert data["wallet"] > 0 and data["plots"] == 3
    assert data["leaderboard"] and \
        data["leaderboard"][0]["member"] == "ada"
    html = render_dashboard_html(data)
    assert "<!DOCTYPE html>" in html and "ada" in html
    assert "₦" in html and "<script" not in html.lower() or \
        "cdn" not in html.lower()
    # command writes the page + returns its path/size
    out = f.dispatch("g", "ada", "webdashboard", [], now=1004.0)
    assert out["ok"], out
    from pathlib import Path
    page = Path(out["result"]["path"])
    assert page.exists() and "ada" in page.read_text()
    # WSGI surface serves real data, token gate named
    app = dashboard_wsgi(f, token="sekret")
    seen = {}
    def start(status, headers):
        seen["status"] = status
    body = b"".join(app(
        {"REQUEST_METHOD": "GET", "PATH_INFO": "/dashboard",
         "QUERY_STRING": "tenant=g&member=ada&token=sekret"},
        start)).decode()
    assert seen["status"].startswith("200") and "ada" in body
    body = b"".join(app(
        {"REQUEST_METHOD": "GET", "PATH_INFO": "/dashboard",
         "QUERY_STRING": "tenant=g&member=ada"},
        start)).decode()
    assert seen["status"].startswith("401")


def test_first_download_provisioning_rehearsal(tmp_path):
    from nomorals.arena.floor_feeds import provision_rehearsal
    payload = b"#!/usr/bin/env python3\n" \
        b"import sys; print('2026.01.01')\n"
    sums = (hashlib.sha256(payload).hexdigest()
            + "  yt-dlp\n").encode()
    jar = b"PK\x03\x04" + b"\x00" * 100
    pages = {"SHA2-256SUMS": sums, "/yt-dlp": payload,
             "apktool": jar}
    hits = []
    def opener(url):
        hits.append(url)
        for key, body in pages.items():
            if key in url:
                return body
        raise OSError("dead")
    out = provision_rehearsal(
        tmp_path / "tools", opener=opener,
        which=lambda name: "/usr/bin/" + name)
    assert out["ok"], out
    steps = {s["tool"]: s for s in out["steps"]}
    assert steps["yt-dlp"]["verified"] is True
    assert "2026.01.01" in steps["yt-dlp"]["version"]
    assert steps["apktool"]["ok"] is True
    assert (tmp_path / "tools" / "yt-dlp").exists()
    # dead network: named, nothing half-installed
    dead = provision_rehearsal(
        tmp_path / "tools2",
        opener=lambda url: (_ for _ in ()).throw(
            OSError("down")),
        which=lambda name: "/usr/bin/" + name)
    assert dead["ok"] is False
    assert not (tmp_path / "tools2" / "yt-dlp").exists()


def test_wave9_census_wiring():
    for cmd in ("buybot", "redeem", "webdashboard"):
        assert cmd in FLOOR_COMMANDS, cmd
    from nomorals.arena.binding import FLOOR_KINDS
    assert len(FLOOR_KINDS) == len(FLOOR_COMMANDS)
    assert len(FLOOR_COMMANDS) == len(set(FLOOR_COMMANDS))
