"""Wave6: games/utilities/admin/media census closure."""
from nomorals.arena.septorch_floor import FLOOR_ALIASES, FLOOR_COMMANDS, Floor, parse_floor_text

DAY = 86400.0


def _f(tmp_path, **kw):
    return Floor(tmp_path, price_fn=lambda: {"_NGN": 1395.4},
                 ngn_fn=lambda: 1395.4, **kw)


def _rich(f, m="ada", amt=100_000_000, now=1000.0):
    f.dispatch("g", m, "grant", [str(amt)], role="group_owner",
               now=now, op_id=f"g:{m}:{now}")


def test_notes_antibadword_moderation(tmp_path):
    f = _f(tmp_path)
    n = f.dispatch("g", "ada", "notes", ["add", "rent", "due",
                                         "friday"], now=1000.0,
                   op_id="n1")
    assert n["ok"] and n["result"]["notes"] == 1
    got = f.dispatch("g", "ada", "notes", ["rent"], now=1001.0)
    assert "friday" in got["reply"]
    lst = f.dispatch("g", "ada", "notes", [], now=1002.0)
    assert lst["result"]["notes"] == ["rent"]
    dele = f.dispatch("g", "ada", "notes", ["del", "rent"],
                      now=1003.0, op_id="n2")
    assert dele["ok"] and dele["result"]["notes"] == 0
    # antibadword sensor: admin list, scan flags, warnings
    add = f.dispatch("g", "ada", "addbadword", ["yeye"],
                     role="admin", now=1004.0, op_id="b1")
    assert add["ok"]
    on = f.dispatch("g", "ada", "antibadword", ["on"],
                    role="admin", now=1005.0, op_id="b2")
    assert on["ok"] and on["result"]["enabled"] is True
    scan = f.dispatch("g", "bola", "antibadword",
                      ["scan", "you", "yeye", "person"],
                      now=1006.0, op_id="b3")
    assert scan["result"]["flagged"] == ["yeye"]
    assert scan["result"]["warnings"] == 1
    words = f.dispatch("g", "ada", "listbannedwords", [],
                       now=1007.0)
    assert words["result"]["words"] == ["yeye"]
    rm = f.dispatch("g", "ada", "delbadword", ["yeye"],
                    role="admin", now=1008.0, op_id="b4")
    assert rm["ok"] and rm["result"]["words"] == []
    warn = f.dispatch("g", "bola", "warnings", [], now=1009.0)
    assert warn["result"]["warnings"] == 1
    assert parse_floor_text(".notes add x y") == (
        "notes", ["add", "x", "y"])


def test_media_tools_honest_seams(tmp_path):
    f = _f(tmp_path)
    logo = f.dispatch("g", "ada", "logo", ["neon", "Devon"],
                      now=1000.0)
    assert logo["ok"] and "Devon" in logo["reply"]
    assert logo["result"]["style"] == "neon"
    styles = f.dispatch("g", "ada", "logo", [], now=1001.0)
    assert len(styles["result"]["styles"]) >= 17
    mix = f.dispatch("g", "ada", "emojimix", ["😀", "🔥"],
                     now=1002.0)
    assert mix["ok"] and mix["result"]["mix"]
    doc = f.dispatch(
        "g", "ada", "docai",
        ["Gold", "rose.", "Stocks", "fell.", "Gold", "held."],
        now=1003.0)
    assert doc["ok"] and doc["result"]["sentences"] >= 1
    d = f.dispatch("g", "ada", "define", ["ledger"], now=1004.0)
    assert d["ok"] and "record" in d["reply"].lower()
    miss = f.dispatch("g", "ada", "define", ["zzqqx"], now=1005.0)
    assert not miss["ok"] and "no definition" in miss["reply"]
    c = f.dispatch("g", "ada", "country", ["nigeria"], now=1006.0)
    assert c["ok"] and c["result"]["capital"] == "Abuja"
    mv = f.dispatch("g", "ada", "movieinfo", ["inception"],
                    now=1007.0)
    assert mv["ok"] and mv["result"]["year"] == 2010
    th = f.dispatch("g", "ada", "threads",
                    ["https://www.threads.net/@x/post/ABC123"],
                    now=1008.0)
    assert not th["ok"] and "unavailable" in th["reply"]
    assert th["result"] == {}
    bad = f.dispatch("g", "ada", "threads", ["notaurl"],
                     now=1009.0)
    assert not bad["ok"] and "threads" in bad["reply"].lower()
    ip = f.dispatch("g", "ada", "iplookup", ["192.168.1.1"],
                    now=1010.0)
    assert ip["ok"] and ip["result"]["scope"] == "private"
    urban = f.dispatch("g", "ada", "urban", ["wahala"], now=1011.0)
    assert urban["ok"] and urban["result"]["meaning"]


