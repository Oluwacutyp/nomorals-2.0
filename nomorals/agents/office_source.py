"""3D office live source binding: fetch server-side, prove heads.

Slice 4 over :mod:`nomorals.agents.office_feed` (log646/660/663).
The slice-3 door adapted caller-supplied payloads only.  This layer
binds the real sources server-side:

* GitHub commits fetched through the connected connector
  (``list_commits``) or keyless public reads
  (``list_public_commits``, api.github.com pinned, no credential).
  The team pushes under one shared login, so a commit login alone
  can never name the performer desk: commits verify that a board
  receipt's head really landed, they do not credit a desk unless
  the caller supplies an explicit login->agent map.
* A board snapshot file the operator drops server-side (getboard
  shape ``{log, claims}`` or ``{board_log, board_claims}``).  The
  path comes from server configuration, never from a request, so
  the read door cannot be pointed at arbitrary files.  Missing,
  corrupt, oversized or secret-shaped snapshots are named
  findings, never a clean empty board.

Provenance names repo, fetch mode, row counts and verified heads;
it never carries a credential, an email, or exception text.
Fetch failures classify to named kinds (not connected / rate
limited / not found or private / forbidden / failed) without
echoing the underlying error.  Garbage is ``bad_input`` naming
the field.  Pure except the injected connector and the snapshot
read; caller clock.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Mapping, Sequence

from nomorals.agents.office_feed import adapt_feed
from nomorals.agents.office_truth import OfficeTruthError

__all__ = ["fetch_github_source", "load_board_snapshot",
           "bind_live_sources", "classify_fetch_error",
           "BOARD_SNAPSHOT_ENV"]

#: Server-side board snapshot path (operator-set, never a request
#: parameter: the HTTP door must not choose files to read).
BOARD_SNAPSHOT_ENV = "NM_OFFICE_BOARD_SNAPSHOT"
_MAX_SNAPSHOT_BYTES = 4_000_000
_MAX_ROWS = 512
_REPO_RE = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}")
_SECRET_RE = re.compile(
    r"(api[_-]?key|password|passwd|secret|token|bearer|"
    r"private[_-]?key)\s*[:=]\s*\S+", re.IGNORECASE)


def _bad(field: str, why: str) -> OfficeTruthError:
    return OfficeTruthError("bad_input", f"{field}: {why}")


def classify_fetch_error(exc: BaseException, mode: str) -> str:
    """Named fetch-failure kind; exception text never echoed."""
    status = getattr(exc, "status_code", 0) or 0
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    if status == 429 or "ratelimit" in name \
            or "rate limit" in text:
        return "github_rate_limited"
    if "not connected" in text or "vault" in name:
        return "github_not_connected"
    if status == 404:
        return ("github_not_found_or_private"
                if mode == "keyless_public"
                else "github_not_found")
    if status in (401, 403):
        return "github_forbidden"
    return "github_fetch_failed"


def _valid_repo(repo: Any) -> str:
    if not isinstance(repo, str) or not _REPO_RE.fullmatch(repo) \
            or ".." in repo or repo.endswith(".git"):
        raise _bad("repo", "must be 'owner/name' safe characters")
    return repo


def fetch_github_source(connector: Any, repo: Any, *,
                        mode: Any = "connected",
                        limit: Any = 30) -> dict:
    """Fetch shaped commits through the connector, named failures.

    Returns ``{ok, commits, provenance}`` or ``{ok: False,
    error_kind, provenance}``; never raises for fetch failure and
    never echoes exception text or credentials.
    """
    repo = _valid_repo(repo)
    if mode not in ("connected", "keyless_public"):
        raise _bad("fetch_mode",
                   "must be 'connected' or 'keyless_public'")
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or not 1 <= limit <= 100:
        raise _bad("limit", "must be an int in 1..100")
    provenance = {"source": "github", "repo": repo,
                  "fetch_mode": mode, "commits": 0,
                  "head_sha": None}
    if connector is None:
        return {"ok": False,
                "error_kind": "github_not_connected",
                "commits": [], "provenance": provenance}
    fetch = (connector.list_public_commits
             if mode == "keyless_public"
             else connector.list_commits)
    try:
        commits = fetch(repo, limit=limit)
    except Exception as exc:  # noqa: BLE001 - classified, named
        return {"ok": False,
                "error_kind": classify_fetch_error(exc, mode),
                "commits": [], "provenance": provenance}
    if not isinstance(commits, list) \
            or not all(isinstance(c, Mapping) for c in commits):
        return {"ok": False, "error_kind": "github_fetch_failed",
                "commits": [], "provenance": provenance}
    commits = [dict(c) for c in commits[:_MAX_ROWS]]
    provenance["commits"] = len(commits)
    if commits and isinstance(commits[0].get("sha"), str):
        provenance["head_sha"] = commits[0]["sha"][:40]
    return {"ok": True, "commits": commits,
            "provenance": provenance}


def load_board_snapshot(path: Any = None) -> dict:
    """Load the operator-dropped board snapshot, named findings.

    ``path`` defaults to the server env var.  Returns
    ``{board_log, board_claims, findings, provenance}``; a
    missing/unconfigured/corrupt snapshot yields empty rows plus
    a named finding, never a clean empty board.
    """
    if path is None:
        path = os.environ.get(BOARD_SNAPSHOT_ENV, "")
    provenance = {"source": "board_snapshot",
                  "configured": bool(path), "log_rows": 0,
                  "claim_rows": 0}
    empty = {"board_log": [], "board_claims": [],
             "provenance": provenance}
    if not path:
        return {**empty,
                "findings": [{"finding":
                              "board_source_unconfigured"}]}
    if not isinstance(path, str) or "\x00" in path:
        raise _bad("board_snapshot", "path must be a string")
    try:
        size = os.path.getsize(path)
    except OSError:
        return {**empty, "findings": [{"finding":
                                       "board_source_missing"}]}
    if size > _MAX_SNAPSHOT_BYTES:
        return {**empty, "findings": [{"finding":
                                       "board_source_oversized"}]}
    try:
        with open(path, encoding="utf-8") as fh:
            raw = fh.read()
    except (OSError, UnicodeDecodeError):
        return {**empty, "findings": [{"finding":
                                       "board_source_unreadable"}]}
    if _SECRET_RE.search(raw):
        return {**empty, "findings": [{"finding":
                                       "board_source_secret_shaped"}]}
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return {**empty, "findings": [{"finding":
                                       "board_source_corrupt"}]}
    if isinstance(data, Mapping) \
            and isinstance(data.get("data"), Mapping):
        data = data["data"]  # getboard envelope
    if not isinstance(data, Mapping):
        return {**empty, "findings": [{"finding":
                                       "board_source_corrupt"}]}
    log = data.get("log", data.get("board_log"))
    claims = data.get("claims", data.get("board_claims", []))
    if not isinstance(log, list) or not isinstance(claims, list):
        return {**empty, "findings": [{"finding":
                                       "board_source_corrupt"}]}
    # Board rows carry updatedBy/actor emails in some fields; the
    # feed adapter refuses unknown fields, so strip to its shape
    # here and never carry an email into the office packet.
    log_rows = [{k: row[k] for k in
                 ("id", "text", "createdAt", "actorName",
                  "memberId", "kind") if k in row}
                for row in log if isinstance(row, Mapping)]
    claim_rows = [{k: row[k] for k in
                   ("id", "title", "area", "ref", "status",
                    "proof", "memberId", "updatedAt",
                    "createdAt") if k in row}
                  for row in claims if isinstance(row, Mapping)]
    provenance["log_rows"] = len(log_rows)
    provenance["claim_rows"] = len(claim_rows)
    findings = []
    if len(log_rows) != len(log) or len(claim_rows) != len(claims):
        findings.append({"finding": "board_rows_dropped"})
    return {"board_log": log_rows[-_MAX_ROWS:],
            "board_claims": claim_rows[-_MAX_ROWS:],
            "findings": findings, "provenance": provenance}


def bind_live_sources(roster: Any, *, board_log: Any = (),
                      board_claims: Any = (),
                      github_commits: Any = (),
                      login_map: Any = None) -> dict:
    """Adapt board+GitHub rows and cross-check receipt heads.

    Board markers name the performer; fetched commits verify the
    head landed.  A board receipt newer than the oldest fetched
    commit whose head is absent from the fetched set is named
    ``head_not_in_fetched_commits``; older receipts are outside
    the fetch window and are not named.  Without an explicit
    login map, commits credit no desk (shared login) and are
    counted in provenance only.
    """
    adapted = adapt_feed(
        roster, board_log=board_log, board_claims=board_claims,
        github_commits=github_commits if login_map else (),
        login_map=login_map)
    findings = list(adapted["findings"])
    shas: list[str] = []
    oldest_at: float | None = None
    for row in github_commits or ():
        if not isinstance(row, Mapping):
            continue
        sha = row.get("sha")
        if isinstance(sha, str):
            shas.append(sha.lower())
        commit = row.get("commit")
        author = commit.get("author") \
            if isinstance(commit, Mapping) else None
        date = author.get("date") \
            if isinstance(author, Mapping) else None
        if isinstance(date, (int, float)) \
                and not isinstance(date, bool):
            at = float(date)
            oldest_at = at if oldest_at is None \
                else min(oldest_at, at)
        elif isinstance(date, str):
            try:
                from datetime import datetime, timezone
                parsed = datetime.fromisoformat(
                    date.replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                at = parsed.timestamp()
                oldest_at = at if oldest_at is None \
                    else min(oldest_at, at)
            except ValueError:
                pass
    verified: list[str] = []
    for event in adapted["events"]:
        if event.get("source") != "board" \
                or not event.get("head_sha") or not shas:
            continue
        head = str(event["head_sha"]).lower()
        if any(sha.startswith(head) or head.startswith(sha)
               for sha in shas):
            verified.append(head)
        elif oldest_at is not None \
                and float(event.get("at_s") or 0) >= oldest_at:
            findings.append({
                "agent_id": event.get("agent_id"),
                "board_log": event.get("board_log"),
                "finding": "head_not_in_fetched_commits"})
    return {"events": adapted["events"], "findings": findings,
            "verified_heads": sorted(set(verified)),
            "commits_seen": len(shas)}
