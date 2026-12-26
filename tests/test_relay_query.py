import json
import os
from types import SimpleNamespace

import pytest

from nomorals.relay.query import (format_relay_query, relay_is_write,
                                  relay_query)

WHO = {"tenant_id": "tenant-secret", "owner_id": "alice-secret"}


class FakeGitHub:
    def __init__(self):
        self.next = 0
        self.issues = {}
        self.comments = {}

    def create_issue(self, repo, title, body="", labels=None):
        self.next += 1
        issue = {"number": self.next, "state": "open", "comments": 0,
                 "url": f"https://example.invalid/{repo}/{self.next}",
                 "title": title, "body": body, "labels": list(labels or [])}
        self.issues[(repo, self.next)] = issue
        self.comments[(repo, self.next)] = []
        return dict(issue)

    def comment_issue(self, repo, number, body):
        cid = len(self.comments[(repo, number)]) + 1
        self.comments[(repo, number)].append(
            {"id": cid, "body": body, "user": {"login": "devon"}})
        return {"id": cid}

    def get_issue(self, repo, number):
        return dict(self.issues[(repo, number)])

    def list_issue_comments(self, repo, number):
        return list(self.comments[(repo, number)])

    def close_issue(self, repo, number):
        self.issues[(repo, number)]["state"] = "closed"
        return dict(self.issues[(repo, number)])

    def add_human(self, repo, number, body):
        self.comments[(repo, number)].append(
            {"id": 1000 + len(self.comments[(repo, number)]),
             "body": body, "user": {"login": "human"}})


def ctx(root, github=None, sent=None):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(root)),
        _ticket_github=github,
        _ticket_send=(lambda chat, text: sent.append((chat, text))
                      or {"ok": True}) if sent is not None else None)


def test_status_and_catalog_absent_create_nothing(tmp_path):
    root = str(tmp_path / "home")
    out = relay_query("status", root=root)
    assert out["ok"] and out["stats"]["tickets"] == 0
    assert "capability identical" in out["stats"]["profile"]
    actions = relay_query("actions", root=root, limit=2)
    assert actions["total"] == 24 and len(actions["items"]) == 2
    assert "Relay actions" in format_relay_query(actions)
    specialists = relay_query("specialists", root=root, limit=3)
    assert specialists["total"] >= 10
    assert len(specialists["items"]) == 3 and specialists["has_more"]
    states = relay_query("states", root=root)
    assert [i["state"] for i in states["items"]] == [
        "open", "closed", "failed"]
    verbs = relay_query("verbs", root=root)
    assert "open" in [i["verb"] for i in verbs["items"]]
    assert not os.path.exists(tmp_path / "home")
    assert relay_is_write("open") and relay_is_write("sync")
    assert not relay_is_write("board")
    assert not relay_is_write(123)


def test_open_board_ticket_comment_sync_close(tmp_path):
    github, sent = FakeGitHub(), []
    context = ctx(tmp_path, github, sent)
    opened = relay_query(
        "open", context=context, repo="owner/repo",
        title="login broken", body="steps", reporter="Sam",
        reporter_id="reporter-secret", origin_chat="discord:chan-secret",
        labels=["bug"], workers=0, **WHO)  # workers=0 unlimited, kept
    assert opened["ok"] and opened["issue_number"] == 1
    ref = opened["ref"]
    blob = json.dumps(opened)
    assert "tenant-secret" not in blob
    assert "reporter-secret" not in blob
    assert "chan-secret" not in blob
    board = relay_query("board", context=context, **WHO)
    assert board["total"] == 1 and board["items"][0]["ref"] == ref
    assert "chan-secret" not in json.dumps(board)
    one = relay_query("ticket", context=context, ref="owner/repo#1",
                      **WHO)
    assert one["ok"] and one["ticket"]["title"] == "login broken"
    missing = relay_query("ticket", context=context, ref="T-nope99",
                          **WHO)
    assert not missing["ok"] and missing["error_kind"] == "not_found"
    commented = relay_query("comment", context=context, ref=ref,
                            text="looking now", reporter="Sam", **WHO)
    assert commented["ok"] and commented["comment_id"] == 1
    github.add_human("owner/repo", 1, "any update?")
    synced = relay_query("sync", context=context, ref=ref, **WHO)
    assert synced["ok"] and synced["synced"] == 1
    assert synced["posted"] == 1  # human comment only, own echo skipped
    again = relay_query("sync", context=context, ref=ref, **WHO)
    assert again["posted"] == 0  # exactly once
    closed = relay_query("close", context=context, ref=ref, **WHO)
    assert closed["ok"]
    status = relay_query("status", context=context)
    assert status["stats"]["by_state"] == {"closed": 1}


