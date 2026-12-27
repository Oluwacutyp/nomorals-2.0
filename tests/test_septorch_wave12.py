"""Wave12 elections: full cycle vs Septorch voting centre."""
from nomorals.arena.septorch_floor import FLOOR_COMMANDS, Floor, parse_floor_text


def _f(tmp_path):
    return Floor(tmp_path, price_fn=lambda: {"_NGN": 1395.4},
                 ngn_fn=lambda: 1395.4)


def _rich(f, member, amt=5_000_000, now=1000.0):
    f.dispatch("g", member, "grant", [str(amt)],
               role="group_owner", now=now,
               op_id=f"grant-{member}")


def test_pres_cycle_tally_buttons_manifesto_enacted(tmp_path):
    f = _f(tmp_path)
    for m in ("ada", "bola", "cana", "dada"):
        _rich(f, m)
    r1 = f.dispatch("g", "ada", "pres",
                    ["run", "3", "Lower", "Taxes", "Strong", "Naira"],
                    now=2000.0, op_id="run-ada")
    assert r1["ok"], r1
    assert r1["result"]["candidate"]["tax_pct"] == 3
    r2 = f.dispatch("g", "bola", "pres",
                    ["run", "9", "Build", "Everything"],
                    now=2001.0, op_id="run-bola")
    assert r2["ok"], r2
    # one position only: ada cannot also run for governor
    both = f.dispatch("g", "ada", "gov",
                      ["run", "lagos", "Lagos", "First"],
                      now=2002.0, op_id="run-ada-gov")
    assert not both["ok"] and "ONE POSITION" in both["reply"]
    # endorse by number, self-endorse refused, invalid named
    en = f.dispatch("g", "cana", "pres", ["endorse", "1"],
                    now=2003.0, op_id="en1")
    assert en["ok"] and en["result"]["pop_bonus"] >= 1
    self_en = f.dispatch("g", "ada", "pres", ["endorse", "1"],
                         now=2004.0, op_id="en-self")
    assert not self_en["ok"] and "yourself" in self_en["reply"]
    bad = f.dispatch("g", "cana", "pres", ["endorse", "99"],
                     now=2005.0, op_id="en-bad")
    assert not bad["ok"] and "ada" in bad["reply"]
    # campaign actions: different costs/effects, cooldown named
    rally = f.dispatch("g", "ada", "pres", ["campaign", "rally"],
                       now=2010.0, op_id="rally1")
    assert rally["ok"] and rally["result"]["cost"] == 50000
    assert rally["result"]["clout"] >= 10
    again = f.dispatch("g", "ada", "pres", ["campaign", "rally"],
                       now=2020.0, op_id="rally2")
    assert not again["ok"] and "cooldown" in again["reply"]
    townhall = f.dispatch("g", "bola", "pres",
                          ["campaign", "townhall"],
                          now=2011.0, op_id="th1")
    assert townhall["ok"] and townhall["result"]["cost"] == 20000
    # ballots: one citizen one ballot, movable, council may vote
    v1 = f.dispatch("g", "cana", "vote", ["pres", "1"],
                    now=2100.0, op_id="v1")
    assert v1["ok"], v1
    v2 = f.dispatch("g", "dada", "vote", ["@ada"],
                    role="council", now=2101.0, op_id="v2")
    assert v2["ok"], v2
    dup = f.dispatch("g", "cana", "vote", ["pres", "1"],
                     now=2102.0, op_id="v1")
    assert dup.get("duplicate") is True
    centre = f.dispatch("g", "cana", "pres", [], now=2200.0)
    assert centre["ok"]
    assert "█" in centre["reply"]  # live tally bars
    rows = centre["result"]["candidates"]
    assert rows[0]["member"] == "ada" and rows[0]["votes"] == 2
    labels = [row["title"] for s in
              centre["menu"]["whatsapp"]["sections"]
              for row in s["rows"]]
    assert any("Vote" in x for x in labels)
    # close (admin) -> winner, manifesto tax enacted, history
    close = f.dispatch("g", "ada", "pres", ["close"],
                       role="group_owner", now=2300.0,
                       op_id="close1")
    assert close["ok"], close
    assert close["result"]["winner"] == "ada"
    assert close["result"]["federal_tax_rate"] == 0.03
    gov = f.dispatch("g", "cana", "gov", [], now=2301.0)
    assert gov["result"]["president"] == "ada"
    assert gov["result"]["federal_tax_rate"] == 0.03
    hist = f.dispatch("g", "cana", "pres", ["history"],
                      now=2302.0)
    assert hist["result"]["history"][0]["winner"] == "ada"
    # enacted tax really hits work pay (3%, not old 5%)
    f.dispatch("g", "cana", "apply", ["hustler"], now=2400.0,
               op_id="job1")
    work = f.dispatch("g", "cana", "work", [], now=2401.0,
                      op_id="work1")
    assert work["result"]["federal_tax"] == int(
        work["result"]["gross"] * 0.03)


