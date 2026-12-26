import json
import os
from types import SimpleNamespace

from nomorals.marketing.query import (
    format_marketing_query, marketing_is_write, marketing_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = marketing_query("status", root=root)
    assert out["ok"] and out["stats"]["queued"] == 0
    assert out["stats"]["can_send"] is False
    assert "capability identical" in out["stats"]["profile"]
    actions = marketing_query("actions", root=root, limit=2)
    assert actions["total"] == 40 and len(actions["items"]) == 2
    assert "Marketing actions" in format_marketing_query(actions)
    specialists = marketing_query("specialists", root=root, limit=3)
    assert specialists["total"] == 13
    assert len(specialists["items"]) == 3 and specialists["has_more"]
    caps = marketing_query("capabilities", root=root)
    assert caps["total"] == 20 and caps["specialists"] == 13
    rules = marketing_query("rules", root=root, **WHO)
    assert rules["ok"] and rules["total"] == 0
    assert "cpa_kill" in rules["presets"]
    assert not os.path.exists(tmp_path / "home")
    assert marketing_is_write("enqueue")
    assert marketing_is_write("drain")
    assert not marketing_is_write("rules")
    assert not marketing_is_write(123)


def test_template_provider_enqueue_drain_honesty(tmp_path):
    root = str(tmp_path)
    made = marketing_query("template_add", root=root,
                           name="welcome", body="Hi there",
                           subject="Welcome", **WHO)
    assert made["ok"]
    assert "tenant-secret" not in json.dumps(made)
    assert "alice-secret" not in json.dumps(made)
    provider = marketing_query("provider_add", root=root,
                               name="main", kind="smtp",
                               rate_per_minute=0, **WHO)
    assert provider["ok"] and provider["rate_per_minute"] == 0
    listed = marketing_query("providers", root=root, **WHO)
    assert listed["total"] == 1
    assert listed["items"][0]["rate_per_minute"] == 0  # unlimited
    assert listed["items"][0]["configured"] is False
    queued = marketing_query("enqueue", root=root,
                             recipient="a@example.com",
                             template="welcome", provider="main",
                             **WHO)
    assert queued["ok"] and queued["send_id"]
    assert "a@example.com" not in json.dumps(queued)
    queue = marketing_query("queue", root=root, **WHO)
    assert queue["queue"]["queued"] == 1
    drain = marketing_query("drain", root=root, **WHO)
    assert not drain["ok"] and drain["error_kind"] == "unavailable"
    assert "fake-send" in drain["error"]
    # Nothing fake-sent: the row still waits.
    assert marketing_query("queue", root=root,
                           **WHO)["queue"]["queued"] == 1


def test_brief_rules_metrics_competitor_aeo(tmp_path, monkeypatch):
    for env in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY",
                "GEMINI_API_KEY", "PERPLEXITY_API_KEY"):
        monkeypatch.delenv(env, raising=False)
    root = str(tmp_path)
    brief = marketing_query("brief_build", root=root,
                            topic="email marketing", **WHO)
    assert brief["ok"] and brief["brief"]["brief_id"]
    briefs = marketing_query("briefs", root=root, **WHO)
    assert briefs["total"] == 1
    assert "keywords" in briefs["items"][0]
    rule = marketing_query(
        "rule_add", root=root,
        rule="pause if cpa > 50000 for 3 days on adset1", **WHO)
    assert rule["ok"] and rule["rule"]["active"] is True
    rule_id = rule["rule"]["rule_id"]
    preset = marketing_query("rule_preset", root=root,
                             preset="scale_winners",
                             adset_id="adset2", **WHO)
    assert preset["ok"]
    recorded = marketing_query(
        "metrics_record", root=root, adset_id="adset1",
        metrics={"cpa": 60000, "ctr": 0}, **WHO)
    assert recorded["ok"] and recorded["recorded"] == 2
    evaluated = marketing_query("guardrails_evaluate", root=root,
                                workers=0, **WHO)
    assert evaluated["ok"]
    disabled = marketing_query("rule_disable", root=root,
                               rule_id=rule_id, **WHO)
    assert disabled["ok"]
    rules = marketing_query("rules", root=root, **WHO)
    assert rules["total"] == 2
    assert [r["active"] for r in rules["items"]] == [False, True]
    missing = marketing_query("rule_remove", root=root,
                              rule_id="gr_nope", **WHO)
    assert not missing["ok"] and missing["error_kind"] == "not_found"
    tracked = marketing_query("competitor_track", root=root,
                              account="rival",
                              platform="instagram", **WHO)
    assert tracked["ok"]
    assert marketing_query("tracked", root=root,
                           **WHO)["total"] == 1
    aeo = marketing_query("aeo_track", root=root, brand="Acme",
                          **WHO)
    assert not aeo["ok"] and aeo["error_kind"] == "unavailable"
    assert "fabricate" in aeo["error"]


