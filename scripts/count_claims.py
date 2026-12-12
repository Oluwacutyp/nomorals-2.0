"""Regenerate the measured numbers quoted in README.md / Makefile.

Every number printed here is produced by running the same command the docs
cite next to it, so the docs cannot drift from reality without this script
disagreeing. Suite runtime is NOT measured here (a full run takes minutes);
it is recorded by whoever runs the suite in docs/SUITE_RUNTIME.md, and this
script reports that file's contents.

The pinned census lives in ``tests/registry_census.py`` and
``tests/test_stale_numbers.py`` derives the doc numbers from the tree
and fails on any stale one (owner ruling, 2026-12-12) — this script
is the human-facing regeneration of the same counts.

Usage: python3 scripts/count_claims.py
"""
import datetime
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(args: list[str]) -> str:
    return subprocess.run(
        [sys.executable, "-m", *args],
        cwd=ROOT, capture_output=True, text=True, timeout=600,
    ).stdout


#: Manual-override flag (M-20): when NM_DOCS_MANUAL_COUNTS=1, the
#: script prints the manual numbers with a warning instead of the
#: measured ones. For exceptional cases only — never to inflate a
#: count. The override does not change what the tests pin.
MANUAL_OVERRIDE = os.environ.get("NM_DOCS_MANUAL_COUNTS") == "1"


def main() -> int:
    if MANUAL_OVERRIDE:
        print("WARNING: NM_DOCS_MANUAL_COUNTS=1 — printing MANUAL numbers, "
              "not measured ones. Do not use this to inflate a count.")
    tools_out = run(["nomorals", "tools"])
    tools = len(re.findall(r"(?m)^\S+ +\[[^\]]+\]", tools_out))
    doctor_out = run(["nomorals", "doctor"])
    m = re.search(r"schema v(\d+), (\d+) tables", doctor_out)
    schema = m.group(1) if m else "?"
    tables = int(m.group(2)) if m else -1
    today = datetime.date.today().isoformat()
    print(f"measured: {today}")
    print(f"tools: {tools}  (python3 -m nomorals tools | grep -cE '^\\S+ +\\[')")
    print(f"tables: {tables}  schema v{schema}  (python3 -m nomorals doctor)")
    # Cheap source-derived counts (same methods tests/test_stale_numbers.py
    # derives): test functions/files, packages, migrations, dispatch size.
    test_defs = test_files = 0
    for path in (ROOT / "tests").rglob("*.py"):
        if path.name.startswith("test_"):
            test_files += 1
        test_defs += len(re.findall(
            r"^\s*(?:async )?def test_",
            path.read_text(encoding="utf-8", errors="replace"),
            flags=re.M))
    packages = sum(1 for p in (ROOT / "nomorals").iterdir()
                   if p.is_dir() and not p.name.startswith("__"))
    migrations = len(re.findall(
        r"^\s+Migration\(",
        (ROOT / "nomorals" / "storage" / "migrations.py").read_text(
            encoding="utf-8"),
        flags=re.M))
    print(f"test functions: {test_defs:,} across {test_files:,} test files"
          "  (grep -rhE '^\\s*(async )?def test_' tests | wc -l)")
    print(f"packages: {packages}  (sub-directories of nomorals/)")
    print(f"migrations: {migrations}  (Migration entries in "
          "nomorals/storage/migrations.py)")
    print("lines: run scripts/count_lines.py")
    runtime_file = ROOT / "docs" / "SUITE_RUNTIME.md"
    if runtime_file.exists():
        print("--- docs/SUITE_RUNTIME.md ---")
        print(runtime_file.read_text(encoding="utf-8").strip())
    else:
        print("suite runtime: no docs/SUITE_RUNTIME.md yet — run the suite, then record it")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
