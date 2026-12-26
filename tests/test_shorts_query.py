"""Wave 203: shorts parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.contentops.factory import (
    _rungs_from_run,
    retime_captions_with_whisper,
)
from nomorals.media.contentops.factory import (
    make_short as factory_make_short,
)
from nomorals.media.contentops.pipeline import (
    ContentCalendar,
    Job,
    JobStore,
    PlannedPost,
    ShortPipeline,
    default_runs_root,
    parse_script,
)
from nomorals.tools.shorts import (
    SHORTS_QUERY_ACTIONS,
    format_shorts_query,
    make_short,
    register,
    shorts_is_write,
    shorts_query,
)


class Exploding:
    def __getattr__(self, name):
        raise AssertionError(f"touched: {name}")


def test_catalogue_home_niches_styles_paged_touch_nothing(tmp_path):
    root = tmp_path / "runs"
    out = shorts_query("actions", runs_root=root, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(SHORTS_QUERY_ACTIONS) == 15
    assert out["has_more"]
    assert out["post_only"] == ["plan", "make", "publish"]
    page2 = shorts_query("actions", runs_root=root, limit=5,
                         offset=5)
    names = [r["name"] for r in out["catalogue"]
             + page2["catalogue"]]
    assert len(names) == len(set(names)) == 10
    niches = shorts_query("niches", runs_root=root,
                          query="finance")
    assert niches["total"] == 1
    assert niches["niches"][0]["name"] == "finance_facts"
    styles = shorts_query("styles", runs_root=root, limit=2,
                          offset=2)
    assert styles["count"] == 2 and styles["total"] == 4
    footage = shorts_query("footage", runs_root=root, query="stock")
    assert {r["name"] for r in footage["footage"]} == {
        "auto", "stock"}
    voices = shorts_query("voices", runs_root=root)
    assert [r["name"] for r in voices["voices"]] == [
        "edge", "catalogue"]
    platforms = shorts_query("platforms", runs_root=root,
                             limit=2, offset=4)
    assert [r["name"] for r in platforms["platforms"]] == [
        "facebook"]
    home = shorts_query("home", runs_root=root)
    assert home["ok"] and home["runs_root"] == str(root)
    assert "topic" in home["reply"]
    status = shorts_query("status", runs_root=root)
    assert status["ok"] and status["jobs"] == 0
    assert "factory" in status
    assert not root.exists()  # reads create nothing


def test_validation_before_store_file_or_rung(tmp_path):
    root = tmp_path / "runs"
    bad = [
        dict(action=42), dict(action="frobnicate"),
        dict(action="jobs", limit=True),
        dict(action="jobs", limit=1.5),
        dict(action="jobs", limit=0),
        dict(action="jobs", offset=-1),
        dict(action="jobs", offset="1"),
        dict(action="make"),
        dict(action="make", topic=42),
        dict(action="make", topic="cats", style="neon"),
        dict(action="make", topic="cats", footage="drone"),
        dict(action="make", topic="cats", voice="robot"),
        dict(action="make", topic="cats", platform="tiktok"),
        dict(action="jobs", topic="cats"),
        dict(action="jobs", job_status="done"),
        dict(action="show"),
        dict(action="publish", path=str(tmp_path / "x.mp4")),
        dict(action="publish", platform="myspace",
             path=str(tmp_path / "x.mp4")),
        dict(action="status", runs_root=42),
    ]
    for kwargs in bad:
        out = shorts_query(pipeline=Exploding(),
                           make_fn=Exploding(),
                           publish_fn=Exploding(),
                           runs_root=kwargs.pop("runs_root", root),
                           **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
    missing = shorts_query("publish", runs_root=root,
                           path=str(tmp_path / "nope.mp4"),
                           platform="tiktok")
    assert missing["error_kind"] == "not_found"
    not_file = shorts_query("publish", runs_root=root,
                            path=str(tmp_path), platform="tiktok")
    assert not_file["error_kind"] == "refused"
    assert not root.exists()


def test_plan_jobs_latest_show_rungs_paged(tmp_path):
    root = tmp_path / "runs"
    planned = []
    for topic in ("why cats sleep", "compound interest",
                  "ocean tides"):
        out = shorts_query("plan", runs_root=root, topic=topic,
                           niche="did_you_know")
        assert out["ok"] and out["job"]["status"] == "queued"
        planned.append(out["job_id"])
    jobs = shorts_query("jobs", runs_root=root, limit=2)
    assert jobs["count"] == 2 and jobs["total"] == 3
    assert jobs["has_more"]
    page2 = shorts_query("jobs", runs_root=root, limit=2, offset=2)
    ids = [r["id"] for r in jobs["jobs"] + page2["jobs"]]
    assert set(ids) == set(planned) and len(ids) == 3
    filtered = shorts_query("jobs", runs_root=root,
                            job_status="queued", query="cats")
    assert filtered["total"] == 1
    latest = shorts_query("latest", runs_root=root)
    assert latest["ok"] and latest["job_id"] in planned
    shown = shorts_query("show", runs_root=root,
                         job_id=planned[0])
    assert shown["ok"] and shown["job"]["topic"] == "why cats sleep"
    assert "why cats sleep" in shown["reply"]
    rungs = shorts_query("rungs", runs_root=root,
                         job_id=planned[0])
    assert rungs["ok"] is False
    assert rungs["error_kind"] == "refused"  # no run yet
    unknown = shorts_query("show", runs_root=root, job_id="job_nope")
    assert unknown["error_kind"] == "not_found"
    empty = shorts_query("latest", runs_root=tmp_path / "empty")
    assert empty["error_kind"] == "not_found"


def test_make_publish_composed_and_honest_failures(tmp_path):
    root = tmp_path / "runs"
    final = tmp_path / "final.mp4"
    final.write_bytes(b"fake")
    seen = {}

    def fake_make(topic, **kw):
        seen.update(topic=topic, **kw)
        return {"ok": True, "path": str(final), "run_id": "run_x",
                "job_id": "job_x",
                "rungs": {"script": "brain",
                          "voiceover": "edge-tts",
                          "visuals": "stills",
                          "captions": "estimated",
                          "music": "composed"},
                "notes": []}

    out = shorts_query("make", runs_root=root, topic="cats",
                       niche="ad_hoc_niche", footage="stills",
                       make_fn=fake_make)
    assert out["ok"] and out["path"] == str(final)
    assert seen["niche"] == "ad_hoc_niche"  # ad-hoc niche kept
    assert "your short is ready" in out["reply"]
    failed = shorts_query(
        "make", runs_root=root, topic="cats",
        make_fn=lambda topic, **kw: {
            "ok": False, "error": "render died", "rungs": {},
            "notes": []})
    assert failed["error_kind"] == "upstream"
    posted = shorts_query(
        "publish", runs_root=root, path=str(final),
        platform="tiktok",
        publish_fn=lambda p, platform: {"ok": True,
                                        "platform": platform})
    assert posted["ok"] and "posted to tiktok" in posted["reply"]
    no_wire = shorts_query(
        "publish", runs_root=root, path=str(final),
        platform="tiktok",
        publish_fn=lambda p, platform: {
            "ok": False, "reason": "no publisher for platform"})
    assert no_wire["error_kind"] == "unavailable"
    boom = shorts_query(
        "publish", runs_root=root, path=str(final),
        platform="tiktok",
        publish_fn=lambda p, platform: {
            "ok": False, "reason": "upload exploded"})
    assert boom["error_kind"] == "upstream"


def test_corrupt_store_quarantined_and_garbage_records(tmp_path):
    root = tmp_path / "runs"
    store = JobStore(root)
    good = Job(id="job_good", niche="did_you_know", topic="cats",
               created_at="2026-12-25T00:00:00+00:00")
    store.save(good)
    (store.dir / "job_bad.json").write_text("{not json",
                                            encoding="utf-8")
    (store.dir / "job_garbage.json").write_text(
        json.dumps({"id": "job_garbage", "niche": "x",
                    "topic": 42, "platforms": "tiktok"}),
        encoding="utf-8")
    out = shorts_query("jobs", runs_root=root)
    assert out["ok"] and out["total"] == 1
    assert out["store_quarantined"] is True
    assert "quarantined" in out["note"]
    assert list(store.dir.glob("*.corrupt*"))
    # A bare-string platforms value is ONE platform, never
    # char-split; garbage types refuse by name.
    job = Job.from_dict({"id": "j", "niche": "n", "topic": "t",
                         "platforms": "tiktok", "attempts": 0})
    assert job.platforms == ["tiktok"]
    with pytest.raises(ValueError):
        Job.from_dict({"id": "j", "niche": "n", "topic": "t",
                       "attempts": "2"})
    with pytest.raises(ValueError):
        Job.from_dict({"id": "j", "niche": "n", "topic": "t",
                       "attempts": True})
    with pytest.raises(ValueError):
        PlannedPost.from_dict(["not", "a", "dict"])
    # Distinct ids never collapse onto one file / escape the dir.
    assert store._path("a/b") != store._path("a_b")
    assert store._path("../escape").parent == store.dir
    # Corrupt calendar quarantined aside, never overwritten.
    cal_root = tmp_path / "cal"
    cal_root.mkdir()
    (cal_root / "calendar.json").write_text("{broken",
                                            encoding="utf-8")
    calendar = ContentCalendar(cal_root, get_niche=lambda n: None)
    assert calendar.quarantined
    assert (cal_root / "calendar.json.corrupt").exists()
    post = calendar.add("did_you_know", "cats",
                        platforms="tiktok")
    assert post.platforms == ["tiktok"]
    assert (cal_root / "calendar.json.corrupt").exists()


def test_factory_pipeline_sibling_root_fixes(tmp_path, monkeypatch):
    for kwargs in (dict(topic=42), dict(topic="cats", footage="x"),
                   dict(topic="cats", voice="x"),
                   dict(topic="cats", style="neon"),
                   dict(topic="cats", runs_root=42)):
        out = factory_make_short(**kwargs)
        assert out["ok"] is False and out["error"], kwargs
    # Corrupt run artifacts named, not silently missing.
    run = tmp_path / "run_x"
    run.mkdir()
    (run / "voiceover_meta.json").write_text("{broken",
                                            encoding="utf-8")
    (run / "frames.json").write_text(
        json.dumps([{"source": "stock"}, "garbage",
                    {"source": 42}]), encoding="utf-8")
    rungs = _rungs_from_run(run)
    assert rungs["corrupt_artifacts"] == ["voiceover_meta.json"]
    assert rungs["visuals"] == "mixed (1 stock / 1 stills)"
    # Retime refuses corrupt/garbage artifacts honestly.
    (run / "script.json").write_text("{broken", encoding="utf-8")
    out = retime_captions_with_whisper(run)
    assert out["ok"] is False and "corrupt" in out["reason"]
    assert retime_captions_with_whisper(42)["ok"] is False
    # NM_HOME seam; legacy root stands without it.
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    assert default_runs_root() == tmp_path / "home" / "shorts_runs"
    monkeypatch.delenv("NM_HOME")
    assert default_runs_root().name == ".shorts_runs"
    pipe = ShortPipeline(runs_root=tmp_path / "runs")
    with pytest.raises(ValueError):
        pipe.plan("did_you_know", 42)
    with pytest.raises(ValueError):
        pipe.plan("did_you_know", "cats", platforms=[42])
    job = pipe.plan("did_you_know", "cats", platforms="tiktok")
    assert job.platforms == ["tiktok"]
    with pytest.raises(ValueError):
        pipe.resume("../escape")
    with pytest.raises(ValueError):
        parse_script(42)


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    final = tmp_path / "final.mp4"
    final.write_bytes(b"fake")

    def fake_make(topic, **kw):
        return {"ok": True, "path": str(final), "run_id": "run_x",
                "job_id": "job_x",
                "rungs": {"script": "brain",
                          "voiceover": "edge-tts",
                          "visuals": "stills",
                          "captions": "estimated",
                          "music": "composed"},
                "notes": []}

    monkeypatch.setattr("nomorals.tools.shorts._make_short",
                        fake_make)
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_shorts(req(
        body={"action": "make", "topic": "cats sleep"},
        command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["ok"]
    assert payload["job_id"] == "job_x"
    status, _ctype, raw = svc.h_devon_shorts(req(
        {"action": "niches", "limit": "2", "offset": "2"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 2
    for query, body, command, code in (
            ({"action": "make", "topic": "cats"}, None, "GET", 400),
            ({"action": "publish", "path": str(final)}, None,
             "GET", 400),
            ({"action": "jobs", "topic": "cats"}, None, "GET", 400),
            ({"action": "jobs", "style": "phonk"}, None, "GET", 400),
            (None, {"action": "show", "job_id": "nope"},
             "POST", 404),
            (None, {"action": "jobs", "limit": True}, "POST", 400),
            (None, {"action": "jobs", "limit": 1.5}, "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1}, "POST", 400),
            (None, {"action": "make", "topic": "cats",
                    "footage": "drone"}, "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_shorts(req(query, body=body,
                                   command=command))
        assert exc.value.status == code, (query, body)

    from nomorals.api.devon_endpoints import ROUTE_DOCS, ROUTES
    assert ("GET", "/v1/devon/shorts", "devon_shorts") in ROUTES
    assert ("POST", "/v1/devon/shorts", "devon_shorts") in ROUTES
    assert "GET /v1/devon/shorts" in ROUTE_DOCS
    assert "POST /v1/devon/shorts" in ROUTE_DOCS
    assert shorts_is_write("make") and shorts_is_write("plan")
    assert shorts_is_write("publish")
    assert not shorts_is_write("jobs")

    tools = {}

    class _Registry:
        context = None

        def register(self, name, fn, **kwargs):
            tools[name] = fn

    register(_Registry())
    assert tools["make_short"] is make_short
    out = make_short("cats sleep", publish="myspace")
    assert out["ok"] is True
    assert out["rungs"]["publish"].startswith(
        "not posted: unknown platform")
    out = make_short("cats sleep")
    assert out["rungs"]["publish"] == "skipped (no platform asked)"
    out = make_short(42)
    assert out["ok"] is False
    assert out["rungs"]["publish"] == "skipped (render failed)"
    assert format_shorts_query(
        {"ok": False, "error": "nope"}) == "Shorts: nope"
