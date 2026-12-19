"""One-card music fix (owner, 2026-12-01 — live defect, screenshot):

/play used to land as THREE messages (a plain text card, the audio
as a separate message, the design only on the lyrics reply).  Now
it is ONE card: the audio rides inside the one play message with
the designed caption and the buttons, the ack that announced the
download is deleted once the file lands, and the design shows at
every stage.  The header is "Devon music engine" (the footer
"Powered by peacethefirst" stays exactly).  Lyrics come from more
than one real source — lrclib first, then lyrics.ovh — never
generated, never invented.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

import pytest


@pytest.fixture(autouse=True)
def _isolated_download_failure_home(tmp_path, monkeypatch):
    # The fall-through consults the durable download-failure memory,
    # so tests reusing fixture URLs must not share one home — a URL
    # recorded dead by an earlier test would otherwise be skipped by
    # the next (the fallthrough file's fixture, same reason).
    from nomorals.media import download_failures as _df

    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    _df.clear_failures()
    yield
    _df.clear_failures()


class _FakeGateway:
    """Records sends/files/edits/deletes; plays the adapter."""

    def __init__(self):
        self.sent = []    # (platform, chat, text)
        self.files = []   # (platform, target, path, caption, buttons)
        self.edits = []   # (message_id, text)
        self.deletes = []  # (message_id,)
        self._n = 0

    def send(self, platform, chat, text, **kw):
        self._n += 1
        self.sent.append((platform, chat, text))
        return SimpleNamespace(ok=True, platform=platform,
                               message_id=f"m{self._n}")

    def send_file(self, platform, target, path, caption="", kind=None,
                  buttons=None):
        self.files.append((platform, target, path, caption, buttons))
        return SimpleNamespace(ok=True, platform=platform,
                               message_id="f1")

    def _adapter_for(self, platform):
        return self

    def edit_message(self, chat, message_id, text, *, buttons=None):
        self.edits.append((str(message_id), text))
        return {"ok": True}

    def delete_message(self, chat, message_id):
        self.deletes.append(str(message_id))
        return {"ok": True}

    def edit_progress(self, chat, message_id, text):
        self.edits.append((str(message_id), text))
        return {"ok": True}


class _NoDeleteGateway(_FakeGateway):
    """A surface with no delete verb (WhatsApp today): the ack
    falls back to the edit — today's behaviour, preserved."""

    delete_message = None  # type: ignore[assignment]


def _handler(*, gateway=None):
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = gateway if gateway is not None else _FakeGateway()
    return rt


def _chat(chat_id="card-1"):
    chat = mock.Mock()
    chat.platform = "telegram"
    chat.chat_id = chat_id
    chat.key = f"telegram:{chat_id}"
    return chat


def _item(title="Deep Wounds", artist="TBANKZZ"):
    return {"kind": "soundcloud", "path": "https://soundcloud.com/a/b",
            "title": title, "artist": artist}


def _collect(chat_key, title="Deep Wounds", timeout=10.0):
    from nomorals.core.jobs import shared_registry

    snaps = shared_registry().list(
        labels={"owner": "play", "chat": chat_key, "title": title})
    assert snaps, f"no play job for {chat_key}/{title}"
    job = shared_registry().collect(snaps[-1]["id"], timeout=timeout)
    assert job is not None and job.done(), \
        f"job never finished: {job.status if job else None}"
    return job


def _collect_play_job(chat_key, title, timeout=10.0):
    """The ack-first play job is registered under the raw query and
    relabelled to the resolved title once the worker resolves, so
    poll until the label matches (the fallthrough file's pattern)."""
    import time

    from nomorals.core.jobs import shared_registry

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


def _sent_texts(rt):
    return [t for _p, _c, t in rt.gateway.sent]


# ── 1: one card — audio inside the one play message ───────────────────


