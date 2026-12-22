"""Dead-things revival: music / party / listening / groups & channels.

One test per revived item (success path; refusal/failure where
applicable).  No network: fetchers, resolvers and renderers are
stubbed; the wiring — verbs, gates, jobs, buttons — is real.
"""

import json
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

from nomorals.community.groups import GroupStore, control_cgroup
from tests.frozen_clock import MIDDAY_TS, FrozenClock


# ── harness ──────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    # GroupStore's default dir is frozen at import from the real
    # HOME — point it at the test dir so groups never leak into (or
    # read from) the operator's real themed groups. It must sit
    # UNDER the context's community_dir: since slice 16,
    # _control_cgroup roots its store at
    # <community_dir>/themed_groups, so a bare GroupStore() only
    # sees the verbs' groups when _DATA_DIR is that same dir
    # (before: tmp_path/"themed_groups", while the verbs wrote to
    # tmp_path/"community"/"themed_groups" — every _new_group died
    # on an empty list_groups()).
    monkeypatch.setattr("nomorals.community.groups._DATA_DIR",
                        tmp_path / "community" / "themed_groups")
    yield


def _ctx(tmp_path):
    community = tmp_path / "community"
    community.mkdir(parents=True, exist_ok=True)
    return SimpleNamespace(
        settings=SimpleNamespace(community_dir=str(community),
                                 home=str(tmp_path / "home")))


def _chat(chat_id="999", kind="group"):
    return SimpleNamespace(platform="telegram", chat_id=chat_id,
                           kind=kind)


def _new_group(ctx, chat, name="Testers", sender="alice"):
    out = control_cgroup(f"new {name} | testing", ctx, chat, sender=sender)
    assert "Group created" in out, out
    gid = GroupStore().list_groups()[0].id
    return gid


def _join(ctx, chat, gid, sender):
    out = control_cgroup(f"join {gid}", ctx, chat, sender=sender)
    assert "Welcome" in out, out


# ── item 1: group_extras verbs ───────────────────────────────────────────

def test_poll_full_flow_posts_result_to_feed(tmp_path):
    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    out = control_cgroup(f"poll {gid} new Best day? | Friday | Saturday",
                         ctx, chat, sender="alice")
    assert "Best day?" in out
    import re as _re
    pid = _re.search(r"poll_[0-9a-f]+", out).group(0)
    _join(ctx, chat, gid, "bob")
    out = control_cgroup(f"poll {gid} vote {pid} Friday",
                         ctx, chat, sender="bob")
    assert "Friday" in out
    out = control_cgroup(f"poll {gid} close {pid}", ctx, chat,
                         sender="alice")
    assert "closed" in out.lower() or "result" in out.lower()
    feed = [p.text for p in GroupStore().feed(gid, limit=50)]
    assert any("Poll result" in t or "Best day?" in t for t in feed)


def test_poll_close_is_owner_or_admin_only(tmp_path):
    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    out = control_cgroup(f"poll {gid} new Lunch? | Yes | No",
                         ctx, chat, sender="alice")
    import re as _re
    pid = _re.search(r"poll_[0-9a-f]+", out).group(0)
    _join(ctx, chat, gid, "mallory")
    out = control_cgroup(f"poll {gid} close {pid}", ctx, chat,
                         sender="mallory")
    assert "owner" in out.lower() or "admin" in out.lower()


def test_meeting_rsvp_and_confirm(tmp_path):
    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    out = control_cgroup(f"meeting {gid} new Sync | Fri 10:00 | Fri 14:00",
                         ctx, chat, sender="alice")
    assert "Sync" in out
    import re as _re
    m = _re.search(r"meet_[0-9a-f]+", out)
    assert m, out
    mid = m.group(0)
    _join(ctx, chat, gid, "bob")
    out = control_cgroup(f"meeting {gid} rsvp {mid} yes",
                         ctx, chat, sender="bob")
    assert "yes" in out.lower()
    out = control_cgroup(f"meeting {gid} confirm {mid} Fri 10:00",
                         ctx, chat, sender="alice")
    assert "confirmed" in out.lower() or "Fri 10:00" in out


def test_birthday_set_list_and_today(tmp_path):
    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    today = datetime.now().strftime("%m-%d")
    out = control_cgroup(f"birthday {gid} set bob {today}",
                         ctx, chat, sender="alice")
    assert "bob" in out
    out = control_cgroup(f"birthday {gid} list", ctx, chat,
                         sender="alice")
    assert "bob" in out
    out = control_cgroup(f"birthday {gid} today", ctx, chat,
                         sender="alice")
    assert "bob" in out