def test_gov_all_states_debate_poll_referendum(tmp_path):
    f = _f(tmp_path)
    for m in ("ada", "bola", "cana", "dada", "efe"):
        _rich(f, m)
    centre = f.dispatch("g", "ada", "gov", ["states"],
                        now=2000.0)
    assert centre["ok"]
    assert len(centre["result"]["states"]) == 37  # 36 + FCT
    run = f.dispatch("g", "ada", "gov",
                     ["run", "ekiti", "2", "Ekiti", "Rises"],
                     now=2001.0, op_id="gov-ada")
    assert run["ok"], run
    run2 = f.dispatch("g", "bola", "gov",
                      ["run", "ekiti", "6", "Roads", "First"],
                      now=2002.0, op_id="gov-bola")
    assert run2["ok"], run2
    bad_state = f.dispatch("g", "cana", "gov",
                           ["run", "atlantis", "Nope"],
                           now=2003.0, op_id="gov-bad")
    assert not bad_state["ok"] and "ekiti" in bad_state["reply"]
    # debate statement + poll, one poll ballot movable
    deb = f.dispatch("g", "ada", "debate",
                     ["gov", "ekiti", "say", "Tax", "down,",
                      "schools", "up"],
                     now=2100.0, op_id="deb1")
    assert deb["ok"], deb
    poll = f.dispatch("g", "cana", "debate",
                      ["poll", "gov", "ekiti", "ada"],
                      now=2101.0, op_id="poll1")
    assert poll["ok"] and poll["result"]["poll"]["ada"] == 1
    poll2 = f.dispatch("g", "cana", "debate",
                       ["poll", "gov", "ekiti", "bola"],
                       now=2102.0, op_id="poll2")
    assert poll2["result"]["poll"] == {"bola": 1}
    # gov ballot + close enacts state tax
    f.dispatch("g", "cana", "vote", ["gov", "ekiti", "ada"],
               now=2200.0, op_id="gv1")
    f.dispatch("g", "dada", "vote", ["gov", "ekiti", "ada"],
               now=2201.0, op_id="gv2")
    close = f.dispatch("g", "ada", "gov", ["close", "ekiti"],
                       role="group_owner", now=2300.0,
                       op_id="gov-close")
    assert close["ok"] and close["result"]["winner"] == "ada"
    assert close["result"]["state_tax_rate"] == 0.02
    # referendum: propose tax law, yes/no, enact on pass
    prop = f.dispatch("g", "bola", "referendum",
                      ["propose", "tax", "4", "Cut", "federal",
                       "tax", "to", "4%?"],
                      now=2400.0, op_id="ref1")
    assert prop["ok"], prop
    f.dispatch("g", "cana", "referendum", ["yes"], now=2401.0,
               op_id="ref-y1")
    f.dispatch("g", "dada", "referendum", ["yes"], now=2402.0,
               op_id="ref-y2")
    f.dispatch("g", "efe", "referendum", ["no"], now=2403.0,
               op_id="ref-n1")
    rclose = f.dispatch("g", "ada", "referendum", ["close"],
                        role="group_owner", now=2500.0,
                        op_id="ref-close")
    assert rclose["ok"] and rclose["result"]["passed"] is True
    assert rclose["result"]["federal_tax_rate"] == 0.04


