#!/usr/bin/env python3
"""Team-system gate: make the lexicon treadmill visible and enforceable.

Anu correction 2026-12-30: hardening increments alone are not reasonable
work. This tool classifies recent commit subjects across the team repos
(nomorals-2.0, goldenswing, devon-canary) into treadmill vs real-progress
buckets and fails `--check` when a window is dominated by treadmill work
or contains no capability/UX/live-proof progress at all. It also audits a
lane inventory for stale, blocked-without-next-action, and duplicate lanes.

Classification is a transparent heuristic over commit subjects, documented
in RULES below; it is a tripwire for human review, not a proof of value.
Stdlib only. Landed != live: this gate measures what landed, never claims
anything is deployed.
"""
import argparse
import json
import re
import subprocess
import sys
from collections import Counter

# Ordered: first match wins. Treadmill patterns name the numbered
# breaker-incorporation chains; a genuine capability commit that happens
# to mention one of those words should say so first (e.g. "wire registry
# into menu (fix79)" classifies capability because fixNN is not treadmill).
RULES = [
    ("treadmill", re.compile(
        r"redaction residuals \d+|witness\d+|greeting\d+|promptz\d+|"
        r"jackmudr\d+|avery .*v\d+|halfxai\d+|glassfx-v\d+|"
        r"jianghu living world v\d+|avatar guards v\d+|motion-v\d+|"
        r"breaker\d+ (fresh|incorporation)|breaker incorporation", re.I)),
    ("live", re.compile(
        r"live walk|go live|deploy|billing|sprite|redeploy|health recheck",
        re.I)),
    ("ux", re.compile(
        r"\bux\b|\bui\b|menu|banner|composer|design|branding|house png|"
        r"onboarding|settings|account system", re.I)),
    ("capability", re.compile(
        r"skill|arsenal|registry|wire|organ|connector|browser|capabilit|"
        r"downloader|studio|toolkit|eval|harness|gate", re.I)),
    ("research", re.compile(r"research|mine|mining|frontier|audit|review", re.I)),
    ("fix", re.compile(r"^fix\d+|fix:|regression|restore", re.I)),
]
REAL_PROGRESS = ("capability", "ux", "live")


def classify(subject):
    for name, pat in RULES:
        if pat.search(subject):
            return name
    return "other"


def audit_window(subjects, window=30, max_treadmill=0.6):
    subjects = [s.strip() for s in subjects if s and s.strip()][-window:]
    counts = Counter(classify(s) for s in subjects)
    total = len(subjects)
    treadmill = counts.get("treadmill", 0)
    real = sum(counts.get(k, 0) for k in REAL_PROGRESS)
    ratio = (treadmill / total) if total else 0.0
    failures = []
    if total and ratio > max_treadmill:
        failures.append(
            f"treadmill ratio {ratio:.2f} > {max_treadmill} "
            f"({treadmill}/{total} commits)")
    if total and real == 0:
        failures.append("zero capability/ux/live commits in window")
    return {
        "window": total,
        "counts": dict(sorted(counts.items())),
        "treadmill_ratio": round(ratio, 3),
        "real_progress": real,
        "failures": failures,
        "ok": not failures,
    }


def audit_lanes(lanes, stale_days=2):
    """lanes: [{name, owner, blocker, next, age_days}] -> problem list."""
    problems = []
    names = Counter(str(l.get("name", "")).strip().lower() for l in lanes)
    for name, n in sorted(names.items()):
        if name and n > 1:
            problems.append(f"duplicate lane claimed {n}x: {name}")
    for lane in lanes:
        name = lane.get("name", "?")
        if not lane.get("owner"):
            problems.append(f"lane without owner: {name}")
        if lane.get("blocker") and not lane.get("next"):
            problems.append(f"blocked lane without next action: {name}")
        age = lane.get("age_days")
        if isinstance(age, (int, float)) and age > stale_days:
            problems.append(f"stale lane {age}d > {stale_days}d: {name}")
        # Freeze enforcement (review2): a frozen treadmill successor may
        # only run if it closes a named live/product gap, stated in
        # `closes_gap`. Otherwise its slot converts to a plan item.
        status = str(lane.get("status", "")).lower()
        if lane.get("frozen") and status in ("active", "running", "spawned"):
            if not lane.get("closes_gap"):
                problems.append(
                    f"frozen treadmill lane active without closes_gap: {name}")
        if lane.get("kind") == "treadmill" and status in (
                "active", "running", "spawned") and not lane.get("closes_gap"):
            problems.append(
                f"treadmill lane active without closes_gap: {name}")
    return problems


def subjects_from_git(repo_path, count):
    out = subprocess.run(
        ["git", "-C", repo_path, "log", f"-{count}", "--format=%s"],
        capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise SystemExit(f"git log failed: {out.stderr.strip()[:300]}")
    return list(reversed(out.stdout.splitlines()))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--subjects", help="file with one commit subject per line")
    ap.add_argument("--git", help="path to a git clone to read subjects from")
    ap.add_argument("--lanes", help="JSON file: list of lane dicts")
    ap.add_argument("--window", type=int, default=30)
    ap.add_argument("--max-treadmill", type=float, default=0.6)
    ap.add_argument("--check", action="store_true",
                    help="exit 1 when the audit fails")
    args = ap.parse_args(argv)

    if args.git:
        subjects = subjects_from_git(args.git, args.window)
    elif args.subjects:
        with open(args.subjects, encoding="utf-8") as fh:
            subjects = fh.read().splitlines()
    else:
        subjects = sys.stdin.read().splitlines()

    report = audit_window(subjects, args.window, args.max_treadmill)
    if args.lanes:
        with open(args.lanes, encoding="utf-8") as fh:
            data = json.load(fh)
        lanes = data["lanes"] if isinstance(data, dict) else data
        report["lane_problems"] = audit_lanes(lanes)
        if report["lane_problems"]:
            report["ok"] = False
    print(json.dumps(report, indent=2))
    return 1 if (args.check and not report["ok"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
