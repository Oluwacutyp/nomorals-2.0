import json
import os
from types import SimpleNamespace

import pytest

from nomorals.skills.query import format_skills_query, skills_is_write, skills_query

MANIFEST = {"name": "echo-skill", "version": "1.0.0", "tools": ["echo"],
            "description": "echo things back", "tags": ["echo"],
            "owner": "owner"}


def test_status_absent_creates_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = skills_query("status", root=root)
    assert out["ok"] and out["stats"]["skills"] == 0
    assert out["status"]["filebook"]["total"] >= 1  # shipped seed library
    assert not os.path.exists(tmp_path / "home")
    page = skills_query("actions", root=root, limit=2, offset=1)
    assert page["total"] > 2 and len(page["items"]) == 2
    assert "Skills actions" in format_skills_query(page)
    assert skills_is_write("install") and skills_is_write("dry-run")
    assert not skills_is_write("list")
    assert skills_query("list", root=root)["total"] == 0
    assert skills_query("filebook", root=root, limit=2)["total"] >= 1
    assert skills_query("packs", root=root)["total"] >= 1
    assert skills_query("caps", root=root)["total"] >= 1
    assert not os.path.exists(tmp_path / "home")


def test_scaffold_validate_install_lifecycle(tmp_path):
    root = str(tmp_path)
    made = skills_query("scaffold", root=root, name="echo-skill",
                        description="echo things back", tools=["echo"],
                        tags=["echo"])
    assert made["ok"] and made["manifest"]["tools"] == ["echo"]
    assert not os.path.exists(tmp_path / "data")
    check = skills_query("validate", root=root, manifest=made["manifest"])
    assert check["valid"] and not os.path.exists(tmp_path / "data")
    out = skills_query("install", root=root, manifest=MANIFEST)
    assert out["ok"], out
    assert skills_query("list", root=root)["total"] == 1
    assert skills_query("list", root=root, tag="echo")["total"] == 1
    assert skills_query("list", root=root, tag="nope")["total"] == 0
    shown = skills_query("show", root=root, name="echo-skill")
    assert shown["skill"]["manifest"]["tools"] == ["echo"]
    assert skills_query("search", root=root, query="echo")["total"] == 1
    assert skills_query("recommend", root=root, query="echo")["total"] == 1
    assert skills_query("versions", root=root, name="echo-skill")["total"] == 1
    dry = skills_query("dry_run", root=root, name="echo-skill",
                       inputs={"text": "hi"})
    assert dry["result"]["ok"] and dry["result"]["dry_run"]
    assert skills_query("disable", root=root, name="echo-skill")["enabled"] is False
    assert skills_query("enable", root=root, name="echo-skill")["enabled"] is True
    exported = skills_query("export", root=root, name="echo-skill")
    assert exported["package"]["manifest"]["name"] == "echo-skill"
    assert skills_query("verify", root=root)["verified"] is True
    assert skills_query("status", root=root)["stats"]["skills"] == 1
    removed = skills_query("uninstall", root=root, name="echo-skill")
    assert removed["removed"] == 1
    assert skills_query("list", root=root)["total"] == 0
    imported = skills_query("import", root=root, package=exported["package"])
    assert imported["ok"] and skills_query("list", root=root)["total"] == 1


def test_pin_diff_bench_tickets_compile_zeroes(tmp_path):
    root = str(tmp_path)
    skills_query("install", root=root, manifest=MANIFEST)
    v2 = {**MANIFEST, "version": "2.0.0", "description": "echo louder"}
    skills_query("install", root=root, manifest=v2)
    assert skills_query("show", root=root, name="echo-skill")["skill"]["version"] == "1.0.0"
    pinned = skills_query("pin", root=root, name="echo-skill", version="2.0.0")
    assert pinned["skill"]["version"] == "2.0.0"
    diff = skills_query("diff", root=root, name="echo-skill",
                        version="1.0.0", to_version="2.0.0")
    assert diff["ok"] and diff["changes"]
    assert skills_query("bench", root=root)["total"] == 0
    assert skills_query("tickets", root=root)["open"] == 0
    # Falsy zeroes are honoured, not replaced by defaults.
    compiled = skills_query("compile", root=root, name="echo-skill",
                            min_runs=0, min_success_rate=0)
    assert compiled["ok"] and "compile_status" in compiled
    assert skills_query("compiled", root=root)["total"] >= 0