def test_impeach_threshold_recall_term_limit(tmp_path):
    f = _f(tmp_path)
    for m in ("ada", "bola", "cana", "dada", "efe", "femi"):
        _rich(f, m)
    f.dispatch("g", "ada", "pres", ["run", "5", "Steady"],
               now=2000.0, op_id="r1")
    f.dispatch("g", "bola", "vote", ["ada"], now=2001.0,
               op_id="v1")
    f.dispatch("g", "ada", "pres", ["close"],
               role="group_owner", now=2002.0, op_id="c1")
    # incumbent cannot sign own impeachment
    own = f.dispatch("g", "ada", "impeach", ["pres"],
                     now=2100.0, op_id="imp-own")
    assert not own["ok"]
    for i, m in enumerate(("bola", "cana", "dada")):
        out = f.dispatch("g", m, "impeach", ["pres"],
                         now=2101.0 + i, op_id=f"imp{i}")
        assert out["ok"], out
    assert out["result"]["recall_open"] is True
    assert out["result"]["threshold"] == 3
    f.dispatch("g", "bola", "impeach", ["vote", "yes"],
               now=2200.0, op_id="rv1")
    f.dispatch("g", "cana", "impeach", ["vote", "yes"],
               now=2201.0, op_id="rv2")
    f.dispatch("g", "dada", "impeach", ["vote", "no"],
               now=2202.0, op_id="rv3")
    close = f.dispatch("g", "ada", "impeach", ["close"],
                       role="group_owner", now=2300.0,
                       op_id="imp-close")
    assert close["ok"] and close["result"]["removed"] is True
    gov = f.dispatch("g", "bola", "gov", [], now=2301.0)
    assert gov["result"]["president"] in (None, "vacant",
                                          "vacant — .vote @user")
    # term limit: two wins then run refused
    for cycle in range(2):
        base = 3000.0 + cycle * 1000
        r = f.dispatch("g", "bola", "pres",
                       ["run", "5", f"Term{cycle}"],
                       now=base, op_id=f"tr{cycle}")
        assert r["ok"], r
        f.dispatch("g", "cana", "vote", ["bola"], now=base + 1,
                   op_id=f"tv{cycle}")
        f.dispatch("g", "ada", "pres", ["close"],
                   role="group_owner", now=base + 2,
                   op_id=f"tc{cycle}")
    third = f.dispatch("g", "bola", "pres", ["run", "5", "Again"],
                       now=6000.0, op_id="tr3")
    assert not third["ok"] and "term limit" in third["reply"]


def test_elections_nl_dot_tap_census(tmp_path):
    assert parse_floor_text(".pres run 3 Lower Taxes")[0] == "pres"
    assert parse_floor_text(".gov run ekiti Rise")[0] == "gov"
    assert parse_floor_text(".referendum yes") == (
        "referendum", ["yes"])
    assert parse_floor_text(".impeach pres")[0] == "impeach"
    assert parse_floor_text("run for president lower taxes")[0] \
        == "pres"
    assert parse_floor_text("vote for @ada for president")[0] \
        == "vote"
    assert parse_floor_text("impeach the president")[0] == "impeach"
    assert parse_floor_text("floor:vote:pres:ada") == (
        "vote", ["pres", "ada"])
    for cmd in ("pres", "referendum", "impeach", "debate"):
        assert cmd in FLOOR_COMMANDS, cmd
    assert len(FLOOR_COMMANDS) == len(set(FLOOR_COMMANDS))
    from nomorals.arena.binding import FLOOR_KINDS
    assert len(FLOOR_KINDS) == len(FLOOR_COMMANDS)
