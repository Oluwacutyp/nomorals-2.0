"""Wave 280: archives parity query."""
import base64
import json
import os
from types import SimpleNamespace

import pytest

from nomorals.archives.query import (
    archives_is_write, archives_query, format_archives_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}
MEMBERS = [{"name": "docs/a.txt", "text": "hello"},
           {"name": "empty.txt", "text": ""}]


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = archives_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 12
    actions = archives_query("actions", home=home, limit=2)
    assert actions["total"] == 32 and len(actions["items"]) == 2
    assert "Archives actions" in format_archives_query(actions)
    specialists = archives_query("specialists", home=home,
                                 limit=2)
    assert specialists["total"] >= 12
    assert specialists["has_more"]
    caps = archives_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 32
    assert "Archives:" in format_archives_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert archives_is_write("bundle_create")
    assert archives_is_write("proof")
    assert not archives_is_write("bundles")
    assert not archives_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = archives_query("bundles", home=home)
    assert not unscoped["ok"]
    assert "tenant_id" in unscoped["error"]
    store = archives_query("store", home=home, **WHO)
    assert store["ok"] and store["store"]["state"] == "missing"
    for act in ("bundles", "index_search", "duplicates"):
        out = archives_query(act, home=home, **WHO)
        assert out["ok"] and out["total"] == 0, act
        assert out["store_state"] == "missing", act
    missing = archives_query("bundle_list", home=home,
                             name="nope", **WHO)
    assert missing["error_kind"] == "not_found"
    assert not os.path.exists(tmp_path / "home")


def test_bundle_roundtrip_extract_index(tmp_path):
    home = str(tmp_path / "home")
    made = archives_query("bundle_create", home=home,
                          name="demo", members=MEMBERS,
                          kind="demo", **WHO)
    assert made["ok"] and made["container"] == "tar.gz"
    assert made["manifest"]["members"][0]["name"] == "docs/a.txt"
    bundles = archives_query("bundles", home=home, **WHO)
    assert bundles["ok"] and bundles["total"] == 1
    assert bundles["items"][0]["bundle"] == "demo"
    listed = archives_query("bundle_list", home=home,
                            name="demo", limit=1, **WHO)
    assert listed["ok"] and listed["total"] == 2
    assert listed["has_more"]
    verified = archives_query("bundle_verify", home=home,
                              name="demo", workers=0, **WHO)
    assert verified["ok"] and verified["verified"] is True
    assert verified["checked"] == 2
    read = archives_query("bundle_read", home=home,
                          name="demo", **WHO)
    assert read["ok"]
    texts = {i["member"]: i["text"] for i in read["items"]}
    assert texts == {"docs/a.txt": "hello", "empty.txt": ""}
    extracted = archives_query("extract", home=home,
                               name="demo", **WHO)
    assert extracted["ok"] and extracted["extracted"] >= 2
    refreshed = archives_query("index_refresh", home=home,
                               workers=0, **WHO)
    assert refreshed["ok"] and refreshed["indexed"] == 1
    again = archives_query("index_refresh", home=home, **WHO)
    assert again["ok"] and again["cache_hits"] == 1
    found = archives_query("index_search", home=home,
                           query="a.txt", **WHO)
    assert found["ok"] and found["total"] == 1
    assert found["items"][0]["bundle"] == "demo"
    dupes = archives_query("duplicates", home=home, **WHO)
    assert dupes["ok"] and dupes["total"] == 0
    pruned = archives_query("index_prune", home=home, **WHO)
    assert pruned["ok"] and pruned["entries"] == 1
    dumped = json.dumps(made)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped


def test_identify_digest_audit_compare_formats(tmp_path):
    home = str(tmp_path / "home")
    zip_bytes = base64.b64encode(b"PK\x03\x04rest").decode()
    identified = archives_query("identify", home=home,
                                data_b64=zip_bytes, **WHO)
    assert identified["ok"] and identified["format"] == "zip"
    digest = archives_query("digest", home=home, text="",
                            **WHO)
    assert digest["ok"] and digest["bytes"] == 0
    assert digest["sha256"].startswith("e3b0c442")
    audit = archives_query("audit", home=home,
                           member_names=["a.txt", "../x",
                                         "a.txt"], **WHO)
    assert audit["ok"] and audit["audit"]["ok"] is False
    assert audit["audit"]["duplicates"] == ["a.txt"]
    compared = archives_query(
        "manifest_compare", home=home,
        before={"members": [{"name": "a", "size": 1,
                             "sha256": "x"}]},
        after={"members": [{"name": "a", "size": 2,
                            "sha256": "y"},
                           {"name": "b", "size": 1,
                            "sha256": "z"}]}, **WHO)
    assert compared["ok"]
    assert compared["comparison"]["added"] == ["b"]
    assert len(compared["comparison"]["changed"]) == 1
    formats = archives_query("formats", home=home, limit=2,
                             **WHO)
    assert formats["ok"] and formats["total"] >= 8
    assert not os.path.exists(tmp_path / "home")


def test_department_health_metrics_learning_qa(tmp_path):
    home = str(tmp_path / "home")
    dept = archives_query("department", home=home, limit=2,
                          **WHO)
    assert dept["ok"] and dept["total"] >= 12
    for act in ("health", "doctor", "metrics", "learning"):
        out = archives_query(act, home=home, **WHO)
        assert out["ok"] and act in out, act
    qa = archives_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 3