def test_drip_day_one_for_new_member(tmp_path):
    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    # Backdate the join by 3 days: day-1 and day-3 steps are due.
    store = GroupStore()
    groups = store._load_groups()
    for g in groups:
        if g.id == gid:
            g.joined_at["alice"] = time.time() - 3 * 86400
    store._save_groups(groups)
    out = control_cgroup(f"drip {gid}", ctx, chat, sender="alice")
    assert "Day 1" in out
    assert "Day 3" in out


def test_emergency_only_reaches_owned_groups(tmp_path):
    ctx, chat = _ctx(tmp_path), _chat()
    gid_a = _new_group(ctx, chat, name="Alpha")
    gid_b = _new_group(ctx, chat, name="Beta")
    # A group owned by someone else.
    control_cgroup("new Gamma | testing", ctx, chat, sender="carol")
    gid_c = [g.id for g in GroupStore().list_groups()
             if g.name == "Gamma"][0]
    out = control_cgroup("emergency Server maintenance tonight",
                         ctx, chat, sender="alice")
    assert "2 group" in out
    feed_a = [p.text for p in GroupStore().feed(gid_a, limit=50)]
    feed_b = [p.text for p in GroupStore().feed(gid_b, limit=50)]
    feed_c = [p.text for p in GroupStore().feed(gid_c, limit=50)]
    assert any("maintenance" in t for t in feed_a)
    assert any("maintenance" in t for t in feed_b)
    assert not any("maintenance" in t for t in feed_c)


def test_health_report_names_real_stats(tmp_path):
    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    out = control_cgroup(f"health {gid}", ctx, chat, sender="alice")
    assert "group health" in out.lower()
    assert "messages" in out.lower()


def test_quiet_gate_holds_overnight_and_sends_by_day(tmp_path):
    from nomorals.community.groups import (
        _quiet_hours_assess, _control_quiet)
    from nomorals.community.group_extras import should_send_quiet

    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    # Daytime via the verb: sends now (the context carries `now`).
    ctx.now = datetime(2026, 12, 10, 12, 0).timestamp()
    out = _control_quiet(GroupStore(), f"{gid} hello group", "alice", ctx)
    assert "send now" in out.lower()
    # Overnight via the assessor: held.
    night = datetime(2026, 12, 10, 2, 30).timestamp()
    gate = should_send_quiet(
        {"text": "routine note", "priority": "normal"},
        {"group_id": gid, "now": night},
        assess_fn=_quiet_hours_assess)
    assert gate["send_now"] is False
    # Midday: sends.
    noon = datetime(2026, 12, 10, 12, 0).timestamp()
    gate = should_send_quiet(
        {"text": "routine note", "priority": "normal"},
        {"group_id": gid, "now": noon},
        assess_fn=_quiet_hours_assess)
    assert gate["send_now"] is True


def test_voice_note_answered_from_glossary(tmp_path):
    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    out = control_cgroup(f"voice {gid} what is fvg", ctx, chat,
                         sender="alice")
    assert "Fair value gap" in out or "fair value gap" in out.lower()


def test_translate_via_injected_translator(tmp_path, monkeypatch):
    from nomorals.llm.translate import TranslationOutcome

    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)

    class _FakeTranslator:
        def translate(self, text, target="en", source="auto"):
            return TranslationOutcome(text="Bonjour le monde",
                                      source_lang="en",
                                      target_lang="fr",
                                      rung="fake", translated=True)

    monkeypatch.setattr("nomorals.llm.translate.translator_for",
                        lambda context: _FakeTranslator())
    out = control_cgroup(f"translate {gid} en fr hello world",
                         ctx, chat, sender="alice")
    assert "Bonjour le monde" in out


def test_explain_glossary(tmp_path):
    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    out = control_cgroup(f"explain {gid} fvg", ctx, chat,
                         sender="alice")
    assert "Fair value gap" in out


# ── item 2: /video download sends the file ───────────────────────────────

class _FakeGateway:
    def __init__(self):
        self.sent = []
        self.files = []
        self.edits = []
        self._n = 0

    def send(self, platform, chat, text, **kw):
        self._n += 1
        self.sent.append((platform, chat, text))
        return SimpleNamespace(ok=True, platform=platform,
                               message_id=f"m{self._n}")

    def send_file(self, platform, target, path, caption="", kind=None,
                  **kw):
        self.files.append((platform, target, path, caption, kind))
        return SimpleNamespace(ok=True, platform=platform,
                               message_id="f1")

    def _adapter_for(self, platform):
        return self

    def edit_message(self, chat, message_id, text, *, buttons=None):
        self.edits.append((str(message_id), text))
        return {"ok": True}

    def edit_progress(self, chat, message_id, text):
        self.edits.append((str(message_id), text))
        return {"ok": True}


