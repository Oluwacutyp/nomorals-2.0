"""Music text-art card + lyrics renderer.

Owner correction 2026-11-30 14:27 MST: the "card" is TEXT ART in the
message (cool design arts in text and emoticons/kaomoji, headed
"𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼") — NOT an image. And: "a lyrics
renderer too sounds solid can come in different forms with button
to have lyrics or downloaded audios, the best will be videos style
like edits."

The lyrics fixture is REAL lrclib data: ``tests/fixtures/
lrclib_lucid_dreams.json`` is the verbatim live response for Juice
WRLD "Lucid Dreams" fetched from https://lrclib.net/api/get this
lane (HTTP 200, 40,532 bytes) — real lyrics for a real song, never
placeholder text. The lyric-video render test uses a short tone so
it stays fast; the REAL song proof is the finished MP4 under the
verify dir (prove.py checks its streams + line-level sync).
"""

import json
import math
import struct
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

TREE = Path(__file__).resolve().parents[1]
FIXTURE = TREE / "tests" / "fixtures" / "lrclib_lucid_dreams.json"


def _fixture_record():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _handler():
    """A bare RuntimeMediaMixin with a mock gateway + a _ref_from_key
    stub (the mixin assumes the composed runtime carries it)."""
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = mock.Mock()
    rt.gateway.send.return_value = mock.Mock(ok=True)
    rt.gateway.send_file.return_value = mock.Mock(ok=True)
    chat = mock.Mock()
    chat.platform = "telegram"
    chat.chat_id = "12345"
    chat.key = "telegram:12345"
    rt._ref_from_key = lambda key: chat if key else None
    rt._chat = chat
    return rt


def _store_record(rt, title="Lucid Dreams", artist="Juice WRLD",
                  path="/tmp/lucid-dreams.mp3", duration=240.0):
    return rt._play_store_version_record(
        title, artist, title, "file", path, duration)


def _tone_wav(path: Path, seconds: float = 5.0) -> Path:
    """A 5s 440Hz tone WAV — a real audio file for the render test."""
    rate = 22050
    frames = int(rate * seconds)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"".join(
            struct.pack("<h", int(12000 * math.sin(
                2 * math.pi * 440 * i / rate)))
            for i in range(frames)))
    return path


# ── the text-art card ──────────────────────────────────────────────


class TestTextArtCard:
    def test_card_has_header_script_title_artist_kaomoji(self):
        from nomorals.media.music_card import render_music_text_card

        card = render_music_text_card("Lucid Dreams", "Juice WRLD")
        lines = card.splitlines()
        assert lines[1] == "💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥"
        assert "ℒ𝓊𝒸𝒾𝒹 𝒟𝓇ℯ𝒶𝓂𝓈" in card
        assert "𝒥𝓊𝒾𝒸ℯ 𝒲ℛℒ𝒟" in card
        assert "(^～^;ゞ" in card
        assert card.startswith("✦")

    def test_fullwidth_maps_ascii_only(self):
        from nomorals.media.music_card import to_fullwidth

        assert to_fullwidth("Lucid Dreams 123!") == \
            "Ｌｕｃｉｄ Ｄｒｅａｍｓ １２３！"
        assert to_fullwidth("déjà vu") == "ｄéｊà ｖｕ"

    def test_card_truncates_long_titles_and_handles_empty(self):
        from nomorals.media.music_card import render_music_text_card

        long_title = "A Very Long Song Title That Keeps Going And Going"
        card = render_music_text_card(long_title, "Some Artist")
        assert "…" in card
        assert len(card) < 1024
        empty = render_music_text_card("", "")
        assert "𝒶𝓊𝒹𝒾ℴ" in empty  # the fallback title, in script
        assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in empty
        assert "🎤" not in empty  # no artist line when there is no artist

    def test_card_never_raises(self):
        from nomorals.media.music_card import render_music_text_card

        assert render_music_text_card(None, None)  # type: ignore[arg-type]
        assert render_music_text_card("x" * 500, "y" * 500)


# ── lrclib fetch + parse (fixture = real live response) ────────────


