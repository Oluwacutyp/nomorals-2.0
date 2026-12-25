"""Wave 137: decoder_query + /v1/devon/decoder. Local fixtures only."""
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.decoder import decoder_query, format_decoder_query


def ctx(tmp):
    return SimpleNamespace(settings=SimpleNamespace(workspace_dir=str(tmp)))


def test_home_status_limits_and_decoders_paging():
    for a in ("status", "home"):
        out = decoder_query(a)
        assert out["ok"] and "crack" in out["actions"]
        assert out["decoder_count"] == len(out["decoders"]) >= 30
        assert out["limits"]["executes_decoded_content"] is False
    assert "never executed" in format_decoder_query(decoder_query("limits"))
    seen, offset = [], 0
    while True:
        page = decoder_query("decoders", limit=7, offset=offset)
        seen += [r["name"] for r in page["decoders"]]
        if not page["has_more"]:
            break
        offset += 7
    assert len(seen) == len(set(seen)) == page["total"]


def test_validation_before_touch(tmp_path):
    assert decoder_query("bogus")["error_kind"] == "bad_input"
    assert decoder_query("decoders", limit=True)["error_kind"] == "bad_input"
    assert decoder_query("analyze")["error_kind"] == "bad_input"
    assert decoder_query("analyze", data="x", path="y")["error_kind"] == "bad_input"
    assert decoder_query("decode", data="eA==", max_depth=9)["error_kind"] == "bad_input"
    assert decoder_query("crack", data="ab", min_len=5, max_len=2)["error_kind"] == "bad_input"
    assert decoder_query("analyze", data="x", auto_crack="yes")["error_kind"] == "bad_input"
    assert decoder_query("analyze", path="../escape", context=ctx(tmp_path))["error_kind"] == "bad_input"


def test_analyze_and_decode_chain():
    out = decoder_query("analyze", data="Y0dGemMzZHZjbVE9")  # b64(b64(password))
    assert out["ok"] and "password" in out["summary"]
    assert out["report"]["best"]["chain"][0] == "base64"
    dec = decoder_query("decode", data="cGFzc3dvcmQ=")
    assert dec["decoded"] == "password" and dec["chain"][0] == "base64"
    assert "password" in format_decoder_query(dec)


def test_identify_known_and_unknown():
    out = decoder_query("identify", data="5f4dcc3b5aa765d61d8327deb882cf99")
    assert "md5" in out["candidates"] and out["known"]["plaintext"] == "password"
    miss = decoder_query("identify", data="not a hash at all!")
    assert miss["candidates"] == [] and miss["known"] is None
    assert decoder_query("identify")["error_kind"] == "bad_input"


def test_crack_known_secret_and_path_analyze(tmp_path):
    out = decoder_query("crack", data="5f4dcc3b5aa765d61d8327deb882cf99")
    assert out["cracked"] and out["plaintext"] == "password"
    assert "Cracked" in format_decoder_query(out)
    (tmp_path / "blob.txt").write_text("cGFzc3dvcmQ=")
    got = decoder_query("decode", path="blob.txt", context=ctx(tmp_path))
    assert got["ok"] and got["decoded"] == "password"
    assert decoder_query("decode", path="nope.txt",
                         context=ctx(tmp_path))["error_kind"] == "not_found"


def _req(method, query=None, body=None):
    return SimpleNamespace(handler=SimpleNamespace(command=method),
                           query=query or {}, json=lambda: body or {})


def test_endpoint_get_reads_and_post_only_data(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    (tmp_path / "workspace").mkdir()
    ep = DevonEndpoints.__new__(DevonEndpoints)
    status, _, body = ep.h_devon_decoder(
        _req("GET", {"action": "decoders", "limit": "2"}))
    assert status == 200 and b"hex" in body
    with pytest.raises(HttpError) as e:
        ep.h_devon_decoder(_req("GET", {"action": "decode", "data": "eA=="}))
    assert e.value.status == 400
    status, _, body = ep.h_devon_decoder(
        _req("POST", body={"action": "decode", "data": "cGFzc3dvcmQ="}))
    assert status == 200 and b"password" in body


def test_endpoint_error_kinds(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    (tmp_path / "workspace").mkdir()
    ep = DevonEndpoints.__new__(DevonEndpoints)
    with pytest.raises(HttpError) as e:
        ep.h_devon_decoder(_req("POST", body={"action": "decode",
                                              "path": "nope.txt"}))
    assert e.value.status == 404
    with pytest.raises(HttpError) as e:
        ep.h_devon_decoder(_req("GET", {"action": "decoders", "limit": "x"}))
    assert e.value.status == 400
    with pytest.raises(HttpError) as e:
        ep.h_devon_decoder(_req("POST", body={"action": "analyze",
                                              "data": 42}))
    assert e.value.status == 400