def test_one_card_audio_inside_the_play_message():
    from nomorals.media.music_card import render_music_stage

    rt = _handler()
    chat = _chat("card-1")
    engine = mock.Mock()
    engine.download.return_value = {
        "ok": True, "path": "/tmp/deep.mp3", "title": "Deep Wounds"}
    engine.queue.return_value = []
    ack = render_music_stage(
        "Deep Wounds", "TBANKZZ", "⏳ looking for the track…")
    out = rt._play_download_bg(
        chat, chat.key, ack,
        lambda: rt._play_send_in_chat_result(
            engine, _item(), chat),
        title="Deep Wounds", artist="TBANKZZ")
    assert out == ""
    job = _collect(chat.key)
    res = job.result
    assert res["sent"] is True and res["delivered"] is True
    assert res["ack_deleted"] is True
    # Exactly one text send (the ack), exactly one file, no
    # follow-up text at all — the live defect was three messages.
    assert _sent_texts(rt) == [ack]
    assert len(rt.gateway.files) == 1
    _plat, _target, path, caption, buttons = rt.gateway.files[0]
    assert path == "/tmp/deep.mp3"
    # The file carries the designed caption AND the buttons.
    assert caption.startswith("✦")
    assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in caption
    assert "𝒟ℯℯ𝓅 𝒲ℴ𝓊𝓃𝒹𝓈" in caption
    assert "🎤 𝒯ℬ𝒜𝒩𝒦𝒵𝒵" in caption
    assert "Powered by peacethefirst" in caption
    assert "Versions:" in caption
    assert "Lyrics:" in caption
    assert buttons, "the version buttons must ride the one card"
    # The ack is DELETED — never edited to a copy of the caption.
    assert rt.gateway.deletes == ["m1"]
    assert all(t != caption for _m, t in rt.gateway.edits), \
        "the ack was edited to a copy of the caption — two cards"


def test_no_delete_verb_falls_back_to_the_ack_edit():
    """A surface without delete keeps today's behaviour: the ack
    is edited to the raw caption (the duplicate card the delete
    would have removed) — never a crash, never a double-wrapped
    card."""
    rt = _handler(gateway=_NoDeleteGateway())
    chat = _chat("card-2")
    engine = mock.Mock()
    engine.download.return_value = {
        "ok": True, "path": "/tmp/deep.mp3", "title": "Deep Wounds"}
    engine.queue.return_value = []
    rt._play_download_bg(
        chat, chat.key, "⏳ Deep Wounds",
        lambda: rt._play_send_in_chat_result(
            engine, _item(), chat),
        title="Deep Wounds", artist="TBANKZZ")
    job = _collect(chat.key)
    assert job.result["sent"] is True
    assert job.result["ack_deleted"] is False
    assert rt.gateway.deletes == []
    assert len(rt.gateway.files) == 1
    caption = rt.gateway.files[0][3]
    assert rt.gateway.edits[-1] == ("m1", caption)
    # Not double-wrapped: the edit is the caption itself, the
    # header appears exactly once.
    assert rt.gateway.edits[-1][1].count("𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼") == 1


# ── 2: the design shows at every stage, artist with the song ─────────


