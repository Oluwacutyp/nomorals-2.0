"""Wave 7 worker C: anime + craftlibs departments to corporation grade.

Covers the department organs (specialist registry owning every
capability AND every module, capability invariant, profile sizing
with owner override, parallel priority lanes with per-key FIFO +
reserved owner lane, learning with true labels, metrics/health/
doctor/QA, standalone proof, speed proof), the parallel
specialist stages, thread-safe stores/caches/registries, and the
bug fixes (codec duplicates/zip-bomb/NaN/deep-JSON, worley tile
seam, fbm octave clamp, pdf link safety, bool record ids,
per-page validation, airing pagination, parallel parity/
attribution). Isolated: temp NM_HOME, synthetic transport/jobs,
no network/credentials/model.
"""

from __future__ import annotations

import io
import threading
import time
import zipfile

import pytest


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    """Learning ledger + stores land in a temp home, never real."""
    monkeypatch.setenv("NM_HOME", str(tmp_path / "nm-home"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    yield


# ---------------------------------------------------------------------------
# Shared department shape (both corporations)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("dept_name", ["anime", "craftlibs"])
def test_registry_owns_every_capability_and_module(dept_name):
    import importlib

    dept = importlib.import_module(f"nomorals.{dept_name}.department")
    registry = dept.specialist_registry()
    assert registry["unowned_capabilities"] == []
    assert registry["unowned_modules"] == []
    assert set(registry["capabilities"]) == set(dept.CAPABILITIES)
    assert len(registry["specialists"]) >= 12
    for spec in registry["specialists"]:
        assert spec["entrypoint"].startswith(f"nomorals.{dept_name}")
        assert spec["capabilities"] and spec["backends"]
        assert spec["modules"]


@pytest.mark.parametrize("dept_name,env", [
    ("anime", "NM_ANIME"), ("craftlibs", "NM_CRAFTLIBS")])
def test_capability_invariant_and_owner_override(dept_name, env,
                                                 monkeypatch):
    import importlib

    dept = importlib.import_module(f"nomorals.{dept_name}.department")
    matrix = dept.capability_matrix()
    assert matrix["capability_invariant_holds"] is True
    for kind in dept.PROFILE_KINDS:
        assert matrix["profiles"][kind]["capabilities"] == list(
            dept.CAPABILITIES)
    monkeypatch.setenv(f"{env}_WORKERS", "64")
    monkeypatch.setenv(f"{env}_OWNER_RESERVE", "8")
    sizing = getattr(dept, f"{dept_name}_sizing")("termux")
    assert sizing["workers"] == 64  # owner override, unlimited
    assert sizing["owner_reserve"] == 8
    assert sizing["capabilities"] == list(dept.CAPABILITIES)


@pytest.mark.parametrize("dept_name", ["anime", "craftlibs"])
def test_learning_true_labels(dept_name):
    import importlib

    from nomorals.core.department_learning import classify_outcome

    dept = importlib.import_module(f"nomorals.{dept_name}.department")
    assert classify_outcome(False, "x", "errored") == "errored"
    assert classify_outcome(False, "", "denied") == "denied"
    assert classify_outcome(True, "", "permission") == "permission"
    assert classify_outcome(False, "", "stale") == "stale"
    record = getattr(dept, f"record_{dept_name}_outcome")
    denied = record("probe", False, detail="owner-only surface",
                    status="denied")
    assert denied["label"] == "denied"
    assert denied["success"] is False
    stats = dept.learning_stats()["shared"]
    assert stats["access"]["denied"] >= 1
    assert stats["failures"] == 0  # denied is not incompetence


@pytest.mark.parametrize("dept_name,pipeline_name", [
    ("anime", "AnimePipeline"), ("craftlibs", "CraftlibsPipeline")])
def test_owner_lane_not_starved_and_per_key_fifo(dept_name,
                                                pipeline_name):
    import importlib

    dept = importlib.import_module(f"nomorals.{dept_name}.department")
    pipeline = getattr(dept, pipeline_name)
    with pipeline(workers=4, owner_reserve=1) as pipe:
        blockers = [pipe.submit(lambda: time.sleep(0.5),
                                background=True)
                    for _ in range(8)]
        time.sleep(0.05)
        started = time.perf_counter()
        result = pipe.submit(lambda: "owner-done",
                             owner=True).result(timeout=5)
        assert result == "owner-done"
        assert time.perf_counter() - started < 0.3
        for blocker in blockers:
            blocker.result(timeout=5)  # background not starved
        order: list[int] = []
        lock = threading.Lock()

        def job(i: int) -> None:
            with lock:
                order.append(i)

        futures = [pipe.submit(lambda i=i: job(i), key="chat-1")
                   for i in range(10)]
        for future in futures:
            future.result(timeout=5)
        assert order == list(range(10))  # per-key FIFO


@pytest.mark.parametrize("dept_name", ["anime", "craftlibs"])
def test_health_doctor_qa_and_dispatch(dept_name):
    import importlib

    dept = importlib.import_module(f"nomorals.{dept_name}.department")
    assert dept.health()["ok"] is True
    assert dept.doctor()["ok"] is True
    assert dept.qa_self_check()["ok"] is True
    run = getattr(dept, f"run_{dept_name}_department")
    for action in ("health", "metrics", "learning", "capabilities",
                   "qa", "department_status"):
        assert run(action)["ok"] is True, action
    with pytest.raises(ValueError):
        run("nope")


def test_department_tools():
    from nomorals.tools.anime_department import register as reg_anime
    from nomorals.tools.craftlibs_department import (
        register as reg_craft)

    class _Registry:
        def __init__(self):
            self.tools = {}

        def register(self, name, **kwargs):
            def deco(fn):
                self.tools[name] = fn
                return fn
            return deco

    registry = _Registry()
    reg_anime(registry)
    reg_craft(registry)
    for name in ("anime_department", "craftlibs_department"):
        tool = registry.tools[name]
        assert tool("health")["ok"] is True
        assert tool("metrics")["ok"] is True
        assert tool("learning")["ok"] is True
        assert tool("qa")["ok"] is True
        assert tool("nope")["ok"] is False


# ---------------------------------------------------------------------------
# Anime department
# ---------------------------------------------------------------------------

def test_anime_lookup_batch_and_failure_label():
    from nomorals.anime import department as dept

    svc = dept.build_synthetic_service()
    out = dept.lookup(dept.synthetic_queries(1)[0], service=svc)
    assert out["ok"] is True and out["title"]
    empty = dept.lookup("", service=svc)
    assert empty["ok"] is False
    stats = dept.learning_stats()
    assert stats["shared_available"] is True
    assert stats["shared"]["successes"] >= 1
    assert stats["shared"]["failures"] >= 1  # empty = failure label
    with dept.AnimePipeline(workers=4, owner_reserve=1) as pipe:
        batch = dept.search_many(
            dept.synthetic_queries(8), service=svc, pipeline=pipe,
            keys=[f"chat-{i % 3}" for i in range(8)])
        assert len(batch) == 8
        assert all(row["ok"] for row in batch)
        mixed = dept.search_many(["", dept.synthetic_queries(1)[0]],
                                 service=svc, pipeline=pipe)
        assert mixed[0]["ok"] is False
        assert mixed[1]["ok"] is True


def test_anime_self_test_and_speed_proof():
    from nomorals.anime import department as dept

    result = dept.self_test()
    assert result["ok"] is True, result["checks"]
    proof = dept.speed_proof(12, workers=6)
    assert proof["batch_ok"] == 12
    assert proof["lane_batch_s"] < proof["serial_s"]
    assert proof["owner_wait_s_under_saturation"] < 0.3


def test_anime_fallback_when_anilist_down():
    from nomorals.anime import department as dept

    svc = dept.build_synthetic_service(
        fail_hosts=("graphql.anilist.co",))
    out = dept.lookup("Synthetic Title 1", service=svc)
    assert out["ok"] is True  # Jikan second seed carries it


def test_anime_result_cache_thread_safe_and_pruned():
    from nomorals.anime.service import ResultCache

    cache = ResultCache(ttl=0.05)
    for i in range(200):
        cache.put(f"chat-{i}", "anime", [i])
    time.sleep(0.06)
    cache.put("fresh", "anime", [1])  # prune on put
    assert len(cache._store) == 1
    got = cache.get("fresh", "anime")
    got.append(99)
    assert cache.get("fresh", "anime") == [1]  # copy isolation


def test_anime_favorites_and_registry_concurrent(tmp_path):
    from nomorals.anime import department as dept
    from nomorals.anime.favorites import FavoritesStore
    from nomorals.anime.registered_sources import SourceRegistry

    store = FavoritesStore(dept._MemoryDB())

    def add(i: int) -> None:
        store.add("owner", source="anilist", source_id=i,
                  kind="anime", title=f"T{i}")

    threads = [threading.Thread(target=add, args=(i,))
               for i in range(30)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(store.list("owner")) == 30

    registry = SourceRegistry(tmp_path / "registry.json")

    def register(i: int) -> None:
        registry.register({
            "name": f"src-{i}", "url": "https://example.invalid/x",
            "shape": "url-list", "kinds": ["gif"]})
        registry.note_result(f"src-{i}", True)

    threads = [threading.Thread(target=register, args=(i,))
               for i in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(registry.registered()) == 20
    assert len(SourceRegistry(tmp_path / "registry.json")
               .registered()) == 20  # saved document intact


def test_anime_bool_ids_and_per_page_validation():
    from nomorals.anime.model import ShapeError, media_from_anilist
    from nomorals.anime.sources import AniListClient, SourceFailure
    from nomorals.anime import department as dept

    with pytest.raises(ShapeError):
        media_from_anilist({"id": True,
                            "title": {"romaji": "X"}})
    client = AniListClient(dept.SyntheticTransport())
    with pytest.raises(SourceFailure):
        client.search_media("x", kind="anime", per_page="5; evil")
    # Oversized page clamps to the source maximum, still answers.
    assert client.search_media("Synthetic", kind="anime",
                               per_page=500)


def test_anime_airing_pagination_not_truncated():
    from nomorals.anime import department as dept
    from nomorals.anime.sources import AniListClient
    from nomorals.anime.transport import HttpResult

    class PagingTransport(dept.SyntheticTransport):
        def request(self, method, url, **kwargs):
            body = kwargs.get("json_body") or {}
            page = int((body.get("variables") or {}).get("page") or 1)
            node = dept._synthetic_media_node(f"Show {page}", page)
            return HttpResult(status=200, url=url, data={"data": {
                "Page": {
                    "pageInfo": {"total": 6, "currentPage": page,
                                 "lastPage": 6,
                                 "hasNextPage": page < 6},
                    "airingSchedules": [
                        {"episode": page, "airingAt": 1000 + page,
                         "media": node}]}}})

    entries = AniListClient(PagingTransport()).airing_between(0, 9999)
    assert len(entries) == 6  # past the old silent 4-page cap


# ---------------------------------------------------------------------------
# Craftlibs department
# ---------------------------------------------------------------------------

def test_craftlibs_stages_batch_and_failure_label():
    from nomorals.craftlibs import department as dept

    assert dept.codec_roundtrip()["ok"] is True
    assert dept.noise_sample("grid_worley")["ok"] is True
    assert dept.i18n_check("de-DE")["ok"] is True
    assert dept.pdf_check()["ok"] is True
    assert dept.ai_check()["ok"] is True
    bad = dept.run_job({"kind": "codec",
                        "document": {"x": float("nan")}})
    assert bad["ok"] is False
    stats = dept.learning_stats()
    assert stats["shared"]["successes"] >= 5
    assert stats["shared"]["failures"] >= 1
    with dept.CraftlibsPipeline(workers=4, owner_reserve=1) as pipe:
        batch = dept.run_many(dept.synthetic_jobs(10), pipeline=pipe,
                              keys=[f"s-{i % 3}" for i in range(10)])
        assert len(batch) == 10
        assert all(row["ok"] for row in batch)
        mixed = dept.run_many([{"kind": "nope"}, {"kind": "codec"}],
                              pipeline=pipe)
        assert mixed[0]["ok"] is False
        assert mixed[1]["ok"] is True


def test_craftlibs_self_test_and_speed_proof():
    from nomorals.craftlibs import department as dept

    result = dept.self_test()
    assert result["ok"] is True, result["checks"]
    proof = dept.speed_proof(12, workers=6)
    assert proof["batch_ok"] == 12
    assert proof["real_batch_ok"] == 10
    assert proof["lane_batch_s"] < proof["serial_s"]
    assert proof["owner_wait_s_under_saturation"] < 0.3


def test_codec_duplicate_bomb_nan_deep_and_nondict():
    from nomorals.craftlibs import codec

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("document.json", b'{"a": 1}')
        archive.writestr("document.json", b'{"a": 2}')
    with pytest.raises(codec.CodecError):
        codec.read_package(buf.getvalue())
    with pytest.raises(codec.CodecError):
        codec.write_package_ordered(
            [("a", b"1"), ("a", b"2")])
    with pytest.raises(codec.CodecError):
        codec.canonical_json({"x": float("nan")})
    with pytest.raises(codec.CodecError):
        codec.bounded_json_loads(b"[" * 5000 + b"]" * 5000)
    package = codec.write_package({"document.json": b"[1, 2]"})
    with pytest.raises(codec.CodecError):
        codec.read_document_package(package)
    # Zip bomb: small compressed, huge expanded across many parts.
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for i in range(300):
            archive.writestr(f"assets/{i}", b"\0" * 1_000_000)
    assert len(buf.getvalue()) < 1_000_000
    with pytest.raises(codec.CodecError):
        codec.read_package(buf.getvalue())


def test_noise_worley_tiles_and_fbm_octaves_unlimited():
    import numpy as np

    from nomorals.craftlibs import noise

    field = noise.grid_worley(64, 64, 4, 7, mode="f1")
    seam = float(np.abs(field[:, 0] - field[:, -1]).mean())
    interior = float(np.abs(np.diff(field, axis=1)).mean())
    assert seam < interior * 2  # tiles, does not tear
    twelve = noise.point_fbm((0.3, 0.7, 0.1), 12, 5,
                             noise.point_value)
    twenty = noise.point_fbm((0.3, 0.7, 0.1), 20, 5,
                             noise.point_value)
    assert twelve != twenty  # no artificial 12-octave clamp
    with pytest.raises(ValueError):
        noise.grid_perlin(0, 4, 4.0, 1)
    with pytest.raises(ValueError):
        noise.grid_worley(8, 8, 2.0, 7, mode="nope")
    with pytest.raises(ValueError):
        noise.grid_fbm(8, 8, 2.0, 3, 7, kind="nope")


def test_pdf_safe_url_host_and_port_validation():
    from nomorals.craftlibs.pdf import safe_url

    assert safe_url("https://example.com/x?q#f") is True
    assert safe_url("https://sub.example.co.uk/") is True
    assert safe_url("https://[::1]:8080/") is True
    assert safe_url("mailto:someone@example.com") is True
    assert safe_url("https://exa mple.com/") is False
    assert safe_url("https://exam\tple.com/") is False
    assert safe_url("https://example.com:badport/") is False
    assert safe_url("https://example.com:99999/") is False
    assert safe_url("mailto:foo") is False
    assert safe_url("javascript:alert(1)") is False


def test_parity_and_attribution_parallel_identical():
    from nomorals.craftlibs.attribution import verify_attribution
    from nomorals.craftlibs.parity import run_parity

    serial = run_parity()
    parallel = run_parity(workers=8)
    assert parallel["passed_ids"] == serial["passed_ids"]
    assert parallel["failed"] == serial["failed"] == []
    attr_serial = verify_attribution()
    attr_parallel = verify_attribution(workers=8)
    assert attr_parallel["verified"] == attr_serial["verified"]
    assert attr_parallel["failed"] == attr_serial["failed"]
    assert attr_parallel["skipped"] == attr_serial["skipped"]


def test_ai_providers_concurrent_jobs():
    from nomorals.craftlibs import ai as _ai
    from nomorals.craftlibs.ai.local import LocalMotionProvider

    provider = LocalMotionProvider()
    request = _ai.Request(
        _ai.CapabilityId.parse("motion.suggest"),
        [(_ai.InputRole.PROMPT, _ai.Payload.text("bounce"))])
    job_ids: list[str] = []
    lock = threading.Lock()

    def submit() -> None:
        job_id = provider.submit(_ai.ModelId.new("local-motion"),
                                 request)
        with lock:
            job_ids.append(job_id)

    threads = [threading.Thread(target=submit) for _ in range(30)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(set(job_ids)) == 30  # no id collisions under lanes
