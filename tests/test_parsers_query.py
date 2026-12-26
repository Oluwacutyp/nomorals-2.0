"""Wave 191: parsers parity composition."""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.core.errors import ParseError
from nomorals.tools.parsers import (detect_kind, format_parsers_query,
                                    parse, parse_pdf, parsers_is_write,
                                    parsers_query, register)


def _workspace(tmp_path):
    ws = tmp_path / "home" / "workspace"
    ws.mkdir(parents=True)
    return ws


def test_catalogue_formats_kinds_paged_nothing_written(tmp_path):
    home = str(tmp_path / "home")
    seen = []
    for offset in range(0, 10, 3):
        out = parsers_query("actions", limit=3, offset=offset,
                            home=home)
        assert out["ok"] and out["total"] == 10
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 10
    assert out["post_only"] == []  # every action is a read
    assert not any(parsers_is_write(a) for a in seen)
    assert not parsers_is_write("extract")  # alias resolves
    formats = []
    for offset in range(0, 16, 5):
        out = parsers_query("formats", limit=5, offset=offset,
                            home=home)
        assert out["ok"] and out["total"] == 16
        formats += [r["name"] for r in out["formats"]]
    assert len(formats) == len(set(formats)) == 16
    assert formats[:3] == ["pdf", "docx", "xlsx"]
    kinds = parsers_query("kinds", query="zip", home=home)
    assert {r["kind"] for r in kinds["kinds"]} >= {
        "docx", "xlsx", "epub", "zip"}
    status = parsers_query("status", home=home)
    assert status["default_max_chars"] == 200_000
    assert "pdf" in status["formats"]
    assert "Provenance:" in format_parsers_query(status)
    assert "stdlib-only" in status["source"]
    assert not (tmp_path / "home").exists()  # reads touch nothing
    bad = parsers_query("explode", home=home)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    assert format_parsers_query(bad).startswith("Parsers: ")


def test_parse_lines_meta_detect_head_exact(tmp_path):
    ws = _workspace(tmp_path)
    home = str(tmp_path / "home")
    (ws / "notes.txt").write_text(
        "\n".join(f"line {i}" for i in range(1, 8)),
        encoding="utf-8")
    out = parsers_query("parse", path="notes.txt", home=home)
    assert out["ok"] and out["kind"] == "text"
    assert out["chars"] == out["total_chars"]
    assert out["truncated"] is False
    seen = []
    for offset in range(0, 7, 3):
        page = parsers_query("lines", path="notes.txt", limit=3,
                             offset=offset, home=home)
        assert page["ok"] and page["total"] == 7
        seen += [(r["n"], r["text"]) for r in page["lines"]]
    assert seen == [(i, f"line {i}") for i in range(1, 8)]
    assert page["has_more"] is False
    capped = parsers_query("parse", path="notes.txt", max_chars=6,
                           home=home)
    assert capped["text"] == "line 1" and capped["truncated"]
    assert capped["total_chars"] > capped["chars"] == 6
    unlimited = parsers_query("parse", path="notes.txt",
                              max_chars=0, home=home)
    assert unlimited["text"] == out["text"]
    assert unlimited["truncated"] is False
    meta = parsers_query("meta", path="notes.txt", home=home)
    assert meta["ok"] and "text" not in meta
    assert meta["total_chars"] == out["total_chars"]
    # magic beats extension
    (ws / "lying.txt").write_bytes(b"%PDF-1.7\n")
    detect = parsers_query("detect", path="lying.txt", home=home)
    assert detect["kind"] == "pdf"
    assert detect["magic_hex"].startswith("25504446")
    # head pages the raw bytes, no repeat or skip
    chunks = []
    for offset in range(0, 8, 3):
        head = parsers_query("head", path="lying.txt", limit=3,
                             offset=offset, home=home)
        assert head["ok"] and head["total"] == 9
        chunks.append(bytes.fromhex(head["hex"]))
    assert b"".join(chunks) == b"%PDF-1.7\n"
    assert "line 1" in format_parsers_query(out)
    assert "of 7" in format_parsers_query(page)