def test_control_play_ack_carries_card_artist_and_song():
    """The /play ack itself is the designed card — header, song
    and artist — not the plain "⏳ <query>" the owner saw."""
    from nomorals.media.resolver import ResolvedAudio

    rt = _handler()
    chat = _chat("card-3")
    rt._ref_from_key = lambda key: chat
    cand = ResolvedAudio(
        ok=True, path_or_url="https://www.youtube.com/watch?v=abcdefghijk",
        title="Deep Wounds", artist="TBANKZZ", kind="youtube",
        source_name="YouTube search (yt-dlp)")
    engine = mock.Mock()
    engine._enqueue.side_effect = lambda p, k, t, **kw: {
        "kind": k, "path": p, "title": t, "artist": kw.get("artist", "")}
    engine.queue.return_value = [{"title": "Deep Wounds"}]
    engine.download.return_value = {
        "ok": True, "path": "/tmp/deep.mp3", "title": "Deep Wounds"}
    with mock.patch("nomorals.media.resolver.SourceResolver") as SR, \
            mock.patch("nomorals.media.playback.PlaybackEngine",
                       return_value=engine):
        SR.return_value.resolve.return_value = cand
        SR.return_value.search_candidates_detailed.return_value = (
            [cand], ["youtube-search — ok (1)"])
        out = rt._control_play("deep wounds", "chat-key")
    assert out == ""
    job = _collect_play_job("chat-key", "Deep Wounds")
    assert job.result["sent"] is True
    # The ack goes out ACK-FIRST (2026-11-21 wedge): the resolve
    # runs on the background worker, so the ack can only carry the
    # owner's own words as typed — the design + the query, no
    # artist yet (there is none to know).  The artist appears the
    # moment the resolve lands — the file caption below.
    ack = _sent_texts(rt)[0]
    assert ack.startswith("✦")
    assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in ack
    assert "𝒹ℯℯ𝓅 𝓌ℴ𝓊𝓃𝒹𝓈" in ack
    assert "⏳ looking for the track…" in ack
    # The file that lands carries the resolved track WITH its artist.
    caption = rt.gateway.files[0][3]
    assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in caption
    assert "𝒟ℯℯ𝓅 𝒲ℴ𝓊𝓃𝒹𝓈" in caption
    assert "🎤 𝒯ℬ𝒜𝒩𝒦𝒵𝒵" in caption
    assert "Powered by peacethefirst" in caption


def test_trying_edit_carries_the_card_between_candidates():
    """The per-candidate "trying" note lands on the ack dressed
    in the card — song + artist — never plain text."""
    rt = _handler()
    chat = _chat("card-4")
    sc = _item()
    yt = {"kind": "youtube",
          "path": "https://www.youtube.com/watch?v=abcdefghijk",
          "title": "Deep Wounds", "artist": "TBANKZZ"}
    engine = mock.Mock()
    engine.download.side_effect = [
        {"ok": False, "reason": "This video is DRM protected"},
        {"ok": True, "path": "/tmp/deep.mp3", "title": "Deep Wounds"}]
    engine.queue.return_value = []
    rt._play_download_bg(
        chat, chat.key, "⏳ Deep Wounds",
        lambda: rt._play_send_with_fallthrough(
            engine, sc, [yt], ["soundcloud-search — ok (1)",
                               "youtube-search — ok (1)"], chat),
        title="Deep Wounds", artist="TBANKZZ")
    job = _collect(chat.key)
    assert job.result["sent"] is True
    edits = [t for _m, t in rt.gateway.edits]
    trying = [t for t in edits if "trying" in t]
    assert trying, f"no per-candidate note recorded: {edits!r}"
    assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in trying[0]
    assert "𝒟ℯℯ𝓅 𝒲ℴ𝓊𝓃𝒹𝓈" in trying[0]
    assert "🎤 𝒯ℬ𝒜𝒩𝒦𝒵𝒵" in trying[0]


def test_failure_edit_carries_the_card_not_plain_text():
    rt = _handler()
    chat = _chat("card-5")
    engine = mock.Mock()
    engine.download.return_value = {
        "ok": False, "reason": "This video is DRM protected"}
    engine.queue.return_value = []
    rt._play_download_bg(
        chat, chat.key, "⏳ Deep Wounds",
        lambda: rt._play_send_in_chat_result(
            engine, _item(), chat),
        title="Deep Wounds", artist="TBANKZZ")
    job = _collect(chat.key)
    assert job.result["sent"] is False
    assert rt.gateway.files == []
    assert len(rt.gateway.edits) == 1
    edit = rt.gateway.edits[0][1]
    assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in edit
    assert "𝒟ℯℯ𝓅 𝒲ℴ𝓊𝓃𝒹𝓈" in edit
    assert "🎤 𝒯ℬ𝒜𝒩𝒦𝒵𝒵" in edit
    assert "couldn't download" in edit
    assert rt.gateway.deletes == []  # no delete on a failure


