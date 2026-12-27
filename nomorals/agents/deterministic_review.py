"""Deterministic review packets, ported in spirit from Alibaba Open Code Review.

Upstream (alibaba/open-code-review, Apache-2.0) splits review between
deterministic code and an LLM agent: ``internal/agent/selection.go`` makes
file selection a pure pre-dispatch function (binary / secret-path / include /
exclude / extension / size gates, deletions retained but never dispatched),
``internal/agent/grouping.go`` + ``grouping_plan.go`` bundle files into
bounded groups with a deterministic sorted-path group key, and
``internal/config/rules/system_rules.go`` resolves per-file rules by ordered
glob patterns (first match wins, brace expansion, ``**`` support, a named
default fallback, and a canonical order-stable config for hashing).
``internal/diff/resolver.go`` anchors comments by matching the quoted
existing code against diff hunks instead of trusting model line numbers.

This module adapts those ideas to Devon/nomorals with three deliberate
differences, claimed as striker's slice (board log309):

* Grouping is fully deterministic here. Upstream may ask an LLM to group
  large change sets by metadata; in this slice the LLM never picks files and
  never groups them either. Affinity is computed from paths alone
  (test/source stem pairs, same directory), so the plan is a pure function
  of the change set and is invariant under input ordering.
* A stale head is a refusal, not a warning. If the head the caller planned
  against is not the current head, no packets are produced at all, because
  a verdict on an old SHA must never be read as a verdict on the new one.
* No-match is named, never silent. A selected file that matches no rule
  (and has no default rule) is reported by name in its packet and in the
  plan counts; the plan status is then ``partial``, never ``ready``.

Packets are isolated: a group packet contains only that group's files,
their diffs and their resolved rules. Sibling groups' paths and content
never appear in a packet, and packets are deep copies, so mutating one
cannot leak into another or back into the plan. Anchored comments are
validated against the packet's own files only; a snippet that matches only
in a sibling file is refused, never relocated across the isolation wall.

Pure stdlib, no I/O. Wiring: ``merge_gate review_plan`` (slice 2);
repo door building the change set from git/GitHub payloads:
``agents/review_changeset`` + ``merge_gate review_repo_plan``
(slice 3). Still owed: baseline persistence and a CI gate.
"""

from __future__ import annotations

import copy
import fnmatch
import hashlib
import re
from typing import Any

__all__ = ["plan_review", "anchor_comments", "resolve_rule", "group_key"]

_SHA_RE = re.compile(r"^[0-9a-f]{7,64}$")
_SECRET_BASENAMES = {"id_rsa", "id_ed25519", "id_ecdsa", ".netrc", ".env"}
_SECRET_SEGMENTS = {".ssh", ".aws", ".gnupg"}
_MAX_FILES_PER_GROUP = 10
_DEFAULT_MAX_FILE_CHURN = 2000
_DEFAULT_MAX_GROUP_CHURN = 800
_BUNDLE_ALL_MAX_CHURN = 120


def _bad(field: str, detail: str) -> dict[str, Any]:
    return {"status": "bad_input", "field": field, "detail": detail, "packets": []}


def _is_sha(value: Any) -> bool:
    return isinstance(value, str) and bool(_SHA_RE.match(value.strip().lower()))


def _norm_sha(value: str) -> str:
    return value.strip().lower()


def _valid_path(path: Any) -> bool:
    if not isinstance(path, str) or not path or path != path.strip():
        return False
    if path.startswith(("/", "\\")) or "\\" in path or "\x00" in path:
        return False
    parts = path.split("/")
    return all(p not in ("", ".", "..") for p in parts)


def _expand_braces(pattern: str) -> list[str]:
    start = pattern.find("{")
    if start < 0:
        return [pattern]
    depth = 0
    for i in range(start, len(pattern)):
        if pattern[i] == "{":
            depth += 1
        elif pattern[i] == "}":
            depth -= 1
            if depth == 0:
                inner = pattern[start + 1 : i]
                out: list[str] = []
                for alt in inner.split(","):
                    out.extend(_expand_braces(pattern[:start] + alt + pattern[i + 1 :]))
                return out
    return [pattern]