class TestLrclibFetch:
    @pytest.fixture(autouse=True)
    def _clear_cache(self):
        # fetch_lyrics caches in-process for an hour; each test
        # must see its own stubbed _get_json, not the previous
        # test's cached result.
        import nomorals.media.lyrics as lyrics

        lyrics._cache.clear()
        yield
        lyrics._cache.clear()

    def test_fetch_returns_real_synced_lines_from_fixture(self, monkeypatch):
        # The fixture is the verbatim live lrclib record for Juice
        # WRLD "Lucid Dreams" — the fetch parses it into real
        # synced lines, never placeholder text.
        import nomorals.media.lyrics as lyrics

        record = _fixture_record()
        monkeypatch.setattr(
            lyrics, "_get_json",
            lambda url: (200, record) if "/get?" in url else (404, None))
        result = lyrics.fetch_lyrics("Lucid Dreams", "Juice WRLD")
        assert result.ok is True
        assert result.title == "Lucid Dreams"
        assert result.artist == "Juice WRLD"
        assert result.synced is True
        # 73 timestamped LRC lines in the raw record, minus the 3
        # empty slots parse_lrc skips (its docstring's contract).
        assert len(result.synced_lines) == 70
        assert result.synced_lines[0] == (0.22, "Enviyon on the mix")
        # The raw LRC has an empty slot at [00:02.87] (parse_lrc
        # skips it), so the "No, no, no, no" line is index 1.
        assert result.synced_lines[1] == (7.13, "No, no, no, no")
        assert any("shadows in my room" in ln
                   for ln in result.plain_lines)
        assert result.duration == 240.0
        assert result.instrumental is False

    def test_fetch_search_fallback_on_404(self, monkeypatch):
        import nomorals.media.lyrics as lyrics

        record = _fixture_record()
        calls = []

        def _fake(url):
            calls.append(url)
            if "/get?" in url:
                return 404, None
            return 200, [record]

        monkeypatch.setattr(lyrics, "_get_json", _fake)
        result = lyrics.fetch_lyrics("Lucid Dreams", "Juice WRLD")
        assert result.ok is True
        assert result.synced is True
        assert any("/search?" in url for url in calls)

    def test_fetch_miss_is_honest(self, monkeypatch):
        import nomorals.media.lyrics as lyrics

        monkeypatch.setattr(lyrics, "_get_json",
                            lambda url: (404, None))
        result = lyrics.fetch_lyrics("No Such Song At All", "Nobody")
        assert result.ok is False
        assert "no lyrics found" in result.reason

    def test_fetch_network_failure_is_honest(self, monkeypatch):
        import nomorals.media.lyrics as lyrics

        monkeypatch.setattr(lyrics, "_get_json", lambda url: (0, None))
        result = lyrics.fetch_lyrics("Lucid Dreams", "Juice WRLD")
        assert result.ok is False

    def test_parse_lrc_skips_tags_and_empty_lines(self):
        from nomorals.media.lyrics import parse_lrc

        lines = parse_lrc(
            "[ti:Lucid Dreams]\n[ar:Juice WRLD]\n"
            "[00:00.22] Enviyon on the mix\n"
            "[00:02.87] \n"
            "[00:07.13] No, no, no, no\n"
            "no timestamp here\n"
            "[01:02.5] last line\n")
        assert lines == [(0.22, "Enviyon on the mix"),
                         (7.13, "No, no, no, no"),
                         (62.5, "last line")]

    def test_synced_words_split_line_windows_evenly(self):
        # Line windows are synced; the within-line split is even.
        # The first word of each line starts exactly at its lrclib
        # timestamp — that is the sync the video makes.
        from nomorals.media.lyrics import synced_words

        words = synced_words(
            [(0.22, "Enviyon on the mix"),
             (7.13, "No, no, no, no")], duration=240.0)
        # Line 1 spans 0.22 → 7.13 (6.91s over 4 words, 1.7275 each).
        assert words[0] == {"text": "Enviyon", "start": 0.22,
                            "end": 1.948, "timing_source": "lrclib-synced"}
        assert words[3]["text"] == "mix"
        # The last line's window runs to the track duration.
        # Tokens keep their punctuation ("No,").
        assert words[4] == {"text": "No,", "start": 7.13,
                            "end": 65.347, "timing_source": "lrclib-synced"}
        assert all(w["timing_source"] == "lrclib-synced" for w in words)

    def test_chunk_lyrics_never_splits_a_line(self):
        from nomorals.media.lyrics import chunk_lyrics

        text = "\n".join(f"line {i} " + "x" * 20 for i in range(200))
        chunks = chunk_lyrics(text, limit=500)
        assert len(chunks) > 1
        assert "\n".join(chunks) == text
        assert all(len(c) <= 500 for c in chunks)


# ── the lyrics button ──────────────────────────────────────────────


