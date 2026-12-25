"""Wave 121: archive_query composition over the Archivist engine."""
from __future__ import annotations

import zipfile
from pathlib import Path
from types import SimpleNamespace

from nomorals.core.errors import ToolError
from nomorals.tools.archive import archive_query, format_archive_query


def _ctx(tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(
        settings=SimpleNamespace(workspace_dir=str(tmp_path)))


def _tree(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir(parents=True, exist_ok=True)
    (tmp_path / "a.txt").write_text("alpha")
    (tmp_path / "sub" / "b.txt").write_text("beta!")
    (tmp_path / "c.txt").write_text("gamma")


def _boom(context):
    raise AssertionError("engine built before validation")


def test_create_inspect_list_paged_no_extract(tmp_path):
    _tree(tmp_path)
    ctx = _ctx(tmp_path)
    out = archive_query("create", sources=["a.txt", "sub", "c.txt"],
                        name="bundle", context=ctx)
    assert out["ok"] and out["format"] == "zip"
    assert out["entries"] == 3 and "Archivist" in out["source"]
    assert "Created bundle.zip" in format_archive_query(out)
    info = archive_query("inspect", path="archives/bundle.zip",
                         context=ctx)
    assert info["ok"] and info["entries"] == 3
    assert info["total_bytes"] == 5 + 5 + 5
    assert "zip archive, 3 entries" in format_archive_query(info)
    p1 = archive_query("list", path="archives/bundle.zip", limit=2,
                       context=ctx)
    p2 = archive_query("list", path="archives/bundle.zip", limit=2,
                       offset=2, context=ctx)
    assert p1["count"] == 2 and p1["total"] == 3
    assert p1["has_more"] is True and p2["has_more"] is False
    names = [e["name"] for e in p1["entries"] + p2["entries"]]
    assert names == ["a.txt", "sub/b.txt", "c.txt"]  # no repeat/skip
    assert "more" in format_archive_query(p1)
    # Listing inspected without extracting anything.
    assert not (tmp_path / "extracted").exists()


def test_extract_legacy_shape_skip_report(tmp_path):
    ctx = _ctx(tmp_path)
    with zipfile.ZipFile(tmp_path / "mixed.zip", "w") as zf:
        zf.writestr("good.txt", "ok")
        zf.writestr("../escape.txt", "no")
    out = archive_query("extract", path="mixed.zip", context=ctx)
    assert out["ok"] and out["files"] == 1
    assert out["paths"] == ["good.txt"]
    assert out["skipped_count"] == 1
    assert "../escape.txt" in out["skipped"]
    assert (tmp_path / "extracted" / "mixed" / "good.txt").exists()
    assert not (tmp_path.parent / "escape.txt").exists()
    assert "Skipped 1" in format_archive_query(out)


def test_tar_create_append_remove_compress(tmp_path):
    _tree(tmp_path)
    ctx = _ctx(tmp_path)
    out = archive_query("create", sources=["a.txt"], name="pack",
                        format="tar.gz", context=ctx)
    assert out["ok"] and out["format"] == "tar.gz"
    assert out["path"].endswith("archives/pack.tar.gz")
    added = archive_query("append", path="archives/pack.tar.gz",
                          sources=["c.txt"], context=ctx)
    assert added["ok"] and added["added"] == ["c.txt"]
    removed = archive_query("remove", path="archives/pack.tar.gz",
                            members=["c.txt", "ghost.txt"], context=ctx)
    assert removed["ok"] and removed["removed"] == ["c.txt"]
    assert removed["missing"] == ["ghost.txt"]
    assert removed["entries"] == 1
    squeezed = archive_query("compress", path="a.txt", format="gz",
                             context=ctx)
    assert squeezed["ok"] and squeezed["format"] == "gzip"
    assert (tmp_path / "a.txt.gz").exists()


def test_status_home_formats_no_store(tmp_path):
    # No context at all: status/home/formats need no workspace.
    for action in ("status", "home"):
        out = archive_query(action)
        assert out["ok"] and "inspect" in out["actions"]
        assert "zip" in out["formats"] and "rar" in out["formats"]
        assert out["caps"]["max_extract_files"] >= 0
        assert "Archive:" in format_archive_query(out)
    p1 = archive_query("formats", limit=4)
    p2 = archive_query("formats", limit=4, offset=8)
    assert p1["count"] == 4 and p1["total"] == 10
    assert p1["has_more"] is True
    assert p2["count"] == 2 and p2["has_more"] is False
    seen = [r["format"] for r in p1["formats"]]
    assert seen == ["zip", "tar", "tar.gz", "tar.bz2"]
    zip_row = p1["formats"][0]
    assert zip_row["create"] and zip_row["append"]


def test_bad_input_before_work(tmp_path):
    ctx = _ctx(tmp_path)
    for kwargs in ({"action": "nope"},
                   {"action": "inspect"},
                   {"action": "list", "path": "x.zip", "limit": True},
                   {"action": "list", "path": "x.zip", "limit": "many"},
                   {"action": "formats", "limit": 0},
                   {"action": "formats", "offset": -1},
                   {"action": "create", "sources": []},
                   {"action": "create", "sources": ["a.txt"],
                    "format": "rar"},
                   {"action": "compress", "path": "a.txt",
                    "format": "zip"},
                   {"action": "append", "path": "x.zip"},
                   {"action": "remove", "path": "x.zip",
                    "members": [42]}):
        out = archive_query(context=ctx, archivist_fn=_boom, **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] == "bad_input", kwargs


def test_not_found_vs_not_an_archive(tmp_path):
    _tree(tmp_path)
    ctx = _ctx(tmp_path)
    out = archive_query("inspect", path="missing.zip", context=ctx)
    assert not out["ok"] and out["error_kind"] == "not_found"
    out = archive_query("list", path="missing.zip", context=ctx)
    assert out["error_kind"] == "not_found"
    out = archive_query("create", sources=["ghost.txt"], context=ctx)
    assert out["error_kind"] == "not_found"
    out = archive_query("inspect", path="a.txt", context=ctx)
    assert not out["ok"] and out["error_kind"] == "bad_input"
    assert "not a recognized archive" in out["error"]
    out = archive_query("inspect", path="../outside.zip", context=ctx)
    assert out["error_kind"] == "bad_input"  # containment, named
    # Leave the department recovered: health reports degraded only
    # while the most recent recorded outcome is a failure.
    assert archive_query("create", sources=["a.txt"], name="ok",
                         context=ctx)["ok"]
    assert archive_query("inspect", path="archives/ok.zip",
                         context=ctx)["ok"]


def test_unavailable_named_never_faked(tmp_path):
    def no_7z(context):
        class Engine:
            def info(self, path, password=None):
                return {"path": path, "format": "7z", "entries": 0,
                        "note": "needs 7z installed to inspect"}

            def create(self, *a, **k):
                raise ToolError(
                    "encrypted zip creation needs the 7z tool "
                    "installed (the stdlib zip writer cannot encrypt)")

        return Engine()

    ctx = _ctx(tmp_path)
    out = archive_query("inspect", path="x.7z", context=ctx,
                        archivist_fn=no_7z)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "7z" in out["error"]
    out = archive_query("create", sources=["a.txt"], password="hunter2",
                        context=ctx, archivist_fn=no_7z)
    assert out["error_kind"] == "unavailable"
    assert "hunter2" not in str(out)  # password never echoed
