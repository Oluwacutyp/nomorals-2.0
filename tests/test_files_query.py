"""Wave 276: files parity query."""
import json
import os

import pytest

from nomorals.files.query import (
    files_is_write, files_query, format_files_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    yield


def _download(tmp_path, name="note.txt", body="hello files"):
    intake = tmp_path / "home" / "data" / "downloads"
    intake.mkdir(parents=True, exist_ok=True)
    path = intake / name
    path.write_text(body, encoding="utf-8")
    return path


def test_status_and_catalog_absent_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    out = files_query("status", home=home)
    assert out["ok"] and out["stats"]["store_state"] == "missing"
    assert out["stats"]["specialists"] >= 9
    actions = files_query("actions", home=home, limit=2)
    assert actions["total"] == 37 and len(actions["items"]) == 2
    assert "Files actions" in format_files_query(actions)
    specialists = files_query("specialists", home=home, limit=2)
    assert specialists["total"] >= 9 and specialists["has_more"]
    caps = files_query("capabilities", home=home, limit=2)
    assert caps["total"] >= 9
    assert "Files:" in format_files_query(out)
    assert not os.path.exists(tmp_path / "home")
    assert files_is_write("shelve") and files_is_write("proof")
    assert not files_is_write("list")
    assert not files_is_write(123)


def test_missing_store_reads_empty_create_nothing(tmp_path):
    home = str(tmp_path / "home")
    unscoped = files_query("list", home=home)
    assert not unscoped["ok"] and "tenant_id" in unscoped["error"]
    listed = files_query("list", home=home, **WHO)
    assert listed["ok"] and listed["total"] == 0
    assert listed["store_state"] == "missing"
    store = files_query("store", home=home, **WHO)
    assert store["store"]["state"] == "missing"
    found = files_query("search", home=home, query="note", **WHO)
    assert found["ok"] and found["total"] == 0
    missing = files_query("info", home=home,
                          ref="downloads:nope.txt", **WHO)
    assert missing["error_kind"] == "not_found"
    assert not os.path.exists(tmp_path / "home")


def test_shelve_list_search_info_pack_roundtrip(tmp_path):
    home = str(tmp_path / "home")
    _download(tmp_path)
    _download(tmp_path, "other.txt", "hello files")
    shelved = files_query("shelve", home=home,
                          ref="downloads:note.txt", **WHO)
    assert shelved["ok"] and shelved["file"]["title"] == "note.txt"
    files_query("shelve", home=home, ref="downloads:other.txt",
                **WHO)
    shelves = files_query("shelves", home=home, **WHO)
    assert shelves["ok"] and shelves["total"] >= 1
    listed = files_query("list", home=home,
                         shelf="files-documents", limit=1, **WHO)
    assert listed["total"] == 2 and listed["has_more"]
    info = files_query("info", home=home,
                       ref="files:files-documents/note.txt", **WHO)
    assert info["ok"] and info["file"]["kind"] == "document"
    found = files_query("search", home=home, query="note",
                        workers=0, **WHO)
    assert found["ok"] and found["total"] == 1
    assert found["source"] == "in-memory-scan"
    exhibit = files_query("exhibit", home=home, **WHO)
    assert exhibit["ok"] and exhibit["total"] == 2
    packed = files_query(
        "pack", home=home,
        refs=["files:files-documents/note.txt"],
        title="wave276", **WHO)
    assert packed["ok"] and packed["pack"]["files"]
    dumped = json.dumps(listed)
    assert "tenant-secret" not in dumped
    assert "alice-secret" not in dumped
    assert str(tmp_path / "home") not in dumped


def test_index_dedupe_verify_unshelve(tmp_path):
    home = str(tmp_path / "home")
    _download(tmp_path, "a.txt", "same bytes")
    _download(tmp_path, "b.txt", "same bytes")
    files_query("shelve", home=home, ref="downloads:a.txt", **WHO)
    files_query("shelve", home=home, ref="downloads:b.txt", **WHO)
    indexed = files_query("index", home=home, workers=0, **WHO)
    assert indexed["ok"] and indexed["indexed"] == 2
    assert indexed["persisted"] is True
    dupes = files_query("dedupe", home=home, **WHO)
    assert dupes["ok"]
    assert dupes["duplicates"]["group_count"] == 1
    verdict = files_query("verify", home=home, **WHO)
    assert verdict["ok"] and verdict["verified"] is True
    moved = files_query(
        "unshelve", home=home,
        ref="files:files-documents/a.txt", **WHO)
    assert moved["ok"]
    assert (tmp_path / "home" / "data" / "downloads"
            / "a.txt").is_file()


def test_kinds_register_unregister_honest(tmp_path):
    home = str(tmp_path / "home")
    kinds = files_query("kinds", home=home, limit=2, **WHO)
    assert kinds["ok"] and kinds["total"] >= 8
    made = files_query("kind_register", home=home,
                       kind="wave276-kind", shelf="files-wave276",
                       extensions=[".w276"], **WHO)
    assert made["ok"] and made["persisted"] is False
    found = files_query("kinds", home=home,
                        contains="wave276", **WHO)
    assert found["total"] == 1
    removed = files_query("kind_unregister", home=home,
                          kind="wave276-kind", **WHO)
    assert removed["ok"] and removed["removed"] is True
    kept = files_query("kind_unregister", home=home,
                       kind="wave276-kind", **WHO)
    assert kept["ok"] and kept["removed"] is False


def test_department_health_qa_doctor(tmp_path):
    home = str(tmp_path / "home")
    dept = files_query("department", home=home, limit=2, **WHO)
    assert dept["ok"] and dept["total"] >= 9
    health = files_query("health", home=home, **WHO)
    assert health["ok"] and "health" in health
    doctor = files_query("doctor", home=home, **WHO)
    assert doctor["ok"] and "doctor" in doctor
    metrics = files_query("metrics", home=home, **WHO)
    assert metrics["ok"] and "metrics" in metrics
    learning = files_query("learning", home=home, **WHO)
    assert learning["ok"] and "learning" in learning
    qa = files_query("qa", home=home, limit=2, **WHO)
    assert qa["ok"] and qa["total"] >= 3


def test_garbage_false_bare_string_falsy_zero(tmp_path):
    home = str(tmp_path / "home")
    bad = [
        files_query(123, home=home),
        files_query("bogus", home=home),
        files_query("info", home=home, ref=123, **WHO),
        files_query("pack", home=home, refs="note.txt", **WHO),
        files_query("kind_register", home=home, kind="x",
                    shelf="files-x", extensions=".x", **WHO),
        files_query("search", home=home, query="x",
                    workers=True, **WHO),
        files_query("search", home=home, query="x",
                    workers=-1, **WHO),
        files_query("outcome_record", home=home, name="x",
                    success="false", latency_ms=0, **WHO),
        files_query("list", home=home, shelf="../escape", **WHO),
        files_query("status", home="  "),
        files_query("status", home=home, bogus_field=1),
        files_query("list", home=home, tenant_id="a/b",
                    owner_id="o"),
        files_query("send", home=home, ref="downloads:x.txt",
                    platform="telegram", **WHO),
    ]
    assert all(not b["ok"] and b["error_kind"] == "bad_input"
               for b in bad)
    recorded = files_query("outcome_record", home=home,
                           name="wave276", success=False,
                           latency_ms=0, **WHO)
    assert recorded["ok"] and recorded["recorded"] is True
    # Send without a live tool caller is refused, never faked.
    _download(tmp_path, "sendme.txt")
    refused = files_query("send", home=home,
                          ref="downloads:sendme.txt",
                          platform="telegram", chat_id="1", **WHO)
    assert refused["error_kind"] == "refused"


def test_corrupt_and_symlink_index_never_emptied(tmp_path):
    home = tmp_path / "home"
    root = home / "data" / "files"
    (root / "files-documents").mkdir(parents=True)
    (root / "files-documents" / "note.txt").write_text(
        "hi", encoding="utf-8")
    index = root / ".files-index.json"
    index.write_text("{corrupt", encoding="utf-8")
    store = files_query("store", home=str(home), **WHO)
    assert store["ok"] and store["store"]["state"] == "corrupt"
    listed = files_query("list", home=str(home), **WHO)
    assert listed["error_kind"] == "unavailable"
    write = files_query("index", home=str(home), **WHO)
    assert write["error_kind"] == "unavailable"
    assert index.read_text(encoding="utf-8") == "{corrupt"
    index.unlink()
    target = tmp_path / "elsewhere.json"
    target.write_text("{}", encoding="utf-8")
    index.symlink_to(target)
    refused = files_query("list", home=str(home), **WHO)
    assert refused["error_kind"] == "refused"
    assert target.read_text(encoding="utf-8") == "{}"


def test_command_dispatch_and_proof(tmp_path):
    home = str(tmp_path / "home")
    plain = files_query("command", home=home,
                        text="files status", **WHO)
    assert plain["ok"] and plain["action"] == "status"
    search = files_query("command", home=home,
                         text="/files search note", **WHO)
    assert search["ok"] and search["action"] == "search"
    dispatched = files_query("dispatch", home=home,
                             text="shelves", **WHO)
    assert dispatched["ok"] and dispatched["action"] == "shelves"
    bogus = files_query("command", home=home,
                        text="files frobnicate", **WHO)
    assert not bogus["ok"]
    proof = files_query("proof", home=home, **WHO)
    assert proof["ok"] and "proof" in proof
