"""Wave 126: documents_query composition over documents organ."""
from nomorals.tools.documents import (
    documents_query, format_documents_query)


def _doc(tmp_path, name="note.md", body=None):
    p = tmp_path / name
    p.write_text(body or "# Title\n\n" + "\n".join(
        f"Line {i} about Lagos markets and trade."
        for i in range(12)), encoding="utf-8")
    return str(p)


def test_status_and_formats_paged():
    out = documents_query("status")
    assert out["ok"] and "read" in out["actions"]
    assert "Documents ready" in format_documents_query(out)
    p1 = documents_query("formats", limit=5)
    p2 = documents_query("formats", limit=5, offset=5)
    assert p1["ok"] and p1["has_more"] and p1["total"] >= 16
    assert not {r["format"] for r in p1["formats"]} & {
        r["format"] for r in p2["formats"]}
    assert "formats" in format_documents_query(p1)


def test_read_paged_lines(tmp_path):
    src = _doc(tmp_path)
    p1 = documents_query("read", source=src, limit=5)
    p2 = documents_query("read", source=src, limit=5, offset=5)
    assert p1["ok"] and p1["count"] == 5 and p1["has_more"]
    assert not set(p1["lines"]) & set(p2["lines"])
    assert p1["chars"] > 0 and "local" in p1["source"]


def test_summarize_and_compare(tmp_path):
    a = _doc(tmp_path, "a.md")
    b = _doc(tmp_path, "b.md", "# Other\n\nDifferent text here.")
    out = documents_query("summarize", source=a, limit=2)
    assert out["ok"] and out["count"] <= 2
    cmp_out = documents_query("compare", source=a, other=b)
    assert cmp_out["ok"] and cmp_out["reply"]


def test_convert_text_paged_and_binary_needs_output(tmp_path):
    src = _doc(tmp_path)
    out = documents_query("convert", source=src,
                          target="markdown", limit=3)
    assert out["ok"] and out["count"] == 3 and out["has_more"]
    bad = documents_query("convert", source=src, target="pdf")
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    dest = str(tmp_path / "out.pdf")
    made = documents_query("convert", source=src, target="pdf",
                           output=dest)
    assert made["ok"] and made["bytes"] > 0


def test_versions_roundtrip_paged(tmp_path):
    src = _doc(tmp_path)
    home = str(tmp_path / "home")
    snap = documents_query("versions", source=src,
                           subaction="snapshot", label="v1",
                           home=home)
    assert snap["ok"] and snap["id"]
    listed = documents_query("versions", source=src,
                             subaction="list", limit=1, home=home)
    assert listed["ok"] and listed["total"] == 1
    dest = str(tmp_path / "restored.md")
    got = documents_query("versions", source=src,
                          subaction="restore",
                          version=snap["id"], output=dest,
                          home=home)
    assert got["ok"] and got["bytes"] > 0


def test_validation_before_file_touch(tmp_path):
    missing = str(tmp_path / "nope.md")
    assert documents_query("nope")["error_kind"] == "bad_input"
    assert not documents_query("read")["ok"]
    assert not documents_query("read", source=missing,
                               limit=True)["ok"]
    assert not documents_query("convert", source=missing,
                               target="nope")["ok"]
    assert not documents_query("compare", source=missing)["ok"]
    assert not documents_query("versions", source=missing,
                               subaction="nope")["ok"]
    assert not documents_query("contract", source=missing,
                               style="nope")["ok"]


def test_not_found_and_capabilities(tmp_path):
    out = documents_query("read",
                          source=str(tmp_path / "missing.md"))
    assert not out["ok"]
    assert out["error_kind"] in ("not_found", "bad_input")
    caps = documents_query("capabilities")
    assert caps["ok"] and caps["format_count"] >= 16
    assert caps["parse_offline"] is True
