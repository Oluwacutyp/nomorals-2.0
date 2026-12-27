"""Wave14 support: instant state diagnosis, auto-compensation
for proven bugs, thread, SLA countdown, resolution proof +
tag, rating, duplicate merge, priority by impact."""
import json

from nomorals.arena.septorch_floor import Floor, parse_floor_text


def _f(tmp_path):
    return Floor(tmp_path, price_fn=lambda: {"_NGN": 1395.4},
                 ngn_fn=lambda: 1395.4)


def _seed_math_bug(f, member="ada"):
    # solved impossible challenge, table left open past expiry,
    # reward never paid — the SUP-ESMW shape
    f.dispatch("g", member, "grant", ["5000"],
               role="group_owner", now=900.0, op_id=f"g{member}")
    path = f._path("g")
    state = json.loads(path.read_text("utf-8"))
    state["players"][member]["pending_game"] = {
        "kind": "math", "secret": 6, "answer_given": "6",
        "solved": True, "status": "open", "paid": False,
        "reward": 100000, "xp_reward": 2500,
        "expires_at": 950.0, "tries": 1}
    path.write_text(json.dumps(state), "utf-8")


def test_math_bug_diagnosed_compensated_once_closed(tmp_path):
    f = _f(tmp_path)
    _seed_math_bug(f)
    out = f.dispatch(
        "g", "ada", "support",
        ["the", "maths", "challenge", "doesn't", "register", "maths", "that", "are", "already", "solved,", "the", "table", "remains", "open", "and", "only", "closes", "after", "the", "time", "out", "should", "fix", "that"],
        now=1000.0, op_id="sup1")
    assert out["ok"], out
    r = out["result"]
    assert r["diagnosis"]["verdict"] == "proven_bug"
    assert r["compensation"] == {"cash": 100000, "xp": 2500,
                                 "paid_at": 1000.0,
                                 "reason": r["compensation"]["reason"]}
    assert r["status"] == "resolved"
    assert r["wallet"] == 105000
    assert r["notify"]["tag"] == "ada"
    assert "100,000" in out["reply"]
    assert "diagnosis" in out["reply"].lower()
    # duplicate report merges, never pays twice
    dup = f.dispatch(
        "g", "ada", "support",
        ["maths", "challenge", "solved", "not", "registered", "table", "open"],
        now=1001.0, op_id="sup2")
    assert dup["ok"] and dup["result"]["merged_into"] == r["ticket"]
    assert dup["result"]["wallet"] == 105000
    tickets = f.dispatch("g", "ada", "tickets", [], now=1002.0)
    assert len(tickets["result"]["tickets"]) == 1


def test_priority_by_impact_and_sla_countdown(tmp_path):
    f = _f(tmp_path)
    big = f.dispatch("g", "ada", "support",
                     ["2", "million", "disappeared", "from", "my", "wallet"],
                     now=1000.0, op_id="big1")
    assert big["result"]["priority"] == "P1"
    assert big["result"]["impact"] >= 2_000_000
    assert big["result"]["sla_hours"] <= 1
    small = f.dispatch("g", "bob", "support",
                       ["how", "do", "I", "change", "my", "nickname"],
                       now=1000.0, op_id="small1")
    assert small["result"]["priority"] == "P3"
    lst = f.dispatch("g", "ada", "tickets", [], now=1600.0)
    t = lst["result"]["tickets"][0]
    assert t["sla_remaining"] == big["result"]["sla_due"] - 1600.0
    assert "left" in lst["reply"] or "SLA" in lst["reply"]
    detail = f.dispatch("g", "ada", "tickets",
                        [big["result"]["ticket"]], now=1600.0)
    assert detail["ok"]
    assert detail["result"]["ticket"]["id"] == big["result"]["ticket"]
    assert detail["result"]["sla_remaining"] > 0


def test_thread_reply_resolve_proof_tag_rating(tmp_path):
    f = _f(tmp_path)
    out = f.dispatch("g", "ada", "support",
                     ["my", "land", "rent", "did", "not", "arrive"],
                     now=1000.0, op_id="t1")
    tid = out["result"]["ticket"]
    rep = f.dispatch("g", "ada", "support",
                     ["reply", tid, "it", "was", "plot", "VI-3"],
                     now=1010.0, op_id="r1")
    assert rep["ok"] and rep["result"]["thread"][-1]["text"] == \
        "it was plot VI-3"
    assert rep["result"]["awaiting"] == "dev"
    # stranger cannot reply or rate
    no = f.dispatch("g", "eve", "support",
                    ["reply", tid, "me too"], now=1011.0, op_id="r2")
    assert not no["ok"]
    res = f.dispatch("g", "mod", "support",
                     ["resolve", tid, "rent", "re-credited"],
                     role="admin", now=1020.0, op_id="res1")
    assert res["ok"], res
    assert res["result"]["notify"]["tag"] == "ada"
    assert res["result"]["proof"]["note"] == "rent re-credited"
    assert "wallet" in res["result"]["proof"]["state_after"]
    assert "@ada" in res["reply"]
    rate = f.dispatch("g", "ada", "support",
                      ["rate", tid, "5"], now=1030.0, op_id="rate1")
    assert rate["ok"] and rate["result"]["rating"] == 5
    again = f.dispatch("g", "ada", "support",
                       ["rate", tid, "1"], now=1031.0, op_id="rate2")
    assert not again["ok"]


def test_admin_merge_and_unproven_no_compensation(tmp_path):
    f = _f(tmp_path)
    a = f.dispatch("g", "ada", "support",
                   ["slots", "button", "broken", "on", "spin"],
                   now=1000.0, op_id="a1")
    b = f.dispatch("g", "bob", "support",
                   ["slots", "spin", "button", "not", "working"],
                   now=1001.0, op_id="b1")
    assert a["result"]["compensation"] is None
    assert a["result"]["diagnosis"]["verdict"] in (
        "unproven", "no_bug_found")
    m = f.dispatch("g", "mod", "support",
                   ["merge", b["result"]["ticket"],
                    a["result"]["ticket"]],
                   role="admin", now=1002.0, op_id="m1")
    assert m["ok"] and m["result"]["merged_into"] == \
        a["result"]["ticket"]
    bob = f.dispatch("g", "bob", "tickets", [], now=1003.0)
    assert bob["result"]["tickets"][0]["status"] == "merged"


def test_wave14_nl_dot_tap(tmp_path):
    assert parse_floor_text(".support maths solved not paid") == (
        "support", ["maths", "solved", "not", "paid"])
    assert parse_floor_text("my tickets") == ("tickets", [])
    assert parse_floor_text("floor:tickets") == ("tickets", [])
    f = _f(tmp_path)
    out = f.dispatch("g", "ada", "support",
                     ["help", "me", "my", "wallet", "is", "locked"],
                     now=1000.0, op_id="n1")
    labels = [row["title"] for s in
              out["menu"]["whatsapp"]["sections"]
              for row in s["rows"]]
    assert any("My Tickets" in x for x in labels)
    assert any("Games Hub" in x for x in labels)
