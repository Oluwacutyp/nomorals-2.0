"""Wave13 math challenge: solved answer registers INSTANTLY,
closes table, pays once (Septorch bug: table stayed open till
timeout, reward lost)."""
from nomorals.arena.septorch_floor import (
    FLOOR_COMMANDS,
    MATH_LADDER,
    Floor,
    math_question,
    parse_floor_text,
)


def _f(tmp_path):
    return Floor(tmp_path, price_fn=lambda: {"_NGN": 1395.4},
                 ngn_fn=lambda: 1395.4)


def test_impossible_challenge_shape(tmp_path):
    assert MATH_LADDER["impossible"] == {
        "seconds": 90, "reward": 100000, "xp": 2500,
        "attempts": 3}
    f = _f(tmp_path)
    out = f.dispatch("g", "ada", "mathgame", ["impossible"],
                     now=1000.0, op_id="m1")
    assert out["ok"], out
    r = out["result"]
    assert r["difficulty"] == "impossible"
    assert r["seconds"] == 90 and r["reward"] == 100000
    assert r["xp"] == 2500 and r["table"] == "open"
    assert r["category"] and r["question"]
    assert r["messages"] == 1 and r["edit_in_place"] is True
    assert r["timer_frames"]  # edited-message countdown frames
    assert "90" in out["reply"] and "100,000" in out["reply"]


def test_solved_answer_registers_instant_closes_pays_once(tmp_path):
    f = _f(tmp_path)
    f.dispatch("g", "ada", "mathgame", ["impossible"],
                     now=1000.0, op_id="m1")
    secret = math_question("impossible", "ada", 1000.0)["answer"]
    # another member replies bare number: registers instantly
    win = f.dispatch("g", "bola", "answer", [str(secret)],
                     now=1010.0, op_id="a1")
    assert win["ok"] and win["result"]["correct"] is True
    assert win["result"]["table"] == "closed"
    assert win["result"]["closed_instantly"] is True
    assert win["result"]["prize"] == 100000
    assert win["result"]["xp_gained"] == 2500
    assert win["result"]["explanation"]
    assert win["result"]["streak"] == 1
    wallet = win["result"]["wallet"]
    # duplicate op_id: receipt, no double pay
    dup = f.dispatch("g", "bola", "answer", [str(secret)],
                     now=1010.0, op_id="a1")
    assert dup.get("duplicate") is True
    # late correct answer after close: refused, no pay
    late = f.dispatch("g", "ada", "answer", [str(secret)],
                      now=1011.0, op_id="a2")
    assert not late["ok"] or late["result"].get("prize", 0) == 0
    board = f.dispatch("g", "bola", "mathboard", [], now=1012.0)
    assert board["result"]["leaders"][0]["member"] == "bola"
    assert board["result"]["leaders"][0]["wins"] == 1
    w = f.dispatch("g", "bola", "wallet", [], now=1013.0)
    assert w["result"]["wallet"] == wallet


def test_wrong_attempts_limited_then_table_closes(tmp_path):
    f = _f(tmp_path)
    f.dispatch("g", "ada", "mathgame", ["hard"],
                     now=1000.0, op_id="m1")
    secret = math_question("hard", "ada", 1000.0)["answer"]
    for i in range(3):
        r = f.dispatch("g", "ada", "answer", [str(secret + 999)],
                       now=1001.0 + i, op_id=f"w{i}")
        assert r["result"]["correct"] is False
    assert r["result"]["table"] == "closed"
    assert r["result"]["explanation"]
    assert r["result"]["streak"] == 0


def test_timeout_closes_with_explanation_no_pay(tmp_path):
    f = _f(tmp_path)
    f.dispatch("g", "ada", "mathgame", ["easy"],
                     now=1000.0, op_id="m1")
    secret = math_question("easy", "ada", 1000.0)["answer"]
    late = f.dispatch("g", "ada", "answer", [str(secret)],
                      now=1000.0 + 31, op_id="a1")
    assert late["result"]["correct"] is False
    assert late["result"]["table"] == "closed"
    assert late["result"]["timed_out"] is True
    assert late["result"]["explanation"]


def test_categories_and_ladder(tmp_path):
    f = _f(tmp_path)
    cats = set()
    for i in range(12):
        out = f.dispatch("g", "ada", "mathgame", ["impossible"],
                         now=2000.0 + i * 100, op_id=f"c{i}")
        cats.add(out["result"]["category"])
        # close each table by solving
        f.dispatch("g", "ada", "answer",
                   [str(math_question("impossible", "ada", 2000.0 + i * 100)["answer"])],
                   now=2001.0 + i * 100, op_id=f"ca{i}")
    assert len(cats) >= 3, cats
    for diff in ("easy", "medium", "hard", "impossible"):
        assert diff in MATH_LADDER
    assert (MATH_LADDER["easy"]["reward"]
            < MATH_LADDER["impossible"]["reward"])


def test_wave13_nl_dot_tap_census(tmp_path):
    assert parse_floor_text(".mathgame impossible") == (
        "mathgame", ["impossible"])
    assert parse_floor_text(".mathboard") == ("mathboard", [])
    assert parse_floor_text("math challenge impossible") == (
        "mathgame", ["impossible"])
    assert parse_floor_text("114") == ("answer", ["114"])
    assert "mathboard" in FLOOR_COMMANDS
    from nomorals.arena.binding import FLOOR_KINDS
    assert len(FLOOR_KINDS) == len(FLOOR_COMMANDS) == 300