def test_batch_lanes_and_pending_flush(tmp_path):
    github = FakeGitHub()
    context = ctx(tmp_path, github, sent=None)
    opened = relay_query("open_many", context=context, workers=0,
                         tickets=[
                             {"repo": "owner/repo", "title": "one",
                              "origin_chat": "discord:a"},
                             {"repo": "owner/repo", "title": "two",
                              "origin_chat": "discord:b"}], **WHO)
    assert opened["ok"] and opened["filed"] == 2
    refs = [i["ref"] for i in opened["items"]]
    posted = relay_query("post_many", context=context, comments=[
        {"ref": refs[0], "text": "hi", "author": "Sam"}], **WHO)
    assert posted["ok"] and posted["posted"] == 1
    github.add_human("owner/repo", 1, "ping")
    synced = relay_query("sync", context=context, **WHO)
    assert synced["ok"] and synced["synced"] == 2
    # No sender: the human comment queues as a pending post.
    board = relay_query("board", context=context, **WHO)
    assert sum(i["pending_posts"] for i in board["items"]) >= 1
    sent = []
    flushed = relay_query("pending", context=ctx(tmp_path, github, sent),
                          **WHO)
    assert flushed["ok"] and flushed["remaining"] == 0
    assert flushed["delivered"] >= 1 and sent
    closed = relay_query("close_many", context=context, refs=refs,
                         **WHO)
    assert closed["ok"] and closed["closed"] == 2
    refiled = relay_query("refile", context=context, **WHO)
    assert refiled["ok"] and refiled["refiled"] == 0


def test_garbage_types_refused_before_store(tmp_path):
    root = str(tmp_path)
    cases = [
        ("open", {"repo": "owner/repo", "title": "x",
                  "labels": "bug", **WHO}, "labels must be a list"),
        ("open", {"repo": "../escape", "title": "x", **WHO},
         "repo must look like"),
        ("open_many", {"tickets": "bare-string", **WHO},
         "tickets must be a non-empty list"),
        ("open_many", {"tickets": [{"repo": "o/r", "title": 5}], **WHO},
         "ticket title must be a string"),
        ("post_many", {"comments": [{"ref": "T-abc", "text": ""}],
                       **WHO}, "comment text must not be blank"),
        ("sync", {"refs": "T-abc", **WHO}, "refs must be a list"),
        ("sync", {"owner_lane": "false", **WHO},
         "owner_lane must be a boolean"),
        ("board", {"state": "bogus", **WHO}, "state must be"),
        ("board", {"limit": 0, **WHO}, "limit must be at least 1"),
        ("board", {}, "needs tenant_id and owner_id"),
        ("status", {"bogus": 1}, "unknown field"),
        ("status", {"root": "   "}, "root must not be blank"),
        ("audit", {"stale_after_s": True, **WHO},
         "stale_after_s must be an integer"),
    ]
    for action, fields, needle in cases:
        out = relay_query(action, **{"root": root, **fields})
        assert not out["ok"] and needle in out["error"], (action, out)
    assert not os.path.exists(tmp_path / "relay")


def test_corrupt_and_symlink_store_never_emptied(tmp_path):
    root = tmp_path / "home"
    context = ctx(root, FakeGitHub(), [])
    relay_query("open", context=context, repo="owner/repo",
                title="x", **WHO)
    store = root / "relay" / "tickets.json"
    store.write_text("{damaged", encoding="utf-8")
    out = relay_query("status", root=str(root))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "refusing to empty" in out["error"]
    assert store.read_text(encoding="utf-8") == "{damaged"
    assert not list((root / "relay").glob("*.corrupt-*"))
    link_home = tmp_path / "linkhome"
    link_home.mkdir()
    (link_home / "relay").symlink_to(root / "relay")
    out = relay_query("status", root=str(link_home))
    assert not out["ok"] and out["error_kind"] == "refused"
    assert "symlink" in out["error"]
    assert str(tmp_path) not in out["error"]


