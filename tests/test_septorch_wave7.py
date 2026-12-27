"""Wave7: bridge routing, real feeds, anti-shapes, council spend,
plot resale/upgrade, support triage/SLA, heist cities, taxes+fines,
.mod/.apk search, mod-forge, 36 states+FCT travel/passport."""
import hashlib
import json
import zipfile

from nomorals.arena.septorch_floor import FLOOR_COMMANDS, STATES, Floor, parse_floor_text


def _f(tmp_path, **kw):
    return Floor(tmp_path, price_fn=lambda: {"_NGN": 1395.4},
                 ngn_fn=lambda: 1395.4, **kw)


def _rich(f, m="ada", amt=100_000_000, now=1000.0):
    f.dispatch("g", m, "grant", [str(amt)], role="group_owner",
               now=now, op_id=f"g:{m}:{now}")


def test_dot_routing_bridge_shapes():
    from nomorals.arena.binding import floor_dot_route
    # real bridge message event shape (whatsapp.py protocol)
    event = {"type": "message", "id": "3EB0ABC",
             "chat": {"id": "120363@g.us", "kind": "group",
                      "title": "Arena"},
             "from": {"id": "234801@s.whatsapp.net",
                      "name": "Ada"},
             "text": ".heist lagos", "ts": 1700000000000,
             "key": {"remoteJid": "120363@g.us", "id": "3EB0ABC",
                     "participant": "234801@s.whatsapp.net",
                     "fromMe": False}}
    route = floor_dot_route(event)
    assert route["command"] == "arena_floor_heist"
    assert route["args"] == ["lagos"]
    assert route["tenant"] == "120363@g.us"
    assert route["member"] == "234801@s.whatsapp.net"
    assert route["op_id"] == "3EB0ABC"
    # LID participantAlt shape
    event["key"]["participant"] = "12345@lid"
    event["key"]["participantAlt"] = "234801@s.whatsapp.net"
    event["from"] = {"id": "12345@lid", "alt": "234801@s.whatsapp.net"}
    assert floor_dot_route(event)["member"] == \
        "234801@s.whatsapp.net"
    # bridge absent -> named refusal, never silent
    down = floor_dot_route(event, bridge_up=False)
    assert down["ok"] is False and "bridge" in down["reply"]
    # non-floor dot / plain chat not claimed
    event["text"] = ".unknownverb x"
    assert floor_dot_route(event) is None
    event["text"] = "hello group"
    assert floor_dot_route(event) is None
    assert parse_floor_text(".mod spotify") == (
        "apk", ["spotify", "mod"])
    assert parse_floor_text(".apk spotify mod") == (
        "apk", ["spotify", "mod"])
    assert parse_floor_text("make a mod of this apk") == (
        "modmake", [])
    assert parse_floor_text(".forge game.apk") == (
        "modmake", ["game.apk"])


def test_real_feed_parsers_and_dead_refusal(tmp_path):
    from nomorals.arena.floor_feeds import default_feed
    pages = {
        "searchteams": json.dumps({"teams": [{"idTeam": "133604",
                                              "strTeam": "Arsenal"}]}),
        "eventslast": json.dumps({"results": [{
            "strHomeTeam": "Arsenal", "strAwayTeam": "Chelsea",
            "intHomeScore": "2", "intAwayScore": "1",
            "strStatus": "FT", "dateEvent": "2026-12-20"}]}),
        "itunes": json.dumps({"results": [{
            "trackName": "Running", "artistName": "NF",
            "previewUrl": "https://x/preview.m4a",
            "trackTimeMillis": 240000}]}),
        "openverse": json.dumps({"results": [{
            "title": "Lagos skyline", "url": "https://x/lagos.jpg",
            "foreign_landing_url": "https://x/page",
            "license": "by"}]}),
        "oembed": json.dumps({"title": "A video",
                              "author_name": "Chan"}),
    }

    def opener(url):
        for key, body in pages.items():
            if key in url:
                return body.encode()
        raise OSError("dead")

    feed = default_feed(opener=opener)
    score = feed("livescore", "Arsenal")
    assert score["home"] == 2 and score["status"] == "FT"
    assert score["source"] == "thesportsdb"
    music = feed("music", "running nf")
    assert music["title"].startswith("Running")
    assert music["preview_url"].endswith(".m4a")
    img = feed("image", "lagos")
    assert img["url"].endswith("lagos.jpg")
    yt = feed("youtube", "https://youtu.be/abcdefghijk")
    assert yt["title"] == "A video"
    assert feed("music", "x") is not None
    dead = default_feed(opener=lambda url: (_ for _ in ()).throw(
        OSError("down")))
    assert dead("livescore", "Arsenal") is None
    # Floor default (no injected feed) uses real sources; a dead
    # network is a named refusal, never an invented score.
    f = _f(tmp_path, feed_fn=dead)
    out = f.dispatch("g", "ada", "livescore", ["Arsenal"],
                     now=1000.0)
    assert not out["ok"] and "unavailable" in out["reply"]


