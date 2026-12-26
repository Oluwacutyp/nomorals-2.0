"""Suppression-comment ratchet: silencing a checker must be accountable.

Pure stdlib over path->text mappings. The ruff ratchet counts findings per
code, error_scan honours ``# noqa``, mypy honours ``# type: ignore`` and
coverage honours ``# pragma: no cover`` -- but a suppressed finding is never
counted anywhere, so new debt can hide behind a new suppression while every
ceiling falls. A bare ``# noqa`` silences every rule on the line (error_scan
treats it as suppressing all of its rules too), a bare ``# type: ignore``
silences every mypy error, and file-level disables silence a whole module.

A suppression is accountable only when it names specific codes AND carries a
justification (reason words, an @owner, or an #issue reference). Bare,
unjustified, file-level, and expired suppressions are named sites and are
ratcheted by identity, so a new one regresses even when the total falls.
Suppressions inside string literals are not comments and are not counted.
"""
from __future__ import annotations

import io
import re
import tokenize
from datetime import date, datetime, timezone

_NOQA_RE = re.compile(r"\bnoqa\b\s*(?::\s*([A-Za-z0-9_,\s]+))?(.*)$", re.I)
_TYPE_IGNORE_RE = re.compile(
    r"\btype\s*:\s*ignore\b\s*(?:\[([^\]]*)\])?(.*)$", re.I)
_PRAGMA_RE = re.compile(r"\bpragma\s*:\s*no\s+cover\b(.*)$", re.I)
_FILE_LEVEL_RES = (
    ("ruff_file_noqa", re.compile(r"\bruff\s*:\s*noqa\b(.*)$", re.I)),
    ("flake8_file_noqa", re.compile(r"\bflake8\s*:\s*noqa\b(.*)$", re.I)),
    ("mypy_ignore_errors",
     re.compile(r"\bmypy\s*:\s*ignore-errors\b(.*)$", re.I)),
    ("pylint_disable_all",
     re.compile(r"\bpylint\s*:\s*disable-all\b(.*)$", re.I)),
    ("pylint_disable",
     re.compile(r"\bpylint\s*:\s*disable\s*=\s*([A-Za-z0-9_,\-]+)(.*)$", re.I)),
)
_CODE_RE = re.compile(r"^[A-Za-z]{1,5}\d{1,4}$")
_TYPE_CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9\-]{0,30}$")
_OWNER_RE = re.compile(r"@([A-Za-z0-9_.-]+)")
_ISSUE_RE = re.compile(r"#(\d+)\b")
_EXPIRY_RE = re.compile(
    r"\b(?:expires?|expiry|until|revisit(?:\s+by)?)\b[^0-9]*"
    r"(\d{4})-(\d{2})-(\d{2})", re.I)
_COMMENT_PREFIXES = ("#", "//")
_TEST_RE = re.compile(r"(^|/)(tests?|conftest\.py)(/|$)|(^|/)test_[^/]*\.py$|"
                      r"_test\.py$")


def _bad(reason):
    return {"verdict": "bad_input", "reason": reason, "sites": [],
            "counts": {}, "denominator": {"sources_scanned": 0},
            "exclusions_unused": []}


def _parse_today(today):
    if today is None:
        return date.today(), None
    if isinstance(today, datetime):
        return today.date(), None
    if isinstance(today, date):
        return today, None
    if isinstance(today, str):
        try:
            return date.fromisoformat(today.strip()), None
        except ValueError:
            pass
    return None, "today must be a date or YYYY-MM-DD string"


def _comments(path, text):
    """Yield (lineno, comment_text, parse_ok). Python via tokenize."""
    if path.endswith(".py"):
        try:
            toks = list(tokenize.generate_tokens(io.StringIO(text).readline))
        except (tokenize.TokenError, IndentationError, SyntaxError):
            yield None, None, False
            return
        for tok in toks:
            if tok.type == tokenize.COMMENT:
                yield tok.start[0], tok.string.lstrip("#").strip(), True
    else:
        for i, line in enumerate(text.splitlines(), 1):
            hits = [(line.find(p), p) for p in _COMMENT_PREFIXES
                    if p in line]
            if hits:
                idx, p = min(hits)
                yield i, line[idx + len(p):].strip(), True


def _justified(rest):
    """Reason words, @owner, or #issue in the text after the codes."""
    if not rest:
        return False
    if _OWNER_RE.search(rest) or _ISSUE_RE.search(rest):
        return True
    words = re.findall(r"[A-Za-z]{2,}", rest)
    # Drop words that are part of another suppression marker in the comment.
    words = [w for w in words if w.lower() not in
             ("noqa", "type", "ignore", "pragma", "cover", "ruff", "mypy",
              "pylint", "flake8", "disable", "all", "errors")]
    return len(words) >= 3


