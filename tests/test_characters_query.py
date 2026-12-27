"""Wave 146: characters parity composition."""
from nomorals.tools.characters import (
    CHARACTERS_QUERY_ACTIONS,
    characters_query,
    format_characters_query,
)


def _organ(action, target="", text="", n=1):
    if action == "list":
        return "\n".join(f"🎭 C{i} [guest] — warm" for i in range(5))
    if action == "cast":
        return ("🎬 casting for 'podcast_host':\n"
                "  • Ada (0.90) — warm\n  • Bola (0.80) — witty")
    if action in ("talk", "arc", "learned", "direct"):
        if target == "Ghost":
            return f"no character named '{target}'."
        return f"🎭 {target}: hello"
    if action == "create":
        return f"🎭 {target} is alive."
    return f"{action} ok"


def test_home_catalogue_paged_no_repeat():
    a = characters_query("home", limit=5, organ=_organ)
    b = characters_query("home", limit=5, offset=5, organ=_organ)
    assert a["ok"] and a["has_more"] and a["total"] == 12
    assert not {r["name"] for r in a["catalogue"]} & \
        {r["name"] for r in b["catalogue"]}
    assert "list" in format_characters_query(a)


def test_presets_paged():
    out = characters_query("presets", limit=3, offset=3)
    assert out["ok"] and out["count"] == 3 and out["total"] >= 6
    assert "role=" in format_characters_query(out) or \
        ":" in format_characters_query(out)


def test_list_and_status_paged_via_organ():
    out = characters_query("list", limit=2, offset=4, organ=_organ)
    assert out["ok"] and out["count"] == 1 and out["total"] == 5
    assert not out["has_more"] and not out["bank_empty"]
    st = characters_query("status", limit=2, organ=_organ)
    assert st["ok"] and st["catalogue"]


def test_cast_picks_paged():
    out = characters_query("cast", target="podcast_host", n=2,
                           limit=1, organ=_organ)
    assert out["ok"] and out["count"] == 1 and out["total"] == 2
    assert out["has_more"] and "Ada" in out["picks"][0]["line"]


def test_validation_before_organ():
    calls = []
    def spy(*a, **k):
        calls.append(a)
        return "x"
    for kw in ({"action": "bogus"}, {"action": "talk"},
               {"action": "scene", "target": "Ada"},
               {"action": "list", "limit": True},
               {"action": "list", "offset": -1},
               {"action": "cast", "n": 0},
               {"action": "list", "target": 3}):
        out = characters_query(organ=spy, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input"
    assert calls == []


def test_not_found_and_unavailable_honest():
    out = characters_query("talk", target="Ghost", organ=_organ)
    assert not out["ok"] and out["error_kind"] == "not_found"
    empty = characters_query(
        "cast", organ=lambda *a, **k: "the character bank is empty.")
    assert not empty["ok"] and empty["error_kind"] == "unavailable"


def test_writes_flagged_and_format():
    out = characters_query("create", target="Ada", text="a host",
                           organ=_organ)
    assert out["ok"] and out["write"] is True
    assert "Ada is alive" in format_characters_query(out)
    assert set(CHARACTERS_QUERY_ACTIONS) >= {"status", "list",
                                             "create", "podcast"}