def test_progress_renders_show_resolved_title_and_artist():
    """Once the worker resolves, the progress renders name the
    resolved track WITH its artist — the ack-first query without
    an artist must not come back mid-download."""
    from nomorals.core.ids import new_short_id
    from nomorals.core.progress_events import DOWNLOADING, ProgressTracker

    rt = _handler()
    chat = _chat("card-6")
    tracker = ProgressTracker(op_id=new_short_id("dl"),
                              title="deep wounds")

    def _body():
        # The worker resolved: relabel, then a download stage fires.
        rt._play_dl_relabel_current_job("Deep Wounds", "TBANKZZ")
        tracker.set_stage(DOWNLOADING, note="fetching bytes")
        return "couldn't download the audio: gone", False

    rt._play_download_bg(
        chat, chat.key, "⏳ deep wounds", _body,
        title="deep wounds", artist="", tracker=tracker)
    # Poll: the body relabels the job to the resolved title.
    job = _collect_play_job(chat.key, "Deep Wounds")
    assert job.result["sent"] is False
    edits = [t for _m, t in rt.gateway.edits]
    assert len(edits) == 2, f"expected progress + failure edits: {edits}"
    for text in edits:
        assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in text
        assert "𝒟ℯℯ𝓅 𝒲ℴ𝓊𝓃𝒹𝓈" in text
        assert "🎤 𝒯ℬ𝒜𝒩𝒦𝒵𝒵" in text
    assert "Downloading" in edits[0]
    assert "couldn't download" in edits[1]


# ── 3: the header is Devon, the footer stays peacethefirst ────────────


def test_header_is_devon_footer_stays_peacethefirst():
    from nomorals.media.music_card import BRAND_LINE, render_music_caption, render_music_text_card

    assert BRAND_LINE == "Devon music engine"
    card = render_music_text_card("Deep Wounds", "TBANKZZ")
    assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in card
    assert "Peacethefirst music engine" not in card
    caption = render_music_caption("Deep Wounds", "TBANKZZ")
    assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in caption
    assert caption.rstrip().endswith("Powered by peacethefirst")


def test_url_title_is_never_fullwidth_mangled():
    from nomorals.media.music_card import render_music_text_card

    card = render_music_text_card("https://example.com/clip.mp3", "")
    assert "https://example.com/clip.mp3" in card


# ── 4: lyrics from more than one real source, never invented ──────────


def _stub_lyrics(monkeypatch, calls):
    """Stub the lyrics _get_json seam: lrclib 404s, lyrics.ovh
    answers with the real Coldplay "Yellow" lines (the live
    response verified 2026-12-01). The in-process cache is cleared
    first — a cached answer from an earlier test would otherwise
    win over the stub."""
    from nomorals.media import lyrics as lyrics_mod

    lyrics_mod._cache.clear()

    def _fake(url: str):
        calls.append(url)
        if "lrclib" in url:
            return 404, None
        if "lyrics.ovh" in url:
            return 200, {"lyrics": "Look at the stars\n"
                                   "Look how they shine for you"}
        return 0, None

    monkeypatch.setattr(lyrics_mod, "_get_json", _fake)


def test_lyrics_ovh_answers_when_lrclib_misses(monkeypatch):
    from nomorals.media.lyrics import fetch_lyrics

    calls: list[str] = []
    _stub_lyrics(monkeypatch, calls)
    result = fetch_lyrics("Yellow", "Coldplay")
    assert result.ok is True
    assert result.source == "lyrics.ovh"
    assert result.plain_lines[0] == "Look at the stars"
    assert any("lrclib" in u for u in calls)
    assert any("lyrics.ovh" in u for u in calls)


