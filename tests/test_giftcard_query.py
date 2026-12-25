"""Wave 154: giftcard parity composition."""
from nomorals.tools.giftcard import (
    GIFTCARD_QUERY_ACTIONS, format_giftcard_query, giftcard_query)


def test_home_catalogue_paged():
    home = giftcard_query("home", limit=4)
    home2 = giftcard_query("home", limit=4, offset=4)
    assert home["ok"] and home["has_more"]
    assert home["total"] == len(GIFTCARD_QUERY_ACTIONS) == 12
    assert not {r["name"] for r in home["catalogue"]} & \
        {r["name"] for r in home2["catalogue"]}
    assert "recover" in home["post_only"]
    sym = giftcard_query("symbologies", limit=2)
    assert sym["total"] == 4 and sym["has_more"]
    lim = giftcard_query("limits")
    assert lim["catalogue"][0]["name"] == "max_scanline_modules"


def test_validation_before_organ():
    for kwargs in ({"action": "nope"},
                   {"action": "home", "limit": True},
                   {"action": "home", "offset": -1},
                   {"action": "analyze"},
                   {"action": "recover"},
                   {"action": "photo_text"},
                   {"action": "photo"},
                   {"action": "scanline", "data": "101",
                    "max_symbols": 9},
                   {"action": "scanline", "data": "101",
                    "unknown_start": 5, "unknown_end": 5},
                   {"action": "verify", "number": 123}):
        out = giftcard_query(**kwargs)
        assert not out["ok"] and out["error_kind"] == "bad_input", kwargs


def test_verify_and_encode_roundtrip():
    ver = giftcard_query("verify", number="4006381333931")
    assert ver["ok"] and ver["valid"] and ver["ean13_check_ok"]
    enc = giftcard_query("encode", number="400638133393")
    assert enc["ok"] and enc["digits"] == "4006381333931"
    assert enc["length_modules"] == 95 and len(enc["bits"]) == 95


def test_analyze_paged_candidates():
    enc = giftcard_query("encode", number="400638133393")
    page1 = giftcard_query("analyze", data=enc["bits"], limit=1)
    page2 = giftcard_query("analyze", data=enc["bits"], limit=1,
                           offset=1)
    assert page1["ok"] and page1["total"] >= 2 and page1["has_more"]
    assert page1["candidates"][0]["value"] == "4006381333931"
    assert page1["candidates"][0]["symbology"] != \
        page2["candidates"][0]["symbology"]


def test_recover_holes():
    out = giftcard_query("recover", number="400638133393?")
    assert out["ok"] and out["recovered"] == "4006381333931"
    assert out["candidates"][0]["check_ok"]
    bad = giftcard_query("analyze", data="not a scanline!!")
    assert not bad["ok"] and bad["error_kind"] == "bad_input"


def test_photo_text_and_unavailable_photo():
    out = giftcard_query("photo_text",
                         text="NUMBER: 4006 3813 3393 ?")
    assert out["ok"] and out["recovered"] == "4006381333931"
    empty = giftcard_query("photo_text", text="nothing legible")
    assert empty["ok"] and empty["candidates"] == []
    assert "sharper photo" in empty["note"]
    no_ctx = giftcard_query("photo", url="https://x.example/c.png")
    assert not no_ctx["ok"]
    assert no_ctx["error_kind"] == "unavailable"


def test_format_plain_words():
    home = format_giftcard_query(giftcard_query("home", limit=3))
    assert "Gift card" in home and "status:" in home
    ver = format_giftcard_query(
        giftcard_query("verify", number="4006381333931"))
    assert "4006381333931" in ver and "EAN-13" in ver
    err = format_giftcard_query(giftcard_query("nope"))
    assert err.startswith("Gift card:")