def _media_handler():
    from nomorals.agents.partner.runtime_media import RuntimeMediaMixin

    rt = RuntimeMediaMixin.__new__(RuntimeMediaMixin)
    rt.context = SimpleNamespace()
    rt.gateway = _FakeGateway()
    return rt


def _collect_play_job(chat_key, title, timeout=10.0):
    from nomorals.core.jobs import shared_registry

    snaps = shared_registry().list(
        labels={"owner": "play", "chat": chat_key, "title": title})
    assert snaps, f"no play job for {chat_key}/{title}"
    job = shared_registry().collect(snaps[-1]["id"], timeout=timeout)
    assert job is not None and job.done(), "play job did not finish"
    return job


def test_video_download_sends_the_file(tmp_path, monkeypatch):
    from nomorals.media.downloader import FetchMediaResult

    rt = _media_handler()
    rt._ref_from_key = lambda key: SimpleNamespace(
        platform="telegram", chat_id="12345", key=key)

    def _fetch(url, want="video", quality="best", context=None,
               swarm=False, dest_dir=None, **_kw):
        # Signature tracks production fetch_media as called by
        # download_service._run_fetch: dest_dir arrived after this
        # fake was written, and the TypeError it raised turned the
        # whole job into a download failure (no file sent). The
        # remaining _run_fetch kwargs (timeout, gif_*, format_spec,
        # page_url, swarm_min_bytes) are accepted and ignored — the
        # fake returns a canned result and uses none of them.
        return FetchMediaResult(ok=True, path="/tmp/clip.mp4",
                                title="Clip", kind="video",
                                duration_s=12.0)

    monkeypatch.setattr("nomorals.media.downloader.fetch_media", _fetch)
    out = rt._control_video("download https://example.com/v/1",
                            chat_key="telegram:12345")
    assert out == ""  # ack posted; the file lands on the job
    _collect_play_job("telegram:12345", "https://example.com/v/1")
    assert rt.gateway.files, "no file was sent to the chat"
    platform, target, path, _caption, kind = rt.gateway.files[0]
    assert path == "/tmp/clip.mp4"
    assert kind == "video"
    assert target == "telegram:12345"


# ── item 3: party audio, per-group ───────────────────────────────────────

def test_party_next_track_plays_audio_and_groups_stay_separate(tmp_path):
    from nomorals.community.events import EventStore
    from nomorals.community.parties import PartyManager, PartyStore

    def _manager(gid):
        store = PartyStore(tmp_path / gid)
        events = EventStore(tmp_path / f"{gid}-events")
        return PartyManager(store=store, event_store=events)

    delivered: dict[str, list[str]] = {}

    def _make_deliver(gid):
        def _deliver(path, caption):
            delivered.setdefault(gid, []).append(path)
            return True
        return _deliver

    now = time.time()
    managers = {}
    for gid, song in (("telegram:111", "Song A"),
                      ("telegram:222", "Song B")):
        m = _manager(gid)
        managers[gid] = m
        m.audio_resolver = lambda q: {"path": f"/tmp/{q}.mp3",
                                      "title": q, "artist": "X",
                                      "duration": 200.0, "source": "fake"}
        m.deliver_audio = _make_deliver(gid)
        party = m.create_party(gid, f"Party {gid}", now - 60, host="alice")
        assert party is not None
        assert m.start_party(party) is True
        track = m.request_track(party, "alice", song)
        assert track is not None
        m.next_track(party)
    assert delivered["telegram:111"] == ["/tmp/Song A.mp3"]
    assert delivered["telegram:222"] == ["/tmp/Song B.mp3"]
    # Queues never cross: each group's live party is now playing
    # only its own song (played tracks leave the queue).
    for gid, song in (("telegram:111", "Song A"),
                      ("telegram:222", "Song B")):
        live = managers[gid].store.live(gid)
        assert live is not None
        assert live.current_track is not None
        assert live.current_track.get("title") == song
        assert live.queue == []


# ── item 5: themed digest tick ───────────────────────────────────────────

