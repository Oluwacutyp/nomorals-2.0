"""Debt-marker ratchet: TODO/FIXME/HACK/XXX comments must be accountable.

Wired into ``security/audit_repo.RepoAuditor.audit`` as the
``debt_markers`` check: unaccountable/overdue/invalid markers become
findings (path:line, kind, status, missing — never the raw comment
text); accountable markers are counted in the notes denominator.

Pure stdlib over path->text mappings. A marker is accountable only with an
owner (@name or TODO(name)) plus an issue/PR reference (#123) or a due
date (YYYY-MM-DD). Overdue markers are named, never silently aged.
Markers inside string literals are not comments and are not counted.
"""
from __future__ import annotations

import hashlib
import io
import re
import tokenize
from datetime import date

MARKERS = ("TODO", "FIXME", "HACK", "XXX")
_MARKER_RE = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b\s*(?:\(([^)]*)\))?\s*:?\s*(.*)")
_OWNER_RE = re.compile(r"@([A-Za-z0-9_.-]+)")
_ISSUE_RE = re.compile(r"#(\d+)\b")
_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_COMMENT_PREFIXES = ("#", "//", "/*", "*", "<!--", "--")
MAX_SOURCES = 20000
MAX_SOURCE_CHARS = 1_000_000
_SECRET_RE = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}"
    r"|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|(?i:bearer)\s+[A-Za-z0-9._~+/=-]{16,}"
    r"|(?i:(?:token|secret|password|api[_-]?key)\s*[:=]\s*\S{8,}))")


def _bad(reason):
    return {"verdict": "bad_input", "reason": reason, "markers": [],
            "counts": {}, "denominator": {"sources_scanned": 0}}


def _comments(path, text):
    """Yield (lineno, comment_text). Python via tokenize; else line prefixes."""
    if path.endswith(".py"):
        try:
            toks = tokenize.generate_tokens(io.StringIO(text).readline)
            for tok in toks:
                if tok.type == tokenize.COMMENT:
                    yield tok.start[0], tok.string.lstrip("#").strip()
        except (tokenize.TokenError, IndentationError, SyntaxError):
            # Fall back to line scan, named by caller via parse fallback flag.
            yield from _line_comments(text)
    else:
        yield from _line_comments(text)


def _line_comments(text):
    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        for p in _COMMENT_PREFIXES:
            if s.startswith(p):
                yield i, s[len(p):].strip().rstrip("*/-> ").strip()
                break


def _parse_today(today):
    if today is None:
        return date.today(), None
    if isinstance(today, date):
        return today, None
    if isinstance(today, str):
        m = _DATE_RE.fullmatch(today.strip())
        if m:
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), None
            except ValueError:
                pass
    return None, "today must be a date or YYYY-MM-DD string"


def scan_debt_markers(sources, *, today=None, exclusions=()):
    """Scan {path: text}. Verdicts: clean / debt_found / no_sources / bad_input."""
    if not isinstance(sources, dict) or not sources:
        if isinstance(sources, dict):
            return {"verdict": "no_sources", "markers": [], "counts": {},
                    "denominator": {"sources_scanned": 0, "sources_excluded": 0},
                    "exclusions_unused": list(exclusions or ())}
        return _bad("sources must be a non-empty dict of path->text")
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in sources.items()):
        return _bad("sources keys and values must be strings")
    if len(sources) > MAX_SOURCES:
        return _bad(f"at most {MAX_SOURCES} sources; refused, not truncated")
    if any(len(v) > MAX_SOURCE_CHARS for v in sources.values()):
        return _bad(f"source exceeds {MAX_SOURCE_CHARS} chars; "
                    "refused before scan, not echoed")
    if exclusions is None or isinstance(exclusions, str) or \
            not all(isinstance(e, str) for e in exclusions):
        return _bad("exclusions must be an iterable of path strings")
    today_d, err = _parse_today(today)
    if err:
        return _bad(err)
    excl = tuple(exclusions)
    used_excl = set()
    markers = []
    scanned = excluded = 0
    seen = {}
    for path in sorted(sources):
        hit = next((e for e in excl if path == e or path.startswith(e.rstrip("/") + "/")), None)
        if hit is not None:
            used_excl.add(hit); excluded += 1; continue
        scanned += 1
        for lineno, comment in _comments(path, sources[path]):
            m = _MARKER_RE.search(comment)
            if not m:
                continue
            kind, paren, rest = m.group(1), m.group(2) or "", m.group(3) or ""
            tail = (paren + " " + rest).strip()
            owner_m = _OWNER_RE.search(tail)
            owner = owner_m.group(1) if owner_m else (
                paren.strip() if paren.strip() and not _ISSUE_RE.search(paren)
                and not _DATE_RE.search(paren) else None)
            issue_m = _ISSUE_RE.search(tail)
            date_m = _DATE_RE.search(tail)
            due, invalid_date = None, False
            if date_m:
                try:
                    due = date(int(date_m.group(1)), int(date_m.group(2)), int(date_m.group(3)))
                except ValueError:
                    invalid_date = True
            missing = []
            if not owner:
                missing.append("owner")
            if not issue_m and not due and not invalid_date:
                missing.append("issue_or_due_date")
            if invalid_date:
                status = "invalid_date"
            elif due and due < today_d:
                status = "overdue"
            elif missing:
                status = "unaccountable"
            else:
                status = "accountable"
            norm = re.sub(r"\s+", " ", comment).strip().lower()
            digest = hashlib.sha256(norm.encode()).hexdigest()[:12]
            base_id = f"{path}:{kind}:{digest}"
            seen[base_id] = seen.get(base_id, 0) + 1
            markers.append({
                "id": f"{base_id}#{seen[base_id]}", "path": path, "line": lineno,
                "kind": kind, "status": status, "owner": owner,
                "issue": int(issue_m.group(1)) if issue_m else None,
                "due": due.isoformat() if due else None,
                "missing": missing,
                "text": _SECRET_RE.sub("[redacted]", comment[:200]),
            })
    counts = {}
    for mk in markers:
        counts[mk["status"]] = counts.get(mk["status"], 0) + 1
        counts[mk["kind"]] = counts.get(mk["kind"], 0) + 1
    bad = [m for m in markers if m["status"] != "accountable"]
    if scanned == 0:
        verdict = "unknown"  # everything excluded: nothing scanned never clean
    elif bad:
        verdict = "debt_found"
    else:
        verdict = "clean"
    return {"verdict": verdict, "markers": markers, "counts": counts,
            "denominator": {"sources_scanned": scanned, "sources_excluded": excluded,
                            "markers_total": len(markers)},
            "exclusions_unused": [e for e in excl if e not in used_excl]}


