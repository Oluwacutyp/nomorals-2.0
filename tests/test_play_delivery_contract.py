"""The /play delivery contract (owner decision 2026-10-20).

Two live failures in the owner's own chat today:

1. ``/play lifestyle (YA MAN)`` delivered "Ya Man Ain't Me" — a
   namesake that merely shares the parenthetical — presented as the
   delivery, in a file named ``playlist [playlist].mp3``.
2. ``/play lifestyle (YA MAN) by Ayo Maff`` found the exact track on
   SoundCloud, its download was blocked (DRM), and the chain silently
   substituted "Dealer" — a different song entirely.

The owner's contract: report honestly — can't find it, or found it at
X but couldn't download it there — and either send the track that WAS
downloaded (the confident match) or send a list for the owner to
choose from.  NO silent substitution, and NO hard gate either: a
confident match still auto-sends; only non-confident downloads fall
to the pick-list.

Seams are the documented ones (fake engine/gateway/resolver, no
network), mirroring tests/test_play_download_fallthrough.py.
"""

import logging
import re
import time
from types import SimpleNamespace
from unittest import mock

import pytest

from nomorals.media.picklist import (
    PickCache, is_confident_match, match_confidence)
from nomorals.media.resolver import ResolvedAudio

# The delivered caption since the one-card fix (2026-12-01): the
# designed card + the typed-fallback hint + the lyrics hint + the
# save hint + the house footer. Pinned literally — this is what the
# owner sees on the file message. (Slice 237: re-pinned from the
# stale plain render — plain header, fullwidth title, plain artist —
# to the design system's styled card, plus the save-hint line
# production now appends before the footer.)
_LIFESTYLE_LINE = (
    '✦•┈๑⋅⋯ ⋯⋅๑┈•✦\n'
    '💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥\n'
    '✦•┈๑⋅⋯ ⋯⋅๑┈•✦\n'
    '♪ ℒ𝒾𝒻ℯ𝓈𝓉𝓎𝓁ℯ (𝒴𝒜 ℳ𝒜𝒩) ♫\n'
    '🎤 𝒜𝓎ℴ ℳ𝒶𝒻𝒻\n'
    '(^～^;ゞ ♪\n'
    '✦•┈๑⋅⋯ ⋯⋅๑┈•✦\n'
    '\n'
    '🎛 Versions: Reverb · Nightcore · Slowed · Sped up — tap below, or type /play Lifestyle (YA MAN) reverb\n'
    '📜 Lyrics: tap below, or type /play lyrics Lifestyle (YA MAN)\n'
    '💾 Save · ▶️ Similar · ▶️ Preview: tap below, or reply /save to this song\n'
    'Powered by peacethefirst')


# ── fixtures / helpers ────────────────────────────────────────────────


def _handler():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = mock.Mock()
    rt.gateway.send.return_value = mock.Mock(ok=True)
    rt.gateway.send_file.return_value = mock.Mock(ok=True)
    return rt


def _chat(chat_id="12345"):
    chat = mock.Mock()
    chat.platform = "telegram"
    chat.chat_id = chat_id
    chat.key = f"telegram:{chat_id}"
    return chat


def _wait_play_job(chat_key: str, title: str, timeout: float = 10.0):
    """Collect the newest play-download job for (chat, title) — the
    ack carries no job id anymore (presentation law), so jobs are
    found by their labels."""
    from nomorals.core.jobs import shared_registry

    # Poll: the ack-first play job is registered under the raw query
    # and relabelled to the resolved title once the worker resolves
    # (2026-11-21 wedge), so the label may not match yet at call time.
    deadline = time.monotonic() + timeout
    snaps = []
    while time.monotonic() < deadline:
        snaps = shared_registry().list(
            labels={"owner": "play", "chat": chat_key, "title": title})
        if snaps:
            break
        time.sleep(0.05)
    assert snaps, f"no play job for {chat_key}/{title}"
    job = shared_registry().collect(snaps[-1]["id"], timeout=timeout)
    assert job is not None and job.done(), \
        f"job never finished: {job.status if job else None}"
    return job


