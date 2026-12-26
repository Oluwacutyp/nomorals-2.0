"""Wave 228: goals parity composition."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.goals import GoalTracker
from nomorals.goals.query import (
    GOALS_QUERY_ACTIONS, goals_is_write, goals_query)
from nomorals.storage.db import Database


def _ctx(tmp_path):
    return SimpleNamespace(
        settings=SimpleNamespace(home_path=str(tmp_path)))


def test_catalogue_missing_store_creates_nothing(
        tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    out = goals_query("actions", context=ctx, limit=5)
    assert out["ok"] and out["count"] == 5
    assert out["total"] == len(GOALS_QUERY_ACTIONS) == 27
    names = []
    for offset in range(0, 27, 5):
        page = goals_query("actions", context=ctx, limit=5,
                           offset=offset)
        names += [r["name"] for r in page["catalogue"]]
    assert names == list(GOALS_QUERY_ACTIONS)
    for write in ("add", "update", "complete", "checkin",
                  "class", "define_class", "remove_class",
                  "set_status", "delete"):
        assert goals_is_write(write)
    assert not goals_is_write("list")
    assert not goals_is_write(42)
    status = goals_query("status", context=ctx)
    assert status["ok"] and status["total_goals"] == 0
    assert status["ready"] is False
    assert goals_query("list", context=ctx)["total"] == 0
    assert goals_query("board", context=ctx)["ok"]
    assert goals_query("classes", context=ctx)["total"] >= 10
    assert goals_query("audit", context=ctx)["ok"]
    missing = goals_query("show", context=ctx, ref="goal_nope")
    assert missing["error_kind"] == "not_found"
    assert "goal_nope" not in missing["error"]
    assert list(tmp_path.iterdir()) == []
    monkeypatch.setenv("NM_HOME", str(tmp_path / "env"))
    monkeypatch.setenv("NOMORALS_HOME", str(tmp_path / "legacy"))
    assert goals_query("home")["home"] == str(tmp_path / "env")
    monkeypatch.setenv("NM_HOME", "  ")
    assert goals_query("home")["home"] == str(
        tmp_path / "legacy")
    assert list(tmp_path.iterdir()) == []


def test_validation_before_store_touched(tmp_path):
    class Exploding:
        db = None

        def list_goals(self, *a, **k):
            raise AssertionError("store touched")

    bad = [
        dict(action=42), dict(action="explode"),
        dict(action="actions", limit=0),
        dict(action="actions", limit=True),
        dict(action="actions", limit="false"),
        dict(action="list", offset=-1),
        dict(action="status", ref="x"),
        dict(action="search"),
        dict(action="search", query=["house"]),
        dict(action="search", query="x",
             include_archived="false"),
        dict(action="show"),
        dict(action="show", ref=42),
        dict(action="add"),
        dict(action="add", title="x", tags="finance"),
        dict(action="add", title="x", tags=[42]),
        dict(action="add", title="x", priority=True),
        dict(action="add", title="x", priority="high"),
        dict(action="add", title="x", kind="quest"),
        dict(action="checkin", ref="x", progress="false"),
        dict(action="checkin", ref="x", progress=True),
        dict(action="checkin", ref="x", progress=101),
        dict(action="update", ref="x"),
        dict(action="update", ref="x",
             clear_target_date="false"),
        dict(action="update", ref="x", target_date=0,
             clear_target_date=True),
        dict(action="delete", ref="x"),
        dict(action="delete", ref="x", confirm="false"),
        dict(action="set_status", ref="x", status="all"),
        dict(action="list", status="bogus"),
        dict(action="due", within_days=-1),
        dict(action="list", home="  "),
        dict(action="list", user_id="  "),
        dict(action="define_class", class_id="garden",
             title="Garden", milestone_templates="water"),
    ]
    for kwargs in bad:
        out = goals_query(tracker=Exploding(), **kwargs)
        assert not out["ok"], kwargs
        assert out["error_kind"] == "bad_input", kwargs
    # Organ garbage types refuse by name too.
    tracker = GoalTracker(Database(":memory:"))
    with pytest.raises(ValueError):
        asyncio.run(tracker.create("owner", 42))
    with pytest.raises(ValueError):
        asyncio.run(tracker.create("  ", "Title"))
    with pytest.raises(ValueError):
        asyncio.run(tracker.create(
            "owner", "Title", tags="finance"))
    with pytest.raises(ValueError):
        asyncio.run(tracker.create(
            "owner", "Title", priority=True))
    goal = asyncio.run(tracker.create("owner", "Real goal"))
    with pytest.raises(ValueError):
        asyncio.run(tracker.update(
            goal.goal_id, clear_target_date="false"))
    with pytest.raises(ValueError):
        asyncio.run(tracker.update_progress(goal.goal_id, True))
    with pytest.raises(ValueError):
        asyncio.run(tracker.check_in(goal.goal_id, progress="50"))
    with pytest.raises(ValueError):
        asyncio.run(tracker.list_goals("owner", status="bogus"))
    with pytest.raises(ValueError):
        asyncio.run(tracker.list_goals("owner", limit=0))
    with pytest.raises(ValueError):
        asyncio.run(tracker.search_goals("owner", ["x"]))
    with pytest.raises(ValueError):
        tracker.define_class("garden", "Garden",
                             milestone_templates="water")
    with pytest.raises(ValueError):
        tracker.define_class(42, "Garden")


def test_write_read_search_paged(tmp_path):
    ctx = _ctx(tmp_path)
    added = goals_query("add", context=ctx,
                        title="Save for a house",
                        tags=["money"], priority=3,
                        target_date=0)
    assert added["ok"] and added["goal_class"] == "finance"
    assert added["suggested"] is True
    assert added["goal"]["tags"] == ["money"]
    assert added["goal"]["target_date"] == 0
    assert added["milestones"]
    for title in ("Learn Python deeply", "Learn Spanish daily",
                  "Run a marathon"):
        assert goals_query("add", context=ctx,
                           title=title)["ok"]
    page1 = goals_query("list", context=ctx, limit=2)
    assert page1["count"] == 2 and page1["total"] == 4
    assert page1["has_more"]
    page2 = goals_query("list", context=ctx, limit=2, offset=2)
    ids = [g["goal_id"] for g in page1["goals"] + page2["goals"]]
    assert len(set(ids)) == 4
    found = goals_query("search", context=ctx, query="learn")
    assert found["total"] == 2
    # Ambiguous title part is named, never folded into not-found.
    amb = goals_query("show", context=ctx, ref="Learn")
    assert not amb["ok"] and amb["error_kind"] == "refused"
    assert amb["ambiguous"] and amb["matches"] == 2
    shown = goals_query("show", context=ctx, ref="marathon")
    assert shown["ok"] and shown["reading"]["basis"]
    checked = goals_query("checkin", context=ctx, ref="marathon",
                          progress=0, note="day one")
    assert checked["ok"] and checked["goal"]["progress"] == 0
    history = goals_query("history", context=ctx, ref="marathon")
    assert history["total"] >= 2
    updated = goals_query("update", context=ctx, ref="marathon",
                          title="Run a marathon this year",
                          priority=0)
    assert updated["ok"] and updated["goal"]["priority"] == 0
    defined = goals_query(
        "define_class", context=ctx, class_id="gardening",
        title="Gardening", milestone_templates=["first sprout"])
    assert defined["ok"]
    refiled = goals_query("class", context=ctx, ref="marathon",
                          goal_class="gardening")
    assert refiled["ok"] and refiled["goal_class"] == "gardening"
    in_use = goals_query("remove_class", context=ctx,
                         class_id="gardening")
    assert not in_use["ok"] and in_use["error_kind"] == "refused"
    done = goals_query("complete", context=ctx, ref="house")
    assert done["ok"] and done["goal"]["status"] == "completed"
    assert goals_query("list", context=ctx)["total"] == 3
    assert goals_query("list", context=ctx,
                       status="all")["total"] == 4
    paused = goals_query("set_status", context=ctx,
                         ref="Python", status="paused")
    assert paused["ok"] and paused["status_value"] == "paused"
    for action in ("board", "briefing", "review", "focus",
                   "checkins", "due", "audit", "health",
                   "status"):
        out = goals_query(action, context=ctx)
        assert out["ok"], (action, out)
    deleted = goals_query("delete", context=ctx, ref="Spanish",
                          confirm=True)
    assert deleted["ok"]
    assert goals_query("search", context=ctx,
                       query="Spanish")["total"] == 0


def test_user_scoping_privacy(tmp_path):
    ctx = _ctx(tmp_path)
    mine = goals_query("add", context=ctx, title="Owner secret goal")
    assert mine["ok"]
    other = goals_query("list", context=ctx, user_id="tenant-2")
    assert other["total"] == 0
    leaked = goals_query("show", context=ctx, user_id="tenant-2",
                         ref=mine["id"])
    assert not leaked["ok"]
    assert leaked["error_kind"] == "not_found"
    assert "secret" not in leaked["error"]
    assert goals_query("search", context=ctx, user_id="tenant-2",
                       query="secret")["total"] == 0
    theirs = goals_query("add", context=ctx, user_id="tenant-2",
                         title="Tenant goal")
    assert theirs["ok"]
    assert goals_query("list", context=ctx)["total"] == 1
    assert goals_query("list", context=ctx,
                       user_id="tenant-2")["total"] == 1


def test_symlink_and_corrupt_store_named(tmp_path):
    outside = tmp_path / "outside.db"
    outside.write_bytes(b"not a database")
    link_home = tmp_path / "linkhome"
    link_home.mkdir()
    (link_home / "nomorals.db").symlink_to(outside)
    refused = goals_query("list", context=_ctx(link_home))
    assert not refused["ok"]
    assert refused["error_kind"] == "refused"
    assert str(outside) not in refused["error"]
    refused = goals_query("add", context=_ctx(link_home),
                          title="Nope")
    assert refused["error_kind"] == "refused"
    assert outside.read_bytes() == b"not a database"
    # Corrupt database: named unavailable, left byte-for-byte
    # untouched, never read as a fabricated empty store.
    corrupt_home = tmp_path / "corrupt"
    corrupt_home.mkdir()
    (corrupt_home / "nomorals.db").write_bytes(b"\x00garbage" * 64)
    before = (corrupt_home / "nomorals.db").read_bytes()
    out = goals_query("status", context=_ctx(corrupt_home))
    assert not out["ok"] and out["error_kind"] == "unavailable"
    out = goals_query("add", context=_ctx(corrupt_home),
                      title="Nope")
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert (corrupt_home / "nomorals.db").read_bytes() == before


def test_surfaces_delegate_legacy_shapes(tmp_path, capsys):
    db = Database(str(tmp_path / "nomorals.db"))
    ctx = SimpleNamespace(db=db)
    # Brain tool.
    from nomorals.tools.goalclass import register

    class Registry:
        context = ctx

        def register(self, name, **kwargs):
            def deco(fn):
                self.fn = fn
                return fn
            return deco

    registry = Registry()
    register(registry)
    brain = registry.fn
    created = brain("create", title="Save for a house")
    assert created["ok"] and created["goal_class"] == "finance"
    assert created["milestones"]
    board = brain("list")
    assert board["ok"] and board["goals"]
    assert "Save for a house" in board["board"]
    assert brain("progress", ref="house")["reading"]["basis"]
    assert brain("checkin", ref="house",
                 progress="40%")["ok"]
    assert brain("classes")["classes"]
    assert brain("search", query="house")["total"] == 1
    assert not brain("bogus")["ok"]
    assert not brain("list", limit="false")["ok"]
    assert not brain(42)["ok"]
    missing = brain("progress", ref="nope")
    assert "no single goal matches 'nope'" in missing["error"]
    # CLI.
    from nomorals.cmdline.commands.goals import _cmd_goals

    def cli(action="list", arg="", arg2="", **extra):
        fields = dict(action=action, arg=arg, arg2=arg2,
                      title="", goal_class="", progress="",
                      note="", user="owner", query="",
                      limit="", offset="", confirm=False,
                      json=False)
        fields.update(extra)
        args = SimpleNamespace(**fields)
        rc = _cmd_goals(args, ctx)
        return rc, capsys.readouterr().out

    rc, out = cli()
    assert rc == 0 and "Save for a house" in out
    rc, out = cli("add", "Learn Python deeply")
    assert rc == 0 and "created goal_" in out
    rc, out = cli("search", query="python")
    assert rc == 0 and "Learn Python" in out
    rc, out = cli("status")
    assert rc == 0 and "Goals" in out
    rc, out = cli("progress", "nope")
    assert rc == 0 and "no single goal matches 'nope'" in out
    rc, out = cli("complete", "Python")
    assert rc == 0 and "completed" in out
    rc, out = cli("delete", "house")
    assert rc == 1 and "confirm" in out
    # Chat board (Telegram + WhatsApp share this handler).
    from nomorals.agents.partner.runtime_system import (
        RuntimeSystemMixin)

    class Chat(RuntimeSystemMixin):
        context = ctx

    chat = Chat()
    reply = chat._control_goals("")
    text = getattr(reply, "text", reply)
    assert "Save for a house" in str(text)
    assert "filed" in chat._control_goals(
        "add Run a marathon in health")
    assert "marathon" in chat._control_goals("search marathon")
    assert "Goals" in chat._control_goals("status")
    assert "no single goal matches" in chat._control_goals(
        "progress nope")
    assert "unknown goal class 'noscope'" in chat._control_goals(
        "list noscope")
    assert "completed" in chat._control_goals("complete marathon")
    assert "usage: /goals" in chat._control_goals("bogusverb")


def test_endpoint_get_post_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    ep = DevonEndpoints.__new__(DevonEndpoints)

    def call(command, src):
        request = SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=src if command == "GET" else {},
            json=lambda: src)
        return ep.h_devon_goals(request)

    status, _ctype, body = call("GET", {"action": "status"})
    assert status == 200
    payload = json.loads(body)
    assert payload["total_goals"] == 0
    assert payload["ready"] is False
    assert list(tmp_path.iterdir()) == []
    assert str(tmp_path) not in body.decode()
    for command, src, want in (
            ("GET", {"action": "add", "title": "secret"}, 400),
            ("GET", {"action": "delete", "ref": "x",
                     "confirm": "true"}, 400),
            ("GET", {"action": "status", "bogus": "1"}, 400),
            ("GET", {"action": "show", "ref": "goal_nope"}, 404),
            ("GET", {"action": "list", "limit": "0"}, 400),
            ("GET", {"action": "search", "query": "x",
                     "include_archived": "maybe"}, 400),
            ("POST", {"action": "add", "title": 42}, 400),
            ("POST", {"action": "add", "title": "x",
                      "tags": "finance"}, 400),
            ("POST", {"action": "checkin", "ref": "x",
                      "progress": "false"}, 400),
            ("POST", {"action": "delete", "ref": "x",
                      "confirm": "false"}, 400)):
        with pytest.raises(HttpError) as caught:
            call(command, src)
        assert caught.value.status == want, (command, src)
        assert "secret" not in str(caught.value)
    status, _ctype, body = call(
        "POST", {"action": "add", "title": "Save for a house",
                 "tags": ["money"]})
    assert status == 200
    payload = json.loads(body)
    assert payload["goal_class"] == "finance"
    assert "user_id" not in payload["goal"]
    assert str(tmp_path) not in body.decode()
    status, _ctype, body = call(
        "GET", {"action": "list", "limit": "1"})
    payload = json.loads(body)
    assert payload["count"] == 1 and payload["total"] == 1
    assert all("user_id" not in g for g in payload["goals"])
    status, _ctype, body = call(
        "POST", {"action": "checkin", "ref": "house",
                 "progress": 0})
    assert status == 200
    assert json.loads(body)["goal"]["progress"] == 0
