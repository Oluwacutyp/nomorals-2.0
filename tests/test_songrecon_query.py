"""Wave 162: songrecon parity composition."""
from nomorals.tools.songrecon import (
    format_songrecon_query, songrecon_query)


def _runner(calls):
    def run(action, audio, title, artist):
        calls.append((action, audio, title, artist))
        if action == "catalog":
            return {"ok": True, "tracks": 3, "hashes": 42,
                    "version": "v1", "text": "catalog text"}
        if action == "enroll":
            return {"ok": True, "title": title, "hashes": 9,
                    "melody": {}, "text": "enrolled"}
        if action == "match":
            return {"ok": False, "stage": "no_match",
                    "reason": "no local match", "receipt": {},
                    "text": "no local match"}
        return {"ok": True, "stage": "local", "artist": "Ada",
                "title": "Lagos Nights", "score": 0.8,
                "receipt": {"artist": "Ada"}, "text": "Ada — Lagos"}
    return run


def test_status_no_touch():
    calls = []
    out = songrecon_query(runner=_runner(calls))
    assert out["ok"] and "identify" in out["actions"]
    assert "audd" in out["stages"] and calls == []
    assert "SongRecon:" in format_songrecon_query(out)


def test_paging_no_repeat_skip():
    a = songrecon_query("actions", limit=3, offset=0)
    b = songrecon_query("actions", limit=3, offset=3)
    names = [r["name"] for r in a["catalogue"] + b["catalogue"]]
    assert len(names) == len(set(names)) == 6
    assert a["has_more"] and a["total"] == 9
    s = songrecon_query("stages", limit=2, offset=4)
    assert s["count"] == 1 and not s["has_more"]


def test_validation_before_touch():
    calls = []
    for kw in ({"action": "bogus"}, {"action": "identify"},
               {"action": "match", "audio": 5},
               {"action": "actions", "limit": True},
               {"action": "actions", "offset": -1}):
        out = songrecon_query(runner=_runner(calls), **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input"
    assert calls == []


def test_workspace_confinement(tmp_path):
    calls = []
    out = songrecon_query("identify", home=str(tmp_path),
                          audio="../escape.wav",
                          runner=_runner(calls))
    assert not out["ok"] and "escapes" in out["error"]
    assert calls == []
    out = songrecon_query("identify", home=str(tmp_path),
                          audio="clip.wav", runner=_runner(calls))
    assert out["ok"] and calls[0][1].endswith(
        "workspace/clip.wav")


def test_identify_hit_and_match_miss_honest():
    calls = []
    hit = songrecon_query("identify", audio="a.wav",
                          runner=_runner(calls))
    assert hit["found"] and hit["stage"] == "local"
    assert hit["artist"] == "Ada" and hit["receipt"]
    miss = songrecon_query("match", audio="a.wav",
                           runner=_runner(calls))
    assert miss["ok"] and not miss["found"]
    assert miss["stage"] == "no_match"
    assert "confidence" not in format_songrecon_query(miss)


def test_catalog_and_enroll():
    calls = []
    cat = songrecon_query("catalog", runner=_runner(calls))
    assert cat["tracks"] == 3 and cat["hashes"] == 42
    enr = songrecon_query("enroll", audio="a.wav", title="T",
                          artist="A", runner=_runner(calls))
    assert enr["ok"] and enr["hashes"] == 9
    assert calls[-1] == ("enroll", "a.wav", "T", "A")


def test_upstream_and_unavailable_named():
    def boom(*a):
        raise RuntimeError("decoder died")
    out = songrecon_query("identify", audio="a.wav", runner=boom)
    assert not out["ok"] and out["error_kind"] == "upstream"
    out = songrecon_query(
        "catalog",
        runner=lambda *a: {"ok": False, "reason": "db gone"})
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "SongRecon:" in format_songrecon_query(out)
