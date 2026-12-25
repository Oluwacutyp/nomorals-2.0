"""First-class git operations for agents and the ``nm code`` CLI.

Read operations (status, diff, log, branch) are always available.
Write operations (commit, push, stash, restore) go through the registry's
existing approval surface — ``confirm=True`` on the tool spec — and never
auto-commit: :func:`git_commit` refuses when the tree has dirty changes
outside the explicitly scoped ``paths``.

All commands run with a timeout and return structured results; failures are
:class:`ToolError`\\ s, never tracebacks.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from ..core.errors import ToolError, ValidationError
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..core.policy import Capability

__all__ = [
    "git_status",
    "git_diff",
    "git_log",
    "git_branch",
    "git_commit",
    "git_push",
    "git_stash",
    "restore",
    "git_query",
    "format_git_query",
    "GIT_QUERY_ACTIONS",
]

_log = get_logger(__name__)

_DEFAULT_TIMEOUT = 60
#: Most diff characters returned; larger diffs are truncated
#: with a note. Registered cap (slice 25); 0 = the whole diff.
_DIFF_CAP = register_cap(
    "NM_TOOLS_GIT_DIFF_CAP", 50_000, area="tools",
    what="most diff characters returned by git_diff (0 = unlimited)",
)


def _reject_option(value: Any, field: str) -> None:
    """Option-injection guard (Dec-11 git reference: the model-facing
    guards stay even though hostile-repo hardening was dropped). A
    model-supplied value that starts with ``-`` would be parsed by
    git as an option (``--upload-pack=<cmd>``, ``-f``, ...) instead
    of the ref/remote/branch it claims to be. Values passed after
    ``--`` (paths) or as an option's value (``-m <message>``) do not
    need this — git never re-parses those as options."""
    if isinstance(value, str) and value.startswith("-") and value != "-":
        raise ValidationError(
            f"{field} must not start with '-': {value!r}", field=field)


def _resolve_repo(repo: str | None) -> Path:
    """Resolve the target repo directory. Defaults to the current directory."""
    root = Path(repo).expanduser().resolve() if repo else Path.cwd().resolve()
    if not root.is_dir():
        raise ValidationError(f"not a directory: {root}", field="repo")
    return root


def _run_git(args: list[str], repo: Path, *, timeout: int = _DEFAULT_TIMEOUT) -> subprocess.CompletedProcess[str]:
    git = shutil.which("git")
    if not git:
        raise ToolError("git binary not found on PATH")
    try:
        return subprocess.run(
            [git, *args],
            cwd=str(repo),
            capture_output=True,
            text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise ToolError(f"git {' '.join(args)} timed out after {timeout}s") from exc


def _ensure_repo(repo: Path) -> None:
    proc = _run_git(["rev-parse", "--git-dir"], repo)
    if proc.returncode != 0:
        raise ToolError(f"not a git repository: {repo}")


def git_status(repo: str | None = None) -> dict[str, Any]:
    """Working-tree status: branch, staged/unstaged/untracked files."""
    root = _resolve_repo(repo)
    _ensure_repo(root)
    branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], root).stdout.strip()
    proc = _run_git(["status", "--porcelain=v1"], root)
    if proc.returncode != 0:
        raise ToolError(f"git status failed: {proc.stderr.strip()}")
    staged, unstaged, untracked = [], [], []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        x, y, path = line[0], line[1], line[3:]
        if x == "?" and y == "?":
            untracked.append(path)
            continue
        if x != " ":
            staged.append(path)
        if y != " ":
            unstaged.append(path)
    return {
        "repo": str(root),
        "branch": branch,
        "staged": sorted(staged),
        "unstaged": sorted(unstaged),
        "untracked": sorted(untracked),
        "dirty": bool(staged or unstaged or untracked),
    }


def git_diff(ref: str | None = None, paths: list[str] | None = None, repo: str | None = None) -> dict[str, Any]:
    """Unified diff of the working tree (or ``ref``). Output is capped."""
    root = _resolve_repo(repo)
    _ensure_repo(root)
    if ref:
        _reject_option(ref, "ref")
    args = ["diff"]
    if ref:
        args.append(ref)
    args += ["--", *(paths or [])]
    proc = _run_git(args, root)
    if proc.returncode != 0:
        raise ToolError(f"git diff failed: {proc.stderr.strip()}")
    diff = proc.stdout
    truncated = False
    if _DIFF_CAP and len(diff) > _DIFF_CAP:
        diff = diff[:_DIFF_CAP]
        truncated = True
    return {"repo": str(root), "ref": ref, "diff": diff, "truncated": truncated,
            "bytes": len(proc.stdout)}


def git_log(n: int = 10, repo: str | None = None) -> dict[str, Any]:
    """Recent commits: hash, subject, author, date."""
    root = _resolve_repo(repo)
    _ensure_repo(root)
    proc = _run_git(
        ["log", f"-{max(1, n)}", "--format=%H%x1f%an%x1f%ad%x1f%s", "--date=short"],
        root,
    )
    if proc.returncode != 0:
        raise ToolError(f"git log failed: {proc.stderr.strip()}")
    commits = []
    for line in proc.stdout.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 4:
            commits.append({"hash": parts[0][:12], "author": parts[1],
                            "date": parts[2], "subject": parts[3]})
    return {"repo": str(root), "commits": commits}


def git_branch(repo: str | None = None) -> dict[str, Any]:
    """Current branch and the local branch list."""
    root = _resolve_repo(repo)
    _ensure_repo(root)
    proc = _run_git(["branch", "--format=%(refname:short)%00%(HEAD)"], root)
    if proc.returncode != 0:
        raise ToolError(f"git branch failed: {proc.stderr.strip()}")
    branches, current = [], ""
    for line in proc.stdout.splitlines():
        name, head = line.split("\x00")
        branches.append(name)
        if head == "*":
            current = name
    return {"repo": str(root), "current": current, "branches": sorted(branches)}


def _dirty_files(root: Path) -> set[str]:
    """All dirty paths (staged, unstaged, untracked), relative to repo root."""
    proc = _run_git(["status", "--porcelain=v1"], root)
    dirty = set()
    for line in proc.stdout.splitlines():
        if line.strip():
            dirty.add(line[3:].strip().strip('"'))
    return dirty


def git_commit(message: str, paths: list[str] | None = None, repo: str | None = None) -> dict[str, Any]:
    """Commit. Refuses when the tree has dirty changes outside ``paths``.

    With ``paths``: stages exactly those paths, then refuses if anything else
    is dirty. Without ``paths``: commits only already-staged changes, and
    refuses if there are unstaged or untracked changes.
    """
    root = _resolve_repo(repo)
    _ensure_repo(root)
    if not message or not message.strip():
        raise ValidationError("commit message must not be empty", field="message")

    if paths:
        proc = _run_git(["add", "--", *paths], root)
        if proc.returncode != 0:
            raise ToolError(f"git add failed: {proc.stderr.strip()}")
        allowed = {p.strip().strip('"') for p in paths}
        # Also allow files under the given directories.
        dirty = _dirty_files(root)
        unrelated = {d for d in dirty
                     if d not in allowed
                     and not any(d.startswith(a.rstrip("/") + "/") for a in allowed)}
        if unrelated:
            raise ToolError(
                "refusing to commit: unrelated dirty changes present: "
                + ", ".join(sorted(unrelated)[:10])
            )
    else:
        status = git_status(str(root))
        if status["unstaged"] or status["untracked"]:
            raise ToolError(
                "refusing to commit: unstaged/untracked changes present "
                "(pass paths= to scope the commit)"
            )
        if not status["staged"]:
            raise ToolError("nothing staged to commit")

    proc = _run_git(["commit", "-m", message.strip()], root)
    if proc.returncode != 0:
        raise ToolError(f"git commit failed: {proc.stderr.strip() or proc.stdout.strip()}")
    _log.info("committed in %s: %s", root, message.strip()[:60])
    return {"repo": str(root), "committed": True,
            "summary": proc.stdout.strip().splitlines()[:3]}


def git_push(remote: str = "origin", branch: str | None = None, repo: str | None = None) -> dict[str, Any]:
    """Push the current branch. Requires confirmation via the registry."""
    root = _resolve_repo(repo)
    _ensure_repo(root)
    _reject_option(remote, "remote")
    target = branch or git_branch(str(root))["current"]
    _reject_option(target, "branch")
    proc = _run_git(["push", remote, target], root, timeout=120)
    if proc.returncode != 0:
        raise ToolError(f"git push failed: {proc.stderr.strip()}")
    return {"repo": str(root), "pushed": True, "remote": remote, "branch": target,
            "output": proc.stderr.strip().splitlines()[:5]}


def git_stash(message: str = "", repo: str | None = None) -> dict[str, Any]:
    """Stash working-tree changes."""
    root = _resolve_repo(repo)
    _ensure_repo(root)
    args = ["stash", "push"]
    if message.strip():
        args += ["-m", message.strip()]
    proc = _run_git(args, root)
    if proc.returncode != 0:
        raise ToolError(f"git stash failed: {proc.stderr.strip()}")
    return {"repo": str(root), "stashed": True, "output": proc.stdout.strip()}


def restore(path: str, repo: str | None = None) -> dict[str, Any]:
    """Restore ``path`` to its committed state (``git checkout --``)."""
    root = _resolve_repo(repo)
    _ensure_repo(root)
    proc = _run_git(["checkout", "--", path], root)
    if proc.returncode != 0:
        raise ToolError(f"git restore failed: {proc.stderr.strip()}")
    return {"repo": str(root), "restored": path}


def register(registry: Any) -> None:
    """Attach the git tools to a registry."""
    context = registry.context

    def _repo_kw(repo: str | None) -> str | None:
        # Agent-called tools default to the workspace; the CLI passes --root.
        if repo:
            return repo
        settings = getattr(context, "settings", None) if context is not None else None
        if settings is not None:
            try:
                return str(settings.workspace_dir)
            except Exception:  # noqa: BLE001 — fall back to cwd
                pass
        return None

    @registry.register(
        "git_status",
        description="Show git working-tree status: branch, staged/unstaged/untracked files.",
        capability=Capability.FS_READ,
    )
    def _git_status(repo: str | None = None) -> dict[str, Any]:
        t0 = time.perf_counter()
        try:
            return git_status(_repo_kw(repo))
        finally:
            _log.debug("git_status took %.2fs", time.perf_counter() - t0)

    @registry.register(
        "git_diff",
        description="Unified diff of the working tree (or a ref). Output is capped at 50KB.",
        capability=Capability.FS_READ,
    )
    def _git_diff(ref: str | None = None, paths: list[str] | None = None,
                  repo: str | None = None) -> dict[str, Any]:
        return git_diff(ref, paths, _repo_kw(repo))

    @registry.register(
        "git_log",
        description="Recent commits: hash, subject, author, date.",
        capability=Capability.FS_READ,
    )
    def _git_log(n: int = 10, repo: str | None = None) -> dict[str, Any]:
        return git_log(n, _repo_kw(repo))

    @registry.register(
        "git_branch",
        description="Current branch and the local branch list.",
        capability=Capability.FS_READ,
    )
    def _git_branch(repo: str | None = None) -> dict[str, Any]:
        return git_branch(_repo_kw(repo))

    @registry.register(
        "git_commit",
        description=("Commit. Refuses when the tree has dirty changes outside the "
                     "scoped paths. Requires confirmation."),
        capability=Capability.FS_WRITE,
        confirm=True,
    )
    def _git_commit(message: str, paths: list[str] | None = None,
                    repo: str | None = None) -> dict[str, Any]:
        return git_commit(message, paths, _repo_kw(repo))

    @registry.register(
        "git_push",
        description="Push the current branch to a remote. Requires fingerprint approval.",
        capability=Capability.NET_OUT,
        confirm="biometric",
    )
    def _git_push(remote: str = "origin", branch: str | None = None,
                  repo: str | None = None) -> dict[str, Any]:
        return git_push(remote, branch, _repo_kw(repo))

    @registry.register(
        "git_stash",
        description="Stash working-tree changes. Requires confirmation.",
        capability=Capability.FS_WRITE,
        confirm=True,
    )
    def _git_stash(message: str = "", repo: str | None = None) -> dict[str, Any]:
        return git_stash(message, _repo_kw(repo))

# --- Wave 140: composed parity query ---
GIT_QUERY_ACTIONS = (
    "status", "home", "operations", "branches", "log", "diff",
    "commit", "push", "stash", "restore")
_GQ_READS = ("status", "home", "operations", "branches", "log", "diff")
_GQ_SOURCE = ("git organ exactly (git_status/git_branch/git_log/"
              "git_diff/git_commit/git_push/git_stash/restore); "
              "real repo state, never invented")
_GQ_OPS = (
    {"name": "status", "write": False,
     "does": "branch + staged/unstaged/untracked, paged"},
    {"name": "branches", "write": False,
     "does": "current + local branches, paged"},
    {"name": "log", "write": False,
     "does": "recent commits hash/author/date/subject, paged"},
    {"name": "diff", "write": False,
     "does": "unified diff lines, paged, truncation named"},
    {"name": "commit", "write": True,
     "does": "scoped commit; refuses unrelated dirty changes"},
    {"name": "push", "write": True,
     "does": "push branch to remote"},
    {"name": "stash", "write": True,
     "does": "stash working-tree changes"},
    {"name": "restore", "write": True,
     "does": "restore one path to committed state"},
)


def _gq_err(msg, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _GQ_SOURCE}


def _gq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def git_query(action="status", *, repo=None, ref="", paths=None,
              message="", remote="origin", branch="", path="",
              limit=20, offset=0):
    """Composed surface over the git organ exactly; validation
    before any repo/subprocess touch, no second git layer.
    Writes delegate to the organ's own refusals (scoped commit,
    option-injection guard) — owner sovereignty, no added limits."""
    action = str(action or "status").strip().lower()
    if action not in GIT_QUERY_ACTIONS:
        return _gq_err(f"unknown git action {action!r} — one of "
                       f"{', '.join(GIT_QUERY_ACTIONS)}", action=action)
    for n, v in (("limit", limit), ("offset", offset)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _gq_err(f"{n} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _gq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for n, v in (("repo", repo), ("ref", ref), ("message", message),
                 ("remote", remote), ("branch", branch),
                 ("path", path)):
        if v is not None and not isinstance(v, str):
            return _gq_err(f"{n} must be a string", action=action)
    if paths is not None and (not isinstance(paths, (list, tuple))
                              or not all(isinstance(p, str)
                                         for p in paths)):
        return _gq_err("paths must be a list of strings",
                       action=action)
    ref = (ref or "").strip()
    message = (message or "").strip()
    remote = (remote or "origin").strip()
    branch = (branch or "").strip()
    path = (path or "").strip()
    paths = [p.strip() for p in (paths or []) if p.strip()]
    for n, v in (("ref", ref), ("remote", remote),
                 ("branch", branch)):
        if v.startswith("-") and v != "-":
            return _gq_err(f"{n} must not start with '-': {v!r}",
                           action=action)
    if action == "commit" and not message:
        return _gq_err("commit needs a message", action=action)
    if action == "restore" and not path:
        return _gq_err("restore needs a path", action=action)
    base = {"ok": True, "action": action,
            "actions": list(GIT_QUERY_ACTIONS), "source": _GQ_SOURCE,
            "write": action not in _GQ_READS}
    try:
        if action in ("home", "operations"):
            page, meta = _gq_page([dict(o) for o in _GQ_OPS],
                                  limit, offset)
            return {**base, "operations": page, **meta,
                    "note": "status/branches/log/diff read a repo; "
                            "commit/push/stash/restore write it"}
        if action == "status":
            st = git_status(repo)
            rows = ([{"state": "staged", "path": p}
                     for p in st["staged"]]
                    + [{"state": "unstaged", "path": p}
                       for p in st["unstaged"]]
                    + [{"state": "untracked", "path": p}
                       for p in st["untracked"]])
            page, meta = _gq_page(rows, limit, offset)
            return {**base, "repo": st["repo"],
                    "branch": st["branch"], "dirty": st["dirty"],
                    "staged": len(st["staged"]),
                    "unstaged": len(st["unstaged"]),
                    "untracked": len(st["untracked"]),
                    "files": page, **meta}
        if action == "branches":
            out = git_branch(repo)
            rows = [{"branch": b, "current": b == out["current"]}
                    for b in out["branches"]]
            page, meta = _gq_page(rows, limit, offset)
            return {**base, "repo": out["repo"],
                    "current": out["current"], "branches": page,
                    **meta}
        if action == "log":
            out = git_log(offset + limit, repo)
            page, meta = _gq_page(out["commits"], limit, offset)
            # total is a floor when the organ window filled exactly
            meta["total_is_floor"] = (
                len(out["commits"]) == offset + limit)
            return {**base, "repo": out["repo"], "commits": page,
                    **meta}
        if action == "diff":
            out = git_diff(ref or None, paths or None, repo)
            lines = out["diff"].splitlines()
            page, meta = _gq_page(lines, limit, offset)
            return {**base, "repo": out["repo"], "ref": out["ref"],
                    "lines": page, "truncated": out["truncated"],
                    "bytes": out["bytes"], **meta}
        if action == "commit":
            return {**base, **git_commit(message, paths or None,
                                         repo)}
        if action == "push":
            return {**base, **git_push(remote, branch or None, repo)}
        if action == "stash":
            return {**base, **git_stash(message, repo)}
        return {**base, **restore(path, repo)}
    except ValidationError as exc:
        kind = "not_found" if "not a directory" in str(exc) \
            else "bad_input"
        return _gq_err(str(exc), kind=kind, action=action)
    except ToolError as exc:
        msg = str(exc)
        if "not a git repository" in msg or "not a directory" in msg:
            kind = "not_found"
        elif msg.startswith("refusing") or \
                "nothing staged" in msg:
            kind = "refused"
        elif "not found on PATH" in msg:
            kind = "unavailable"
        else:
            kind = "upstream"
        return _gq_err(msg, kind=kind, action=action)
    except Exception as exc:  # noqa: BLE001 - honest upstream
        return _gq_err(f"{type(exc).__name__}: {exc}",
                       kind="upstream", action=action)


def format_git_query(out):
    if not out.get("ok"):
        return f"Git: {out.get('error', 'failed')}"
    a = out.get("action")
    if a in ("home", "operations"):
        return "\n".join(
            f"{o['name']}{' (write)' if o['write'] else ''} — "
            f"{o['does']}" for o in out["operations"])
    if a == "status":
        head = (f"{out['branch'] or 'detached'} — "
                f"{'dirty' if out['dirty'] else 'clean'} "
                f"(staged {out['staged']}, unstaged "
                f"{out['unstaged']}, untracked {out['untracked']})")
        rows = [f"{r['state']}: {r['path']}" for r in out["files"]]
        return "\n".join([head, *rows])
    if a == "branches":
        return "\n".join(
            f"{'* ' if r['current'] else ''}{r['branch']}"
            for r in out["branches"]) or "No branches yet."
    if a == "log":
        return "\n".join(
            f"{c['hash']} {c['date']} {c['subject']}"
            for c in out["commits"]) or "No commits yet."
    if a == "diff":
        if not out["lines"]:
            return "No diff — tree matches."
        note = " (truncated)" if out["truncated"] else ""
        return "\n".join(out["lines"]) + note
    if a == "commit":
        return "Committed: " + "; ".join(out.get("summary") or [])
    if a == "push":
        return f"Pushed {out['branch']} to {out['remote']}."
    if a == "stash":
        return out.get("output") or "Stashed."
    if a == "restore":
        return f"Restored {out['restored']}."
    return "Git done."
