"""Wave 202: video-brief parity composition."""
from __future__ import annotations

import json
import math
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.video_brief import (
    BriefSection,
    VideoBrief,
    VideoBriefStore,
    build_brief,
    format_brief_reply,
    format_ts,
    parse_video_ref,
    parse_vtt,
    section_words,
)
from nomorals.tools.video_brief import (
    VIDEO_BRIEF_QUERY_ACTIONS,
    format_video_brief_query,
    register,
    video_brief_is_write,
    video_brief_query,
)

REF = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def _words():
    sentences = [
        (2.0, "The fusion reactor reaches plasma temperatures "
              "hotter than the sun."),
        (80.0, "Magnetic confinement holds the fusion plasma "
               "steady inside the reactor."),
        (305.0, "The tidal lagoon generates electricity from "
                "the ocean tide."),
        (380.0, "Tidal turbines spin as the ocean tide flows "
                "through the lagoon."),
        (605.0, "The desert solar array feeds the national "
                "grid across the sand."),
        (680.0, "Solar panels in the desert track the sun "
                "from dawn until dusk."),
    ]
    words = []
    for start, text in sentences:
        t = start
        for token in text.split():
            words.append({"start": t, "end": t + 0.4,
                          "text": token})
            t += 0.45
    return words


def _captions(video_id):
    return {"words": _words(), "language": "en", "manual": True,
            "title": "A Talk in Three Parts"}


def _seeded(tmp_path):
    store = VideoBriefStore(
        str(tmp_path / "data" / "video_briefs.json"))
    out = video_brief_query("brief", store=store, ref=REF,
                            caption_fetcher=_captions)
    assert out["ok"] and out["brief"]["saved"]
    return store, out


class Exploding:
    path = "/nowhere/video_briefs.json"
    quarantined = ""

    def __getattr__(self, name):
        raise AssertionError(f"store touched: {name}")