def test_apk_mod_search_receipt(tmp_path):
    def feed(kind, query):
        if kind in ("apk", "mod"):
            return {"name": "Spotify Mod", "version": "9.0.1",
                    "size": "85 MB", "source": "apkpure",
                    "url": "https://apkpure.com/x",
                    "sha256": "ab" * 32, "mod": True,
                    "features": ["premium unlocked"]}
        return None
    f = _f(tmp_path, feed_fn=feed)
    out = f.dispatch("g", "ada", "apk", ["spotify", "mod"],
                     now=1000.0)
    assert out["ok"] and "9.0.1" in out["reply"]
    assert "85 MB" in out["reply"] and "apkpure" in out["reply"]
    assert ("ab" * 32)[:16] in out["reply"]
    assert out["result"]["mod"] is True
    out2 = f.dispatch("g", "ada", "mod", ["spotify"], now=1001.0)
    assert out2["ok"] and out2["result"]["mod"] is True
    dead = _f(tmp_path / "d", feed_fn=lambda k, q: None)
    no = dead.dispatch("g", "ada", "apk", ["spotify", "mod"],
                       now=1000.0)
    assert not no["ok"] and "not faking" in no["reply"]


def _fixture_apk(path):
    manifest = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android"'
        ' package="com.example.game" android:versionCode="7"'
        ' android:versionName="1.2.3">\n'
        ' <uses-permission android:name="android.permission.INTERNET"/>\n'
        ' <application android:label="Game" android:debuggable="false">\n'
        '  <meta-data android:name="com.google.android.gms.ads.APPLICATION_ID"'
        ' android:value="ca-app-pub-123"/>\n'
        '  <activity android:name=".MainActivity"/></application></manifest>')
    smali = (
        ".class public Lcom/example/game/Premium;\n"
        ".method public isPremium()Z\n"
        "    const/4 v0, 0x0\n    return v0\n.end method\n"
        ".method public coins()I\n"
        "    const/16 v0, 0x64\n    return v0\n.end method\n")
    config = json.dumps({"isPremium": False, "ads_enabled": True,
                         "licence_check": True, "coins": 100,
                         "gems": 5})
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("AndroidManifest.xml", manifest)
        z.writestr("classes.dex",
                   b"dex\n035\x00" + b"\x00" * 100 +
                   b"isPremium\x00ads_enabled\x00licence\x00")
        z.writestr("smali/com/example/game/Premium.smali", smali)
        z.writestr("assets/config.json", config)
        z.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\n")
        z.writestr("META-INF/CERT.RSA", b"oldsig")
    return path


