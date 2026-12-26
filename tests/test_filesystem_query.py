"""Wave 152: filesystem parity composition."""
import hashlib
from types import SimpleNamespace

from nomorals.tools.filesystem import (
    FILESYSTEM_QUERY_ACTIONS,
    filesystem_query,
    format_filesystem_query,
)


def _ctx(tmp_path):
    return SimpleNamespace(settings=SimpleNamespace(
        workspace_dir=str(tmp_path / "ws")))


def _seed(ctx, n=5):
    for i in range(n):
        out = filesystem_query(
            "write", path=f"f{i}.txt",
            content=f"needle {i}\nplain\n", context=ctx)
        assert out["ok"], out


def test_home_list_glob_search_paged_no_repeat(tmp_path):
    ctx = _ctx(tmp_path)
    home = filesystem_query("home", limit=4, context=ctx)
    home2 = filesystem_query("home", limit=4, offset=4, context=ctx)
    assert home["ok"] and home["has_more"]
    assert home["total"] == 13
    assert not {r["name"] for r in home["catalogue"]} & \
        {r["name"] for r in home2["catalogue"]}
    assert "delete" in FILESYSTEM_QUERY_ACTIONS
    assert "write" in home["writes"]
    assert "read" in home["post_only"]
    assert home["caps"]["max_read_bytes"] == 0  # 0 = unlimited
    assert "biometric" in home["delete_gate"]
    assert home["workspace"].endswith("ws")
    _seed(ctx)
    page1 = filesystem_query("list", limit=2, context=ctx)
    page2 = filesystem_query("list", limit=2, offset=2, context=ctx)
    page3 = filesystem_query("list", limit=2, offset=4, context=ctx)
    seen = [e["path"] for e in page1["entries"]
            + page2["entries"] + page3["entries"]]
    assert page1["total"] == 5 and page1["has_more"]
    assert not page3["has_more"] and len(seen) == len(set(seen)) == 5
    glob1 = filesystem_query("glob", pattern="f*.txt", limit=3,
                             context=ctx)
    glob2 = filesystem_query("glob", pattern="f*.txt", limit=3,
                             offset=3, context=ctx)
    assert glob1["total"] == 5
    assert not set(glob1["matches"]) & set(glob2["matches"])
    hit1 = filesystem_query("search", pattern="needle", limit=2,
                            context=ctx)
    hit2 = filesystem_query("search", pattern="needle", limit=2,
                            offset=2, context=ctx)
    keys = {(m["file"], m["line"])
            for m in hit1["matches"] + hit2["matches"]}
    assert hit1["has_more"] and len(keys) == 4
    # Probe stops at the page edge; the organ count is partial
    # and says so via truncated.
    assert hit1["truncated"] and hit1["files_searched"] <= 5
    full = filesystem_query("search", pattern="needle", limit=20,
                            context=ctx)
    assert full["total"] == 5 and full["files_searched"] == 5
    assert not full["has_more"]
    status = filesystem_query("status", limit=2, context=ctx)
    assert status["ok"] and status["files"] == 5
    assert status["total"] == 5 and status["has_more"]