def _edit_texts(rt) -> list:
    """Texts the ack was edited to (the mock adapter's edit verbs)."""
    adapter = rt.gateway._adapter_for.return_value
    texts = []
    for c in adapter.edit_message.call_args_list:
        texts.append(str(c.args[2]) if len(c.args) > 2 else "")
    for c in adapter.edit_progress.call_args_list:
        texts.append(str(c.args[2]) if len(c.args) > 2 else "")
    return texts


SC_URL = "https://soundcloud.com/ayorinde-mafoluku/lifestyle-ya-man"
REAL = {"kind": "soundcloud", "path": SC_URL,
        "title": "Lifestyle (YA MAN)", "artist": "Ayo Maff"}
NAMESAKE = {"kind": "soundcloud",
            "path": "https://soundcloud.com/someone/ya-man-aint-me",
            "title": "Ya Man Ain't Me", "artist": "Cover Crew"}
DEALER = {"kind": "itunes", "path": "https://itunes.example/dealer.m4a",
          "title": "Dealer", "artist": "Some Dealer"}
YT_REAL = {"kind": "youtube",
           "path": "https://www.youtube.com/watch?v=abcdefghijk",
           "title": "Lifestyle (YA MAN)", "artist": "Ayo Maff"}

SEARCH_ATTEMPTS = [
    "workspace-scan — failed",
    "netnaija-search — no results",
    "soundcloud-search — ok (7)",
    "youtube-search — ok (3)",
    "itunes-search — ok (8)",
]

MATCH = ("Lifestyle (YA MAN)", "Ayo Maff")

# Slice 239: the ELIGIBLE alternative the floored contract offers.
# Exact title, empty artist field — the title-evidence fallback —
# so pick_list_eligible admits it; NOT confident, because the
# artist coverage is 0 < 0.5, so it is pick-list material, never
# auto-sent. The namesake stays excluded beside it.
REUP = {"kind": "soundcloud",
        "path": "https://soundcloud.com/someone/lifestyle-ya-man-reup",
        "title": "Lifestyle (YA MAN) [reup]", "artist": ""}

# The honest blocked report when the only alternative is excluded
# by the pick-list relevance floor (slice 239): no pick list, no
# token. Pinned byte-exact from the live run — any list appended
# to it, or any change to the blocked line, fails this pin.
_BLOCKED_NO_PICK_LINE = "couldn't download “Lifestyle (YA MAN)” from any source.\n1 match blocked.\n<blockquote expandable>⚠ found “Lifestyle (YA MAN)” — Ayo Maff on SoundCloud — but couldn't download it (This video is DRM protected).</blockquote>"

# The pick-list row the eligible re-upload renders as (slice 239):
# styled by the design system, so pinned byte-exact from the live
# run, never typed from memory.
_REUP_PICK_ROW = '1. ℒ𝒾𝒻ℯ𝓈𝓉𝓎𝓁ℯ (𝒴𝒜 ℳ𝒜𝒩) [𝓇ℯ𝓊𝓅] [SoundCloud]'


@pytest.fixture(autouse=True)
def _clean_pick_cache():
    PickCache.clear()
    yield
    PickCache.clear()


@pytest.fixture(autouse=True)
def _isolated_download_failure_home(tmp_path, monkeypatch):
    # Lane 26: the fall-through consults the durable download-failure
    # memory, so tests that reuse fixture URLs across tests must not
    # share one home — a URL recorded dead by an earlier test would
    # otherwise be skipped by the next. The app's own NM_HOME
    # override points the memory at a fresh per-test home.
    from nomorals.media import download_failures as _df

    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    _df.clear_failures()
    yield
    _df.clear_failures()


# ── the matcher: one confidence notion ────────────────────────────────