def test_garbage_false_bare_string_falsy_zero(tmp_path):
    home = str(tmp_path / "home")
    bad = [
        archives_query(123, home=home),
        archives_query("bogus", home=home),
        archives_query("bundle_create", home=home, name="x",
                       members="a.txt", **WHO),
        archives_query("audit", home=home,
                       member_names="a.txt", **WHO),
        archives_query("bundle_create", home=home, name="x",
                       members=[{"name": "a.txt",
                                 "text": "hi",
                                 "content_b64": "aGk="}], **WHO),
        archives_query("identify", home=home,
                       data_b64="not!!base64", **WHO),
        archives_query("bundle_create", home=home,
                       name="../escape", members=MEMBERS,
                       **WHO),
        archives_query("bundle_create", home=home, name="x",
                       members=MEMBERS, container="rar",
                       **WHO),
        archives_query("outcome_record", home=home, name="x",
                       success="false", latency_ms=0, **WHO),
        archives_query("proof", home=home, count=0, **WHO),
        archives_query("status", home="  "),
        archives_query("status", home=home, bogus_field=1),
        archives_query("bundles", home=home,
                       tenant_id="a/b", owner_id="o"),
    ]
    assert all(not b["ok"] and b["error_kind"] == "bad_input"
               for b in bad)
    hostile = archives_query(
        "bundle_create", home=home, name="evil",
        members=[{"name": "../x", "text": "y"}], **WHO)
    assert hostile["error_kind"] == "refused"
    assert not os.path.exists(tmp_path / "home")
    recorded = archives_query("outcome_record", home=home,
                              name="wave280", success=False,
                              latency_ms=0, **WHO)
    assert recorded["ok"] and recorded["recorded"] is True


def test_corrupt_and_symlink_store_and_command_proof(tmp_path):
    home = tmp_path / "home"
    root = home / "data" / "archives"
    root.mkdir(parents=True)
    broken = root / "index.json"
    broken.write_text("{corrupt", encoding="utf-8")
    store = archives_query("store", home=str(home), **WHO)
    assert store["ok"] and store["store"]["state"] == "corrupt"
    listed = archives_query("index_search", home=str(home),
                            **WHO)
    assert listed["error_kind"] == "unavailable"
    write = archives_query("index_refresh", home=str(home),
                           **WHO)
    assert write["error_kind"] == "unavailable"
    assert broken.read_text(encoding="utf-8") == "{corrupt"
    broken.unlink()
    bundles = root / "bundles"
    bundles.mkdir()
    target = tmp_path / "elsewhere.tar.gz"
    target.write_text("x", encoding="utf-8")
    (bundles / "linked.tar.gz").symlink_to(target)
    refused = archives_query("bundles", home=str(home), **WHO)
    assert refused["error_kind"] == "refused"
    assert target.read_text(encoding="utf-8") == "x"
    (bundles / "linked.tar.gz").unlink()
    plain = archives_query("command", home=str(home),
                           text="archives bundles", **WHO)
    assert plain["ok"] and plain["action"] == "bundles"
    dispatched = archives_query("dispatch", home=str(home),
                                text="specialists", **WHO)
    assert dispatched["ok"]
    assert dispatched["action"] == "specialists"
    bogus = archives_query("command", home=str(home),
                           text="archives frobnicate", **WHO)
    assert not bogus["ok"]
    proof = archives_query("proof", home=str(home), count=2,
                           size_kib=0, **WHO)
    assert proof["ok"] and "proof" in proof


def test_cli_legacy_tool_and_endpoint(tmp_path, capsys):
    from nomorals.archives.__main__ import main

    assert main(["status", "--json-out"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["action"] == "status"
    assert main(["bundles"]) == 0
    assert "Bundles:" in capsys.readouterr().out
    assert main(["bundle_create", "cli-demo", "--members",
                 '[{"name": "a.txt", "text": "hi"}]']) == 0
    assert "Bundle cli-demo created" in capsys.readouterr().out
    assert main(["specialists"]) == 0
    legacy = json.loads(capsys.readouterr().out)
    assert "identify" in legacy

    from nomorals.tools.archives import register

    tools = {}

    class Registry:
        def register(self, name, **_kw):
            def deco(fn):
                tools[name] = fn
                return fn
            return deco

    register(Registry())
    tool = tools["archives_department"]
    assert tool("health")["ok"]
    assert tool("bundles")["ok"]
    assert not tool(123)["ok"]

    from nomorals.api.devon_endpoints import (
        ROUTES, ROUTE_DOCS, DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/archives",
            "devon_archives") in ROUTES
    assert ("POST", "/v1/devon/archives",
            "devon_archives") in ROUTES
    assert "GET /v1/devon/archives" in ROUTE_DOCS
    assert "POST /v1/devon/archives" in ROUTE_DOCS
    service = object.__new__(DevonEndpoints)

    def req(command, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = service.h_devon_archives(
        req("GET", query={"action": "status"}))
    assert status == 200
    payload = json.loads(raw)
    assert "reply" not in payload and "items" not in payload
    with pytest.raises(HttpError) as exc:
        service.h_devon_archives(
            req("GET", query={"action": "bundles"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_archives(req("GET", query={
            "action": "status", "contains": "leak"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:
        service.h_devon_archives(
            req("POST", body={"action": "bundles"}))
    assert exc.value.status == 400  # unscoped
    status, _ct, raw = service.h_devon_archives(req(
        "POST", body={"action": "bundles", "limit": 2,
                      **WHO}))
    payload = json.loads(raw)
    assert status == 200 and payload["total"] >= 1
    assert "tenant-secret" not in raw.decode()
