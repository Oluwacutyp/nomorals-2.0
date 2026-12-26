import json
import os
from types import SimpleNamespace

import pytest

from nomorals.triage.query import (format_triage_query, triage_is_write,
                                   triage_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}
ISSUES = [
    {"number": 1, "title": "Crash on startup with data loss",
     "body": "users lost all data", "state": "open", "labels": ["bug"],
     "author": "sam", "comments": 3, "reactions": 2,
     "created_at": "2026-12-01T00:00:00Z",
     "updated_at": "2026-12-20T00:00:00Z", "url": "https://x/1"},
    {"number": 2, "title": "Fix typo in README", "body": "docs typo",
     "state": "open", "labels": [], "author": "lee", "comments": 0,
     "reactions": 0, "created_at": "2026-12-02T00:00:00Z",
     "updated_at": "2026-12-20T00:00:00Z", "url": "https://x/2"},
]


class FakeGitHub:
    def __init__(self):
        self.closed = []
        self.comments = []
        self.labels = []

    def list_issues(self, repo, state="open", limit=100):
        return [dict(i) for i in ISSUES if i["state"] == state]

    def get_issue(self, repo, number):
        return {"number": number, "state": "open"}

    def comment_issue(self, repo, number, body):
        self.comments.append((repo, number, body))
        return {"id": len(self.comments)}

    def close_issue(self, repo, number):
        self.closed.append((repo, number))
        return {"number": number, "state": "closed"}

    def set_issue_labels(self, repo, number, labels):
        self.labels.append((repo, number, list(labels)))
        return {"number": number}


def ctx(root, github=None):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(root)),
        _triage_github=github)


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = triage_query("status", root=root)
    assert out["ok"] and out["stats"]["repos"] == 0
    assert out["stats"]["items"] == 0
    assert "capability identical" in out["stats"]["profile"]
    actions = triage_query("actions", root=root, limit=2)
    assert actions["total"] == 31 and len(actions["items"]) == 2
    assert "Triage actions" in format_triage_query(actions)
    specialists = triage_query("specialists", root=root, limit=3)
    assert specialists["total"] >= 10
    assert len(specialists["items"]) == 3 and specialists["has_more"]
    caps = triage_query("capabilities", root=root)
    assert caps["total"] >= 10 and caps["unowned"] == []
    profiles = triage_query("profiles", root=root)
    assert profiles["total"] >= 5
    assert len({i["capabilities"] for i in profiles["items"]}) == 1
    assert not os.path.exists(tmp_path / "home")
    assert triage_is_write("sync") and triage_is_write("answer")
    assert not triage_is_write("board")
    assert not triage_is_write(123)


def test_track_sync_board_queue_item_urgent(tmp_path):
    context = ctx(tmp_path, FakeGitHub())
    tracked = triage_query("track", context=context,
                           repo="owner/repo", **WHO)
    assert tracked["ok"] and tracked["already"] is False
    again = triage_query("track", context=context, repo="owner/repo",
                         **WHO)
    assert again["already"] is True
    synced = triage_query("sync", context=context, repo="owner/repo",
                          **WHO)
    assert synced["ok"] and synced["new"] == 2
    assert "tenant-secret" not in json.dumps(synced)
    board = triage_query("board", context=context, **WHO)
    assert board["total"] == 1 and board["items"][0]["open"] == 2
    queue = triage_query("queue", context=context, repo="owner/repo",
                         **WHO)
    assert queue["total"] == 2
    assert queue["items"][0]["number"] == 1  # crash ranks first
    assert queue["items"][0]["priority"] == "P0"
    assert "body" not in json.dumps(queue)
    item = triage_query("item", context=context, key="owner/repo#1",
                        **WHO)
    assert item["ok"] and item["item"]["title"].startswith("Crash")
    missing = triage_query("item", context=context, repo="owner/repo",
                           number=99, **WHO)
    assert not missing["ok"] and missing["error_kind"] == "not_found"
    urgent = triage_query("urgent", context=context, repo="owner/repo",
                          keep=0, **WHO)  # keep=0 unlimited, kept
    assert urgent["ok"] and urgent["critical"] >= 1
    assert urgent["items"][0]["number"] == 1
    status = triage_query("status", context=context)
    assert status["stats"]["items"] == 2
    untracked = triage_query("untrack", context=context,
                             repo="owner/repo", **WHO)
    assert untracked["ok"] and untracked["tracked"] is False
    gone = triage_query("untrack", context=context, repo="owner/repo",
                        **WHO)
    assert not gone["ok"] and gone["error_kind"] == "not_found"