def test_matcher_namesake_is_not_confident():
    # "Ya Man Ain't Me" shares the parenthetical but is NOT "Lifestyle".
    assert not is_confident_match(
        "Ya Man Ain't Me", "Cover Crew", "Lifestyle (YA MAN)", "Ayo Maff")
    assert not is_confident_match(
        "Ya Man Ain't Me", "", "Lifestyle (YA MAN)", "")
    score = match_confidence(
        "Ya Man Ain't Me", "", "Lifestyle (YA MAN)", "")
    assert score < 0.6


def test_matcher_unrelated_title_is_not_confident():
    assert not is_confident_match(
        "Dealer", "Some Dealer", "Lifestyle (YA MAN)", "Ayo Maff")
    assert match_confidence(
        "Dealer", "Some Dealer", "Lifestyle (YA MAN)", "Ayo Maff") == 0.0


def test_matcher_exact_match_is_confident():
    assert is_confident_match(
        "Lifestyle (YA MAN)", "Ayo Maff", "Lifestyle (YA MAN)", "Ayo Maff")
    assert match_confidence(
        "Lifestyle (YA MAN)", "Ayo Maff",
        "Lifestyle (YA MAN)", "Ayo Maff") == pytest.approx(1.0)


def test_matcher_messy_youtube_title_is_confident():
    # Real-world YouTube titles carry the artist + "(Official Video)".
    assert is_confident_match(
        "Ayo Maff - Lifestyle (YA MAN) (Official Video)", "Ayo Maff",
        "Lifestyle (YA MAN)", "Ayo Maff")


def test_matcher_wrong_artist_is_not_confident():
    # Same title, different artist, and the query named the artist.
    assert not is_confident_match(
        "Lifestyle (YA MAN)", "DJ Kaywise",
        "Lifestyle (YA MAN)", "Ayo Maff")


def test_matcher_partial_title_is_not_confident():
    # Bare "Lifestyle" is a different (or at least unproven) song.
    assert not is_confident_match(
        "Lifestyle", "Ayo Maff", "Lifestyle (YA MAN)", "Ayo Maff")


def test_matcher_no_artist_in_query_title_alone_decides():
    assert is_confident_match(
        "Lifestyle (YA MAN)", "Whoever", "Lifestyle (YA MAN)", "")


# ── (a) exact match found-but-blocked; namesake downloadable ────────


def test_blocked_match_namesake_not_sent_picklist_offered():
    # Slice 239: re-pinned to the floored contract. The namesake
    # ("Ya Man Ain't Me" by Cover Crew) is a DIFFERENT song by a
    # contradicting artist — it shares only the "(YA MAN)"
    # parenthetical and names neither the requested title's head
    # word nor the requested artist — so the pick-list relevance
    # floor (owner report 2026-12-06, picklist.py:825) keeps it off
    # the list. The test's name is historical: no pick list is
    # offered for the namesake anymore; the true outcome is the
    # honest blocked report, pinned here byte-exact.
    rt = _handler()
    chat = _chat()
    engine = mock.Mock()
    engine.queue.return_value = []
    # Only ONE download may be attempted: the confident SoundCloud
    # match.  The namesake must never even be tried as a delivery.
    engine.download.return_value = {
        "ok": False, "reason": "This video is DRM protected"}
    out, sent = rt._play_send_with_fallthrough(
        engine, dict(REAL), [dict(NAMESAKE)], SEARCH_ATTEMPTS,
        chat, match=MATCH, query="lifestyle (YA MAN) by Ayo Maff")
    assert sent is False
    assert engine.download.call_count == 1
    assert engine.download.call_args[0][0]["path"] == SC_URL
    rt.gateway.send_file.assert_not_called()
    # Found-but-blocked is a first-class fact in the report.
    assert "SoundCloud" in out
    assert "DRM" in out
    assert "couldn't download" in out
    # The namesake is NOT offered as a choice: the floor excludes
    # it, so there is no pick list and no pick: token — the whole
    # reply is the honest blocked report, pinned exactly.
    assert "Ya Man Ain't Me" not in out
    assert re.search(r"pick:[0-9a-f]{8}", out) is None
    assert out == _BLOCKED_NO_PICK_LINE
    assert "sent “" not in out


