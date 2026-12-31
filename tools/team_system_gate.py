#!/usr/bin/env python3
"""Team-system gate v3: anti-treadmill, anti-rename, evidence-based.

Anu correction 2026-12-30 + Merlin challenge (review3): v1/v2
(<=0.6 treadmill by commit-subject heuristic) was too weak and
gameable by renaming a lexicon slice "capability", and promptz189's
shape rules only stopped finite lists growing -- not shrunk them.

v3: (1) treadmill <=0.34 AND real progress >=0.34 AND >=2 distinct
real buckets in windows >=10; research/fix/other never count real.
(2) Evidence audit over diff stats: net-growing a finite-list guard
mega-file is treadmill whatever the subject says; capability/ux/live
claims without proof text + test/proof file (or live_proof) are
downgraded as gaming; guard files must shrink or name closes_gap.
(3) Registry audit verifies plan 1-7 + lanes have known named owners.
Stdlib only. Landed != live.
"""
import argparse, json, re, subprocess, sys
from collections import Counter

RULES = [
    ("treadmill", re.compile(
        r"redaction residuals \d+|witness\d+|greeting\d+|promptz\d+|"
        r"jackmudr\d+|avery .*v\d+|halfxai\d+|glassfx-v\d+|"
        r"jianghu living world v\d+|avatar guards v\d+|motion-v\d+|"
        r"breaker\d+ (fresh|incorporation)|breaker incorporation", re.I)),
    ("live", re.compile(r"live walk|go live|deploy|billing|sprite|redeploy|health recheck", re.I)),
    ("ux", re.compile(r"\bux\b|\bui\b|menu|banner|composer|design|branding|house png|onboarding|settings|account system", re.I)),
    ("capability", re.compile(r"skill|arsenal|registry|wire|organ|connector|browser|capabilit|downloader|studio|toolkit|eval|harness|gate", re.I)),
    ("research", re.compile(r"research|mine|mining|frontier|audit|review", re.I)),
    ("fix", re.compile(r"^fix\d+|fix:|regression|restore", re.I)),
]
REAL_PROGRESS = ("capability", "ux", "live")
MAX_TREADMILL = 0.34
MIN_REAL_RATIO = 0.34
KNOWN_OWNERS = {"anu", "anu-muse", "merlin", "striker", "vrede"}
GUARD_FILES = re.compile(
    r"(^|/)(motion|avatar|glassfx|jianghu|avery|greeting|lexicon[^/]*|"
    r"living_economy|publish_journal)\.py$|lexicon_deck\d*\.py$", re.I)
PROOF_FILES = re.compile(
    r"(^|/)tests?/|test_[^/]+\.py$|_test\.py$|proof|report\.md$|VERDICT|repro", re.I)


def classify(subject):
    for name, pat in RULES:
        if pat.search(subject or ""):
            return name
    return "other"


def audit_window(subjects, window=30, max_treadmill=MAX_TREADMILL,
                 min_real_ratio=MIN_REAL_RATIO):
    subjects = [s.strip() for s in subjects if s and s.strip()][-window:]
    counts = Counter(classify(s) for s in subjects)
    total = len(subjects)
    treadmill = counts.get("treadmill", 0)
    real = sum(counts.get(k, 0) for k in REAL_PROGRESS)
    ratio = treadmill / total if total else 0.0
    real_ratio = real / total if total else 0.0
    buckets = [k for k in REAL_PROGRESS if counts.get(k, 0)]
    failures = []
    if total and ratio > max_treadmill:
        failures.append(f"treadmill ratio {ratio:.2f} > {max_treadmill} ({treadmill}/{total} commits)")
    if total and real == 0:
        failures.append("zero capability/ux/live commits in window")
    elif total and real_ratio < min_real_ratio:
        failures.append(f"real-progress ratio {real_ratio:.2f} < {min_real_ratio} ({real}/{total} commits)")
    if total >= 10 and len(buckets) < 2:
        failures.append(f"only {len(buckets)} distinct real-progress bucket(s) {buckets}; need >=2 of {list(REAL_PROGRESS)}")
    return {"window": total, "counts": dict(sorted(counts.items())),
            "treadmill_ratio": round(ratio, 3), "real_progress": real,
            "real_ratio": round(real_ratio, 3), "real_buckets": buckets,
            "failures": failures, "ok": not failures}


def _files(commit):
    out = []
    for f in commit.get("files") or []:
        if isinstance(f, str):
            out.append({"path": f, "additions": 0, "deletions": 0})
        else:
            out.append({"path": f.get("path", ""),
                        "additions": int(f.get("additions") or 0),
                        "deletions": int(f.get("deletions") or 0)})
    return out