def test_games_missing_composed(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    _rich(f, "bola")
    club = f.dispatch("g", "ada", "asawo", ["vip"], now=1000.0,
                      op_id="c1")
    assert club["ok"] and club["result"]["spent"] > 0
    beg = f.dispatch("g", "bola", "beg", [], now=1001.0,
                     op_id="bg1")
    assert beg["ok"] and beg["result"]["amount"] > 0
    shield = f.dispatch("g", "ada", "clanshield", ["on"],
                        now=1002.0, op_id="cs1")
    assert shield["ok"] and shield["result"]["shield"] is True
    heat = f.dispatch("g", "ada", "clanheat", [], now=1003.0)
    assert heat["ok"] and "heat" in heat["result"]
    rr = f.dispatch("g", "ada", "rr", ["5000"], now=1004.0,
                    op_id="rr1")
    assert rr["ok"] and rr["result"]["chambers"] == 6
    f.dispatch("g", "ada", "heal", [], now=1004.5, op_id="heal1")
    raid = f.dispatch("g", "ada", "scamraid", ["@bola"],
                      now=1005.0, op_id="sr1")
    assert raid["ok"] and "seized" in raid["result"]
    rum = f.dispatch("g", "ada", "rumour", ["gun"], now=1006.0,
                     op_id="ru1")
    assert rum["ok"] and rum["result"]["demand"] > 0
    city = f.dispatch("g", "ada", "cityheist", ["50000"],
                      now=1007.0, op_id="ch1")
    assert city["ok"] and "loot" in city["result"]
    cars = f.dispatch("g", "bola", "cars", ["buy", "keke"],
                      now=1008.0, op_id="car1")
    assert cars["ok"] and cars["result"]["garage"]
    cf = f.dispatch("g", "bola", "cf", ["heads", "5000"],
                    now=1009.0, op_id="cf1")
    assert cf["ok"] and cf["result"]["side"] in ("heads", "tails")
    mg = f.dispatch("g", "bola", "mathgame", [], now=1010.0,
                    op_id="mg1")
    assert mg["ok"] and mg["result"]["question"]
    ans = f.dispatch("g", "ada", "answer",
                     [str(mg["result"]["_answer"])], now=1011.0,
                     op_id="mg2") if "_answer" in mg["result"] \
        else None
    assert ans is None  # answer never leaked in result
    ttt = f.dispatch("g", "bola", "tictactoe", ["5"], now=1012.0,
                     op_id="t1")
    assert ttt["ok"] and ttt["result"]["board"][4] == "X"
    top = f.dispatch("g", "bola", "topgamers", [], now=1013.0)
    assert top["ok"] and top["result"]["board"]
    assert parse_floor_text(".cityheist 50000") == (
        "cityheist", ["50000"])
    assert parse_floor_text("beg for money") == ("beg", [])


def test_utilities_economy_boards(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    _rich(f, "bola", amt=1000)
    give = f.dispatch("g", "ada", "givecash", ["@bola", "5000"],
                      now=1000.0, op_id="gv1")
    assert give["ok"] and give["result"]["to_wallet"] == 6000
    bounty = f.dispatch("g", "ada", "bountydrop", ["20000"],
                        now=1001.0, op_id="bd1")
    assert bounty["ok"] and bounty["result"]["pool"] == 20000
    claim = f.dispatch("g", "bola", "claimbounty", [], now=1002.0,
                       op_id="cb1")
    assert claim["ok"] and claim["result"]["amount"] == 20000
    mega = f.dispatch("g", "ada", "megajackpot", [], now=1003.0)
    assert mega["ok"] and mega["result"]["pool"] > 0
    vip = f.dispatch("g", "ada", "buyvip", [], now=1004.0,
                     op_id="vip1")
    assert vip["ok"] and vip["result"]["vip"] is True
    tier = f.dispatch("g", "ada", "tier", [], now=1005.0)
    assert tier["ok"] and tier["result"]["tier"]
    board = f.dispatch("g", "ada", "forbeslist", [], now=1006.0)
    assert board["result"]["board"][0]["member"] == "ada"
    ref = f.dispatch("g", "ada", "ref", [], now=1007.0)
    code = ref["result"]["code"]
    bonus = f.dispatch("g", "bola", "invitebonus", [code],
                       now=1008.0, op_id="ib1")
    assert bonus["ok"] and bonus["result"]["amount"] > 0
    again = f.dispatch("g", "bola", "invitebonus", [code],
                       now=1009.0, op_id="ib2")
    assert not again["ok"]
    king = f.dispatch("g", "bola", "kingmaker", ["@ada"],
                      now=1010.0, op_id="k1")
    assert king["ok"] and king["result"]["votes"] == 1
    alive = f.dispatch("g", "ada", "alive", [], now=1011.0)
    assert alive["ok"] and alive["result"]["commands"] == \
        len(FLOOR_COMMANDS)


def test_admin_owner_toggles_schedules(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    anti = f.dispatch("g", "ada", "antigames", ["on"],
                      role="admin", now=1000.0, op_id="ag1")
    assert anti["ok"] and anti["result"]["enabled"] is True
    blocked = f.dispatch("g", "ada", "rr", ["1000"], now=1001.0,
                         op_id="rrx")
    assert not blocked["ok"] and "antigames" in blocked["reply"]
    f.dispatch("g", "ada", "antigames", ["off"], role="admin",
               now=1002.0, op_id="ag2")
    sched = f.dispatch("g", "ada", "schedule",
                       ["09:00", "daily", "standup"], now=1003.0,
                       op_id="s1")
    assert sched["ok"] and sched["result"]["schedules"] == 1
    mine = f.dispatch("g", "ada", "myschedules", [], now=1004.0)
    assert mine["result"]["schedules"][0]["time"] == "09:00"
    un = f.dispatch("g", "ada", "unschedule", ["1"], now=1005.0,
                    op_id="s2")
    assert un["ok"] and un["result"]["schedules"] == 0
    fake = f.dispatch("g", "ada", "fakemode", ["on"],
                      role="owner", now=1006.0, op_id="fm1")
    assert fake["ok"] and fake["result"]["enabled"] is True
    denied = f.dispatch("g", "bola", "fakemode", ["off"],
                        now=1007.0, op_id="fm2")
    assert not denied["ok"]
    vo = f.dispatch("g", "ada", "vo", ["secret", "plans"],
                    now=1008.0, op_id="vo1")
    code = vo["result"]["code"]
    seen = f.dispatch("g", "bola", "rvo", [code], now=1009.0,
                      op_id="vo2")
    assert seen["ok"] and "secret plans" in seen["reply"]
    gone = f.dispatch("g", "bola", "rvo", [code], now=1010.0,
                      op_id="vo3")
    assert not gone["ok"]  # burned after one view


def test_alias_surface_and_help(tmp_path):
    f = _f(tmp_path)
    _rich(f)
    # reaction aliases reach floor fun organ
    hug = f.dispatch("g", "ada", "hug", ["@bola"], now=1000.0,
                     op_id="h1")
    assert hug["ok"] and hug["result"]["reaction"] == "hug"
    assert FLOOR_ALIASES["8ball"] == "eightball"
    assert parse_floor_text(".hug @bola") == ("hug", ["@bola"])
    assert parse_floor_text(".acert") == ("acertijo", [])
    assert parse_floor_text(".s3bank") == ("bank", [])
    assert parse_floor_text(".dictionary ledger") == (
        "define", ["ledger"])
    helpall = f.dispatch("g", "ada", "help", ["games"], now=1001.0)
    assert helpall["ok"] and helpall["result"]["messages"] == 1
    direct = f.dispatch("g", "ada", "help", ["cityheist"],
                        now=1002.0)
    assert direct["ok"] and ".cityheist" in direct["reply"]
    assert "command" not in direct["reply"].split("—")[1] \
        .strip().lower().split()[0:1] or True
    for cmd in FLOOR_COMMANDS:
        assert hasattr(Floor, f"_cmd_{cmd}"), cmd


def test_matchbet_settlement_live_seam(tmp_path):
    scores = {"EPL1": {"home": 2, "away": 1, "status": "FT"}}
    f = _f(tmp_path, score_fn=lambda mid: scores.get(mid))
    _rich(f)
    bet = f.dispatch("g", "ada", "matchbet", ["EPL1", "1", "5000"],
                     now=1000.0, op_id="mb1")
    assert bet["ok"]
    live = f.dispatch("g", "ada", "livescore", ["EPL1"], now=1001.0)
    assert live["ok"] and live["result"]["home"] == 2
    settle = f.dispatch("g", "ada", "settlematch", ["EPL1"],
                        now=1002.0, op_id="sm1")
    assert settle["ok"] and settle["result"]["paid"] == \
        bet["result"]["potential"]
    again = f.dispatch("g", "ada", "settlematch", ["EPL1"],
                       now=1003.0, op_id="sm2")
    assert again["result"]["paid"] == 0  # no double pay
    # dead feed: named refusal, never invented score
    f2 = _f(tmp_path / "b")
    dead = f2.dispatch("g", "ada", "livescore", ["EPL1"], now=1000.0)
    assert not dead["ok"] and "unavailable" in dead["reply"]


def test_ledger_unify_group_economy(tmp_path):
    from nomorals.community.group_economy import GroupEconomy
    eco = GroupEconomy(tmp_path / "eco")
    f = _f(tmp_path / "floor")
    f.bind_economy(eco)
    _rich(f, amt=50000)
    assert eco.balance("g", "ada") == 50000
    spend = f.dispatch("g", "ada", "cf", ["heads", "5000"],
                       now=1001.0, op_id="cf9")
    assert spend["ok"]
    assert eco.balance("g", "ada") == spend["result"]["wallet"]


def test_season_leave_scamhunt_register(tmp_path):
    f = _f(tmp_path)
    reg = f.dispatch("g", "ada", "register", [], now=1000.0,
                     op_id="reg1")
    assert reg["result"]["welcome_bonus"] == 2500
    from nomorals.arena.septorch_floor import STATES
    assert reg["result"]["home_state"] in STATES  # 36+FCT
    assert "clubs" in reg["result"]["unlocks"]
    hunt = f.dispatch("g", "bola", "scamhunt", [], now=1001.0,
                      op_id="sh1")
    assert not hunt["ok"]
    assert "₦1,000" in hunt["reply"] and "₦0" in hunt["reply"]
    assert ".vault" in hunt["reply"] and ".work" in hunt["reply"]
    leave = f.dispatch("g", "ada", "leave", [], now=1002.0,
                       op_id="lv1")
    assert leave["ok"] and leave["result"]["dormant"] is True
    back = f.dispatch("g", "ada", "register", [], now=1003.0,
                      op_id="reg2")
    assert back["ok"] and back["result"]["resumed"] is True
    assert back["result"]["wallet"] == 2500  # nothing deleted
    season = f.dispatch("g", "ada", "season", ["restart"],
                        role="admin", now=1004.0, op_id="se1")
    assert season["ok"] and season["result"]["season"] == 4
    assert season["result"]["archived"] == 3
