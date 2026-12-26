"""Code review organ (Alibaba Open Code Review port, Devon-native).

``code_review`` ports the reviewer architecture of Alibaba's Open
Code Review (github.com/alibaba/open-code-review, Apache-2.0) into
Devon as clean-room concepts — no upstream code is copied. The
upstream thesis, kept intact: steps that must not go wrong live in
deterministic code, not in a prompt. The LLM never picks files.

What is deterministic here, exactly as upstream splits it:

- File selection is a pure function. Every changed file gets a
  decision receipt — included, or excluded with a named reason
  (binary, secret path, secret content, deleted, oversize,
  unsupported extension, caller exclude). Nothing is silently
  skipped; the receipt accounts for every input file.
- Grouping is a policy, not a prompt. Related files (same directory
  family, locale twins, source/test pairs) bundle into groups of at
  most ten; small churn bundles together; otherwise per-file.
  Upstream optionally asks an LLM to group by metadata at scale —
  this slice groups deterministically and names that deviation.
- Rules match per file by glob, first match wins, caller rules over
  built-ins. The effective rule set is hash-pinned in every receipt
  so a review can be re-derived against the exact rules it ran.
- Each group is an isolated reviewer context: a context receipt
  proves the groups are disjoint and their union is exactly the
  included set, so no group sees another group's files.
- Comments anchor to exact lines at an exact head. The head SHA is
  pinned in the receipt; a comment whose line is not in the diff,
  or whose head does not match, is refused as anchor drift — never
  silently re-located.
- A seeded-defect canary and a precision/recall harness measure the
  reviewer before it earns any authority: ``gating_authorized`` is
  always False in this slice. Commenting is allowed; blocking a
  merge is not, until measured precision/recall on a real corpus
  says otherwise.

The deterministic checker in this slice (mutable defaults, bare
excepts, eval/exec, string-formatted SQL, shell=True) is the
measurement floor, not the ceiling: an LLM reviewer plugs into the
same selection/grouping/rules/anchoring receipts later, and its
comments pass the same anchor and precision gates. Fixture input is
labelled fixture; nothing here claims a live review happened.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import re
from typing import Any

__all__ = ["register", "code_review", "select_files", "group_files",
           "match_rules", "anchor_comments", "run_canary",
           "measure_precision_recall", "deterministic_checks"]

MAX_FILES = 200
MAX_DIFF_CHARS = 200_000
MAX_TOTAL_DIFF_CHARS = 2_000_000
MAX_COMMENTS = 500
MAX_RULES = 100
MAX_GROUP_FILES = 10
BUNDLE_CHURN_LINES = 200

#: Secret paths are excluded from review and never echoed back with
#: content — the receipt names the path and the reason only.
_SECRET_PATH = re.compile(
    r"(^|/)(\.ssh/|\.aws/|\.gnupg/|id_rsa|id_ed25519|\.netrc$|"
    r"\.env($|\.)|credentials|.*\.pem$|.*\.key$|.*secret.*)",
    re.IGNORECASE)
_SECRET_CONTENT = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(api[_-]?key|access[_-]?token|password)\s*[:=]\s*['\"][^'\"]{8,}['\"]",
    re.IGNORECASE)

_TEXT_EXTENSIONS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".java", ".kt", ".rs",
    ".c", ".h", ".cpp", ".hpp", ".rb", ".php", ".swift", ".scala",
    ".sh", ".bash", ".zsh", ".yml", ".yaml", ".toml", ".json", ".md",
    ".txt", ".properties", ".sql", ".html", ".css", ".vue", ".lua",
    ".pl", ".r", ".ex", ".exs", ".erl", ".hs", ".ml", ".clj", ".dart",
}
_TEXT_NAMES = {"Dockerfile", "Makefile", "README", "LICENSE"}

_BUILTIN_RULES = [
    {"id": "builtin:python", "glob": "*.py",
     "rule": "Python: null/None handling, mutable defaults, bare "
             "excepts, injection via string formatting, resource "
             "leaks, thread safety."},
    {"id": "builtin:javascript", "glob": "*.{js,ts,tsx,jsx}",
     "rule": "JS/TS: XSS sinks, unhandled promises, null checks, "
             "prototype pollution, secret leakage to client."},
    {"id": "builtin:go", "glob": "*.go",
     "rule": "Go: unchecked errors, goroutine leaks, nil maps, "
             "defer in loops, context cancellation."},
    {"id": "builtin:java", "glob": "*.{java,kt,scala}",
     "rule": "JVM: NPE paths, resource closing, SQL injection, "
             "thread safety of shared state."},
    {"id": "builtin:shell", "glob": "*.{sh,bash,zsh}",
     "rule": "Shell: quoting, set -euo pipefail, injection via "
             "unquoted expansion, destructive commands."},
    {"id": "builtin:config", "glob": "*.{yml,yaml,toml,json}",
     "rule": "Config: secrets in plaintext, permissive defaults, "
             "pinned versions, least privilege."},
    {"id": "builtin:docs", "glob": "*.md",
     "rule": "Docs: claims match code, counts are measured, "
             "no stale numbers."},
    {"id": "builtin:default", "glob": "*",
     "rule": "General: correctness, security, error handling, "
             "tests for changed behaviour."},
]

_CHECKS = [
    ("mutable_default", re.compile(r"def \w+\([^)]*=\s*(\[\]|\{\})"),
     "bug", "high", "Mutable default argument is shared across calls."),
    ("bare_except", re.compile(r"^\s*except\s*:"),
     "bug", "medium", "Bare except swallows KeyboardInterrupt/SystemExit."),
    ("eval_call", re.compile(r"\b(eval|exec)\s*\("),
     "security", "high", "eval/exec on data is code injection surface."),
    ("sql_format", re.compile(
        r"(execute|executemany|query)\s*\(\s*(f['\"]|.*%|.*\.format\()"),
     "security", "critical", "String-formatted SQL is injection surface."),
    ("shell_true", re.compile(r"shell\s*=\s*True"),
     "security", "high", "shell=True with interpolated input is "
     "command injection surface."),
    ("todo_marker", re.compile(r"\b(TODO|FIXME|XXX)\b"),
     "maintainability", "low", "Unresolved TODO/FIXME in changed lines."),
]


def _sha(obj: Any) -> str:
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _err(kind: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": kind, "error": message,
            "gating_authorized": False}


def _added_lines(diff: str) -> list[tuple[int, str]]:
    """(new-file line number, text) for added lines in a unified diff."""
    out: list[tuple[int, str]] = []
    new_line = 0
    for raw in diff.splitlines():
        if raw.startswith("@@"):
            m = re.search(r"\+(\d+)", raw)
            new_line = int(m.group(1)) if m else 0
        elif raw.startswith("+") and not raw.startswith("+++"):
            out.append((new_line, raw[1:]))
            new_line += 1
        elif raw.startswith("-") and not raw.startswith("---"):
            continue
        elif raw.startswith(" "):
            new_line += 1
    return out


def _diff_lines(diff: str) -> dict[int, str]:
    """New-file line number -> text for added and context lines."""
    out: dict[int, str] = {}
    new_line = 0
    for raw in diff.splitlines():
        if raw.startswith("@@"):
            m = re.search(r"\+(\d+)", raw)
            new_line = int(m.group(1)) if m else 0
        elif raw.startswith("+") and not raw.startswith("+++"):
            out[new_line] = raw[1:]
            new_line += 1
        elif raw.startswith("-") and not raw.startswith("---"):
            continue
        elif raw.startswith(" "):
            out[new_line] = raw[1:]
            new_line += 1
    return out


def select_files(files: list[dict[str, Any]],
                 include: list[str] | None = None,
                 exclude: list[str] | None = None) -> dict[str, Any]:
    """Deterministic selection: every file accounted, none skipped."""
    if len(files) > MAX_FILES:
        return _err("bad_input",
                    f"too many files: {len(files)} > cap {MAX_FILES}")
    total = sum(len(str(f.get("diff") or "")) for f in files)
    if total > MAX_TOTAL_DIFF_CHARS:
        return _err("bad_input",
                    f"total diff {total} chars > cap "
                    f"{MAX_TOTAL_DIFF_CHARS}")
    decisions = []
    for f in files:
        path = str(f.get("path") or "")
        diff = str(f.get("diff") or "")
        reason = None
        if not path:
            reason = "missing_path"
        elif _SECRET_PATH.search(path):
            reason = "secret_path"
        elif f.get("binary"):
            reason = "binary"
        elif str(f.get("status") or "") == "deleted":
            reason = "deleted"
        elif len(diff) > MAX_DIFF_CHARS:
            reason = "oversize_diff"
        elif _SECRET_CONTENT.search(diff):
            reason = "secret_content"
        elif exclude and any(fnmatch.fnmatch(path, g) for g in exclude):
            reason = "caller_exclude"
        elif include and not any(fnmatch.fnmatch(path, g)
                                 for g in include):
            reason = "caller_include_miss"
        else:
            name = path.rsplit("/", 1)[-1]
            ext = ("." + name.rsplit(".", 1)[-1].lower()
                   if "." in name else "")
            if ext not in _TEXT_EXTENSIONS and name not in _TEXT_NAMES:
                reason = "unsupported_extension"
        decisions.append({
            "path": path,
            "decision": "excluded" if reason else "included",
            "reason": reason or "selected",
            "added_lines": len(_added_lines(diff)) if not reason else 0,
        })
    included = [d["path"] for d in decisions
                if d["decision"] == "included"]
    receipt = {
        "total_files": len(files),
        "included": included,
        "excluded": [{"path": d["path"], "reason": d["reason"]}
                     for d in decisions if d["decision"] == "excluded"],
        "accounted": len(decisions),
        "silent_skips": len(files) - len(decisions),
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "decisions": decisions, "receipt": receipt}


def _family(path: str) -> str:
    directory, _, name = path.rpartition("/")
    stem = name.rsplit(".", 1)[0]
    stem = re.sub(r"_(en|zh|ja|ko|fr|de|es|pt|ru)$", "", stem)
    stem = re.sub(r"^test_", "", stem)
    stem = re.sub(r"_test$", "", stem)
    return f"{directory}/{stem}"


def group_files(decisions: list[dict[str, Any]]) -> dict[str, Any]:
    """Deterministic grouping policy; the LLM never groups either."""
    included = [d for d in decisions if d["decision"] == "included"]
    churn = sum(d["added_lines"] for d in included)
    if included and churn <= BUNDLE_CHURN_LINES:
        strategy = "bundle_all_small_churn"
        groups = [[d["path"] for d in included]]
    else:
        strategy = "family_bundle"
        families: dict[str, list[str]] = {}
        for d in included:
            families.setdefault(_family(d["path"]), []).append(d["path"])
        groups = []
        for family in sorted(families):
            paths = sorted(families[family])
            for i in range(0, len(paths), MAX_GROUP_FILES):
                groups.append(paths[i:i + MAX_GROUP_FILES])
    contexts = []
    for idx, paths in enumerate(groups):
        contexts.append({
            "group": idx,
            "files": paths,
            "context_id": _sha({"group": idx, "files": paths})[:16],
            "isolated": True,
        })
    flat = [p for g in groups for p in g]
    isolation = {
        "disjoint": len(flat) == len(set(flat)),
        "union_equals_included": sorted(flat) == sorted(
            d["path"] for d in included),
        "groups": len(groups),
        "max_files_per_group": MAX_GROUP_FILES,
    }
    return {"ok": True, "strategy": strategy, "churn_lines": churn,
            "contexts": contexts, "isolation": isolation,
            "llm_grouping": False}


def _glob_match(path: str, glob: str) -> bool:
    if "{" in glob and "}" in glob:
        pre, rest = glob.split("{", 1)
        inner, post = rest.split("}", 1)
        return any(fnmatch.fnmatch(path, pre + alt + post)
                   or fnmatch.fnmatch(path.rsplit("/", 1)[-1],
                                      pre + alt + post)
                   for alt in inner.split(","))
    return (fnmatch.fnmatch(path, glob)
            or fnmatch.fnmatch(path.rsplit("/", 1)[-1], glob))


def match_rules(paths: list[str],
                caller_rules: list[dict[str, Any]] | None = None
                ) -> dict[str, Any]:
    """Per-file first-match rules; effective set hash-pinned."""
    caller = caller_rules or []
    if len(caller) > MAX_RULES:
        return _err("bad_input",
                    f"too many rules: {len(caller)} > cap {MAX_RULES}")
    effective = []
    for rule in caller:
        effective.append({"id": str(rule.get("id") or "caller"),
                          "glob": str(rule.get("glob") or "*"),
                          "rule": str(rule.get("rule") or "")})
    effective.extend(_BUILTIN_RULES)
    matched = {}
    for path in paths:
        for rule in effective:
            if _glob_match(path, rule["glob"]):
                matched[path] = {"rule_id": rule["id"],
                                 "rule": rule["rule"]}
                break
    return {"ok": True, "matched": matched,
            "rules_sha256": _sha(effective),
            "caller_rules": len(caller),
            "builtin_rules": len(_BUILTIN_RULES)}


def anchor_comments(comments: list[dict[str, Any]],
                    files: list[dict[str, Any]],
                    head_sha: str,
                    expected_head_sha: str = "") -> dict[str, Any]:
    """Exact-head line anchoring; drift is refused, never relocated."""
    if len(comments) > MAX_COMMENTS:
        return _err("bad_input",
                    f"too many comments: {len(comments)} > cap "
                    f"{MAX_COMMENTS}")
    if expected_head_sha and head_sha != expected_head_sha:
        return _err("refused",
                    f"anchor drift: head {head_sha!r} != expected "
                    f"{expected_head_sha!r}; comments refused, not "
                    "re-located")
    by_path = {str(f.get("path") or ""): str(f.get("diff") or "")
               for f in files}
    anchored, refused = [], []
    for c in comments:
        path = str(c.get("path") or "")
        line = c.get("line")
        lines = _diff_lines(by_path.get(path, ""))
        if path not in by_path:
            refused.append({"path": path, "line": line,
                            "reason": "path_not_in_diff"})
        elif not isinstance(line, int) or line not in lines:
            refused.append({"path": path, "line": line,
                            "reason": "line_not_in_diff_anchor_drift"})
        else:
            anchored.append({
                "path": path, "line": line,
                "end_line": c.get("end_line") or line,
                "category": str(c.get("category") or "other"),
                "severity": str(c.get("severity") or "medium"),
                "body": str(c.get("body") or ""),
                "check": str(c.get("check") or ""),
                "line_text_sha256": hashlib.sha256(
                    lines[line].encode("utf-8")).hexdigest(),
                "head_sha": head_sha,
            })
    return {"ok": True, "anchored": anchored, "refused": refused,
            "head_sha": head_sha}


def deterministic_checks(files: list[dict[str, Any]],
                         included: list[str]) -> list[dict[str, Any]]:
    """The measurement floor: pattern checks on added lines only."""
    comments = []
    for f in files:
        path = str(f.get("path") or "")
        if path not in included:
            continue
        for line_no, text in _added_lines(str(f.get("diff") or "")):
            for check_id, pattern, category, severity, body in _CHECKS:
                if pattern.search(text):
                    comments.append({
                        "path": path, "line": line_no,
                        "category": category, "severity": severity,
                        "body": body, "check": check_id})
    return comments


_CANARY_FILES = [
    {"path": "src/canary.py", "diff":
     "@@ -1,2 +1,8 @@\n"
     " def ok():\n"
     "+def bad(items=[]):\n"
     "+    try:\n"
     "+        eval(user_input)\n"
     "+    except:\n"
     "+        pass\n"
     "+    cursor.execute(f\"SELECT * FROM t WHERE id={uid}\")\n"
     "+    subprocess.run(cmd, shell=True)\n"},
    {"path": "src/clean.py", "diff":
     "@@ -1,1 +1,3 @@\n"
     " x = 1\n"
     "+def good(items=None):\n"
     "+    return list(items or [])\n"},
]
_CANARY_EXPECTED = [
    {"path": "src/canary.py", "line": 2, "check": "mutable_default"},
    {"path": "src/canary.py", "line": 4, "check": "eval_call"},
    {"path": "src/canary.py", "line": 5, "check": "bare_except"},
    {"path": "src/canary.py", "line": 7, "check": "sql_format"},
    {"path": "src/canary.py", "line": 8, "check": "shell_true"},
]


def measure_precision_recall(expected: list[dict[str, Any]],
                             actual: list[dict[str, Any]]
                             ) -> dict[str, Any]:
    """Precision/recall before authority; gating stays unauthorized."""
    def key(item: dict[str, Any]) -> tuple:
        return (str(item.get("path") or ""), item.get("line"),
                str(item.get("check") or item.get("category") or ""))
    exp, act = {key(e) for e in expected}, {key(a) for a in actual}
    tp, fp, fn = len(exp & act), len(act - exp), len(exp - act)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = (2 * precision * recall / (precision + recall)
          if precision + recall else 0.0)
    return {"ok": True, "true_positives": tp, "false_positives": fp,
            "false_negatives": fn, "precision": round(precision, 4),
            "recall": round(recall, 4), "f1": round(f1, 4),
            "sample_size": len(exp),
            "gating_authorized": False,
            "gating_reason": "measured on fixture canary only; "
                             "blocking authority requires precision/"
                             "recall on a real corpus at team-agreed "
                             "thresholds"}


def run_canary() -> dict[str, Any]:
    selection = select_files(_CANARY_FILES)
    comments = deterministic_checks(
        _CANARY_FILES, selection["receipt"]["included"])
    anchored = anchor_comments(comments, _CANARY_FILES, "canary-head")
    measured = measure_precision_recall(_CANARY_EXPECTED, comments)
    return {"ok": True, "fixture": True, "live": False,
            "expected": _CANARY_EXPECTED, "comments": comments,
            "anchored": anchored["anchored"],
            "refused": anchored["refused"], "measurement": measured,
            "gating_authorized": False}


def _parse_json_list(raw: Any, name: str) -> list[dict[str, Any]] | dict:
    if raw is None or raw == "":
        return []
    if isinstance(raw, list):
        return raw
    try:
        parsed = json.loads(str(raw))
    except json.JSONDecodeError:
        return _err("bad_input", f"{name} must be a JSON list")
    if not isinstance(parsed, list):
        return _err("bad_input", f"{name} must be a JSON list")
    return parsed


def code_review(action: str = "status", query: str = "",
                files: Any = None, rules: Any = None,
                comments: Any = None, expected: Any = None,
                head_sha: str = "", expected_head_sha: str = "",
                include: Any = None, exclude: Any = None
                ) -> dict[str, Any]:
    """Devon-native reviewer: deterministic scope, measured comments."""
    action = (action or "status").strip().lower()
    if query and action == "status":
        q = query.lower()
        for word, mapped in (("canary", "canary"), ("measure", "measure"),
                             ("group", "group"), ("rule", "rules"),
                             ("anchor", "anchor"), ("select", "select"),
                             ("review", "review")):
            if word in q:
                action = mapped
                break
    if action == "status":
        return {"ok": True, "tool": "code_review",
                "upstream": "alibaba/open-code-review (Apache-2.0), "
                            "clean-room concepts, no code copied",
                "actions": ["status", "select", "group", "rules",
                            "plan", "anchor", "review", "canary",
                            "measure"],
                "llm_picks_files": False, "llm_grouping": False,
                "gating_authorized": False, "live": False,
                "caps": {"files": MAX_FILES,
                         "diff_chars_per_file": MAX_DIFF_CHARS,
                         "comments": MAX_COMMENTS, "rules": MAX_RULES,
                         "group_files": MAX_GROUP_FILES}}
    if action == "canary":
        return run_canary()
    file_list = _parse_json_list(files, "files")
    if isinstance(file_list, dict):
        return file_list
    if action == "measure":
        exp = _parse_json_list(expected, "expected")
        act = _parse_json_list(comments, "comments")
        if isinstance(exp, dict):
            return exp
        if isinstance(act, dict):
            return act
        return measure_precision_recall(exp, act)
    if not file_list:
        return _err("bad_input",
                    f"action {action!r} needs files: JSON list of "
                    "{path, diff, status?, binary?}")
    inc = _parse_json_list(include, "include") or None
    exc = _parse_json_list(exclude, "exclude") or None
    selection = select_files(file_list, inc, exc)  # type: ignore[arg-type]
    if not selection.get("ok"):
        return selection
    if action == "select":
        return {**selection, "fixture": True, "live": False,
                "gating_authorized": False}
    grouping = group_files(selection["decisions"])
    if action == "group":
        return {"ok": True, "selection": selection["receipt"],
                **grouping, "fixture": True, "live": False,
                "gating_authorized": False}
    rule_list = _parse_json_list(rules, "rules")
    if isinstance(rule_list, dict):
        return rule_list
    matched = match_rules(selection["receipt"]["included"], rule_list)
    if not matched.get("ok"):
        return matched
    if action == "rules":
        return {"ok": True, "selection": selection["receipt"],
                **matched, "fixture": True, "live": False,
                "gating_authorized": False}
    if action == "plan":
        plan = {"selection": selection["receipt"],
                "grouping": grouping, "rules": matched,
                "head_sha": head_sha, "llm_picks_files": False}
        plan["plan_sha256"] = _sha(plan)
        return {"ok": True, **plan, "fixture": True, "live": False,
                "gating_authorized": False}
    if action == "anchor":
        comment_list = _parse_json_list(comments, "comments")
        if isinstance(comment_list, dict):
            return comment_list
        return {**anchor_comments(comment_list, file_list, head_sha,
                                  expected_head_sha),
                "fixture": True, "live": False,
                "gating_authorized": False}
    if action == "review":
        found = deterministic_checks(
            file_list, selection["receipt"]["included"])
        anchored = anchor_comments(found, file_list, head_sha,
                                   expected_head_sha)
        if not anchored.get("ok"):
            return anchored
        receipt = {"selection": selection["receipt"],
                   "grouping_strategy": grouping["strategy"],
                   "isolation": grouping["isolation"],
                   "rules_sha256": matched["rules_sha256"],
                   "head_sha": head_sha,
                   "comments": len(anchored["anchored"]),
                   "refused": len(anchored["refused"])}
        receipt["receipt_sha256"] = _sha(receipt)
        return {"ok": True, "comments": anchored["anchored"],
                "refused": anchored["refused"], "receipt": receipt,
                "checker": "deterministic floor; LLM reviewer plugs "
                           "into the same receipts",
                "fixture": True, "live": False,
                "gating_authorized": False}
    return _err("bad_input", f"unknown action {action!r}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "code_review",
        description=(
            "Devon-native code reviewer (Alibaba Open Code Review "
            "architecture, clean-room): deterministic file selection "
            "with a no-silent-skips receipt, deterministic grouping "
            "into isolated reviewer contexts, per-file glob rules "
            "hash-pinned, exact-head line-anchored comments with "
            "drift refused, seeded-defect canary, precision/recall "
            "harness. The LLM never picks files; gating_authorized "
            "is False until measured on a real corpus. Plain words: "
            "'review this diff', 'run the review canary', 'measure "
            "review precision'. Actions: status, select, group, "
            "rules, plan, anchor, review, canary, measure."
        ),
        capability=Capability.VERIFY_RUN,
        action_capabilities={
            name: Capability.VERIFY_RUN
            for name in ("status", "select", "group", "rules", "plan",
                         "anchor", "review", "canary", "measure")},
        needs_brain=False,
        annotations={"idempotent": True, "open_world": False},
        metadata={"graph": {
            "inputs": ["code.diff", "code.review-rules",
                       "code.review-comments"],
            "outputs": ["code.review-receipt", "code.review-comment",
                        "code.review-measurement"],
            "cost": ["local"],
            "latency": ["local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|select|group|rules|plan|anchor|"
                      "review|canary|measure",
            "query": "str — plain words, e.g. 'run the review canary'",
            "files": "JSON list — [{path, diff, status?, binary?}]",
            "rules": "JSON list — caller [{id, glob, rule}], first "
                     "match wins over built-ins",
            "comments": "JSON list — [{path, line, category, "
                        "severity, body}] for anchor/measure",
            "expected": "JSON list — expected findings for measure",
            "head_sha": "str — exact head the comments anchor to",
            "expected_head_sha": "str — refuse on mismatch (drift)",
        },
        examples=["review this diff", "run the review canary",
                  "measure review precision and recall"],
    )
    def code_review_tool(action: str = "status", query: str = "",
                         files: str = "", rules: str = "",
                         comments: str = "", expected: str = "",
                         head_sha: str = "",
                         expected_head_sha: str = "") -> dict[str, Any]:
        return code_review(action=action, query=query, files=files,
                           rules=rules, comments=comments,
                           expected=expected, head_sha=head_sha,
                           expected_head_sha=expected_head_sha)