def test_validation_before_touch_and_escapes_refused(tmp_path):
    home = str(tmp_path / "home")
    bad = [
        ("formats", {"limit": True}),
        ("formats", {"limit": 2.5}),
        ("formats", {"limit": "3"}),
        ("formats", {"offset": -1}),
        ("parse", {"path": "a.txt", "max_chars": -1}),
        ("parse", {"path": "a.txt", "max_chars": True}),
        ("parse", {"path": "a.txt", "max_chars": 1.5}),
        ("parse", {}),                       # missing path
        ("detect", {"path": "  "}),
        ("status", {"path": "a.txt"}),       # irrelevant field
        ("parse", {"path": "a.txt", "query": "x"}),
        ("meta", {"path": "a.txt", "max_chars": 5}),
        ("parse", {"path": 3}),
        (3, {}),
    ]
    for action, kw in bad:
        out = parsers_query(action, home=home, **kw)
        assert not out["ok"], (action, kw, out)
        assert out["error_kind"] == "bad_input"
    assert not (tmp_path / "home").exists()
    ws = _workspace(tmp_path)
    missing = parsers_query("parse", path="ghost.txt", home=home)
    assert missing["error_kind"] == "not_found"
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    escape = parsers_query("parse", path=str(outside), home=home)
    assert escape["error_kind"] == "refused"
    escape_rel = parsers_query("parse", path="../outside.txt",
                               home=home)
    assert escape_rel["error_kind"] == "refused"
    (ws / "dir").mkdir()
    directory = parsers_query("parse", path="dir", home=home)
    assert directory["error_kind"] == "bad_input"
    corrupt = ws / "bad.docx"
    corrupt.write_bytes(b"PK\x03\x04garbage")
    upstream = parsers_query("parse", path="bad.docx", home=home)
    assert upstream["error_kind"] == "upstream"


def test_organ_max_chars_detect_and_strict_json_root_fixes(tmp_path):
    target = tmp_path / "a.txt"
    target.write_text("0123456789", encoding="utf-8")
    for bad in (-3, True, 2.5, "5"):
        with pytest.raises(ParseError):
            parse(target, max_chars=bad)  # type: ignore[arg-type]
    assert parse(target, max_chars=0)["text"] == "0123456789"
    capped = parse(target, max_chars=4)
    assert capped["text"] == "0123" and capped["truncated"]
    assert capped["total_chars"] == 10 and capped["chars"] == 4
    # garbage types are named, never crashes or invented kinds
    with pytest.raises(ParseError):
        detect_kind("x.txt", "%PDF")  # type: ignore[arg-type]
    with pytest.raises(ParseError):
        detect_kind(None, b"")  # type: ignore[arg-type]
    with pytest.raises(ParseError):
        parse_pdf("not bytes")  # type: ignore[arg-type]
    # extension classifies when no magic matches; magic still wins
    assert detect_kind("x.png", b"") == "image"
    assert detect_kind("x.pdf", b"junk") == "pdf"
    assert detect_kind("x.docx", b"junk") == "docx"
    assert detect_kind("x.bin", b"RIFFxxxxJUNK") == "text"
    assert detect_kind("x.bin", b"RIFF\x00\x00\x00\x00WEBP") == "image"
    assert detect_kind("x.zip", b"PK\x05\x06" + b"\x00" * 18) == "zip"
    # NaN is not JSON; a BOM is not content
    bad_json = tmp_path / "a.json"
    bad_json.write_text('{"x": NaN}', encoding="utf-8")
    with pytest.raises(ParseError):
        parse(bad_json)
    bom = tmp_path / "b.json"
    bom.write_bytes(b'\xef\xbb\xbf{"a": 1}')
    assert '"a": 1' in parse(bom)["text"]
    # no silent csv row cap; a NUL byte is a named parse error
    big = tmp_path / "big.csv"
    big.write_text("h\n" + "\n".join(str(i) for i in range(6000)),
                   encoding="utf-8")
    result = parse(big, max_chars=0)
    assert result["meta"] == {"rows": 6001, "columns": 1,
                              "truncated": False}
    assert "5999" in result["text"]
    nul = tmp_path / "nul.csv"
    nul.write_bytes(b"a,b\n1,\x002\n")
    with pytest.raises(ParseError):
        parse(nul)


