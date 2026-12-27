"""Repo door for deterministic review (OCR slice 3).

Slice 2 wired ``agents.deterministic_review.plan_review`` into
``merge_gate review_plan``, but the caller still hand-built the
change-set JSON: base/head/current SHAs, per-file status/churn and
``hunks`` in the organ's own shape.  Nothing turned a real repo
payload into that shape, so the reachable door was only as honest
as the hand-written JSON fed to it.

This module is that builder, pure and I/O-free.  It accepts the
three payloads a repo actually produces:

* a GitHub compare-commits payload (``files[]`` with
  ``filename``/``previous_filename``/``status``/``patch``),
* a GitHub pull-request object plus its ``/pulls/N/files`` list,
* a unified ``git diff`` text (``diff --git`` sections, renames,
  binary markers).

and returns the exact ``plan_review`` request plus an
``incomplete`` list naming everything the payload could not prove:
a missing patch (binary or too-large files come back patchless
from GitHub), a truncated patch, a file list shorter than the
PR's ``changed_files`` (pagination cap), a compare file list at
GitHub's 300-file ceiling.  Incomplete is named, never silently
clean: a plan built on a patchless file cannot anchor comments in
that file, and the caller must see that before dispatch.

Patch hunks are parsed into new-file lines only (context and
additions, prefix stripped, deletions dropped) so
``anchor_comments`` line numbers are real new-file line numbers,
not diff offsets.  Secret-path files are carried through to
``plan_review`` selection, which excludes them by name before any
packet is built; their patch text never enters a packet.
"""

from __future__ import annotations

import re
from typing import Any

__all__ = [
    "parse_patch_hunks",
    "changeset_from_github_compare",
    "changeset_from_pull_files",
    "changeset_from_git_diff",
    "build_review_request",
]

_SHA_RE = re.compile(r"^[0-9a-f]{7,64}$")
_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_GITHUB_COMPARE_FILE_CEILING = 300
#: One PR file-list fetch pages to this hard ceiling; a PR
#: changed past it is named-incomplete, never planned clean.
_PR_FILES_CEILING = 3000

_STATUS_MAP = {
    "added": "added",
    "modified": "modified",
    "changed": "modified",
    "removed": "deleted",
    "deleted": "deleted",
    "renamed": "renamed",
    "copied": "added",
}


def _bad(field: str, detail: str) -> dict[str, Any]:
    return {"status": "bad_input", "field": field,
            "detail": detail, "change_set": None,
            "incomplete": []}


def _is_sha(value: Any) -> bool:
    return isinstance(value, str) and bool(
        _SHA_RE.match(value.strip().lower()))


def _norm_sha(value: str) -> str:
    return value.strip().lower()


def parse_patch_hunks(patch: Any) -> list[dict[str, Any]]:
    """Unified-diff patch -> hunks of new-file lines.

    Each hunk is ``{"new_start": int, "lines": [...]}`` where
    ``lines`` holds context and added lines with their one-char
    prefix stripped, in order, so ``new_start + index`` is the
    real line number in the new file.  Deleted lines and
    ``\\ No newline`` markers occupy no new-file line and are
    dropped.  Garbage in, empty list out (named by the caller as
    patch-missing when churn says lines exist).
    """
    if not isinstance(patch, str) or not patch:
        return []
    hunks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in patch.splitlines():
        match = _HUNK_RE.match(line)
        if match:
            current = {"new_start": int(match.group(1)),
                       "lines": []}
            hunks.append(current)
            continue
        if current is None:
            continue
        if line.startswith("\\"):
            continue
        if line.startswith("-"):
            continue
        if line.startswith("+"):
            current["lines"].append(line[1:])
        elif line.startswith(" "):
            current["lines"].append(line[1:])
        elif line == "":
            # A bare empty line is a context line whose single
            # space some transports strip; it still occupies a
            # new-file line.
            current["lines"].append("")
        else:
            # Anything else ends the hunk body (next file header
            # in a full diff, trailer text in a patch).
            current = None
    return [h for h in hunks if h["lines"]]


