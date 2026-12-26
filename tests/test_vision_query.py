"""Wave 279: vision parity query."""
import base64
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.vision.query import (
    vision_is_write, vision_query, format_vision_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}
SYN = {"synthetic": True, "seed": 0, "width": 64, "height": 48}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("NM_VISION_STORE", raising=False)
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = vision_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 11
    assert out["stats"]["capabilities"] >= 25
    actions = vision_query("actions", home=home, limit=2)
    assert actions["total"] == 41 and len(actions["items"]) == 2
    assert "Vision actions" in format_vision_query(actions)
    specialists = vision_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 11 and specialists["has_more"]
    caps = vision_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 25
    assert "Vision:" in format_vision_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert vision_is_write("analyze") and vision_is_write("proof")
    assert not vision_is_write("metadata")
    assert not vision_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = vision_query("metrics", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    store = vision_query("store", home=home, **WHO)
    assert store["ok"] and store["store"]["state"] == "missing"
    for act in ("metrics", "learning", "failures", "cache",
                "backends", "health", "doctor", "qa"):
        out = vision_query(act, home=home, **WHO)
        assert out["ok"] and out["store_state"] == "missing", act
    missing = vision_query("cache", home=home, name="0" * 64,
                           **WHO)
    assert missing["error_kind"] == "not_found"
    assert not os.path.exists(tmp_path / "home")


def test_native_stages_synthetic_and_caller_image(tmp_path):
    home = str(tmp_path / "home")
    made = vision_query("synthetic", home=home, seed=0,
                        width=64, height=48, **WHO)
    assert made["ok"] and made["synthetic"] is True
    assert made["metadata"]["format"] == "png"
    meta = vision_query("metadata", home=home,
                        image_b64=made["image_b64"], **WHO)
    assert meta["ok"] and meta["source"] == "caller-supplied"
    assert meta["metadata"]["width"] == 64
    for act in ("exif", "colors", "quality", "hashes"):
        out = vision_query(act, home=home, **SYN, **WHO)
        assert out["ok"] and act in out, act
    for act in ("ocr", "qr", "faces", "layout", "marks"):
        out = vision_query(act, home=home, **SYN, **WHO)
        # Backend-dependent stages: real payload, or honest
        # unavailable naming the missing backend — never faked.
        assert (out["ok"] and act in out) or (
            out["error_kind"] == "unavailable"), act
    compared = vision_query("compare", home=home, **SYN, **WHO)
    assert compared["ok"] and "compare" in compared
    hashes = vision_query("hashes", home=home, **SYN, **WHO)
    dist = vision_query("hash_distance", home=home,
                        name=hashes["hashes"]["dhash"],
                        detail=hashes["hashes"]["dhash"], **WHO)
    assert dist["ok"] and dist["distance"] == 0
    assert not os.path.exists(tmp_path / "home")
    dumped = json.dumps(meta)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped


def test_analyze_cache_ledger_backends(tmp_path):
    home = str(tmp_path / "home")
    first = vision_query("analyze", home=home, **SYN, **WHO)
    assert first["ok"] and first["cached"] is False
    assert first["report"]["metadata"]["format"] == "png"
    second = vision_query("analyze", home=home, **SYN, **WHO)
    assert second["ok"] and second["cached"] is True
    store = vision_query("store", home=home, **WHO)
    assert store["store"]["state"] == "ready"
    assert store["store"]["cache_entries"] == 1
    cache = vision_query("cache", home=home, limit=1, **WHO)
    assert cache["ok"] and cache["total"] == 1
    sha = cache["items"][0]["sha256"]
    one = vision_query("cache", home=home, name=sha, **WHO)
    assert one["ok"] and one["report"]["metadata"]
    metrics = vision_query("metrics", home=home, **WHO)
    assert metrics["ok"]
    assert metrics["metrics"]["outcomes_total"] >= 1
    backends = vision_query("backends", home=home,
                            backends=["native", "model"], **WHO)
    assert backends["ok"]
    assert set(backends["adapted_order"]) == {"native", "model"}
    batch = vision_query("analyze_many", home=home,
                         synthetic=True, seed=0, width=32,
                         height=24, workers=0, limit=2, **WHO)
    assert batch["ok"] and batch["total"] == 4
    assert batch["has_more"]


def test_fusion_classify_grounded_sizing_matrix(tmp_path):
    home = str(tmp_path / "home")
    kind = vision_query("classify", home=home,
                        ocr_text="Invoice total due 42", **WHO)
    assert kind["ok"]
    assert kind["classification"]["kind"] == "invoice"
    grounded = vision_query(
        "grounded", home=home,
        answer="The total is 42. The fee is 99.",
        ocr_text="total due 42", **WHO)
    assert grounded["ok"] and grounded["total"] >= 1
    prompt = vision_query("fusion_prompt", home=home,
                          text="what is due?",
                          report={"ocr": {"text": "total 42"},
                                  "metadata": {"format": "png"}},
                          **WHO)
    assert prompt["ok"] and "42" in prompt["prompt"]
    sizing = vision_query("sizing", home=home,
                          profile_kind="termux", **WHO)
    assert sizing["ok"] and sizing["sizing"]["capabilities"]
    matrix = vision_query("matrix", home=home, limit=2, **WHO)
    assert matrix["ok"] and matrix["total"] >= 6
    assert matrix["capability_invariant_holds"] is True
    native = vision_query("native", home=home, limit=2, **WHO)
    assert native["ok"] and native["total"] >= 2


def test_garbage_false_bare_string_falsy_zero(tmp_path):
    home = str(tmp_path / "home")
    bad = [
        vision_query(123, home=home),
        vision_query("bogus", home=home),
        vision_query("analyze_many", home=home,
                     images_b64="abc", **WHO),
        vision_query("backends", home=home,
                     backends="native", **WHO),
        vision_query("analyze", home=home, synthetic="false",
                     **WHO),
        vision_query("metadata", home=home,
                     image_b64="not!!base64", **WHO),
        vision_query("colors", home=home,
                     image_b64=base64.b64encode(
                         b"not an image").decode(), **WHO),
        vision_query("synthetic", home=home, width=0, **WHO),
        vision_query("outcome_record", home=home, name="x",
                     success="false", latency_ms=0, **WHO),
        vision_query("status", home="  "),
        vision_query("status", home=home, bogus_field=1),
        vision_query("metrics", home=home,
                     tenant_id="a/b", owner_id="o"),
        vision_query("cache", home=home, name="../escape",
                     **WHO),
        vision_query("sizing", home=home,
                     profile_kind="spaceship", **WHO),
    ]
    assert all(not b["ok"] and b["error_kind"] == "bad_input"
               for b in bad)
    refused = vision_query("describe", home=home, **WHO)
    assert refused["error_kind"] == "refused"
    recorded = vision_query("outcome_record", home=home,
                            name="wave279", success=False,
                            latency_ms=0, **WHO)
    assert recorded["ok"] and recorded["recorded"] is True
    failures = vision_query("failures", home=home, **WHO)
    assert failures["ok"]
    assert any(i["action"] == "wave279"
               for i in failures["items"])


def test_corrupt_and_symlink_store_and_command_proof(tmp_path):
    home = tmp_path / "home"
    store_dir = home / "vision"
    store_dir.mkdir(parents=True)
    broken = store_dir / "vision.db"
    broken.write_text("{corrupt", encoding="utf-8")
    store = vision_query("store", home=str(home), **WHO)
    assert store["ok"] and store["store"]["state"] == "corrupt"
    listed = vision_query("metrics", home=str(home), **WHO)
    assert listed["error_kind"] == "unavailable"
    write = vision_query("outcome_record", home=str(home),
                         name="x", success=True, **WHO)
    assert write["error_kind"] == "unavailable"
    assert broken.read_text(encoding="utf-8") == "{corrupt"
    broken.unlink()
    target = tmp_path / "elsewhere.db"
    target.write_text("x", encoding="utf-8")
    broken.symlink_to(target)
    refused = vision_query("store", home=str(home), **WHO)
    assert refused["error_kind"] == "refused"
    assert target.read_text(encoding="utf-8") == "x"
    broken.unlink()
    plain = vision_query("command", home=str(home),
                         text="vision status", **WHO)
    assert plain["ok"] and plain["action"] == "status"
    dispatched = vision_query("dispatch", home=str(home),
                              text="specialists", **WHO)
    assert dispatched["ok"]
    assert dispatched["action"] == "specialists"
    bogus = vision_query("command", home=str(home),
                         text="vision frobnicate", **WHO)
    assert not bogus["ok"]
    proof = vision_query("proof", home=str(home), **WHO)
    assert proof["ok"] and "proof" in proof


def test_cli_legacy_tool_and_endpoint(tmp_path, capsys):
    from nomorals.vision.__main__ import main

    assert main(["status", "--json-out"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["action"] == "status"
    assert main(["specialists", "--limit", "2"]) == 0
    assert "Vision specialists" in capsys.readouterr().out
    assert main(["analyze", "--synthetic", "--width", "32",
                 "--height", "24"]) == 0
    assert "Native analysis" in capsys.readouterr().out
    assert main(["doctor"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert "checks" in legacy

    from nomorals.tools.vision import register

    tools = {}

    class Registry:
        context = SimpleNamespace()

        def register(self, name, **_kw):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register(Registry())
    tool = tools["vision_capabilities"]
    assert tool("specialists", limit=2)["ok"]
    assert tool("status")["ok"]
    assert not tool(123)["ok"]

    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/vision", "devon_vision") in ROUTES
    assert ("POST", "/v1/devon/vision", "devon_vision") in ROUTES
    assert "GET /v1/devon/vision" in ROUTE_DOCS
    assert "POST /v1/devon/vision" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_vision(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_vision(
            req("GET", query={"action": "metrics"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_vision(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_vision(
            req("POST", body={"action": "metrics"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_vision(req(
        "POST", body={"action": "specialists", "limit": 2,
                      **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] >= 11
    assert "tenant-secret" not in raw.decode()
