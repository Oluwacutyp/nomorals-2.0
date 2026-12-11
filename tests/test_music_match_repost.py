"""Tests for the artist+title matching spec (TI Blaze "Lose My Mind").

The rule: a search matches on ARTIST NAME + SONG TITLE together,
and the track does NOT have to be posted by the artist — a repost
of the same studio track by a random uploader is the same song.
The official channel never outranks a strong title + artist +
duration match from a repost, live/remix/cover penalties stay, and
below the confidence threshold nothing downloads blindly: the
ranked candidate list (with the match evidence) comes back so the
user can pick.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nomorals.music import download as dl_mod  # noqa: E402
from nomorals.music import match as match_mod  # noqa: E402
from nomorals.music.library import DownloadStore  # noqa: E402
from nomorals.music.settings import MusicSettings  # noqa: E402
from nomorals.music.track import Track  # noqa: E402


def _mp3(path: str, seconds: float = 1.0) -> str:
    subprocess.run(["ffmpeg", "-y", "-v", "error",
                    "-f", "lavfi", "-i",
                    f"sine=frequency=440:duration={seconds}",
                    "-c:a", "libmp3lame", "-q:a", "4", path],
                   check=True, timeout=60)
    return path


# The real track, as the user asks for it: 149.9s (the LoadedHitz
# verification of this exact song on main: real audio, 149.9s).
TI_BLAZE = Track(title="Lose My Mind", artist="TI Blaze",
                 duration_s=149.9, source="search")
TI_BLAZE_DOTTED = Track(title="Lose My Mind", artist="T.I. Blaze",
                        duration_s=149.9, source="search")

REPOST = {"title": "T.I. Blaze - Lose My Mind",
          "uploader": "randomuser123", "duration": 150,
          "video_id": "repost1",
          "url": "https://www.youtube.com/watch?v=repost1"}
OFFICIAL = {"title": "T.I. Blaze - Lose My Mind (Official Video)",
            "uploader": "TI Blaze Official", "duration": 150,
            "video_id": "official1",
            "url": "https://www.youtube.com/watch?v=official1"}
COVER = {"title": "T.I. Blaze - Lose My Mind (cover by Someone)",
         "uploader": "someguy", "duration": 152,
         "video_id": "cover1",
         "url": "https://www.youtube.com/watch?v=cover1"}
LIVE = {"title": "T.I. Blaze - Lose My Mind (Live)",
        "uploader": "concertclips", "duration": 180,
        "video_id": "live1",
        "url": "https://www.youtube.com/watch?v=live1"}
WRONG_ARTIST = {"title": "Lose My Mind",
                "uploader": "someoneelse", "duration": 150,
                "video_id": "wrong1",
                "url": "https://www.youtube.com/watch?v=wrong1"}


# ── the repost scores like the song it is ────────────────────────────

def test_repost_by_random_uploader_scores_high_enough_to_download():
    res = match_mod.score_candidate(TI_BLAZE, REPOST)
    assert res.accepted, res.describe()
    assert res.score >= 0.85
    assert "artist present" in res.reasons
    assert "duration exact" in res.reasons


def test_artist_punctuation_variants_are_the_same_artist():
    # Track says "TI Blaze", upload says "T.I. Blaze" — and the
    # other way round.  Both directions must match, not just the
    # exact-spelling one (this used to score 0.54: below threshold).
    dotted_title = {"title": "TI Blaze - Lose My Mind",
                    "uploader": "anotheruser", "duration": 150,
                    "video_id": "repost2",
                    "url": "https://www.youtube.com/watch?v=repost2"}
    assert match_mod.score_candidate(TI_BLAZE, REPOST).accepted
    assert match_mod.score_candidate(TI_BLAZE_DOTTED,
                                     dotted_title).accepted
    assert match_mod.score_candidate(TI_BLAZE, dotted_title).accepted


def test_official_channel_never_outranks_strong_repost_match():
    repost = match_mod.score_candidate(TI_BLAZE, REPOST)
    official = match_mod.score_candidate(TI_BLAZE, OFFICIAL)
    assert repost.score >= official.score
    assert repost.accepted and official.accepted
    ranked = match_mod.rank_candidates(TI_BLAZE, [REPOST, OFFICIAL])
    # Same score: the official upload wins the tie only — it never
    # scores above the repost.
    assert ranked[0].score == ranked[1].score


def test_artist_plus_title_together_ranks_first():
    # Same title, no artist anywhere, exact duration: still a
    # plausible bare-title repost, but it ranks BELOW the
    # artist + title match — the artist is what orders the list.
    ranked = match_mod.rank_candidates(TI_BLAZE,
                                       [WRONG_ARTIST, REPOST])
    assert ranked[0].candidate is REPOST
    assert ranked[1].candidate is WRONG_ARTIST
    assert ranked[0].score > ranked[1].score


def test_live_remix_cover_penalties_stay():
    repost = match_mod.score_candidate(TI_BLAZE, REPOST)
    cover = match_mod.score_candidate(TI_BLAZE, COVER)
    live = match_mod.score_candidate(TI_BLAZE, LIVE)
    assert "penalty: cover" in cover.reasons
    assert "penalty: live" in live.reasons
    assert not cover.accepted
    assert not live.accepted
    assert cover.score < repost.score
    assert live.score < repost.score


def test_uploader_name_never_earns_a_cover_penalty():
    # A channel literally called "covers" posting the plain studio
    # track is a repost, not a cover — only the title can say cover.
    repost = dict(REPOST, uploader="coverking99")
    res = match_mod.score_candidate(TI_BLAZE, repost)
    assert res.accepted, res.describe()
    assert not any(r.startswith("penalty:") for r in res.reasons)


def test_ranked_list_carries_visible_match_evidence():
    ranked = match_mod.rank_candidates(TI_BLAZE,
                                       [COVER, REPOST, LIVE, OFFICIAL])
    # The tied repost and official upload head the list together.
    assert {r.candidate["video_id"] for r in ranked[:2]} == \
        {"official1", "repost1"}
    assert ranked[0].score == ranked[1].score == 0.90
    repost_row = next(r for r in ranked
                      if r.candidate["video_id"] == "repost1")
    ev = repost_row.evidence()
    assert ev["title"] == REPOST["title"]
    assert ev["uploader"] == "randomuser123"
    assert ev["duration_s"] == 150
    assert ev["score"] >= 0.85 and ev["accepted"] is True
    assert ev["signals"]["artist_present"] is True
    assert ev["signals"]["title_similarity"] == 1.0
    assert "artist present" in ev["reasons"]


# ── download: threshold, list, pick ──────────────────────────────────

def _downloader(tmp_path, search_fn, extractor):
    settings = MusicSettings(download_dir=str(tmp_path / "dl"))
    return dl_mod.MusicDownloader(
        settings=settings, store=DownloadStore(tmp_path / "d.json"),
        extractor=extractor, search_fn=search_fn)


def test_downloader_downloads_confident_repost(tmp_path):
    calls: list[str] = []

    def fake_extract(url, out_path, *, audio_format="mp3",
                     audio_quality="0"):
        calls.append(url)
        _mp3(out_path)
        return {"ok": True, "path": out_path, "reason": ""}

    dl = _downloader(tmp_path,
                     lambda q, n: [COVER, REPOST, LIVE, OFFICIAL],
                     fake_extract)
    res = dl.download_track(TI_BLAZE)
    assert res.ok, res.reason
    assert res.match_score >= 0.85
    assert calls == ["https://www.youtube.com/watch?v=repost1"] \
        or calls == ["https://www.youtube.com/watch?v=official1"]
    assert os.path.isfile(res.path)


def test_low_confidence_returns_ranked_list_not_blind_download(tmp_path):
    extractor_calls: list[str] = []

    def forbidden_extract(url, out_path, **kw):
        extractor_calls.append(url)
        raise AssertionError("blind download attempted: " + url)

    weak = [
        {"title": "Lose My Mind (cover)", "uploader": "random1",
         "duration": 240, "video_id": "w1",
         "url": "https://www.youtube.com/watch?v=w1"},
        {"title": "Something Else Entirely", "uploader": "random2",
         "duration": 30, "video_id": "w2",
         "url": "https://www.youtube.com/watch?v=w2"},
    ]
    dl = _downloader(tmp_path, lambda q, n: weak, forbidden_extract)
    res = dl.download_track(TI_BLAZE)
    assert not res.ok
    assert extractor_calls == []  # nothing was fetched
    assert "pick from the ranked candidates" in res.reason
    assert len(res.candidates) == 2
    assert res.candidates[0]["score"] >= res.candidates[1]["score"]
    top = res.candidates[0]
    assert top["title"] and top["uploader"] and top["duration_s"]
    assert "score" in top and "reasons" in top and "signals" in top
    assert top["accepted"] is False
    assert "Candidates:" in res.describe()


def test_user_pick_from_list_downloads_that_candidate(tmp_path):
    picked: list[str] = []

    def fake_extract(url, out_path, *, audio_format="mp3",
                     audio_quality="0"):
        picked.append(url)
        _mp3(out_path)
        return {"ok": True, "path": out_path, "reason": ""}

    weak = [
        {"title": "Lose My Mind (cover)", "uploader": "random1",
         "duration": 240, "video_id": "w1",
         "url": "https://www.youtube.com/watch?v=w1"},
        {"title": "Something Else Entirely", "uploader": "random2",
         "duration": 30, "video_id": "w2",
         "url": "https://www.youtube.com/watch?v=w2"},
    ]
    dl = _downloader(tmp_path, lambda q, n: weak, fake_extract)
    refused = dl.download_track(TI_BLAZE)
    assert not refused.ok and picked == []
    # The user picks the top row of the list: the pick itself is
    # the decision, so the threshold does not gate it — but the
    # scored match is still recorded on the receipt.
    res = dl.download_candidate(TI_BLAZE, refused.candidates[0])
    assert res.ok, res.reason
    assert picked == ["https://www.youtube.com/watch?v=w1"]
    # The evidence row rounds the score to 2dp; the re-score on the
    # pick agrees with it.
    assert abs(res.match_score
               - refused.candidates[0]["score"]) < 0.01
    assert os.path.isfile(res.path)


def test_resolve_candidates_lists_without_downloading(tmp_path):
    dl = _downloader(tmp_path,
                     lambda q, n: [COVER, REPOST, LIVE],
                     lambda *a, **k: (_ for _ in ()).throw(
                         AssertionError("must not extract")))
    ranked = dl.resolve_candidates(TI_BLAZE)
    assert [r.candidate["video_id"] for r in ranked] == \
        ["repost1", "cover1", "live1"]
    assert ranked[0].accepted and not ranked[1].accepted


# ── title-only requests: blind fetch is welcome (discovery) ──────────

def test_title_only_request_fetches_best_candidate_blindly(tmp_path):
    """No artist named: the best title resemblance downloads, and
    the receipt marks it as a discovery pick."""
    calls: list[str] = []

    def fake_extract(url, out_path, *, audio_format="mp3",
                     audio_quality="0"):
        calls.append(url)
        _mp3(out_path)
        return {"ok": True, "path": out_path, "reason": ""}

    # "Lose My Mind" with no artist and no known duration: title
    # alone scores 0.55 — below the 0.62 bar, but this is a
    # discovery request, not a specific-song request.
    weak_title_only = [
        {"title": "Lose My Mind", "uploader": "somechannel",
         "duration": 0, "video_id": "d1",
         "url": "https://www.youtube.com/watch?v=d1"},
    ]
    dl = _downloader(tmp_path, lambda q, n: weak_title_only,
                     fake_extract)
    res = dl.download_track(Track(title="Lose My Mind", artist="",
                                  duration_s=0.0))
    assert res.ok, res.reason
    assert res.discovery_pick is True
    assert calls == ["https://www.youtube.com/watch?v=d1"]
    assert "discovery pick" in res.describe()
    # Default title-only mode still shows the other versions, so
    # the user can switch from the most popular pick.
    assert len(res.candidates) == 1
    assert res.candidates[0]["video_id"] == "d1"


def test_title_only_request_still_refuses_total_junk(tmp_path):
    """Even a discovery request does not fetch a candidate that
    does not resemble the title at all — it gets the list."""
    dl = _downloader(
        tmp_path,
        lambda q, n: [{"title": "Something Else Entirely",
                       "uploader": "random2", "duration": 30,
                       "video_id": "w2",
                       "url": "https://www.youtube.com/watch?v=w2"}],
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("must not extract")))
    res = dl.download_track(Track(title="Lose My Mind", artist="",
                                  duration_s=0.0))
    assert not res.ok
    assert len(res.candidates) == 1


def test_artist_and_title_request_never_downloads_blindly(tmp_path):
    """Same weak title-only candidate, but WITH the artist named:
    no blind fetch — the list comes back instead."""
    dl = _downloader(
        tmp_path,
        lambda q, n: [{"title": "Lose My Mind", "uploader": "x",
                       "duration": 0, "video_id": "d1",
                       "url": "https://www.youtube.com/watch?v=d1"}],
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("must not extract")))
    res = dl.download_track(TI_BLAZE)
    assert not res.ok
    assert res.discovery_pick is False
    assert len(res.candidates) == 1


# ── direct audio files (resolved by a source, no yt-dlp) ─────────────

def test_direct_audio_url_downloads_without_extractor(
        tmp_path, monkeypatch):
    """A track whose source resolved a real file (MP3.pm, Jamendo,
    Archive.org …) downloads by plain fetch — the extractor is
    never called."""
    fake_mp3 = b"ID3" + b"\x00" * 100
    monkeypatch.setattr(dl_mod, "_fetch_bytes",
                        lambda url, timeout=20.0: fake_mp3)
    dl = _downloader(
        tmp_path, lambda q, n: [],
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("extractor must not run")))
    track = Track(title="Weather Station", artist="Javolenus",
                  source="ccmixter",
                  url="https://ccmixter.org/files/Javolenus/71567",
                  extra={"asset_class": "full",
                         "direct_url": "https://ccmixter.org/content/"
                         "Javolenus/Javolenus_-_Weather_Station_1.mp3"})
    res = dl.download_track(track)
    assert res.ok, res.reason
    assert res.match_source == "ccmixter"
    assert os.path.isfile(res.path)
    assert open(res.path, "rb").read()[:3] == b"ID3"


def test_direct_audio_fetch_falls_back_to_extractor_on_junk(
        tmp_path, monkeypatch):
    """A direct URL that answers with an HTML error page is not
    saved as audio — yt-dlp gets the same URL instead."""
    monkeypatch.setattr(dl_mod, "_fetch_bytes",
                        lambda url, timeout=20.0:
                        b"<html>not found</html>")
    calls: list[str] = []

    def fake_extract(url, out_path, *, audio_format="mp3",
                     audio_quality="0"):
        calls.append(url)
        _mp3(out_path)
        return {"ok": True, "path": out_path, "reason": ""}

    dl = _downloader(tmp_path, lambda q, n: [], fake_extract)
    track = Track(title="Song", artist="Someone", source="mp3pm",
                  url="https://mp3.pm/song/1",
                  extra={"asset_class": "full",
                         "direct_url": "https://x.mp3.pm/song.mp3"})
    res = dl.download_track(track)
    assert res.ok, res.reason
    assert calls == ["https://x.mp3.pm/song.mp3"]
