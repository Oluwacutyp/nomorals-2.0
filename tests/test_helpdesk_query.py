"""Wave 139: helpdesk_query + /v1/devon/helpdesk. Local only."""
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.social.chat.helpdesk import HelpLedger
from nomorals.tools.helpdesk import (format_helpdesk_query,
                                     helpdesk_query)


def test_status_home_groups_catalogue_paging():
    for a in ("status", "home"):
        out = helpdesk_query(a)
        assert out["ok"] and out["commands"] > 100
        assert 0 < out["public"] <= out["commands"]
        assert "search" in out["actions"] and out["groups"]
    assert "commands" in format_helpdesk_query(helpdesk_query())
    seen, offset = [], 0
    while True:
        page = helpdesk_query("groups", limit=4, offset=offset)
        seen += [r["group"] for r in page["groups"]]
        if not page["has_more"]:
            break
        offset += 4
    assert len(seen) == len(set(seen)) == page["total"]
    cat = helpdesk_query("catalogue", limit=5, offset=5)
    first = helpdesk_query("catalogue", limit=5)
    assert cat["total"] == first["total"] > 100
    assert not ({r["kind"] for r in cat["commands"]}
                & {r["kind"] for r in first["commands"]})
    pub = helpdesk_query("catalogue", public_only=True, limit=5)
    assert all(r["public"] for r in pub["commands"])
    assert pub["total"] < cat["total"]


def test_validation_before_touch(tmp_path):
    h = str(tmp_path)
    assert helpdesk_query("bogus", home=h)["error_kind"] == "bad_input"
    assert helpdesk_query("search", home=h)["error_kind"] == "bad_input"
    assert helpdesk_query("how", home=h)["error_kind"] == "bad_input"
    assert helpdesk_query("command", home=h)["error_kind"] == "bad_input"
    assert helpdesk_query("recent", home=h)["error_kind"] == "bad_input"
    assert helpdesk_query("catalogue", limit=True,
                          home=h)["error_kind"] == "bad_input"
    assert helpdesk_query("catalogue", platform="sms",
                          home=h)["error_kind"] == "bad_input"
    assert helpdesk_query("catalogue", public_only="yes",
                          home=h)["error_kind"] == "bad_input"
    assert not (tmp_path / "helpdesk.json").exists()


def test_search_how_command_related_suggest():
    hits = helpdesk_query("search", query="download a video", limit=3)
    assert hits["ok"] and hits["hits"][0]["kind"] == "download"
    assert hits["total"] >= len(hits["hits"])
    assert "/download" in format_helpdesk_query(hits)
    how = helpdesk_query("how", query="make a sticker")
    assert how["ok"] and how["best"]["kind"] == "sticker"
    assert "`/sticker" in format_helpdesk_query(how)
    miss = helpdesk_query("how", query="zzqqxxyy")
    assert miss["error_kind"] == "not_found" and miss["best"] is None
    cmd = helpdesk_query("command", kind="/help")
    assert cmd["ok"] and cmd["command"]["command"] == "/help"
    assert helpdesk_query("command", kind="nosuchcmdzz",
                          )["error_kind"] == "not_found"
    rel = helpdesk_query("related", kind="help", limit=2)
    assert rel["ok"] and all(r["kind"] != "help"
                             for r in rel["related"])
    sug = helpdesk_query("suggest", kind="downlod")
    assert sug["ok"] and sug["hits"][0]["kind"] == "download"


def test_group_filter_and_platform():
    groups = helpdesk_query("groups", limit=1)["groups"]
    g = groups[0]["group"]
    cat = helpdesk_query("catalogue", group=g, limit=1000)
    assert cat["ok"] and cat["total"] == groups[0]["commands"]
    assert all(r["group"] == g for r in cat["commands"])
    assert helpdesk_query("catalogue", group="no such group zz",
                          )["error_kind"] == "not_found"
    wa = helpdesk_query("search", query="download a video",
                        platform="whatsapp", limit=3)
    assert wa["ok"] and wa["platform"] == "whatsapp"


def test_ledger_gaps_recent_frequent(tmp_path):
    ledger = HelpLedger(path=tmp_path / "helpdesk.json")
    ledger.record_gap("frobnicate widget", chat_key="c1")
    ledger.record_gap("frobnicate widget", chat_key="c2")
    ledger.record_use("c1", "help")
    ledger.record_use("c1", "help")
    ledger.record_use("c1", "menu")
    h = str(tmp_path)
    gaps = helpdesk_query("gaps", home=h, limit=1)
    assert gaps["ok"] and gaps["total"] == 2 and gaps["has_more"]
    summary = helpdesk_query("gap_summary", home=h)
    assert summary["gap_summary"] == [
        {"query": "frobnicate widget", "count": 2}]
    recent = helpdesk_query("recent", home=h, chat_key="c1")
    assert [r["kind"] for r in recent["recent"]] == ["menu", "help"]
    freq = helpdesk_query("frequent", home=h, chat_key="c1")
    assert freq["frequent"][0] == {"kind": "help",
                                   "command": "/help", "count": 2}
    empty = helpdesk_query("recent", home=h, chat_key="nobody")
    assert empty["ok"] and empty["total"] == 0


def test_config_accuracy():
    cfg = helpdesk_query("config")
    assert cfg["ok"] and "nl_mode" in cfg["config"]
    assert "nl_mode" in format_helpdesk_query(cfg)
    acc = helpdesk_query("accuracy", limit=4, offset=4)
    assert acc["ok"] and acc["total"] == 16
    assert len(acc["rows"]) == 4 and acc["has_more"]
    assert acc["top5"] >= acc["top1"]
    assert "top-1" in format_helpdesk_query(
        helpdesk_query("accuracy"))


def _req(method, query=None, body=None):
    return SimpleNamespace(handler=SimpleNamespace(command=method),
                           query=query or {}, json=lambda: body or {})


def test_endpoint_get_post_and_error_kinds(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    ep = DevonEndpoints.__new__(DevonEndpoints)
    status, _, body = ep.h_devon_helpdesk(
        _req("GET", {"action": "how", "query": "make a sticker"}))
    assert status == 200 and b"sticker" in body
    status, _, body = ep.h_devon_helpdesk(
        _req("GET", {"action": "catalogue", "limit": "2",
                     "offset": "2", "public_only": "true"}))
    assert status == 200 and b'"total"' in body
    status, _, body = ep.h_devon_helpdesk(
        _req("POST", body={"action": "command", "kind": "help"}))
    assert status == 200 and b"/help" in body
    with pytest.raises(HttpError) as e:
        ep.h_devon_helpdesk(_req("GET", {"action": "command",
                                         "kind": "nosuchcmdzz"}))
    assert e.value.status == 404
    with pytest.raises(HttpError) as e:
        ep.h_devon_helpdesk(_req("GET", {"action": "catalogue",
                                         "limit": "x"}))
    assert e.value.status == 400
    with pytest.raises(HttpError) as e:
        ep.h_devon_helpdesk(_req("POST", body={"action": "search",
                                               "query": 42}))
    assert e.value.status == 400
    with pytest.raises(HttpError) as e:
        ep.h_devon_helpdesk(_req("GET", {"action": "catalogue",
                                         "public_only": "maybe"}))
    assert e.value.status == 400
