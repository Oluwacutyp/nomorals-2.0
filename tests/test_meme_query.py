"""Wave 102: meme_query composition over op_meme rung."""
from nomorals.tools.meme import format_meme_query, meme_query


def _fn(data, *, top, bottom, color):
    assert data == b"img"
    return f"PNG:{top}|{bottom}|{color}".encode()


def _down(data, *, top, bottom, color):
    raise RuntimeError("meme rendering needs Pillow "
                       "(pip install Pillow)")


def _bad(data, *, top, bottom, color):
    raise RuntimeError("I couldn't read that file as an image")


def test_make_provenance():
    out = meme_query("make", image=b"img", top="when the",
                     bottom="tests pass", make_fn=_fn)
    assert out["ok"] and out["style"] == "classic"
    assert out["png"] == b"PNG:when the|tests pass|white"
    assert "when the | tests pass" in format_meme_query(out)


def test_caption_plain_words_parsed():
    out = meme_query("caption", caption="top words | bottom words")
    assert out["ok"] and out["top"] == "top words"
    assert out["bottom"] == "bottom words"
    out = meme_query("caption", caption="just this",
                     style="bottom-only")
    assert out["top"] == "" and out["bottom"] == "just this"


def test_style_placement_and_colour_override():
    out = meme_query("make", image=b"img", top="hi",
                     bottom="there", style="top-only",
                     color="cyan", make_fn=_fn)
    assert out["png"] == b"PNG:hi||cyan"
    out = meme_query("caption", top="hi", style="alert")
    assert out["color"] == "red"


def test_styles_paged_no_repeat():
    p1 = meme_query("styles", limit=3)
    assert p1["count"] == 3 and p1["total"] == 8
    assert p1["has_more"] is True
    p2 = meme_query("styles", limit=3, offset=6)
    assert p2["count"] == 2 and p2["has_more"] is False
    assert "classic" in format_meme_query(p1)


def test_status_home_no_network():
    for action in ("status", "home"):
        out = meme_query(action)
        assert out["ok"] and "classic" in out["styles"]


def test_bad_input_before_work():
    for kwargs in ({"action": "nope"},
                   {"action": "make", "top": "x"},
                   {"action": "make", "image": b"img"},
                   {"action": "caption"},
                   {"action": "caption", "top": "x",
                    "style": "sparkly"},
                   {"action": "caption", "top": "x",
                    "color": "beige"},
                   {"action": "styles", "limit": True},
                   {"action": "styles", "limit": 0},
                   {"action": "styles", "offset": -1}):
        out = meme_query(make_fn=_fn, **kwargs)
        assert not out["ok"]
        assert out["error_kind"] == "bad_input", kwargs
    out = meme_query("make", image=b"img", top="x",
                     make_fn=_bad)
    assert out["error_kind"] == "bad_input"


def test_unavailable_named():
    out = meme_query("make", image=b"img", top="x",
                     make_fn=_down)
    assert not out["ok"]
    assert out["error_kind"] == "unavailable"
    assert "Pillow" in out["error"]
