"""Wave 103: sticker_query composition over sticker rungs."""
from nomorals.tools.sticker import (format_sticker_query,
                                   sticker_query)


def _fn(data, *, fit, size):
    assert data == b"img"
    return f"WEBP:{fit}:{size}".encode()


def _down(data, *, fit, size):
    raise RuntimeError("sticker making needs Pillow "
                       "(pip install Pillow)")


def test_make_provenance():
    out = sticker_query("make", image=b"img", make_fn=_fn)
    assert out["ok"] and out["webp"] == b"WEBP:contain:512"
    assert "512x512" in format_sticker_query(out)


def test_cover_and_size():
    out = sticker_query("make", image=b"img", fit="cover",
                        size=256, make_fn=_fn)
    assert out["webp"] == b"WEBP:cover:256"


def test_text_deterministic_palette_and_override():
    a = sticker_query("text", text="no slackers", emoji="🔥")
    b = sticker_query("text", text="no slackers")
    assert a["ok"] and a["bg"] == b["bg"]
    assert "<svg" in a["svg"] and "no slackers" in a["svg"]
    c = sticker_query("text", text="hi", bg="#000000",
                      fg="#FFFFFF")
    assert c["bg"] == "#000000" and "#000000" in c["svg"]
    assert "hi" in format_sticker_query(c)


def test_palettes_paged_no_repeat():
    p1 = sticker_query("palettes", limit=3)
    assert p1["count"] == 3 and p1["total"] == 8
    assert p1["has_more"] is True
    p2 = sticker_query("palettes", limit=3, offset=6)
    assert p2["count"] == 2 and p2["has_more"] is False
    seen = [r["index"] for r in p1["palettes"] + p2["palettes"]]
    assert len(seen) == len(set(seen))


def test_status_home_no_network():
    for action in ("status", "home"):
        out = sticker_query(action)
        assert out["ok"] and out["size"] == 512


def test_bad_input_before_work():
    for kwargs in ({"action": "nope"},
                   {"action": "make"},
                   {"action": "make", "image": b"img",
                    "fit": "stretch"},
                   {"action": "make", "image": b"img",
                    "size": 32},
                   {"action": "text"},
                   {"action": "text", "text": "x" * 81},
                   {"action": "text", "text": "hi",
                    "bg": "red"},
                   {"action": "palettes", "limit": True},
                   {"action": "palettes", "offset": -1}):
        out = sticker_query(make_fn=_fn, **kwargs)
        assert not out["ok"]
        assert out["error_kind"] == "bad_input", kwargs


def test_unavailable_named():
    out = sticker_query("make", image=b"img", make_fn=_down)
    assert not out["ok"]
    assert out["error_kind"] == "unavailable"
    assert "Pillow" in out["error"]
