#!/usr/bin/env python3
"""Devon live-walk harness: honest live proof, never fixture-as-live.

Live is false until proven. A page that merely contains the word
"chat", a localhost recording, a mock health body, a stale build, or
healthy endpoints without a fresh human send-and-tap attestation are
all BLOCKED (or ENDPOINTS_LIVE_TAP_OWED) -- never LIVE.

Surfaces (all required by default; narrow with --require, the scope is
always named in the verdict):
  web       DEVON_WEB_URL /health + home: 200, not billing_blocked/402,
            not mock, build stamp matches DEVON_EXPECTED_SHA, real
            composer (text entry + send), greeting present within the
            10s budget (P0 was a 41s greeting).
  telegram  read-only Bot API getMe with TELEGRAM_BOT_TOKEN from the
            environment; the token and its URL are never reported.
  whatsapp  GET DEVON_WHATSAPP_HEALTH_URL: 200, not billing/mock.

Send-and-tap is a human act this harness never performs or fakes.
Supply --tap-evidence <json> attesting it: {"surface": "telegram",
"result": "pass", "build_sha": "<deployed sha>", "at": "<ISO-8601>",
"actor": "<who tapped>"}; fresh (<=24h) and sha-matching or it does
not count. Stdlib only; no message is ever sent by this tool.

Usage: DEVON_WEB_URL=https://... DEVON_EXPECTED_SHA=<main sha> \
  TELEGRAM_BOT_TOKEN=... DEVON_WHATSAPP_HEALTH_URL=https://... \
  python3 scripts/devon_live_walk.py [--check] [--require web,telegram,whatsapp]
Exit: 0 only when live is proven; 1 otherwise with --check.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

GREETING_BUDGET_S = 10.0  # P0 was a 41s greeting; budget is the bar.
TAP_FRESH_S = 24 * 3600
SURFACES = ("web", "telegram", "whatsapp")
_GREETINGS = ("good morning", "good afternoon", "good evening",
              "up late", "hello", "hi there", "welcome back")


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


def _is_local(url):
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local")


def _is_mock(body):
    low = body.lower()
    return ('"mock": true' in low or '"mock":true' in low
            or "mock_not_proof" in low or '"fixture": true' in low
            or '"fixture":true' in low)


def _evidence(*bodies):
    h = hashlib.sha256()
    for b in bodies:
        h.update(b.encode("utf-8", "replace"))
    return h.hexdigest()[:16]


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def walk(base_url, fetcher=probe, expected_sha="", allow_local=False):
    """Web surface. live here means endpoint-proven only; the overall
    verdict in walk_all additionally requires tap evidence."""
    if not base_url:
        return {"surface": "web", "verdict": "BLOCKED", "live": False,
                "missing": ["DEVON_WEB_URL not configured"],
                "next": "set DEVON_WEB_URL to the deployed Devon web "
                        "endpoint and rerun; landed != live"}
    base = base_url.rstrip("/")
    local = _is_local(base)
    health = fetcher(base + "/health")
    home = fetcher(base + "/")
    hbody, body = health["body"], home["body"]
    low = body.lower()
    stamp_ok = bool(expected_sha) and expected_sha.lower() in hbody.lower()
    checks = {
        "https_endpoint": base.startswith("https://") or local,
        "not_local_recording": not local,
        "health_200": health["status"] == 200,
        "not_billing_blocked": "billing_blocked" not in hbody
                               and health["status"] != 402,
        "not_mock": not _is_mock(hbody) and not _is_mock(body),
        "expected_sha_configured": bool(expected_sha),
        "build_stamp_matches": stamp_ok,
        "home_200": home["status"] == 200,
        "composer_present": ("<textarea" in low or "<input" in low)
                            and ("send" in low or "composer" in low),
        "greeting_present": any(g in low for g in _GREETINGS),
        "greeting_within_budget": home["seconds"] <= GREETING_BUDGET_S,
    }
    if local and allow_local:
        checks["not_local_recording"] = True  # scoped local run, still not live
    missing = [k for k, ok in checks.items() if not ok]
    proven = not missing and not local
    return {"surface": "web",
            "verdict": "ENDPOINT_PROVEN" if proven else
                       ("LOCAL_ONLY" if local and not missing else "BLOCKED"),
            "live": proven, "base_url": base, "checks": checks,
            "missing": missing,
            "health": {k: health[k] for k in ("status", "seconds")},
            "home": {k: home[k] for k in ("status", "seconds")},
            "evidence_sha256_16": _evidence(hbody, body),
            "fetched_at": _now().isoformat(),
            "next": "endpoint proven; send-and-tap still owed" if proven else
                    "fix missing checks at the deployed endpoint, rerun"}


def walk_telegram(token, fetcher=probe):
    if not token:
        return {"surface": "telegram", "verdict": "BLOCKED", "live": False,
                "missing": ["TELEGRAM_BOT_TOKEN not configured"],
                "next": "set TELEGRAM_BOT_TOKEN in the environment "
                        "(never in a file or report) and rerun"}
    r = fetcher(f"https://api.telegram.org/bot{token}/getMe")
    try:
        data = json.loads(r["body"])
    except Exception:
        data = {}
    result = data.get("result") or {}
    checks = {"getme_200": r["status"] == 200,
              "getme_ok": data.get("ok") is True,
              "bot_identity": bool(result.get("username")),
              "not_mock": not _is_mock(r["body"])}
    missing = [k for k, ok in checks.items() if not ok]
    # Identity only; token and request URL are never echoed.
    return {"surface": "telegram",
            "verdict": "ENDPOINT_PROVEN" if not missing else "BLOCKED",
            "live": not missing, "checks": checks, "missing": missing,
            "bot_username": result.get("username"),
            "evidence_sha256_16": _evidence(r["body"]),
            "fetched_at": _now().isoformat(),
            "next": "bot identity proven; send-and-tap still owed"
                    if not missing else "fix Bot API identity, rerun"}


def walk_whatsapp(url, fetcher=probe):
    if not url:
        return {"surface": "whatsapp", "verdict": "BLOCKED", "live": False,
                "missing": ["DEVON_WHATSAPP_HEALTH_URL not configured"],
                "next": "set DEVON_WHATSAPP_HEALTH_URL to the deployed "
                        "WhatsApp health endpoint and rerun"}
    r = fetcher(url)
    checks = {"https_endpoint": url.startswith("https://"),
              "not_local_recording": not _is_local(url),
              "health_200": r["status"] == 200,
              "not_billing_blocked": "billing_blocked" not in r["body"]
                                     and r["status"] != 402,
              "not_mock": not _is_mock(r["body"])}
    missing = [k for k, ok in checks.items() if not ok]
    return {"surface": "whatsapp",
            "verdict": "ENDPOINT_PROVEN" if not missing else "BLOCKED",
            "live": not missing, "checks": checks, "missing": missing,
            "health": {k: r[k] for k in ("status", "seconds")},
            "evidence_sha256_16": _evidence(r["body"]),
            "fetched_at": _now().isoformat(),
            "next": "endpoint proven; send-and-tap still owed"
                    if not missing else "fix missing checks, rerun"}


def tap_evidence_ok(evidence, expected_sha, now=None):
    """Fresh, sha-matching human send-and-tap attestation or nothing."""
    if not isinstance(evidence, dict):
        return False, ["tap evidence missing"]
    missing = []
    if evidence.get("result") != "pass":
        missing.append("tap result is not pass")
    if evidence.get("surface") not in SURFACES:
        missing.append("tap surface not named")
    if not evidence.get("actor"):
        missing.append("tap actor not named")
    sha = str(evidence.get("build_sha") or "").lower()
    if not expected_sha or not sha or not (
            expected_sha.lower().startswith(sha) or sha.startswith(expected_sha.lower())):
        missing.append("tap build_sha does not match expected sha")
    try:
        at = datetime.datetime.fromisoformat(
            str(evidence.get("at", "")).replace("Z", "+00:00"))
        if at.tzinfo is None:
            at = at.replace(tzinfo=datetime.timezone.utc)
        age = ((now or _now()) - at).total_seconds()
        if age < -300 or age > TAP_FRESH_S:
            missing.append("tap evidence stale or future-dated")
    except Exception:
        missing.append("tap timestamp unparseable")
    return not missing, missing


def walk_all(config=None, fetchers=None, tap_evidence=None, now=None):
    config = config or {}
    fetchers = fetchers or {}
    required = [s for s in (config.get("require") or SURFACES) if s in SURFACES]
    expected_sha = config.get("expected_sha", "")
    runners = {
        "web": lambda: walk(config.get("web_url", ""),
                            fetchers.get("web", probe), expected_sha,
                            config.get("allow_local", False)),
        "telegram": lambda: walk_telegram(config.get("telegram_token", ""),
                                          fetchers.get("telegram", probe)),
        "whatsapp": lambda: walk_whatsapp(config.get("whatsapp_url", ""),
                                          fetchers.get("whatsapp", probe)),
    }
    surfaces = {s: runners[s]() for s in required}
    missing = [f"{s}:{m}" for s in required for m in surfaces[s]["missing"]]
    endpoints = all(surfaces[s]["live"] for s in required)
    tap_ok, tap_missing = tap_evidence_ok(tap_evidence, expected_sha, now)
    if not tap_ok:
        missing += [f"send_and_tap:{m}" for m in tap_missing]
    live = endpoints and tap_ok
    verdict = ("LIVE" if live else
               "ENDPOINTS_LIVE_TAP_OWED" if endpoints else "BLOCKED")
    return {"verdict": verdict, "live": live, "scope": required,
            "surfaces": surfaces, "missing": missing,
            "send_and_tap": "proven" if tap_ok else "owed-manual",
            "expected_sha": expected_sha or None,
            "checked_at": (now or _now()).isoformat(),
            "next": "live proven for scope " + ",".join(required) if live else
                    "live=false until every missing piece is proven; "
                    "landed != live, fixture != live, endpoint != tap"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default=os.environ.get("DEVON_WEB_URL", ""))
    ap.add_argument("--expected-sha",
                    default=os.environ.get("DEVON_EXPECTED_SHA", ""))
    ap.add_argument("--require", default=",".join(SURFACES),
                    help="comma list of web,telegram,whatsapp")
    ap.add_argument("--tap-evidence", default="",
                    help="path to send-and-tap attestation JSON")
    ap.add_argument("--allow-local", action="store_true",
                    help="scoped local run; verdict stays not-live")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    evidence = None
    if args.tap_evidence:
        try:
            evidence = json.loads(open(args.tap_evidence).read())
        except Exception as e:
            evidence = {"result": "unreadable", "error": type(e).__name__}
    report = walk_all({
        "web_url": args.url, "expected_sha": args.expected_sha,
        "telegram_token": os.environ.get("TELEGRAM_BOT_TOKEN", ""),
        "whatsapp_url": os.environ.get("DEVON_WHATSAPP_HEALTH_URL", ""),
        "require": [s.strip() for s in args.require.split(",") if s.strip()],
        "allow_local": args.allow_local}, tap_evidence=evidence)
    print(json.dumps(report, indent=2))
    return 1 if (args.check and not report["live"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
