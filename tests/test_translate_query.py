"""Wave 99: translate_query composition over the ladder organ."""
from nomorals.tools.translate import format_translate_query, translate_query


def _fake(text, src, dst):
    return {"text": "Hello world", "source_lang": src or "fr",
            "target_lang": dst, "rung": "brain", "translated": True,
            "note": ""}


def test_status_and_home():
    out = translate_query("status")
    assert out["ok"] and out["languages"] >= 50
    assert out["ladder"][-1] == "identity"
    assert "ladder" in format_translate_query(out)


def test_languages_paged_no_repeat():
    p1 = translate_query("languages", limit=10)
    p2 = translate_query("languages", limit=10, offset=10)
    codes = [r["code"] for r in p1["languages"] + p2["languages"]]
    assert len(codes) == len(set(codes)) == 20 and p1["has_more"]
    assert translate_query("languages", limit=True)["error_kind"] \
        == "bad_input"


def test_detect_french_and_undetermined_honest():
    out = translate_query("detect",
                          text="les chats sont dans la maison")
    assert out["ok"] and out["code"] in ("fr", "und")
    assert translate_query("detect", text="")["error_kind"] == "bad_input"


def test_translate_via_seam_provenance():
    out = translate_query("translate", text="Bonjour le monde",
                          target="English", translate_fn=_fake)
    assert out["ok"] and out["translation"] == "Hello world"
    assert out["target"] == "en" and out["rung"] == "brain"
    assert "brain" in format_translate_query(out)


def test_unknown_languages_bad_input_before_work():
    called = []
    def spy(*a):
        called.append(a)
        return {}
    assert translate_query("translate", text="x", target="klingon",
                           translate_fn=spy)["error_kind"] == "bad_input"
    assert translate_query("translate", text="x", source="klingon",
                           translate_fn=spy)["error_kind"] == "bad_input"
    assert not called


def test_identity_fallback_named_not_dressed():
    def ident(text, src, dst):
        return {"text": text, "source_lang": src, "target_lang": dst,
                "rung": "identity", "translated": False,
                "note": "translation unavailable — ORIGINAL text"}
    out = translate_query("translate", text="Bonjour", target="yo",
                          translate_fn=ident)
    assert out["ok"] and not out["translated"]
    assert "ORIGINAL" in format_translate_query(out)


def test_unknown_action_and_empty_text():
    assert translate_query("bogus")["error_kind"] == "bad_input"
    assert translate_query("translate", text="  ")["error_kind"] \
        == "bad_input"