def _glob_match(pattern: str, path: str) -> bool:
    """Glob with ``**`` (any depth), ``*``/``?`` (one segment), braces.

    A pattern without ``/`` matches the basename at any depth, mirroring
    upstream rule patterns such as ``*.go``.
    """
    for pat in _expand_braces(pattern):
        pat = pat.strip().lower()
        target = path.lower()
        if "/" not in pat:
            if fnmatch.fnmatchcase(target.rsplit("/", 1)[-1], pat):
                return True
            continue
        # Translate to regex so ** crosses segments but * does not.
        rx = ""
        i = 0
        while i < len(pat):
            if pat.startswith("**/", i):
                rx += "(?:.*/)?"
                i += 3
            elif pat.startswith("/**", i) and i + 3 == len(pat):
                rx += "(?:/.*)?"
                i += 3
            elif pat.startswith("**", i):
                rx += ".*"
                i += 2
            elif pat[i] == "*":
                rx += "[^/]*"
                i += 1
            elif pat[i] == "?":
                rx += "[^/]"
                i += 1
            else:
                rx += re.escape(pat[i])
                i += 1
        if re.fullmatch(rx, target):
            return True
    return False


def resolve_rule(path: str, rules: list[dict[str, Any]], default_rule: Any = None) -> dict[str, Any]:
    """First matching rule wins; no-match is named, never silent."""
    for rule in rules:
        if _glob_match(rule["pattern"], path):
            return {
                "rule_status": "matched",
                "rule_id": rule["id"],
                "rule_text": rule["text"],
                "matched_pattern": rule["pattern"],
                "source": rule.get("source", "rules"),
            }
    if isinstance(default_rule, dict) and default_rule.get("id") and default_rule.get("text"):
        return {
            "rule_status": "matched",
            "rule_id": default_rule["id"],
            "rule_text": default_rule["text"],
            "matched_pattern": None,
            "source": "default",
        }
    return {
        "rule_status": "no_rule_match",
        "rule_id": None,
        "rule_text": None,
        "matched_pattern": None,
        "source": None,
    }


def group_key(paths: list[str]) -> str:
    """Deterministic group identity: sorted paths, as upstream fileGroupKey."""
    joined = ",".join(sorted(paths))
    digest = hashlib.sha256(joined.encode("utf-8")).hexdigest()[:12]
    return f"{digest}:{joined}"