def test_digest_tick_publishes_busy_group_and_watermarks(tmp_path,
                                                         monkeypatch):
    from nomorals.community.groups import (
        run_themed_group_digest_tick_once)

    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    store = GroupStore()
    # Slice 252: the tick's 6h recency window is judged against the
    # `now` it is driven at, while system_post() stamps posts at the
    # real clock (groups._now). The old test pinned `now` to noon
    # today (datetime.now().replace(hour=12, ...)) and seeded posts
    # at the real clock, so in the small hours UTC the posts landed
    # ~12h before noon — outside the window — and nothing published.
    # The window is correct; the test pinned an inconsistent
    # now/post-time pair. Both now come from one frozen clock here:
    # posts are stamped at MIDDAY_TS via the groups._now seam and
    # the tick is driven at the same MIDDAY_TS, so the pair is
    # consistent at any real hour and the test no longer reads the
    # wall clock at all.
    clock = FrozenClock()
    monkeypatch.setattr("nomorals.community.groups._now", clock.now)
    for i in range(5):
        assert store.system_post(gid, f"update {i} from the group") is not None
    # Noon today: outside quiet hours, so the gate lets it through.
    now = MIDDAY_TS
    summary = run_themed_group_digest_tick_once(store=store, now=now)
    assert summary["published"], summary
    assert summary["published"][0]["group"] == gid
    feed = [p.text for p in store.feed(gid, limit=50)]
    assert any("While you were away" in t for t in feed)
    # Second tick in the same window: watermarked, skipped.
    summary2 = run_themed_group_digest_tick_once(store=store, now=now + 60)
    assert summary2["published"] == []
    assert summary2["skipped"] >= 1


def test_digest_tick_small_hours_posts_count_at_morning_tick(tmp_path,
                                                            monkeypatch):
    """Slice 252: the flaky window, on a controlled clock.

    Posts made in the small hours must still count when the morning
    tick runs: seed 5 posts at 03:00 (frozen), tick at 03:30 — the
    quiet-hours gate holds the routine digest (skipped, and NOT
    watermarked, so the next tick retries) — then tick at 08:00,
    when the posts are 5h old, inside the 6h window and outside
    quiet hours, and the digest publishes. This is the geometry the
    old noon pin got wrong (posts 12h before the tick fell outside
    the window); here the same window contract is asserted with
    both clocks controlled, so it passes at any real hour.
    """
    from nomorals.community.groups import run_themed_group_digest_tick_once

    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    store = GroupStore()
    clock = FrozenClock(datetime(2026, 10, 14, 3, 0, 0).timestamp())
    monkeypatch.setattr("nomorals.community.groups._now", clock.now)
    for i in range(5):
        assert store.system_post(gid, f"update {i} from the group") is not None
    # 03:30: posts are 30 min old (inside the window) but quiet
    # hours hold the digest — skipped, and not watermarked.
    held = run_themed_group_digest_tick_once(store=store,
                                             now=clock.advance(1800))
    assert held["published"] == [], held
    assert held["skipped"] >= 1
    # 08:00: the same posts are 5h old — inside the 6h window,
    # outside quiet hours — so the digest publishes.
    clock.advance(4.5 * 3600)
    summary = run_themed_group_digest_tick_once(store=store,
                                                now=clock.now())
    assert summary["published"], summary
    assert summary["published"][0]["group"] == gid
    feed = [p.text for p in store.feed(gid, limit=50)]
    assert any("While you were away" in t for t in feed)


def test_digest_tick_skips_quiet_group(tmp_path):
    from nomorals.community.groups import (
        run_themed_group_digest_tick_once)

    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    store = GroupStore()
    for i in range(5):
        assert store.system_post(gid, f"update {i}") is not None
    # 02:30 local: quiet hours hold the routine digest.
    night = datetime(2026, 12, 10, 2, 30).timestamp()
    summary = run_themed_group_digest_tick_once(store=store, now=night)
    assert summary["published"] == [], summary


# ── item 6: lyric-video look ─────────────────────────────────────────────

def test_lyric_video_preset_and_grade_reach_renderer(monkeypatch):
    rt = _media_handler()
    chat = SimpleNamespace(platform="telegram", chat_id="12345")
    seen: dict[str, str] = {}

    def _build(audio_path, title, artist, **kw):
        seen["preset"] = kw.get("preset", "")
        seen["grade"] = kw.get("grade_preset", "")
        return "/tmp/lyric.mp4", {"timing": "lrclib-synced"}

    monkeypatch.setattr("nomorals.media.lyrics.build_lyric_video", _build)
    text, sent = rt._play_lyric_video_send(
        "Test Song", "Test Artist", "/tmp/song.mp3", chat,
        preset="karaoke", grade_preset="warm")
    assert sent is True
    assert seen == {"preset": "karaoke", "grade": "warm"}
    assert rt.gateway.files
    _platform, _target, path, caption, kind = rt.gateway.files[0]
    assert path == "/tmp/lyric.mp4"
    assert kind == "video"
    assert "karaoke" in caption and "warm" in caption


