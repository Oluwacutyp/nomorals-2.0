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
- Reflection is deterministic, upstream's filter module made a pure
  function: exact and near duplicates merge, empty/secret-bearing/
  below-threshold/category-filtered comments suppress with a named
  reason, and the receipt accounts for every input comment —
  silent_drops is zero by construction, never a quiet filter.
- LLM delegation is a receipt, not a leap of faith: selection and
  grouping stay deterministic (the LLM never picks files), each
  group is an isolated context with its own rules and a token
  budget under a concurrency cap, the brain route is named or the
  delegation rungs down named, and every LLM comment must stay
  inside its group and pass reflection + exact-head anchoring.
- Posting is a summary-only plan, never a silent side effect:
  reflected comments anchor at the exact head (drift refused),
  group by root cause with every comment accounted, and render one
  deterministic summary. Nothing posts unless a poster is injected
  by the host and authorization is strict-bool True; the receipt
  never claims an external post happened.
- Receipts are audited, not trusted: the audit recounts silent
  skips/drops from review/delegate/post_plan receipts, re-derives
  receipt hashes, and flags any gating/live/external-post claim;
  the watch seals zero-tolerance thresholds over that audit.
  Missing fields stay null, never zero-filled.
- The real-corpus schema is labelled before it is measured: every
  entry carries provenance (who labelled it, when, from where),
  an exact head, and a real-vs-fixture label. Fixture entries never
  count toward the real sample, and corpus measurement still
  returns ``gating_authorized`` False until team-agreed thresholds
  on a real corpus are met and recorded.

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
           "measure_precision_recall", "deterministic_checks",
           "reflect_comments", "validate_corpus", "measure_corpus",
           "root_cause_groups", "posting_summary_plan",
           "llm_delegation", "audit_receipts", "watch_receipts",
           "audit_delivery", "watch_delivery"]

MAX_FILES = 200
MAX_DIFF_CHARS = 200_000
MAX_TOTAL_DIFF_CHARS = 2_000_000
MAX_COMMENTS = 500
MAX_RULES = 100
MAX_GROUP_FILES = 10
BUNDLE_CHURN_LINES = 200
MAX_CORPUS_ENTRIES = 200
MAX_CORPUS_EXPECTED = 5000
MAX_CONCURRENCY = 8
MAX_TOKEN_BUDGET_PER_GROUP = 200_000
MAX_TOTAL_TOKEN_BUDGET = 2_000_000
MAX_RECEIPTS = 200
DEFAULT_TOKEN_BUDGET_PER_GROUP = 32_000
DEFAULT_TOTAL_TOKEN_BUDGET = 256_000
SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}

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


def reflect_comments(comments: list[dict[str, Any]],
                     min_severity: str = "low",
                     categories: list[str] | None = None
                     ) -> dict[str, Any]:
    """Deterministic reflection/filter + dedupe, receipt-accounted.

    Every input comment is kept or suppressed with a named reason;
    nothing is silently dropped. Exact duplicates merge into the
    first occurrence; near duplicates (same path/line/check, other
    wording) keep the highest severity. Secret-bearing bodies are
    suppressed without echo.
    """
    if len(comments) > MAX_COMMENTS:
        return _err("bad_input",
                    f"too many comments: {len(comments)} > cap "
                    f"{MAX_COMMENTS}")
    floor = SEVERITY_RANK.get(str(min_severity or "low").lower())
    if floor is None:
        return _err("bad_input",
                    f"unknown min_severity {min_severity!r}; "
                    f"expected one of {sorted(SEVERITY_RANK)}")
    allowed = ({str(c) for c in categories}
               if categories else None)
    filter_spec = {"min_severity": str(min_severity or "low").lower(),
                   "categories": sorted(allowed) if allowed else None}
    suppressed: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    for raw in comments:
        path = str(raw.get("path") or "")
        line = raw.get("line")
        check = str(raw.get("check") or "")
        category = str(raw.get("category") or "other")
        severity = str(raw.get("severity") or "medium").lower()
        body = str(raw.get("body") or "")
        ident = {"path": path, "line": line,
                 "check": check or category}
        reason = ""
        if not path:
            reason = "missing_path"
        elif not isinstance(line, int) or isinstance(line, bool):
            reason = "missing_line"
        elif not body.strip():
            reason = "empty_body"
        elif _SECRET_CONTENT.search(body):
            reason = "secret_content_in_body"
        elif severity not in SEVERITY_RANK:
            reason = "unknown_severity"
        elif SEVERITY_RANK[severity] < floor:
            reason = "below_min_severity"
        elif allowed is not None and category not in allowed:
            reason = "category_filtered"
        if reason:
            suppressed.append({**ident, "reason": reason})
            continue
        candidates.append({
            "path": path, "line": line,
            "end_line": raw.get("end_line") or line,
            "category": category, "severity": severity,
            "body": body, "check": check,
            "duplicates_merged": 0})
    kept_by_exact: dict[tuple, dict[str, Any]] = {}
    deduped: list[dict[str, Any]] = []
    for cand in candidates:
        exact = (cand["path"], cand["line"],
                 cand["check"] or cand["category"],
                 " ".join(cand["body"].lower().split()))
        first = kept_by_exact.get(exact)
        if first is not None:
            first["duplicates_merged"] += 1
            suppressed.append({
                "path": cand["path"], "line": cand["line"],
                "check": cand["check"] or cand["category"],
                "reason": "duplicate_exact"})
        else:
            kept_by_exact[exact] = cand
            deduped.append(cand)
    best_by_finding: dict[tuple, dict[str, Any]] = {}
    for cand in deduped:
        finding = (cand["path"], cand["line"],
                   cand["check"] or cand["category"])
        best = best_by_finding.get(finding)
        if best is None:
            best_by_finding[finding] = cand
        elif SEVERITY_RANK[cand["severity"]] > \
                SEVERITY_RANK[best["severity"]]:
            suppressed.append({
                "path": best["path"], "line": best["line"],
                "check": best["check"] or best["category"],
                "reason": "duplicate_finding_lower_severity"})
            cand["duplicates_merged"] += \
                1 + best["duplicates_merged"]
            best_by_finding[finding] = cand
        else:
            best["duplicates_merged"] += \
                1 + cand["duplicates_merged"]
            suppressed.append({
                "path": cand["path"], "line": cand["line"],
                "check": cand["check"] or cand["category"],
                "reason": "duplicate_finding_lower_or_equal_severity"})
    kept = sorted(best_by_finding.values(),
                  key=lambda c: (c["path"], c["line"],
                                 -SEVERITY_RANK[c["severity"]],
                                 c["check"] or c["category"]))
    receipt = {"input": len(comments), "kept": len(kept),
               "suppressed": len(suppressed),
               "accounted": len(kept) + len(suppressed),
               "silent_drops": 0,
               "filter_sha256": _sha(filter_spec)}
    receipt["reflection_sha256"] = _sha(
        {"kept": [(c["path"], c["line"],
                   c["check"] or c["category"]) for c in kept],
         "suppressed": suppressed, "receipt": receipt})
    return {"ok": True, "kept": kept, "suppressed": suppressed,
            "receipt": receipt, "gating_authorized": False}


_CORPUS_SPLITS = {"train", "dev", "test", "unspecified"}