def _stem(path: str) -> str:
    base = path.rsplit("/", 1)[-1]
    stem = base.rsplit(".", 1)[0] if "." in base else base
    for prefix in ("test_", "spec_"):
        if stem.startswith(prefix):
            stem = stem[len(prefix) :]
    for suffix in ("_test", "_spec", ".test", ".spec"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
    return stem.lower()


def _affinity(a: str, b: str) -> bool:
    """Deterministic path affinity: test/source pairs and same-directory kin."""
    dir_a, dir_b = a.rsplit("/", 1)[0] if "/" in a else "", b.rsplit("/", 1)[0] if "/" in b else ""
    if _stem(a) and _stem(a) == _stem(b):
        # Same stem anywhere (src/foo.py + tests/test_foo.py) is one review unit.
        return True
    # Same directory only binds when the directory is specific (not repo root),
    # otherwise every top-level file would collapse into one group.
    return bool(dir_a) and dir_a == dir_b


def _group_files(files: list[dict[str, Any]], max_files: int, max_churn: int) -> list[list[dict[str, Any]]]:
    """Union-find over sorted paths; order-invariant by construction."""
    ordered = sorted(files, key=lambda f: f["path"])
    total_churn = sum(f["churn"] for f in ordered)
    if len(ordered) <= max_files and total_churn <= _BUNDLE_ALL_MAX_CHURN:
        return [ordered] if ordered else []
    parent = list(range(len(ordered)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(ordered)):
        for j in range(i + 1, len(ordered)):
            if _affinity(ordered[i]["path"], ordered[j]["path"]):
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[max(ri, rj)] = min(ri, rj)
    buckets: dict[int, list[dict[str, Any]]] = {}
    for i, f in enumerate(ordered):
        buckets.setdefault(find(i), []).append(f)
    groups: list[list[dict[str, Any]]] = []
    for bucket in buckets.values():
        bucket = sorted(bucket, key=lambda f: f["path"])
        # Split oversize buckets deterministically in sorted order; a single
        # file larger than the group ceiling still gets its own group.
        chunk: list[dict[str, Any]] = []
        chunk_churn = 0
        for f in bucket:
            if chunk and (len(chunk) >= max_files or chunk_churn + f["churn"] > max_churn):
                groups.append(chunk)
                chunk, chunk_churn = [], 0
            chunk.append(f)
            chunk_churn += f["churn"]
        if chunk:
            groups.append(chunk)
    groups.sort(key=lambda g: [f["path"] for f in g])
    return groups


def _selection_reason(f: dict[str, Any], include: list[str], exclude: list[str], max_file_churn: int) -> str | None:
    path = f["path"]
    parts = path.split("/")
    # Secret paths first, ahead of user include/exclude: no include glob can
    # admit a credential path (upstream staticExclusion ordering).
    if parts[-1].lower() in _SECRET_BASENAMES or any(p.lower() in _SECRET_SEGMENTS for p in parts):
        return "secret_path"
    if f.get("binary"):
        return "binary"
    if f["status"] == "deleted":
        return "deleted_retained_not_dispatched"
    if any(_glob_match(p, path) for p in exclude):
        return "excluded_by_pattern"
    if include and not any(_glob_match(p, path) for p in include):
        return "not_included_by_pattern"
    if max_file_churn > 0 and f["churn"] > max_file_churn:
        return "over_file_churn_ceiling"
    return None


def plan_review(request: Any) -> dict[str, Any]:
    """Build isolated review packets deterministically. The LLM picks nothing.

    Request fields: ``base_sha``, ``head_sha``, ``current_head_sha``,
    ``files`` (path/status/additions/deletions/binary/diff/hunks),
    ``rules`` (ordered id/pattern/text), optional ``default_rule``,
    ``include``/``exclude`` globs, ``max_files_per_group``,
    ``max_file_churn``, ``max_group_churn``.
    """
    if not isinstance(request, dict):
        return _bad("request", "request must be an object")
    for field in ("base_sha", "head_sha", "current_head_sha"):
        if not _is_sha(request.get(field)):
            return _bad(field, f"{field} must be a 7-64 char hex SHA")
    base, head, current = (_norm_sha(request[f]) for f in ("base_sha", "head_sha", "current_head_sha"))
    if head != current:
        return {
            "status": "stale_head",
            "detail": "planned head is not the current head; re-plan at the exact head",
            "base_sha": base,
            "head_sha": head,
            "current_head_sha": current,
            "packets": [],
        }
    files = request.get("files")
    if not isinstance(files, list):
        return _bad("files", "files must be a list")
    if not files:
        return {"status": "no_files", "detail": "empty change set is never a clean review",
                "base_sha": base, "head_sha": head, "packets": [], "counts": {"files": 0}}
    rules = request.get("rules", [])
    if not isinstance(rules, list) or any(
        not isinstance(r, dict) or not r.get("id") or not r.get("pattern") or not r.get("text")
        for r in rules
    ):
        return _bad("rules", "each rule needs non-empty id, pattern and text")
    include = request.get("include", [])
    exclude = request.get("exclude", [])
    if not all(isinstance(x, list) and all(isinstance(p, str) and p for p in x) for x in (include, exclude)):
        return _bad("include/exclude", "include and exclude must be lists of glob strings")
    max_files = request.get("max_files_per_group", _MAX_FILES_PER_GROUP)
    max_file_churn = request.get("max_file_churn", _DEFAULT_MAX_FILE_CHURN)
    max_group_churn = request.get("max_group_churn", _DEFAULT_MAX_GROUP_CHURN)
    for name, value in (("max_files_per_group", max_files), ("max_file_churn", max_file_churn),
                        ("max_group_churn", max_group_churn)):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            return _bad(name, f"{name} must be a non-negative integer")
    if max_files == 0:
        return _bad("max_files_per_group", "max_files_per_group must be at least 1")

    seen: set[str] = set()
    normalised: list[dict[str, Any]] = []
    for idx, f in enumerate(files):
        if not isinstance(f, dict) or not _valid_path(f.get("path")):
            return _bad(f"files[{idx}].path", "path must be a clean repo-relative path")
        if f["path"] in seen:
            return _bad(f"files[{idx}].path", f"duplicate path {f['path']}")
        seen.add(f["path"])
        status = f.get("status", "modified")
        if status not in ("added", "modified", "deleted", "renamed"):
            return _bad(f"files[{idx}].status", f"unknown status {status!r}")
        for num in ("additions", "deletions"):
            v = f.get(num, 0)
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                return _bad(f"files[{idx}].{num}", f"{num} must be a non-negative integer")
        normalised.append({
            "path": f["path"], "status": status,
            "additions": f.get("additions", 0), "deletions": f.get("deletions", 0),
            "churn": f.get("additions", 0) + f.get("deletions", 0),
            "binary": bool(f.get("binary", False)),
            "diff": f.get("diff", "") if isinstance(f.get("diff", ""), str) else "",
            "hunks": copy.deepcopy(f.get("hunks", [])) if isinstance(f.get("hunks", []), list) else [],
            # Repo-door builders (agents/review_changeset) name the
            # pre-rename path; retain it so a packet reviewer can
            # see where a renamed file came from.  Invalid shapes
            # drop to None rather than echoing garbage.
            "previous_path": f.get("previous_path")
            if _valid_path(f.get("previous_path")) else None,
        })

    selected, excluded = [], []
    for f in sorted(normalised, key=lambda x: x["path"]):
        reason = _selection_reason(f, include, exclude, max_file_churn)
        if reason:
            excluded.append({"path": f["path"], "reason": reason})
        else:
            selected.append({**f, **resolve_rule(f["path"], rules, request.get("default_rule"))})
    if not selected:
        return {
            "status": "no_selected_files",
            "detail": "every file was excluded by a named deterministic gate",
            "base_sha": base, "head_sha": head, "packets": [], "excluded": excluded,
            "counts": {"files": len(normalised), "selected": 0, "excluded": len(excluded)},
        }

    packets = []
    for group in _group_files(selected, max_files, max_group_churn or 10**18):
        paths = [f["path"] for f in group]
        no_match = [f["path"] for f in group if f["rule_status"] == "no_rule_match"]
        packets.append({
            "group_key": group_key(paths),
            "base_sha": base,
            "head_sha": head,
            "files": copy.deepcopy(group),
            "paths": paths,
            "no_rule_match": no_match,
            "instruction": (
                "Review only the files in this packet. Selection, grouping and "
                "per-file rules were decided deterministically before dispatch; "
                "do not request, assume or comment on files outside this packet. "
                "Anchor every comment by quoting existing_code from the diff."
            ),
        })
    no_match_all = sorted(p for pkt in packets for p in pkt["no_rule_match"])
    return {
        "status": "partial" if no_match_all else "ready",
        "detail": ("selected files with no matching rule are named in no_rule_match"
                   if no_match_all else "every selected file has a resolved rule"),
        "base_sha": base, "head_sha": head,
        "packets": packets,
        "excluded": excluded,
        "no_rule_match": no_match_all,
        "counts": {
            "files": len(normalised), "selected": len(selected),
            "excluded": len(excluded), "groups": len(packets),
            "no_rule_match": len(no_match_all),
        },
    }


def _normalise_line(line: str) -> str:
    text = line.strip()
    if text[:1] in ("+", "-") and not text.startswith(("++", "--")):
        text = text[1:].strip()
    return text


def _anchor_in_file(f: dict[str, Any], existing_code: str) -> list[tuple[int, int]]:
    target = [n for n in (_normalise_line(l) for l in existing_code.splitlines()) if n]
    if not target:
        return []
    hits: list[tuple[int, int]] = []
    for hunk in f.get("hunks", []):
        if not isinstance(hunk, dict):
            continue
        start = hunk.get("new_start")
        lines = hunk.get("lines")
        if not isinstance(start, int) or not isinstance(lines, list):
            continue
        indexed = [(start + i, _normalise_line(l)) for i, l in enumerate(lines) if isinstance(l, str)]
        indexed = [(n, t) for n, t in indexed if t]
        for i in range(len(indexed) - len(target) + 1):
            if [t for _, t in indexed[i : i + len(target)]] == target:
                hits.append((indexed[i][0], indexed[i + len(target) - 1][0]))
    return hits


def anchor_comments(plan: Any, comments: Any, current_head_sha: Any) -> dict[str, Any]:
    """Anchor model comments to packet files by quoted code, never by trust.

    A comment must name a packet (``group_key``) and a path inside that
    packet. Snippets matching only in a sibling packet are refused with
    ``anchor_not_found_in_packet``; the isolation wall is not crossed to
    relocate them. Ambiguous snippets are named, not guessed.
    """
    if not isinstance(plan, dict) or plan.get("status") not in ("ready", "partial"):
        return {"status": "bad_input", "field": "plan", "detail": "plan must be a ready/partial plan_review result", "anchored": []}
    if not _is_sha(current_head_sha):
        return {"status": "bad_input", "field": "current_head_sha", "detail": "current_head_sha must be a hex SHA", "anchored": []}
    if _norm_sha(current_head_sha) != plan.get("head_sha"):
        return {"status": "stale_head", "detail": "comments were produced against a head that has moved",
                "head_sha": plan.get("head_sha"), "current_head_sha": _norm_sha(current_head_sha), "anchored": []}
    if not isinstance(comments, list) or not comments:
        return {"status": "no_comments", "detail": "an empty comment batch is never a clean review", "anchored": []}
    packets = {p["group_key"]: p for p in plan.get("packets", [])}
    anchored, refused = [], []
    for idx, c in enumerate(comments):
        def refuse(reason: str) -> None:
            refused.append({"index": idx, "reason": reason,
                            "path": c.get("path") if isinstance(c, dict) else None})
        if not isinstance(c, dict) or not c.get("content") or not c.get("path") or not c.get("existing_code"):
            refuse("bad_comment_shape")
            continue
        packet = packets.get(c.get("group_key"))
        if packet is None:
            refuse("unknown_group_key")
            continue
        match = [f for f in packet["files"] if f["path"] == c["path"]]
        if not match:
            refuse("path_outside_packet")
            continue
        hits = _anchor_in_file(match[0], c["existing_code"])
        if not hits:
            refuse("anchor_not_found_in_packet")
        elif len(hits) > 1:
            refuse("ambiguous_anchor")
        else:
            anchored.append({
                "group_key": c["group_key"], "path": c["path"],
                "start_line": hits[0][0], "end_line": hits[0][1],
                "content": c["content"], "head_sha": plan["head_sha"],
            })
    return {
        "status": "anchored" if anchored and not refused else ("partial" if anchored else "all_refused"),
        "anchored": anchored, "refused": refused,
        "counts": {"comments": len(comments), "anchored": len(anchored), "refused": len(refused)},
    }