def test_classify_and_batch_stages(tmp_path):
    root = str(tmp_path)
    one = triage_query("classify", root=root,
                       issue={"number": 1, "title": ISSUES[0]["title"],
                              "body": ISSUES[0]["body"]}, **WHO)
    assert one["ok"] and one["classification"]["priority"] == "P0"
    assert one["urgency"]["critical"] is True
    batch = triage_query("classify_batch", root=root, issues=ISSUES,
                         owner_lane=True, **WHO)
    assert batch["ok"] and batch["total"] == 2
    assert batch["items"][0]["priority"] == "P0"
    ranked = triage_query("urgency_batch", root=root, issues=ISSUES,
                          keep=0, **WHO)
    assert ranked["ok"] and ranked["scored"] == 2
    assert ranked["items"][0]["number"] == 1
    prs = triage_query("pr_batch", root=root, prs=[{
        "pr": {"number": 7, "additions": 10, "deletions": 2,
               "changed_files": 1},
        "author": {"login": "demo", "permission": "WRITE"}}], **WHO)
    assert prs["ok"] and prs["total"] == 1 and prs["items"][0]["state"]
    dups = triage_query("duplicates_batch", root=root,
                        issues=[ISSUES[0], dict(ISSUES[0], number=3)],
                        **WHO)
    assert dups["ok"] and dups["total"] == 2
    assert any(row["candidates"] for row in dups["items"])
    assert not os.path.exists(tmp_path / "triage")  # pure stages


def test_decisions_answer_apply_exactly_once(tmp_path):
    github = FakeGitHub()
    context = ctx(tmp_path, github)
    triage_query("track", context=context, repo="owner/repo", **WHO)
    triage_query("sync", context=context, repo="owner/repo", **WHO)
    from nomorals.triage.store import TriageStore
    store = TriageStore(tmp_path / "triage" / "triage.json")
    decision = store.add_decision({
        "kind": "scope", "repo": "owner/repo",
        "item": "owner/repo#2", "question": "In scope?",
        "options": ["take", "backlog", "close"], "pick": "bug"})
    listed = triage_query("decisions", context=context, **WHO)
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == decision["id"]
    bad = triage_query("answer", context=context,
                       decision_id=decision["id"], option="bogus",
                       **WHO)
    assert not bad["ok"] and bad["error_kind"] == "bad_input"
    early = triage_query("apply", context=context,
                         decision_id=decision["id"], **WHO)
    assert early["ok"] and early["status"] == "not-answered"
    answered = triage_query("answer", context=context,
                            decision_id=decision["id"], option="take",
                            **WHO)
    assert answered["ok"]
    applied = triage_query("apply", context=context,
                           decision_id=decision["id"], **WHO)
    assert applied["ok"] and applied["status"] == "applied"
    assert github.labels and github.labels[0][2][-1] == "bug"
    again = triage_query("apply", context=context,
                         decision_id=decision["id"], **WHO)
    assert again["status"] == "already-applied"
    assert len(github.labels) == 1  # exactly once
    stale = triage_query("stale", context=context, max_age_days=0,
                         **WHO)
    assert stale["ok"] and stale["stale"] == []  # none open now


def test_garbage_types_refused_before_store(tmp_path):
    root = str(tmp_path)
    cases = [
        ("classify", {"issue": {"title": "x", "labels": "bug"}, **WHO},
         "labels must be a list"),
        ("classify", {"issue": {"title": "x", "number": True}, **WHO},
         "number must be a non-negative integer"),
        ("classify_batch", {"issues": "bare-string", **WHO},
         "issues must be a non-empty list"),
        ("pr_batch", {"prs": [{"author": {"listed": "false"}}], **WHO},
         "listed must be a boolean"),
        ("pr_batch", {"prs": [{"config": {"sensitive_paths": "src/"}}],
                      **WHO}, "sensitive_paths must be a list"),
        ("track", {"repo": "../escape", **WHO}, "repo must look like"),
        ("queue", {"repo": "owner/repo", "owner_lane": "false", **WHO},
         "owner_lane must be a boolean"),
        ("board", {"limit": 0, **WHO}, "limit must be at least 1"),
        ("board", {}, "needs tenant_id and owner_id"),
        ("status", {"bogus": 1}, "unknown field"),
        ("status", {"root": "   "}, "root must not be blank"),
        ("answer", {"decision_id": "dec-0001", **WHO},
         "answer needs option"),
    ]
    for action, fields, needle in cases:
        out = triage_query(action, **{"root": root, **fields})
        assert not out["ok"] and needle in out["error"], (action, out)
    assert not os.path.exists(tmp_path / "triage")


