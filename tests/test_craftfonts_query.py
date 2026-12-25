"""Wave 167: craftfonts parity composition."""
from pathlib import Path

from nomorals.tools.craftfonts import (
    craftfonts_query, format_craftfonts_query)

_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "craftfonts"
_HEBREW_SHA = ("671951828bd5c95db818e5bb12dcea2d0c0dda00311888522"
               "be061ee6835125e")
_CALADEA_SHA = ("f1e899278b7b4491aba5b6a8253c4b04c050cc59b21865be"
                "5c37559a775153cd")
_MANIFEST = (
    "Noto Sans Hebrew | Regular | fonts/noto-sans-hebrew/"
    "NotoSansHebrew-Regular.ttf | Hebr | OFL-1.1 | "
    "fonts/noto-sans-hebrew/OFL.txt | " + _HEBREW_SHA + " | "
    "https://github.com/notofonts/hebrew/releases/tag/"
    "NotoSansHebrew-v3.001\n"
    "Caladea | Regular | fonts/caladea/Caladea-Regular.ttf | "
    "Latn | OFL-1.1 | fonts/caladea/OFL.txt | " + _CALADEA_SHA
    + " | https://github.com/google/fonts/tree/"
    "7085eb89a950e85db5b166b7a58d414544b4140c/ofl/caladea\n")


def _fixture_checkout(root: Path) -> Path:
    (root / "fonts" / "noto-sans-hebrew").mkdir(parents=True)
    (root / "fonts" / "caladea").mkdir(parents=True)
    (root / "fonts" / "noto-sans-hebrew"
     / "NotoSansHebrew-Regular.ttf").write_bytes(
        (_FIXTURES / "noto-sans-hebrew"
         / "NotoSansHebrew-Regular.ttf").read_bytes())
    (root / "fonts" / "noto-sans-hebrew" / "OFL.txt").write_bytes(
        (_FIXTURES / "noto-sans-hebrew" / "OFL.txt").read_bytes())
    (root / "fonts" / "caladea"
     / "Caladea-Regular.ttf").write_bytes(
        (_FIXTURES / "caladea" / "Caladea-Regular.ttf").read_bytes())
    (root / "fonts" / "caladea" / "OFL.txt").write_bytes(
        (_FIXTURES / "caladea" / "OFL.txt").read_bytes())
    (root / "fonts" / "manifest.txt").write_text(
        "# Fixture manifest: two real faces, real hashes.\n"
        + _MANIFEST, encoding="utf-8")
    return root


def _face(family, style, table, scripts):
    return {"family": family, "style": style,
            "file": f"fonts/{family}.ttf", "scripts": scripts,
            "licence": "OFL-1.1", "licence_file": "OFL.txt",
            "sha256": "0" * 64, "source": "fixture",
            "table": table}