def test_picklist_floor_excludes_namesake_not_the_list():
    # Negative control (slice 239): the re-pin above is not
    # vacuous — it is the FLOOR, not a dead pick-list path, that
    # keeps the namesake out. The unit verdicts pin the floor for
    # the exact inputs, and the same rig offers a list for the
    # eligible re-upload while offering none for the namesake. If
    # the floor were weakened to admit the namesake, the first half
    # fails; if pick lists stopped working entirely, the second
    # half fails.
    from nomorals.media.picklist import pick_list_eligible

    assert pick_list_eligible(
        "Ya Man Ain't Me", "Cover Crew",
        "Lifestyle (YA MAN)", "Ayo Maff") is False
    assert pick_list_eligible(
        "Lifestyle (YA MAN) [reup]", "",
        "Lifestyle (YA MAN)", "Ayo Maff") is True
    rt = _handler()
    chat = _chat()
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.return_value = {
        "ok": False, "reason": "This video is DRM protected"}
    out_namesake, sent = rt._play_send_with_fallthrough(
        engine, dict(REAL), [dict(NAMESAKE)], SEARCH_ATTEMPTS,
        chat, match=MATCH, query="lifestyle (YA MAN) by Ayo Maff")
    assert sent is False
    assert "Ya Man Ain't Me" not in out_namesake
    assert re.search(r"pick:[0-9a-f]{8}", out_namesake) is None
    assert out_namesake == _BLOCKED_NO_PICK_LINE
    # Same rig, second call: the first call recorded the SoundCloud
    # URL in the durable failure memory, so clear it first (the
    # per-test fixture does the same at setup) — otherwise the
    # match is skipped as "link failed recently" instead of
    # attempted and DRM-blocked.
    from nomorals.media import download_failures as _df

    _df.clear_failures()
    out_reup, sent = rt._play_send_with_fallthrough(
        engine, dict(REAL), [dict(REUP)], SEARCH_ATTEMPTS,
        chat, match=MATCH, query="lifestyle (YA MAN) by Ayo Maff")
    assert sent is False
    assert "pick one" in out_reup
    assert re.search(r"pick:[0-9a-f]{8}", out_reup)
    assert _REUP_PICK_ROW in out_reup


def test_blocked_match_without_alternatives_reports_blocks():
    rt = _handler()
    chat = _chat()
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.return_value = {
        "ok": False, "reason": "This video is DRM protected"}
    out, sent = rt._play_send_with_fallthrough(
        engine, dict(REAL), [], SEARCH_ATTEMPTS, chat,
        match=MATCH, query="lifestyle (YA MAN) by Ayo Maff")
    assert sent is False
    rt.gateway.send_file.assert_not_called()
    assert "couldn't download" in out
    assert "DRM" in out
    # The blocked match is NAMED (its source label) in the report;
    # the per-source tried trail itself is journal-only now.
    assert "SoundCloud" in out
    assert "sources tried" not in out


# ── (b) namesake first, real match later in the same source ──────────


def test_namesake_skipped_real_match_sent():
    rt = _handler()
    chat = _chat()
    engine = mock.Mock()
    engine.queue.return_value = []
    filler1 = {"kind": "soundcloud", "path": "https://soundcloud.com/x/1",
               "title": "Lifestyle Remix (Sped Up)", "artist": "DJ Kaywise"}
    filler2 = {"kind": "soundcloud", "path": "https://soundcloud.com/x/2",
               "title": "Ya Man", "artist": "Someone"}
    engine.download.return_value = {
        "ok": True, "path": "/tmp/real.mp3", "title": "Lifestyle (YA MAN)"}
    items = [dict(NAMESAKE), filler1, filler2, dict(REAL),
             {"kind": "soundcloud", "path": "https://soundcloud.com/x/3",
              "title": "Lifestyle (YA MAN) [reup]", "artist": "Ayo Maff"},
             {"kind": "soundcloud", "path": "https://soundcloud.com/x/4",
              "title": "Unrelated Jam", "artist": "Nobody"},
             {"kind": "soundcloud", "path": "https://soundcloud.com/x/5",
              "title": "Another One", "artist": "Nobody"}]
    out, sent = rt._play_send_with_fallthrough(
        engine, items[0], items[1:], SEARCH_ATTEMPTS, chat,
        match=MATCH, query="lifestyle (YA MAN) by Ayo Maff")
    attempted = [c[0][0]["path"] for c in engine.download.call_args_list]
    assert NAMESAKE["path"] not in attempted
    assert attempted == [SC_URL]
    rt.gateway.send_file.assert_called_once()
    assert "/tmp/real.mp3" in rt.gateway.send_file.call_args[0]
    assert sent is True
    assert out == _LIFESTYLE_LINE


