"""Wave 190: datatools parity composition."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.codews import textfmt as organ
from nomorals.tools.datatools import (
    datatools_is_write,
    datatools_query,
    format_datatools_query,
    register,
)


def test_paged_reads_create_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    seen = []
    for offset in range(0, 13, 5):
        out = datatools_query("actions", limit=5, offset=offset)
        assert out["ok"] and out["total"] == 13
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 13
    assert out["post_only"] == ["detect", "validate", "beautify",
                                "minify", "fix", "convert"]
    for action in out["post_only"]:
        assert datatools_is_write(action)
    assert datatools_is_write("pretty")  # alias resolves
    assert not datatools_is_write("formats")

    status = datatools_query("status")
    assert status["ok"] and status["store"] is None
    assert "nothing is stored" in status["note"]
    assert status["formats"] == list(organ.FORMATS)
    assert status["conversions_total"] == 57
    assert status["diagnostic_kinds"] == sorted(
        organ.TEXT_DIAGNOSTIC_KINDS)
    home = datatools_query("home")
    assert home["ok"] and home["store"] is None
    json.dumps(status)

    formats, offset = [], 0
    while True:
        page = datatools_query("formats", limit=4, offset=offset)
        assert page["ok"] and page["total"] == 15
        formats += [r["name"] for r in page["formats"]]
        if not page["has_more"]:
            break
        offset += page["count"]
    assert len(formats) == len(set(formats)) == 15
    assert formats[:3] == ["json", "jsonl", "yaml"]
    assert formats[-3:] == ["jsx", "hex", "utf8"]

    detail = datatools_query("format", name="JSON")
    assert detail["ok"] and detail["format"]["kind"] == "data"
    assert "typescript" in detail["format"]["convert_from"]
    assert "hex" not in detail["format"]["convert_from"]
    ts = datatools_query("format", name="typescript")
    assert ts["format"]["beautify"] is False
    assert ts["format"]["convert_to"] == list(organ.DATA_FORMATS)
    missing = datatools_query("format", name="nope190")
    assert not missing["ok"]
    assert missing["error_kind"] == "not_found"
    assert "nothing invented" in missing["error"]

    pairs, offset = [], 0
    while True:
        page = datatools_query("conversions", limit=10,
                               offset=offset)
        assert page["ok"] and page["total"] == 57
        pairs += [(r["from_format"], r["to_format"])
                  for r in page["conversions"]]
        if not page["has_more"]:
            break
        offset += page["count"]
    assert len(pairs) == len(set(pairs)) == 57
    assert ("json", "yaml") in pairs
    assert ("utf8", "hex") in pairs and ("html", "jsx") in pairs
    assert ("sql", "json") not in pairs
    hex_pairs = datatools_query("conversions", query="hex")
    assert hex_pairs["total"] == 3

    kinds = datatools_query("diagnostics", limit=3)
    assert kinds["total"] == 7 and kinds["count"] == 3
    assert kinds["has_more"] is True
    assert all(r["description"] for r in kinds["diagnostics"])
    assert not (tmp_path / "home").exists()  # reads touch nothing


def test_detect_validate_transform_convert_fix():
    detected = datatools_query("detect", text='{"a": 1}')
    assert detected["ok"] and detected["detected"] == "json"
    unknown = datatools_query("detect",
                              text="hello there friend")
    assert not unknown["ok"]
    assert unknown["error_kind"] == "not_found"
    assert unknown["detected"] == "unknown"

    valid = datatools_query("validate", text='{"a": 1}',
                            format="json")
    assert valid["ok"] and valid["valid"] is True
    assert valid["text"] == '{"a": 1}'  # echoed unchanged
    invalid = datatools_query("validate", text='{"a": }',
                              format="json")
    # A validation finding defects is a successful answer.
    assert invalid["ok"] and invalid["valid"] is False
    assert invalid["diagnostics"][0]["kind"] == "parse"
    assert invalid["diagnostics"][0]["line"] == 1
    assert "line 1" in invalid["reply"]
    auto = datatools_query("validate", text='{"a": 1}')
    assert auto["ok"] and auto["valid"] is True
    assert auto["format_in"] == "json"
    undetectable = datatools_query("validate",
                                   text="hello there friend")
    assert not undetectable["ok"]
    assert undetectable["error_kind"] == "not_found"

    pretty = datatools_query("beautify", text='{"b":1,"a":2}',
                             format="json")
    assert pretty["ok"]
    assert pretty["text"] == '{\n  "b": 1,\n  "a": 2\n}\n'
    mini = datatools_query("minify", text='{ "a" : 1 }',
                           format="json")
    assert mini["ok"] and mini["text"] == '{"a":1}'
    broken = datatools_query("beautify", text='{"a": }',
                             format="json")
    assert not broken["ok"]
    assert broken["error_kind"] == "bad_input"
    assert broken["diagnostics"][0]["kind"] == "parse"

    converted = datatools_query("convert", text='{"a": 1}',
                                from_format="json",
                                to_format="yaml")
    assert converted["ok"] and converted["text"] == "a: 1\n"
    back = datatools_query("convert", text=converted["text"],
                           from_format="yaml", to_format="json")
    assert json.loads(back["text"]) == {"a": 1}
    space = datatools_query("convert", text=" ",
                            from_format="utf8", to_format="hex")
    assert space["ok"] and space["text"] == "20"
    refused = datatools_query("convert", text="select 1",
                              from_format="sql", to_format="json")
    assert not refused["ok"]
    assert refused["error_kind"] == "refused"

    fixed = datatools_query("fix", text="{a: 1,}")
    assert fixed["ok"]
    assert json.loads(fixed["text"]) == {"a": 1}
    assert {d["kind"] for d in fixed["diagnostics"]} == {"fixed"}
    unfixable = datatools_query("fix", text='{"a": }')
    assert not unfixable["ok"]
    assert unfixable["error_kind"] == "bad_input"
    # Diagnostics page like every other list.
    paged = datatools_query("fix", text="{a: 1, b: 2,}", limit=1)
    assert paged["ok"] and paged["count"] == 1
    assert paged["total"] >= 2 and paged["has_more"] is True


def test_validation_before_any_touch():
    cases = [
        (123, {}),
        ("bogus", {}),
        ("formats", {"limit": True}),
        ("formats", {"limit": 1.5}),
        ("formats", {"limit": 0}),
        ("formats", {"offset": -1}),
        ("formats", {"query": 123}),
        ("status", {"home": 123}),
        ("status", {"text": '{"secret": 1}'}),
        ("formats", {"format": "json"}),
        ("format", {}),
        ("format", {"name": 123}),
        ("beautify", {}),
        ("beautify", {"text": "   ", "format": "json"}),
        ("beautify", {"text": "{}", "format": "nope190"}),
        ("beautify", {"text": "{}", "format": 123}),
        ("beautify", {"text": 123, "format": "json"}),
        ("beautify", {"text": b"{}", "format": "json"}),
        ("beautify", {"text": "{}", "query": "json"}),
        ("beautify", {"text": "{}", "from_format": "json"}),
        ("validate", {"text": "{}", "name": "json"}),
        ("fix", {"text": "{}", "format": "yaml"}),
        ("detect", {"text": "{}", "format": "json"}),
        ("convert", {"text": "{}", "from_format": "json"}),
        ("convert", {"text": "{}", "to_format": "yaml"}),
        ("convert", {"text": "{}", "from_format": "nope190",
                     "to_format": "yaml"}),
        ("convert", {"text": "{}", "from_format": "json",
                     "to_format": "yaml", "format": "json"}),
        ("convert", {"text": "", "from_format": "utf8",
                     "to_format": "hex"}),
    ]
    for action, kwargs in cases:
        out = datatools_query(action, **kwargs)
        assert not out["ok"], (action, kwargs, out)
        assert out["error_kind"] == "bad_input", (action, kwargs)


def test_sibling_root_fixes():
    # Non-string text/format/operation crashed or laundered.
    for result in (
            organ.beautify(None, "json"),  # type: ignore[arg-type]
            organ.beautify("{}", 123),  # type: ignore[arg-type]
            organ.validate(b"{}", "json"),  # type: ignore[arg-type]
            organ.convert(5, "utf8", "hex"),  # type: ignore[arg-type]
            organ.convert("x", 5, "hex"),  # type: ignore[arg-type]
            organ.fix_json(None),  # type: ignore[arg-type]
            organ.transform("{}", operation=5),  # type: ignore[arg-type]
            organ.transform("{}", operation="convert",
                            format_in="json", format_out=5)):  # type: ignore[arg-type]
        assert not result.ok
        assert result.diagnostics[0].kind == "invalid_argument"
    assert organ.detect_format(None) == "unknown"  # type: ignore[arg-type]
    assert organ.format_transform_reply(None)  # type: ignore[arg-type]

    # NaN/Infinity/overflow/duplicate keys were valid "JSON".
    for text in ('{"a": NaN}', '{"a": Infinity}',
                 '{"a": -Infinity}', '{"a": 1e999}',
                 '{"a": 1, "a": 2}'):
        out = organ.beautify(text, "json")
        assert not out.ok, text
        assert out.diagnostics[0].kind == "parse"
        assert not organ.validate(text, "json").ok
    assert organ.detect_format('{"a": NaN}') != "json"
    # ...and a non-finite yaml value cannot emit invalid JSON.
    if organ._yaml_module() is not None:
        out = organ.convert("a: .inf", "yaml", "json")
        assert not out.ok and "non-finite" in out.error

    # Hex odd length blamed the first (valid) digit.
    odd = organ.convert("abc", "hex", "utf8")
    assert not odd.ok and "odd number of hex digits" in odd.error
    bad = organ.convert("zz", "hex", "utf8")
    assert not bad.ok and "not a hex digit" in bad.error
    # Same-format hex/utf8 normalize/echo; targets refuse by name.
    assert organ.convert("61 62", "hex", "hex").text == "6162"
    assert organ.convert("hi", "utf8", "utf8").text == "hi"
    same = organ.convert("x", "typescript", "typescript")
    assert not same.ok and "conversion target" in same.error
    blank = organ.convert("x", "", "json")
    assert not blank.ok and "from_format" in blank.error

    # A BOM misdetected as yaml and poisoned csv headers.
    assert organ.detect_format("\ufeff{\"a\": 1}") == "json"
    assert organ.beautify("\ufeff{\"a\": 1}", "json").ok
    assert organ.validate("\ufeffa = 1", "toml").ok
    csv_out = organ.convert("\ufeffa,b\n1,2", "csv", "json")
    assert json.loads(csv_out.text) == [{"a": "1", "b": "2"}]

    # format_out on a non-convert was silently ignored.
    ignored = organ.transform("{}", operation="beautify",
                              format_in="json", format_out="yaml")
    assert not ignored.ok
    assert "needs operation=convert" in ignored.error
    assert not organ.transform("{}", operation="fix",
                               format_in="yaml").ok
    assert not organ.transform("{}", operation="detect",
                               format_in="json").ok

    # from_dict laundered garbage into located errors / ok=True.
    with pytest.raises(ValueError):
        organ.Diagnostic.from_dict(
            {"line": True, "col": 1.5, "message": 5,
             "kind": "parse"})
    with pytest.raises(ValueError):
        organ.TransformResult.from_dict(
            {"text": "x", "format_in": "json",
             "format_out": "json", "ok": "false"})
    with pytest.raises(ValueError):
        organ.TransformResult.from_dict(
            {"text": "x", "format_in": "json",
             "format_out": "json", "diagnostics": "nope"})
    with pytest.raises(ValueError):
        organ.TransformResult.from_dict({})
    good = organ.beautify('{"a": 1}', "json")
    assert organ.TransformResult.from_dict(
        good.to_dict()).text == good.text


def test_format_plain_words_parity():
    status_text = format_datatools_query(
        datatools_query("status", limit=3))
    assert "Datatools actions:" in status_text
    assert "…more — ask for the next page." in status_text
    assert "pure local, nothing stored" in status_text
    assert "Provenance:" in status_text
    full = format_datatools_query(
        datatools_query("actions", limit=100))
    assert "convert (POST-only)" in full
    assert "validate (POST-only)" in full
    detail = format_datatools_query(
        datatools_query("format", name="json"))
    assert "json (data)" in detail
    invalid = format_datatools_query(datatools_query(
        "validate", text='{"a": }', format="json"))
    assert "line 1" in invalid
    error_text = format_datatools_query(
        datatools_query("format", name="nope190"))
    assert error_text.startswith("Datatools:")
    assert "nothing invented" in error_text
    assert format_datatools_query({}) == "Datatools: failed"
    assert format_datatools_query(None) == "Datatools: failed"


def test_endpoint_get_reads_post_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    endpoints = DevonEndpoints.__new__(DevonEndpoints)

    def request(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ctype, payload = endpoints.h_devon_datatools(
        request("GET", {"action": "status"}))
    out = json.loads(payload)
    assert status == 200 and out["store"] is None
    assert out["conversions_total"] == 57
    status, _ctype, payload = endpoints.h_devon_datatools(
        request("GET", {"action": "formats", "limit": "2",
                        "offset": "2"}))
    out = json.loads(payload)
    assert status == 200 and out["count"] == 2
    assert out["has_more"] is True
    status, _ctype, payload = endpoints.h_devon_datatools(
        request("GET", {"action": "format", "name": "json"}))
    out = json.loads(payload)
    assert status == 200
    assert out["format"]["kind"] == "data"
    assert not (tmp_path / "home").exists()  # GET created nothing

    for action in ("detect", "validate", "beautify", "minify",
                   "fix", "convert", "pretty"):
        with pytest.raises(HttpError) as exc:
            endpoints.h_devon_datatools(
                request("GET", {"action": action,
                                "text": "secret-ish text"}))
        assert exc.value.status == 400
        assert "POST-only" in str(exc.value)
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_datatools(
            request("GET", {"action": "format", "name": "nope190"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_datatools(
            request("POST", body={
                "action": "convert", "text": "select 1",
                "from_format": "sql", "to_format": "json"}))
    assert exc.value.status == 403  # unsupported pair refused
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_datatools(
            request("POST", body={
                "action": "detect", "text": "hello there friend"}))
    assert exc.value.status == 404
    with pytest.raises(HttpError) as exc:
        endpoints.h_devon_datatools(
            request("POST", body={
                "action": "beautify", "text": '{"a": }',
                "format": "json"}))
    assert exc.value.status == 400

    status, _ctype, payload = endpoints.h_devon_datatools(
        request("POST", body={
            "action": "validate", "text": '{"a": }',
            "format": "json"}))
    out = json.loads(payload)
    assert status == 200 and out["valid"] is False
    assert out["diagnostics"][0]["kind"] == "parse"
    status, _ctype, payload = endpoints.h_devon_datatools(
        request("POST", body={
            "action": "convert", "text": '{"a": 1}',
            "from_format": "json", "to_format": "yaml"}))
    out = json.loads(payload)
    assert status == 200 and out["text"] == "a: 1\n"
    assert not (tmp_path / "home").exists()  # still nothing stored


def test_brain_tool_parity():
    class _FakeRegistry:
        def __init__(self):
            self.registered = {}

        def register(self, name, **kwargs):
            def decorator(fn):
                self.registered[name] = (kwargs, fn)
                return fn
            return decorator

    registry = _FakeRegistry()
    register(registry)
    assert set(registry.registered) == {
        "format_text", "validate_text", "convert_data"}
    _kwargs, format_text = registry.registered["format_text"]
    out = format_text('{"a":1}', format="JSON")
    assert out["ok"] and '"a": 1' in out["text"]
    assert format_text('{ "a" : 1 }', format="json",
                       operation="MINIFY")["text"] == '{"a":1}'
    with pytest.raises(ValueError):
        format_text(123)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        format_text("{}", operation="explode")
    with pytest.raises(ValueError):
        format_text("{}", format=123)  # type: ignore[arg-type]

    _kwargs, validate_text = registry.registered["validate_text"]
    assert validate_text('{"a": 1}', format="json")["ok"]
    bad = validate_text('{"a": NaN}', format="json")
    assert not bad["ok"]
    assert bad["diagnostics"][0]["kind"] == "parse"
    with pytest.raises(ValueError):
        validate_text("{}", format="auto")
    with pytest.raises(ValueError):
        validate_text(b"{}", format="json")  # type: ignore[arg-type]

    _kwargs, convert_data = registry.registered["convert_data"]
    out = convert_data('{"a": 1}', from_format="json",
                       to_format="yaml")
    assert out["ok"] and out["text"] == "a: 1\n"
    assert convert_data(" ", from_format="utf8",
                        to_format="hex")["text"] == "20"
    refused = convert_data("select 1", from_format="sql",
                           to_format="json")
    assert not refused["ok"]
    with pytest.raises(ValueError):
        convert_data("{}", from_format=123,  # type: ignore[arg-type]
                     to_format="yaml")
    # Brain and query compose the same organ result.
    via_query = datatools_query("beautify", text='{"a":1}',
                                format="json")
    assert via_query["text"] == format_text(
        '{"a":1}', format="json")["text"]
