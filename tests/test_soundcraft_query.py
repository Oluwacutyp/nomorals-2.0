"""Wave 163: soundcraft parity composition."""
from nomorals.tools.soundcraft import (
    format_soundcraft_query, soundcraft_query)


def _runner(calls):
    def run(kw):
        calls.append(kw)
        if kw["action"] == "inspect":
            return {"title": "Song", "tracks": 2, "clips": 3,
                    "buses": ["Master", "Verb", "Delay"],
                    "sources": ["kick.wav", "vox.wav"],
                    "length_samples": 96000, "reply": "Song: .scraft"}
        if kw["action"] == "mix":
            return {"ok": True, "master_peak": 0.5,
                    "clipped": False, "reply": "mix: no clipping."}
        if kw["action"] == "plugin":
            return {"ok": True, "host": kw["host"],
                    "plugins": [{"name": f"p{i}"} for i in range(5)],
                    "reply": "scan: 5 plugin(s) found."}
        return {"ok": True, "output": kw["output"],
                "reply": f"{kw['action']} done"}
    return run


def test_status_no_touch():
    calls = []
    out = soundcraft_query(runner=_runner(calls))
    assert out["ok"] and "render" in out["actions"]
    assert "clap" in out["hosts"] and calls == []
    assert "SoundCraft:" in format_soundcraft_query(out)


def test_paging_no_repeat_skip():
    a = soundcraft_query("actions", limit=4, offset=0)
    b = soundcraft_query("actions", limit=4, offset=4)
    names = [r["name"] for r in a["catalogue"] + b["catalogue"]]
    assert len(names) == len(set(names)) == 8
    assert a["has_more"] and a["total"] == 18
    k = soundcraft_query("kinds", limit=5, offset=10)
    assert k["count"] == 3 and not k["has_more"]


def test_validation_before_touch():
    calls = []
    for kw in ({"action": "bogus"}, {"action": "inspect"},
               {"action": "create"},
               {"action": "add", "path": "a.scraft",
                "output": "b.scraft", "kind": "bogus"},
               {"action": "plugin", "host": "bogus"},
               {"action": "plugin", "kind": "load"},
               {"action": "automate", "path": "a.scraft",
                "output": "b.scraft", "track": 1,
                "points": "x:y"},
               {"action": "actions", "limit": True},
               {"action": "add", "path": "a.scraft",
                "output": "b.scraft", "pitch": 200}):
        out = soundcraft_query(runner=_runner(calls), **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert calls == []


def test_workspace_confinement(tmp_path):
    calls = []
    out = soundcraft_query("inspect", home=str(tmp_path),
                           path="../escape.scraft",
                           runner=_runner(calls))
    assert not out["ok"] and "escapes" in out["error"]
    assert calls == []
    out = soundcraft_query("inspect", home=str(tmp_path),
                           path="song.scraft",
                           runner=_runner(calls))
    assert out["ok"] and calls[0]["path"].endswith(
        "workspace/song.scraft")


def test_inspect_buses_sources_paged():
    calls = []
    out = soundcraft_query("inspect", path="a.scraft",
                           runner=_runner(calls))
    assert out["tracks"] == 2 and out["clips"] == 3
    buses = soundcraft_query("buses", path="a.scraft", limit=2,
                             offset=2, runner=_runner(calls))
    assert [r["name"] for r in buses["items"]] == ["Delay"]
    assert buses["total"] == 3 and not buses["has_more"]
    assert "Delay" in format_soundcraft_query(buses)


def test_mix_plugin_and_write_delegate():
    calls = []
    mix = soundcraft_query("mix", path="a.scraft",
                           runner=_runner(calls))
    assert mix["master_peak"] == 0.5 and not mix["clipped"]
    plug = soundcraft_query("plugin", kind="scan", limit=2,
                            offset=4, runner=_runner(calls))
    assert plug["count"] == 1 and plug["total"] == 5
    made = soundcraft_query("create", output="new.scraft",
                            title="T", runner=_runner(calls))
    assert made["ok"] and calls[-1]["action"] == "create"


def test_upstream_and_not_found_named():
    def boom(kw):
        raise RuntimeError("engine died")
    out = soundcraft_query("mix", path="a.scraft", runner=boom)
    assert not out["ok"] and out["error_kind"] == "upstream"

    def missing(kw):
        raise FileNotFoundError("gone.scraft")
    out = soundcraft_query("inspect", path="gone.scraft",
                           runner=missing)
    assert not out["ok"] and out["error_kind"] == "not_found"
    assert "SoundCraft:" in format_soundcraft_query(out)