def _codes(raw, type_codes=False):
    if not raw:
        return []
    rx = _TYPE_CODE_RE if type_codes else _CODE_RE
    out = []
    for part in re.split(r"[,\s]+", raw.strip()):
        part = part.strip().strip(",")
        if part and rx.match(part):
            out.append(part.upper() if not type_codes else part.lower())
        elif part:
            break
    return out


def _sites_in_comment(comment, today_d):
    """Return list of (kind, codes, accountable, detail) for one comment."""
    found = []
    text = comment
    expiry = _EXPIRY_RE.search(text)
    expired = False
    if expiry:
        try:
            expired = date(int(expiry.group(1)), int(expiry.group(2)),
                           int(expiry.group(3))) < today_d
        except ValueError:
            expired = False
    consumed_file_level = False
    for kind, rx in _FILE_LEVEL_RES:
        m = rx.search(text)
        if m:
            consumed_file_level = True
            codes = _codes(m.group(1), type_codes=True) \
                if m.lastindex and m.lastindex >= 2 else []
            found.append((kind, codes, False, "file_level"))
    if not consumed_file_level:
        m = _NOQA_RE.search(text)
        if m:
            codes = _codes(m.group(1))
            tail = [t for t in re.split(r"[,\s]+", (m.group(1) or "").strip())
                    if t and not _CODE_RE.match(t)]
            rest = " ".join(tail) + " " + (m.group(2) or "")
            if not codes:
                found.append(("bare_noqa", [], False, "suppresses_all_rules"))
            elif _justified(rest):
                found.append(("noqa", codes, True, "accountable"))
            else:
                found.append(("noqa_without_justification", codes, False,
                              "no_reason_owner_or_issue"))
    m = _TYPE_IGNORE_RE.search(text)
    if m:
        codes = _codes(m.group(1), type_codes=True)
        rest = m.group(2) or ""
        if not codes:
            found.append(("bare_type_ignore", [], False,
                          "suppresses_all_type_errors"))
        elif _justified(rest):
            found.append(("type_ignore", codes, True, "accountable"))
        else:
            found.append(("type_ignore_without_justification", codes, False,
                          "no_reason_owner_or_issue"))
    m = _PRAGMA_RE.search(text)
    if m:
        rest = m.group(1) or ""
        if _justified(rest):
            found.append(("pragma_no_cover", [], True, "accountable"))
        else:
            found.append(("pragma_no_cover_without_justification", [],
                          False, "hides_from_coverage"))
    if expired and found:
        found = [("expired_suppression", codes, False,
                  f"expired:{kind}") for kind, codes, _acc, _d in found]
    return found


def scan_suppressions(sources, *, today=None, exclusions=(),
                      include_tests=False):
    """Scan {path: text} for suppression comments.

    Verdicts: suppression_found / clean / no_suppression_sites / unknown /
    no_sources / bad_input. Empty or all-excluded is never clean.
    """
    if not isinstance(sources, dict):
        return _bad("sources must be a dict of path->text")
    if not sources:
        return {"verdict": "no_sources", "sites": [], "counts": {},
                "denominator": {"sources_scanned": 0, "sources_excluded": 0,
                                "test_files_exempt": 0, "comments_scanned": 0,
                                "accountable": 0},
                "exclusions_unused": list(exclusions or ())}
    if not all(isinstance(k, str) and isinstance(v, str)
               for k, v in sources.items()):
        return _bad("sources keys and values must be strings")
    if exclusions is None or isinstance(exclusions, str) or \
            not all(isinstance(e, str) for e in exclusions):
        return _bad("exclusions must be an iterable of path strings")
    if not isinstance(include_tests, bool):
        return _bad("include_tests must be a bool")
    today_d, err = _parse_today(today)
    if err:
        return _bad(err)
    excl = tuple(exclusions)
    used_excl = set()
    sites = []
    counts = {}
    scanned = excluded = test_exempt = comments = accountable = 0
    parse_failures = []
    seen = {}
    for path in sorted(sources):
        hit = next((e for e in excl
                    if path == e or path.startswith(e.rstrip("/") + "/")),
                   None)
        if hit is not None:
            used_excl.add(hit)
            excluded += 1
            continue
        if not include_tests and _TEST_RE.search(path):
            test_exempt += 1
            continue
        scanned += 1
        for lineno, comment, ok in _comments(path, sources[path]):
            if not ok:
                parse_failures.append(path)
                continue
            comments += 1
            for kind, codes, acc, detail in _sites_in_comment(comment,
                                                               today_d):
                if acc:
                    accountable += 1
                    counts["accountable"] = counts.get("accountable", 0) + 1
                    continue
                code_key = ",".join(codes) if codes else "bare"
                base_id = f"{path}:{kind}:{code_key}"
                seen[base_id] = seen.get(base_id, 0) + 1
                sites.append({
                    "id": f"{base_id}#{seen[base_id]}", "path": path,
                    "line": lineno, "kind": kind, "codes": codes,
                    "detail": detail, "text": comment[:200],
                })
                counts[kind] = counts.get(kind, 0) + 1
    denominator = {"sources_scanned": scanned, "sources_excluded": excluded,
                   "test_files_exempt": test_exempt,
                   "comments_scanned": comments, "accountable": accountable,
                   "parse_failures": parse_failures}
    if parse_failures:
        verdict = "unknown"
    elif scanned == 0:
        verdict = "unknown"
    elif sites:
        verdict = "suppression_found"
    elif accountable:
        verdict = "clean"
    else:
        verdict = "no_suppression_sites"
    return {"verdict": verdict, "sites": sites, "counts": counts,
            "denominator": denominator,
            "exclusions_unused": [e for e in excl if e not in used_excl]}


