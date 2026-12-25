"""Wave 127: music_query composition over the music studio organ."""
from nomorals.tools import music as music_tool
from nomorals.tools.music import format_music_query, music_query


def test_status_and_styles_paged():
    out = music_query("status", session="wave127-none")
    assert out["ok"] and "song" in out["actions"]
    assert out["has_active_draft"] is False
    assert "Music ready" in format_music_query(out)
    p1 = music_query("styles", limit=3)
    p2 = music_query("styles", limit=3, offset=3)
    assert p1["ok"] and p1["has_more"] and p1["total"] == 8
    assert not {r["style"] for r in p1["styles"]} & {
        r["style"] for r in p2["styles"]}
    assert "styles" in format_music_query(p1)


def test_grooves_and_sections_paged():
    grooves = music_query("grooves", limit=2)
    assert grooves["ok"] and grooves["total"] == 5
    assert grooves["has_more"]
    p1 = music_query("sections", limit=5)
    p2 = music_query("sections", limit=5, offset=5)
    assert p1["total"] == 13
    assert not {r["section"] for r in p1["sections"]} & {
        r["section"] for r in p2["sections"]}
    assert any(r["sung"] for r in p1["sections"])


def test_notebook_paged_lines_and_not_found():
    missing = music_query("notebook", session="wave127-none")
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    from nomorals.media.song_draft import (
        DraftLine, DraftSection, SongDraft)
    draft = SongDraft(
        title="Lagos Nights", topic="the city", style="afrobeats",
        sections=[DraftSection(name="verse", lines=[
            DraftLine(text=f"line {i}") for i in range(8)])])
    music_tool._ACTIVE_DRAFTS["wave127"] = draft
    try:
        p1 = music_query("notebook", session="wave127", limit=4)
        p2 = music_query("notebook", session="wave127", limit=4,
                         offset=4)
        assert p1["ok"] and p1["title"] == "Lagos Nights"
        assert p1["count"] == 4 and p1["has_more"]
        assert not (set(p1["lines"]) - {""}) & set(p2["lines"])
        assert "Lagos Nights" in format_music_query(p1)
    finally:
        music_tool._ACTIVE_DRAFTS.pop("wave127", None)


def test_taste_roundtrip_isolated_home(tmp_path):
    home = str(tmp_path)
    noted = music_query("taste", text="like afrobeats", home=home)
    assert noted["ok"], noted
    music_query("taste", text="dislike slow ballads", home=home)
    music_query("taste", text="skip drill", home=home)
    profile = music_query("taste_profile", home=home, limit=2)
    assert profile["ok"] and profile["total"] == 3
    assert profile["has_more"]
    assert profile["taste"][0] == {
        "kind": "liked", "value": "afrobeats"}
    assert "afrobeats" in profile["hint"]
    # a different tenant home sees none of it
    other = music_query("taste_profile",
                        home=str(tmp_path / "other"))
    assert other["ok"] and other["total"] == 0


def test_validation_before_organ_touch():
    assert music_query("nope")["error_kind"] == "bad_input"
    assert not music_query("song")["ok"]
    assert not music_query("draft", limit=True)["ok"]
    assert not music_query("styles", offset=-1)["ok"]
    assert not music_query("freestyle", n=True)["ok"]
    assert not music_query("freestyle", n=3)["ok"]
    assert not music_query("freestyle", n=33)["ok"]
    assert not music_query("taste", text="like")["ok"]
    assert not music_query("dj_mix")["ok"]
    assert not music_query("collab")["ok"]


def test_no_draft_actions_are_not_found_not_success():
    for action, kwargs in (
            ("revise", {"text": "make the hook bigger"}),
            ("perform", {}),
            ("collab", {"text": "Zara verse"})):
        out = music_query(action, session="wave127-none", **kwargs)
        assert not out["ok"], (action, out)
        assert out["error_kind"] == "not_found", (action, out)


def test_catalogue_read_and_provenance(tmp_path):
    out = music_query("catalogue", limit=5, home=str(tmp_path))
    assert out["ok"], out
    assert "music studio" in out["source"]
    assert out["count"] <= 5
    assert format_music_query(out)
