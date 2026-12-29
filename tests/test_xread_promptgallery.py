"""Xread + prompt gallery: login-free public read and consult-only
gallery.  All fetches are fixtures — no network, no cookies, no key.
"""
import json

import pytest

from nomorals.media.director.promptgallery import (
    TOPICS, adapt_slots, consult, parse_dataset, render, search)
from nomorals.sources.xread import (
    XReadError, parse_target, read_post, read_profile, render_post,
    render_profile)

FX = {
    "code": 200,
    "tweet": {
        "id": "2137420785614524740",
        "text": "Eight tools https://github.com/example/tool "
                "https://t.co/abc123",
        "created_at": "Sat Dec 27 22:30:00 +0000 2026",
        "author": {"name": "Liang", "screen_name": "xuliang198241"},
        "likes": 339, "retweets": 36, "replies": 45, "views": 62600,
        "media": {"photos": [{"url": "https://pbs.twimg.com/a.jpg"}],
                  "videos": []},
        "quote": {"text": "quoted words",
                  "author": {"screen_name": "someone"}},
    },
}


def fetch_fx(url):
    assert "api.fxtwitter.com" in url
    return json.dumps(FX).encode()


def test_parse_post_link_strips_tracking():
    kind, handle, post_id = parse_target(
        "https://x.com/xuliang198241/status/2137420785614524740"
        "?s=19&t=secret")
    assert (kind, handle, post_id) == (
        "post", "xuliang198241", "2137420785614524740")


def test_parse_handle_and_profile_link():
    assert parse_target("@someone") == ("profile", "someone", "")
    assert parse_target("https://twitter.com/someone") == (
        "profile", "someone", "")


def test_lookalike_host_refused():
    with pytest.raises(XReadError, match="not x.com"):
        parse_target("https://x.com.evil.example/a/status/123")


def test_search_link_honest_no_route():
    with pytest.raises(XReadError, match="no login-free route"):
        parse_target("https://x.com/search?q=devon")


def test_read_post_fx_render():
    post = read_post("xuliang198241", "2137420785614524740",
                     fetch=fetch_fx)
    out = render_post(post)
    assert "@xuliang198241" in out and "Eight tools" in out
    assert "339 likes" in out and "62,600 views" in out
    assert "https://github.com/example/tool" in out
    assert "t.co" not in out.split("Links:")[1]
    assert "Quoting @someone" in out
    assert "no cookies, no key" in out
    assert "not downloaded" in out


def test_read_post_falls_back_to_vx():
    def fetch(url):
        if "fxtwitter" in url:
            raise OSError("down")
        return json.dumps({
            "text": "vx words", "tweetID": "123",
            "user_name": "A", "user_screen_name": "a",
            "likes": 1, "mediaURLs": ["https://video.twimg.com/v.mp4"],
        }).encode()
    post = read_post("a", "123", fetch=fetch)
    assert post.source.startswith("vxtwitter")
    assert post.media == ("https://video.twimg.com/v.mp4",)


def test_read_post_unavailable_honest():
    def fetch(url):
        raise OSError("down")
    with pytest.raises(XReadError, match="does not use cookies"):
        read_post("a", "123", fetch=fetch)


def test_read_profile():
    def fetch(url):
        return json.dumps({"user": {
            "name": "A", "screen_name": "a", "description": "bio",
            "followers": 10, "following": 2, "tweets": 99}}).encode()
    out = render_profile(read_profile("a", fetch=fetch))
    assert "@a" in out and "10 followers" in out and "bio" in out


def test_bad_ids_refused_before_fetch():
    with pytest.raises(XReadError):
        read_post("bad-handle!", "123", fetch=fetch_fx)
    with pytest.raises(XReadError):
        read_post("a", "12a3", fetch=fetch_fx)


DATASET = [
    {"title": "Neon rain cinematic", "type": "video",
     "topic": "cinematic-story-drama",
     "prompt": "a dancer in neon rain, tracking shot, "
               "cinematic grade",
     "preview": "https://raw.githubusercontent.com/x/y/a.jpg"},
    {"title": "Sponsor bait", "topic": "fashion",
     "prompt": "studio portrait beauty light",
     "preview": "https://example.com/sponsors/ai2key.png",
     "url": "https://example.com/buy-muse-account"},
    {"name": "Kpop dance stage", "category": "dance",
     "text": "full-body dance, locked wide shot"},
]


def test_gallery_parse_strips_funnel():
    entries = parse_dataset(json.dumps(DATASET).encode())
    assert len(entries) == 3
    bait = [e for e in entries if e.title == "Sponsor bait"][0]
    assert bait.preview == ""


def test_gallery_search_ranks_title_first():
    entries = parse_dataset(json.dumps({"prompts": DATASET}).encode())
    hits = search(entries, "cinematic rain")
    assert hits[0].title == "Neon rain cinematic"
    assert search(entries, "kpop")[0].title == "Kpop dance stage"


def test_gallery_consult_and_render():
    matches, note = consult(
        "dance", fetch=lambda url: json.dumps(DATASET).encode())
    out = render("dance", matches, note)
    assert "Kpop dance stage" in out
    assert "consulted 3 gallery prompts" in out
    assert "ai2key" not in out and "buy-muse" not in out
    assert "licensing unclear" in out
    assert "/vidprompt" in out


def test_gallery_offline_fallback_native_templates():
    def fetch(url):
        raise TimeoutError("slow")
    matches, note = consult("cinematic", fetch=fetch)
    assert matches == [] and "not reached" in note
    out = render("cinematic", matches, note)
    assert "Devon-native starters" in out
    assert TOPICS["cinematic"] in out
    assert "nothing" in out and "fabricated" in out


def test_gallery_no_match_falls_back():
    matches, note = consult(
        "underwater basketweaving",
        fetch=lambda url: json.dumps(DATASET).encode())
    assert matches == [] and "no match" in note


def test_adapt_slots_names_open_craft():
    slots = adapt_slots("{subject} in neon rain")
    assert "subject" in slots and "camera" in slots
    assert "light" not in slots  # neon counts as light hint


def test_commands_registered_owner_only():
    from nomorals.social.chat.control import (
        CONTROL_COMMANDS, PUBLIC_COMMANDS)
    for name in ("xread", "promptgallery"):
        assert name in CONTROL_COMMANDS
        assert name not in PUBLIC_COMMANDS