def make_baseline(scan, *, recorded_at=None, exclusions=()):
    if not isinstance(scan, dict) or "sites" not in scan:
        return {"verdict": "bad_input",
                "reason": "scan must be a scan_suppressions result"}
    when = recorded_at or datetime.now(timezone.utc).isoformat()
    return {"sites": sorted(s["id"] for s in scan["sites"]),
            "exclusions": sorted(exclusions), "recorded_at": when}


def _baseline_ids(baseline):
    if not isinstance(baseline, dict) or \
            not isinstance(baseline.get("sites"), list) or \
            not all(isinstance(s, str) for s in baseline["sites"]):
        return None
    return set(baseline["sites"])


def check_ratchet(scan, baseline, *, now=None, max_age_days=90):
    """New suppression site regresses even when the total falls."""
    if not isinstance(scan, dict) or "sites" not in scan or \
            "verdict" not in scan:
        return {"verdict": "bad_input",
                "reason": "scan must be a scan_suppressions result"}
    base_ids = _baseline_ids(baseline)
    if base_ids is None:
        return {"verdict": "bad_input",
                "reason": "baseline must carry a sites list of ids"}
    if scan["verdict"] in ("unknown", "bad_input", "no_sources"):
        return {"verdict": "unknown",
                "reason": f"scan verdict {scan['verdict']} cannot ratchet",
                "new_sites": [], "removed_sites": []}
    now_d, err = _parse_today(now)
    if err:
        return {"verdict": "bad_input", "reason": err}
    recorded = baseline.get("recorded_at")
    stale = None
    if recorded:
        try:
            rec_d = datetime.fromisoformat(
                str(recorded).replace("Z", "+00:00")).date()
        except ValueError:
            return {"verdict": "bad_input",
                    "reason": "baseline recorded_at is not ISO-8601"}
        age = (now_d - rec_d).days
        if age < 0:
            stale = "future_baseline"
        elif age > max_age_days:
            stale = "stale_baseline"
    base_excl = set(baseline.get("exclusions") or ())
    scan_excl_used = set()
    # Widening = baseline exclusions dropped is tightening; the scan cannot
    # declare exclusions, so widening is judged in transition validation.
    _ = (base_excl, scan_excl_used)
    current = {s["id"] for s in scan["sites"]}
    new_sites = sorted(current - base_ids)
    removed = sorted(base_ids - current)
    if stale:
        verdict = stale
    elif new_sites:
        verdict = "regression"
    else:
        verdict = "ok"
    return {"verdict": verdict, "new_sites": new_sites,
            "removed_sites": removed,
            "total": len(current), "baseline_total": len(base_ids)}


def validate_baseline_transition(old, new):
    """Tighten-only: blessing new sites or widening exclusions is refused."""
    old_ids, new_ids = _baseline_ids(old), _baseline_ids(new)
    if old_ids is None or new_ids is None:
        return {"verdict": "bad_input",
                "reason": "both baselines must carry sites lists"}
    blessed = sorted(new_ids - old_ids)
    old_excl = set(old.get("exclusions") or ())
    new_excl = set(new.get("exclusions") or ())
    widened = sorted(new_excl - old_excl)
    if blessed or widened:
        return {"verdict": "regression", "blessed_sites": blessed,
                "widened_exclusions": widened}
    return {"verdict": "ok", "removed_sites": sorted(old_ids - new_ids),
            "removed_exclusions": sorted(old_excl - new_excl)}