def test_catalogue_home_sources_ref_kinds_paged_touch_nothing(
        tmp_path):
    store = Exploding()
    out = video_brief_query("actions", store=store, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(VIDEO_BRIEF_QUERY_ACTIONS) == 13
    assert out["has_more"]
    assert out["post_only"] == ["parse", "brief"]
    page2 = video_brief_query("actions", store=store, limit=5,
                              offset=5)
    names = [r["name"] for r in out["catalogue"]
             + page2["catalogue"]]
    assert len(names) == len(set(names)) == 10
    sources = video_brief_query("sources", store=store, limit=1,
                                offset=1)
    assert [r["name"] for r in sources["sources"]] == ["asr"]
    kinds = video_brief_query("ref_kinds", store=store,
                              query="youtube")
    assert kinds["total"] == 1
    home = video_brief_query("home", store=store,
                             home=str(tmp_path))
    assert home["ok"]
    assert home["store_path"].endswith("data/video_briefs.json")
    assert "captions first" in home["reply"]
    parsed = video_brief_query("parse", store=store, ref=REF)
    assert parsed["ok"] and parsed["kind"] == "youtube"
    assert parsed["video_id"] == "dQw4w9WgXcQ"
    assert list(tmp_path.iterdir()) == []


def test_validation_before_store_file_or_network(tmp_path):
    store = Exploding()
    bad = [
        dict(action=42), dict(action="frobnicate"),
        dict(action="list", limit=True),
        dict(action="list", limit=1.5),
        dict(action="list", limit=0),
        dict(action="list", offset=-1),
        dict(action="list", offset="1"),
        dict(action="brief"),
        dict(action="brief", ref=42),
        dict(action="brief", ref="not a video at all"),
        dict(action="brief", ref=REF, window_s=0),
        dict(action="brief", ref=REF, window_s=True),
        dict(action="brief", ref=REF, window_s=math.inf),
        dict(action="brief", ref=REF, abstractive="yes"),
        dict(action="show"),
        dict(action="sections", brief_id=42),
        dict(action="list", source="whisper"),
        dict(action="status", ref=REF),
        dict(action="list", brief_id="dQw4w9WgXcQ"),
        dict(action="show", brief_id="x", window_s=60),
        dict(action="list", home=42),
    ]
    for kwargs in bad:
        out = video_brief_query(store=store, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert REF not in out["error"], kwargs
    assert list(tmp_path.iterdir()) == []


def test_status_list_show_sections_paged_no_repeat_skip(tmp_path):
    store, seeded = _seeded(tmp_path)
    bid = seeded["brief_id"]
    status = video_brief_query("status", store=store)
    assert status["ok"] and status["briefs"] == 1
    assert status["latest_id"] == bid
    listed = video_brief_query("list", store=store, query="talk",
                               source="captions")
    assert listed["total"] == 1
    assert listed["briefs"][0]["sections"] == 3
    assert video_brief_query(
        "list", store=store, source="asr")["total"] == 0
    first = video_brief_query("sections", store=store,
                              brief_id=bid, limit=2)
    second = video_brief_query("sections", store=store,
                               brief_id=bid, limit=2, offset=2)
    assert (first["count"], first["total"],
            first["has_more"]) == (2, 3, True)
    stamps = [s["stamp"] for s in first["sections"]
              + second["sections"]]
    assert stamps == ["00:00–01:24", "05:00–06:24",
                      "10:00–11:25"]
    assert "fusion" in first["sections"][0]["summary"].lower()
    points = video_brief_query("key_points", store=store,
                               brief_id=bid, limit=2)
    assert points["count"] == 2 and points["total"] >= 2
    limits = video_brief_query("limits", store=store,
                               brief_id=bid)
    assert limits["total"] == 1
    assert "caption track" in limits["limits"][0]["limit"]
    shown = video_brief_query("show", store=store, brief_id=bid)
    assert shown["ok"] and "A Talk in Three Parts" in shown["reply"]
    assert "caption track" in shown["reply"]
    latest = video_brief_query("latest", store=store)
    assert latest["brief_id"] == bid


def test_brief_composes_organ_exactly(tmp_path):
    store = VideoBriefStore(
        str(tmp_path / "data" / "video_briefs.json"))
    out = video_brief_query("brief", store=store, ref=REF,
                            caption_fetcher=_captions, limit=2)
    assert out["ok"] and out["count"] == 2 and out["total"] == 3
    assert out["has_more"]
    assert out["brief"]["transcript_source"] == "captions"
    assert out["brief"]["saved"] is True
    assert store.get(out["brief_id"])["title"] == \
        "A Talk in Three Parts"
    # ASR fallback composes the same organ, named honestly.
    local = tmp_path / "talk.mp4"
    local.write_bytes(b"fake")
    asr = video_brief_query(
        "brief", store=store, ref=str(local),
        transcribe_fn=lambda path: _words())
    assert asr["ok"]
    assert asr["brief"]["transcript_source"] == "asr"
    assert "ASR" in asr["reply"]


def test_honest_not_found_refused_unavailable_upstream(tmp_path):
    store = VideoBriefStore(
        str(tmp_path / "data" / "video_briefs.json"))
    for kwargs in (dict(action="show", brief_id="nope"),
                   dict(action="latest"),
                   dict(action="brief",
                        ref=str(tmp_path / "missing.mp4"))):
        out = video_brief_query(store=store, **kwargs)
        assert out["ok"] is False
        assert out["error_kind"] == "not_found", kwargs
    refused = video_brief_query("brief", store=store,
                                ref=str(tmp_path) + "/x.mp4")
    assert refused["error_kind"] == "not_found"
    (tmp_path / "dir.mp4").mkdir()
    refused = video_brief_query(
        "brief", store=store, ref=str(tmp_path / "dir.mp4"))
    assert refused["error_kind"] == "refused"
    miss = video_brief_query(
        "brief", store=store, ref=REF,
        caption_fetcher=lambda vid: {"words": None,
                                     "reason": "no captions"},
        download_fn=lambda ref: (_ for _ in ()).throw(
            RuntimeError("download dead")))
    assert miss["ok"] is False
    assert miss["error_kind"] == "not_found"
    assert "no transcript" in miss["error"]
    # Stored non-brief row is refused, never shown as a brief.
    store._data["briefs"]["bad"] = {
        "ok": False, "brief_id": "bad",
        "reason": "no transcript words to brief"}
    out = video_brief_query("show", store=store, brief_id="bad")
    assert out["ok"] is False and out["error_kind"] == "refused"
    # Unwritable store is unavailable, brief named not swallowed.
    blocker = tmp_path / "blocker"
    blocker.write_text("file, not a dir")
    stuck = VideoBriefStore(str(blocker / "video_briefs.json"))
    out = video_brief_query("brief", store=stuck, ref=REF,
                            caption_fetcher=_captions)
    assert out["ok"] is False
    assert out["error_kind"] == "unavailable"
    assert out["brief"]["saved"] is False
    # A dead store shape is upstream, not a raw exception.
    out = video_brief_query("status", store=Exploding())
    assert out["ok"] is False and out["error_kind"] == "upstream"


def test_organ_garbage_and_corrupt_store_root_fixes(tmp_path):
    assert parse_video_ref(42)["kind"] == "unknown"
    assert parse_video_ref(None)["kind"] == "unknown"
    assert parse_vtt(42) == []
    assert format_ts(True) == "00:00"
    assert format_ts(math.nan) == "00:00"
    assert section_words("fusion plasma", window_s="junk") == []
    assert section_words(_words(), window_s=0)[0][0] == 0.0
    section = BriefSection.from_dict(
        {"start": True, "end": "junk", "heading": 42,
         "key_points": "one point", "deep_link": None})
    assert section.start == 0.0 and section.heading == ""
    assert section.key_points == ["one point"]  # never char-split
    brief = VideoBrief.from_dict(
        {"ok": "false", "brief_id": 42, "duration": math.inf,
         "sections": "abc", "limits": "one limit",
         "translated": "yes"})
    assert brief.ok is False and brief.brief_id == ""
    assert brief.duration == 0.0 and brief.sections == []
    assert brief.limits == ["one limit"]
    assert brief.translated is False
    assert VideoBrief.from_dict("junk").ok is False
    empty = build_brief(REF, "bare string words")
    assert not empty.ok and empty.error_kind == "not_found"
    assert "no brief" in format_brief_reply("junk")
    # Corrupt store: quarantined aside and named, never emptied.
    path = tmp_path / "data" / "video_briefs.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    out = video_brief_query("status", home=str(tmp_path))
    assert out["ok"] and out["briefs"] == 0
    assert out["store_quarantined"]
    assert "quarantined" in out["note"]
    assert list(path.parent.glob("video_briefs.json.corrupt-*"))
    # Garbage rows inside a valid shape: dropped/cleaned, no echo.
    path.write_text(json.dumps({"briefs": {
        "keep": {"ok": True, "brief_id": "keep",
                 "title": "Real", "created_at": "junk",
                 "sections": "abc", "duration": True,
                 "transcript_source": "captions",
                 "api_key": "sekret-value"},
        "junk": "not-a-brief", "": {"brief_id": ""}}}))
    store = VideoBriefStore(str(path))
    rows = store.list()
    assert [r["id"] for r in rows] == ["keep"]
    assert rows[0]["sections"] == 0 and rows[0]["duration"] == 0.0
    shown = video_brief_query("show", store=store, brief_id="keep")
    assert shown["ok"]
    assert "sekret-value" not in json.dumps(shown)
    assert store.get(42) is None
    with pytest.raises(ValueError):
        store.save(VideoBrief(ok=True))
    with pytest.raises(TypeError):
        VideoBriefStore(42)
    with pytest.raises(TypeError):
        VideoBriefStore(home=42)


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.setattr(
        "nomorals.media.video_brief._default_caption_fetcher",
        _captions)
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_video_brief(req(
        body={"action": "brief", "ref": REF}, command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["ok"]
    bid = payload["brief_id"]
    status, _ctype, raw = svc.h_devon_video_brief(req(
        {"action": "sections", "brief_id": bid, "limit": "2",
         "offset": "2"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 1
    assert payload["total"] == 3 and not payload["has_more"]
    for query, body, command, code in (
            ({"action": "brief", "ref": REF}, None, "GET", 400),
            ({"action": "parse", "ref": REF}, None, "GET", 400),
            ({"action": "list", "ref": REF}, None, "GET", 400),
            ({"action": "list", "window_s": "60"}, None,
             "GET", 400),
            (None, {"action": "show", "brief_id": "nope"},
             "POST", 404),
            (None, {"action": "list", "limit": True},
             "POST", 400),
            (None, {"action": "list", "limit": 1.5},
             "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1},
             "POST", 400),
            (None, {"action": "brief", "ref": REF,
                    "window_s": "60"}, "POST", 400),
            (None, {"action": "brief", "ref": REF,
                    "abstractive": "yes"}, "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_video_brief(req(query, body=body,
                                        command=command))
        assert exc.value.status == code, (query, body)

    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/video-brief",
            "devon_video_brief") in ROUTES
    assert ("POST", "/v1/devon/video-brief",
            "devon_video_brief") in ROUTES
    assert "GET /v1/devon/video-brief" in ROUTE_DOCS
    assert "POST /v1/devon/video-brief" in ROUTE_DOCS
    assert video_brief_is_write("brief")
    assert video_brief_is_write("parse")
    assert not video_brief_is_write("sections")

    tools = {}

    class _Registry:
        context = SimpleNamespace(
            settings=SimpleNamespace(home_path=str(tmp_path)))

        def register(self, name, **kwargs):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register(_Registry())
    tool = tools["video_brief"]
    listed = tool(action="list")
    assert listed["ok"] and len(listed["briefs"]) == 1
    shown = tool(action="show", brief_id=bid)
    assert shown["ok"] and shown["brief"]["brief_id"] == bid
    assert "caption track" in shown["reply"]
    briefed = tool(action="brief", ref=REF)
    assert briefed["ok"]
    assert briefed["brief"]["transcript_source"] == "captions"
    missing = tool(action="show", brief_id="nope")
    assert missing["ok"] is False
    with pytest.raises(ValueError):
        tool(action="frobnicate")
    with pytest.raises(ValueError):
        tool(action="brief", ref="")
    assert format_video_brief_query(
        {"ok": False, "error": "nope"}) == "Video brief: nope"
