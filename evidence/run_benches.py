"""Run every bench in evidence/ and report pass/fail per bench.

Bench home for the HybridExecutor evidence (T1.1 true-speedup fix):
``bench_speedup.py`` measures the executor's real parallel speedup
against a serial baseline (exit 0 when defaults reach >= 1.5x);
``bench_control_multiprocessing.py`` proves the machine itself can
parallelize the same work with a naive Pool(2), so a poor executor
number is the executor's fault, not the hardware's.

Usage: python3 evidence/run_benches.py [--bench <name> ...]
Exit 0 only when every selected bench passes. CI runs this as the
``bench`` job in .github/workflows/shared-ci.yml.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

BENCHES = ("bench_speedup.py", "bench_control_multiprocessing.py")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bench", action="append", default=[],
                        help="run only this bench (repeatable)")
    args = parser.parse_args(argv)
    selected = [b for b in BENCHES if not args.bench or b in args.bench]
    if args.bench:
        unknown = sorted(set(args.bench) - set(BENCHES))
        if unknown:
            print(f"unknown bench(es): {', '.join(unknown)}", file=sys.stderr)
            return 2
    failed: list[str] = []
    for name in selected:
        print(f"=== {name} ===", flush=True)
        proc = subprocess.run(
            [sys.executable, str(HERE / name)],
            cwd=str(HERE.parent))
        print(f"--- {name}: {'PASS' if proc.returncode == 0 else 'FAIL'} "
              f"(exit {proc.returncode}) ---", flush=True)
        if proc.returncode != 0:
            failed.append(name)
    if failed:
        print(f"FAIL: {', '.join(failed)}", file=sys.stderr)
        return 1
    print(f"PASS: {len(selected)} bench(es)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