# ── (c) blocked on A, downloaded from C — report names A's block ─────


def test_blocked_on_a_sent_from_c_report_names_block(caplog):
    rt = _handler()
    chat = _chat()
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.side_effect = [
        {"ok": False, "reason": "This video is DRM protected"},
        # Slice 238 (slice-222 pattern): the mocked landed file's name
        # must name the track it claims to be — "/tmp/yt-real.mp3"
        # names a different track ("yt-real"), so the song-identity
        # verdict (full_track_verdict) rejects it and the send never
        # happens.  This name passes the verdict as unverified.
        {"ok": True, "path": "/tmp/Lifestyle (YA MAN).mp3",
         "title": "Lifestyle (YA MAN)"},
    ]
    with caplog.at_level(
            logging.INFO,
            logger="nomorals.agents.partner.runtime_media"):
        out, sent = rt._play_send_with_fallthrough(
            engine, dict(REAL), [dict(YT_REAL)], SEARCH_ATTEMPTS,
            chat, match=MATCH, query="lifestyle (YA MAN) by Ayo Maff")
    assert engine.download.call_count == 2
    rt.gateway.send_file.assert_called_once()
    assert "/tmp/Lifestyle (YA MAN).mp3" in rt.gateway.send_file.call_args[0]
    assert sent is True
    # Success reports the delivery, nothing else…
    assert out == _LIFESTYLE_LINE
    # …and the found-but-blocked fact lives in the journal trail.
    journal = "\n".join(r.getMessage() for r in caplog.records)
    assert "soundcloud-search" in journal and "DRM" in journal
    assert "downloaded ✓" in journal


# ── (d) honest terminal reports ───────────────────────────────────────


def test_nothing_found_anywhere_reports_not_found():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = mock.Mock()
    chat = _chat()
    rt._ref_from_key = lambda key: chat
    res = ResolvedAudio(
        ok=False, attempts=["workspace-scan — failed",
                            "soundcloud-search — no results"],
        errors=["soundcloud-search: no results"],
        hint="tried every source — check the title/URL and try again")
    engine = mock.Mock()
    engine.queue.return_value = []
    with mock.patch("nomorals.media.resolver.SourceResolver") as SR, \
            mock.patch("nomorals.media.playback.PlaybackEngine",
                       return_value=engine):
        SR.return_value.resolve.return_value = res
        out = rt._control_play("some nonexistent song zzq", chat.key)
    # Ack-first (2026-11-21 wedge): the resolve now runs on the play
    # job behind the ack — the return is the ack (""), and the honest
    # failure line lands as the ack's edit.  No file is ever sent.
    assert out == ""
    _wait_play_job(chat.key, "some nonexistent song zzq")
    edited = "\n".join(_edit_texts(rt))
    assert "couldn't find" in edited
    assert "soundcloud-search" in edited
    rt.gateway.send_file.assert_not_called()