def _normalise_files(raw_files: Any, field: str):
    """GitHub-shaped file list -> (files, incomplete, error)."""
    if not isinstance(raw_files, list):
        return None, None, _bad(field, f"{field} must be a list")
    files: list[dict[str, Any]] = []
    incomplete: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, raw in enumerate(raw_files):
        if not isinstance(raw, dict):
            return None, None, _bad(
                f"{field}[{idx}]", "file entry must be an object")
        path = raw.get("filename") or raw.get("path")
        if not isinstance(path, str) or not path.strip():
            return None, None, _bad(
                f"{field}[{idx}].filename",
                "filename must be a non-empty string")
        path = path.strip()
        if path in seen:
            return None, None, _bad(
                f"{field}[{idx}].filename",
                f"duplicate path {path}")
        seen.add(path)
        status_raw = raw.get("status", "modified")
        status = _STATUS_MAP.get(
            status_raw.lower() if isinstance(status_raw, str)
            else "")
        if status is None:
            return None, None, _bad(
                f"{field}[{idx}].status",
                "unknown file status; expected one of "
                f"{sorted(_STATUS_MAP)}")
        additions = raw.get("additions", 0)
        deletions = raw.get("deletions", 0)
        for name, value in (("additions", additions),
                            ("deletions", deletions)):
            if (not isinstance(value, int)
                    or isinstance(value, bool) or value < 0):
                return None, None, _bad(
                    f"{field}[{idx}].{name}",
                    f"{name} must be a non-negative integer")
        patch = raw.get("patch")
        if patch is not None and not isinstance(patch, str):
            return None, None, _bad(
                f"{field}[{idx}].patch",
                "patch must be a string when present")
        previous = raw.get("previous_filename") or raw.get(
            "previous_path")
        entry: dict[str, Any] = {
            "path": path,
            "status": status,
            "additions": additions,
            "deletions": deletions,
            "binary": bool(raw.get("binary", False)),
            "diff": patch or "",
            "hunks": parse_patch_hunks(patch),
        }
        if isinstance(previous, str) and previous.strip() \
                and previous.strip() != path:
            entry["previous_path"] = previous.strip()
        churn = additions + deletions
        if raw.get("patch_truncated"):
            incomplete.append({
                "path": path, "reason": "patch_truncated",
                "detail": "patch was truncated before it reached "
                          "the builder; anchors past the cut "
                          "cannot be proven"})
        elif churn > 0 and not entry["hunks"] \
                and status != "deleted":
            # GitHub omits the patch for binary and oversized
            # files.  Either way the packet would carry no diff
            # to anchor against: named, never clean.
            incomplete.append({
                "path": path, "reason": "patch_missing",
                "detail": "no patch/hunks for a file with churn; "
                          "binary or oversized upstream, anchors "
                          "unprovable"})
        files.append(entry)
    files.sort(key=lambda f: f["path"])
    incomplete.sort(key=lambda i: i["path"])
    return files, incomplete, None


def _request(base: str, head: str, current: str,
             files: list[dict[str, Any]],
             options: dict[str, Any] | None) -> dict[str, Any]:
    request: dict[str, Any] = {
        "base_sha": base, "head_sha": head,
        "current_head_sha": current, "files": files,
    }
    for key in ("rules", "default_rule", "include", "exclude",
                "max_files_per_group", "max_file_churn",
                "max_group_churn"):
        if options and key in options:
            request[key] = options[key]
    return request


def _done(source: str, request: dict[str, Any],
          incomplete: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "status": "incomplete" if incomplete else "ready",
        "source": source,
        "change_set": request,
        "incomplete": incomplete,
        "counts": {"files": len(request["files"]),
                   "incomplete": len(incomplete)},
    }