def audit_commits(commits, window=30):
    """Evidence audit: subjects cannot launder a lexicon slice."""
    commits = list(commits)[-window:]
    verdicts, failures = [], []
    for c in commits:
        subject = c.get("subject", "")
        files = _files(c)
        guard = [f for f in files if GUARD_FILES.search(f["path"])]
        gadd = sum(f["additions"] for f in guard)
        gdel = sum(f["deletions"] for f in guard)
        kind, reasons = classify(subject), []
        if guard and gadd > gdel and not c.get("closes_gap"):
            if kind != "treadmill":
                reasons.append(f"renamed treadmill: subject claims {kind} but guard lists net-grew +{gadd}/-{gdel}")
            kind = "treadmill"
            reasons.append(f"finite lists grew +{gadd}/-{gdel} in {[f['path'] for f in guard]}; shrink via shape engine or name closes_gap")
        elif guard and gdel > gadd and kind == "treadmill":
            kind = "capability"
            reasons.append(f"shape shrink: guard lists -{gdel}/+{gadd}")
        if kind in REAL_PROGRESS:
            has_proof = any(PROOF_FILES.search(f["path"]) for f in files)
            evidence = str(c.get("evidence") or "").strip()
            if not (evidence and (has_proof or c.get("live_proof"))):
                reasons.append(f"{kind} claim without evidence (need proof text + test/proof file or live_proof); downgraded")
                kind = "other"
        verdicts.append({"subject": subject, "kind": kind, "reasons": reasons})
        failures.extend(f"{subject[:60]}: {r}" for r in reasons
                        if "renamed" in r or "grew" in r or "without evidence" in r)
    counts = Counter(v["kind"] for v in verdicts)
    total = len(verdicts)
    treadmill = counts.get("treadmill", 0)
    real = sum(counts.get(k, 0) for k in REAL_PROGRESS)
    if total and treadmill / total > MAX_TREADMILL:
        failures.append(f"evidence treadmill ratio {treadmill/total:.2f} > {MAX_TREADMILL} ({treadmill}/{total})")
    if total and real / total < MIN_REAL_RATIO:
        failures.append(f"evidence real-progress ratio {real/total:.2f} < {MIN_REAL_RATIO} ({real}/{total})")
    return {"window": total, "counts": dict(sorted(counts.items())),
            "verdicts": verdicts, "failures": failures, "ok": not failures}


def audit_list_shrink(before_bytes, after_bytes, label="guard file"):
    delta = int(after_bytes) - int(before_bytes)
    return {"label": label, "before": int(before_bytes),
            "after": int(after_bytes), "delta": delta, "ok": delta < 0,
            "failures": [] if delta < 0 else
            [f"{label} did not shrink ({before_bytes} -> {after_bytes})"]}


def audit_lanes(lanes, stale_days=2):
    problems = []
    names = Counter(str(l.get("name", "")).strip().lower() for l in lanes)
    for name, n in sorted(names.items()):
        if name and n > 1:
            problems.append(f"duplicate lane claimed {n}x: {name}")
    for lane in lanes:
        name = lane.get("name", "?")
        owner = str(lane.get("owner") or "").strip().lower()
        if not owner:
            problems.append(f"lane without owner: {name}")
        elif owner not in KNOWN_OWNERS:
            problems.append(f"lane owner not a known named owner ({owner}): {name}")
        if lane.get("blocker") and not lane.get("next"):
            problems.append(f"blocked lane without next action: {name}")
        age = lane.get("age_days")
        if isinstance(age, (int, float)) and age > stale_days:
            problems.append(f"stale lane {age}d > {stale_days}d: {name}")
        status = str(lane.get("status", "")).lower()
        if status in ("active", "running", "spawned") and not lane.get("closes_gap"):
            if lane.get("frozen"):
                problems.append(f"frozen treadmill lane active without closes_gap: {name}")
            if lane.get("kind") == "treadmill":
                problems.append(f"treadmill lane active without closes_gap: {name}")
    return problems


def audit_registry(registry):
    problems = audit_lanes(registry.get("lanes") or [])
    plan = registry.get("plan") or []
    ids = [p.get("id") for p in plan]
    for want in range(1, 8):
        if want not in ids:
            problems.append(f"plan item {want} missing from registry")
    for p in plan:
        owner = str(p.get("owner") or "").strip().lower()
        if owner not in KNOWN_OWNERS:
            problems.append(f"plan {p.get('id')} owner not a known named owner: {owner or '(none)'}")
        if not p.get("next"):
            problems.append(f"plan {p.get('id')} without next action")
        if not p.get("status"):
            problems.append(f"plan {p.get('id')} without status")
    return {"plan_owners": sorted({str(p.get("owner")).lower() for p in plan}),
            "problems": problems, "ok": not problems}


def subjects_from_git(repo_path, count):
    out = subprocess.run(["git", "-C", repo_path, "log", f"-{count}", "--format=%s"],
                         capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise SystemExit(f"git log failed: {out.stderr.strip()[:300]}")
    return list(reversed(out.stdout.splitlines()))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--subjects")
    ap.add_argument("--git")
    ap.add_argument("--lanes", help="JSON registry file (lanes + plan)")
    ap.add_argument("--commits", help="JSON list of commit dicts with diff stats + evidence")
    ap.add_argument("--window", type=int, default=30)
    ap.add_argument("--max-treadmill", type=float, default=MAX_TREADMILL)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--check-registry", action="store_true",
                    help="exit 1 only on registry/owner/freeze problems")
    args = ap.parse_args(argv)
    if args.git:
        subjects = subjects_from_git(args.git, args.window)
    elif args.subjects:
        subjects = open(args.subjects, encoding="utf-8").read().splitlines()
    else:
        subjects = sys.stdin.read().splitlines()
    report = audit_window(subjects, args.window, args.max_treadmill)
    if args.commits:
        report["evidence"] = audit_commits(
            json.load(open(args.commits, encoding="utf-8")), args.window)
        if not report["evidence"]["ok"]:
            report["ok"] = False
    if args.lanes:
        data = json.load(open(args.lanes, encoding="utf-8"))
        if isinstance(data, dict):
            reg = audit_registry(data)
            report["lane_problems"] = reg["problems"]
            report["plan_owners"] = reg["plan_owners"]
        else:
            report["lane_problems"] = audit_lanes(data)
        if report["lane_problems"]:
            report["ok"] = False
    print(json.dumps(report, indent=2))
    if args.check_registry:
        return 1 if report.get("lane_problems") else 0
    return 1 if (args.check and not report["ok"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