def test_found_but_blocked_everywhere_names_every_block():
    rt = _handler()
    chat = _chat()
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.side_effect = [
        {"ok": False, "reason": "This video is DRM protected"},
        {"ok": False, "reason": "YouTube download failed: video unavailable"},
    ]
    out, sent = rt._play_send_with_fallthrough(
        engine, dict(REAL), [dict(YT_REAL)], SEARCH_ATTEMPTS,
        chat, match=MATCH, query="lifestyle (YA MAN) by Ayo Maff")
    assert sent is False
    rt.gateway.send_file.assert_not_called()
    assert "couldn't download" in out
    assert "DRM" in out
    assert "video unavailable" in out
    assert "pick:" not in out  # nothing downloadable to offer


# ── pick-list round-trip: the owner's choice IS delivered ────────────


def test_picklist_choice_delivers_the_chosen_candidate():
    rt = _handler()
    chat = _chat()
    rt._ref_from_key = lambda key: chat
    engine = mock.Mock()
    engine.queue.return_value = []
    engine._enqueue.side_effect = lambda p, k, t, **kw: {
        "kind": k, "path": p, "title": t, "artist": kw.get("artist", "")}
    # Slice 239: re-pinned to the floored contract. The first half
    # is no longer "the blocked-match outcome that produces the
    # pick-list" from the namesake — the floor excludes the namesake
    # (a different song by a contradicting artist), so the list is
    # produced by the ELIGIBLE re-upload instead, with the namesake
    # absent from it. The owner still picks ON PURPOSE — now the
    # offered re-upload — and the choice is still delivered.
    engine.download.return_value = {
        "ok": False, "reason": "This video is DRM protected"}
    out, _sent = rt._play_send_with_fallthrough(
        engine, dict(REAL), [dict(NAMESAKE), dict(REUP)], SEARCH_ATTEMPTS,
        chat, match=MATCH, query="lifestyle (YA MAN) by Ayo Maff")
    assert engine.download.call_count == 1
    assert engine.download.call_args[0][0]["path"] == SC_URL
    # The list is offered — for the re-upload, never the namesake.
    assert "pick one" in out
    assert "Ya Man Ain't Me" not in out
    assert _REUP_PICK_ROW in out
    token = re.search(r"pick:([0-9a-f]{8})", out).group(1)
    # ...then the owner picks the offered re-upload ON PURPOSE.
    engine.download.return_value = {
        "ok": True, "path": "/tmp/reup.mp3",
        "title": "Lifestyle (YA MAN) [reup]"}
    with mock.patch("nomorals.media.playback.PlaybackEngine",
                    return_value=engine):
        ack = rt._control_play(f"pick {token} 1", chat.key)
    assert ack == ""
    job = _wait_play_job(chat.key, "Lifestyle (YA MAN) [reup]")
    rt.gateway.send_file.assert_called_once()
    assert "/tmp/reup.mp3" in rt.gateway.send_file.call_args[0]
    assert "Lifestyle (YA MAN) [reup]" in str(job.result.get("text") or "")


# ── (5) delivered identity: caption + filename ────────────────────────


def test_template_filename_replaced_by_real_identity(tmp_path):
    rt = _handler()
    chat = _chat()
    engine = mock.Mock()
    engine.queue.return_value = []
    landed = tmp_path / "playlist [playlist].mp3"
    landed.write_bytes(b"ID3-fake-audio")
    engine.download.return_value = {
        "ok": True, "path": str(landed), "title": "Lifestyle (YA MAN)"}
    out, sent = rt._play_send_with_fallthrough(
        engine, dict(REAL), [], SEARCH_ATTEMPTS, chat,
        match=MATCH, query="lifestyle (YA MAN) by Ayo Maff")
    assert sent is True
    rt.gateway.send_file.assert_called_once()
    sent_path = rt.gateway.send_file.call_args[0][2]
    caption = rt.gateway.send_file.call_args[1]["caption"]
    assert sent_path.endswith("Ayo Maff - Lifestyle (YA MAN).mp3")
    assert "playlist" not in sent_path
    # The caption/final line carries the full identity — the
    # artist the source knew rides along, never dropped.
    assert caption == _LIFESTYLE_LINE
    assert out == caption