def test_mod_forge_fixture_apk(tmp_path):
    from nomorals.arena.mod_forge import forge_mod, inspect_apk
    src = _fixture_apk(tmp_path / "game.apk")
    info = inspect_apk(src)
    assert info["package"] == "com.example.game"
    assert info["version_name"] == "1.2.3"
    assert info["sha256"] == hashlib.sha256(
        src.read_bytes()).hexdigest()
    assert "premium" in info["signals"]
    out = tmp_path / "game-mod.apk"
    receipt = forge_mod(src, out)
    assert receipt["ok"] and out.exists()
    assert receipt["patched"], receipt
    names = " ".join(receipt["patched"]).lower()
    assert "premium" in names and "ads" in names
    assert receipt["signed"] is True
    assert receipt["sha256"] == hashlib.sha256(
        out.read_bytes()).hexdigest()
    assert receipt["size"] == out.stat().st_size
    with zipfile.ZipFile(out) as z:
        cfg = json.loads(z.read("assets/config.json"))
        assert cfg["isPremium"] is True
        assert cfg["ads_enabled"] is False
        assert cfg["coins"] >= 999999
        manifest = z.read("AndroidManifest.xml").decode()
        assert 'android:debuggable="true"' in manifest
        assert "ca-app-pub" not in manifest
        assert "META-INF/CERT.RSA" in z.namelist()
        assert z.read("META-INF/CERT.RSA") != b"oldsig"
    # unpatchable named honestly, never fake
    plain = tmp_path / "plain.apk"
    with zipfile.ZipFile(plain, "w") as z:
        z.writestr("AndroidManifest.xml",
                   '<manifest package="com.x"/>')
        z.writestr("classes.dex", b"dex\n035\x00" + b"\x00" * 50)
    r2 = forge_mod(plain, tmp_path / "plain-mod.apk")
    assert r2["unpatchable"], r2
    # floor surface
    f = _f(tmp_path / "floor")
    made = f.dispatch("g", "ada", "modmake", [str(src)],
                      now=1000.0, op_id="mf1")
    assert made["ok"] and made["result"]["patched"]
    assert made["result"]["sha256"]
    missing = f.dispatch("g", "ada", "modmake", ["nope.apk"],
                         now=1001.0)
    assert not missing["ok"]


def test_anti_shapes_and_bridge_queue(tmp_path):
    f = _f(tmp_path)
    for cmd in ("anticall", "antichannel", "antigroupstatus",
                "antiviewchannel"):
        on = f.dispatch("g", "ada", cmd, ["on"], role="admin",
                        now=1000.0, op_id=f"{cmd}1")
        assert on["ok"] and on["result"]["enabled"] is True, cmd
        assert on["result"]["shape"], cmd
        denied = f.dispatch("g", "bola", cmd, ["off"],
                            now=1001.0)
        assert not denied["ok"], cmd
    # bridge execution queue receipts
    purge = f.dispatch("g", "ada", "purge4h", [], role="admin",
                       now=1002.0, op_id="p1")
    assert purge["result"]["queue_id"]
    clean = f.dispatch("g", "ada", "clean", ["5"], role="admin",
                       now=1003.0, op_id="c1")
    dele = f.dispatch("g", "ada", "del", [], role="admin",
                      now=1004.0, op_id="d1")
    stealth = f.dispatch("g", "ada", "stealthsend", ["hi"],
                         role="admin", now=1005.0, op_id="s1")
    q = f.dispatch("g", "ada", "bridgequeue", [], now=1006.0)
    ids = [r["id"] for r in q["result"]["queue"]]
    assert purge["result"]["queue_id"] in ids
    assert len(ids) == 4
    ack = f.dispatch("g", "ada", "bridgequeue",
                     ["ack", purge["result"]["queue_id"]],
                     role="admin", now=1007.0, op_id="ack1")
    assert ack["ok"] and ack["result"]["status"] == "done"
    q2 = f.dispatch("g", "ada", "bridgequeue", [], now=1008.0)
    assert len(q2["result"]["queue"]) == 3
    assert clean["result"]["queue_id"] != dele["result"]["queue_id"]
    assert stealth["result"]["queue_id"]