def test_organ_xlsx_ods_pptx_zip_root_fixes(tmp_path):
    sheet_ns = ("http://schemas.openxmlformats.org/"
                "spreadsheetml/2006/main")
    xlsx = tmp_path / "a.xlsx"
    with zipfile.ZipFile(xlsx, "w") as archive:
        archive.writestr(
            "xl/sharedStrings.xml",
            f'<?xml version="1.0"?><sst xmlns="{sheet_ns}">'
            "<si><t>First</t></si><si><t>Last</t></si></sst>")
        archive.writestr(
            "xl/worksheets/sheet10.xml",
            f'<?xml version="1.0"?><worksheet xmlns="{sheet_ns}">'
            "<sheetData><row><c><v>sheet-ten</v></c></row>"
            "</sheetData></worksheet>")
        archive.writestr(
            "xl/worksheets/sheet2.xml",
            f'<?xml version="1.0"?><worksheet xmlns="{sheet_ns}">'
            "<sheetData><row>"
            '<c r="A1" t="s"><v>-1</v></c>'       # never wraps
            '<c r="C1" t="inlineStr"><is><t>gap</t></is></c>'
            '<c r="D1" t="b"><v>1</v></c>'
            "</row></sheetData></worksheet>")
    result = parse(xlsx)
    lines = result["text"].split("\n")
    # sheet2 before sheet10; sparse columns keep their places
    # (normalize_text folds the tab separators to spaces)
    assert lines[0].split() == ["gap", "TRUE"]
    assert "Last" not in result["text"]
    assert lines[1] == "sheet-ten"
    assert result["meta"]["sheets"] == 2
    ods = tmp_path / "a.ods"
    with zipfile.ZipFile(ods, "w") as archive:
        archive.writestr(
            "content.xml",
            '<office:document-content xmlns:office='
            '"urn:oasis:names:tc:opendocument:xmlns:office:1.0">'
            "<office:body><office:text><text:p xmlns:text="
            '"urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            "SheetCell</text:p></office:text></office:body>"
            "</office:document-content>")
    assert parse(ods)["text"] == "SheetCell"
    pptx = tmp_path / "a.pptx"
    drawing = "http://schemas.openxmlformats.org/drawingml/2006/main"
    with zipfile.ZipFile(pptx, "w") as archive:
        for number, word in ((10, "ten"), (2, "two")):
            archive.writestr(
                f"ppt/slides/slide{number}.xml",
                f'<?xml version="1.0"?><sld xmlns:a="{drawing}">'
                f"<a:t>slide {word}</a:t></sld>")
    deck = parse(pptx)
    assert deck["kind"] == "pptx" and deck["meta"]["slides"] == 2
    assert deck["text"].split("\n") == ["slide two", "slide ten"]
    bundle = tmp_path / "a.zip"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("hello.txt", "hi")
        archive.writestr("dir/there.txt", "there")
    listing = parse(bundle)
    assert listing["kind"] == "zip"
    assert listing["meta"]["entries"] == 2
    assert "hello.txt" in listing["text"]