def test_card_header_is_double_struck_not_plain():
    # Negative control (slice 237): the delivered Lifestyle line is
    # the design system's styled card, not the stale plain render.
    # If production ever rendered plain again, this fails — the
    # re-pin above is not vacuous.
    rt = _handler()
    chat = _chat()
    engine = mock.Mock()
    engine.queue.return_value = []
    engine.download.return_value = {
        "ok": True, "path": "/tmp/real.mp3", "title": "Lifestyle (YA MAN)"}
    out, sent = rt._play_send_with_fallthrough(
        engine, dict(REAL), [], SEARCH_ATTEMPTS, chat,
        match=MATCH, query="lifestyle (YA MAN) by Ayo Maff")
    assert sent is True
    assert '💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥' in out
    assert '♪ ℒ𝒾𝒻ℯ𝓈𝓉𝓎𝓁ℯ (𝒴𝒜 ℳ𝒜𝒩) ♫' in out
    assert '🎤 𝒜𝓎ℴ ℳ𝒶𝒻𝒻' in out
    assert '💾 Save · ▶️ Similar · ▶️ Preview: tap below, or reply /save to this song' in out
    assert '💥 Devon music engine 💥' not in out
    assert '♪ Ｌｉｆｅｓｔｙｌｅ （ＹＡ ＭＡＮ） ♫' not in out
    assert '🎤 Ayo Maff' not in out


def test_good_filename_sent_as_is(tmp_path):
    rt = _handler()
    chat = _chat()
    engine = mock.Mock()
    engine.queue.return_value = []
    landed = tmp_path / "Lifestyle (YA MAN) [2361175013].mp3"
    landed.write_bytes(b"ID3-fake-audio")
    engine.download.return_value = {
        "ok": True, "path": str(landed), "title": "Lifestyle (YA MAN)"}
    rt._play_send_with_fallthrough(
        engine, dict(REAL), [], SEARCH_ATTEMPTS, chat,
        match=MATCH, query="lifestyle (YA MAN) by Ayo Maff")
    sent_path = rt.gateway.send_file.call_args[0][2]
    assert sent_path == str(landed)


def test_single_send_path_also_carries_identity(tmp_path):
    rt = _handler()
    chat = _chat()
    engine = mock.Mock()
    engine.queue.return_value = []
    landed = tmp_path / "playlist [playlist].mp3"
    landed.write_bytes(b"ID3-fake-audio")
    engine.download.return_value = {
        "ok": True, "path": str(landed), "title": "Lifestyle (YA MAN)"}
    text, sent = rt._play_send_in_chat_result(
        engine, dict(REAL), chat)
    assert sent is True
    sent_path = rt.gateway.send_file.call_args[0][2]
    assert sent_path.endswith("Ayo Maff - Lifestyle (YA MAN).mp3")


# ── end-to-end: today's two incidents through _control_play ──────────


def _e2e_handler(resolution, candidates, attempts):
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = mock.Mock()
    rt.gateway.send.return_value = mock.Mock(ok=True)
    rt.gateway.send_file.return_value = mock.Mock(ok=True)
    chat = _chat()
    rt._ref_from_key = lambda key: chat
    engine = mock.Mock()
    engine._enqueue.side_effect = lambda p, k, t, **kw: {
        "kind": k, "path": p, "title": t, "artist": kw.get("artist", "")}
    engine.queue.return_value = [{"title": "x"}]
    return rt, chat, engine


