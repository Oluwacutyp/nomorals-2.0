"""Wave 164: anicraft parity composition."""
from nomorals.tools.anicraft import (
    anicraft_query, format_anicraft_query)


def _runner(calls):
    def run(kw):
        calls.append(kw)
        if kw["action"] == "inspect":
            return {"title": "Anim", "fps": 24,
                    "scenes": ["Main", "Outro"],
                    "symbols": ["Hero"],
                    "layers": [
                        {"name": "bg", "kind": "normal",
                         "keyframes": 2},
                        {"name": "hero", "kind": "normal",
                         "keyframes": 3},
                        {"name": "fx", "kind": "normal",
                         "keyframes": 1}],
                    "frames": 48, "reply": "Anim: 3 layers."}
        if kw["action"] == "library":
            return {"presets": ["bounce", "pulse", "typewriter"],
                    "reply": "3 presets."}
        if kw["action"] == "play":
            return {"frame": kw["value"], "items": 4, "notes": [],
                    "reply": f"frame {kw['value']}: 4 items."}
        if kw["action"] == "suggest":
            return {"available": False, "reason": "no model",
                    "reply": "motion suggestion unavailable: no model"}
        return {"ok": True, "output": kw["output"],
                "reply": f"{kw['action']} done"}
    return run


def test_status_no_touch():
    calls = []
    out = anicraft_query(runner=_runner(calls))
    assert out["ok"] and "publish" in out["actions"]
    assert "gif" in out["formats"] and "bounce" in out["presets"]
    assert calls == []
    assert "AniCraft:" in format_anicraft_query(out)


def test_paging_no_repeat_skip():
    a = anicraft_query("actions", limit=5, offset=0)
    b = anicraft_query("actions", limit=5, offset=5)
    names = [r["name"] for r in a["catalogue"] + b["catalogue"]]
    assert len(names) == len(set(names)) == 10
    assert a["has_more"] and a["total"] == 25
    k = anicraft_query("kinds", limit=4, offset=8)
    assert k["count"] == 2 and not k["has_more"]
    e = anicraft_query("easings", limit=3, offset=0)
    assert e["count"] == 3 and e["has_more"]


def test_validation_before_touch():
    calls = []
    for kw in ({"action": "bogus"}, {"action": "inspect"},
               {"action": "create"},
               {"action": "add", "path": "a.acraft",
                "kind": "bogus"},
               {"action": "add", "path": "a.acraft",
                "kind": "rect"},
               {"action": "tween", "path": "a.acraft", "node": 1,
                "command": "bogus-ease"},
               {"action": "set", "path": "a.acraft", "node": 1,
                "kind": "opacity", "amount": 2.0},
               {"action": "publish", "path": "a.acraft",
                "output": "b.xyz", "kind": "xyz"},
               {"action": "preset", "output": "b.acraft",
                "value": "nope"},
               {"action": "suggest"},
               {"action": "actions", "limit": True},
               {"action": "play", "path": "a.acraft", "frame": -1}):
        out = anicraft_query(runner=_runner(calls), **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert calls == []


def test_workspace_confinement(tmp_path):
    calls = []
    out = anicraft_query("inspect", home=str(tmp_path),
                         path="../escape.acraft",
                         runner=_runner(calls))
    assert not out["ok"] and "escapes" in out["error"]
    assert calls == []
    out = anicraft_query("inspect", home=str(tmp_path),
                         path="anim.acraft", runner=_runner(calls))
    assert out["ok"] and calls[0]["sources"][0].endswith(
        "workspace/anim.acraft")


def test_inspect_layers_library_paged():
    calls = []
    out = anicraft_query("inspect", path="a.acraft",
                         runner=_runner(calls))
    assert out["frames"] == 48 and len(out["layers"]) == 3
    layers = anicraft_query("layers", path="a.acraft", limit=2,
                            offset=2, runner=_runner(calls))
    assert [r["name"] for r in layers["items"]] == ["fx"]
    assert layers["total"] == 3 and not layers["has_more"]
    assert "fx" in format_anicraft_query(layers)
    lib = anicraft_query("library", value="b", limit=2, offset=2,
                         runner=_runner(calls))
    assert [r["name"] for r in lib["items"]] == ["typewriter"]


def test_play_preset_and_write_delegate():
    calls = []
    play = anicraft_query("play", path="a.acraft", frame=12,
                          runner=_runner(calls))
    assert play["frame"] == 12 and play["items"] == 4
    assert calls[-1]["value"] == 12
    made = anicraft_query("preset", output="b.acraft",
                          value="bounce", runner=_runner(calls))
    assert made["ok"] and calls[-1]["action"] == "preset"
    added = anicraft_query("add", path="a.acraft", kind="keyframe",
                           node=2, frame=24, runner=_runner(calls))
    assert added["ok"] and calls[-1]["x"] == 24.0
    assert calls[-1]["node"] == "2"


def test_unavailable_and_not_found_named():
    calls = []
    out = anicraft_query("suggest", value="make it bounce",
                         runner=_runner(calls))
    assert not out["ok"] and out["error_kind"] == "unavailable"

    def missing(kw):
        raise ValueError("anicraft source not found: gone.acraft")
    out = anicraft_query("inspect", path="gone.acraft",
                         runner=missing)
    assert not out["ok"] and out["error_kind"] == "not_found"
    assert "AniCraft:" in format_anicraft_query(out)

    def boom(kw):
        raise RuntimeError("renderer died")
    out = anicraft_query("play", path="a.acraft", runner=boom)
    assert not out["ok"] and out["error_kind"] == "upstream"