def _runner(calls):
    def run(kw):
        calls.append(kw)
        if kw["action"] == "catalog":
            faces = [
                _face("Shippori Mincho", "Regular", "default",
                      ["Jpan", "Latn"]),
                _face("Noto Sans Hebrew", "Regular", "default",
                      ["Hebr"]),
                _face("Inter", "Regular", "latin", ["Latn"]),
                _face("Inter", "Bold", "latin", ["Latn"]),
                _face("LXGW WenKai Lite", "Regular", "chinese",
                      ["Hans", "Hani"])]
            return {
                "ok": True, "default_faces": 2, "latin_faces": 2,
                "chinese_faces": 1, "default_families": 2,
                "families": ["Inter", "LXGW WenKai Lite",
                             "Noto Sans Hebrew", "Shippori Mincho"],
                "face_rows": faces,
                "table_rows": [
                    {"name": "default", "faces": 2, "families": 2},
                    {"name": "latin", "faces": 2, "families": 1},
                    {"name": "chinese", "faces": 1, "families": 1}],
                "family_rows": [
                    {"name": "Inter", "faces": 2,
                     "styles": ["Regular", "Bold"],
                     "scripts": ["Latn"], "tables": ["latin"]},
                    {"name": "LXGW WenKai Lite", "faces": 1,
                     "styles": ["Regular"],
                     "scripts": ["Hans", "Hani"],
                     "tables": ["chinese"]},
                    {"name": "Noto Sans Hebrew", "faces": 1,
                     "styles": ["Regular"], "scripts": ["Hebr"],
                     "tables": ["default"]},
                    {"name": "Shippori Mincho", "faces": 1,
                     "styles": ["Regular"],
                     "scripts": ["Jpan", "Latn"],
                     "tables": ["default"]}],
                "script_rows": [
                    {"name": "Hans", "default_faces": 0, "faces": 1},
                    {"name": "Hebr", "default_faces": 1, "faces": 1},
                    {"name": "Jpan", "default_faces": 1, "faces": 1},
                    {"name": "Latn", "default_faces": 1, "faces": 3}],
                "reply": "craft-fonts catalog: 2 default, "
                         "2 Latin, 1 Simplified Chinese face(s), "
                         "4 families."}
        if kw["action"] == "for_script":
            return {"ok": True, "script": kw["value"],
                    "faces": [_face("Shippori Mincho", "Regular",
                                    "default", ["Jpan", "Latn"])],
                    "reply": "1 default face(s) for script Jpan."}
        if kw["action"] == "installed":
            return {"ok": True, "store": "/home/fonts/craftfonts",
                    "installed": 1,
                    "face_rows": [_face("Noto Sans Hebrew",
                                        "Regular", "default",
                                        ["Hebr"])],
                    "reply": "1 craft-font face(s) installed."}
        return {"ok": True, "output": kw["output"] or None,
                "installed": 2, "bytes": 123,
                "reply": f"{kw['action']} done"}
    return run


def test_status_no_touch():
    calls = []
    out = craftfonts_query(runner=_runner(calls))
    assert out["ok"] and "for_script" in out["actions"]
    assert "preview" in out["actions"]
    assert out["tables"] == ["default", "latin", "chinese"]
    assert out["styles"] == ["regular", "bold", "italic",
                             "bold-italic"]
    assert calls == []
    assert "CraftFonts:" in format_craftfonts_query(out)


def test_paging_no_repeat_skip():
    a = craftfonts_query("actions", limit=5, offset=0)
    b = craftfonts_query("actions", limit=5, offset=5)
    names = [r["name"] for r in a["catalogue"] + b["catalogue"]]
    assert len(names) == len(set(names)) == 10
    assert a["has_more"] and a["total"] == 19
    calls = []
    faces = craftfonts_query("faces", limit=2, offset=4,
                             runner=_runner(calls))
    assert faces["count"] == 1 and not faces["has_more"]
    assert faces["items"][0]["family"] == "LXGW WenKai Lite"
    fams = craftfonts_query("families", limit=3, offset=3,
                            runner=_runner(calls))
    assert [r["name"] for r in fams["items"]] == ["Shippori Mincho"]
    assert fams["total"] == 4 and not fams["has_more"]


def test_validation_before_touch():
    calls = []
    for kw in ({"action": "bogus"},
               {"action": "for_script"},
               {"action": "for_script", "script": "Jp"},
               {"action": "for_script", "script": "Jp4n"},
               {"action": "faces", "table": "greek"},
               {"action": "check"},
               {"action": "load"},
               {"action": "install"},
               {"action": "bundle", "path": "checkout"},
               {"action": "bundle", "path": "checkout",
                "output": "bundle.png"},
               {"action": "bundle", "path": "checkout",
                "output": "bundle.zip", "allowlist": "Inter"},
               {"action": "bundle", "path": "checkout",
                "output": "bundle.zip",
                "allowlist": [["Inter"]]},
               {"action": "catalog", "allowlist": [["Inter",
                                                     "Bold"]]},
               {"action": "render"},
               {"action": "render", "output": "card.zip"},
               {"action": "preview", "output": "card.png"},
               {"action": "preview", "output": "card.png",
                "text": "Hi", "style": "blackletter"},
               {"action": "preview", "output": "card.png",
                "text": "Hi", "size": -1},
               {"action": "render", "output": "card.png",
                "size": True},
               {"action": "actions", "limit": True},
               {"action": "actions", "offset": -1},
               {"action": "faces", "family": 7}):
        out = craftfonts_query(runner=_runner(calls), **kw)
        assert not out["ok"] and out["error_kind"] == "bad_input", kw
    assert calls == []


