"""Wave8: bridge consumer, anticall/antichannel live wiring,
yt-dlp/apktool provisioning, mod-forge binary manifest + apktool
heavy rung, dashboard + land map, VIP/tier benefits composed."""
import hashlib
import struct
import zipfile

from nomorals.arena.septorch_floor import FLOOR_COMMANDS, Floor


def _f(tmp_path, **kw):
    return Floor(tmp_path, price_fn=lambda: {"_NGN": 1395.4},
                 ngn_fn=lambda: 1395.4, **kw)


def _rich(f, m="ada", amt=100_000_000, now=1000.0):
    f.dispatch("g", m, "grant", [str(amt)], role="group_owner",
               now=now, op_id=f"g:{m}:{now}")


def test_bridge_consumer_executes_and_acks(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    f.dispatch("g", "ada", "purge4h", [], role="admin", now=1001.0)
    f.dispatch("g", "ada", "clean", ["5"], role="admin", now=1002.0)
    f.dispatch("g", "ada", "del", [], role="admin", now=1003.0)
    f.dispatch("g", "ada", "stealthsend", ["hello", "arena"],
               role="admin", now=1004.0)
    seen = []

    def executor(action):
        seen.append(action)
        if action["action"] == "clean":
            return {"ok": False, "error": "bridge: no bot messages"}
        return {"ok": True, "message_id": "M1"}

    out = f.consume_bridge_queue("g", executor, now=1010.0)
    assert out["done"] == 3 and out["failed"] == 1, out
    kinds = [a["cmd"] for a in seen]
    assert kinds == ["message_purge", "message_clean",
                     "message_delete", "send_message"], kinds
    assert seen[0]["chat"] == "g" and seen[0]["window_hours"] == 4
    assert seen[3]["text"] == "hello arena"
    q = f.dispatch("g", "ada", "bridgequeue", [], now=1011.0)
    rows = {r["action"]: r for r in q["result"]["all"]}
    assert rows["purge"]["status"] == "done"
    assert rows["clean"]["status"] == "failed"
    assert "no bot messages" in rows["clean"]["error"]
    # failed row retries on next drain, then succeeds
    out2 = f.consume_bridge_queue(
        "g", lambda a: {"ok": True}, now=1012.0)
    assert out2["done"] == 1
    # no executor bound = named failure, rows stay queued
    f.dispatch("g", "ada", "clean", ["2"], role="admin", now=1013.0)
    out3 = f.consume_bridge_queue("g", None, now=1014.0)
    assert out3["ok"] is False and "no bridge executor" in out3["error"]
    # .bridgedrain command surface (admin, bound executor)
    f.bind_bridge(lambda a: {"ok": True})
    d = f.dispatch("g", "ada", "bridgedrain", [], role="admin",
                   now=1015.0)
    assert d["ok"] and d["result"]["done"] == 1, d
    denied = f.dispatch("g", "bob", "bridgedrain", [], now=1016.0)
    assert not denied["ok"]


def test_anticall_antichannel_live_wiring(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    f.dispatch("g", "ada", "anticall", ["on"], role="admin",
               now=1001.0)
    f.dispatch("g", "ada", "antichannel", ["on"], role="admin",
               now=1002.0)
    f.dispatch("g", "ada", "antiviewchannel", ["on"], role="admin",
               now=1003.0)
    calls = []
    f.bind_bridge(lambda a: calls.append(a) or {"ok": True})
    # real bridge call_offer shape
    out = f.handle_bridge_event("g", {
        "type": "call_offer", "id": "CALL1",
        "from": {"id": "234801@s.whatsapp.net", "name": "X"},
        "chat": {"id": "120363@g.us", "kind": "group"},
        "key": {"remoteJid": "120363@g.us", "id": "CALL1",
                "participant": "234801@s.whatsapp.net"}},
        now=1010.0)
    assert out["action"] == "reject_call" and out["ok"], out
    assert calls[-1] == {"cmd": "reject_call", "call_id": "CALL1",
                         "from": "234801@s.whatsapp.net",
                         "chat": "120363@g.us"}
    # channel forward into group -> delete queued + warn action
    out = f.handle_bridge_event("g", {
        "type": "message", "id": "M9",
        "chat": {"id": "120363@g.us", "kind": "group"},
        "from": {"id": "120363@newsletter", "name": "Chan"},
        "text": "promo", "key": {"remoteJid": "120363@g.us",
                                 "id": "M9"}}, now=1011.0)
    assert out["action"] == "delete_warn" and out["queue_id"], out
    # view-channel link from a member
    out = f.handle_bridge_event("g", {
        "type": "message", "id": "M10",
        "chat": {"id": "120363@g.us", "kind": "group"},
        "from": {"id": "234801@s.whatsapp.net"},
        "text": "join whatsapp.com/channel/abc123",
        "key": {"remoteJid": "120363@g.us", "id": "M10"}},
        now=1012.0)
    assert out["action"] == "delete_warn", out
    # ordinary message untouched; anticall off = no reject
    assert f.handle_bridge_event("g", {
        "type": "message", "id": "M11",
        "chat": {"id": "120363@g.us", "kind": "group"},
        "from": {"id": "234801@s.whatsapp.net"},
        "text": "hello"}, now=1013.0) is None
    f.dispatch("g", "ada", "anticall", ["off"], role="admin",
               now=1014.0)
    assert f.handle_bridge_event("g", {
        "type": "call_offer", "id": "CALL2",
        "from": {"id": "234801@s.whatsapp.net"}}, now=1015.0) is None
    # executor refusal named, never fake-rejected
    f.dispatch("g", "ada", "anticall", ["on"], role="admin",
               now=1016.0)
    f.bind_bridge(lambda a: {"ok": False, "error": "bridge down"})
    out = f.handle_bridge_event("g", {
        "type": "call_offer", "id": "CALL3",
        "from": {"id": "234801@s.whatsapp.net"}}, now=1017.0)
    assert out["ok"] is False and "bridge down" in out["error"]


def test_ytdlp_provisioning_rung(tmp_path):
    from nomorals.arena.floor_feeds import provision_status, provision_tool
    payload = b"#!/usr/bin/env python3\nprint('yt-dlp fake')\n"
    sums = (hashlib.sha256(payload).hexdigest()
            + "  yt-dlp\n").encode()
    pages = {"SHA2-256SUMS": sums, "/yt-dlp": payload}

    def opener(url):
        for key, body in pages.items():
            if key in url:
                return body
        raise OSError("dead")

    out = provision_tool("yt-dlp", tmp_path / "tools",
                         opener=opener)
    assert out["ok"] and out["sha256"] == \
        hashlib.sha256(payload).hexdigest(), out
    assert out["verified"] is True
    exe = tmp_path / "tools" / "yt-dlp"
    assert exe.exists() and exe.stat().st_mode & 0o111
    st = provision_status(tmp_path / "tools")
    assert st["yt-dlp"]["present"] is True
    # checksum mismatch = named refusal, nothing installed
    bad = provision_tool(
        "yt-dlp", tmp_path / "tools2",
        opener=lambda url: b"0" * 64 + b"  yt-dlp\n"
        if "SUMS" in url else b"evil")
    assert bad["ok"] is False and "checksum" in bad["error"]
    assert not (tmp_path / "tools2" / "yt-dlp").exists()
    # dead network named unavailable
    dead = provision_tool(
        "yt-dlp", tmp_path / "tools3",
        opener=lambda url: (_ for _ in ()).throw(OSError("down")))
    assert dead["ok"] is False and "unavailable" in dead["error"]
    # apktool needs java: named when absent (injected probe)
    nojava = provision_tool("apktool", tmp_path / "tools4",
                            opener=opener,
                            which=lambda name: None)
    assert nojava["ok"] is False and "java" in nojava["error"]
    # .provision command surface
    f = _f(tmp_path / "floor")
    _rich(f)
    out = f.dispatch("g", "ada", "provision", ["status"],
                     now=1001.0)
    assert out["ok"] and "yt-dlp" in out["reply"], out


def _axml_fixture():
    """Minimal binary AXML: string pool + application element with
    debuggable=false, extractNativeLibs=false, ads meta-data."""
    strings = ["manifest", "application", "debuggable",
               "extractNativeLibs", "meta-data", "name",
               "com.google.android.gms.ads.APPLICATION_ID",
               "com.example.game"]
    # string pool chunk (utf-8)
    offsets = []
    blob = b""
    for s in strings:
        offsets.append(len(blob))
        raw = s.encode()
        blob += bytes([len(s), len(raw)]) + raw + b"\x00"
    while len(blob) % 4:
        blob += b"\x00"
    header_size = 28
    pool_size = header_size + 4 * len(strings) + len(blob)
    pool = struct.pack("<HHI", 0x0001, header_size, pool_size)
    pool += struct.pack("<IIIII", len(strings), 0, 0x100,
                        header_size + 4 * len(strings), 0)
    pool += b"".join(struct.pack("<I", o) for o in offsets)
    pool += blob
    # start element chunk: application, 2 bool attrs
    def attr(name_idx, value):
        # ns, name, rawValue, typedValue(size,res0,type,data)
        return struct.pack("<IIIHBBI", 0xFFFFFFFF, name_idx,
                           0xFFFFFFFF, 8, 0, 0x12, value)
    attrs = attr(2, 0) + attr(3, 0)
    elem_size = 36 + len(attrs)
    elem = struct.pack("<HHI", 0x0102, 16, elem_size)
    elem += struct.pack("<II", 0, 0xFFFFFFFF)  # line, comment
    elem += struct.pack("<II", 0xFFFFFFFF, 1)  # ns, name=application
    elem += struct.pack("<HHHHHH", 20, 20, 2, 0, 0, 0)
    elem += attrs
    total = 8 + len(pool) + len(elem)
    return struct.pack("<HHI", 0x0003, 8, total) + pool + elem


def test_modforge_binary_manifest_and_apktool_rung(tmp_path):
    from nomorals.arena.mod_forge import forge_mod, patch_binary_manifest
    data, patched = patch_binary_manifest(_axml_fixture())
    assert any("debuggable" in p for p in patched), patched
    assert b"APPLICATION_ID" not in data  # ads id neutered
    assert len(data) == len(_axml_fixture())  # offsets stay valid
    # full forge on binary-manifest APK patches, not unpatchable
    src = tmp_path / "game.apk"
    with zipfile.ZipFile(src, "w") as z:
        z.writestr("AndroidManifest.xml", _axml_fixture())
        z.writestr("assets/config.json",
                   '{"isPremium": false, "coins": 10}')
    receipt = forge_mod(src, tmp_path / "out.apk")
    assert receipt["ok"], receipt
    assert any("debuggable" in p for p in receipt["patched"])
    assert not any("binary AndroidManifest" in u
                   for u in receipt["unpatchable"]), receipt
    # apktool heavy rung: injected runner decode->patch->rebuild
    calls = []

    def runner(cmd, **kw):
        calls.append(cmd)
        from pathlib import Path
        if "d" in cmd:  # decode: write decoded tree
            dest = cmd[cmd.index("-o") + 1]
            tree = Path(dest)
            (tree / "smali").mkdir(parents=True, exist_ok=True)
            (tree / "AndroidManifest.xml").write_text(
                '<manifest package="com.example.game">'
                '<application android:debuggable="false">'
                '</application></manifest>')
            (tree / "smali" / "Game.smali").write_text(
                ".method public isPremium()Z\n"
                "    const/4 v0, 0x0\n    return v0\n"
                ".end method\n")
        else:  # build: zip the tree back
            dest = cmd[cmd.index("-o") + 1]
            srcdir = cmd[-1]
            with zipfile.ZipFile(dest, "w") as z:
                for p in Path(srcdir).rglob("*"):
                    if p.is_file():
                        z.write(p, p.relative_to(srcdir))
        class R:
            returncode = 0
            stdout = ""
            stderr = ""
        return R()

    receipt2 = forge_mod(src, tmp_path / "out2.apk",
                         apktool="/fake/apktool", runner=runner)
    assert receipt2["ok"], receipt2
    assert any("apktool" in p for p in receipt2["patched"]), \
        receipt2
    with zipfile.ZipFile(tmp_path / "out2.apk") as z:
        smali = z.read("smali/Game.smali").decode()
    assert "0x1" in smali


def test_dashboard_landmap_vip_tier_benefits(tmp_path):
    f = _f(tmp_path)
    _rich(f, amt=20_000_000)
    f.dispatch("g", "ada", "register", [], now=1001.0)
    f.dispatch("g", "ada", "buyland", ["nigeria", "3"], now=1002.0)
    dash = f.dispatch("g", "ada", "dashboard", [], now=1003.0)
    assert dash["ok"], dash
    r = dash["result"]
    assert r["wallet"] > 0 and r["plots"] == 3
    assert r["tier"] in ("Diamond", "Omega", "Gold")
    assert "benefits" in r and "dashboard" in dash["reply"].lower()
    assert dash.get("menu")
    lm = f.dispatch("g", "ada", "landmap", [], now=1004.0)
    assert lm["ok"] and lm["result"]["plots"] == 3, lm
    assert lm["result"]["districts"], lm
    assert "VI" in lm["reply"] or "district" in lm["reply"].lower()
    # VIP benefits composed: buyvip then daily/work/shop/rent lift
    base_daily = f.dispatch("g", "bob", "daily", [], now=2000.0)
    f.dispatch("g", "ada", "buyvip", [], now=2000.0)
    vip = f.dispatch("g", "ada", "tier", [], now=2001.0)
    assert vip["result"]["vip"] is True
    assert vip["result"]["benefits"]["daily_bonus_pct"] >= 25
    vip_daily = f.dispatch("g", "ada", "daily", [], now=2002.0)
    assert vip_daily["result"]["amount"] > \
        base_daily["result"]["amount"], (vip_daily, base_daily)
    assert vip_daily["result"]["benefit_bonus"] > 0
    work = f.dispatch("g", "ada", "work", [], now=2003.0)
    assert work["result"]["benefit_bonus"] > 0, work
    shop = f.dispatch("g", "ada", "buy", ["rod"], now=2004.0)
    assert shop["result"]["benefit_discount"] > 0, shop
    # tier alone (no VIP) also earns smaller benefits, ungated
    f.dispatch("g", "cana", "grant", ["2000000"],
               role="group_owner", now=2005.0,
               op_id="g:cana:2005")
    t = f.dispatch("g", "cana", "tier", [], now=2006.0)
    assert t["result"]["benefits"]["daily_bonus_pct"] > 0


def test_wave8_census_wiring():
    for cmd in ("dashboard", "landmap", "bridgedrain",
                "provision"):
        assert cmd in FLOOR_COMMANDS, cmd
    from nomorals.arena.binding import FLOOR_KINDS
    assert len(FLOOR_KINDS) == len(FLOOR_COMMANDS)
    assert len(FLOOR_COMMANDS) == len(set(FLOOR_COMMANDS))