def test_scoped_reads_command_and_not_connected(tmp_path):
    root = str(tmp_path)
    for action in ("board", "audit", "metrics", "learning", "health"):
        out = relay_query(action, root=root, **WHO)
        assert out["ok"], (action, out)
    assert not os.path.exists(tmp_path / "relay")
    audit = relay_query("audit", root=root, stale_after_s=0, **WHO)
    assert audit["ok"] and audit["audit"]["stale_open"] == []
    cmd = relay_query("command", root=root, text="ticket list", **WHO)
    assert cmd["ok"] and cmd["action"] == "board" and cmd["total"] == 0
    bad = relay_query("command", root=root, text="dance now", **WHO)
    assert not bad["ok"] and "not a relay command" in bad["error"]
    # No GitHub credential in this context: named, never fabricated.
    context = SimpleNamespace(
        settings=SimpleNamespace(home_path=root), _ticket_github=None)
    out = relay_query("open", context=context, repo="owner/repo",
                      title="x", **WHO)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert "not connected" in out["error"]
    assert not os.path.exists(tmp_path / "relay")


def test_blank_nm_home_never_cwd_and_sibling_fixes(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NM_HOME", "   ")
    monkeypatch.delenv("NOMORALS_HOME", raising=False)
    out = relay_query("board", **WHO)
    assert out["ok"] and out["total"] == 0
    assert not os.path.exists(tmp_path / ".nomorals")
    from nomorals.relay.store import TicketLink, ticket_relay_path
    path = ticket_relay_path(SimpleNamespace(home_path="   "))
    assert str(path).startswith(str(tmp_path))
    link = TicketLink.from_dict({
        "ref": "T-x", "repo": "o/r", "issue_number": True,
        "pending_posts": "one queued post",
        "seen_comment_ids": "42",
        "failures": {"kind": "sync", "reason": "boom"}})
    assert link.pending_posts == ["one queued post"]  # never char-split
    assert link.seen_comment_ids == ["42"]
    assert link.failures == [{"kind": "sync", "reason": "boom"}]
    assert link.issue_number == 0  # bool is not an issue number


def test_endpoint_post_only_and_cli_shapes(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.api.devon_endpoints import (ROUTES, ROUTE_DOCS,
                                              DevonEndpoints, HttpError)
    assert ("GET", "/v1/devon/relay", "devon_relay") in ROUTES
    assert ("POST", "/v1/devon/relay", "devon_relay") in ROUTES
    assert "GET /v1/devon/relay" in ROUTE_DOCS
    assert "POST /v1/devon/relay" in ROUTE_DOCS
    svc = object.__new__(DevonEndpoints)

    def req(method, query=None, body=None):
        return SimpleNamespace(
            handler=SimpleNamespace(command=method),
            query=query or {}, json=lambda: body or {})

    status, _ct, raw = svc.h_devon_relay(req("GET", {"action": "status"}))
    assert status == 200 and json.loads(raw)["stats"]["tickets"] == 0
    assert not os.path.exists(tmp_path / "relay")
    with pytest.raises(HttpError) as exc:
        svc.h_devon_relay(req("GET", {"action": "open"}))
    assert exc.value.status == 400
    with pytest.raises(HttpError):
        svc.h_devon_relay(req("GET", {"action": "board",
                                      "tenant_id": "t1"}))
    with pytest.raises(HttpError):
        svc.h_devon_relay(req("POST", body={
            "action": "sync", "owner_lane": "false", **WHO}))
    status, _ct, raw = svc.h_devon_relay(req("POST", body={
        "action": "board", **WHO}))
    assert status == 200
    assert "tenant-secret" not in raw.decode()
    from nomorals.relay.__main__ import main
    assert main(["status", "--root", str(tmp_path)]) == 0
    assert main(["board", "--root", str(tmp_path), "--tenant",
                 "tenant-secret", "--owner", "alice-secret"]) == 0
    assert main(["health"]) == 0  # legacy proof verb preserved
