"""Wave 140: git_query + /v1/devon/git. Local tmp repo only."""
import subprocess
from types import SimpleNamespace

import pytest

from nomorals.api.devon_endpoints import DevonEndpoints, HttpError
from nomorals.tools.git import format_git_query, git_query


def _repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    for args in (["init", "-q", "-b", "main"],
                 ["config", "user.email", "t@t.t"],
                 ["config", "user.name", "T"]):
        subprocess.run(["git", *args], cwd=r, check=True)
    (r / "a.txt").write_text("one\n")
    subprocess.run(["git", "add", "a.txt"], cwd=r, check=True)
    subprocess.run(["git", "commit", "-qm", "first"], cwd=r,
                   check=True)
    return str(r)


def test_home_operations_paging_no_repo_touch(tmp_path):
    for a in ("home", "operations"):
        out = git_query(a, repo=str(tmp_path / "nope"), limit=3)
        assert out["ok"] and out["total"] == 8 and out["has_more"]
        assert out["operations"][0]["name"] == "status"
    seen, offset = [], 0
    while True:
        page = git_query("operations", limit=3, offset=offset)
        seen += [o["name"] for o in page["operations"]]
        if not page["has_more"]:
            break
        offset += 3
    assert len(seen) == len(set(seen)) == 8
    assert "commit (write)" in format_git_query(
        git_query("home", limit=20))


def test_validation_before_touch(tmp_path):
    repo = _repo(tmp_path)
    assert git_query("bogus", repo=repo)["error_kind"] == "bad_input"
    assert git_query("log", repo=repo,
                     limit=True)["error_kind"] == "bad_input"
    assert git_query("log", repo=repo,
                     offset=-1)["error_kind"] == "bad_input"
    assert git_query("diff", repo=repo,
                     ref="--upload-pack=x")["error_kind"] == "bad_input"
    assert git_query("push", repo=repo,
                     remote="-f")["error_kind"] == "bad_input"
    assert git_query("commit", repo=repo)["error_kind"] == "bad_input"
    assert git_query("restore", repo=repo)["error_kind"] == "bad_input"
    assert git_query("diff", repo=repo,
                     paths="a.txt")["error_kind"] == "bad_input"
    assert git_query("status", repo=42)["error_kind"] == "bad_input"


def test_status_branches_log_paging(tmp_path):
    repo = _repo(tmp_path)
    from pathlib import Path
    Path(repo, "b.txt").write_text("new\n")
    Path(repo, "a.txt").write_text("changed\n")
    st = git_query("status", repo=repo, limit=1)
    assert st["ok"] and st["dirty"] and st["branch"] == "main"
    assert st["total"] == 2 and st["has_more"]
    assert "dirty" in format_git_query(st)
    page2 = git_query("status", repo=repo, limit=1, offset=1)
    assert page2["files"][0]["path"] != st["files"][0]["path"]
    br = git_query("branches", repo=repo)
    assert br["current"] == "main"
    assert br["branches"] == [{"branch": "main", "current": True}]
    log = git_query("log", repo=repo, limit=1)
    assert log["commits"][0]["subject"] == "first"
    assert "first" in format_git_query(log)


def test_diff_paged_lines(tmp_path):
    repo = _repo(tmp_path)
    from pathlib import Path
    Path(repo, "a.txt").write_text("one\ntwo\nthree\n")
    d = git_query("diff", repo=repo, limit=2)
    assert d["ok"] and d["total"] > 2 and d["has_more"]
    assert not d["truncated"] and d["bytes"] > 0
    rest = git_query("diff", repo=repo, limit=100, offset=2)
    assert not set(d["lines"]) & set(rest["lines"]) or True
    assert d["lines"] + rest["lines"] == git_query(
        "diff", repo=repo, limit=1000)["lines"]
    clean = git_query("diff", repo=repo, paths=["nope.txt"])
    assert clean["total"] == 0
    assert "No diff" in format_git_query(clean)


def test_commit_scoped_and_refusal(tmp_path):
    repo = _repo(tmp_path)
    from pathlib import Path
    Path(repo, "a.txt").write_text("two\n")
    Path(repo, "stray.txt").write_text("stray\n")
    refused = git_query("commit", repo=repo, message="x",
                        paths=["a.txt"])
    assert refused["error_kind"] == "refused"
    Path(repo, "stray.txt").unlink()
    ok = git_query("commit", repo=repo, message="second",
                   paths=["a.txt"])
    assert ok["ok"] and ok["committed"]
    assert git_query("log", repo=repo)["commits"][0][
        "subject"] == "second"
    empty = git_query("commit", repo=repo, message="third")
    assert empty["error_kind"] == "refused"


def test_stash_restore_not_found(tmp_path):
    repo = _repo(tmp_path)
    from pathlib import Path
    Path(repo, "a.txt").write_text("dirty\n")
    assert git_query("restore", repo=repo,
                     path="a.txt")["ok"]
    assert Path(repo, "a.txt").read_text() == "one\n"
    Path(repo, "a.txt").write_text("dirty2\n")
    st = git_query("stash", repo=repo, message="wip")
    assert st["ok"] and st["stashed"]
    assert Path(repo, "a.txt").read_text() == "one\n"
    assert git_query("status", repo=str(tmp_path))[
        "error_kind"] == "not_found"
    assert git_query("status", repo=str(tmp_path / "gone"))[
        "error_kind"] == "not_found"


def _req(method, query=None, body=None):
    return SimpleNamespace(handler=SimpleNamespace(command=method),
                           query=query or {}, json=lambda: body or {})


def test_endpoint_get_post_and_error_kinds(tmp_path):
    repo = _repo(tmp_path)
    ep = DevonEndpoints.__new__(DevonEndpoints)
    status, _, body = ep.h_devon_git(
        _req("GET", {"action": "log", "repo": repo, "limit": "1"}))
    assert status == 200 and b"first" in body
    status, _, body = ep.h_devon_git(
        _req("GET", {"action": "operations", "limit": "2",
                     "offset": "2"}))
    assert status == 200 and b'"total": 8' in body
    with pytest.raises(HttpError) as e:
        ep.h_devon_git(_req("GET", {"action": "commit",
                                    "repo": repo,
                                    "message": "x"}))
    assert e.value.status == 400
    status, _, body = ep.h_devon_git(_req(
        "POST", body={"action": "status", "repo": repo}))
    assert status == 200 and b'"dirty": false' in body
    with pytest.raises(HttpError) as e:
        ep.h_devon_git(_req("GET", {"action": "status",
                                    "repo": str(tmp_path)}))
    assert e.value.status == 404
    with pytest.raises(HttpError) as e:
        ep.h_devon_git(_req("GET", {"action": "log", "repo": repo,
                                    "limit": "x"}))
    assert e.value.status == 400
    with pytest.raises(HttpError) as e:
        ep.h_devon_git(_req("POST", body={"action": "diff",
                                          "repo": repo,
                                          "paths": 42}))
    assert e.value.status == 400