class TestLyricsButton:
    def test_lyrics_tap_returns_real_lyrics(self, monkeypatch):
        import nomorals.media.lyrics as lyrics

        record = _fixture_record()
        monkeypatch.setattr(
            lyrics, "_get_json",
            lambda url: (200, record) if "/get?" in url else (404, None))
        rt = _handler()
        token = _store_record(rt)
        reply = rt._play_lyrics_button(token, "telegram:12345")
        assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in reply
        assert "📜 Lyrics — Lucid Dreams — Juice WRLD" in reply
        assert "I still see your shadows in my room" in reply
        assert "lrclib, synced" in reply

    def test_lyrics_typed_path_works_without_a_token(self, monkeypatch):
        import nomorals.media.lyrics as lyrics

        record = _fixture_record()
        monkeypatch.setattr(
            lyrics, "_get_json",
            lambda url: (200, record) if "/get?" in url else (404, None))
        rt = _handler()
        reply = rt._play_lyrics_button("Lucid Dreams", "telegram:12345")
        assert "I still see your shadows in my room" in reply

    def test_lyrics_tap_expired_token_is_honest(self):
        rt = _handler()
        reply = rt._play_lyrics_button("deadbeef", "telegram:12345")
        assert "ran out" in reply
        assert "/play lyrics" in reply

    def test_lyrics_tap_missing_track_is_honest(self, monkeypatch):
        import nomorals.media.lyrics as lyrics

        monkeypatch.setattr(lyrics, "_get_json",
                            lambda url: (404, None))
        # The notjustok rung fetches HTML, not JSON — stub that seam
        # too so this test never touches the network.
        monkeypatch.setattr(lyrics, "_get_text",
                            lambda url: (404, ""))
        rt = _handler()
        token = _store_record(rt, title="No Such Song At All",
                              artist="Nobody")
        reply = rt._play_lyrics_button(token, "telegram:12345")
        assert "no lyrics found" in reply
        assert "No Such Song At All" in reply

    def test_lyrics_long_text_chunks(self, monkeypatch):
        # A 73-line lyric body is one message; a longer body chunks
        # — the first chunk returns, the rest go out as their own
        # messages, in order. (Stored under a distinct title so the
        # in-process lyrics cache does not hand back the earlier
        # test's short fixture result.)
        import nomorals.media.lyrics as lyrics

        record = _fixture_record()
        record["plainLyrics"] = "\n".join(
            f"line {i} " + "word " * 40 for i in range(100))
        monkeypatch.setattr(
            lyrics, "_get_json",
            lambda url: (200, record) if "/get?" in url else (404, None))
        monkeypatch.setattr(lyrics, "chunk_lyrics",
                            lambda text, limit=3500: ["chunk-one",
                                                     "chunk-two"])
        rt = _handler()
        token = _store_record(rt, title="Lucid Dreams (Long Version)")
        reply = rt._play_lyrics_button(token, "telegram:12345")
        assert reply == "chunk-one"
        sent = [c.args[2] for c in rt.gateway.send.call_args_list]
        assert sent == ["chunk-two"]


# ── the download button ────────────────────────────────────────────


class TestDownloadButton:
    def test_download_tap_resends_the_recorded_file(self):
        rt = _handler()
        token = _store_record(rt, path="/tmp/lucid-dreams.mp3")
        line = rt._play_download_button(token, "telegram:12345")
        calls = rt.gateway.send_file.call_args_list
        assert len(calls) == 1, calls
        assert calls[0].args[2] == "/tmp/lucid-dreams.mp3"
        assert calls[0].kwargs.get("kind") == "audio"
        assert "thumb" not in calls[0].kwargs
        assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in line

    def test_download_tap_expired_token_is_honest(self):
        rt = _handler()
        reply = rt._play_download_button("deadbeef", "telegram:12345")
        assert "ran out" in reply
        assert "/play" in reply


# ── the lyric-video button + build ─────────────────────────────────