def test_workspace_confinement(tmp_path):
    calls = []
    out = craftfonts_query("check", home=str(tmp_path),
                           path="../escape",
                           runner=_runner(calls))
    assert not out["ok"] and "escapes" in out["error"]
    assert calls == []
    out = craftfonts_query("bundle", home=str(tmp_path),
                           path="checkout",
                           output="../escape.zip",
                           runner=_runner(calls))
    assert not out["ok"] and "escapes" in out["error"]
    assert calls == []
    out = craftfonts_query("check", home=str(tmp_path),
                           path="checkout",
                           runner=_runner(calls))
    assert out["ok"]
    assert calls[0]["sources"][0].endswith("workspace/checkout")
    assert calls[0]["params"]["home"] == str(tmp_path)


def test_catalog_and_paged_rows():
    calls = []
    out = craftfonts_query("catalog", runner=_runner(calls))
    assert out["default_faces"] == 2 and out["latin_faces"] == 2
    assert out["chinese_faces"] == 1
    assert "face_rows" not in out
    assert "catalog" in format_craftfonts_query(out)
    tables = craftfonts_query("tables", limit=2, offset=2,
                              runner=_runner(calls))
    assert [r["name"] for r in tables["items"]] == ["chinese"]
    assert "chinese: 1 face(s)" in format_craftfonts_query(tables)
    scripts = craftfonts_query("scripts", limit=2, offset=2,
                               runner=_runner(calls))
    assert [r["name"] for r in scripts["items"]] == ["Jpan", "Latn"]
    faces = craftfonts_query("faces", family="inter",
                             runner=_runner(calls))
    assert [r["style"] for r in faces["items"]] == ["Regular",
                                                    "Bold"]
    assert "Inter Bold" in format_craftfonts_query(faces)
    latin = craftfonts_query("faces", table="latin",
                             runner=_runner(calls))
    assert latin["total"] == 2
    missing = craftfonts_query("faces", family="Nope",
                               runner=_runner(calls))
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    script = craftfonts_query("for_script", script="jpan",
                              runner=_runner(calls))
    assert script["ok"] and script["script"] == "Jpan"
    assert calls[-1]["value"] == "Jpan"
    assert "Shippori Mincho" in format_craftfonts_query(script)
    installed = craftfonts_query("installed",
                                 runner=_runner(calls))
    assert installed["total"] == 1
    assert installed["items"][0]["family"] == "Noto Sans Hebrew"
    assert all(c["action"] in ("catalog", "for_script",
                               "installed") for c in calls)


def test_write_delegate():
    calls = []
    installed = craftfonts_query("install", path="checkout",
                                 runner=_runner(calls))
    assert installed["ok"] and calls[-1]["sources"] == ["checkout"]
    bundled = craftfonts_query(
        "bundle", path="checkout", output="deep/bundle.zip",
        allowlist=[["Inter", "Bold"]], runner=_runner(calls))
    assert bundled["ok"]
    assert calls[-1]["params"]["allowlist"] == [["Inter", "Bold"]]
    rendered = craftfonts_query(
        "render", output="deep/card.png", text="Hello",
        family="Noto Sans Hebrew", size=40, runner=_runner(calls))
    assert rendered["ok"] and calls[-1]["value"] == "Hello"
    assert calls[-1]["params"]["family"] == "Noto Sans Hebrew"
    assert calls[-1]["params"]["size"] == 40
    preview = craftfonts_query(
        "preview", output="deep/preview.png", text="Hello",
        family="Inter", style="bold-italic", size=48,
        weight=700, max_width=600, runner=_runner(calls))
    assert preview["ok"]
    assert calls[-1]["params"]["style"] == "bold-italic"
    assert calls[-1]["params"]["weight"] == 700
    assert calls[-1]["params"]["max_width"] == 600
    assert calls[-1]["params"]["format"] == "png"