def test_council_spend_governance(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    _rich(f, "bola")
    # seed pool via tax: buy land, rent a day, paytax
    f.dispatch("g", "ada", "buyland", ["nigeria", "3"],
               now=1000.0, op_id="bl1")
    f.dispatch("g", "ada", "rent", [], now=1000.0 + 86400,
               op_id="r1")
    f.dispatch("g", "ada", "paytax", ["all"],
               now=1000.0 + 86400, op_id="pt1")
    pool = f.dispatch("g", "ada", "council", [], now=90000.0)
    assert pool["result"]["council_pool"] > 0
    prop = f.dispatch("g", "ada", "councilspend",
                      ["propose", "500", "streetlights"],
                      now=90001.0, op_id="cs1")
    assert prop["ok"] and prop["result"]["proposal"]
    pid = prop["result"]["proposal"]
    # proposer cannot self-approve alone; second citizen approves
    self_ap = f.dispatch("g", "ada", "councilspend",
                         ["approve", pid], now=90002.0,
                         op_id="cs2")
    assert not self_ap["ok"]
    ap = f.dispatch("g", "bola", "councilspend",
                    ["approve", pid], now=90003.0, op_id="cs3")
    assert ap["ok"] and ap["result"]["spent"] == 500
    ledger = f.dispatch("g", "ada", "councilspend", ["ledger"],
                        now=90004.0)
    assert ledger["result"]["ledger"]
    over = f.dispatch("g", "ada", "councilspend",
                      ["propose", "999999999", "moon"],
                      now=90005.0, op_id="cs4")
    assert not over["ok"]


def test_plot_resale_transfer_upgrade(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    _rich(f, "bola")
    buy = f.dispatch("g", "ada", "buyland", ["nigeria", "2"],
                     now=1000.0, op_id="bl1")
    plot = buy["result"]["plot_ids"][0]
    f.dispatch("g", "ada", "build", ["bungalow", plot],
               now=1001.0, op_id="b1")
    up = f.dispatch("g", "ada", "upgrade", [plot],
                    now=1002.0, op_id="u1")
    assert up["ok"] and up["result"]["structure"] == "duplex"
    assert up["result"]["cost"] > 0
    gift = f.dispatch("g", "ada", "giftplot", [plot, "@bola"],
                      now=1003.0, op_id="gp1")
    assert gift["ok"]
    lands_b = f.dispatch("g", "bola", "lands", [], now=1004.0)
    assert plot in [p["id"] for p in lands_b["result"]["plots"]]
    plot2 = buy["result"]["plot_ids"][1]
    sell = f.dispatch("g", "ada", "sellplot", [plot2],
                      now=1005.0, op_id="sp1")
    assert sell["ok"] and sell["result"]["price"] > 0
    lands_a = f.dispatch("g", "ada", "lands", [], now=1006.0)
    assert plot2 not in [p["id"] for p in
                         lands_a["result"]["plots"]]
    not_mine = f.dispatch("g", "ada", "sellplot", [plot],
                          now=1007.0)
    assert not not_mine["ok"]


def test_support_triage_sla(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    urgent = f.dispatch(
        "g", "ada", "support",
        ["my", "wallet", "money", "disappeared", "urgent"],
        now=1000.0, op_id="sup1")
    t = urgent["result"]
    assert t["priority"] in ("P1", "P2")
    assert t["sla_due"] > 1000.0
    assert t["category"]
    triage = f.dispatch("g", "ada", "support", ["triage"],
                        role="admin", now=1001.0)
    assert triage["ok"] and triage["result"]["queue"]
    sla = f.dispatch("g", "ada", "support", ["sla"],
                     now=1000.0 + 90000)
    assert "breach" in sla["reply"].lower() or \
        sla["result"]["breached"]
    resolved = f.dispatch(
        "g", "ada", "support",
        ["resolve", t["ticket"], "checked", "ledger"],
        role="admin", now=1002.0, op_id="sup2")
    assert resolved["ok"]
    assert resolved["result"]["status"] == "resolved"


def test_heist_cities_and_taxes_fines(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    f.dispatch("g", "ada", "buy", ["gun"], now=1000.0,
               op_id="gun1")
    menu = f.dispatch("g", "ada", "heist", [], now=1001.0)
    assert menu["ok"] and "lagos" in menu["reply"].lower()
    quote = f.dispatch("g", "ada", "heist", ["lagos"],
                       now=1002.0)
    assert quote["ok"] and quote["result"]["quote"] is True
    assert quote["result"]["bust_probability"] > 0
    assert "heat" in quote["reply"].lower()
    assert quote["result"]["state"] == "lagos"
    bad = f.dispatch("g", "ada", "heist", ["atlantis"],
                     now=1003.0)
    assert not bad["ok"] and "lagos" in bad["reply"].lower()
    go = f.dispatch("g", "ada", "heist", ["ibadan", "go"],
                    now=1004.0, op_id="h1")
    assert go["ok"] and "busted" in go["result"]
    # taxes+fines: zero lines hidden, split receipt, heat real
    f.dispatch("g", "ada", "buyland", ["nigeria", "3"],
               now=2000.0, op_id="bl1")
    f.dispatch("g", "ada", "rent", [], now=2000.0 + 86400,
               op_id="r1")
    taxes = f.dispatch("g", "ada", "taxes", [],
                       now=2000.0 + 86400, op_id="tx1")
    assert taxes["ok"], taxes
    assert taxes["result"]["property_tax"] > 0
    assert "₦0" not in taxes["reply"]
    assert "FBI fines" not in taxes["reply"]  # zero line hidden
    split = taxes["result"]["paid_wallet"] + \
        taxes["result"]["paid_bank"]
    assert split == taxes["result"]["total"]


def test_travel_36_states_passport_president(tmp_path):
    assert len(STATES) == 37  # 36 states + FCT
    f = _f(tmp_path)
    _rich(f)
    reg = f.dispatch("g", "ada", "register", [], now=1000.0,
                     op_id="reg1")
    assert reg["result"]["home_state"] in STATES
    states = f.dispatch("g", "ada", "states", [], now=1001.0)
    assert len(states["result"]["states"]) == 37
    travel = f.dispatch("g", "ada", "travel", [], now=1002.0)
    assert travel["ok"] and "rivers" in travel["reply"].lower()
    home = reg["result"]["home_state"]
    free = f.dispatch("g", "ada", "travel", [home], now=1003.0,
                      op_id="tv1")
    assert free["ok"] and free["result"]["fare"] == 0
    other = "rivers" if home != "rivers" else "lagos"
    trip = f.dispatch("g", "ada", "travel", [other], now=1004.0,
                      op_id="tv2")
    assert trip["ok"] and trip["result"]["fare"] == 2500
    assert trip["result"]["state_economy"]["work_mult"] != 1.0 or \
        other == "rivers"
    # passport locked below Lvl10, ₦50k at Lvl10+
    locked = f.dispatch("g", "ada", "buypassport", [],
                        now=1005.0)
    assert not locked["ok"] and "10" in locked["reply"]
    for i in range(10):
        f.dispatch("g", "ada", "work", ["10"], now=1010.0 + i,
                   op_id=f"wk{i}")
    pp = f.dispatch("g", "ada", "buypassport", [], now=1100.0,
                    op_id="pp1")
    assert pp["ok"] and pp["result"]["cost"] == 50000
    f.dispatch("g", "ada", "deposit", ["800000"], now=1100.5,
               op_id="dep1")
    quote = f.dispatch("g", "ada", "visa", ["ghana"],
                       now=1101.0, op_id="vq1")
    assert quote["ok"] and quote["result"]["fee_taken"] == 0
    visa = f.dispatch("g", "ada", "visa", ["ghana", "confirm"],
                      now=1101.5, op_id="v1")
    assert visa["ok"] and visa["result"]["decision"] == \
        "approved"
    # wave11: cool countries ungated — Torch is odds bonus only
    cool = f.dispatch("g", "ada", "visa", ["monaco"], now=1102.0)
    assert cool["ok"] and cool["result"]["stage"] == "quote"
    for i in range(3):
        f.dispatch("g", "ada", "work", ["10"], now=1110.0 + i,
                   op_id=f"wkx{i}")
    torch = f.dispatch("g", "ada", "torchpass", [], now=1200.0,
                       op_id="tp1")
    assert torch["ok"], torch
    cool2 = f.dispatch("g", "ada", "visa",
                       ["monaco", "confirm"], now=1201.0,
                       op_id="v2")
    assert cool2["ok"] and cool2["result"]["decision"] == \
        "approved"
    # president + voted tax rate
    gov = f.dispatch("g", "ada", "gov", [], now=1202.0)
    assert gov["result"]["federal_tax_rate"] == 0.05
    f.dispatch("g", "ada", "vote", ["ada"], now=1203.0,
               op_id="vt1")
    f.dispatch("g", "bola", "vote", ["tax", "7"], now=1204.0,
               op_id="vt2")
    f.dispatch("g", "cana", "vote", ["tax", "7"], now=1205.0,
               op_id="vt3")
    gov2 = f.dispatch("g", "ada", "gov", [], now=1206.0)
    assert gov2["result"]["president"] == "ada"
    assert gov2["result"]["federal_tax_rate"] == 0.07


def test_wave7_census_wiring():
    for cmd in ("heist", "taxes", "apk", "modmake", "travel",
                "buypassport", "torchpass", "anticall",
                "antichannel", "antigroupstatus",
                "antiviewchannel", "sellplot", "giftplot",
                "upgrade", "bridgequeue", "councilspend"):
        assert cmd in FLOOR_COMMANDS, cmd
    from nomorals.arena.binding import FLOOR_KINDS
    assert len(FLOOR_KINDS) == len(FLOOR_COMMANDS)
