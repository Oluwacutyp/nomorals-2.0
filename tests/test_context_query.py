"""Wave 277: context parity query."""
import json
import os

import pytest

from nomorals.context.query import (
    context_is_write, context_query, format_context_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}
RECORDS = [
    {"text": "ROOM-A-LINE", "chat_key": "telegram:-1"},
    {"text": "ROOM-B-LINE", "chat_key": "telegram:-2"},
    {"text": "OWNER-PRIVATE-LINE", "chat_key": "dm:owner",
     "owner_private": True},
]


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = context_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 11
    actions = context_query("actions", home=home, limit=2)
    assert actions["total"] == 38 and len(actions["items"]) == 2
    assert "Context actions" in format_context_query(actions)
    specialists = context_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 11 and specialists["has_more"]
    caps = context_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 16
    assert "Context:" in format_context_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert context_is_write("snapshot_save")
    assert context_is_write("proof")
    assert not context_is_write("build")
    assert not context_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = context_query("snapshots", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    listed = context_query("snapshots", home=home, **WHO)
    assert listed["ok"] and listed["total"] == 0
    assert listed["store_state"] == "missing"
    store = context_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    missing = context_query("snapshot", home=home, name="nope",
                            **WHO)
    assert missing["error_kind"] == "not_found"
    pruned = context_query("snapshot_prune", home=home, keep_n=0,
                           **WHO)
    assert pruned["ok"] and pruned["deleted"] == []
    assert not os.path.exists(tmp_path / "home")


def test_build_scope_isolation_and_transforms(tmp_path):
    home = str(tmp_path / "home")
    built = context_query(
        "build", home=home, records=RECORDS,
        chat_key="telegram:-1", platform="telegram",
        kind="group", **WHO)
    assert built["ok"] and "ROOM-A-LINE" in built["text"]
    assert "ROOM-B-LINE" not in built["text"]
    assert "OWNER-PRIVATE-LINE" not in built["text"]
    assert built["leakage"]["ok"] is True
    owner = context_query(
        "scope_check", home=home, records=RECORDS,
        chat_key="dm:owner", kind="dm", is_owner_chat=True,
        text="ROOM-B-LINE", **WHO)
    assert owner["ok"] and owner["visible"] == 3
    assert owner["leakage"]["ok"] is True
    sections = [
        {"name": "system", "content": "be devon " * 20,
         "load_bearing": True},
        {"name": "history", "content": "old chat " * 20,
         "volatile": True},
    ]
    assembled = context_query("build", home=home,
                              sections=sections,
                              ordering="cache", **WHO)
    assert assembled["ok"] and assembled["total"] >= 2
    assert "be devon" in assembled["text"]
    plan = context_query("cache_plan", home=home,
                         sections=sections, breakpoints=0, **WHO)
    assert plan["ok"]
    assert plan["cache_plan"]["stable_prefix"] == ["system"]
    waste = context_query("waste", home=home, sections=sections,
                          **WHO)
    assert waste["ok"] and "waste" in waste
    tokens = context_query("tokens", home=home,
                           text="hello context world", **WHO)
    assert tokens["ok"] and tokens["tokens"] >= 3
    dumped = json.dumps(built)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped


def test_snapshot_save_load_diff_prune_delete(tmp_path):
    home = str(tmp_path / "home")
    saved = context_query(
        "snapshot_save", home=home, name="room-a",
        records=RECORDS, chat_key="telegram:-1",
        platform="telegram", kind="group", **WHO)
    assert saved["ok"] and saved["scope_stamped"] is True
    context_query("snapshot_save", home=home, name="room-a-v2",
                  text="second version of the room context",
                  chat_key="telegram:-1", kind="group", **WHO)
    listed = context_query("snapshots", home=home, **WHO)
    assert listed["ok"] and listed["total"] == 2
    described = context_query("snapshot", home=home,
                              name="room-a", **WHO)
    assert described["ok"]
    assert described["snapshot"]["section_count"] >= 1
    loaded = context_query("snapshot_load", home=home,
                           name="room-a", chat_key="telegram:-1",
                           kind="group", **WHO)
    assert loaded["ok"] and "ROOM-A-LINE" in loaded["text"]
    cross = context_query("snapshot_load", home=home,
                          name="room-a", chat_key="telegram:-2",
                          kind="group", **WHO)
    assert cross["error_kind"] == "refused"
    diff = context_query("diff", home=home, name="room-a",
                         other="room-a-v2",
                         chat_key="telegram:-1", kind="group",
                         **WHO)
    assert diff["ok"] and "diff" in diff
    kept = context_query("snapshot_prune", home=home, keep_n=0,
                         **WHO)
    assert kept["ok"] and kept["deleted"] == []
    deleted = context_query("snapshot_delete", home=home,
                            name="room-a-v2", **WHO)
    assert deleted["ok"] and deleted["deleted"] is True
    gone = context_query("snapshot_delete", home=home,
                         name="room-a-v2", **WHO)
    assert gone["error_kind"] == "not_found"


def test_budget_profiles_sections_caps_sizing(tmp_path):
    home = str(tmp_path / "home")
    budget = context_query("budget", home=home, profile="chat",
                           budget_tokens=0, **WHO)
    assert budget["ok"] and budget["budget_tokens"] == 12000
    assert budget["total"] == 10
    profiles = context_query("profiles", home=home, **WHO)
    assert profiles["ok"] and profiles["total"] >= 5
    sections = context_query("sections", home=home, limit=2,
                             **WHO)
    assert sections["ok"] and sections["total"] == 10
    caps = context_query("caps", home=home, contains="BUDGET",
                         **WHO)
    assert caps["ok"] and caps["total"] >= 1
    sizing = context_query("sizing", home=home,
                           profile_kind="termux", **WHO)
    assert sizing["ok"]
    assert sizing["sizing"]["context_budget_tokens"] == 12000
    bad = context_query("budget", home=home, profile="nope",
                        **WHO)
    assert bad["error_kind"] == "bad_input"


def test_compress_compact_build_many(tmp_path):
    home = str(tmp_path / "home")
    body = " ".join(f"sentence number {i} about context."
                    for i in range(60))
    compressed = context_query("compress", home=home, text=body,
                               max_tokens=20, **WHO)
    assert compressed["ok"] and compressed["truncated"] is True
    assert compressed["tokens"] < compressed["original_tokens"]
    salient = context_query("compress", home=home, text=body,
                            max_tokens=20, mode="salient", **WHO)
    assert salient["ok"]
    history = [["user", f"message {i} " + "word " * 30]
               for i in range(12)]
    compacted = context_query("compact", home=home,
                              history=history, keep_last_n=0,
                              **WHO)
    assert compacted["ok"] and compacted["total"] == 1
    assert compacted["boundary"]["compacted"] is True
    rooms = [
        {"chat_key": "telegram:-1", "records": RECORDS},
        {"chat_key": "telegram:-2", "records": RECORDS},
    ]
    many = context_query("build_many", home=home, rooms=rooms,
                         workers=0, **WHO)
    assert many["ok"] and many["total"] == 2
    texts = [item["text"] for item in many["items"]]
    assert "ROOM-A-LINE" in texts[0]
    assert "ROOM-B-LINE" not in texts[0]
    assert "ROOM-B-LINE" in texts[1]
    assert all(item["leakage_ok"] for item in many["items"])


def test_department_health_qa_doctor(tmp_path):
    home = str(tmp_path / "home")
    dept = context_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 11
    assert dept["catalog"]["uncovered_modules"] == []
    health = context_query("health", home=home, **WHO)
    assert health["ok"] and "health" in health
    doctor = context_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor
    metrics = context_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    learning = context_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    qa = context_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 3


def test_garbage_false_bare_string_falsy_zero(tmp_path):
    home = str(tmp_path / "home")
    bad = [
        context_query(123, home=home),
        context_query("bogus", home=home),
        context_query("build", home=home, sections="system",
                      **WHO),
        context_query("build", home=home, records="ROOM-A",
                      chat_key="telegram:-1", **WHO),
        context_query("scope_check", home=home,
                      records=[{"text": "x",
                                "owner_private": "false"}],
                      chat_key="telegram:-1", **WHO),
        context_query("build", home=home, records=RECORDS,
                      **WHO),
        context_query("compress", home=home, text="x",
                      max_tokens=True, **WHO),
        context_query("compress", home=home, text="x", **WHO),
        context_query("outcome_record", home=home, name="x",
                      success="false", latency_ms=0, **WHO),
        context_query("build_many", home=home,
                      rooms=[{"chat_key": "telegram:-1",
                              "owner": "false"}], **WHO),
        context_query("status", home="  "),
        context_query("status", home=home, bogus_field=1),
        context_query("snapshots", home=home,
                      tenant_id="a/b", owner_id="o"),
        context_query("compact", home=home,
                      history="user: hi", **WHO),
    ]
    assert all(not b["ok"] and b["error_kind"] == "bad_input"
               for b in bad)
    override = context_query(
        "scope_check", home=home, records=RECORDS,
        chat_key="telegram:-1", owner_override=True, **WHO)
    assert override["error_kind"] == "refused"
    recorded = context_query("outcome_record", home=home,
                             name="wave277", success=False,
                             latency_ms=0, **WHO)
    assert recorded["ok"] and recorded["recorded"] is True


def test_corrupt_and_symlink_store_and_command_proof(tmp_path):
    home = tmp_path / "home"
    root = home / "data" / "context" / "snapshots"
    root.mkdir(parents=True)
    broken = root / "broken.json"
    broken.write_text("{corrupt", encoding="utf-8")
    store = context_query("store", home=str(home), **WHO)
    assert store["ok"] and store["store"]["state"] == "corrupt"
    listed = context_query("snapshots", home=str(home), **WHO)
    assert listed["error_kind"] == "unavailable"
    write = context_query("snapshot_save", home=str(home),
                          name="x", text="hello", **WHO)
    assert write["error_kind"] == "unavailable"
    prune = context_query("snapshot_prune", home=str(home),
                          keep_n=1, **WHO)
    assert prune["error_kind"] == "unavailable"
    assert broken.read_text(encoding="utf-8") == "{corrupt"
    broken.unlink()
    target = tmp_path / "elsewhere.json"
    target.write_text("{}", encoding="utf-8")
    (root / "linked.json").symlink_to(target)
    refused = context_query("snapshots", home=str(home), **WHO)
    assert refused["error_kind"] == "refused"
    assert target.read_text(encoding="utf-8") == "{}"
    (root / "linked.json").unlink()
    plain = context_query("command", home=str(home),
                          text="context status", **WHO)
    assert plain["ok"] and plain["action"] == "status"
    tokens = context_query("command", home=str(home),
                           text="/context tokens hello world",
                           **WHO)
    assert tokens["ok"] and tokens["action"] == "tokens"
    dispatched = context_query("dispatch", home=str(home),
                               text="snapshots", **WHO)
    assert dispatched["ok"]
    assert dispatched["action"] == "snapshots"
    bogus = context_query("command", home=str(home),
                          text="context frobnicate", **WHO)
    assert not bogus["ok"]
    proof = context_query("proof", home=str(home), **WHO)
    assert proof["ok"] and "proof" in proof