def test_validation_before_store_touch(tmp_path):
    root = str(tmp_path / "home")
    for fields in (
            {"name": "x", "body": 123},
            {"name": "x", "body": "b", "enabled": "false"},
            {"name": "x", "body": "b", "workers": -1},
            {"name": "x", "body": "b", "limit": "2"},
            {"name": "x", "body": "b", "bogus": 1}):
        out = marketing_query("template_add", root=root, **WHO,
                              **fields)
        assert not out["ok"], fields
        assert out["error_kind"] == "bad_input"
    for fields in ({"prompts": "bare-string"},
                   {"prompts": [123]},
                   {"competitors": "rival"},
                   {"vars": "bare"},
                   {"metrics": {"ctr": "0"}},
                   {"metrics": {"ctr": True}},
                   {"rate_per_minute": 1.5}):
        out = marketing_query("aeo_track", root=root, brand="Acme",
                              **WHO, **fields)
        assert not out["ok"] and out["error_kind"] == "bad_input"
    unscoped = marketing_query("rules", root=root)
    assert not unscoped["ok"]
    assert unscoped["error_kind"] == "bad_input"
    bad_kind = marketing_query("provider_add", root=root,
                               name="x", kind="pigeon", **WHO)
    assert not bad_kind["ok"]
    assert not os.path.exists(tmp_path / "home")


def test_command_plain_words(tmp_path):
    root = str(tmp_path)
    marketing_query("competitor_track", root=root, account="rival",
                    **WHO)
    tracked = marketing_query("command", root=root,
                              text="marketing tracked", **WHO)
    assert tracked["ok"] and tracked["total"] == 1
    status = marketing_query("command", root=root,
                             text="marketing status")
    assert status["ok"] and status["stats"]["tracked"] == 1
    brief = marketing_query("command", root=root,
                            text="marketing brief seo basics",
                            **WHO)
    assert brief["ok"] and brief["brief"]["topic"] == "seo basics"
    junk = marketing_query("command", root=root,
                           text="frobnicate everything", **WHO)
    assert not junk["ok"] and junk["error_kind"] == "bad_input"


def test_corrupt_and_symlink_store_refused_never_emptied(tmp_path):
    home = tmp_path / "home"
    (home / "marketing").mkdir(parents=True)
    db = home / "marketing" / "guardrails.db"
    db.write_bytes(b"not a database at all")
    out = marketing_query("rules", root=str(home), **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "guardrails" in out["error"]
    assert db.read_bytes() == b"not a database at all"
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    out = marketing_query("rules", root=str(link), **WHO)
    assert not out["ok"] and out["error_kind"] == "refused"
    assert str(link) not in json.dumps(out)


def test_limits_and_scores_scoped(tmp_path):
    root = str(tmp_path)
    limits = marketing_query("limits", root=root, limit=3, **WHO)
    assert limits["ok"] and limits["total"] >= 20
    assert "unlimited" in limits["note"]
    geo = marketing_query("geo_score", root=root,
                          body="Email marketing guide. " * 20,
                          topic="email", **WHO)
    assert geo["ok"] and "score" in geo
    spam = marketing_query("spam_score", root=root,
                           subject="Hello", body="A normal note",
                           **WHO)
    assert spam["ok"] and "score" in spam
    unscoped = marketing_query("geo_score", root=root, body="x")
    assert not unscoped["ok"]


def test_endpoint_get_post_honesty(tmp_path, monkeypatch):
    from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    for env in ("DEVON_SMTP_HOST",):
        monkeypatch.delenv(env, raising=False)
    service = object.__new__(DevonEndpoints)

    def request(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = service.h_devon_marketing(
        request("GET", query={"action": "specialists",
                              "limit": "2"}))
    assert status == 200
    data = json.loads(raw)
    assert data["total"] == 13 and "items" not in data
    assert "reply" not in data
    for query in ({"action": "rules"},
                  {"action": "enqueue"},
                  {"action": "status", "tenant_id": "t"},
                  {"action": "status", "recipient": "a@b.c"},
                  {"action": "status", "limit": "false"}):
        try:
            service.h_devon_marketing(request("GET", query=query))
        except HttpError as exc:
            assert exc.status == 400
        else:  # pragma: no cover
            raise AssertionError(query)
    status, _ctype, raw = service.h_devon_marketing(request(
        "POST", body={"action": "template_add", "name": "welcome",
                      "body": "Hi there", **WHO}))
    assert status == 200
    assert "tenant-secret" not in raw.decode()
    assert str(tmp_path) not in raw.decode()