class TestLyricVideo:
    def test_video_tap_renders_and_sends_the_mp4(self, monkeypatch):
        # The tap acks and runs the render in the background job;
        # the MP4 lands with a lyric caption. The render itself is
        # stubbed here — the real render is proven by the finished
        # MP4 under the verify dir (prove.py).
        import nomorals.media.lyrics as lyrics

        rt = _handler()
        rt._play_download_bg = lambda chat, key, ack, fn, **kw: fn()
        monkeypatch.setattr(
            lyrics, "build_lyric_video",
            lambda audio, title, artist, **kw: (
                "/tmp/lucid-lyric.mp4",
                {"timing": "lrclib-synced"}))
        token = _store_record(rt, path="/tmp/lucid-dreams.mp3")
        # The send returns (text, sent) — the shape the real
        # _play_download_bg wrapper unpacks (a bare string here
        # crashed the wrapper AFTER the file was sent, leaving the
        # ack stuck: the lyric-video hang's second half).
        text, sent = rt._play_lyric_video_button(token, "telegram:12345")
        assert sent is True
        assert "lyric video" in text
        calls = rt.gateway.send_file.call_args_list
        assert len(calls) == 1, calls
        assert calls[0].args[2] == "/tmp/lucid-lyric.mp4"
        assert calls[0].kwargs.get("kind") == "video"
        caption = calls[0].kwargs.get("caption") or ""
        assert "🎬 lyric video" in caption
        assert "synced lyrics, lrclib" in caption
        assert "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼" in caption

    def test_video_tap_expired_token_is_honest(self):
        rt = _handler()
        reply = rt._play_lyric_video_button("deadbeef", "telegram:12345")
        assert "ran out" in reply

    def test_video_send_no_lyrics_is_an_honest_refusal(self, monkeypatch):
        import nomorals.media.lyrics as lyrics

        rt = _handler()
        monkeypatch.setattr(
            lyrics, "build_lyric_video",
            mock.Mock(side_effect=ValueError(
                "no lyrics for 'X' — no lyrics found on lrclib")))
        reply, sent = rt._play_lyric_video_send(
            "X", "", "/tmp/x.mp3", rt._chat)
        assert sent is False
        assert "couldn't make the lyric video" in reply
        assert "no lyrics" in reply
        assert rt.gateway.send_file.call_count == 0

    def test_build_lyric_video_renders_short_clip(self, tmp_path,
                                                   monkeypatch):
        # A real render through the motion-studio seam, kept short
        # (5s tone, two synced lines, small frame) so it stays fast.
        # The full-song proof is the finished MP4 (prove.py).
        import nomorals.media.lyrics as lyrics

        audio = _tone_wav(tmp_path / "tone.wav", seconds=5.0)
        record = {"trackName": "Tone", "artistName": "Test",
                  "duration": 5.0, "instrumental": False,
                  "plainLyrics": "la la la\nna na na",
                  "syncedLyrics": ("[00:00.50] la la la\n"
                                   "[00:02.50] na na na")}
        monkeypatch.setattr(
            lyrics, "_get_json",
            lambda url: (200, record) if "/get?" in url else (404, None))
        out = tmp_path / "tone-lyric.mp4"
        path, info = lyrics.build_lyric_video(
            str(audio), "Tone", "Test", out=str(out),
            size=(360, 640), fps=12.0)
        assert Path(path).is_file()
        assert info["timing"] == "lrclib-synced"
        assert info["synced_lines"] == 2
        assert Path(path).stat().st_size > 0

    def test_build_lyric_video_plain_fallback_is_labelled(
            self, tmp_path, monkeypatch):
        import nomorals.media.lyrics as lyrics

        audio = _tone_wav(tmp_path / "tone.wav", seconds=5.0)
        record = {"trackName": "Tone Plain", "artistName": "Test",
                  "duration": 5.0, "instrumental": False,
                  "plainLyrics": "la la la\nna na na",
                  "syncedLyrics": ""}
        monkeypatch.setattr(
            lyrics, "_get_json",
            lambda url: (200, record) if "/get?" in url else (404, None))
        out = tmp_path / "tone-plain.mp4"
        _path, info = lyrics.build_lyric_video(
            str(audio), "Tone Plain", "Test", out=str(out),
            size=(360, 640), fps=12.0)
        assert info["timing"] == "estimated"
        assert info["synced_lines"] == 0

    def test_build_lyric_video_no_lyrics_refuses(self, tmp_path,
                                                  monkeypatch):
        import nomorals.media.lyrics as lyrics

        audio = _tone_wav(tmp_path / "tone.wav", seconds=5.0)
        monkeypatch.setattr(lyrics, "_get_json",
                            lambda url: (404, None))
        try:
            lyrics.build_lyric_video(str(audio), "Nope", "Nobody")
        except ValueError as exc:
            assert "no lyrics" in str(exc)
        else:  # pragma: no cover - the refusal is the behavior
            raise AssertionError("expected a ValueError")


# ── the keyboard carries all three new buttons ────────────────────


class TestPlayKeyboard:
    def test_keyboard_has_lyrics_download_and_video_rows(self):
        rt = _handler()
        keyboard = rt._play_version_keyboard("a1b2c3d4")
        flat = [data for row in keyboard for _label, data in row]
        assert "play lyrics a1b2c3d4" in flat
        assert "play dl a1b2c3d4" in flat
        assert "play video a1b2c3d4" in flat
        assert "play ver a1b2c3d4 reverb" in flat
        assert all(len(data) <= 47 for data in flat)
        labels = [label for row in keyboard for label, _ in row]
        assert "📜 Lyrics" in labels
        assert "⬇️ Download" in labels
        assert "🎬 Lyric video" in labels

    def test_hint_names_the_typed_lyrics_path(self):
        rt = _handler()
        hint = rt._play_version_hint("Lucid Dreams")
        assert "/play lyrics Lucid Dreams" in hint
        assert "Reverb" in hint
