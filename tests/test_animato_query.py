"""Wave 188: animato parity composition."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.contentops import studio as studio_mod
from nomorals.media.contentops.autopost import AutopostStore
from nomorals.media.contentops.studio import (
    Episode,
    StudioProject,
    StudioRunner,
    StudioStore,
)
from nomorals.tools.animato import (
    animato_autopost,
    animato_is_write,
    animato_query,
    animato_spark,
    format_animato_query,
)


class FakePipeline:
    """ShortPipeline-shaped fake: plan → preflight → run, in-memory."""

    def __init__(self, root, *, render_ok=True):
        self.runs_root = root
        self.render_ok = render_ok
        self.planned = []
        self._n = 0
        self.calendar = None

    def plan(self, niche, topic, *, style="", footage="", voice="",
             music="", cast=None):
        self._n += 1
        job = SimpleNamespace(id=f"job_fake{self._n}", topic=topic,
                              run_id="")
        self.planned.append({"niche": niche, "topic": topic,
                             "style": style, "voice": voice,
                             "cast": list(cast or [])})
        return job

    def preflight(self, job):
        return {"ok": True, "checks": []}

    def run(self, job):
        job.run_id = f"run_fake{self._n}"
        run_dir = Path(self.runs_root) / job.run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        if not self.render_ok:
            return SimpleNamespace(
                ok=False, run_id=job.run_id, final_path=None,
                error=SimpleNamespace(
                    to_dict=lambda: {"message": "render exploded"}))
        final = run_dir / "final.mp4"
        final.write_bytes(b"fake-mp4")
        (run_dir / "post_copy.json").write_text(json.dumps(
            {"title": f"TITLE: {job.topic}", "description": "d",
             "hashtags": ["#test"]}), encoding="utf-8")
        return SimpleNamespace(ok=True, run_id=job.run_id,
                               final_path=str(final), error=None)


class FakePublisher:
    def __init__(self):
        self.published = []

    def publish(self, path, title, *, description="", tags=None,
                privacy="public", confirmed=False, **kw):
        self.published.append({"path": path, "title": title,
                               "privacy": privacy})
        return {"video_id": "yt_fake123",
                "url": "https://youtube.com/watch?v=yt_fake123"}


def _runner(tmp_path, *, render_ok=True, publisher=True):
    pub = FakePublisher()
    runner = StudioRunner(
        tmp_path / "studio",
        pipeline=FakePipeline(tmp_path / "runs",
                              render_ok=render_ok),
        publisher_factory=(lambda: pub) if publisher else None)
    return runner, pub


def test_paged_reads_create_nothing_fresh_home(tmp_path):
    home = str(tmp_path / "home")
    seen = []
    for offset in range(0, 22, 5):
        out = animato_query("actions", limit=5, offset=offset,
                            home=home)
        assert out["ok"] and out["total"] == 22
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 22
    assert out["post_only"] == [
        "create", "queue_topic", "add_cast", "spark", "post",
        "export", "apply_template", "autopost_start",
        "autopost_stop", "autopost_run"]
    assert animato_is_write("new") and animato_is_write("spark")
    assert not animato_is_write("projects")
    assert not animato_is_write("autopost")

    status = animato_query("status", home=home)
    assert status["ok"] and status["store_present"] is False
    assert status["projects"] == 0 and status["episodes"] == 0
    assert status["autopost_enabled"] is False
    assert status["templates"] == ["stories", "news", "music",
                                   "cooking"]
    assert "no studio yet" in status["note"]
    assert animato_query("projects", home=home)["total"] == 0
    assert animato_query("episodes", home=home)["total"] == 0
    assert animato_query("queue", home=home)["total"] == 0
    assert animato_query("cast", home=home)["total"] == 0
    assert animato_query("autopost_recent", home=home)["total"] == 0
    mission = animato_query("autopost_status", home=home)
    assert mission["ok"] and mission["enabled"] is False
    assert mission["total"] == 0

    rows, offset = [], 0
    while True:
        page = animato_query("templates", limit=3, offset=offset,
                             home=home)
        assert page["ok"] and page["total"] == 4
        assert page["count"] == len(page["templates"])
        rows += [r["id"] for r in page["templates"]]
        if not page["has_more"]:
            break
        offset += page["count"]
    assert rows == ["stories", "news", "music", "cooking"]
    one = animato_query("template", genre="stories",
                        seed="a lighthouse keeper", count=3,
                        home=home)
    assert one["ok"] and one["template"]["niche"] == "stories"
    assert len(one["topics"]) == 3
    assert "part 2" in one["topics"][1]
    assert not (tmp_path / "home").exists()  # reads touch nothing

    text = format_animato_query(
        animato_query("status", limit=3, home=home))
    assert "Animato actions:" in text and "Provenance:" in text
    assert "no studio yet" in text
    assert format_animato_query({}) == "Animato: failed"
    assert format_animato_query(None) == "Animato: failed"


def test_validation_before_any_touch(tmp_path):
    home = str(tmp_path / "home")
    cases = [
        ("explode", {}),
        (42, {}),
        ("projects", {"limit": True}),
        ("projects", {"offset": -1}),
        ("projects", {"limit": 0}),
        ("projects", {"limit": "2"}),
        ("project", {}),
        ("project", {"project": "../escape"}),
        ("project", {"project": "a/b"}),
        ("project", {"project": 42}),
        ("create", {}),
        ("create", {"name": "  "}),
        ("create", {"name": "X", "schedule": "every tuesday"}),
        ("create", {"name": "X", "niche": 42}),
        ("queue_topic", {"project": "stories"}),
        ("queue_topic", {"topic": "t"}),
        ("add_cast", {"project": "stories"}),
        ("spark", {}),
        ("spark", {"idea": "x", "publish": "tiktok"}),
        ("spark", {"idea": "x", "publish": True}),
        ("spark", {"idea": 42}),
        ("spark", {"idea": "x", "private": "false"}),
        ("post", {"project": "stories"}),
        ("export", {}),
        ("apply_template", {"project": "stories", "genre": "stories"}),
        ("apply_template", {"project": "stories", "seed": "s"}),
        ("apply_template", {"project": "stories", "genre": "stories",
                            "seed": "s", "count": True}),
        ("apply_template", {"project": "stories", "genre": "stories",
                            "seed": "s", "count": 1.5}),
        ("apply_template", {"project": "stories", "genre": "stories",
                            "seed": "s", "count": 0}),
        ("episodes", {"episode_status": "banana"}),
        ("autopost_run", {"force": "false"}),
        ("autopost_run", {"sweep_limit": True}),
        ("status", {"home": 42}),
        ("status", {"runner": object()}),
    ]
    for action, kw in cases:
        kw.setdefault("home", home)
        out = animato_query(action, **kw)
        assert not out["ok"], (action, kw)
        assert out["error_kind"] == "bad_input", (action, kw)
    unknown_genre = animato_query(
        "template", genre="banana", home=home)
    assert unknown_genre["error_kind"] == "not_found"
    assert not (tmp_path / "home").exists()

    # Style/voice never mutate before publish validation, and an
    # empty idea creates no ad-hoc project.
    runner, _pub = _runner(tmp_path)
    runner.store.create("Stories", style="minimal", voice="edge")
    bad = animato_query("spark", project="stories", idea="hello",
                        style="phonk", voice="deep",
                        publish="tiktok", runner=runner)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    kept = runner.store.load("stories")
    assert kept.style == "minimal" and kept.voice == "edge"
    assert kept.episodes == []
    empty = animato_query("spark", idea="  ", home=home)
    assert not empty["ok"]
    assert not (tmp_path / "home").exists()


def test_create_queue_cast_template_export_writes(tmp_path):
    home = str(tmp_path / "home")
    created = animato_query(
        "create", name="My Cooking Show", niche="cooking",
        schedule="daily", home=home)
    assert created["ok"] and created["project"]["slug"] == \
        "my-cooking-show"
    assert created["store_present"] is True
    again = animato_query("create", name="My Cooking Show",
                          home=home)
    assert not again["ok"] and again["error_kind"] == "refused"
    ghost = animato_query("project", project="ghost", home=home)
    assert ghost["error_kind"] == "not_found"

    queued = animato_query("queue_topic", project="my-cooking-show",
                           topic="perfect eggs", home=home)
    assert queued["ok"] and queued["queued_topics"] == 1
    missing_face = animato_query(
        "add_cast", project="my-cooking-show", cast_name="Ada",
        face_ref=str(tmp_path / "ghost.png"), home=home)
    assert missing_face["error_kind"] == "not_found"
    cast = animato_query("add_cast", project="my-cooking-show",
                         cast_name="Ada", voice="ada_warm",
                         home=home)
    assert cast["ok"] and cast["member"]["voice"] == "ada_warm"
    rows = animato_query("cast", project="my-cooking-show",
                         home=home)
    assert rows["total"] == 1 and rows["cast"][0]["name"] == "Ada"
    queue = animato_query("queue", home=home)
    assert queue["queue"][0]["topic"] == "perfect eggs"

    applied = animato_query(
        "apply_template", project="my-cooking-show", genre="cooking",
        seed="ramen, tacos", count=2, home=home)
    assert applied["ok"] and applied["template"] == "cooking"
    assert len(applied["topics"]) == 2
    assert applied["queued"] == 3

    dest = tmp_path / "exported"
    exported = animato_query("export", project="my-cooking-show",
                             dest=str(dest), home=home)
    assert exported["ok"] and exported["path"] == str(dest)
    assert (dest / "manifest.json").is_file()
    assert (dest / "render.py").is_file()
    again_export = animato_query("export",
                                 project="my-cooking-show",
                                 dest=str(dest), home=home)
    assert not again_export["ok"]
    assert again_export["error_kind"] == "refused"
    no_episode = animato_query("export", project="my-cooking-show",
                               episode="ep_nope", home=home)
    assert no_episode["error_kind"] == "not_found"


def test_spark_post_export_fake_legs_honest_failures(tmp_path):
    runner, pub = _runner(tmp_path)
    runner.store.create("Stories", niche="stories",
                        schedule="daily")
    animato_query("queue_topic", project="stories",
                  topic="a lighthouse keeper", runner=runner)
    sparked = animato_query("spark", project="stories",
                            publish="youtube", runner=runner)
    assert sparked["ok"] and sparked["published"]["youtube"] == \
        "yt_fake123"
    assert sparked["video_path"].endswith("final.mp4")
    assert pub.published[0]["title"].startswith("TITLE:")
    episodes = animato_query("episodes", project="stories",
                             episode_status="posted", runner=runner)
    assert episodes["total"] == 1
    episode_id = episodes["episodes"][0]["id"]
    exported = animato_query("export", project="stories",
                             episode=episode_id, runner=runner)
    assert exported["ok"] and exported["path"] == \
        sparked["video_path"]
    posted = animato_query("post", project="stories",
                           episode=episode_id, private=True,
                           runner=runner)
    assert posted["ok"] and pub.published[-1]["privacy"] == "private"

    # Render failure is upstream, never a faked episode.
    bad_runner, _ = _runner(tmp_path / "bad", render_ok=False)
    bad_runner.store.create("Stories")
    failed = animato_query("spark", project="stories", idea="boom",
                           runner=bad_runner)
    assert not failed["ok"] and failed["error_kind"] == "upstream"
    assert "render exploded" in failed["error"]
    not_ready = animato_query(
        "post", project="stories",
        episode=bad_runner.store.load("stories").episodes[0].id,
        runner=bad_runner)
    assert not_ready["error_kind"] == "refused"

    # No publisher wire is unavailable, named — not faked.
    studio_mod.set_publisher_factory(None)
    try:
        bare, _ = _runner(tmp_path / "bare", publisher=False)
        bare.store.create("Stories")
        ready = animato_query("spark", project="stories",
                              idea="hello", runner=bare)
        assert ready["ok"]
        unwired = animato_query("post", project="stories",
                                episode=ready["episode_id"],
                                runner=bare)
        assert not unwired["ok"]
        assert unwired["error_kind"] == "unavailable"
    finally:
        studio_mod.set_publisher_factory(None)


def test_autopost_mission_fake_legs_and_journal(tmp_path):
    runner, pub = _runner(tmp_path)
    # Five not-due projects must not starve the due sixth.
    for i in range(5):
        runner.store.create(f"Idle {i}", schedule="")
    runner.store.create("Stories", niche="stories",
                        schedule="daily")
    animato_query("queue_topic", project="stories",
                  topic="a lighthouse keeper", runner=runner)
    mission = AutopostStore(runner.store.root)
    off = animato_query("autopost_run", runner=runner,
                        autopost_store=mission)
    assert off["ok"] and off["ran"] == 0 and off["enabled"] is False
    started = animato_query("autopost_start", runner=runner,
                            autopost_store=mission)
    assert started["ok"] and started["enabled"] is True
    status = animato_query("autopost_status", limit=2, offset=2,
                           runner=runner, autopost_store=mission)
    assert status["ok"] and status["total"] == 6
    assert status["count"] == 2 and status["has_more"] is True
    run = animato_query("autopost_run", runner=runner,
                        autopost_store=mission)
    assert run["ok"] and run["posted"] == 1, run
    assert pub.published
    recent = animato_query("autopost_recent", project="stories",
                           runner=runner, autopost_store=mission)
    assert recent["total"] == 1
    assert recent["recent"][0]["status"] == "posted"
    unknown = animato_query("autopost_run", project="ghost",
                            force=True, runner=runner,
                            autopost_store=mission)
    assert unknown["error_kind"] == "not_found"
    stopped = animato_query("autopost_stop", runner=runner,
                            autopost_store=mission)
    assert stopped["enabled"] is False

    # Corrupt mission state: a "false" string never reads as on,
    # and constructing the store creates nothing.
    corrupt_root = tmp_path / "corrupt"
    corrupt_root.mkdir()
    (corrupt_root / "autopost.json").write_text(json.dumps(
        {"enabled": "false", "projects": {"x": {"last_run_at": 42}},
         "runs": [{"project": "x", "status": "posted"}, "junk"]}),
        encoding="utf-8")
    store = AutopostStore(corrupt_root)
    assert store.enabled is False
    assert store.recent(5)[0]["status"] == "posted"
    with pytest.raises(TypeError):
        store.set_enabled("false")
    with pytest.raises(TypeError):
        store.recent(True)
    fresh = AutopostStore(tmp_path / "fresh")
    assert fresh.enabled is False
    assert not (tmp_path / "fresh").exists()


def test_corrupt_manifests_slug_escape_and_brain_tools(
        tmp_path, monkeypatch):
    root = tmp_path / "studio"
    store = StudioStore(root)
    assert not root.exists()  # constructing creates nothing
    store.create("Stories")
    store.create("Cooking")
    # Corrupt records of every shape are skipped, never crash list.
    for slug, payload in (
            ("broken", "{not json"),
            ("alist", json.dumps(["not", "a", "project"])),
            ("badqueue", json.dumps(
                {"slug": "badqueue", "name": "Bad",
                 "topic_queue": "one topic per character"})),
            ("badcast", json.dumps(
                {"slug": "badcast", "name": "Bad",
                 "cast": [{"name": 42}]})),
            ("badep", json.dumps(
                {"slug": "badep", "name": "Bad",
                 "episodes": [{"topic": "no id"}]}))):
        manifest = root / "projects" / slug / "manifest.json"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(payload, encoding="utf-8")
    assert [p.slug for p in store.list()] == ["cooking", "stories"] \
        or sorted(p.slug for p in store.list()) == \
        ["cooking", "stories"]
    status = animato_query("status", root=str(root))
    assert status["ok"] and status["projects"] == 2
    assert status["corrupt_projects"] == 5
    corrupt = animato_query("project", project="badqueue",
                            root=str(root))
    assert corrupt["error_kind"] == "upstream"
    with pytest.raises(FileNotFoundError):
        store.load("../stories")
    with pytest.raises(FileNotFoundError):
        store.load("a/b")

    # Episode lookup: empty matches nothing, ambiguous refuses.
    proj = StudioProject(slug="s", name="S", episodes=[
        Episode(id="ep_aaa111", topic="one"),
        Episode(id="ep_aaa222", topic="two")])
    with pytest.raises(KeyError):
        proj.episode("")
    with pytest.raises(KeyError, match="ambiguous"):
        proj.episode("ep_aaa")
    assert proj.episode("ep_aaa111").topic == "one"

    # Brain tools delegate to the same validation.
    monkeypatch.setattr(studio_mod, "DEFAULT_STUDIO_ROOT",
                        tmp_path / "brain-studio")
    monkeypatch.delenv("NM_ANIMATO_ROOT", raising=False)
    bad_publish = animato_spark("why the moon looks big",
                                publish="tiktok")
    assert not bad_publish["ok"]
    assert bad_publish["error_kind"] == "bad_input"
    assert not (tmp_path / "brain-studio").exists()
    empty = animato_spark("")
    assert not empty["ok"] and empty["episode_id"] == ""
    assert animato_autopost("status")["enabled"] is False
    assert not (tmp_path / "brain-studio").exists()
    assert animato_autopost("dance")["ok"] is False
    assert animato_autopost(42)["error_kind"] == "bad_input"
    assert animato_autopost("run", force="false")[
        "error_kind"] == "bad_input"
    assert animato_autopost("start")["enabled"] is True
    assert animato_autopost("stop")["enabled"] is False


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("NM_ANIMATO_ROOT", raising=False)
    legacy = tmp_path / "legacy-studio"
    monkeypatch.setattr(studio_mod, "DEFAULT_STUDIO_ROOT", legacy)
    monkeypatch.setattr(
        studio_mod, "_ORIGINAL_DEFAULT_STUDIO_ROOT", legacy)
    endpoints = DevonEndpoints.__new__(DevonEndpoints)

    def request(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ctype, payload = endpoints.h_devon_animato(
        request("GET", {"action": "status"}))
    out = json.loads(payload)
    assert status == 200 and out["store_present"] is False
    assert out["projects"] == 0
    status, _ctype, payload = endpoints.h_devon_animato(
        request("GET", {"action": "templates", "limit": "2",
                        "offset": "2"}))
    out = json.loads(payload)
    assert status == 200 and out["count"] == 2
    assert out["total"] == 4 and out["has_more"] is False
    assert not (tmp_path / "home").exists()  # GET created nothing

    for action in ("create", "queue_topic", "add_cast", "spark",
                   "post", "export", "apply_template",
                   "autopost_start", "autopost_stop",
                   "autopost_run"):
        with pytest.raises(HttpError) as exc:
            endpoints.h_devon_animato(
                request("GET", {"action": action,
                                "idea": "secret idea",
                                "face_ref": "/tmp/ada.png"}))
        assert exc.value.status == 400
        assert "POST-only" in str(exc.value)
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_animato(
            request("GET", {"action": "project",
                            "project": "ghost"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_animato(
            request("POST", body={"action": "spark", "idea": "x",
                                  "publish": "tiktok"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_animato(
            request("POST", body={"action": "autopost_run",
                                  "force": "yes"}))
    assert exc.value.status == 400

    status, _ctype, payload = endpoints.h_devon_animato(
        request("POST", body={"action": "create", "name": "Stories",
                              "niche": "stories",
                              "schedule": "daily"}))
    out = json.loads(payload)
    assert status == 200 and out["project"]["slug"] == "stories"
    # The write landed in the NM_HOME studio the brain reads.
    assert (tmp_path / "home" / "animato-studio" / "projects"
            / "stories" / "manifest.json").is_file()
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_animato(
            request("POST", body={"action": "create",
                                  "name": "Stories"}))
    assert exc.value.status == 403  # duplicate refused
    status, _ctype, payload = endpoints.h_devon_animato(
        request("GET", {"action": "projects"}))
    assert json.loads(payload)["total"] == 1
    status, _ctype, payload = endpoints.h_devon_animato(
        request("POST", body={"action": "autopost_start"}))
    assert json.loads(payload)["enabled"] is True
