"""Wave 104: removebg_query composition over bgremove ladder."""
from nomorals.tools.removebg import (format_removebg_query,
                                     removebg_query)


def _fn(data, *, tier, margin, feather):
    assert data == b"img"
    return (f"PNG:{tier}".encode(), "box", "inset", 0.5)


def _down(data, *, tier, margin, feather):
    raise RuntimeError("background removal needs Pillow "
                       "(pip install Pillow)")


def test_remove_provenance():
    out = removebg_query("remove", image=b"img", remove_fn=_fn)
    assert out["ok"] and out["png"] == b"PNG:auto"
    assert out["rung"] == "box" and out["coverage"] == 0.5
    assert "box" in format_removebg_query(out)


def test_forced_tier():
    out = removebg_query("remove", image=b"img", tier="flood",
                         remove_fn=_fn)
    assert out["png"] == b"PNG:flood"


def test_bytes_result_shape():
    out = removebg_query(
        "remove", image=b"img",
        remove_fn=lambda d, **k: b"PNG")
    assert out["ok"] and out["bytes"] == 3


def test_tiers_paged_no_repeat():
    p1 = removebg_query("tiers", limit=4)
    assert p1["count"] == 4 and p1["total"] == 6
    assert p1["has_more"] is True
    p2 = removebg_query("tiers", limit=4, offset=4)
    assert p2["count"] == 2 and p2["has_more"] is False
    seen = [r["tier"] for r in p1["tiers"] + p2["tiers"]]
    assert len(seen) == len(set(seen))


def test_status_home_no_network():
    for action in ("status", "home"):
        out = removebg_query(action)
        assert out["ok"] and "rembg" in out["tiers"]


def test_bad_input_before_work():
    for kwargs in ({"action": "nope"},
                   {"action": "remove"},
                   {"action": "remove", "image": b"img",
                    "tier": "magic"},
                   {"action": "remove", "image": b"img",
                    "margin": 0.9},
                   {"action": "remove", "image": b"img",
                    "margin": True},
                   {"action": "remove", "image": b"img",
                    "feather": 99},
                   {"action": "tiers", "limit": True},
                   {"action": "tiers", "offset": -1}):
        out = removebg_query(remove_fn=_fn, **kwargs)
        assert not out["ok"]
        assert out["error_kind"] == "bad_input", kwargs


def test_unavailable_named():
    out = removebg_query("remove", image=b"img", remove_fn=_down)
    assert not out["ok"]
    assert out["error_kind"] == "unavailable"
    assert "Pillow" in out["error"]