def test_lrclib_still_first_when_it_has_them(monkeypatch):
    from nomorals.media import lyrics as lyrics_mod
    from nomorals.media.lyrics import fetch_lyrics

    calls: list[str] = []

    def _fake(url: str):
        calls.append(url)
        if "lrclib" in url and "/get?" in url:
            return 200, {"trackName": "Yellow", "artistName": "Coldplay",
                         "plainLyrics": "Look at the stars",
                         "syncedLyrics": None, "duration": 266.0,
                         "instrumental": False}
        return 404, None

    monkeypatch.setattr(lyrics_mod, "_get_json", _fake)
    lyrics_mod._cache.clear()
    result = fetch_lyrics("Yellow", "Coldplay")
    assert result.ok is True
    assert result.source == "lrclib"
    assert result.plain_lines == ["Look at the stars"]
    assert not any("lyrics.ovh" in u for u in calls), \
        "ovh must not be tried once lrclib answered"


def test_all_sources_miss_is_honest_and_names_both(monkeypatch):
    from nomorals.media import lyrics as lyrics_mod
    from nomorals.media.lyrics import fetch_lyrics

    monkeypatch.setattr(lyrics_mod, "_get_json",
                        lambda url: (404, None))
    # The notjustok rung fetches HTML, not JSON — stub that seam too
    # so this test never touches the network.
    monkeypatch.setattr(lyrics_mod, "_get_text",
                        lambda url: (404, ""))
    lyrics_mod._cache.clear()
    result = fetch_lyrics("Deep Wounds", "TBANKZZ")
    assert result.ok is False
    assert "lrclib" in result.reason and "lyrics.ovh" in result.reason
    assert "Deep Wounds" in result.reason


def test_empty_artist_skips_lyrics_ovh(monkeypatch):
    from nomorals.media.lyrics import fetch_lyrics

    calls: list[str] = []
    _stub_lyrics(monkeypatch, calls)
    result = fetch_lyrics("Yellow", "")
    assert result.ok is False  # lrclib 404s; ovh has no artist to ask
    assert not any("lyrics.ovh" in u for u in calls)


# ── 5: the delete verb itself ──────────────────────────────────────────


def test_bot_adapter_delete_message_calls_delete_message():
    from nomorals.social.chat.base import ChatKind, ChatRef
    from nomorals.social.chat.telegram import TelegramBotAdapter

    calls: list[tuple] = []
    adapter = TelegramBotAdapter.__new__(TelegramBotAdapter)
    adapter._api = lambda method, **kw: calls.append((method, kw))  # type: ignore[attr-defined]
    out = adapter.delete_message(
        ChatRef(platform="telegram", chat_id="12345", kind=ChatKind.DM),
        "77")
    assert out == {"ok": True}
    assert calls == [("deleteMessage", {"chat_id": 12345,
                                        "message_id": 77})]


def test_bot_adapter_delete_message_failure_is_none_not_raise():
    from nomorals.social.chat.base import ChatKind, ChatRef
    from nomorals.social.chat.telegram import TelegramBotAdapter

    adapter = TelegramBotAdapter.__new__(TelegramBotAdapter)

    def _boom(method, **kw):
        raise RuntimeError("message to delete not found")

    adapter._api = _boom  # type: ignore[attr-defined]
    out = adapter.delete_message(
        ChatRef(platform="telegram", chat_id="12345", kind=ChatKind.DM),
        "77")
    assert out is None


def test_mtproto_adapter_delete_message_delegates_to_revoke():
    from nomorals.social.chat.base import ChatKind, ChatRef
    from nomorals.social.chat.telegram import TelegramAdapter

    calls: list[tuple] = []
    adapter = TelegramAdapter.__new__(TelegramAdapter)
    adapter.revoke_message = lambda chat, mid: calls.append(  # type: ignore[method-assign]
        (chat, mid)) or {"ok": True}
    chat = ChatRef(platform="telegram", chat_id="12345",
                   kind=ChatKind.DM)
    out = adapter.delete_message(chat, "77")
    assert out == {"ok": True}
    assert calls == [(chat, "77")]