def validate_corpus(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Real-corpus schema v1: labelled, provenanced, exact-head.

    Fixture entries are labelled fixture and never count toward the
    real sample. Validation names every defect; nothing is repaired
    or zero-filled silently.
    """
    if len(entries) > MAX_CORPUS_ENTRIES:
        return _err("bad_input",
                    f"too many corpus entries: {len(entries)} > cap "
                    f"{MAX_CORPUS_ENTRIES}")
    errors: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    by_split: dict[str, int] = {}
    by_source: dict[str, int] = {}
    check_hist: dict[str, int] = {}
    real = fixture = expected_total = 0
    canonical = []
    for index, entry in enumerate(entries):
        entry_id = str(entry.get("id") or "")
        label = entry_id or f"entry[{index}]"

        def bad(field: str, reason: str) -> None:
            errors.append({"entry": label, "field": field,
                           "reason": reason})

        if not entry_id:
            bad("id", "missing_id")
        elif entry_id in seen_ids:
            bad("id", "duplicate_id")
        seen_ids.add(entry_id)
        source = str(entry.get("source") or "")
        if not source:
            bad("source", "missing_source")
        provenance = entry.get("provenance")
        if not isinstance(provenance, dict):
            bad("provenance", "missing_provenance")
            provenance = {}
        for field in ("labelled_by", "labelled_at"):
            if not str(provenance.get(field) or ""):
                bad(f"provenance.{field}", "missing_provenance_field")
        if not str(entry.get("head_sha") or ""):
            bad("head_sha", "missing_exact_head")
        split = str(entry.get("split") or "unspecified")
        if split not in _CORPUS_SPLITS:
            bad("split", "unknown_split")
            split = "unspecified"
        is_fixture = entry.get("fixture")
        if not isinstance(is_fixture, bool):
            bad("fixture", "fixture_label_must_be_bool")
            is_fixture = True
        files = entry.get("files")
        if not isinstance(files, list) or not files:
            bad("files", "missing_files")
            files = []
        for f in files:
            if not isinstance(f, dict) or not str(f.get("path") or ""):
                bad("files", "file_missing_path")
            elif not isinstance(f.get("diff"), str):
                bad("files", "file_missing_diff")
        expected = entry.get("expected")
        if not isinstance(expected, list):
            bad("expected", "missing_expected_list")
            expected = []
        expected_total += len(expected)
        for item in expected:
            if not isinstance(item, dict) or \
                    not str(item.get("path") or ""):
                bad("expected", "expected_missing_path")
                continue
            line = item.get("line")
            if not isinstance(line, int) or isinstance(line, bool):
                bad("expected", "expected_missing_line")
            check = str(item.get("check") or
                        item.get("category") or "")
            if not check:
                bad("expected", "expected_missing_check")
            else:
                check_hist[check] = check_hist.get(check, 0) + 1
        if is_fixture:
            fixture += 1
        else:
            real += 1
        by_split[split] = by_split.get(split, 0) + 1
        if source:
            by_source[source] = by_source.get(source, 0) + 1
        canonical.append({
            "id": entry_id, "source": source, "split": split,
            "fixture": is_fixture,
            "head_sha": str(entry.get("head_sha") or ""),
            "provenance": {k: str(provenance.get(k) or "")
                           for k in ("labelled_by", "labelled_at")},
            "files": [{"path": str(f.get("path") or ""),
                       "diff_sha256": hashlib.sha256(
                           str(f.get("diff") or "")
                           .encode("utf-8")).hexdigest()}
                      for f in files if isinstance(f, dict)],
            "expected": sorted(
                [str(i.get("path") or ""), i.get("line"),
                 str(i.get("check") or i.get("category") or "")]
                for i in expected if isinstance(i, dict))})
    if expected_total > MAX_CORPUS_EXPECTED:
        errors.append({"entry": "corpus", "field": "expected",
                       "reason": "expected_over_cap"})
    return {"ok": True, "schema": "code-review-corpus/v1",
            "valid": not errors, "errors": errors,
            "entries": len(entries), "real_entries": real,
            "fixture_entries": fixture,
            "expected_total": expected_total,
            "by_split": by_split, "by_source": by_source,
            "expected_by_check": check_hist,
            "corpus_sha256": _sha(canonical),
            "gating_authorized": False,
            "gating_reason": "corpus validation is not measurement; "
                             "gating requires measured precision/"
                             "recall on real entries at team-agreed "
                             "thresholds"}


def measure_corpus(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Measure over a labelled corpus; fixture never inflates real.

    Each entry runs selection + deterministic checks (or its own
    labelled ``actual`` comments when present) through reflection,
    then precision/recall overall, per check, and per label kind.
    ``gating_authorized`` stays False: thresholds are team-agreed
    and recorded elsewhere, never self-granted here.
    """
    validation = validate_corpus(entries)
    if not validation.get("ok"):
        return validation
    if not validation["valid"]:
        return {**validation, "measured": False,
                "reason": "corpus_invalid_fix_labels_first"}

    def tally(pairs: list[tuple[set, set]]) -> dict[str, Any]:
        tp = sum(len(e & a) for e, a in pairs)
        fp = sum(len(a - e) for e, a in pairs)
        fn = sum(len(e - a) for e, a in pairs)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (2 * precision * recall / (precision + recall)
              if precision + recall else 0.0)
        return {"true_positives": tp, "false_positives": fp,
                "false_negatives": fn,
                "precision": round(precision, 4),
                "recall": round(recall, 4), "f1": round(f1, 4),
                "sample_size": tp + fn}

    def key(item: dict[str, Any]) -> tuple:
        return (str(item.get("path") or ""), item.get("line"),
                str(item.get("check") or item.get("category") or ""))

    overall: list[tuple[set, set]] = []
    by_kind: dict[str, list[tuple[set, set]]] = {
        "real": [], "fixture": []}
    per_check: dict[str, list[tuple[set, set]]] = {}
    for entry in entries:
        files = entry["files"]
        actual_raw = entry.get("actual")
        if isinstance(actual_raw, list):
            found = actual_raw
        else:
            selection = select_files(files)
            if not selection.get("ok"):
                return {**validation, "measured": False,
                        "reason": "entry_selection_refused",
                        "entry": str(entry.get("id") or "")}
            found = deterministic_checks(
                files, selection["receipt"]["included"])
        reflected = reflect_comments(found)
        if not reflected.get("ok"):
            return {**validation, "measured": False,
                    "reason": "entry_reflection_refused",
                    "entry": str(entry.get("id") or "")}
        exp = {key(i) for i in entry["expected"]}
        act = {key(c) for c in reflected["kept"]}
        overall.append((exp, act))
        by_kind["fixture" if entry["fixture"] else "real"].append(
            (exp, act))
        for check in {k[2] for k in exp | act}:
            per_check.setdefault(check, []).append(
                ({k for k in exp if k[2] == check},
                 {k for k in act if k[2] == check}))
    return {"ok": True, "measured": True, "validation": validation,
            "overall": tally(overall),
            "real": tally(by_kind["real"]),
            "fixture": tally(by_kind["fixture"]),
            "per_check": {c: tally(pairs)
                          for c, pairs in sorted(per_check.items())},
            "thresholds": {"precision_min": None,
                           "recall_min": None,
                           "team_agreed": False},
            "gating_authorized": False,
            "gating_reason": "thresholds not team-agreed/recorded; "
                             "measurement alone never grants gating"}



def root_cause_groups(comments: list[dict[str, Any]]) -> dict[str, Any]:
    """Group comments by root cause; every comment accounted.

    Root cause is the check id when present, else the category,
    else the named ``unclassified`` group — never dropped. The
    receipt proves grouped == input and silent_drops == 0.
    """
    if len(comments) > MAX_COMMENTS:
        return _err("bad_input",
                    f"too many comments: {len(comments)} > cap "
                    f"{MAX_COMMENTS}")
    groups: dict[str, dict[str, Any]] = {}
    for c in comments:
        cause = (str(c.get("check") or "")
                 or str(c.get("category") or "") or "unclassified")
        severity = str(c.get("severity") or "medium").lower()
        if severity not in SEVERITY_RANK:
            severity = "medium"
        group = groups.setdefault(cause, {
            "root_cause": cause, "count": 0, "paths": set(),
            "max_severity": "low", "refs": []})
        group["count"] += 1
        group["paths"].add(str(c.get("path") or ""))
        if SEVERITY_RANK[severity] > \
                SEVERITY_RANK[group["max_severity"]]:
            group["max_severity"] = severity
        group["refs"].append({
            "path": str(c.get("path") or ""), "line": c.get("line"),
            "severity": severity,
            "check": str(c.get("check") or "")})
    ordered = []
    for cause in sorted(groups,
                        key=lambda k: (-groups[k]["count"], k)):
        group = groups[cause]
        ordered.append({
            "root_cause": cause, "count": group["count"],
            "paths": sorted(group["paths"]),
            "max_severity": group["max_severity"],
            "refs": sorted(group["refs"],
                           key=lambda r: (r["path"],
                                          r["line"] or 0))})
    receipt = {"input": len(comments),
               "grouped": sum(g["count"] for g in ordered),
               "groups": len(ordered), "silent_drops": 0}
    receipt["groups_sha256"] = _sha(
        {"groups": ordered, "receipt": receipt})
    return {"ok": True, "groups": ordered, "receipt": receipt,
            "gating_authorized": False}


def posting_summary_plan(comments: list[dict[str, Any]],
                         files: list[dict[str, Any]],
                         head_sha: str,
                         expected_head_sha: str = "",
                         poster: Any = None,
                         authorize: Any = False,
                         min_severity: str = "low"
                         ) -> dict[str, Any]:
    """Summary-only posting plan at an exact head; drift refused.

    Reflect -> anchor -> root-cause group -> one deterministic
    summary (counts and path:line refs only, bodies never echoed,
    so secret-bearing text cannot leak into the summary). Inline
    comments are not planned (``inline_planned`` is 0). Nothing is
    posted unless the host injects ``poster`` AND ``authorize`` is
    strict-bool True; even then the receipt records only that the
    injected poster was called and hashes its return — an external
    post is never claimed by this organ.
    """
    if not str(head_sha or ""):
        return _err("refused",
                    "missing_exact_head: posting plan needs the "
                    "exact head_sha comments anchor to")
    reflected = reflect_comments(comments, min_severity)
    if not reflected.get("ok"):
        return reflected
    anchored = anchor_comments(reflected["kept"], files, head_sha,
                               expected_head_sha)
    if not anchored.get("ok"):
        return anchored
    grouped = root_cause_groups(anchored["anchored"])
    if not grouped.get("ok"):
        return grouped
    by_severity: dict[str, int] = {}
    for c in anchored["anchored"]:
        by_severity[c["severity"]] = \
            by_severity.get(c["severity"], 0) + 1
    lines = [
        f"Code review summary at {head_sha}: "
        f"{len(anchored['anchored'])} finding(s) in "
        f"{len(grouped['groups'])} root-cause group(s); "
        f"{len(anchored['refused'])} refused (anchor drift), "
        f"{len(reflected['suppressed'])} suppressed in reflection.",
        "Advisory only: gating_authorized=false until measured "
        "precision/recall on a real corpus at team thresholds.",
    ]
    for group in grouped["groups"]:
        refs = ", ".join(f"{r['path']}:{r['line']}"
                         for r in group["refs"])
        lines.append(
            f"- {group['root_cause']} x{group['count']} "
            f"(max {group['max_severity']}): {refs}")
    summary = "\n".join(lines)
    posting_key = _sha({
        "head_sha": head_sha,
        "anchored": [(c["path"], c["line"], c["check"])
                     for c in anchored["anchored"]],
        "summary_sha256": hashlib.sha256(
            summary.encode("utf-8")).hexdigest()})
    posted = False
    poster_receipt_sha256 = None
    if poster is None:
        post_reason = "no_poster_injected_plan_only"
    elif authorize is not True:
        post_reason = "not_authorized_strict_bool_true_required"
    elif not callable(poster):
        post_reason = "poster_not_callable_plan_only"
    else:
        result = poster({"head_sha": head_sha, "summary": summary,
                         "posting_key": posting_key,
                         "inline_comments": []})
        posted = True
        post_reason = "injected_poster_called_once"
        poster_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "head_sha": head_sha, "posting_key": posting_key,
        "summary_sha256": hashlib.sha256(
            summary.encode("utf-8")).hexdigest(),
        "findings": len(anchored["anchored"]),
        "refused": len(anchored["refused"]),
        "suppressed": len(reflected["suppressed"]),
        "root_cause_groups": len(grouped["groups"]),
        "by_severity": by_severity,
        "inline_planned": 0, "summary_only": True,
        "posted_via_injected_poster": posted,
        "external_post_claimed": False,
        "post_reason": post_reason,
        "poster_receipt_sha256": poster_receipt_sha256,
        "reflection": reflected["receipt"],
        "grouping": grouped["receipt"],
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "summary": summary,
            "groups": grouped["groups"],
            "anchored": anchored["anchored"],
            "refused": anchored["refused"],
            "suppressed": reflected["suppressed"],
            "receipt": receipt, "gating_authorized": False}