def test_not_found_upstream_and_real_roundtrip(tmp_path):
    def missing(kw):
        raise FileNotFoundError("gone/fonts/manifest.txt")
    out = craftfonts_query("check", path="gone", runner=missing)
    assert not out["ok"] and out["error_kind"] == "not_found"
    assert "CraftFonts:" in format_craftfonts_query(out)

    def not_installed(kw):
        return {"ok": False, "error": "family 'X' is not installed",
                "error_kind": "FontNotInstalled"}
    out = craftfonts_query("render", output="card.png",
                           family="X", runner=not_installed)
    assert not out["ok"] and out["error_kind"] == "not_found"

    def busy(kw):
        return {"ok": False, "error": "preview busy",
                "error_kind": "PreviewBusy"}
    out = craftfonts_query("preview", output="card.png",
                           text="Hi", runner=busy)
    assert not out["ok"] and out["error_kind"] == "unavailable"

    def boom(kw):
        raise RuntimeError("zipper died")
    out = craftfonts_query("bundle", path="checkout",
                           output="bundle.zip", runner=boom)
    assert not out["ok"] and out["error_kind"] == "upstream"

    home = str(tmp_path)
    _fixture_checkout(tmp_path / "workspace" / "checkout")
    checked = craftfonts_query("check", home=home, path="checkout")
    assert checked["ok"] and checked["verified"] == 2, checked
    loaded = craftfonts_query("load", home=home, path="checkout")
    assert loaded["ok"] and loaded["faces"] == 2, loaded
    gone = craftfonts_query("check", home=home, path="missing")
    assert not gone["ok"] and gone["error_kind"] == "not_found"
    installed = craftfonts_query("install", home=home,
                                 path="checkout")
    assert installed["ok"] and installed["installed"] == 2
    listed = craftfonts_query("installed", home=home, limit=1,
                              offset=1)
    assert listed["ok"] and listed["total"] == 2
    assert listed["count"] == 1 and not listed["has_more"]
    bundled = craftfonts_query(
        "bundle", home=home, path="checkout",
        output="deep/bundle.zip",
        allowlist=[["Caladea", "Regular"]])
    assert bundled["ok"] and bundled["bytes"] > 0, bundled
    bundle_path = tmp_path / "workspace" / "deep" / "bundle.zip"
    assert bundle_path.is_file()
    assert bundle_path.read_bytes()[:2] == b"PK"
    rendered = craftfonts_query(
        "render", home=home, output="deep/card.png",
        text="Hello", family="Noto Sans Hebrew", size=32)
    assert rendered["ok"] and rendered["png_bytes"] > 0, rendered
    png = tmp_path / "workspace" / "deep" / "card.png"
    assert png.is_file()
    assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    script = craftfonts_query("for_script", script="hebr")
    assert script["ok"] and script["total"] == 1
    assert script["items"][0]["family"] == "Noto Sans Hebrew"
    parity = craftfonts_query("parity")
    assert parity["ok"] and parity["failed"] == 0, parity
    attribution = craftfonts_query("attribution")
    if attribution["ok"]:
        assert attribution["failed"] == 0
    else:
        # No upstream clone on this machine: honest unavailable,
        # never a claimed verification.
        assert attribution["error_kind"] == "unavailable"