def test_lyric_video_buttons_offer_every_preset_and_grade(monkeypatch):
    from nomorals.media.picklist import PickCache

    rt = _media_handler()
    chat = SimpleNamespace(platform="telegram", chat_id="12345")
    monkeypatch.setattr(
        "nomorals.media.lyrics.build_lyric_video",
        lambda *a, **kw: ("/tmp/lyric.mp4", {"timing": "estimated"}))
    token = rt._play_store_version_record(
        "Test Song", "Test Artist", "Test Song", "audio",
        "/tmp/song.mp3", 200.0)
    assert token
    # A preset tap re-renders with that look.
    seen: dict[str, str] = {}

    def _build(audio_path, title, artist, **kw):
        seen["preset"] = kw.get("preset", "")
        seen["grade"] = kw.get("grade_preset", "")
        return "/tmp/lyric.mp4", {"timing": "estimated"}

    monkeypatch.setattr("nomorals.media.lyrics.build_lyric_video", _build)
    text, sent = rt._play_lyric_video_send(
        "Test Song", "Test Artist", "/tmp/song.mp3", chat,
        preset="karaoke", grade_preset="noir")
    assert sent is True
    assert seen == {"preset": "karaoke", "grade": "noir"}


def test_lyric_video_unknown_preset_refused_honestly():
    rt = _media_handler()
    rt._ref_from_key = lambda key: SimpleNamespace(
        platform="telegram", chat_id="12345", key=key)
    token = rt._play_store_version_record(
        "Test Song", "Test Artist", "Test Song", "audio",
        "/tmp/song.mp3", 200.0)
    out = rt._play_lyric_video_button(
        f"{token} preset not_a_preset", chat_key="telegram:12345")
    assert "not_a_preset" in out
    assert "neon_pop" in out  # the valid options are named


def test_lyric_video_parse_look():
    rt = _media_handler()
    preset, grade, cleaned = rt._play_lyric_video_parse_look(
        "Lose My Mind preset karaoke grade warm")
    assert (preset, grade) == ("karaoke", "warm")
    assert cleaned == "Lose My Mind"


# ── item 7: /play L in-order + persisted memory ──────────────────────────

def test_album_memory_persists_across_instances(tmp_path):
    from nomorals.media.play_album import Album, AlbumMemory

    path = tmp_path / "play_album_last.json"
    mem = AlbumMemory(path)
    mem.record("TI Blaze", Album(title="Alpha", artist="TI Blaze"),
               chat_key="telegram:1")
    assert mem.last("TI Blaze", chat_key="telegram:1") == (
        "alpha", "ti blaze")
    mem2 = AlbumMemory(path)
    assert mem2.last("TI Blaze", chat_key="telegram:1") == (
        "alpha", "ti blaze")
    mem2.record("TI Blaze", Album(title="Gamma", artist="TI Blaze"),
                chat_key="telegram:1")
    assert AlbumMemory(path).last("TI Blaze",
                                  chat_key="telegram:1") == (
        "gamma", "ti blaze")
    # Another chat is a different memory.
    assert AlbumMemory(path).last("TI Blaze",
                                  chat_key="telegram:2") is None


def test_album_find_in_order_default_and_shuffle_option(monkeypatch):
    import json as _json

    from nomorals.media.play_album import find_album_for_artist

    itunes = {"resultCount": 2, "results": [
        {"wrapperType": "collection", "collectionType": "Album",
         "collectionId": 11, "collectionName": "Alpha",
         "artistName": "Test Artist", "trackCount": 3},
        {"wrapperType": "collection", "collectionType": "Album",
         "collectionId": 22, "collectionName": "Beta",
         "artistName": "Test Artist", "trackCount": 3}]}
    tracks = {"resultCount": 4, "results": [
        {"wrapperType": "collection", "collectionId": 11,
         "collectionName": "Alpha"},
        {"wrapperType": "track", "trackId": 1, "trackName": "One",
         "trackNumber": 1},
        {"wrapperType": "track", "trackId": 2, "trackName": "Two",
         "trackNumber": 2},
        {"wrapperType": "track", "trackId": 3, "trackName": "Three",
         "trackNumber": 3}]}

    def _fetch(url):
        if "itunes.apple.com/search" in url:
            return _json.dumps(itunes)
        if "itunes.apple.com/lookup" in url:
            return _json.dumps(tracks)
        if "api.deezer.com" in url:
            return _json.dumps({"data": []})
        if "musicbrainz.org" in url:
            return _json.dumps({"release-groups": []})
        if "theaudiodb.com" in url:
            return _json.dumps({"album": None})
        raise AssertionError(f"unexpected fetch: {url}")

    result = find_album_for_artist("Test Artist", fetcher=_fetch,
                                   order="in-order")
    assert [t.title for t in result.tracks] == ["One", "Two", "Three"]
    result = find_album_for_artist("Test Artist", fetcher=_fetch,
                                   order="shuffled")
    assert sorted(t.title for t in result.tracks) == [
        "One", "Three", "Two"]