def test_organ_pdf_docx_epub_root_fixes(tmp_path):
    # /Type /Pages is the tree, not a page; none is reported 0
    _text, meta = parse_pdf(
        b"%PDF-1.4 /Type /Pages /Type /Page /Type/Page")
    assert meta["pages"] == 2
    _text, meta = parse_pdf(b"%PDF-1.4 no pages here")
    assert meta["pages"] == 0
    word_ns = ("http://schemas.openxmlformats.org/"
               "wordprocessingml/2006/main")
    docx = tmp_path / "a.docx"
    with zipfile.ZipFile(docx, "w") as archive:
        archive.writestr(
            "word/document.xml",
            f'<?xml version="1.0"?><w:document xmlns:w="{word_ns}">'
            "<w:body><w:p><w:r><w:t>left</w:t></w:r><w:r><w:tab/>"
            "</w:r><w:r><w:t>right</w:t></w:r><w:r><w:br/></w:r>"
            "<w:r><w:t>below</w:t></w:r></w:p></w:body>"
            "</w:document>")
    assert parse(docx)["text"] == "left right\nbelow"
    epub = tmp_path / "a.epub"
    with zipfile.ZipFile(epub, "w") as archive:
        archive.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0"?><container xmlns='
            '"urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/book.opf"/>'
            "</rootfiles></container>")
        archive.writestr(
            "OEBPS/book.opf",
            '<?xml version="1.0"?><package xmlns='
            '"http://www.idpf.org/2007/opf"><manifest>'
            '<item id="c1" href="chapter%201.xhtml#start"/>'
            '</manifest><spine><itemref idref="c1"/></spine>'
            "</package>")
        archive.writestr("OEBPS/chapter 1.xhtml",
                         "<html><body><p>Chapter one</p></body>"
                         "</html>")
    book = parse(epub)
    assert book["meta"]["chapters"] == 1
    assert "Chapter one" in book["text"]


def test_endpoint_reads_and_brain_parity(tmp_path, monkeypatch):
    home = tmp_path / "home"
    ws = _workspace(tmp_path)
    (ws / "notes.txt").write_text("alpha\nbeta\ngamma",
                                  encoding="utf-8")
    (ws / "bad.docx").write_bytes(b"PK\x03\x04garbage")
    monkeypatch.setenv("NM_HOME", str(home))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_parsers(req(
        {"action": "lines", "path": "notes.txt",
         "limit": "2", "offset": "2"}))
    out = json.loads(raw)
    assert status == 200 and out["count"] == 1
    assert out["total"] == 3 and out["lines"][0]["text"] == "gamma"
    status, _ctype, raw = svc.h_devon_parsers(req(
        body={"action": "parse", "path": "notes.txt",
              "max_chars": 0}, command="POST"))
    out = json.loads(raw)
    assert status == 200 and "alpha" in out["text"]
    status, _ctype, raw = svc.h_devon_parsers(req(
        {"action": "formats", "limit": "2"}))
    assert json.loads(raw)["total"] == 16
    with pytest.raises(HttpError) as exc:  # bool limit
        svc.h_devon_parsers(req(
            body={"action": "formats", "limit": True},
            command="POST"))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # negative max_chars
        svc.h_devon_parsers(req(
            {"action": "parse", "path": "notes.txt",
             "max_chars": "-1"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # workspace escape
        svc.h_devon_parsers(req(
            {"action": "parse",
             "path": str(tmp_path / "outside.txt")}))
    assert exc.value.status == 403
    with pytest.raises(HttpError) as exc:  # missing file
        svc.h_devon_parsers(req({"action": "parse",
                                 "path": "ghost.txt"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:  # unparseable document
        svc.h_devon_parsers(req({"action": "parse",
                                 "path": "bad.docx"}))
    assert exc.value.status == 502
    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/parsers", "devon_parsers") in ROUTES
    assert ("POST", "/v1/devon/parsers", "devon_parsers") in ROUTES
    assert "GET /v1/devon/parsers" in ROUTE_DOCS
    assert "POST /v1/devon/parsers" in ROUTE_DOCS
    # brain tool parity: same organ, same workspace, same shapes
    ctx = SimpleNamespace(
        workspace=str(ws),
        settings=SimpleNamespace(home=str(home),
                                 workspace_dir=str(ws)))
    registered = {}

    class _Deco:
        context = ctx

        def register(self, name, **_kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(_Deco())
    parsed = registered["parse_file"]("notes.txt", max_chars=0)
    assert parsed["kind"] == "text" and "beta" in parsed["text"]
    assert parsed["truncated"] is False
    kind = registered["file_kind"]("notes.txt")
    assert kind["kind"] == "text"
    assert Path(kind["path"]).name == "notes.txt"
    with pytest.raises(Exception):  # escape keeps raising
        registered["parse_file"](str(tmp_path / "outside.txt"))
    with pytest.raises(Exception):  # bad cap keeps raising
        registered["parse_file"]("notes.txt", max_chars=-1)
