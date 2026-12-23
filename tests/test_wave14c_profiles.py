"""Wave 14C profiles: store recovery/memory, update/search/bulk, tools."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

import nomorals.profiles
import nomorals.profiles.department
import nomorals.profiles.service
import nomorals.profiles.store
import nomorals.profiles.tools
from nomorals.profiles import ProfileService
from nomorals.profiles.store import Profile, ProfileStore, ProfileStoreError
from nomorals.profiles.tools import run_profiles_tool


def _service(tmp_path):
    from nomorals.storage.db import Database

    db = Database(":memory:")
    db.migrate()
    return ProfileService(context=SimpleNamespace(
        settings=SimpleNamespace(home_path=tmp_path), db=db))


def test_memory_store_persists():
    store = ProfileStore(":memory:")
    store.put(Profile(id="custom:focus", name="Focus", kind="custom",
                      provider="test-provider"))
    assert store.get("custom:focus").provider == "test-provider"
    assert store.delete("custom:focus")
    assert store.get("custom:focus") is None


def test_store_corrupt_recovers_and_quarantines(tmp_path):
    path = tmp_path / "profiles.json"
    store = ProfileStore(path)
    store.put(Profile(id="custom:focus", name="Focus", kind="custom"))
    path.write_text("{corrupt", encoding="utf-8")
    recovered = ProfileStore(path)
    assert recovered.get("custom:focus") is not None
    assert recovered.recovered_from_backup
    path.write_text("{corrupt", encoding="utf-8")
    (tmp_path / "profiles.json.bak").write_text("{x", encoding="utf-8")
    broken = ProfileStore(path)
    assert broken.get("owner") is not None  # built-ins survive
    with pytest.raises(ProfileStoreError):
        broken.put(Profile(id="custom:x", name="X", kind="custom"))


def test_store_validation_and_import_export(tmp_path):
    store = ProfileStore(tmp_path / "p.json")
    with pytest.raises(ValueError):
        store.put(Profile(id="custom:x", name=" ", kind="custom"))
    with pytest.raises(ValueError):
        store.put(Profile(id="custom:x", name="X", kind="custom",
                          locale="not a locale!"))
    prof = store.put(Profile(
        id="custom:x", name="X", kind="custom", provider="Alpha",
        fallback_chain=["beta", "BETA", "alpha", "gamma"]))
    assert prof.provider == "alpha"
    assert prof.fallback_chain == ["beta", "gamma"]
    rows = store.export_rows()
    other = ProfileStore(tmp_path / "other.json")
    result = other.import_rows(rows)
    assert "custom:x" in result["added"]
    again = other.import_rows(rows)
    assert again["skipped"] and not again["errors"]
    assert other.search("alpha")
    assert other.doctor()["ok"]


def test_service_update_search_switch_many(tmp_path):
    service = _service(tmp_path)
    edited = service.update_profile(
        "owner", provider="test-provider", verbosity="terse",
        locale="en_GB", timezone="Europe/London")
    assert edited.provider == "test-provider"
    cleared = service.update_profile("owner", provider="")
    assert cleared.provider == ""  # back to global chain
    created = service.create_profile("Focus Mode")
    service.update_profile(created.id, name="Deep Focus")
    assert service.search("deep focus")
    assert service.resolve("bad id!").id == "owner"  # fail-open
    many = service.switch_many(
        [{"chat_key": f"c{i}", "profile_id": created.id}
         for i in range(4)]
        + [{"chat_key": "bad", "profile_id": "nope"}])
    assert len(many["switched"]) == 4 and len(many["errors"]) == 1
    assert service.active_profile_id("c2") == created.id
    assert service.status()["ok"]
    with pytest.raises(KeyError):
        service.update_profile("custom:missing", provider="x")


def test_service_unicode_name(tmp_path):
    service = _service(tmp_path)
    created = service.create_profile("日本語モード")
    assert created.id.startswith("custom:")
    assert service.get_profile(created.id).name == "日本語モード"


def test_tools_and_department(tmp_path):
    home = str(tmp_path)
    created = run_profiles_tool("create", home=home, name="Focus")
    assert created["ok"]
    pid = created["profile"]["id"]
    updated = run_profiles_tool("update", home=home, profile_id=pid,
                                provider="test-provider")
    assert updated["profile"]["provider"] == "test-provider"
    assert run_profiles_tool("search", home=home,
                             query="test-provider")["count"] == 1
    assert run_profiles_tool("bogus", home=home)["ok"] is False
    dept = nomorals.profiles.department
    assert dept.tool_spec()["name"] == "profiles_department"
    assert dept.qa_self_check()["ok"]
    assert dept.self_proof()["ok"]
    assert json.dumps(dept.health(), default=str)