def test_corrupt_and_symlink_store_never_emptied(tmp_path):
    root = tmp_path / "home"
    context = ctx(root, FakeGitHub())
    triage_query("track", context=context, repo="owner/repo", **WHO)
    store = root / "triage" / "triage.json"
    store.write_text("{damaged", encoding="utf-8")
    out = triage_query("status", root=str(root))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "refusing to empty" in out["error"]
    assert store.read_text(encoding="utf-8") == "{damaged"
    assert not list((root / "triage").glob("*.corrupt-*"))
    store.write_text(json.dumps({"repos": "owner/repo"}),
                     encoding="utf-8")
    out = triage_query("status", root=str(root))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    link_home = tmp_path / "linkhome"
    link_home.mkdir()
    (link_home / "triage").symlink_to(root / "triage")
    out = triage_query("status", root=str(link_home))
    assert not out["ok"] and out["error_kind"] == "refused"
    assert "symlink" in out["error"]
    assert str(tmp_path) not in out["error"]


def test_scoped_reads_command_not_connected_siblings(tmp_path,
                                                      monkeypatch):
    root = str(tmp_path)
    for action in ("repos", "board", "decisions", "duplicates",
                   "stale", "metrics", "learning", "health"):
        out = triage_query(action, root=root, **WHO)
        assert out["ok"], (action, out)
    assert not os.path.exists(tmp_path / "triage")
    cmd = triage_query("command", root=root, text="triage board",
                       **WHO)
    assert cmd["ok"] and cmd["action"] == "board" and cmd["total"] == 0
    bad = triage_query("command", root=root, text="dance now", **WHO)
    assert not bad["ok"] and "not a triage command" in bad["error"]
    context = SimpleNamespace(
        settings=SimpleNamespace(home_path=root), _triage_github=None)
    out = triage_query("sync", context=context, repo="owner/repo",
                       **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "not connected" in out["error"]
    assert not os.path.exists(tmp_path / "triage")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NM_HOME", "   ")
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    out = triage_query("board", **WHO)
    assert out["ok"] and out["total"] == 0
    assert not os.path.exists(tmp_path / ".nomorals")
    from nomorals.triage.prassess import AuthorFacts, PrConfig
    from nomorals.triage.store import triage_path
    from nomorals.triage.urgency import IssueInput
    path = triage_path(SimpleNamespace(home_path="   "))
    assert str(path).startswith(str(tmp_path))
    issue = IssueInput.from_dict({"number": True, "labels": "bug"})
    assert issue.number == 0 and issue.labels == ["bug"]
    assert AuthorFacts.from_dict({"listed": "false"}).listed is False
    cfg = PrConfig.from_dict({"people_toml_is_core": "false",
                              "sensitive_paths": "src/"})
    assert cfg.people_toml_is_core is False
    assert cfg.sensitive_paths == ("src/",)


def test_endpoint_post_only_and_cli_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.api.devon_endpoints import (ROUTES, ROUTE_DOCS,
                                              DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/triage", "devon_triage") in ROUTES
    assert ("POST", "/v1/devon/triage", "devon_triage") in ROUTES
    assert "GET /v1/devon/triage" in ROUTE_DOCS
    assert "POST /v1/devon/triage" in ROUTE_DOCS
    svc = object.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = svc.h_devon_triage(req("GET", {"action": "status"}))
    assert status == 200 and json.loads(raw)["stats"]["repos"] == 0
    assert not os.path.exists(tmp_path / "triage")
    with pytest.raises(HttpError) as exc:
        svc.h_devon_triage(req("GET", {"action": "sync"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError):
        svc.h_devon_triage(req("GET", {"action": "board",
                                       "tenant_id": "t1"}))
    with pytest.raises(HttpError):
        svc.h_devon_triage(req("POST", body={
            "action": "classify_batch", "issues": ISSUES,
            "owner_lane": "false", **WHO}))
    status, _ct, raw = svc.h_devon_triage(req("POST", body={
        "action": "board", **WHO}))
    assert status == 200
    assert "tenant-secret" not in raw.decode()
    from nomorals.triage.__main__ import main
    assert main(["status", "--root", str(tmp_path)]) == 0
    assert main(["board", "--root", str(tmp_path), "--tenant",
                 "tenant-secret", "--owner", "alice-secret"]) == 0
    assert main(["doctor"]) == 0  # legacy proof verb preserved
