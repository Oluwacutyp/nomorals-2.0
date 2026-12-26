"""Wave 207: optimize parity composition."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.media.imggen import ImgGenError
from nomorals.media.imggen.optimize import encode_pixels, optimize_image, save_optimized
from nomorals.tools.optimize import (
    OPTIMIZE_QUERY_ACTIONS,
    format_optimize_query,
    optimize_is_write,
    optimize_query,
    register,
)


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def _photo(path: Path, w: int = 200, h: int = 150) -> Path:
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        for x in range(w):
            px[x, y] = ((x * 255) // w, (y * 255) // h,
                        128 + ((x * y) % 60))
    img.save(path)
    return path


def test_catalogue_home_status_paged_touch_nothing(tmp_path):
    ctx = _ctx(tmp_path)
    out = optimize_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(OPTIMIZE_QUERY_ACTIONS) == 12
    assert out["has_more"]
    assert out["post_only"] == ["measure", "optimize"]
    page2 = optimize_query("actions", context=ctx, limit=5,
                           offset=5)
    names = [r["name"] for r in out["catalogue"]
             + page2["catalogue"]]
    assert len(names) == len(set(names)) == 10
    targets = optimize_query("targets", context=ctx, limit=2,
                             offset=2)
    assert targets["total"] == 5 and targets["count"] == 2
    assert [r["name"] for r in targets["targets"]] == [
        "web", "archive"]
    one = optimize_query("target", context=ctx, target="whatsapp")
    assert one["target"]["max_bytes"] == 1_000_000
    assert "not a platform cap" in one["target"]["basis"]
    codecs = optimize_query("codecs", context=ctx, limit=2)
    assert codecs["total"] == 4
    assert codecs["codecs"][0]["name"] == "jpeg"
    codec = optimize_query("codec", context=ctx, codec="webp")
    assert codec["codec"]["lossless"] is True
    assert codec["codec"]["rungs"]
    rungs = optimize_query("rungs", context=ctx, limit=3)
    assert rungs["count"] == 3 and rungs["has_more"]
    home = optimize_query("home", context=ctx)
    assert home["home"] == str(tmp_path)
    assert home["generations"].endswith("generations")
    status = optimize_query("status", context=ctx)
    assert status["outputs"] == 0 and status["damaged"] == 0
    assert "pillow-jpeg" in status["available"]
    outputs = optimize_query("outputs", context=ctx)
    assert outputs["total"] == 0
    assert "no optimised photos" in outputs["reply"]
    latest = optimize_query("latest", context=ctx)
    assert latest["error_kind"] == "not_found"
    assert not (tmp_path / "generations").exists()


def test_validation_before_file_touched(tmp_path):
    ctx = _ctx(tmp_path)
    src = _photo(tmp_path / "photo.png")
    bad = [
        dict(action=42), dict(action="frobnicate"),
        dict(action="targets", limit=True),
        dict(action="targets", limit=1.5),
        dict(action="targets", limit=0),
        dict(action="targets", offset=-1),
        dict(action="targets", offset="1"),
        dict(action="status", query=42),
        dict(action="status", path=str(src)),
        dict(action="status", max_bytes=100),
        dict(action="target"),
        dict(action="target", target="nope-secret"),
        dict(action="codec", codec="jepg"),
        dict(action="measure"),
        dict(action="measure", path=42),
        dict(action="measure", path=str(src), target="nope"),
        dict(action="measure", path=str(src), max_bytes=True),
        dict(action="measure", path=str(src), max_bytes=1.5),
        dict(action="measure", path=str(src), max_bytes="100"),
        dict(action="measure", path=str(src), max_bytes=-1),
        dict(action="measure", path=str(src), codecs="jpeg"),
        dict(action="measure", path=str(src), codecs=[]),
        dict(action="measure", path=str(src),
             codecs=["jpeg", "bogus"]),
        dict(action="measure", path=str(src), codecs=[42]),
        dict(action="measure", path=str(src),
             psnr_floor_db=20),
        dict(action="measure", path=str(src), target="smallest",
             psnr_floor_db=float("nan")),
        dict(action="measure", path=str(src), target="smallest",
             psnr_floor_db=True),
        dict(action="optimize", path=str(src), out=42),
        dict(action="optimize", path=str(src), codec="jpeg"),
    ]
    for kwargs in bad:
        out = optimize_query(context=ctx, **kwargs)
        assert out["ok"] is False, kwargs
        assert out["error_kind"] == "bad_input", kwargs
        assert "nope-secret" not in out["error"]
    missing = optimize_query(
        "measure", context=ctx, path="/nope/missing-secret.png")
    assert missing["error_kind"] == "not_found"
    assert "missing-secret" not in missing["error"]
    damaged = tmp_path / "bad.png"
    damaged.write_bytes(b"not an image at all")
    out = optimize_query("measure", context=ctx, path=str(damaged))
    assert out["error_kind"] == "refused"
    assert "bad.png" not in out["error"]
    assert not (tmp_path / "generations").exists()


def test_measure_optimize_outputs_latest_flow(tmp_path):
    ctx = _ctx(tmp_path)
    src = _photo(tmp_path / "photo.png")
    measured = optimize_query(
        "measure", context=ctx, path=str(src), limit=3)
    assert measured["ok"] and measured["fits"]
    assert measured["count"] == 3 and measured["has_more"]
    assert measured["total"] >= 8
    assert measured["recommended"]["bytes"] <= 1_000_000
    assert not (tmp_path / "generations").exists()
    # max_bytes=0 is no cap, a real value: even a target whose
    # budget nothing fits measures fine uncapped.
    uncapped = optimize_query(
        "measure", context=ctx, path=str(src), target="web",
        max_bytes=0)
    assert uncapped["ok"] and uncapped["fits"]
    tiny = optimize_query(
        "optimize", context=ctx, path=str(src), max_bytes=10)
    assert tiny["error_kind"] == "refused"
    assert tiny["fits"] is False and tiny["closest"]
    assert not (tmp_path / "generations").exists()
    done = optimize_query("optimize", context=ctx, path=str(src))
    assert done["ok"] and done["written"]
    out_file = Path(done["output"])
    assert out_file.parent == tmp_path / "generations"
    assert out_file.stat().st_size == done["bytes"]
    assert done["bytes"] == done["recommended"]["bytes"]
    doc = json.loads(Path(done["document"]).read_text())
    assert any(o["op"] == "optimize" for o in doc["ops"])
    outputs = optimize_query("outputs", context=ctx, limit=1)
    assert outputs["total"] == 1
    assert outputs["outputs"][0]["name"] == out_file.name
    assert outputs["outputs"][0]["has_document"]
    latest = optimize_query("latest", context=ctx)
    assert latest["latest"]["name"] == out_file.name
    # smallest honours a real 0 dB floor.
    smallest = optimize_query(
        "measure", context=ctx, path=str(src), target="smallest",
        psnr_floor_db=0)
    assert smallest["ok"] and smallest["fits"]


def test_symlink_and_source_overwrite_refused(tmp_path):
    ctx = _ctx(tmp_path)
    src = _photo(tmp_path / "photo.png")
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"keep me")
    link = tmp_path / "link.png"
    link.symlink_to(outside)
    out = optimize_query(
        "optimize", context=ctx, path=str(src), out=str(tmp_path / "link"),
        codecs=["png"])
    assert out["error_kind"] == "refused"
    assert outside.read_bytes() == b"keep me"
    # Output onto the source itself is refused, source intact.
    before = src.read_bytes()
    out = optimize_query(
        "optimize", context=ctx, path=str(src),
        out=str(tmp_path / "photo"), codecs=["png"])
    assert out["error_kind"] == "refused"
    assert src.read_bytes() == before
    # A symlinked saved output is named damaged, never followed.
    generations = tmp_path / "generations"
    generations.mkdir()
    (generations / "optimized-link.png").symlink_to(outside)
    outputs = optimize_query("outputs", context=ctx)
    assert outputs["outputs"][0]["damaged"]
    assert "symlink" in outputs["outputs"][0]["error"]
    latest = optimize_query("latest", context=ctx)
    assert latest["error_kind"] == "not_found"
    assert outside.read_bytes() == b"keep me"


def test_organ_garbage_types_root_fixed(tmp_path):
    src = _photo(tmp_path / "photo.png")
    img = Image.new("RGB", (16, 16), (10, 20, 30))
    for kwargs in (
            dict(target=""), dict(target=42), dict(target=None),
            dict(max_bytes=True), dict(max_bytes=1.5),
            dict(max_bytes="100"), dict(codecs="jpeg"),
            dict(codecs=[]), dict(codecs=["bogus"]),
            dict(timeout_s=0), dict(timeout_s="90"),
            dict(psnr_floor_db=-1), dict(psnr_floor_db=True),
            dict(out_dir=42)):
        with pytest.raises(ImgGenError):
            optimize_image(src, **kwargs)
    with pytest.raises(ImgGenError):
        optimize_image(42)
    with pytest.raises(ImgGenError):
        optimize_image(tmp_path)
    # quality 0 is refused by name, never laundered to a default.
    for quality in (0, True, 1.5, "80", 101):
        with pytest.raises(ImgGenError):
            encode_pixels(img, "jpeg", quality)
    with pytest.raises(ImgGenError):
        encode_pixels(img, "bogus", 80)
    with pytest.raises(ImgGenError):
        save_optimized(img, tmp_path / "x.bin", codec="bogus")
    link = tmp_path / "dest.png"
    outside = tmp_path / "outside.png"
    outside.write_bytes(b"keep me")
    link.symlink_to(outside)
    with pytest.raises(ImgGenError):
        save_optimized(img, link, codec="png")
    assert outside.read_bytes() == b"keep me"
    # Duplicate codecs collapse; 0 budget means no cap.
    report = optimize_image(
        src, target="web", max_bytes=0,
        codecs=["jpeg", "JPEG", "jpeg"])
    assert [t.codec for t in report.trials] == ["jpeg"] * 3
    assert report.recommended is not None


def test_home_seam_explicit_context_nm_home(tmp_path, monkeypatch):
    env_home = tmp_path / "env-home"
    monkeypatch.setenv("NM_HOME", str(env_home))
    out = optimize_query("home")
    assert out["home"] == str(env_home)
    ctx = _ctx(tmp_path / "ctx-home")
    out = optimize_query("home", context=ctx)
    assert out["home"] == str(tmp_path / "ctx-home")
    out = optimize_query(
        "home", context=ctx, home=str(tmp_path / "explicit"))
    assert out["home"] == str(tmp_path / "explicit")
    legacy = SimpleNamespace(
        settings=SimpleNamespace(home="~/optimize-home-check"))
    out = optimize_query("home", context=legacy)
    assert out["home"] == os.path.expanduser(
        "~/optimize-home-check")
    assert not (tmp_path / "generations").exists()


def test_endpoint_and_brain_tool_parity(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    src = _photo(tmp_path / "photo.png")
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_optimize(req(
        body={"action": "optimize", "path": str(src)},
        command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["ok"] and payload["written"]
    assert Path(payload["output"]).exists()
    status, _ctype, raw = svc.h_devon_optimize(req(
        {"action": "targets", "limit": "2", "offset": "2"}))
    payload = json.loads(raw)
    assert status == 200 and payload["count"] == 2
    assert payload["total"] == 5
    status, _ctype, raw = svc.h_devon_optimize(req(
        body={"action": "measure", "path": str(src),
              "max_bytes": "0", "codecs": ["jpeg"]},
        command="POST"))
    payload = json.loads(raw)
    assert status == 200 and payload["fits"]
    for query, body, command, code in (
            ({"action": "optimize", "path": str(src)}, None,
             "GET", 400),
            ({"action": "measure", "path": str(src)}, None,
             "GET", 400),
            ({"action": "targets", "path": str(src)}, None,
             "GET", 400),
            (None, {"action": "measure",
                    "path": "/nope/missing.png"}, "POST", 404),
            (None, {"action": "optimize", "path": str(src),
                    "max_bytes": 10}, "POST", 403),
            (None, {"action": "targets", "limit": True},
             "POST", 400),
            (None, {"action": "targets", "limit": 1.5},
             "POST", 400),
            (None, {"action": 42}, "POST", 400),
            (None, {"action": "status", "bogus": 1}, "POST", 400)):
        with pytest.raises(HttpError) as exc:
            svc.h_devon_optimize(req(query, body=body,
                                     command=command))
        assert exc.value.status == code, (query, body)

    from nomorals.api.devon_endpoints import ROUTE_DOCS, ROUTES
    assert ("GET", "/v1/devon/optimize",
            "devon_optimize") in ROUTES
    assert ("POST", "/v1/devon/optimize",
            "devon_optimize") in ROUTES
    assert "GET /v1/devon/optimize" in ROUTE_DOCS
    assert "POST /v1/devon/optimize" in ROUTE_DOCS
    assert optimize_is_write("optimize")
    assert optimize_is_write("measure")
    assert not optimize_is_write("targets")

    tools = {}

    class _Registry:
        context = _ctx(tmp_path / "brain")

        def register(self, name, fn=None, **kwargs):
            def deco(func):
                tools[name] = func
                return func
            return deco(fn) if fn else deco

    register(_Registry())
    done = tools["optimize_image"](
        path=str(src), target="whatsapp",
        out=str(tmp_path / "brain-result"))
    assert done["ok"] and done["bytes"] > 0
    assert "reply" not in done  # legacy shape preserved
    assert done["bytes"] == done["recommended"]["bytes"]
    assert len(done["trials"]) >= 3 and "★" in done["table"]
    status = tools["optimize_image"](action="status")
    assert status["ok"] and "rungs" in status
    with pytest.raises(ValueError, match="unknown optimize_image"):
        tools["optimize_image"](action="bogus")
    with pytest.raises(ValueError, match="needs a photo path"):
        tools["optimize_image"](path="")
    assert format_optimize_query(
        {"ok": False, "error": "nope"}) == "optimize: nope"
