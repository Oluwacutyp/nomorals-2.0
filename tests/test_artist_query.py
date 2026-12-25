"""Wave-120 artist_query composition over a real tmp store + fake engine."""
from nomorals.media.artist.scene import Scene
from nomorals.media.artist.store import ArtistStore
from nomorals.tools.artist import artist_query, format_artist_query


class _Engine:
    def __init__(self, store, error=""):
        self.store, self.error = store, error
    def capability_report(self):
        return {"imggen": {"available": True, "reason": "ready"},
                "ffmpeg": {"available": False, "reason": "named"}}
    def _out(self, kind):
        if self.error:
            return {"ok": False, "error": self.error}
        return {"ok": True, "path": f"/tmp/{kind}.png",
                "rung": f"fake-{kind}"}
    def compose_preview(self, scene_id): return self._out("preview")
    def generate_image(self, scene_id, **kw): return self._out("gen")
    def edit_image(self, scene_id, image, prompt, **kw):
        return self._out("edit")
    def cutout(self, scene_id, image): return self._out("cutout")
    def upscale(self, scene_id, image, scale=2.0):
        return self._out("upscale")
    def video(self, scene_id, **kw): return self._out("video")


def _store(tmp_path, n=0):
    store = ArtistStore(tmp_path / "scenes.json")
    for i in range(n):
        store.save(Scene(title=f"T{i}",
                         updated_at=f"2026-12-25T00:{i:02d}:00+00:00"))
    return store


def test_status_home_no_store():
    class Boom:
        def __getattr__(self, name): raise AssertionError("touched")
    for a in ("status", "home"):
        out = artist_query(a, store=Boom(), engine=Boom())
        assert out["ok"] and "generate" in out["actions"]
        assert out["upstream"] == "storytold/artcraft"
    assert "Artist:" in format_artist_query(artist_query("status"))


def test_list_paged(tmp_path):
    store = _store(tmp_path, 12)
    out = artist_query("list", limit=5, offset=5, store=store)
    page = out["scenes"]
    assert [r["title"] for r in page["rows"]] == \
        [f"T{i}" for i in range(6, 1, -1)]
    assert (page["count"], page["total"], page["has_more"]) == \
        (5, 12, True)
    assert "artist scenes (5 of 12)" in format_artist_query(out)


def test_create_build_show_flow(tmp_path):
    store = _store(tmp_path)
    out = artist_query("create", title="Lagos Dawn", width=1280,
                       height=720, store=store)
    sid = out["id"]
    assert out["ok"] and out["title"] == "Lagos Dawn"
    assert artist_query("character", id=sid, name="Ada",
                        pose="wave", store=store)["ok"]
    assert artist_query("layer", id=sid, kind="text", name="cap",
                        text="dawn", color="#ffffff",
                        store=store)["ok"]
    assert artist_query("pose", id=sid, name="Ada", pose="bow",
                        joints={"arm": 30}, store=store)["ok"]
    assert artist_query("camera", id=sid, fov=60, store=store)["ok"]
    assert artist_query("location", id=sid, name="Marina",
                        store=store)["ok"]
    assert artist_query("stage", id=sid, name="boat", depth=2,
                        character="Ada", store=store)["ok"]
    assert artist_query("shot", id=sid, name="open", prompt="sunrise",
                        mode="talk", lines="hello", character="Ada",
                        store=store)["ok"]
    out = artist_query("show", id=sid, limit=1, offset=0, store=store)
    assert out["scene"]["upstream"] == "storytold/artcraft"
    assert out["collections"]["shots"]["total"] == 1
    assert out["collections"]["layers"]["count"] == 1
    assert "Lagos Dawn" in format_artist_query(out)


def test_not_found_and_delete(tmp_path):
    store = _store(tmp_path, 1)
    sid = store.list()[0]["id"]
    for kw in ({"action": "show", "id": "nope"},
               {"action": "delete", "id": "nope"},
               {"action": "character", "id": "nope", "name": "Ada"}):
        out = artist_query(store=store, **kw)
        assert not out["ok"] and out["error_kind"] == "not_found", kw
    out = artist_query("delete", id=sid, store=store)
    assert out["ok"] and out["deleted"] is True
    assert artist_query("list", store=store)["scenes"]["total"] == 0


def test_engine_actions_and_capabilities(tmp_path):
    store = _store(tmp_path, 1)
    sid = store.list()[0]["id"]
    engine = _Engine(store)
    out = artist_query("capabilities", engine=engine)
    assert out["ok"] and out["capabilities"]["imggen"]["available"]
    assert "imggen=ready" in format_artist_query(out)
    for kw in ({"action": "compose"},
               {"action": "generate", "prompt": "dawn"},
               {"action": "edit", "image": "a.png", "prompt": "warm"},
               {"action": "cutout", "image": "a.png"},
               {"action": "upscale", "image": "a.png", "scale": 2},
               {"action": "video"}):
        out = artist_query(id=sid, engine=engine, **kw)
        assert out["ok"] and out["rung"].startswith("fake-"), kw
        assert "via fake-" in format_artist_query(out)


def test_bad_input_before_store():
    class Boom:
        def __getattr__(self, name): raise AssertionError("touched")
    for kw in ({"action": "nope"}, {"action": "create"},
               {"action": "create", "title": "X", "width": 15},
               {"action": "create", "title": "X", "width": True},
               {"action": "list", "limit": True},
               {"action": "list", "offset": -1},
               {"action": "show"},
               {"action": "layer", "id": "s", "kind": "bogus"},
               {"action": "layer", "id": "s", "kind": "image"},
               {"action": "layer", "id": "s", "kind": "text",
                "text": "hi", "opacity": 2},
               {"action": "camera", "id": "s", "fov": 10},
               {"action": "shot", "id": "s", "name": "a",
                "prompt": "p", "mode": "talk"},
               {"action": "pose", "id": "s", "name": "Ada",
                "pose": "bow", "joints": {"arm": "up"}},
               {"action": "generate", "id": "s", "mode": "bogus"},
               {"action": "upscale", "id": "s", "image": "a.png",
                "scale": -1}):
        out = artist_query(store=Boom(), engine=Boom(), **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw


def test_engine_failure_kinds(tmp_path):
    store = _store(tmp_path, 1)
    sid = store.list()[0]["id"]
    out = artist_query("generate", id=sid, prompt="dawn",
                       engine=_Engine(store, "image generation "
                                             "failed: rung down"))
    assert not out["ok"] and out["error_kind"] == "upstream"
    assert "rung down" in format_artist_query(out)
    out = artist_query("compose", id="nope",
                       engine=_Engine(store, "no scene with id 'nope'"))
    assert not out["ok"] and out["error_kind"] == "not_found"
    out = artist_query("character", id=sid, name="Ada", store=store)
    assert out["ok"]
    out = artist_query("character", id=sid, name="Ada", store=store)
    assert not out["ok"] and out["error_kind"] == "bad_input"
