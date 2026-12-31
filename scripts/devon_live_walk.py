#!/usr/bin/env python3
"""Devon live-walk harness: honest live proof, never fixture-as-live.

Probes a configured Devon web endpoint (DEVON_WEB_URL) for health,
greeting latency and composer presence, and emits a JSON verdict.
Unconfigured or unreachable means BLOCKED with the exact missing piece;
this tool never reports live from local files. Stdlib only.

Usage: DEVON_WEB_URL=https://... python3 scripts/devon_live_walk.py [--check]
Exit: 0 only when every probe passes; 1 otherwise with --check.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

GREETING_BUDGET_S = 10.0  # P0 was a 41s greeting; budget is the bar.


def probe(url, timeout=15):
    start = time.monotonic()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            body = resp.read(200_000).decode("utf-8", "replace")
            return {"url": url, "status": resp.status,
                    "seconds": round(time.monotonic() - start, 3),
                    "body": body}
    except urllib.error.HTTPError as e:
        return {"url": url, "status": e.code,
                "seconds": round(time.monotonic() - start, 3),
                "body": e.read(200_000).decode("utf-8", "replace"),
                "error": str(e)}
    except Exception as e:  # DNS, TLS, timeout: all honest BLOCKED
        return {"url": url, "status": None,
                "seconds": round(time.monotonic() - start, 3),
                "body": "", "error": f"{type(e).__name__}: {e}"}


def walk(base_url, fetcher=probe):
    if not base_url:
        return {"verdict": "BLOCKED", "live": False,
                "missing": ["DEVON_WEB_URL not configured"],
                "next": "set DEVON_WEB_URL to the deployed Devon web "
                        "endpoint and rerun; landed != live"}
    base = base_url.rstrip("/")
    health = fetcher(base + "/health")
    home = fetcher(base + "/")
    checks = {
        "health_200": health["status"] == 200,
        "not_billing_blocked": "billing_blocked" not in health["body"]
                               and health["status"] != 402,
        "home_200": home["status"] == 200,
        "composer_present": any(m in home["body"].lower() for m in
                                ("composer", "message", "chat")),
        "greeting_within_budget": home["seconds"] <= GREETING_BUDGET_S,
    }
    missing = [k for k, ok in checks.items() if not ok]
    live = not missing
    return {"verdict": "LIVE" if live else "BLOCKED", "live": live,
            "base_url": base, "checks": checks, "missing": missing,
            "health": {k: health[k] for k in ("status", "seconds")},
            "home": {k: home[k] for k in ("status", "seconds")},
            "next": "live walk passed" if live else
                    "fix missing checks at the deployed endpoint, rerun"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default=os.environ.get("DEVON_WEB_URL", ""))
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    report = walk(args.url)
    print(json.dumps(report, indent=2))
    return 1 if (args.check and not report["live"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