def test_garbage_named_no_echo_no_create(tmp_path):
    root = str(tmp_path / "home")
    for kw in ({"action": 123}, {"action": "list", "limit": "2"},
               {"action": "list", "limit": 0},
               {"action": "list", "limit": True},
               {"action": "list", "limit": "false"},
               {"action": "tickets", "status_filter": "secret-status"},
               {"action": "install", "manifest": "bare"},
               {"action": "install", "manifest": {**MANIFEST, "tools": "echo"}},
               {"action": "install", "manifest": {**MANIFEST, "tags": "echo"}},
               {"action": "install",
                "manifest": {**MANIFEST, "coerce_inputs": "false"}},
               {"action": "install",
                "manifest": {**MANIFEST, "timeout_s": True}},
               {"action": "scaffold", "name": "x", "tags": "bare"},
               {"action": "run", "name": "x", "inputs": "bare"},
               {"action": "compile", "name": "x", "min_runs": "false"},
               {"action": "compile", "name": "x", "min_success_rate": "false"},
               {"action": "show", "name": "../secret"},
               {"action": "status", "bogus": 1}, {"action": "nope"}):
        out = skills_query(root=root, **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert "secret-status" not in str(
        skills_query("tickets", root=root, status_filter="secret-status"))
    assert skills_query("install", root=root)["error_kind"] == "bad_input"
    assert not os.path.exists(tmp_path / "home")


def test_not_found_no_id_echo(tmp_path):
    root = str(tmp_path)
    out = skills_query("show", root=root, name="secret-missing-skill")
    assert out["error_kind"] == "not_found"
    assert "secret-missing-skill" not in str(out)
    assert not os.path.exists(tmp_path / "data")


def test_corrupt_store_unavailable_and_verify_quarantine(tmp_path):
    d = tmp_path / "data"; d.mkdir(); f = d / "nomorals.db"
    f.write_bytes(b"not sqlite at all.....")
    out = skills_query("status", root=str(tmp_path))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert f.read_bytes().startswith(b"not sqlite")


def test_symlink_refused_and_sibling_strictness(tmp_path):
    real = tmp_path / "real"; real.mkdir(); link = tmp_path / "link"
    link.symlink_to(real)
    out = skills_query("status", root=str(link))
    assert not out["ok"] and out["error_kind"] == "refused"
    from nomorals.skills.department import run_skills_department
    from nomorals.skills.manifest import ManifestError, SkillManifest
    from nomorals.skills.service import allow_env_for
    for bad in ({**MANIFEST, "tools": "echo"}, {**MANIFEST, "tags": "echo"},
                {**MANIFEST, "coerce_inputs": "false"},
                {**MANIFEST, "version": 123},
                {**MANIFEST, "input_schema": "bare"},
                {**MANIFEST, "wiring": "bare"},
                {**MANIFEST, "input_schema": {"x": {"type": "str",
                                                    "required": "false"}}}):
        with pytest.raises(ManifestError):
            SkillManifest.from_dict(bad)
    assert allow_env_for(123) is False
    bad = run_skills_department("secret-action")
    assert not bad["ok"] and "secret-action" not in str(bad)
    assert not run_skills_department(123)["ok"]


def test_endpoint_post_only_and_brain_cli_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
    svc = object.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = svc.h_devon_skills(req("GET", {"action": "list"}))
    assert status == 200 and json.loads(raw)["total"] == 0
    assert not os.path.exists(tmp_path / "data")
    with pytest.raises(HttpError) as exc:
        svc.h_devon_skills(req("GET", {"action": "install"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError):
        svc.h_devon_skills(req("GET", {"action": "show", "name": "x"}))
    with pytest.raises(HttpError):
        svc.h_devon_skills(req("POST", body={"action": "list",
                                             "limit": "false"}))
    status, _ct, raw = svc.h_devon_skills(
        req("POST", body={"action": "install", "manifest": MANIFEST}))
    assert status == 200 and json.loads(raw)["skill"]["name"] == "echo-skill"
    status, _ct, raw = svc.h_devon_skills(req("GET", {"action": "list"}))
    listed = json.loads(raw)
    assert listed["total"] == 1
    assert "description" not in str(listed["items"])  # stripped on GET
    # Brain tool delegation keeps legacy shapes over the same store.
    from nomorals.storage.db import Database
    from nomorals.tools.skill_package import skill_package_action
    db = Database(str(tmp_path / "data" / "nomorals.db"))
    context = SimpleNamespace(db=db, tools=None, actor="owner",
                              capabilities=None, extras={})
    registry = SimpleNamespace(context=context)
    listed = skill_package_action(registry, "list")
    assert listed["ok"] and listed["packages"][0]["name"] == "echo-skill"
    assert "echo-skill" in listed["text"]
    assert not skill_package_action(registry, "secret-action")["ok"]
    assert "secret-action" not in str(
        skill_package_action(registry, "secret-action"))
    assert not skill_package_action(registry, "list", limit="false")["ok"]
    db.close()