def test_validation_before_any_fs_touch(tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("not a dir", encoding="utf-8")
    ctx = SimpleNamespace(settings=SimpleNamespace(
        workspace_dir=str(blocker / "ws")))
    for kwargs in ({"action": "nope"},
                   {"action": "list", "limit": True},
                   {"action": "list", "limit": 0},
                   {"action": "list", "offset": -1},
                   {"action": "read_range", "path": "a.txt",
                    "byte_offset": -1},
                   {"action": "read_range", "path": "a.txt",
                    "start_line": 0},
                   {"action": "read"},
                   {"action": "write", "path": "a.txt"},
                   {"action": "copy", "source": "a.txt"},
                   {"action": "move", "destination": "b.txt"},
                   {"action": "search"},
                   {"action": "glob"},
                   {"action": "hash", "path": "a.txt",
                    "algorithm": "crc32"},
                   {"action": "list", "recursive": "yes"},
                   {"action": "search", "pattern": "(",
                    "regex": True},
                   {"action": "write", "path": "a.txt",
                    "content": 42}):
        out = filesystem_query(context=ctx, **kwargs)
        assert not out["ok"] and out["error_kind"] == "bad_input", \
            kwargs
    # Home is a pure catalogue: names the root, creates nothing.
    home = filesystem_query("home", context=ctx)
    assert home["ok"] and home["workspace"].endswith("ws")
    assert not (blocker / "ws").exists()


def test_workspace_escape_refused(tmp_path):
    ctx = _ctx(tmp_path)
    _seed(ctx, n=1)
    (tmp_path / "secret.txt").write_text("outside", encoding="utf-8")
    for kwargs in ({"action": "read", "path": "../secret.txt"},
                   {"action": "info", "path": "../secret.txt"},
                   {"action": "list", "path": "../"},
                   {"action": "write", "path": "../evil.txt",
                    "content": "x"},
                   {"action": "move", "source": "f0.txt",
                    "destination": "../evil.txt"},
                   {"action": "search", "pattern": "outside",
                    "path": "../"}):
        out = filesystem_query(context=ctx, **kwargs)
        assert not out["ok"] and out["error_kind"] == "refused", \
            kwargs
    assert not (tmp_path / "evil.txt").exists()
    assert (tmp_path / "ws" / "f0.txt").exists()


def test_not_found_vs_bad_input_vs_refused(tmp_path):
    ctx = _ctx(tmp_path)
    _seed(ctx, n=2)
    for kwargs in ({"action": "info", "path": "ghost.txt"},
                   {"action": "read", "path": "ghost.txt"},
                   {"action": "hash", "path": "ghost.txt"},
                   {"action": "search", "pattern": "x",
                    "path": "ghost-dir"},
                   {"action": "copy", "source": "ghost.txt",
                    "destination": "b.txt"}):
        out = filesystem_query(context=ctx, **kwargs)
        assert not out["ok"] and out["error_kind"] == "not_found", \
            kwargs
    read_dir = filesystem_query("read", path=".", context=ctx)
    assert not read_dir["ok"]
    assert read_dir["error_kind"] == "bad_input"
    clobber = filesystem_query("move", source="f0.txt",
                               destination="f1.txt", context=ctx)
    assert not clobber["ok"] and clobber["error_kind"] == "refused"
    assert (tmp_path / "ws" / "f0.txt").exists()
    assert (tmp_path / "ws" / "f1.txt").exists()


def test_write_read_hash_copy_move_mkdir_roundtrip(tmp_path):
    ctx = _ctx(tmp_path)
    made = filesystem_query("mkdir", path="notes/deep", context=ctx)
    assert made["ok"] and made["created"]
    again = filesystem_query("mkdir", path="notes/deep", context=ctx)
    assert again["ok"] and not again["created"]
    wrote = filesystem_query("write", path="notes/deep/a.txt",
                             content="alpha\nbeta\n", context=ctx)
    assert wrote["ok"] and wrote["bytes"] == 11
    read = filesystem_query("read", path="notes/deep/a.txt",
                            context=ctx)
    assert read["ok"] and read["content"] == "alpha\nbeta\n"
    ranged = filesystem_query("read_range", path="notes/deep/a.txt",
                              byte_offset=6, length=4, context=ctx)
    assert ranged["ok"] and ranged["content"] == "beta"
    assert ranged["total_bytes"] == 11
    lines = filesystem_query("read_range", path="notes/deep/a.txt",
                             start_line=2, line_count=1, context=ctx)
    assert lines["ok"] and lines["content"] == "beta"
    hashed = filesystem_query("hash", path="notes/deep/a.txt",
                              context=ctx)
    assert hashed["ok"] and hashed["algorithm"] == "sha256"
    assert hashed["hexdigest"] == hashlib.sha256(
        b"alpha\nbeta\n").hexdigest()
    info = filesystem_query("info", path="notes/deep/a.txt",
                            context=ctx)
    assert info["ok"] and not info["is_dir"] and info["is_text"]
    copied = filesystem_query("copy", source="notes/deep/a.txt",
                              destination="b.txt", context=ctx)
    assert copied["ok"] and copied["bytes"] == 11
    moved = filesystem_query("move", source="b.txt",
                             destination="c.txt", context=ctx)
    assert moved["ok"] and moved["moved"]
    assert (tmp_path / "ws" / "c.txt").exists()
    assert not (tmp_path / "ws" / "b.txt").exists()


def test_delete_refused_confirm_gate_file_survives(tmp_path):
    ctx = _ctx(tmp_path)
    _seed(ctx, n=1)
    out = filesystem_query("delete", path="f0.txt", context=ctx)
    assert not out["ok"] and out["error_kind"] == "refused"
    assert out["confirm"] == "biometric" and not out["deleted"]
    assert "biometric" in out["error"]
    assert (tmp_path / "ws" / "f0.txt").exists()
    # Even a missing path is refused, never probed or deleted.
    ghost = filesystem_query("delete", path="ghost.txt", context=ctx)
    assert not ghost["ok"] and ghost["error_kind"] == "refused"


def test_format_plain_words(tmp_path):
    ctx = _ctx(tmp_path)
    _seed(ctx, n=2)
    home = format_filesystem_query(
        filesystem_query("home", limit=3, context=ctx))
    assert "Files — workspace" in home and "status:" in home
    status = format_filesystem_query(
        filesystem_query("status", context=ctx))
    assert "2 file(s)" in status and "f0.txt" in status
    listed = format_filesystem_query(
        filesystem_query("list", context=ctx))
    assert "• f0.txt" in listed
    found = format_filesystem_query(filesystem_query(
        "search", pattern="needle", context=ctx))
    assert "f0.txt:1" in found
    wrote = format_filesystem_query(filesystem_query(
        "write", path="new.txt", content="hi", context=ctx))
    assert wrote.startswith("Wrote") and "new.txt" in wrote
    hashed = format_filesystem_query(
        filesystem_query("hash", path="new.txt", context=ctx))
    assert "sha256" in hashed
    refused = format_filesystem_query(
        filesystem_query("delete", path="new.txt", context=ctx))
    assert refused.startswith("Files:") and "biometric" in refused