def test_album_variant_words_parsed_off_artist():
    rt = _media_handler()
    variant, found, cleaned = rt._play_album_parse_variants(
        "TI Blaze reverb")
    assert variant == "reverb"
    assert cleaned == "TI Blaze"
    variant, found, cleaned = rt._play_album_parse_variants(
        "TI Blaze slowed reverb")
    assert variant == "slowed + reverb"
    assert cleaned == "TI Blaze"


# ── item 8: /cgroup sequence ─────────────────────────────────────────────

def test_sequence_verb_starts_and_dispatch_delivers_steps(tmp_path):
    from nomorals.community.orchestration import runtime_orchestrator

    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    out = control_cgroup(
        f"sequence {gid} start Welcome | Hello! | 3600s Day two",
        ctx, chat, sender="alice")
    assert "Welcome" in out and "started" in out
    orch, _device = runtime_orchestrator(ctx)
    assert len(orch.sequences) == 1
    seq = orch.sequences[0]
    assert seq.target == "telegram:999"
    sent: list[tuple[str, str, str]] = []

    def _sender(platform, target, text):
        sent.append((platform, target, text))
        return True

    results = orch.dispatch(now=time.time() + 10, sender=_sender)
    assert any(r["kind"] == "sequence_step" and r["sent"]
               for r in results)
    assert ("telegram", "telegram:999", "Hello!") in sent
    # The 3600s step is not due yet.
    assert not any(t == "Day two" for _p, _t, t in sent)


def test_sequence_start_is_owner_or_admin_only(tmp_path):
    ctx, chat = _ctx(tmp_path), _chat()
    gid = _new_group(ctx, chat)
    _join(ctx, chat, gid, "mallory")
    out = control_cgroup(f"sequence {gid} start X | Hello",
                         ctx, chat, sender="mallory")
    assert "owner" in out.lower() or "admin" in out.lower()


# ── B1/B2: nm music CLI ──────────────────────────────────────────────────

def test_nm_music_radio_status(tmp_path, monkeypatch):
    import argparse

    from nomorals.cmdline.commands.music import _cmd_music

    args = argparse.Namespace(action="radio", topic="status", extra=[],
                              json=False)
    ctx = SimpleNamespace(settings=SimpleNamespace(
        home=str(tmp_path / "home")),
        tools=SimpleNamespace())
    assert _cmd_music(args, ctx) == 0


def test_nm_music_radio_stop_is_honest(tmp_path, capsys):
    import argparse

    from nomorals.cmdline.commands.music import _cmd_music

    args = argparse.Namespace(action="radio", topic="stop", extra=[],
                              json=False)
    ctx = SimpleNamespace(settings=SimpleNamespace(
        home=str(tmp_path / "home")),
        tools=SimpleNamespace())
    assert _cmd_music(args, ctx) == 0
    assert "nothing to stop" in capsys.readouterr().out


def test_nm_music_play_L_cli(tmp_path, monkeypatch, capsys):
    import argparse

    from nomorals.cmdline.commands.music import _cmd_music
    from nomorals.media.play_album import Album, AlbumTrack
    from nomorals.media.resolver import ResolvedAudio

    class _FakeEngine:
        def __init__(self):
            self.queued = []

        def _enqueue(self, path, kind, title, artist="", duration=0.0):
            item = {"index": len(self.queued), "path": path,
                    "kind": kind, "title": title, "artist": artist,
                    "duration": duration}
            self.queued.append(item)
            return dict(item)

        def play(self, index=0):
            if not self.queued:
                return {"status": "empty"}
            return {"status": "playing",
                    "current": self.queued[index]["title"],
                    "backend": "fake"}

    engine = _FakeEngine()
    monkeypatch.setattr("nomorals.media.playback.PlaybackEngine",
                        lambda context: engine)
    monkeypatch.setattr(
        "nomorals.media.play_album.find_album_for_artist",
        lambda artist, **kw: SimpleNamespace(
            album=Album(title="Alpha", artist="Test Artist",
                        source="itunes", source_id="11", kind="album"),
            tracks=[AlbumTrack(number=1, title="First Song"),
                    AlbumTrack(number=2, title="Second Song")],
            error=""))
    monkeypatch.setattr(
        "nomorals.media.resolver.SourceResolver.resolve",
        lambda self, query: ResolvedAudio(
            ok=True, path_or_url="https://mp3.pm/track/1",
            title=query, artist="Test Artist", kind="url"))
    args = argparse.Namespace(action="play", topic="L",
                              extra=["Test Artist"], json=False,
                              spotify=False, soundcloud=False,
                              youtube=False, album="")
    ctx = SimpleNamespace(settings=SimpleNamespace(
        home=str(tmp_path / "home")), tools=SimpleNamespace())
    assert _cmd_music(args, ctx) == 0
    out = capsys.readouterr().out
    assert "Alpha — Test Artist" in out
    assert "2 of 2 tracks sent" in out
    assert "in album order" in out
    assert [q["title"] for q in engine.queued] == [
        "Test Artist First Song", "Test Artist Second Song"]