def make_baseline(scan, *, recorded_at=None, exclusions=()):
    if not isinstance(scan, dict) or "markers" not in scan:
        return _bad("scan must be a scan_debt_markers result")
    rec, err = _parse_today(recorded_at)
    if err:
        return _bad(err)
    return {"ids": sorted(m["id"] for m in scan["markers"]),
            "recorded_at": rec.isoformat(), "exclusions": list(exclusions)}


def check_ratchet(scan, baseline, *, today=None, max_age_days=90):
    """New marker regresses even when total falls; overdue always named."""
    if not isinstance(scan, dict) or "markers" not in scan or \
            not isinstance(baseline, dict) or "ids" not in baseline:
        return _bad("scan and baseline (with ids) required")
    today_d, err = _parse_today(today)
    if err:
        return _bad(err)
    rec, err = _parse_today(baseline.get("recorded_at"))
    if err or rec is None:
        return _bad("baseline recorded_at must be YYYY-MM-DD")
    age = (today_d - rec).days
    stale = age > max_age_days or age < 0
    base_ids = set(baseline["ids"])
    current = {m["id"]: m for m in scan["markers"]}
    new = sorted(set(current) - base_ids)
    resolved = sorted(base_ids - set(current))
    overdue = sorted(m["id"] for m in scan["markers"] if m["status"] == "overdue")
    widened = sorted(set(scan.get("exclusions_unused", [])) - set(baseline.get("exclusions", [])))
    regressions = []
    if new:
        regressions.append({"kind": "new_marker", "ids": new})
    if overdue:
        regressions.append({"kind": "overdue", "ids": overdue})
    if stale:
        regressions.append({"kind": "stale_baseline", "age_days": age})
    verdict = "regression" if regressions else "ok"
    return {"verdict": verdict, "new": new, "resolved": resolved,
            "overdue": overdue, "stale_baseline": stale, "age_days": age,
            "regressions": regressions,
            "denominator": scan.get("denominator", {})}


def validate_baseline_transition(old, new):
    """Tighten-only: no added ids, no added exclusions, date not backwards."""
    for b in (old, new):
        if not isinstance(b, dict) or "ids" not in b:
            return _bad("baselines with ids required")
    added = sorted(set(new["ids"]) - set(old["ids"]))
    added_excl = sorted(set(new.get("exclusions", [])) - set(old.get("exclusions", [])))
    problems = []
    if added:
        problems.append({"kind": "blessed_new_markers", "ids": added})
    if added_excl:
        problems.append({"kind": "exclusion_widening", "exclusions": added_excl})
    old_d, _ = _parse_today(old.get("recorded_at"))
    new_d, _ = _parse_today(new.get("recorded_at"))
    if old_d and new_d and new_d < old_d:
        problems.append({"kind": "recorded_at_backwards"})
    return {"verdict": "refused" if problems else "ok", "problems": problems,
            "removed": sorted(set(old["ids"]) - set(new["ids"]))}