def changeset_from_github_compare(
        payload: Any, *, head_sha: Any = "",
        current_head_sha: Any = "",
        options: dict[str, Any] | None = None) -> dict[str, Any]:
    """GitHub compare payload -> plan_review request.

    Base is the merge-base when GitHub reports one (that is what
    the file list diffs against), else the base commit.  Head is
    the caller's exact ``head_sha`` when given, else the last
    commit in the payload; a payload whose last commit disagrees
    with a supplied head is refused by name, because planning
    against a different head than the files came from is exactly
    the stale-head lie ``plan_review`` exists to refuse.
    ``current_head_sha`` defaults to the head (the caller fetched
    just now); pass it explicitly to prove freshness.
    """
    if not isinstance(payload, dict):
        return _bad("compare", "compare payload must be an object")
    merge_base = (payload.get("merge_base_commit") or {})
    base_commit = (payload.get("base_commit") or {})
    base = merge_base.get("sha") or base_commit.get("sha") \
        if isinstance(merge_base, dict) \
        and isinstance(base_commit, dict) else None
    if not _is_sha(base):
        return _bad("compare.base_commit.sha",
                    "compare payload carries no base/merge-base "
                    "SHA")
    commits = payload.get("commits")
    last_commit = None
    if isinstance(commits, list) and commits \
            and isinstance(commits[-1], dict):
        last_commit = commits[-1].get("sha")
    if head_sha:
        if not _is_sha(head_sha):
            return _bad("head_sha", "head_sha must be a hex SHA")
        head = _norm_sha(head_sha)
        if _is_sha(last_commit) \
                and _norm_sha(last_commit) != head:
            return _bad(
                "head_sha",
                "supplied head_sha disagrees with the compare "
                "payload's last commit; refusing to plan files "
                "from one head under another")
    elif _is_sha(last_commit):
        head = _norm_sha(last_commit)
    else:
        return _bad("head_sha",
                    "no head_sha supplied and the compare "
                    "payload lists no commits to derive one")
    current = current_head_sha or head
    if not _is_sha(current):
        return _bad("current_head_sha",
                    "current_head_sha must be a hex SHA")
    files, incomplete, err = _normalise_files(
        payload.get("files"), "compare.files")
    if err:
        return err
    if len(files) >= _GITHUB_COMPARE_FILE_CEILING:
        incomplete.append({
            "path": None, "reason": "compare_file_ceiling",
            "detail": "compare file list is at GitHub's "
                      f"{_GITHUB_COMPARE_FILE_CEILING}-file "
                      "ceiling; files past it may be missing"})
    return _done("github_compare",
                 _request(_norm_sha(base), head,
                          _norm_sha(current), files, options),
                 incomplete)


def changeset_from_pull_files(
        pull_request: Any, files_payload: Any, *,
        current_head_sha: Any = "",
        options: dict[str, Any] | None = None) -> dict[str, Any]:
    """PR object + /pulls/N/files list -> plan_review request.

    Accepts both the raw GitHub PR shape (``base.sha`` /
    ``head.sha``) and the connector summary shape
    (``base_sha`` / ``head_sha``).  A file list shorter than
    ``changed_files`` is a pagination cap and is named
    incomplete, never planned as if it were the whole PR.
    """
    if not isinstance(pull_request, dict):
        return _bad("pull_request",
                    "pull_request must be an object")
    base_obj = pull_request.get("base")
    head_obj = pull_request.get("head")
    base = pull_request.get("base_sha") or (
        base_obj.get("sha") if isinstance(base_obj, dict)
        else None)
    head = pull_request.get("head_sha") or (
        head_obj.get("sha") if isinstance(head_obj, dict)
        else None)
    if not _is_sha(base):
        return _bad("pull_request.base_sha",
                    "pull request carries no base SHA")
    if not _is_sha(head):
        return _bad("pull_request.head_sha",
                    "pull request carries no head SHA")
    current = current_head_sha or head
    if not _is_sha(current):
        return _bad("current_head_sha",
                    "current_head_sha must be a hex SHA")
    files, incomplete, err = _normalise_files(
        files_payload, "files")
    if err:
        return err
    changed = pull_request.get("changed_files")
    if isinstance(changed, int) and not isinstance(changed, bool) \
            and changed > len(files):
        ceiling = (f" (hard fetch ceiling "
                   f"{_PR_FILES_CEILING})"
                   if changed > _PR_FILES_CEILING else "")
        incomplete.append({
            "path": None, "reason": "files_pagination_cap",
            "detail": f"file list holds {len(files)} of "
                      f"{changed} changed files{ceiling}; "
                      "the rest were not fetched"})
    return _done("github_pull_files",
                 _request(_norm_sha(base), _norm_sha(head),
                          _norm_sha(current), files, options),
                 incomplete)


_DIFF_GIT_RE = re.compile(r"^diff --git a/(.+?) b/(.+)$")


