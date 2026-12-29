"""Intake department: classification, subtitles, exactly-once, brief."""

from nomorals.sources.intake import (
    IntakeLedger,
    classify,
    fingerprint,
    key_points,
    parse_subtitles,
    render_brief,
    transcript,
)

SRT = """1
00:00:00,000 --> 00:00:02,000
Welcome back everyone

2
00:00:02,000 --> 00:00:04,500
Welcome back everyone today we build

3
00:00:05,000 --> 00:00:08,000
First install the dependencies

4
00:00:08,000 --> 00:00:11,000
Then run the doctor scan

5
00:01:00,000 --> 00:01:04,000
Finally remember to verify the receipt
"""

VTT = """WEBVTT

00:00.500 --> 00:02.000
<v Speaker>Hello <b>world</b></v>

00:02.000 --> 00:03.500
Hello world again
"""


def test_youtube_forms_canonicalize_together():
    forms = [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s&utm_source=x",
        "https://youtu.be/dQw4w9WgXcQ?si=abc",
        "https://www.youtube.com/shorts/dQw4w9WgXcQ",
        "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
    ]
    targets = [classify(u) for u in forms]
    assert {t.canonical for t in targets} == {
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}
    assert all(t.platform == "youtube" and t.kind == "video"
               and t.servable for t in targets)


def test_lookalike_host_is_not_youtube():
    t = classify("https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ")
    assert t.platform == "web"


def test_x_post_and_profile():
    post = classify("https://x.com/someone/status/2137420785614524740?s=19")
    assert (post.platform, post.kind, post.item_id) == (
        "x", "post", "2137420785614524740")
    assert post.canonical == "https://x.com/someone/status/2137420785614524740"
    assert classify("https://twitter.com/someone").kind == "profile"


def test_reddit_github_bilibili_xiaohongshu():
    assert classify("https://www.reddit.com/r/python/comments/abc123/x/").kind == "post"
    repo = classify("https://github.com/rinke-zk/muse-doctor/tree/main")
    assert (repo.kind, repo.item_id) == ("repo", "rinke-zk/muse-doctor")
    bili = classify("https://www.bilibili.com/video/BV1xx411c7mD")
    assert bili.kind == "video" and not bili.servable  # honest: unwired
    note = classify("https://www.xiaohongshu.com/explore/65f0abc123")
    assert note.kind == "note" and not note.servable  # no cookie route


def test_refusals_are_honest():
    assert classify("ftp://example.com/file").refusal
    assert classify("http://localhost:8080/admin").refusal
    assert classify("https://youtu.be/").refusal
    assert "Refused" in render_brief(classify("http://127.0.0.1/x"))


def test_generic_web_falls_back_to_browser_read():
    t = classify("https://example.com/article?utm_medium=social")
    assert t.platform == "web" and t.servable
    assert t.canonical == "https://example.com/article"


def test_srt_rolling_captions_collapse():
    cues = parse_subtitles(SRT)
    assert [c.text for c in cues] == [
        "Welcome back everyone today we build",
        "First install the dependencies",
        "Then run the doctor scan",
        "Finally remember to verify the receipt",
    ]
    assert transcript(cues).splitlines()[0].startswith("[0:00] ")


def test_vtt_tags_stripped():
    cues = parse_subtitles(VTT)
    # tags stripped, then rolling-caption collapse extends the cue
    assert [c.text for c in cues] == ["Hello world again"]
    assert cues[0].start == 0.5 and cues[0].end == 3.5


def test_key_points_prefer_steps_in_order():
    points = key_points(parse_subtitles(SRT), limit=3)
    assert [p.text.split()[0] for p in points] == ["First", "Then", "Finally"]


def test_ledger_exactly_once():
    ledger = IntakeLedger()
    target = classify("https://youtu.be/dQw4w9WgXcQ")
    assert ledger.claim(target, SRT)
    assert not ledger.claim(target, SRT)          # redelivery: duplicate
    assert ledger.claim(target, SRT + "edited")   # new content: new claim
    assert len(ledger) == 2
    assert fingerprint(target, SRT) != fingerprint(target, "")


def test_brief_with_and_without_content():
    target = classify("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    plan = render_brief(target)
    assert "media captions" in plan and "Key points" not in plan
    brief = render_brief(target, parse_subtitles(SRT))
    assert "Key points:" in brief and "[1:00]" in brief
    unwired = render_brief(classify("https://www.bilibili.com/video/BV1xx411c7mD"))
    assert "No wired route yet" in unwired


def test_intake_command_owner_only():
    from nomorals.social.chat.control import (
        CONTROL_COMMANDS, LIST_GROUPS, LIST_ONELINERS, PUBLIC_COMMANDS)
    assert CONTROL_COMMANDS["intake"] == (0, None)
    assert "intake" not in PUBLIC_COMMANDS
    assert "intake" in LIST_ONELINERS
    assert any("intake" in kinds for _g, kinds in LIST_GROUPS)


def test_control_intake_handler_briefs_and_dedupes():
    from nomorals.agents.partner.runtime_expression import (
        RuntimeExpressionMixin)
    handler = RuntimeExpressionMixin._control_intake
    out = handler(None, "look https://youtu.be/dQw4w9WgXcQ?si=x "
                        "and https://www.youtube.com/watch?v=dQw4w9WgXcQ "
                        "plus https://www.bilibili.com/video/BV1xx411c7mD")
    assert "youtube video · dQw4w9WgXcQ" in out
    assert "duplicate" in out and "already briefed" in out
    assert "No wired route yet" in out  # bilibili honest, not fabricated
    assert handler(None, "").startswith("usage: /intake")
    assert handler(None, "no links here").startswith("usage: /intake")