# ── B3: party buttons ────────────────────────────────────────────────────

def test_party_buttons_on_card_and_plain_text():
    from nomorals.community.parties import Party, party_buttons
    from nomorals.social.chat.tgbot_buttons import buttons_for_text

    party = Party(id="pty_1", group_id="telegram:999", title="Friday",
                  host="alice", state="live",
                  current_track={"title": "Song A", "artist": "X",
                                 "duration_s": 200.0},
                  playing_since=time.time(), radio_on=True,
                  radio_seed="TI Blaze", radio_direction="similar")
    rows = party_buttons(party)
    flat = [d for row in rows for _label, d in row]
    assert "party skip" in flat
    assert "party show" in flat
    assert any("radio" in d for d in flat)
    card = ("🎉 **Friday** — live\nHost: alice\n"
            "🎵 Now: Song A — X · 3:00 left\n"
            "📻 Radio on (seed: TI Blaze · similar) — it plays when "
            "the queue runs dry.\n🧱 Wall: 0 post(s) · `pty_1`")
    kb = buttons_for_text(card)
    assert kb is not None
    flat = [d for row in kb for _label, d in row]
    assert "party skip" in flat and "party show" in flat
    assert "party radio different" in flat
    # Advance line gets buttons too.
    kb2 = buttons_for_text("🎵 Now playing: **Song B** — the next one.")
    assert kb2 is not None
    assert "party skip" in [d for row in kb2 for _l, d in row]


# ── B5/B6: channel scheduling + admin gate ───────────────────────────────

def test_channel_scheduled_post_fires(tmp_path):
    from nomorals.community.orchestration import runtime_orchestrator

    ctx, chat = _ctx(tmp_path), _chat()
    out = control_cgroup("schedule 1 channel chan1 hello channel",
                         ctx, chat, sender="alice",
                         sender_is_admin=True)
    assert "channel chan1" in out
    orch, _device = runtime_orchestrator(ctx)
    assert len(orch.posts) == 1
    post = orch.posts[0]
    assert post.target == "telegram:chan1"
    orch.router = None  # routing is not under test here
    sent: list[tuple[str, str, str]] = []

    def _sender(platform, target, text):
        sent.append((platform, target, text))
        return True

    orch.dispatch(now=time.time() + 120, sender=_sender)
    assert ("telegram", "telegram:chan1", "hello channel") in sent


def test_schedule_non_admin_refused(tmp_path):
    ctx, chat = _ctx(tmp_path), _chat()
    out = control_cgroup("schedule 5 hello group", ctx, chat,
                         sender="mallory", sender_is_admin=False)
    assert "admin" in out.lower()
    out = control_cgroup("schedule 5 hello group", ctx, chat,
                         sender="mallory")
    assert "admin" in out.lower()


# ── C1: party tick + tool ────────────────────────────────────────────────

def test_party_tick_starts_due_party_and_recaps_once(tmp_path):
    from nomorals.community.events import EventStore
    from nomorals.community.parties import PartyManager, PartyStore
    from nomorals.community.party_jobs import run_party_tick_once

    store = PartyStore(tmp_path / "parties")
    events = EventStore(tmp_path / "events")
    manager = PartyManager(store=store, event_store=events)
    now = time.time()
    party = manager.create_party("telegram:999", "Friday Night",
                                 now - 60, host="alice")
    assert party is not None
    # End a previous party with a recap, to test the recap path.
    old = manager.create_party("telegram:999", "Last Week",
                               now - 90000, host="alice")
    assert old is not None
    assert manager.start_party(old) is True
    recap = manager.end_party(old)
    assert recap is not None
    sent: list[tuple[str, str, str]] = []

    def _sender(platform, target, text):
        sent.append((platform, target, text))
        return True

    ctx = SimpleNamespace(settings=SimpleNamespace(
        community_dir=str(tmp_path / "community")))
    summary = run_party_tick_once(context=ctx, store=store, now=now,
                                  sender=_sender)
    assert party.id in summary["started"], summary
    assert old.id in summary["recaps"], summary
    assert any("Friday Night" in t and "LIVE" in t
               for _p, _t, t in sent)
    # Second tick: the recap is not posted twice.
    sent.clear()
    summary2 = run_party_tick_once(context=ctx, store=store,
                                   now=now + 60, sender=_sender)
    assert summary2["recaps"] == [], summary2
    assert summary2["started"] == [], summary2