def test_e2e_blocked_exact_match_no_substitution():
    """Incident #2: exact on SoundCloud (blocked) + 'Dealer' on iTunes."""
    sc_res = ResolvedAudio(
        ok=True, path_or_url=SC_URL, title="Lifestyle (YA MAN)",
        artist="Ayo Maff", kind="soundcloud",
        source_name="SoundCloud search",
        attempts=["workspace-scan — failed",
                  "soundcloud-search — ok (SoundCloud search)"])
    sc_cand = ResolvedAudio(
        ok=True, path_or_url=SC_URL, title="Lifestyle (YA MAN)",
        artist="Ayo Maff", kind="soundcloud",
        source_name="SoundCloud search")
    dealer_cand = ResolvedAudio(
        ok=True, path_or_url=DEALER["path"], title="Dealer",
        artist="Some Dealer", kind="itunes",
        source_name="iTunes search (30s preview)",
        downloadable=False, preview_only=True)
    attempts = ["netnaija-search — no results",
                "soundcloud-search — ok (1)",
                "itunes-search — ok (8)"]
    rt, chat, engine = _e2e_handler(sc_res, None, None)
    engine.download.return_value = {
        "ok": False, "reason": "This video is DRM protected"}
    with mock.patch("nomorals.media.resolver.SourceResolver") as SR, \
            mock.patch("nomorals.media.playback.PlaybackEngine",
                       return_value=engine):
        SR.return_value.resolve.return_value = sc_res
        SR.return_value.search_candidates_detailed.return_value = (
            [sc_cand, dealer_cand], attempts)
        ack = rt._control_play("lifestyle (YA MAN) by Ayo Maff", chat.key)
    assert ack == ""
    _wait_play_job(chat.key, "Lifestyle (YA MAN)")
    # 'Dealer' was never attempted and never sent.
    assert engine.download.call_count == 1
    rt.gateway.send_file.assert_not_called()
    text = "\n".join(_edit_texts(rt))
    assert "DRM" in text
    # Preview law (2026-11-05): an iTunes hit is a 30s preview — it is
    # NOT offered as a pick either.  A pick-list entry must be a
    # genuine full-track candidate; with none here, there is no list.
    assert "Dealer" not in text
    assert not re.search(r"pick:[0-9a-f]{8}", text)


def test_e2e_namesake_chain_pick_real_match_sent():
    """Incident #1: the chain's first pick is the namesake; the real
    match sits in the candidate sweep and downloads — IT is sent."""
    sc_res = ResolvedAudio(
        ok=True, path_or_url=NAMESAKE["path"], title="Ya Man Ain't Me",
        artist="Cover Crew", kind="soundcloud",
        source_name="SoundCloud search",
        attempts=["workspace-scan — failed",
                  "soundcloud-search — ok (SoundCloud search)"])
    ns_cand = ResolvedAudio(
        ok=True, path_or_url=NAMESAKE["path"], title="Ya Man Ain't Me",
        artist="Cover Crew", kind="soundcloud",
        source_name="SoundCloud search")
    yt_cand = ResolvedAudio(
        ok=True, path_or_url=YT_REAL["path"], title="Lifestyle (YA MAN)",
        artist="Ayo Maff", kind="youtube",
        source_name="YouTube search (yt-dlp)")
    attempts = ["soundcloud-search — ok (7)", "youtube-search — ok (3)"]
    rt, chat, engine = _e2e_handler(sc_res, None, None)
    # Slice 238 (slice-222 pattern): see test_blocked_on_a_sent_from_c
    # — the mocked landed file must name the track, not "yt-real".
    engine.download.return_value = {
        "ok": True, "path": "/tmp/Lifestyle (YA MAN).mp3", "title": "Lifestyle (YA MAN)"}
    with mock.patch("nomorals.media.resolver.SourceResolver") as SR, \
            mock.patch("nomorals.media.playback.PlaybackEngine",
                       return_value=engine):
        SR.return_value.resolve.return_value = sc_res
        SR.return_value.search_candidates_detailed.return_value = (
            [ns_cand, yt_cand], attempts)
        ack = rt._control_play("lifestyle (YA MAN)", chat.key)
    assert ack == ""
    job = _wait_play_job(chat.key, "Ya Man Ain't Me")
    attempted = [c[0][0]["path"] for c in engine.download.call_args_list]
    assert attempted == [YT_REAL["path"]]
    rt.gateway.send_file.assert_called_once()
    assert "/tmp/Lifestyle (YA MAN).mp3" in rt.gateway.send_file.call_args[0]
    assert job.result.get("text") == _LIFESTYLE_LINE
