"""Wave 138: burn_note_query + /v1/devon/burn-note. Local only."""
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.burn_note import (burn_note_query,
                                      format_burn_note_query)


def test_home_status_expiries_paging(tmp_path):
    for a in ("status", "home"):
        out = burn_note_query(a, home=str(tmp_path))
        assert out["ok"] and out["live"] == 0 and "seal" in out["actions"]
    assert "burn:" in format_burn_note_query(
        burn_note_query("status", home=str(tmp_path)))
    seen, offset = [], 0
    while True:
        page = burn_note_query("expiries", limit=2, offset=offset)
        seen += [r["spec"] for r in page["expiries"]]
        if not page["has_more"]:
            break
        offset += 2
    assert len(seen) == len(set(seen)) == page["total"] == 6
    assert "never" in format_burn_note_query(
        burn_note_query("expiries", limit=6))


def test_validation_before_touch(tmp_path):
    h = str(tmp_path)
    assert burn_note_query("bogus", home=h)["error_kind"] == "bad_input"
    assert burn_note_query("list", home=h, limit=True)["error_kind"] == "bad_input"
    assert burn_note_query("seal", home=h)["error_kind"] == "bad_input"
    assert burn_note_query("seal", text="x", expire="soon",
                           home=h)["error_kind"] == "bad_input"
    assert burn_note_query("read", home=h)["error_kind"] == "bad_input"
    assert burn_note_query("purge", home=h)["error_kind"] == "bad_input"
    assert burn_note_query("seal", text="x")["error_kind"] == "unavailable"
    assert not (tmp_path / "data").exists()


def test_seal_read_once_then_gone(tmp_path):
    h = str(tmp_path)
    sealed = burn_note_query("seal", text="meet at dawn", home=h)
    assert sealed["ok"] and sealed["link"].startswith("burn:")
    assert sealed["expires_at"] is not None  # default 30d, not never
    assert sealed["link"] in format_burn_note_query(sealed)
    listed = burn_note_query("list", home=h)
    assert listed["total"] == 1
    assert "meet at dawn" not in str(listed)
    assert sealed["link"].split(":")[-1] not in str(listed)
    got = burn_note_query("read", code=sealed["link"], home=h)
    assert got["ok"] and got["text"] == "meet at dawn"
    again = burn_note_query("read", code=sealed["link"], home=h)
    assert again["error_kind"] == "not_found"
    burned = burn_note_query("burned", home=h)
    assert burned["burned"][0]["reason"] == "read"


def test_password_gate_and_wrong_code_stay_sealed(tmp_path):
    h = str(tmp_path)
    sealed = burn_note_query("seal", text="secret", password="pw1",
                             expire="never", home=h)
    assert sealed["has_password"] and sealed["expires_at"] is None
    wrong = burn_note_query("read", code=sealed["link"],
                            password="nope", home=h)
    assert not wrong["ok"]
    assert burn_note_query("list", home=h)["total"] == 1
    got = burn_note_query("read", code=sealed["link"],
                          password="pw1", home=h)
    assert got["text"] == "secret"
    bad = burn_note_query("read", code="hello", home=h)
    assert bad["error_kind"] == "bad_input"


def test_purge_sweep_and_list_paging(tmp_path):
    h = str(tmp_path)
    ids = [burn_note_query("seal", text=f"n{i}", home=h)["note_id"]
           for i in range(3)]
    page = burn_note_query("list", home=h, limit=2, offset=2)
    assert page["count"] == 1 and page["total"] == 3
    assert not page["has_more"]
    assert burn_note_query("purge", note_id=ids[0], home=h)["purged"]
    miss = burn_note_query("purge", note_id=ids[0], home=h)
    assert miss["error_kind"] == "not_found"
    swept = burn_note_query("sweep", home=h)
    assert swept["swept"] == 0 and swept["live"] == 2


def _req(method, query=None, body=None):
    return SimpleNamespace(handler=SimpleNamespace(command=method),
                           query=query or {}, json=lambda: body or {})


def test_endpoint_get_reads_and_post_only_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    ep = DevonEndpoints.__new__(DevonEndpoints)
    status, _, body = ep.h_devon_burn_note(
        _req("GET", {"action": "expiries", "limit": "2"}))
    assert status == 200 and b"90s" in body
    with pytest.raises(HttpError) as e:
        ep.h_devon_burn_note(_req("GET", {"action": "seal",
                                          "text": "x"}))
    assert e.value.status == 400
    status, _, body = ep.h_devon_burn_note(
        _req("POST", body={"action": "seal", "text": "hi there"}))
    assert status == 200 and b"burn:" in body


def test_endpoint_error_kinds(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    ep = DevonEndpoints.__new__(DevonEndpoints)
    with pytest.raises(HttpError) as e:
        ep.h_devon_burn_note(_req("POST", body={"action": "purge",
                                                "note_id": "nope"}))
    assert e.value.status == 404
    with pytest.raises(HttpError) as e:
        ep.h_devon_burn_note(_req("GET", {"action": "expiries",
                                          "limit": "x"}))
    assert e.value.status == 400
    with pytest.raises(HttpError) as e:
        ep.h_devon_burn_note(_req("POST", body={"action": "seal",
                                                "text": 42}))
    assert e.value.status == 400