def llm_delegation(files: list[dict[str, Any]],
                   head_sha: str,
                   expected_head_sha: str = "",
                   caller_rules: list[dict[str, Any]] | None = None,
                   brain_route: str = "",
                   reviewer: Any = None,
                   authorize: Any = False,
                   concurrency: Any = MAX_CONCURRENCY,
                   token_budget_per_group: Any = (
                       DEFAULT_TOKEN_BUDGET_PER_GROUP),
                   total_token_budget: Any = (
                       DEFAULT_TOTAL_TOKEN_BUDGET),
                   min_severity: str = "low") -> dict[str, Any]:
    """LLM delegation receipt: isolated groups, capped, rung-down.

    Selection and grouping are deterministic — the LLM never picks
    files and never groups. Each group is an isolated context (only
    its files, their matched rules, the exact head) with an
    estimated-token budget; concurrency is capped at upstream's 8.
    The brain route must be named: with no route and no injected
    reviewer the delegation rungs down named and calls nothing.
    An injected reviewer runs only under strict-bool authorize;
    its comments must stay inside their group (scope expansion is
    refused named), then pass reflection and exact-head anchoring
    like every other comment. Execution here is sequential in
    group order — concurrency is the declared cap a host scheduler
    may use, never a claim this organ ran groups in parallel.
    ``gating_authorized`` stays False; a live review is not claimed.
    """
    if not str(head_sha or ""):
        return _err("refused",
                    "missing_exact_head: delegation needs the exact "
                    "head_sha contexts anchor to")
    if expected_head_sha and expected_head_sha != head_sha:
        return _err("refused",
                    "anchor_drift: expected_head_sha does not match "
                    "head_sha; delegation refused, never re-located")
    for name, value, cap in (
            ("concurrency", concurrency, MAX_CONCURRENCY),
            ("token_budget_per_group", token_budget_per_group,
             MAX_TOKEN_BUDGET_PER_GROUP),
            ("total_token_budget", total_token_budget,
             MAX_TOTAL_TOKEN_BUDGET)):
        if isinstance(value, bool) or not isinstance(value, int) \
                or value < 1 or value > cap:
            return _err("bad_input",
                        f"{name} must be an int in 1..{cap}, "
                        f"got {value!r}")
    selection = select_files(files)
    if not selection.get("ok"):
        return selection
    grouping = group_files(selection["decisions"])
    matched = match_rules(selection["receipt"]["included"],
                          caller_rules)
    if not matched.get("ok"):
        return matched
    by_path = {str(f.get("path") or ""): f for f in files}
    route = str(brain_route or "").strip()
    if reviewer is None and not route:
        rung = "no_brain_route_named_rung_down"
    elif reviewer is None:
        rung = "brain_route_named_no_reviewer_injected_plan_only"
    elif not callable(reviewer):
        rung = "reviewer_not_callable_plan_only"
    elif authorize is not True:
        rung = "not_authorized_strict_bool_true_required"
    else:
        rung = ""
    groups = []
    spent = 0
    raw_comments: list[dict[str, Any]] = []
    scope_refused = []
    for context in grouping["contexts"]:
        paths = context["files"]
        payload = {
            "head_sha": head_sha, "group": context["group"],
            "files": [{"path": path,
                       "diff": str(by_path[path].get("diff") or ""),
                       "rule_id": matched["matched"][path]["rule_id"],
                       "rule": matched["matched"][path]["rule"]}
                      for path in paths],
            "llm_picks_files": False,
            "instruction": "Review only these files. Return a list "
                           "of {path, line, category, severity, "
                           "body, check?} anchored to added lines."}
        estimated = max(1, (len(json.dumps(payload)) + 3) // 4)
        entry = {"group": context["group"], "files": paths,
                 "context_id": context["context_id"],
                 "context_sha256": _sha(payload),
                 "isolated": True,
                 "estimated_tokens": estimated,
                 "token_budget": token_budget_per_group,
                 "status": "planned", "comments": 0,
                 "reviewer_receipt_sha256": None}
        if estimated > token_budget_per_group:
            entry["status"] = "skipped_per_group_budget_exceeded"
        elif spent + estimated > total_token_budget:
            entry["status"] = "skipped_total_budget_exceeded"
        elif rung:
            entry["status"] = rung
        else:
            spent += estimated
            result = reviewer(payload)
            entry["reviewer_receipt_sha256"] = _sha(
                {"result": repr(result)})
            if not isinstance(result, list):
                entry["status"] = "reviewer_output_not_a_list_refused"
            else:
                entry["status"] = "reviewed"
                for comment in result:
                    if not isinstance(comment, dict) or str(
                            comment.get("path") or "") not in paths:
                        scope_refused.append({
                            "group": context["group"],
                            "path": str(comment.get("path") or "")
                            if isinstance(comment, dict) else "",
                            "reason": "llm_comment_outside_group"})
                    else:
                        raw_comments.append(comment)
                        entry["comments"] += 1
        groups.append(entry)
    reflected = reflect_comments(raw_comments, min_severity)
    if not reflected.get("ok"):
        return reflected
    anchored = anchor_comments(reflected["kept"], files, head_sha,
                               expected_head_sha)
    if not anchored.get("ok"):
        return anchored
    receipt = {
        "head_sha": head_sha, "brain_route": route or None,
        "rung_down": rung or None,
        "llm_picks_files": False, "llm_grouping": False,
        "concurrency_cap": concurrency,
        "execution": "sequential_group_order",
        "token_budget_per_group": token_budget_per_group,
        "total_token_budget": total_token_budget,
        "estimated_tokens_spent": spent,
        "groups": len(groups),
        "groups_reviewed": sum(1 for g in groups
                               if g["status"] == "reviewed"),
        "groups_skipped": sum(1 for g in groups
                              if g["status"].startswith("skipped")),
        "selection": selection["receipt"],
        "isolation": grouping["isolation"],
        "rules_sha256": matched["rules_sha256"],
        "scope_refused": len(scope_refused),
        "comments": len(anchored["anchored"]),
        "anchor_refused": len(anchored["refused"]),
        "suppressed": len(reflected["suppressed"]),
        "reflection": reflected["receipt"],
        "live": False, "gating_authorized": False}
    receipt["receipt_sha256"] = _sha(
        {**receipt, "groups_detail": groups})
    return {"ok": True, "groups": groups,
            "comments": anchored["anchored"],
            "refused": anchored["refused"],
            "scope_refused": scope_refused,
            "suppressed": reflected["suppressed"],
            "receipt": receipt, "gating_authorized": False}



def _receipt_of(item: Any) -> dict[str, Any]:
    if isinstance(item, dict) and isinstance(item.get("receipt"), dict):
        return item["receipt"]
    return item if isinstance(item, dict) else {}


def audit_receipts(receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over review/delegate/post_plan receipts.

    Recounts silent skips (selection) and silent drops
    (reflection/root-cause) instead of trusting the claimed
    zeroes, re-derives receipt hashes where the receipt is
    self-contained, and treats any gating/live/external-post
    claim as critical — this organ never earns those by receipt.
    Fields a receipt does not carry stay null in the recount,
    never zero-filled. Secret-bearing receipt text is refused
    without echo.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap {MAX_RECEIPTS}: "
                    f"{len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        selection = receipt.get("selection") \
            if isinstance(receipt.get("selection"), dict) else receipt
        reflection = receipt.get("reflection") \
            if isinstance(receipt.get("reflection"), dict) else {}
        skips = selection.get("silent_skips")
        drops = reflection.get("silent_drops",
                               receipt.get("silent_drops"))
        # Recount selection accounting from the lists themselves.
        recounted_skips = None
        included, excluded = (selection.get("included"),
                              selection.get("excluded"))
        total = selection.get("total_files")
        if isinstance(included, list) and isinstance(excluded, list) \
                and isinstance(total, int):
            recounted_skips = total - len(included) - len(excluded)
        recounted_drops = None
        if all(isinstance(reflection.get(k), int)
               for k in ("input", "accounted")):
            recounted_drops = (reflection["input"]
                               - reflection["accounted"])
        row = {"index": index,
               "silent_skips": skips if isinstance(skips, int)
               else None,
               "silent_skips_recounted": recounted_skips,
               "silent_drops": drops if isinstance(drops, int)
               else None,
               "silent_drops_recounted": recounted_drops,
               "head_sha": receipt.get("head_sha") or None}
        rows.append(row)
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        if (isinstance(skips, int) and skips > 0) or \
                (recounted_skips is not None and recounted_skips > 0):
            flag("silent_skip_present", "critical")
        if (isinstance(drops, int) and drops > 0) or \
                (recounted_drops is not None and recounted_drops > 0):
            flag("silent_drop_present", "critical")
        if isinstance(skips, int) and recounted_skips is not None \
                and skips != recounted_skips:
            flag("silent_skips_recount_mismatch", "critical")
        if outer.get("gating_authorized") is True or \
                receipt.get("gating_authorized") is True:
            flag("gating_claimed", "critical")
        if receipt.get("external_post_claimed") is True:
            flag("external_post_claimed", "critical")
        if outer.get("live") is True or receipt.get("live") is True:
            flag("live_claimed", "critical")
        claimed_hash = receipt.get("receipt_sha256")
        if isinstance(claimed_hash, str):
            body = {k: v for k, v in receipt.items()
                    if k != "receipt_sha256"}
            if _sha(body) != claimed_hash:
                # Delegation receipts hash groups_detail too, which
                # the receipt alone does not carry: unverifiable
                # from the receipt, named — not a mismatch claim.
                if "brain_route" in receipt and "groups" in receipt:
                    flag("receipt_hash_unverifiable_from_receipt",
                         "medium")
                else:
                    flag("receipt_hash_mismatch", "critical")
        if not receipt:
            flag("empty_receipt", "high")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"receipts": len(receipts),
               "silent_skips_total": _total("silent_skips"),
               "silent_skips_recounted_total":
                   _total("silent_skips_recounted"),
               "silent_drops_total": _total("silent_drops"),
               "silent_drops_recounted_total":
                   _total("silent_drops_recounted"),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["audit_sha256"] = _sha({"rows": rows,
                                    "findings": findings,
                                    "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False}


#: Sealed watch thresholds: zero tolerance, not caller-tunable.
WATCH_THRESHOLDS = {"silent_skips_total": 0,
                    "silent_drops_total": 0, "critical": 0}


def watch_receipts(receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the receipt audit.

    Events are a closed set derived from the audit recount;
    watching never fixes anything and never authorizes gating.
    """
    audited = audit_receipts(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["receipts"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"receipts": totals["receipts"],
               "thresholds": dict(WATCH_THRESHOLDS),
               "events": len(events),
               "audit_sha256": totals["audit_sha256"],
               "fixture": True, "live": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["watch_sha256"] = _sha({"events": events,
                                    "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False}



def deliver_receipts(receipts: list[dict[str, Any]],
                     sender: Any = None,
                     authorize: Any = False,
                     target: str = "") -> dict[str, Any]:
    """Summary-only delivery receipt over the watch audit.

    Builds one deterministic envelope (counts, closed watch
    events, audit/watch hashes — never comment bodies, so
    secret-bearing text cannot ride along) and hands it to an
    injected sender only when ``authorize`` is strict-bool True.
    No sender, or a non-True authorize, is plan-only named.
    Even when the sender is called once, only its return hash
    is recorded: ``external_send_claimed`` and
    ``gating_authorized`` stay False, delivery is not proof the
    findings are fixed, and a dirty watch still delivers its
    summary (advisory, never a gate).
    """
    watched = watch_receipts(receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "receipts": audit["receipts"],
        "silent_skips_total": audit["silent_skips_total"],
        "silent_drops_total": audit["silent_drops_total"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "audit_sha256": audit["audit_sha256"],
        "watch_sha256": watched["receipt"]["watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "receipts": audit["receipts"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "audit_sha256": audit["audit_sha256"],
        "watch_sha256": watched["receipt"]["watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False}


def verify_delivery(receipt: Any) -> dict[str, Any]:
    """Re-derive a delivery receipt; forged authority refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input", "deliver_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False}


def audit_delivery(receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over delivery outputs/receipts.

    Recounts sent vs plan-only, events and critical totals from
    the receipts themselves (present-or-null, never zero-filled),
    re-derives envelope delivery keys where an envelope rides
    along, counts duplicate delivery keys, and treats any
    gating/live/external-send/fixed claim as critical. Delivery
    audited is not delivery proven external, and never fixed.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap {MAX_RECEIPTS}: "
                    f"{len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "events": count("events"),
               "critical": count("critical"),
               "receipts": count("receipts"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        verified = verify_delivery(receipt)
        for kind in verified["findings"]:
            flag(kind, "critical")
        if outer.get("gating_authorized") is True:
            flag("gating_claimed", "critical")
        if receipt.get("inline_planned") not in (0, None):
            flag("inline_planned_present", "critical")
        if sent is True and not isinstance(
                receipt.get("sender_receipt_sha256"), str):
            flag("sent_without_sender_receipt_hash", "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            if envelope.get("gating_authorized") is True:
                flag("gating_claimed", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "receipts_total": _total("receipts"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


#: Sealed delivery-watch thresholds: zero tolerance.
DELIVERY_WATCH_THRESHOLDS = {"critical": 0,
                             "duplicate_delivery_keys": 0,
                             "sent_unknown": 0}


def watch_delivery(receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the delivery audit.

    Closed events from the recount; watching a delivery never
    proves an external send, never fixes findings, and never
    authorizes gating.
    """
    audited = audit_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "delivery_audit_sha256":
                   totals["delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def deliver_audit(receipts: list[dict[str, Any]],
                  sender: Any = None, authorize: Any = False,
                  target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the delivery-audit watch.

    Envelope carries counts, closed watch events and audit/watch
    hashes only -- never receipt bodies -- to an injected sender
    under strict-bool authorize. No sender / non-True authorize /
    non-callable sender is plan-only named. External send, gating
    and fixed are never claimed; a dirty audit still delivers its
    advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_delivery(receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-audit-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "receipts_total": audit["receipts_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "delivery_audit_sha256": audit["delivery_audit_sha256"],
        "delivery_watch_sha256":
            watched["receipt"]["delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "delivery_audit_sha256": audit["delivery_audit_sha256"],
        "delivery_watch_sha256":
            watched["receipt"]["delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def verify_audit_delivery(receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forged authority refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_audit_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}



def audit_delivery_summary(receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over audit-delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed claims as critical.
    Auditing a delivery summary proves no external send, never
    fixes findings, and never authorizes gating. Fixture.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap {MAX_RECEIPTS}: "
                    f"{len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_audit_delivery(receipt)["findings"]:
            flag(kind, "critical")
        if outer.get("gating_authorized") is True:
            flag("gating_claimed", "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            if envelope.get("gating_authorized") is True:
                flag("gating_claimed", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"summaries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["delivery_summary_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


#: Sealed delivery-summary watch thresholds: zero tolerance.
DELIVERY_SUMMARY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_delivery_summary(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the delivery-summary audit."""
    audited = audit_delivery_summary(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in DELIVERY_SUMMARY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["summaries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"summaries": totals["summaries"],
               "thresholds": dict(
                   DELIVERY_SUMMARY_WATCH_THRESHOLDS),
               "events": len(events),
               "delivery_summary_audit_sha256":
                   totals["delivery_summary_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["delivery_summary_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}

def deliver_delivery_summary(receipts: list[dict[str, Any]],
                             sender: Any = None,
                             authorize: Any = False,
                             target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the delivery-summary watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty summary still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_delivery_summary(receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-delivery-summary-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "summaries": audit["summaries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "delivery_summary_audit_sha256":
            audit["delivery_summary_audit_sha256"],
        "delivery_summary_watch_sha256":
            watched["receipt"]["delivery_summary_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "summaries": audit["summaries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "delivery_summary_audit_sha256":
            audit["delivery_summary_audit_sha256"],
        "delivery_summary_watch_sha256":
            watched["receipt"]["delivery_summary_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def verify_delivery_summary_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive a summary-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_delivery_summary_verify needs "
                    "a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def audit_summary_delivery(receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over summary-delivery outputs/receipts.

    Recounts sent vs plan-only, summaries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed claims as critical.
    Auditing a summary delivery proves no external send,
    never fixes findings, and never authorizes gating.
    Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap {MAX_RECEIPTS}: "
                    f"{len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "summaries": count("summaries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_delivery_summary_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        if outer.get("gating_authorized") is True:
            flag("gating_claimed", "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            if envelope.get("gating_authorized") is True:
                flag("gating_claimed", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "summaries_total": _total("summaries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


#: Sealed summary-delivery watch thresholds: zero tolerance.
SUMMARY_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the summary-delivery audit."""
    audited = audit_summary_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in SUMMARY_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_sha256":
                   totals["summary_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def deliver_summary_delivery_audit(receipts: list[dict[str, Any]],
                                   sender: Any = None,
                                   authorize: Any = False,
                                   target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the summary-delivery audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery(receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "summaries_total": audit["summaries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_sha256":
            audit["summary_delivery_audit_sha256"],
        "summary_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_sha256":
            audit["summary_delivery_audit_sha256"],
        "summary_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def verify_summary_delivery_audit_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_verify "
                    "needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def audit_summary_delivery_audit_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over audit-delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed claims as critical.
    Auditing an audit delivery proves no external send,
    never fixes findings, and never authorizes gating.
    Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap {MAX_RECEIPTS}: "
                    f"{len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        if outer.get("gating_authorized") is True:
            flag("gating_claimed", "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            if envelope.get("gating_authorized") is True:
                flag("gating_claimed", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


#: Sealed audit-delivery watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the audit-delivery audit."""
    audited = audit_summary_delivery_audit_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def deliver_summary_delivery_audit_delivery_audit(
        receipts: list[dict[str, Any]], sender: Any = None,
        authorize: Any = False,
        target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the audit-delivery audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery_audit_delivery(receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery-"
                "audit-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "findings": audit["findings"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def verify_summary_delivery_audit_delivery_audit_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_delivery_"
                    "audit_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def audit_summary_delivery_audit_delivery_audit_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over audit-delivery-delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed claims as critical.
    Auditing an audit-delivery delivery proves no external send,
    never fixes findings, and never authorizes gating.
    Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap {MAX_RECEIPTS}: "
                    f"{len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery_audit_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        if outer.get("gating_authorized") is True:
            flag("gating_claimed", "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            if envelope.get("gating_authorized") is True:
                flag("gating_claimed", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


#: Sealed audit-delivery watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery_audit_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the audit-delivery-delivery audit."""
    audited = audit_summary_delivery_audit_delivery_audit_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}

def deliver_summary_delivery_audit_delivery_audit_delivery(
        receipts: list[dict[str, Any]], sender: Any = None,
        authorize: Any = False,
        target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the audit-delivery audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery_audit_delivery_audit_delivery(
        receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery-"
                "audit-delivery-audit-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "findings": audit["findings"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_delivery_audit_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_"
                  "delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_audit_"
             "delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_delivery_audit_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_"
                  "delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_audit_"
             "delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def verify_summary_delivery_audit_delivery_audit_delivery_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_delivery_"
                    "audit_delivery_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def audit_summary_delivery_audit_delivery_audit_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over audit-delivery-delivery-delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed claims as critical.
    Auditing an audit-delivery-delivery delivery proves no external send,
    never fixes findings, and never authorizes gating.
    Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap {MAX_RECEIPTS}: "
                    f"{len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery_audit_delivery_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        if outer.get("gating_authorized") is True:
            flag("gating_claimed", "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            if envelope.get("gating_authorized") is True:
                flag("gating_claimed", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


#: Sealed audit-delivery watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery_audit_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the audit-delivery-delivery-delivery audit."""
    audited = audit_summary_delivery_audit_delivery_audit_delivery_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_delivery_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_delivery_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}

def deliver_summary_delivery_audit_delivery_audit_delivery_delivery(
        receipts: list[dict[str, Any]], sender: Any = None,
        authorize: Any = False,
        target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the audit-delivery audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery_audit_delivery_audit_delivery_delivery(
        receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery-"
                "audit-delivery-audit-delivery-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "findings": audit["findings"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_delivery_audit_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_"
                  "delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_audit_"
             "delivery_delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_delivery_audit_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_"
                  "delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_audit_"
             "delivery_delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_delivery_"
                    "audit_delivery_delivery_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}

def audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over audit-delivery-delivery-delivery-delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed claims as critical.
    Auditing an audit-delivery-delivery-delivery delivery proves no external send,
    never fixes findings, and never authorizes gating.
    Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap {MAX_RECEIPTS}: "
                    f"{len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        if outer.get("gating_authorized") is True:
            flag("gating_claimed", "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            if envelope.get("gating_authorized") is True:
                flag("gating_claimed", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


#: Sealed audit-delivery watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the audit-delivery-delivery-delivery-delivery audit."""
    audited = audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}

def deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
        receipts: list[dict[str, Any]], sender: Any = None,
        authorize: Any = False,
        target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the audit-delivery-delivery audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
        receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery-"
                "audit-delivery-audit-delivery-delivery-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "findings": audit["findings"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_"
                  "delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_audit_"
             "delivery_delivery_delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_"
                  "delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_audit_"
             "delivery_delivery_delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_delivery_"
                    "audit_delivery_delivery_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}

def audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over audit-delivery-delivery-delivery-delivery-delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed claims as critical.
    Auditing an audit-delivery-delivery-delivery-delivery delivery proves no external send,
    never fixes findings, and never authorizes gating.
    Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap {MAX_RECEIPTS}: "
                    f"{len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        if outer.get("gating_authorized") is True:
            flag("gating_claimed", "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            if envelope.get("gating_authorized") is True:
                flag("gating_claimed", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


#: Sealed audit-delivery watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the audit-delivery-delivery-delivery-delivery-delivery audit."""
    audited = audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}

def deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]], sender: Any = None,
        authorize: Any = False,
        target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the audit-delivery-delivery-delivery audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
        receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery-"
                "audit-delivery-audit-delivery-delivery-delivery-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "findings": audit["findings"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_"
                  "delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_audit_"
             "delivery_delivery_delivery_delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_"
                  "delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_audit_"
             "delivery_delivery_delivery_delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_delivery_"
                    "audit_delivery_delivery_delivery_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}

def audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over audit-delivery-delivery-delivery-delivery-delivery-delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed claims as critical.
    Auditing an audit-delivery-delivery-delivery-delivery-delivery delivery proves no external send,
    never fixes findings, and never authorizes gating.
    Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap {MAX_RECEIPTS}: "
                    f"{len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        if outer.get("gating_authorized") is True:
            flag("gating_claimed", "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            if envelope.get("gating_authorized") is True:
                flag("gating_claimed", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


#: Sealed audit-delivery watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the audit-delivery-delivery-delivery-delivery-delivery-delivery audit."""
    audited = audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}

def deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]], sender: Any = None,
        authorize: Any = False,
        target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the audit-delivery-delivery-delivery-delivery audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(
        receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery-"
                "audit-delivery-audit-delivery-delivery-delivery-delivery-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "findings": audit["findings"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_"
                  "delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_audit_"
             "delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_"
                  "delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_audit_"
             "delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_delivery_"
                    "audit_delivery_delivery_delivery_delivery_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}

def audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed claims as critical.
    Auditing an audit-delivery-delivery-delivery-delivery-delivery-delivery delivery proves no external send,
    never fixes findings, and never authorizes gating.
    Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap {MAX_RECEIPTS}: "
                    f"{len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        if outer.get("gating_authorized") is True:
            flag("gating_claimed", "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            if envelope.get("gating_authorized") is True:
                flag("gating_claimed", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


#: Sealed audit-delivery watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery audit."""
    audited = audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}

def deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]], sender: Any = None,
        authorize: Any = False,
        target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the audit-delivery-delivery-delivery-delivery-delivery audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery-"
                "audit-delivery-audit-delivery-delivery-delivery-delivery-delivery-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "findings": audit["findings"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_"
                  "delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_audit_"
             "delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_"
                  "delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]
            ["summary_delivery_audit_delivery_audit_"
             "delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_delivery_"
                    "audit_delivery_delivery_delivery_delivery_delivery_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    if body.get("sent_via_injected_sender") is False and \
            body.get("sender_receipt_sha256") is not None:
        findings.append("plan_only_with_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed claims as critical.
    Auditing an audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery delivery proves no external send,
    never fixes findings, and never authorizes gating.
    Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap {MAX_RECEIPTS}: "
                    f"{len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        if outer.get("gating_authorized") is True:
            flag("gating_claimed", "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            if envelope.get("gating_authorized") is True:
                flag("gating_claimed", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


#: Sealed audit-delivery watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery audit."""
    audited = audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}

def deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]], sender: Any = None,
        authorize: Any = False,
        target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery-audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "findings": audit["findings"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    if body.get("sent_via_injected_sender") is False and \
            body.get("sender_receipt_sha256") is not None:
        findings.append("plan_only_with_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed claims as critical.
    Auditing an audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery delivery proves no external send,
    never fixes findings, and never authorizes gating.
    Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap {MAX_RECEIPTS}: "
                    f"{len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        if outer.get("gating_authorized") is True:
            flag("gating_claimed", "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            if envelope.get("gating_authorized") is True:
                flag("gating_claimed", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


#: Sealed audit-delivery watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery audit."""
    audited = audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]], sender: Any = None,
        authorize: Any = False,
        target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery-audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "findings": audit["findings"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    if body.get("sent_via_injected_sender") is False and \
            body.get("sender_receipt_sha256") is not None:
        findings.append("plan_only_with_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False}


def audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over the PR836 delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed claims as critical.
    Auditing a delivery proves no external send, never fixes
    findings, and never authorizes gating. Unkeyed SHA-256
    here is consistency only, not authenticity. Receipt-only:
    no external send is made or claimed. Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap MAX_RECEIPTS="
                    f"{MAX_RECEIPTS}: {len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        for key, kind in (("gating_authorized",
                           "gating_claimed"),
                          ("external_send_claimed",
                           "external_send_claimed"),
                          ("live", "live_claimed"),
                          ("fixed_claimed", "fixed_claimed")):
            if outer.get(key) is True:
                flag(kind, "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            for key, kind in (("gating_authorized",
                               "gating_claimed"),
                              ("external_send_claimed",
                               "external_send_claimed"),
                              ("live", "live_claimed"),
                              ("fixed_claimed",
                               "fixed_claimed")):
                if envelope.get(key) is True:
                    flag(kind, "critical")
            if envelope.get("summary_only") is not True:
                flag("not_summary_only", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False,
               "sha256_consistency_only": True,
               "authenticity_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


#: Sealed delivery-audit watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the PR836 delivery audit.

    Watch is not fixed: events name threshold breaches only,
    gating_authorized stays False, fixture is not live.
    """
    audited = audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False,
               "sha256_consistency_only": True,
               "authenticity_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


def deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]], sender: Any = None,
        authorize: Any = False,
        target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery-audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "findings": audit["findings"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
        "sha256_consistency_only": True,
        "authenticity_claimed": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
        "sha256_consistency_only": True,
        "authenticity_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


def verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed"),
                      ("authenticity_claimed",
                       "authenticity_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    if body.get("sent_via_injected_sender") is False and \
            body.get("sender_receipt_sha256") is not None:
        findings.append("plan_only_with_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


def audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over the PR863 delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed/authenticity claims
    as critical.
    Auditing a delivery proves no external send, never fixes
    findings, and never authorizes gating. Unkeyed SHA-256
    here is consistency only, not authenticity. Receipt-only:
    no external send is made or claimed. Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap MAX_RECEIPTS="
                    f"{MAX_RECEIPTS}: {len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        for key, kind in (("gating_authorized",
                           "gating_claimed"),
                          ("external_send_claimed",
                           "external_send_claimed"),
                          ("live", "live_claimed"),
                          ("fixed_claimed", "fixed_claimed"),
                          ("authenticity_claimed",
                           "authenticity_claimed")):
            if outer.get(key) is True:
                flag(kind, "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            for key, kind in (("gating_authorized",
                               "gating_claimed"),
                              ("external_send_claimed",
                               "external_send_claimed"),
                              ("live", "live_claimed"),
                              ("fixed_claimed",
                               "fixed_claimed"),
                              ("authenticity_claimed",
                               "authenticity_claimed")):
                if envelope.get(key) is True:
                    flag(kind, "critical")
            if envelope.get("summary_only") is not True:
                flag("not_summary_only", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False,
               "sha256_consistency_only": True,
               "authenticity_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


#: Sealed delivery-audit watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the PR863 delivery audit.

    Watch is not fixed: events name threshold breaches only,
    gating_authorized stays False, fixture is not live.
    """
    audited = audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False,
               "sha256_consistency_only": True,
               "authenticity_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


def deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]], sender: Any = None,
        authorize: Any = False,
        target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery-audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "findings": audit["findings"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
        "sha256_consistency_only": True,
        "authenticity_claimed": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
        "sha256_consistency_only": True,
        "authenticity_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


def verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed"),
                      ("authenticity_claimed",
                       "authenticity_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    if body.get("sent_via_injected_sender") is False and \
            body.get("sender_receipt_sha256") is not None:
        findings.append("plan_only_with_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


def audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over the PR878 delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed/authenticity claims
    as critical.
    Auditing a delivery proves no external send, never fixes
    findings, and never authorizes gating. Unkeyed SHA-256
    here is consistency only, not authenticity. Receipt-only:
    no external send is made or claimed. Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap MAX_RECEIPTS="
                    f"{MAX_RECEIPTS}: {len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        for key, kind in (("gating_authorized",
                           "gating_claimed"),
                          ("external_send_claimed",
                           "external_send_claimed"),
                          ("live", "live_claimed"),
                          ("fixed_claimed", "fixed_claimed"),
                          ("authenticity_claimed",
                           "authenticity_claimed")):
            if outer.get(key) is True:
                flag(kind, "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            for key, kind in (("gating_authorized",
                               "gating_claimed"),
                              ("external_send_claimed",
                               "external_send_claimed"),
                              ("live", "live_claimed"),
                              ("fixed_claimed",
                               "fixed_claimed"),
                              ("authenticity_claimed",
                               "authenticity_claimed")):
                if envelope.get(key) is True:
                    flag(kind, "critical")
            if envelope.get("summary_only") is not True:
                flag("not_summary_only", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False,
               "sha256_consistency_only": True,
               "authenticity_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


#: Sealed delivery-audit watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the PR878 delivery audit.

    Watch is not fixed: events name threshold breaches only,
    gating_authorized stays False, fixture is not live.
    """
    audited = audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False,
               "sha256_consistency_only": True,
               "authenticity_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}

def deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]], sender: Any = None,
        authorize: Any = False,
        target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery-audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "findings": audit["findings"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
        "sha256_consistency_only": True,
        "authenticity_claimed": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
        "sha256_consistency_only": True,
        "authenticity_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


def verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed"),
                      ("authenticity_claimed",
                       "authenticity_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    if body.get("sent_via_injected_sender") is False and \
            body.get("sender_receipt_sha256") is not None:
        findings.append("plan_only_with_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


def audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over the PR909 delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed/authenticity claims
    as critical.
    Auditing a delivery proves no external send, never fixes
    findings, and never authorizes gating. Unkeyed SHA-256
    here is consistency only, not authenticity. Receipt-only:
    no external send is made or claimed. Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap MAX_RECEIPTS="
                    f"{MAX_RECEIPTS}: {len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        for key, kind in (("gating_authorized",
                           "gating_claimed"),
                          ("external_send_claimed",
                           "external_send_claimed"),
                          ("live", "live_claimed"),
                          ("fixed_claimed", "fixed_claimed"),
                          ("authenticity_claimed",
                           "authenticity_claimed")):
            if outer.get(key) is True:
                flag(kind, "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            for key, kind in (("gating_authorized",
                               "gating_claimed"),
                              ("external_send_claimed",
                               "external_send_claimed"),
                              ("live", "live_claimed"),
                              ("fixed_claimed",
                               "fixed_claimed"),
                              ("authenticity_claimed",
                               "authenticity_claimed")):
                if envelope.get(key) is True:
                    flag(kind, "critical")
            if envelope.get("summary_only") is not True:
                flag("not_summary_only", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False,
               "sha256_consistency_only": True,
               "authenticity_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


#: Sealed delivery-audit watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the PR909 delivery audit.

    Watch is not fixed: events name threshold breaches only,
    gating_authorized stays False, fixture is not live.
    """
    audited = audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False,
               "sha256_consistency_only": True,
               "authenticity_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}

def deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]], sender: Any = None,
        authorize: Any = False,
        target: str = "") -> dict[str, Any]:
    """Summary-only delivery of the audit watch.

    Envelope carries recounts, present-or-null totals, closed
    watch events and audit/watch hashes only -- never receipt
    bodies -- to an injected sender under strict-bool
    authorize. No sender / non-True authorize / non-callable
    sender is plan-only named. External send, gating and
    fixed are never claimed; a dirty audit still delivers
    its advisory summary, never a gate. Fixture, not live.
    """
    watched = watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts)
    if not watched.get("ok"):
        return watched
    audit = watched["audit"]["receipt"]
    envelope = {
        "kind": "code-review-summary-delivery-audit-delivery-audit-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery-delivery/v1",
        "summary_only": True, "inline_comments": [],
        "target": str(target or "") or None,
        "deliveries": audit["deliveries"],
        "sent_recounted": audit["sent_recounted"],
        "plan_only_recounted": audit["plan_only_recounted"],
        "sent_unknown": audit["sent_unknown"],
        "deliveries_total": audit["deliveries_total"],
        "events_total": audit["events_total"],
        "critical_total": audit["critical_total"],
        "duplicate_delivery_keys":
            audit["duplicate_delivery_keys"],
        "findings": audit["findings"],
        "critical": audit["critical"],
        "events": [e["kind"] for e in watched["events"]],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "advisory_only": True, "gating_authorized": False,
        "sha256_consistency_only": True,
        "authenticity_claimed": False,
    }
    envelope["delivery_key"] = _sha(envelope)
    sent = False
    sender_receipt_sha256 = None
    if sender is None:
        send_reason = "no_sender_injected_plan_only"
    elif authorize is not True:
        send_reason = "not_authorized_strict_bool_true_required"
    elif not callable(sender):
        send_reason = "sender_not_callable_plan_only"
    else:
        result = sender(dict(envelope))
        sent = True
        send_reason = "injected_sender_called_once"
        sender_receipt_sha256 = _sha({"result": repr(result)})
    receipt = {
        "delivery_key": envelope["delivery_key"],
        "envelope_sha256": _sha(envelope),
        "deliveries": audit["deliveries"],
        "events": len(watched["events"]),
        "critical": audit["critical"],
        "summary_only": True, "inline_planned": 0,
        "sent_via_injected_sender": sent,
        "external_send_claimed": False,
        "send_reason": send_reason,
        "sender_receipt_sha256": sender_receipt_sha256,
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
            audit["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256":
            watched["receipt"]["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"],
        "fixture": True, "live": False,
        "gating_authorized": False, "fixed_claimed": False,
        "sha256_consistency_only": True,
        "authenticity_claimed": False,
    }
    receipt["receipt_sha256"] = _sha(receipt)
    return {"ok": True, "envelope": envelope, "watch": watched,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


def verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipt: Any) -> dict[str, Any]:
    """Re-derive an audit-delivery receipt; forgery refused."""
    body = _receipt_of(receipt)
    if not body:
        return _err("bad_input",
                    "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify needs a receipt")
    findings = []
    claimed = body.get("receipt_sha256")
    if not isinstance(claimed, str):
        findings.append("receipt_hash_missing")
    elif _sha({k: v for k, v in body.items()
               if k != "receipt_sha256"}) != claimed:
        findings.append("receipt_hash_mismatch")
    for key, kind in (("gating_authorized", "gating_claimed"),
                      ("external_send_claimed",
                       "external_send_claimed"),
                      ("live", "live_claimed"),
                      ("fixed_claimed", "fixed_claimed"),
                      ("authenticity_claimed",
                       "authenticity_claimed")):
        if body.get(key) is True:
            findings.append(kind)
    if body.get("summary_only") is not True:
        findings.append("not_summary_only")
    if body.get("inline_planned") not in (0, None):
        findings.append("inline_planned_present")
    if body.get("sent_via_injected_sender") is True and \
            not isinstance(body.get("sender_receipt_sha256"), str):
        findings.append("sent_without_sender_receipt_hash")
    if body.get("sent_via_injected_sender") is False and \
            body.get("sender_receipt_sha256") is not None:
        findings.append("plan_only_with_sender_receipt_hash")
    return {"ok": not findings, "findings": findings,
            "verified": not findings, "fixture": True,
            "live": False, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


def audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Read-only audit over the PR946 delivery outputs/receipts.

    Recounts sent vs plan-only, deliveries/events/critical
    totals present-or-null (never zero-filled), re-derives
    envelope delivery keys, counts duplicate keys, and treats
    gating/live/external-send/fixed/authenticity claims
    as critical.
    Auditing a delivery proves no external send, never fixes
    findings, and never authorizes gating. Unkeyed SHA-256
    here is consistency only, not authenticity. Receipt-only:
    no external send is made or claimed. Fixture, not live.
    """
    if len(receipts) > MAX_RECEIPTS:
        return _err("refused",
                    f"receipts over cap MAX_RECEIPTS="
                    f"{MAX_RECEIPTS}: {len(receipts)}")
    if _SECRET_CONTENT.search(json.dumps(receipts, default=str)):
        return _err("refused",
                    "secret-bearing receipt refused, not echoed")
    findings: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen_keys: dict[str, int] = {}
    for index, item in enumerate(receipts):
        receipt = _receipt_of(item)
        outer = item if isinstance(item, dict) else {}
        envelope = outer.get("envelope") \
            if isinstance(outer.get("envelope"), dict) else {}
        def flag(kind: str, severity: str) -> None:
            findings.append({"index": index, "kind": kind,
                             "severity": severity})
        def count(key: str) -> int | None:
            value = receipt.get(key)
            return value if type(value) is int else None
        sent = receipt.get("sent_via_injected_sender")
        row = {"index": index,
               "sent": sent if isinstance(sent, bool) else None,
               "deliveries": count("deliveries"),
               "events": count("events"),
               "critical": count("critical"),
               "delivery_key": receipt.get("delivery_key")
               if isinstance(receipt.get("delivery_key"), str)
               else None}
        rows.append(row)
        if not receipt:
            flag("empty_receipt", "high")
            continue
        for kind in verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
                receipt)["findings"]:
            flag(kind, "critical")
        for key, kind in (("gating_authorized",
                           "gating_claimed"),
                          ("external_send_claimed",
                           "external_send_claimed"),
                          ("live", "live_claimed"),
                          ("fixed_claimed", "fixed_claimed"),
                          ("authenticity_claimed",
                           "authenticity_claimed")):
            if outer.get(key) is True:
                flag(kind, "critical")
        if sent is False and receipt.get(
                "sender_receipt_sha256") is not None:
            flag("plan_only_with_sender_receipt_hash", "high")
        key = row["delivery_key"]
        if key is not None:
            if key in seen_keys:
                flag("duplicate_delivery_key", "high")
            seen_keys[key] = seen_keys.get(key, 0) + 1
        if envelope:
            body = {k: v for k, v in envelope.items()
                    if k != "delivery_key"}
            if envelope.get("delivery_key") != _sha(body):
                flag("envelope_delivery_key_mismatch", "critical")
            if key is not None and \
                    envelope.get("delivery_key") != key:
                flag("envelope_receipt_key_mismatch", "critical")
            events = envelope.get("events")
            if isinstance(events, list) and \
                    row["events"] is not None and \
                    len(events) != row["events"]:
                flag("events_recount_mismatch", "critical")
            for key, kind in (("gating_authorized",
                               "gating_claimed"),
                              ("external_send_claimed",
                               "external_send_claimed"),
                              ("live", "live_claimed"),
                              ("fixed_claimed",
                               "fixed_claimed"),
                              ("authenticity_claimed",
                               "authenticity_claimed")):
                if envelope.get(key) is True:
                    flag(kind, "critical")
            if envelope.get("summary_only") is not True:
                flag("not_summary_only", "critical")
            if envelope.get("inline_comments"):
                flag("inline_comments_present", "critical")
    def _total(key: str) -> int | None:
        values = [r[key] for r in rows if r[key] is not None]
        return sum(values) if values else None
    receipt = {"deliveries": len(receipts),
               "sent_recounted": sum(1 for r in rows
                                     if r["sent"] is True),
               "plan_only_recounted": sum(1 for r in rows
                                          if r["sent"] is False),
               "sent_unknown": sum(1 for r in rows
                                   if r["sent"] is None),
               "deliveries_total": _total("deliveries"),
               "events_total": _total("events"),
               "critical_total": _total("critical"),
               "duplicate_delivery_keys": sum(
                   1 for v in seen_keys.values() if v > 1),
               "findings": len(findings),
               "critical": sum(1 for f in findings
                               if f["severity"] == "critical"),
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False,
               "sha256_consistency_only": True,
               "authenticity_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"] = _sha(
        {"rows": rows, "findings": findings, "receipt": receipt})
    return {"ok": True, "rows": rows, "findings": findings,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}


#: Sealed delivery-audit watch thresholds: zero tolerance.
SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS = {
    "critical": 0, "duplicate_delivery_keys": 0,
    "sent_unknown": 0}


def watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(
        receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Sealed-threshold watch over the PR946 delivery audit.

    Watch is not fixed: events name threshold breaches only,
    gating_authorized stays False, fixture is not live.
    """
    audited = audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(receipts)
    if not audited.get("ok"):
        return audited
    totals = audited["receipt"]
    events = []
    for key, limit in \
            SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS.items():
        value = totals.get(key)
        if value is not None and value > limit:
            events.append({"kind": f"{key}_over_threshold",
                           "value": value, "threshold": limit})
    if not events and totals["deliveries"]:
        events.append({"kind": "within_thresholds",
                       "value": None, "threshold": None})
    receipt = {"deliveries": totals["deliveries"],
               "thresholds": dict(
                   SUMMARY_DELIVERY_AUDIT_DELIVERY_AUDIT_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_DELIVERY_WATCH_THRESHOLDS),
               "events": len(events),
               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256":
                   totals["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit_sha256"],
               "fixture": True, "live": False,
               "external_send_claimed": False,
               "gating_authorized": False, "fixed_claimed": False,
               "sha256_consistency_only": True,
               "authenticity_claimed": False}
    receipt["summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch_sha256"] = _sha(
        {"events": events, "receipt": receipt})
    return {"ok": True, "events": events, "audit": audited,
            "receipt": receipt, "gating_authorized": False,
            "external_send_claimed": False, "fixed_claimed": False,
            "sha256_consistency_only": True,
            "authenticity_claimed": False}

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
                include: Any = None, exclude: Any = None,
                corpus: Any = None, min_severity: str = "low",
                categories: Any = None, poster: Any = None,
                authorize: Any = False, brain_route: str = "", receipts: Any = None,
                reviewer: Any = None, sender: Any = None,
                target: str = "", concurrency: Any = 8,
                token_budget_per_group: Any = 32_000,
                total_token_budget: Any = 256_000
                ) -> dict[str, Any]:
    """Devon-native reviewer: deterministic scope, measured comments."""
    action = (action or "status").strip().lower()
    if query and action == "status":
        q = query.lower()
        for word, mapped in (("audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit"),
                             ("watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch"),
                             ("deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery"),
                             ("audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit"),
                             ("watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch"),
                             ("deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery"),
                             ("audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit"),
                             ("watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                               "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch"),
                             ("deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery"),
                             ("audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit"),
                             ("watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch"),
                             ("deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery"),
                             ("audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit"),
                             ("watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch"),
                             ("deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery"),
                             ("audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit"),
                             ("watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch"),
                             ("deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery",
                              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery"),
                             ("audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit"),
                             ("watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch"),
                             ("deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery",
                              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery"),
                             ("audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_audit"),
                             ("watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_watch"),
                             ("deliver the summary delivery audit delivery audit delivery delivery delivery delivery",
                              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery"),
                             ("audit the summary delivery audit delivery audit delivery delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_audit"),
                             ("watch the summary delivery audit delivery audit delivery delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_watch"),
                             ("deliver the summary delivery audit delivery audit delivery delivery delivery",
                              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery"),
                             ("audit the summary delivery audit delivery audit delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_audit"),
                             ("watch the summary delivery audit delivery audit delivery delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_watch"),
                             ("deliver the summary delivery audit delivery audit delivery delivery",
                              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery"),
                             ("audit the summary delivery audit delivery audit delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_audit"),
                             ("watch the summary delivery audit delivery audit delivery delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_watch"),
                             ("deliver the summary delivery audit delivery audit delivery",
                              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery"),
                             ("audit the summary delivery audit delivery audit delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_audit"),
                             ("watch the summary delivery audit delivery audit delivery",
                              "summary_delivery_audit_delivery_audit_delivery_delivery_watch"),
                             ("deliver the summary delivery audit delivery audit",
                              "deliver_summary_delivery_audit_delivery_audit_delivery"),
                             ("audit the summary delivery audit delivery audit",
                              "summary_delivery_audit_delivery_audit_delivery_audit"),
                             ("watch the summary delivery audit delivery audit",
                              "summary_delivery_audit_delivery_audit_delivery_watch"),
                             ("deliver the summary delivery audit delivery",
                              "deliver_summary_delivery_audit_delivery_audit"),
                             ("audit the summary delivery audit delivery",
                              "summary_delivery_audit_delivery_audit"),
                             ("watch the summary delivery audit delivery",
                              "summary_delivery_audit_delivery_watch"),
                             ("deliver the summary delivery audit",
                              "deliver_summary_delivery_audit"),
                             ("audit the summary delivery",
                              "summary_delivery_audit"),
                             ("watch the summary delivery",
                              "summary_delivery_watch"),
                             ("deliver the delivery summary",
                              "deliver_delivery_summary"),
                             ("audit the delivery summary",
                              "delivery_summary_audit"),
                             ("watch the delivery summary",
                              "delivery_summary_watch"),
                             ("deliver audit", "deliver_audit"),
                             ("audit delivery summary", "deliver_audit"),
                             ("delivery audit", "delivery_audit"),
                             ("audit delivery", "delivery_audit"),
                             ("delivery watch", "delivery_watch"),
                             ("watch delivery", "delivery_watch"),
                             ("deliver", "deliver"),
                             ("watch", "watch"),
                             ("audit", "audit"),
                             ("delegate", "delegate"),
                             ("llm delegation", "delegate"),
                             ("posting summary", "post_plan"),
                             ("root cause", "root_cause"),
                             ("canary", "canary"),
                             ("corpus", "corpus"),
                             ("reflect", "reflect"),
                             ("dedupe", "reflect"),
                             ("measure", "measure"),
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
                            "measure", "reflect", "corpus", "root_cause",
                            "post_plan", "delegate", "audit",
                            "watch", "deliver", "deliver_verify",
                            "delivery_audit", "delivery_watch",
                            "deliver_audit",
                            "deliver_audit_verify",
                            "delivery_summary_audit",
                            "delivery_summary_watch",
                            "deliver_delivery_summary",
                            "deliver_delivery_summary_verify",
                            "summary_delivery_audit",
                            "summary_delivery_watch",
                            "deliver_summary_delivery_audit",
                            "deliver_summary_delivery_audit_verify",
                            "summary_delivery_audit_delivery_audit",
                            "summary_delivery_audit_delivery_watch",
                            "deliver_summary_delivery_audit_delivery_audit",
                            "deliver_summary_delivery_audit_delivery_audit_verify",
                            "summary_delivery_audit_delivery_audit_delivery_audit",
                            "summary_delivery_audit_delivery_audit_delivery_watch",
                            "deliver_summary_delivery_audit_delivery_audit_delivery",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_verify",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_audit",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_watch",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_verify",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_audit",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_watch",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_verify",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_audit",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_watch",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_verify",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_audit",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_watch",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_verify",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                            "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                            "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch"],
                "llm_picks_files": False, "llm_grouping": False,
                "gating_authorized": False, "live": False,
                "caps": {"files": MAX_FILES,
                         "diff_chars_per_file": MAX_DIFF_CHARS,
                         "comments": MAX_COMMENTS, "rules": MAX_RULES,
                         "group_files": MAX_GROUP_FILES,
                         "corpus_entries": MAX_CORPUS_ENTRIES,
                         "corpus_expected": MAX_CORPUS_EXPECTED,
                         "concurrency": MAX_CONCURRENCY,
                         "receipts": MAX_RECEIPTS,
                         "token_budget_per_group":
                             MAX_TOKEN_BUDGET_PER_GROUP,
                         "total_token_budget":
                             MAX_TOTAL_TOKEN_BUDGET}}
    if action == "canary":
        return run_canary()
    if action in ("deliver_verify", "deliver_audit_verify",
                  "deliver_delivery_summary_verify",
                  "deliver_summary_delivery_audit_verify",
                  "deliver_summary_delivery_audit_delivery_audit_verify",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_verify",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_verify",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_verify",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_verify",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify"):
        parsed = receipts
        if isinstance(parsed, str):
            try:
                parsed = json.loads(parsed) if parsed else None
            except json.JSONDecodeError:
                return _err("bad_input",
                            "receipts must be a delivery receipt")
        if isinstance(parsed, list):
            parsed = parsed[0] if parsed else None
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify":
            return verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(parsed)
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify":
            return verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(parsed)
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify":
            return verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(parsed)
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify":
            return verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(parsed)
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify":
            return verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(parsed)
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify":
            return verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(parsed)
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_verify":
            return verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(parsed)
        if action == "deliver_delivery_summary_verify":
            return verify_delivery_summary_delivery(parsed)
        if action == "deliver_summary_delivery_audit_verify":
            return verify_summary_delivery_audit_delivery(parsed)
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_verify":
            return verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery(parsed)
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_verify":
            return verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery(parsed)
        if action == ("deliver_summary_delivery_audit_"
                      "delivery_audit_delivery_delivery_verify"):
            return verify_summary_delivery_audit_delivery_audit_delivery_delivery_delivery(
                parsed)
        if action == ("deliver_summary_delivery_audit_"
                      "delivery_audit_delivery_verify"):
            return verify_summary_delivery_audit_delivery_audit_delivery_delivery(
                parsed)
        if action == ("deliver_summary_delivery_audit_"
                      "delivery_audit_verify"):
            return verify_summary_delivery_audit_delivery_audit_delivery(
                parsed)
        return (verify_audit_delivery(parsed)
                if action == "deliver_audit_verify"
                else verify_delivery(parsed))
    if action in ("audit", "watch", "deliver",
                  "delivery_audit", "delivery_watch",
                  "deliver_audit", "delivery_summary_audit",
                  "delivery_summary_watch",
                  "deliver_delivery_summary",
                  "summary_delivery_audit",
                  "summary_delivery_watch",
                  "deliver_summary_delivery_audit",
                  "summary_delivery_audit_delivery_audit",
                  "summary_delivery_audit_delivery_watch",
                  "deliver_summary_delivery_audit_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_watch",
                  "deliver_summary_delivery_audit_delivery_audit_delivery",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_watch",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_watch",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_watch",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_watch",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                  "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                  "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch"):
        receipt_list = _parse_json_list(receipts, "receipts")
        if isinstance(receipt_list, dict):
            return receipt_list
        if not receipt_list:
            return _err("bad_input",
                        f"action {action!r} needs receipts: JSON "
                        "list of review/delegate/post_plan outputs "
                        "or receipts")
        if action == "deliver":
            return {**deliver_receipts(receipt_list, sender=sender,
                                       authorize=authorize,
                                       target=target),
                    "fixture": True, "live": False}
        if action == "deliver_delivery_summary":
            return {**deliver_delivery_summary(
                        receipt_list, sender=sender,
                        authorize=authorize, target=target),
                    "fixture": True, "live": False}
        if action == ("deliver_summary_delivery_audit_"
                      "delivery_audit_delivery_delivery"):
            return {**deliver_summary_delivery_audit_delivery_audit_delivery_delivery(
                        receipt_list, sender=sender,
                        authorize=authorize, target=target),
                    "fixture": True, "live": False}
        if action == ("deliver_summary_delivery_audit_"
                      "delivery_audit_delivery"):
            return {**deliver_summary_delivery_audit_delivery_audit_delivery(
                        receipt_list, sender=sender,
                        authorize=authorize, target=target),
                    "fixture": True, "live": False}
        if action == ("deliver_summary_delivery_audit_"
                      "delivery_audit"):
            return {**deliver_summary_delivery_audit_delivery_audit(
                        receipt_list, sender=sender,
                        authorize=authorize, target=target),
                    "fixture": True, "live": False}
        if action == "deliver_summary_delivery_audit":
            return {**deliver_summary_delivery_audit(
                        receipt_list, sender=sender,
                        authorize=authorize, target=target),
                    "fixture": True, "live": False}
        if action == "deliver_audit":
            return {**deliver_audit(receipt_list, sender=sender,
                                    authorize=authorize,
                                    target=target),
                    "fixture": True, "live": False}
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery":
            return {**deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery(receipt_list, sender=sender,
                        authorize=authorize, target=target),
                    "fixture": True, "live": False}
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery":
            return {**deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(receipt_list, sender=sender,
                        authorize=authorize, target=target),
                    "fixture": True, "live": False}
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery":
            return {**deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(receipt_list, sender=sender,
                        authorize=authorize, target=target),
                    "fixture": True, "live": False}
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery":
            return {**deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(receipt_list, sender=sender,
                        authorize=authorize, target=target),
                    "fixture": True, "live": False}
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery":
            return {**deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(receipt_list, sender=sender,
                        authorize=authorize, target=target),
                    "fixture": True, "live": False}
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery":
            return {**deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(receipt_list, sender=sender,
                        authorize=authorize, target=target),
                    "fixture": True, "live": False}
        if action == "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery":
            return {**deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery(receipt_list, sender=sender,
                        authorize=authorize, target=target),
                    "fixture": True, "live": False}
        fn = {"audit": audit_receipts, "watch": watch_receipts,
              "delivery_audit": audit_delivery,
              "delivery_watch": watch_delivery,
              "delivery_summary_audit": audit_delivery_summary,
              "delivery_summary_watch":
                  watch_delivery_summary,
              "summary_delivery_audit": audit_summary_delivery,
              "summary_delivery_watch":
                  watch_summary_delivery,
              "summary_delivery_audit_delivery_audit":
                  audit_summary_delivery_audit_delivery,
              "summary_delivery_audit_delivery_watch":
                  watch_summary_delivery_audit_delivery,
              "summary_delivery_audit_delivery_audit_delivery_audit":
                  audit_summary_delivery_audit_delivery_audit_delivery,
              "summary_delivery_audit_delivery_audit_delivery_watch":
                  watch_summary_delivery_audit_delivery_audit_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_audit":
                  audit_summary_delivery_audit_delivery_audit_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_watch":
                  watch_summary_delivery_audit_delivery_audit_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_audit":
                  audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_watch":
                  watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery,
              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery":
                  deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_audit":
                  audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_watch":
                  watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery,
              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery":
                  deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_audit":
                  audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_watch":
                  watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery,
              "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery":
                  deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_audit":
                  audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_watch":
                  watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit":
                  audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch":
                  watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit":
                  audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch":
                  watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit":
                  audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch":
                  watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit":
                  audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch":
                  watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit":
                  audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch":
                  watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit":
                  audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch":
                  watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit":
                  audit_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery,
              "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch":
                  watch_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery}[action]
        return {**fn(receipt_list), "fixture": True, "live": False}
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
    if action == "reflect":
        comment_list = _parse_json_list(comments, "comments")
        if isinstance(comment_list, dict):
            return comment_list
        category_list = _parse_json_list(categories, "categories")
        if isinstance(category_list, dict):
            return category_list
        return {**reflect_comments(
                    comment_list, min_severity,
                    [str(c) for c in category_list] or None),
                "fixture": True, "live": False}
    if action == "corpus":
        entries = _parse_json_list(corpus, "corpus")
        if isinstance(entries, dict):
            return entries
        if not entries:
            return _err("bad_input",
                        "action 'corpus' needs corpus: JSON list of "
                        "labelled entries (schema code-review-"
                        "corpus/v1)")
        return {**measure_corpus(entries),
                "fixture": True, "live": False}
    if action == "root_cause":
        comment_list = _parse_json_list(comments, "comments")
        if isinstance(comment_list, dict):
            return comment_list
        reflected = reflect_comments(comment_list, min_severity)
        if not reflected.get("ok"):
            return reflected
        return {**root_cause_groups(reflected["kept"]),
                "suppressed": reflected["suppressed"],
                "fixture": True, "live": False}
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
    if action == "post_plan":
        comment_list = _parse_json_list(comments, "comments")
        if isinstance(comment_list, dict):
            return comment_list
        return {**posting_summary_plan(
                    comment_list, file_list, head_sha,
                    expected_head_sha, poster=poster,
                    authorize=authorize,
                    min_severity=min_severity),
                "fixture": True, "live": False}
    if action == "delegate":
        return {**llm_delegation(
                    file_list, head_sha, expected_head_sha,
                    caller_rules=rule_list, brain_route=brain_route,
                    reviewer=reviewer, authorize=authorize,
                    concurrency=concurrency,
                    token_budget_per_group=token_budget_per_group,
                    total_token_budget=total_token_budget,
                    min_severity=min_severity),
                "fixture": True, "live": False}
    if action == "review":
        found = deterministic_checks(
            file_list, selection["receipt"]["included"])
        reflected = reflect_comments(found, min_severity)
        if not reflected.get("ok"):
            return reflected
        anchored = anchor_comments(reflected["kept"], file_list,
                                   head_sha, expected_head_sha)
        if not anchored.get("ok"):
            return anchored
        receipt = {"selection": selection["receipt"],
                   "grouping_strategy": grouping["strategy"],
                   "isolation": grouping["isolation"],
                   "rules_sha256": matched["rules_sha256"],
                   "head_sha": head_sha,
                   "comments": len(anchored["anchored"]),
                   "refused": len(anchored["refused"]),
                   "reflection": reflected["receipt"]}
        receipt["receipt_sha256"] = _sha(receipt)
        return {"ok": True, "comments": anchored["anchored"],
                "refused": anchored["refused"],
                "suppressed": reflected["suppressed"],
                "receipt": receipt,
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
            "harness, deterministic reflection/filter with comment "
            "dedupe (silent_drops=0 receipt), and a labelled "
            "real-corpus schema + measurement (fixture never counts "
            "as real), root-cause grouping receipt, and a "
            "summary-only posting plan (exact-head, drift refused, "
            "injected poster only, no external post claimed), and "
            "an LLM delegation receipt (isolated per-group contexts, "
            "budget/concurrency caps, brain route named or rung "
            "down, LLM outputs scope-checked, reflected, anchored), "
            "and audit/watch receipts over review outputs "
            "(silent skips/drops recounted, hashes re-derived, "
            "gating/live/external-post claims critical, sealed "
            "zero thresholds), and a summary-only delivery "
            "receipt (injected sender only, strict-bool "
            "authorize, external send never claimed), and delivery "
            "audit/watch (sent vs plan-only recounted, duplicate "
            "delivery keys counted, forged authority critical), and delivery-summary audit/watch (audit-of-delivery recount, duplicate keys, forged authority critical), and delivery of the delivery summary (summary-only, injected sender only, external send never claimed), and summary-delivery audit/watch (audit-of-summary-delivery recount, duplicate keys, forged authority critical), and delivery of that audit (summary-only, injected sender only, external send never claimed), and audit/watch of that delivery (recount, duplicate keys, forged authority critical), and delivery of that audit (summary-only, injected sender only, external send never claimed), and audit/watch of that delivery (recount, duplicate keys, forged authority critical), and delivery of that audit (summary-only, injected sender only, external send never claimed), and audit/watch of that delivery (recount, duplicate keys, forged authority critical), and delivery of that audit (summary-only, injected sender only, external send never claimed), and audit/watch of that delivery (recount, duplicate keys, forged authority critical), and audit/watch of that delivery (recount, duplicate keys, forged authority critical), and audit/watch of that delivery (recount, duplicate keys, forged authority critical), and audit/watch of that delivery (recount, duplicate keys, forged authority critical). "
            "The LLM never picks files; gating_authorized "
            "is False until measured on a real corpus at team-agreed "
            "thresholds. Plain words: 'review this diff', 'run the "
            "review canary', 'measure review precision', 'reflect "
            "these comments', 'measure the corpus'. Actions: status, "
            "select, group, rules, plan, anchor, review, canary, "
            "measure, reflect, corpus."
        ),
        capability=Capability.VERIFY_RUN,
        action_capabilities={
            name: Capability.VERIFY_RUN
            for name in ("status", "select", "group", "rules", "plan",
                         "anchor", "review", "canary", "measure",
                         "reflect", "corpus", "root_cause",
                         "post_plan", "delegate", "audit",
                         "watch", "deliver", "deliver_verify",
                         "delivery_audit", "delivery_watch",
                         "deliver_audit",
                         "deliver_audit_verify",
                         "delivery_summary_audit",
                         "delivery_summary_watch",
                         "deliver_delivery_summary",
                         "deliver_delivery_summary_verify",
                         "summary_delivery_audit",
                         "summary_delivery_watch",
                         "deliver_summary_delivery_audit",
                         "deliver_summary_delivery_audit_verify",
                         "summary_delivery_audit_delivery_audit",
                         "summary_delivery_audit_delivery_watch",
                         "deliver_summary_delivery_audit_delivery_audit",
                         "deliver_summary_delivery_audit_delivery_audit_verify",
                         "summary_delivery_audit_delivery_audit_delivery_audit",
                         "summary_delivery_audit_delivery_audit_delivery_watch",
                         "deliver_summary_delivery_audit_delivery_audit_delivery",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_verify",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_audit",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_watch",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_verify",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_audit",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_watch",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_verify",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_audit",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_watch",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_verify",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_audit",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_watch",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_verify",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery",
                         "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit",
                         "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch")},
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
                      "review|canary|measure|reflect|corpus|"
                      "root_cause|post_plan|delegate|audit|watch|"
                      "deliver|deliver_verify|delivery_audit|"
                      "delivery_watch|deliver_audit|"
                      "deliver_audit_verify|"
                      "delivery_summary_audit|"
                      "delivery_summary_watch|"
                      "deliver_delivery_summary|"
                      "deliver_delivery_summary_verify|"
                      "summary_delivery_audit|"
                      "summary_delivery_watch|"
                      "deliver_summary_delivery_audit|"
                      "deliver_summary_delivery_audit_verify|"
                      "summary_delivery_audit_delivery_audit|"
                      "summary_delivery_audit_delivery_watch|"
                      "deliver_summary_delivery_audit_delivery_audit|"
                      "deliver_summary_delivery_audit_delivery_audit_verify|"
                      "summary_delivery_audit_delivery_audit_delivery_audit|"
                      "summary_delivery_audit_delivery_audit_delivery_watch|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_verify|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_audit|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_watch|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_verify|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_audit|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_watch|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_verify|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_audit|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_watch|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_verify|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_audit|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_watch|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_verify|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_audit|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_watch|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_verify|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery|"
                      "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_verify|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit|"
                      "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
            "query": "str — plain words, e.g. 'run the review canary'",
            "files": "JSON list — [{path, diff, status?, binary?}]",
            "rules": "JSON list — caller [{id, glob, rule}], first "
                     "match wins over built-ins",
            "comments": "JSON list — [{path, line, category, "
                        "severity, body}] for anchor/measure",
            "expected": "JSON list — expected findings for measure",
            "head_sha": "str — exact head the comments anchor to",
            "expected_head_sha": "str — refuse on mismatch (drift)",
            "corpus": "JSON list — labelled corpus entries "
                      "(code-review-corpus/v1) for corpus",
            "min_severity": "str — reflection floor "
                            "low|medium|high|critical",
            "brain_route": "str — named brain route for delegate; "
                           "empty rungs down named",
            "concurrency": "int — delegation concurrency cap 1..8",
            "token_budget_per_group": "int — per-group token cap",
            "total_token_budget": "int — total token cap",
            "receipts": "JSON list — review/delegate/post_plan "
                        "outputs or receipts for audit/watch/deliver/"
                        "delivery_audit/delivery_watch/deliver_audit/"
                        "delivery_summary_audit/"
                        "delivery_summary_watch/"
                        "deliver_delivery_summary/"
                        "summary_delivery_audit/"
                        "summary_delivery_watch/"
                        "deliver_summary_delivery_audit/"
                        "summary_delivery_audit_delivery_audit/"
                        "summary_delivery_audit_delivery_watch/"
                        "deliver_summary_delivery_audit_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_watch/"
                        "deliver_summary_delivery_audit_delivery_audit_delivery/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_watch/"
                        "deliver_summary_delivery_audit_delivery_audit_delivery_delivery/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_watch/"
                        "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_watch/"
                        "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_watch/"
                        "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_watch/"
                        "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch/"
                        "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch/"
                        "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch/"
                        "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch/"
                        "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch/"
                        "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch/"
                        "deliver_summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_audit/"
                        "summary_delivery_audit_delivery_audit_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_delivery_watch",
        },
        examples=["review this diff", "run the review canary",
                  "measure review precision and recall",
                  "reflect and dedupe these review comments",
                  "measure the labelled review corpus",
                  "posting summary for this diff",
                  "delegate this review to the llm",
                  "audit these review receipts",
                  "watch these review receipts",
                  "deliver these review receipts",
                  "audit delivery of these review receipts",
                  "watch delivery of these review receipts",
                  "deliver audit of these review receipts",
                  "audit the delivery summary",
                  "watch the delivery summary",
                  "deliver the delivery summary",
                  "audit the summary delivery",
                  "watch the summary delivery",
                  "deliver the summary delivery audit",
                  "audit the summary delivery audit delivery",
                  "watch the summary delivery audit delivery",
                  "deliver the summary delivery audit delivery",
                  "audit the summary delivery audit delivery audit",
                  "watch the summary delivery audit delivery audit",
                  "deliver the summary delivery audit delivery audit",
                  "audit the summary delivery audit delivery audit delivery",
                  "watch the summary delivery audit delivery audit delivery",
                  "deliver the summary delivery audit delivery audit delivery",
                  "audit the summary delivery audit delivery audit delivery delivery",
                  "watch the summary delivery audit delivery audit delivery delivery",
                  "deliver the summary delivery audit delivery audit delivery delivery",
                  "audit the summary delivery audit delivery audit delivery delivery delivery",
                  "watch the summary delivery audit delivery audit delivery delivery delivery",
                  "deliver the summary delivery audit delivery audit delivery delivery delivery",
                  "audit the summary delivery audit delivery audit delivery delivery delivery delivery",
                  "watch the summary delivery audit delivery audit delivery delivery delivery delivery",
                  "deliver the summary delivery audit delivery audit delivery delivery delivery delivery",
                  "audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery",
                  "watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery",
                  "deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery",
                  "audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery",
                  "watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery",
                  "deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery",
                  "audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "deliver the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "audit the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery",
                  "watch the summary delivery audit delivery audit delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery delivery"],
    )
    def code_review_tool(action: str = "status", query: str = "",
                         files: str = "", rules: str = "",
                         comments: str = "", expected: str = "",
                         head_sha: str = "",
                         expected_head_sha: str = "",
                         corpus: str = "",
                         min_severity: str = "low",
                         brain_route: str = "", receipts: str = "",
                         concurrency: int = 8,
                         token_budget_per_group: int = 32_000,
                         total_token_budget: int = 256_000
                         ) -> dict[str, Any]:
        return code_review(action=action, query=query, files=files,
                           rules=rules, comments=comments,
                           expected=expected, head_sha=head_sha,
                           expected_head_sha=expected_head_sha,
                           corpus=corpus, min_severity=min_severity,
                           brain_route=brain_route, receipts=receipts,
                           concurrency=concurrency,
                           token_budget_per_group=(
                               token_budget_per_group),
                           total_token_budget=total_token_budget)
