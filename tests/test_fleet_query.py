"""Wave 182: fleet parity composition."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.agents.fleet import FleetError, FleetStore
from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.fleet import (fleet_is_write, fleet_query,
                                  format_fleet_query)


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args],
                          capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _repo(root: Path, name: str = "repo") -> Path:
    repo = root / name
    repo.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    _git(repo, "config", "user.email", "fleet-test@example.invalid")
    _git(repo, "config", "user.name", "Fleet Test")
    (repo / "a.txt").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    return repo


def _writer(filename: str, content: str):
    def worker(root: Path, brief: str) -> dict:
        (root / filename).write_text(content, encoding="utf-8")
        return {"ok": True, "files": [filename], "output": "done",
                "error": ""}
    return worker


def _failing(root: Path, brief: str) -> dict:
    return {"ok": False, "files": [], "output": "",
            "error": "the worker refused the brief"}


def test_catalogue_and_states_paged_nothing_touched(tmp_path):
    seen = []
    for offset in range(0, 15, 4):
        out = fleet_query("actions", limit=4, offset=offset)
        assert out["ok"] and out["total"] == 15
        assert out["fleets"] is None  # no home: named, not invented
        seen += [r["name"] for r in out["catalogue"]]
    assert len(seen) == len(set(seen)) == 15
    assert out["post_only"] == ["create", "dispatch", "approve",
                                "cleanup", "recover"]
    assert fleet_is_write("approve") and fleet_is_write("merge")
    assert fleet_is_write("cleanup") and not fleet_is_write("board")
    states = []
    for offset in range(0, 5, 2):
        out = fleet_query("states", limit=2, offset=offset,
                          home=str(tmp_path / "never-created"))
        assert out["ok"] and out["total"] == 5
        states += [r["state"] for r in out["states"]]
    assert states == ["queued", "running", "review", "merged",
                      "failed"]
    assert not (tmp_path / "never-created").exists()
    assert "Fleet task states:" in format_fleet_query(
        fleet_query("states"))
    assert "Provenance:" in format_fleet_query(fleet_query("status"))
    assert not fleet_query("nope")["ok"]


def test_create_dispatch_board_review_approve_roundtrip(tmp_path):
    repo = _repo(tmp_path)
    home = str(tmp_path / "home")
    created = fleet_query("create", repo=str(repo), name="demo",
                          home=home)
    assert created["ok"] and created["fleet"]["name"] == "demo"
    fleet_id = created["fleet"]["fleet_id"]
    tasks = []
    for filename, worker in (("b.txt", _writer("b.txt", "bee\n")),
                             ("c.txt", _writer("c.txt", "cee\n")),
                             ("d.txt", _failing)):
        out = fleet_query("dispatch", fleet=fleet_id,
                          brief=f"add {filename}", wait=30,
                          home=home, worker=worker)
        assert out["ok"], out
        tasks.append(out["task"])
    assert [t["state"] for t in tasks] == ["review", "review",
                                           "failed"]
    ids = []
    for offset in (0, 2):
        out = fleet_query("tasks", fleet="demo", limit=2,
                          offset=offset, home=home)
        assert out["ok"] and out["total"] == 3
        ids += [r["task_id"] for r in out["tasks"]]
    assert len(ids) == len(set(ids)) == 3  # no repeat, no skip
    out = fleet_query("tasks", fleet=fleet_id, state="review",
                      home=home)
    assert out["total"] == 2
    board = fleet_query("board", fleet=fleet_id, limit=2, home=home)
    assert board["ok"] and board["total"] == 3
    assert board["columns"]["review"] == 2
    assert "[review] (2)" in board["text"]
    assert "add b.txt" in format_fleet_query(board)
    shown = fleet_query("show", task=tasks[0]["task_id"], home=home)
    assert shown["ok"] and shown["task"]["state"] == "review"
    review = fleet_query("review", task=tasks[0]["task_id"],
                         home=home)
    assert review["ok"] and "bee" in review["diff"]
    assert review["files"] == ["b.txt"] and review["total"] == 1
    merged = fleet_query("approve", task=tasks[0]["task_id"],
                         home=home)
    assert merged["ok"] and merged["task"]["state"] == "merged"
    assert (repo / "b.txt").read_text() == "bee\n"
    assert "Merged" in format_fleet_query(merged)
    again = fleet_query("approve", task=tasks[0]["task_id"],
                        home=home)
    assert not again["ok"] and again["error_kind"] == "refused"
    listed = fleet_query("list", home=home)
    assert listed["total"] == 1
    assert listed["fleets"][0]["tasks"] == 3
    status = fleet_query("status", home=home)
    assert status["fleets"] == 1
    assert status["tasks_by_state"]["merged"] == 1
    cleaned = fleet_query("cleanup", fleet=fleet_id, home=home)
    assert cleaned["ok"] and cleaned["removed"] == 1  # failed task
    assert cleaned["kept"] == 1  # the review task keeps its tree


def test_validation_before_store_touch(tmp_path):
    home = tmp_path / "untouched"
    repo = _repo(tmp_path)
    bad = [
        ("explode", {}, "bad_input"),
        ("list", {"limit": True}, "bad_input"),
        ("list", {"offset": -1}, "bad_input"),
        ("list", {"limit": 0}, "bad_input"),
        ("list", {"limit": 1.5}, "bad_input"),
        ("wait", {"task": "x", "wait": True}, "bad_input"),
        ("wait", {"task": "x", "wait": float("nan")}, "bad_input"),
        ("wait", {"task": "x", "wait": float("inf")}, "bad_input"),
        ("wait", {"task": "x", "wait": -1}, "bad_input"),
        ("tasks", {"fleet": "x", "state": "sleeping"}, "bad_input"),
        ("create", {}, "bad_input"),
        ("create", {"repo": 3}, "bad_input"),
        ("create", {"repo": str(repo), "base": "--upload-pack=x"},
         "bad_input"),
        ("create", {"repo": str(tmp_path / "ghost")}, "not_found"),
        ("dispatch", {"fleet": "x"}, "bad_input"),
        ("dispatch", {"brief": "do it"}, "bad_input"),
        ("dispatch", {"fleet": "x", "brief": "do it",
                      "worker": "not-callable"}, "bad_input"),
        ("review", {}, "bad_input"),
        ("approve", {"task": "  "}, "bad_input"),
        ("cleanup", {}, "bad_input"),
        ("show", {"task": 7}, "bad_input"),
    ]
    for act, kw, kind in bad:
        out = fleet_query(act, home=str(home), **kw)
        assert not out["ok"] and out["error_kind"] == kind, \
            (act, kw, out)
    assert not home.exists()  # the store was never touched


def test_confinement_and_honest_kinds(tmp_path):
    home = tmp_path / "home"
    inside = _repo(home / "workspace", "inside")
    outside = _repo(tmp_path, "outside")
    ctx = SimpleNamespace(settings=SimpleNamespace(
        home=str(home), workspace_dir=str(home / "workspace")))
    out = fleet_query("create", repo="inside", name="in",
                      context=ctx)
    assert out["ok"] and out["fleet"]["repo"] == str(inside)
    out = fleet_query("create", repo=str(outside), context=ctx)
    assert not out["ok"] and out["error_kind"] == "refused"
    # a fleet created over an outside repo (brain parity) cannot
    # be approved from the workspace-confined surface
    created = fleet_query("create", repo=str(outside), name="out",
                          home=str(home))
    assert created["ok"]
    dispatched = fleet_query(
        "dispatch", fleet=created["fleet"]["fleet_id"],
        brief="add b.txt", wait=30, home=str(home),
        worker=_writer("b.txt", "bee\n"))
    assert dispatched["task"]["state"] == "review"
    out = fleet_query("approve", task=dispatched["task"]["task_id"],
                      context=ctx)
    assert not out["ok"] and out["error_kind"] == "refused"
    assert not (outside / "b.txt").exists()
    # dispatch with no agent context/worker: unavailable, and no
    # stillborn task is created
    out = fleet_query("dispatch", fleet="in", brief="add x.txt",
                      context=ctx)
    assert not out["ok"] and out["error_kind"] == "unavailable"
    assert fleet_query("tasks", fleet="in",
                       context=ctx)["total"] == 0
    # unknown refs are not_found, ambiguous names bad_input
    out = fleet_query("board", fleet="ghost", home=str(home))
    assert not out["ok"] and out["error_kind"] == "not_found"
    out = fleet_query("show", task="ghost", home=str(home))
    assert not out["ok"] and out["error_kind"] == "not_found"
    for _ in range(2):
        fleet_query("create", repo=str(inside), name="twin",
                    home=str(home))
    out = fleet_query("board", fleet="twin", home=str(home))
    assert not out["ok"] and out["error_kind"] == "bad_input"
    # no home at all: store reads are unavailable
    out = fleet_query("list")
    assert not out["ok"] and out["error_kind"] == "unavailable"
    # a directory that is not a git repo is bad_input, not faked
    plain = tmp_path / "plain"
    plain.mkdir()
    out = fleet_query("create", repo=str(plain), home=str(home))
    assert not out["ok"] and out["error_kind"] == "bad_input"


def test_organ_garbage_root_fixes(tmp_path):
    repo = _repo(tmp_path)
    store = FleetStore(tmp_path / "fleet")
    # garbage types are FleetErrors, never crashes
    for call in (
            lambda: store.create_fleet(3, repo),
            lambda: store.create_fleet("x", 3),
            lambda: store.create_fleet("x", repo, base=3),
            lambda: store.resolve_fleet(3),
            lambda: store.resolve_task(3),
            lambda: store.wait("x", timeout=float("nan")),
            lambda: store.wait("x", timeout=True),
            lambda: FleetStore(3)):
        with pytest.raises(FleetError):
            call()
    # a fleet over a repo subdirectory canonicalises to the root,
    # so approve applies root-relative paths in the right place
    sub = repo / "pkg"
    sub.mkdir()
    fleet = store.create_fleet("sub", sub)
    assert fleet["repo"] == str(repo)
    def worker(root, brief):
        (root / "pkg").mkdir(exist_ok=True)
        (root / "pkg" / "b.txt").write_text("bee\n")
        return {"ok": True, "files": ["pkg/b.txt"],
                "output": "", "error": ""}
    task = store.dispatch(fleet["fleet_id"], "add pkg/b.txt",
                          worker=worker, run_sync=True)
    assert task["state"] == "review"
    assert store.approve(task["task_id"])["state"] == "merged"
    assert (repo / "pkg" / "b.txt").read_text() == "bee\n"
    # a second approve racing the first refuses
    task2 = store.dispatch(fleet["fleet_id"], "add c.txt",
                           worker=_writer("c.txt", "cee\n"),
                           run_sync=True)
    store._approving.add(task2["task_id"])
    with pytest.raises(FleetError, match="already being approved"):
        store.approve(task2["task_id"])
    store._approving.discard(task2["task_id"])
    # non-JSON-serializable worker results do not strand the task
    def odd(root, brief):
        (root / "d.txt").write_text("dee\n")
        return {"ok": True, "files": [Path("d.txt")],
                "output": Path("d.txt"), "error": ""}
    task3 = store.dispatch(fleet["fleet_id"], "add d.txt",
                           worker=odd, run_sync=True)
    assert task3["state"] == "review"
    # corrupt records are skipped, never crash the board
    bad_dir = store.root / "fleet-corrupt"
    (bad_dir / "tasks").mkdir(parents=True)
    (bad_dir / "fleet.json").write_text(json.dumps(
        {"fleet_id": "fleet-corrupt", "repo": 3}))
    (bad_dir / "tasks" / "task-x.json").write_text(json.dumps(
        {"task_id": "task-x", "fleet_id": "fleet-corrupt",
         "state": "sleeping"}))
    assert store._load_fleet("fleet-corrupt") is None
    assert all(f["fleet_id"] != "fleet-corrupt"
               for f in store.list_fleets())
    # a ref cannot read a fleet.json outside the fleet home
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "fleet.json").write_text(json.dumps(
        {"fleet_id": "elsewhere", "name": "sneaky",
         "repo": str(repo), "base_revision": "abc"}))
    with pytest.raises(FleetError):
        store.resolve_fleet("../elsewhere")
    # cleanup keeps the pointer when removal fails, so it retries
    failed = store.dispatch(fleet["fleet_id"], "refuse me",
                            worker=_failing, run_sync=True)
    assert failed["state"] == "failed" and failed["worktree"]
    import nomorals.agents.fleet as fleet_mod
    real_remove = fleet_mod.remove_worktree
    fleet_mod.remove_worktree = lambda *a, **k: False
    try:
        result = store.cleanup(fleet["fleet_id"])
    finally:
        fleet_mod.remove_worktree = real_remove
    assert result["removed"] == 0 and result["kept"] >= 1
    kept = store.resolve_task(failed["task_id"])
    assert kept.worktree == failed["worktree"]


def test_endpoint_reads_and_post_only(tmp_path, monkeypatch):
    home = tmp_path / "home"
    repo = _repo(home / "workspace", "inside")
    _repo(tmp_path, "outside")
    monkeypatch.setenv("NM_HOME", str(home))
    svc = object.__new__(DevonEndpoints)

    def req(query=None, body=None, command="GET"):
        return SimpleNamespace(
            handler=SimpleNamespace(command=command),
            query=query or {}, json=lambda: body or {})

    status, _ctype, raw = svc.h_devon_fleet(
        req({"action": "states", "limit": "2"}))
    out = json.loads(raw)
    assert status == 200 and out["count"] == 2 and out["total"] == 5
    for act in ("create", "dispatch", "approve", "cleanup",
                "recover"):
        with pytest.raises(HttpError) as exc:  # POST-only
            svc.h_devon_fleet(req({"action": act, "repo": "inside",
                                   "fleet": "x", "task": "y",
                                   "brief": "do it"}))
        assert exc.value.status == 400
    status, _ctype, raw = svc.h_devon_fleet(req(
        body={"action": "create", "repo": "inside", "name": "web"},
        command="POST"))
    out = json.loads(raw)
    assert status == 200 and out["fleet"]["repo"] == str(repo)
    fleet_id = out["fleet"]["fleet_id"]
    with pytest.raises(HttpError) as exc:  # workspace escape
        svc.h_devon_fleet(req(
            body={"action": "create",
                  "repo": str(tmp_path / "outside")},
            command="POST"))
    assert exc.value.status == 403
    with pytest.raises(HttpError) as exc:  # no agent context here
        svc.h_devon_fleet(req(
            body={"action": "dispatch", "fleet": fleet_id,
                  "brief": "add b.txt"}, command="POST"))
    assert exc.value.status == 503
    with pytest.raises(HttpError) as exc:  # bool limit
        svc.h_devon_fleet(req(
            body={"action": "list", "limit": True}, command="POST"))
    assert exc.value.status == 400
    with pytest.raises(HttpError) as exc:  # unknown fleet
        svc.h_devon_fleet(req({"action": "board", "fleet": "ghost"}))
    assert exc.value.status == 404
    # a task dispatched where the agent lives merges from here
    dispatched = fleet_query("dispatch", fleet=fleet_id,
                             brief="add b.txt", wait=30,
                             home=str(home),
                             worker=_writer("b.txt", "bee\n"))
    task_id = dispatched["task"]["task_id"]
    status, _ctype, raw = svc.h_devon_fleet(
        req({"action": "review", "task": task_id}))
    assert status == 200 and "bee" in json.loads(raw)["diff"]
    status, _ctype, raw = svc.h_devon_fleet(req(
        body={"action": "approve", "task": task_id},
        command="POST"))
    assert status == 200
    assert json.loads(raw)["task"]["state"] == "merged"
    assert (repo / "b.txt").read_text() == "bee\n"
    from nomorals.api.devon_endpoints import ROUTES, ROUTE_DOCS
    assert ("GET", "/v1/devon/fleet", "devon_fleet") in ROUTES
    assert ("POST", "/v1/devon/fleet", "devon_fleet") in ROUTES
    assert "GET /v1/devon/fleet" in ROUTE_DOCS
    assert "POST /v1/devon/fleet" in ROUTE_DOCS


def test_brain_tool_parity_and_format(tmp_path):
    from nomorals.tools.fleet import register

    repo = _repo(tmp_path)
    ctx = SimpleNamespace(settings=SimpleNamespace(
        home=str(tmp_path / "home")))
    registered = {}

    class _Deco:
        context = ctx

        def register(self, name, **_kw):
            def deco(fn):
                registered[name] = fn
                return fn
            return deco

    register(_Deco())
    tool = registered["fleet"]
    # garbage is a named error and creates no fleet home
    assert not tool(action="explode")["ok"]
    assert not tool(action=3)["ok"]
    assert not tool(action="dispatch", fleet="x",
                    brief="do it", wait=float("nan"))["ok"]
    assert not (tmp_path / "home").exists()
    created = tool(action="create", repo=str(repo), name="brain")
    assert created["fleet_id"]
    listed = fleet_query("list", home=str(tmp_path / "home"))
    assert listed["ok"] and listed["total"] == 1
    assert listed["fleets"][0]["fleet_id"] == created["fleet_id"]
    text = format_fleet_query(listed)
    assert "brain" in text and "Provenance:" in text
    board = tool(action="board", fleet="brain")
    assert "[review] (0)" in board["text"]
    assert format_fleet_query(
        {"ok": False, "error": "no fleet 'x'"}) == \
        "Fleet: no fleet 'x'"