def changeset_from_git_diff(
        diff_text: Any, *, base_sha: Any = "",
        head_sha: Any = "", current_head_sha: Any = "",
        options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Unified ``git diff`` text -> plan_review request.

    Status comes from the section headers (new/deleted/rename/
    binary), churn is counted from the hunk body, and hunks carry
    new-file lines exactly as the GitHub builders produce.  A
    binary section is named incomplete (no diff to anchor), the
    same honesty rule as a patchless GitHub file.
    """
    if not isinstance(diff_text, str) or not diff_text.strip():
        return _bad("diff", "diff text is required")
    for field, value in (("base_sha", base_sha),
                         ("head_sha", head_sha)):
        if not _is_sha(value):
            return _bad(field, f"{field} must be a hex SHA")
    current = current_head_sha or head_sha
    if not _is_sha(current):
        return _bad("current_head_sha",
                    "current_head_sha must be a hex SHA")
    sections: list[list[str]] = []
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            sections.append([line])
        elif sections:
            sections[-1].append(line)
    if not sections:
        return _bad("diff",
                    "no 'diff --git' sections in diff text")
    raw_files: list[dict[str, Any]] = []
    for section in sections:
        match = _DIFF_GIT_RE.match(section[0])
        if not match:
            return _bad("diff",
                        "unparseable 'diff --git' header; "
                        "refusing to guess paths")
        old_path, new_path = match.group(1), match.group(2)
        status = "modified"
        binary = False
        patch_lines: list[str] = []
        additions = deletions = 0
        in_hunk = False
        for line in section[1:]:
            if line.startswith("new file"):
                status = "added"
            elif line.startswith("deleted file"):
                status = "deleted"
            elif line.startswith("rename from "):
                status = "renamed"
                old_path = line[len("rename from "):].strip()
            elif line.startswith("rename to "):
                status = "renamed"
                new_path = line[len("rename to "):].strip()
            elif line.startswith("Binary files") \
                    or line.startswith("GIT binary patch"):
                binary = True
            elif _HUNK_RE.match(line):
                in_hunk = True
                patch_lines.append(line)
            elif in_hunk:
                patch_lines.append(line)
                if line.startswith("+") \
                        and not line.startswith("+++"):
                    additions += 1
                elif line.startswith("-") \
                        and not line.startswith("---"):
                    deletions += 1
        path = old_path if status == "deleted" else new_path
        raw: dict[str, Any] = {
            "filename": path, "status": status,
            "additions": additions, "deletions": deletions,
            "binary": binary,
            "patch": "\n".join(patch_lines) or None,
        }
        if status == "renamed" and old_path != new_path:
            raw["previous_filename"] = old_path
        raw_files.append(raw)
    files, incomplete, err = _normalise_files(raw_files, "diff")
    if err:
        return err
    for entry in files:
        if entry["binary"] and not any(
                i["path"] == entry["path"] for i in incomplete):
            incomplete.append({
                "path": entry["path"], "reason": "binary_file",
                "detail": "binary section carries no diff to "
                          "anchor against"})
    incomplete.sort(key=lambda i: i["path"] or "")
    return _done("git_diff",
                 _request(_norm_sha(base_sha),
                          _norm_sha(head_sha),
                          _norm_sha(current), files, options),
                 incomplete)


def build_review_request(
        payload: Any,
        options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Dispatch on payload shape: compare / pull+files / git diff.

    ``payload`` is one of ``{"compare": {...}, "head_sha": ...}``,
    ``{"pull_request": {...}, "files": [...]}`` or
    ``{"diff": "...", "base_sha": ..., "head_sha": ...}``, each
    with an optional ``current_head_sha`` freshness proof.
    """
    if not isinstance(payload, dict):
        return _bad("request", "request must be an object")
    current = payload.get("current_head_sha", "")
    if "compare" in payload:
        return changeset_from_github_compare(
            payload.get("compare"),
            head_sha=payload.get("head_sha", ""),
            current_head_sha=current, options=options)
    if "pull_request" in payload:
        return changeset_from_pull_files(
            payload.get("pull_request"), payload.get("files"),
            current_head_sha=current, options=options)
    if "diff" in payload:
        return changeset_from_git_diff(
            payload.get("diff"),
            base_sha=payload.get("base_sha", ""),
            head_sha=payload.get("head_sha", ""),
            current_head_sha=current, options=options)
    return _bad("request",
                "request needs one of: compare, pull_request + "
                "files, diff + base_sha + head_sha")
