"""Standalone self-proof: python -m nomorals.browser_fleet"""
import json
import sys

from .fleet import run_self_proof

if __name__ == "__main__":
    report = run_self_proof()
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["ok"] else 1)