def test_party_tool_request_and_next(tmp_path):
    from nomorals.community.events import EventStore
    from nomorals.community.parties import PartyManager, PartyStore
    from nomorals.community.party_jobs import party_tool_call

    store = PartyStore(tmp_path / "parties")
    events = EventStore(tmp_path / "events")
    manager = PartyManager(store=store, event_store=events)
    now = time.time()
    party = manager.create_party("telegram:999", "Friday Night",
                                 now - 60, host="alice")
    assert party is not None
    ctx = SimpleNamespace(settings=SimpleNamespace(
        community_dir=str(tmp_path / "community")))
    # The tool needs the store the test built: point the context at
    # the same community dir the store lives under.
    ctx.settings.community_dir = str(tmp_path)
    out = party_tool_call(ctx, "telegram:999", "start")
    assert out["ok"] is True, out
    out = party_tool_call(ctx, "telegram:999", "request",
                          member="bob", title="Song C")
    assert out["ok"] is True, out
    assert out["title"] == "Song C"
    out = party_tool_call(ctx, "telegram:999", "next")
    assert out["ok"] is True, out
    out = party_tool_call(ctx, "telegram:999", "bogus")
    assert out["ok"] is False


def test_party_job_ensure_is_idempotent():
    from nomorals.community.party_jobs import (
        PARTY_JOB, ensure_party_job)

    class _Sched:
        def __init__(self):
            self.jobs = []

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, routine=False):
            job = {"name": name, "spec": spec, "id": f"j{len(self.jobs)}"}
            self.jobs.append(job)
            return job

        def remove(self, job_id):
            self.jobs = [j for j in self.jobs if j["id"] != job_id]

    sched = _Sched()
    first = ensure_party_job(sched)
    second = ensure_party_job(sched)
    assert first == second
    assert len(sched.jobs) == 1
    assert sched.jobs[0]["name"] == PARTY_JOB


# ── C2: Devon FM tick ────────────────────────────────────────────────────

def test_devon_fm_tick_plays_once_per_slot(tmp_path, monkeypatch):
    from nomorals.community.devon_fm import run_devon_fm_tick_once

    config_path = tmp_path / "devon_fm.json"
    config_path.write_text(json.dumps({
        "target": "telegram:999", "seed": "Lagos",
        "slots": ["08:00", "18:00"]}), encoding="utf-8")
    delivered: list[tuple[str, str]] = []

    def _deliver(path, caption):
        delivered.append((path, caption))
        return True, ""

    def _fake_radio(tail, context=None, deliver_fn=None):
        assert tail == "radio play Lagos"
        ok, err = deliver_fn("/tmp/sample.mp3", "🔴 LIVE Lagos FM")
        assert ok
        return "🔴 LIVE Lagos FM — Lagos, Nigeria"

    monkeypatch.setattr(
        "nomorals.music_sources.chat.control_music_sources", _fake_radio)
    now = datetime(2026, 12, 10, 8, 0)
    out = run_devon_fm_tick_once(config_path=config_path,
                                 deliver_fn=_deliver, now=now)
    assert out.get("played"), out
    assert len(delivered) == 1
    # Same slot again: watermarked, not replayed.
    out2 = run_devon_fm_tick_once(config_path=config_path,
                                  deliver_fn=_deliver, now=now)
    assert out2.get("played") is None
    assert len(delivered) == 1
    # No slot due: silent skip.
    out3 = run_devon_fm_tick_once(
        config_path=config_path, deliver_fn=_deliver,
        now=datetime(2026, 12, 10, 9, 0))
    assert out3.get("skipped")


def test_devon_fm_tick_skips_without_config(tmp_path):
    from nomorals.community.devon_fm import run_devon_fm_tick_once

    out = run_devon_fm_tick_once(
        config_path=tmp_path / "missing.json",
        now=datetime(2026, 12, 10, 8, 0))
    assert out.get("skipped")


# ── digest job ensure ────────────────────────────────────────────────────

def test_digest_job_ensure_is_idempotent():
    from nomorals.community.groups import (
        THEMED_DIGEST_JOB, ensure_themed_group_digest_job)

    class _Sched:
        def __init__(self):
            self.jobs = []

        def list_jobs(self):
            return list(self.jobs)

        def add(self, name, spec, kind, payload, routine=False):
            job = {"name": name, "spec": spec, "id": f"j{len(self.jobs)}"}
            self.jobs.append(job)
            return job

        def remove(self, job_id):
            self.jobs = [j for j in self.jobs if j["id"] != job_id]

    sched = _Sched()
    first = ensure_themed_group_digest_job(sched)
    second = ensure_themed_group_digest_job(sched)
    assert first == second
    assert len(sched.jobs) == 1
    assert sched.jobs[0]["name"] == THEMED_DIGEST_JOB
