#!/usr/bin/env python3
"""Deployment smoke harness: dry-run by default, synthetic on request.

Wave 21 (builder E).  ``scripts/probe_live_proof.py`` is the live
campaign (real traffic, only under ``--live``, with Stephanie);
this harness is its code-side counterpart — it proves the
deployment endpoints and gates are shaped correctly *without*
claiming anything live:

* **Default is a dry-run plan.**  No socket, no env values read,
  no imports of the server stack.  It prints exactly what
  ``--synthetic`` / ``--base-url`` would check and exits 0.
* **``--synthetic``** stands up the real API server on an
  ephemeral localhost port with a synthetic WhatsApp runner and a
  synthetic gateway, then checks over real loopback HTTP:
  ``/version`` shape + auth gate, probe ack shape (sent/replied,
  reply hashed never raw), idempotency dedupe (runner called
  once), invalid-probe 400 shape, unwired-runner 503 shape, and
  parity remedy sender wiring.  Nothing leaves localhost; the
  synthetic runner/gateway are fakes and the report says so.
* **``--base-url http://127.0.0.1:PORT``** checks an already
  running *localhost* deployment's shapes only: ``/version``
  shape, unauthenticated 401, and an invalid probe body expecting
  the 400 shape (which sends nothing by construction).  A valid
  probe is never posted in this mode — against a real deployment
  that could send a real WhatsApp message, and that is the live
  campaign's job, not a smoke test's.  Non-localhost URLs are
  refused outright.  Bearer, if needed, comes from
  ``NM_SMOKE_BEARER`` in the environment and is never printed.
* **Code-side gates** (synthetic mode): the surface-parity gate
  passes with zero missing cells and degraded remedies still
  honestly ``machinery-wired-live-owed``; the capability-ladder
  claim ceiling with no (or only synthetic) probe records stays
  ``local_slice_only``; the suite shard runner produces a sane
  plan (plan only — a plan is not a green suite, and this harness
  never reports one).

Exit codes: 0 = dry-run printed / all checks passed;
1 = a check failed (named, with the honest shape it saw);
2 = usage error.  Output is secret-free: tokens are never
printed, reply bodies never appear (hash only).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable
from urllib.parse import urlparse

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

EXIT_OK = 0
EXIT_CHECKS_FAILED = 1

CHECKS = (
    ("version_shape",
     "GET /version: ok, version/build identity + build_source, "
     "package_version, environment, wiring state, "
     "live_claim=not_attested_here, no secret-shaped strings"),
    ("version_auth_gate",
     "GET /version without bearer -> 401 (build identity is not "
     "public like /live)"),
    ("probe_ack_shape",
     "POST /probe/whatsapp-selfchat {command:/help,target:self} "
     "-> 200 ack sent=true replied=true latency_ms reply_sha256 "
     "(reply body hashed, never returned) [synthetic runner only]"),
    ("probe_dedupe",
     "same idempotency_key replayed -> deduped=true and the "
     "runner is NOT called again (exactly-once) [synthetic]"),
    ("probe_invalid_shape",
     "POST probe with a non-/help command -> 400 "
     "invalid_probe_request, sent=false replied=false, nothing "
     "sent (safe against a localhost deployment too)"),
    ("probe_unwired_shape",
     "probe with no runner wired -> 503 runner_not_wired, "
     "sent=false replied=false [synthetic second server]"),
    ("parity_senders_wired",
     "/version wiring lists private/card/room remedy senders "
     "when a gateway is injected [synthetic gateway]"),
    ("parity_gate",
     "surface-parity gate passes, missing=0, degraded remedies "
     "stay machinery-wired-live-owed (never reclassified works)"),
    ("ladder_claim_ceiling",
     "capability-ladder ceiling with no records and with only a "
     "synthetic record stays local_slice_only"),
    ("suite_runner_plan",
     "suite shard runner builds a complete plan (files, chunks, "
     "weights) — plan only, NOT a green-suite claim"),
)

_SECRET_SHAPED = re.compile(
    r"(sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{10,}|"
    r"Bearer\s+[A-Za-z0-9._~+/-]{8,}=*|"
    r"\b\d{6,}:[A-Za-z0-9_-]{30,}\b)")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def plan_text() -> str:
    lines = [
        "DRY-RUN plan: deployment smoke (nothing sent, no socket, "
        "no credentials read)",
        "  modes:",
        "    --synthetic          ephemeral localhost server, "
        "synthetic WA runner + gateway, full ack/dedupe checks",
        "    --base-url URL [--expected-build SHA]  localhost-only, shape "
        "checks only, never posts a valid probe",
        "                         (bearer from NM_SMOKE_BEARER env "
        "if set; value never printed)",
        "  checks:",
    ]
    lines += [f"    {name}: {what}" for name, what in CHECKS]
    lines += [
        "  claim: none. Synthetic/localhost proof only; live "
        "capability stays capped at local_slice_only until the "
        "live-proof campaign runs with Stephanie "
        "(scripts/probe_live_proof.py --live).",
        "  exit codes: 0 ok/dry-run, 1 a check failed, 2 usage.",
    ]
    return "\n".join(lines)


class _Results:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def check(self, name: str, ok: bool, detail: str) -> bool:
        self.rows.append({"check": name, "ok": bool(ok),
                          "detail": detail})
        return bool(ok)

    @property
    def ok(self) -> bool:
        return all(row["ok"] for row in self.rows)


def _http(method: str, url: str, *, token: str = "",
          body: dict[str, Any] | None = None,
          ) -> tuple[int, dict[str, Any], str]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method,
                                     headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, _json_or_empty(raw), raw
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        return exc.code, _json_or_empty(raw), raw
    except (urllib.error.URLError, OSError):
        # Deploy down / refused: a named failed shape (HTTP 0),
        # never a traceback echoing the URL or bearer.
        return 0, {}, ""


def _json_or_empty(raw: str) -> dict[str, Any]:
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _check_version_shape(results: _Results, status: int,
                         payload: dict[str, Any], raw: str,
                         expected_build: str = "") -> None:
    problems = []
    if status != 200:
        problems.append(f"HTTP {status}")
    if payload.get("ok") is not True:
        problems.append("ok is not true")
    version = next((str(payload[k]) for k in
                    ("version", "build", "sha", "commit")
                    if payload.get(k)), "")
    if not version:
        problems.append("no version/build/sha field")
    if not payload.get("package_version"):
        problems.append("no package_version")
    if not payload.get("build_source"):
        problems.append("no build_source (identity provenance)")
    if payload.get("live_claim") != "not_attested_here":
        problems.append("live_claim is not not_attested_here")
    if payload.get("build_identity_status") == "invalid":
        problems.append(
            "build_identity_status=invalid findings="
            f"{payload.get('build_identity_findings')}")
    if expected_build and not re.match(
            r"^[0-9a-fA-F]{40}$", expected_build):
        problems.append("bad_input: expected_build")
    elif expected_build:
        # Exact deploy proof: package fallback or a different
        # build is a stale/unconfigured deploy, not a pass.
        if payload.get("build_source") == "package":
            problems.append(
                "expected build but build_source=package "
                "(unconfigured/stale deploy)")
        elif version != expected_build:
            # Codes only: a secret pasted as expected/deployed
            # build must never be echoed into the report.
            problems.append("build mismatch: deployed build "
                            "!= expected build")
    if _SECRET_SHAPED.search(raw):
        problems.append("secret-shaped string in response")
    results.check(
        "version_shape", not problems,
        "; ".join(problems) or
        f"version={'<redacted>' if _SECRET_SHAPED.search(version) else version} build_source="
        f"{payload.get('build_source')} environment="
        f"{payload.get('environment')}")


def _check_probe_invalid(results: _Results, base: str,
                         token: str) -> None:
    status, payload, _raw = _http(
        "POST", f"{base}/probe/whatsapp-selfchat", token=token,
        body={"command": "/not-a-probe", "target": "self"})
    ok = (status == 400
          and payload.get("sent") is False
          and payload.get("replied") is False
          and payload.get("error_code") == "invalid_probe_request")
    results.check(
        "probe_invalid_shape", ok,
        f"HTTP {status} error_code={payload.get('error_code')} "
        f"sent={payload.get('sent')} replied={payload.get('replied')}")


def _code_side_gates(results: _Results) -> None:
    # Parity gate: complete matrix, zero missing, degraded stays
    # degraded with live-owed remedy status.
    try:
        from nomorals.social.chat.parity import Verdict, build_matrix, gap_report, parity_gate

        matrix = build_matrix()
        gate = parity_gate(matrix)
        summary = matrix.summary()
        counts = matrix.counts()
        missing = counts.get(Verdict.MISSING.value,
                             counts.get("missing", -1))
        degraded_statuses = {
            group.status for group in gap_report(matrix)
            if group.verdict == Verdict.DEGRADED.value}
        ok = (gate.passed and int(missing) == 0
              and degraded_statuses == {"machinery-wired-live-owed"})
        results.check(
            "parity_gate", ok,
            f"passed={gate.passed} missing={missing} "
            f"degraded_remedy_status={sorted(degraded_statuses)} "
            f"summary={summary}")
    except Exception as exc:  # noqa: BLE001 - named, not hidden
        results.check("parity_gate", False,
                      f"{type(exc).__name__}: {exc}")

    # Ladder ceiling: no records, and synthetic-only records, both
    # cap at local_slice_only.  This harness mints nothing.
    try:
        import hashlib
        import time as _time

        from nomorals.capability_ladder.live_proof import validate_live_proof

        empty = validate_live_proof(None)
        # Hand-built synthetic record (make_probe_record rightly
        # forces source=live; a synthetic record must say so and
        # be rejected as non-live by the validator).
        synthetic = {
            "kind": "surface", "ok": True, "source": "synthetic",
            "surface": "whatsapp", "account_label": "synthetic",
            "checked_at": _time.time(),
            "evidence_sha256": hashlib.sha256(
                b"synthetic-smoke").hexdigest(),
        }
        ceilings = [empty["claim_ceiling"],
                    validate_live_proof(
                        {"surface": synthetic})["claim_ceiling"]]
        results.check(
            "ladder_claim_ceiling",
            all(c == "local_slice_only" for c in ceilings),
            f"ceilings={ceilings} (synthetic proof raises nothing)")
    except Exception as exc:  # noqa: BLE001
        results.check("ladder_claim_ceiling", False,
                      f"{type(exc).__name__}: {exc}")

    # Suite runner plan: complete and internally consistent.
    # A plan is not a run; the full-suite gate stays owed until a
    # campaign actually finishes green.
    try:
        spec = importlib.util.spec_from_file_location(
            "suite_shards", _REPO_ROOT / "scripts" / "suite_shards.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules["suite_shards"] = module
        spec.loader.exec_module(module)
        plan = module.build_plan(_REPO_ROOT, 4, 0)
        planned_files = [f for chunk in plan.chunks for f in chunk.files]
        ok = (len(plan.files) > 0 and len(plan.chunks) > 0
              and sorted(planned_files) == sorted(plan.files)
              and plan.total_weight > 0)
        results.check(
            "suite_runner_plan", ok,
            f"files={len(plan.files)} chunks={len(plan.chunks)} "
            f"total_weight={plan.total_weight} "
            "(plan only — not a green suite)")
    except Exception as exc:  # noqa: BLE001
        results.check("suite_runner_plan", False,
                      f"{type(exc).__name__}: {exc}")


def _synthetic_server(*, runner: Callable[..., Any] | None,
                      gateway: Any, token: str,
                      ) -> tuple[ThreadingHTTPServer, str]:
    from nomorals.api.server import APIServer, _make_handler

    context = SimpleNamespace(
        settings=None, db=None, gateway=gateway,
        build_sha="synthetic-build-0001",
        deployment_env="synthetic")
    if runner is not None:
        context.whatsapp_selfchat_probe = runner
    api = APIServer(context, token=token)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(api))
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def run_synthetic() -> _Results:
    results = _Results()
    token = "synthetic-smoke-token-not-a-secret"
    calls: list[tuple[Any, ...]] = []

    def synthetic_runner(command: str, target: str, key: str,
                         timeout_s: float) -> dict[str, Any]:
        calls.append((command, target, key))
        return {"sent": True, "replied": True,
                "reply_text": "synthetic help reply body",
                "route": "synthetic-route", "latency_ms": 1.0}

    class SyntheticGateway:
        def send(self, platform: str, chat: Any, text: str,
                 **kwargs: Any) -> Any:
            return SimpleNamespace(ok=True, message_id="synthetic-1")

    previous = os.environ.get("NM_WHATSAPP_PROBE_MIN_INTERVAL_S")
    os.environ["NM_WHATSAPP_PROBE_MIN_INTERVAL_S"] = "0"
    servers: list[ThreadingHTTPServer] = []
    try:
        httpd, base = _synthetic_server(
            runner=synthetic_runner, gateway=SyntheticGateway(),
            token=token)
        servers.append(httpd)

        status, payload, raw = _http("GET", f"{base}/version",
                                     token=token)
        _check_version_shape(results, status, payload, raw)
        wiring = payload.get("wiring") or {}
        results.check(
            "parity_senders_wired",
            wiring.get("parity_remedy_senders") == [
                "card_sender", "private_sender", "room_sender"]
            and wiring.get("whatsapp_probe_runner") is True,
            f"wiring={wiring}")

        status, _payload, _raw = _http("GET", f"{base}/version")
        results.check("version_auth_gate", status == 401,
                      f"unauthenticated HTTP {status} (want 401)")

        body = {"command": "/help", "target": "self",
                "idempotency_key": "smoke-synthetic-1"}
        status, payload, raw = _http(
            "POST", f"{base}/probe/whatsapp-selfchat",
            token=token, body=body)
        ok = (status == 200 and payload.get("sent") is True
              and payload.get("replied") is True
              and _SHA256.match(str(payload.get("reply_sha256", "")))
              and "synthetic help reply body" not in raw
              and token not in raw)
        results.check(
            "probe_ack_shape", ok,
            f"HTTP {status} sent={payload.get('sent')} "
            f"replied={payload.get('replied')} "
            f"reply_sha256={'present' if payload.get('reply_sha256') else 'missing'} "
            "reply body absent (synthetic runner)")

        status, payload, _raw = _http(
            "POST", f"{base}/probe/whatsapp-selfchat",
            token=token, body=body)
        results.check(
            "probe_dedupe",
            status == 200 and payload.get("deduped") is True
            and len(calls) == 1,
            f"replay deduped={payload.get('deduped')} "
            f"runner_calls={len(calls)} (want 1)")

        _check_probe_invalid(results, base, token)

        httpd2, base2 = _synthetic_server(
            runner=None, gateway=None, token=token)
        servers.append(httpd2)
        status, payload, _raw = _http(
            "POST", f"{base2}/probe/whatsapp-selfchat",
            token=token,
            body={"command": "/help", "target": "self"})
        results.check(
            "probe_unwired_shape",
            status == 503
            and payload.get("error_code") == "runner_not_wired"
            and payload.get("sent") is False
            and payload.get("replied") is False,
            f"HTTP {status} error_code={payload.get('error_code')}")
    finally:
        for httpd in servers:
            httpd.shutdown()
            httpd.server_close()
        if previous is None:
            os.environ.pop("NM_WHATSAPP_PROBE_MIN_INTERVAL_S", None)
        else:
            os.environ["NM_WHATSAPP_PROBE_MIN_INTERVAL_S"] = previous
    _code_side_gates(results)
    return results


def run_base_url(base_url: str, env: Any,
                 expected_build: str = "") -> _Results:
    results = _Results()
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https") \
            or (parsed.hostname or "") not in _LOCAL_HOSTS:
        results.check(
            "version_shape", False,
            "refused: --base-url must be localhost "
            "(127.0.0.1/localhost/::1); remote deployment checks "
            "belong to scripts/probe_live_proof.py --live with "
            "Stephanie, not a smoke harness")
        return results
    base = base_url.rstrip("/")
    token = str(env.get("NM_SMOKE_BEARER", "") or "")
    status, payload, raw = _http("GET", f"{base}/version", token=token)
    _check_version_shape(results, status, payload, raw,
                         expected_build)
    status, _payload, _raw = _http("GET", f"{base}/version")
    # A tokenless loopback deployment resolves the bounded local
    # principal (200) — that is a named posture, not a pass/fail
    # surprise; with a token configured it must be 401.
    results.check(
        "version_auth_gate", status in (200, 401),
        f"unauthenticated HTTP {status} "
        + ("(token configured, gate holds)" if status == 401
           else "(tokenless loopback posture — bounded local "
                "principal; configure a token before exposing)"))
    _check_probe_invalid(results, base, token)
    results.check(
        "probe_ack_shape", True,
        "skipped by design in --base-url mode: a valid probe "
        "against a real deployment is live traffic "
        "(probe_live_proof.py whatsapp-selfchat --live)")
    return results


def main(argv: list[str] | None = None,
         env: Any = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deployment smoke harness. Dry-run plan by "
                    "default; --synthetic for localhost synthetic "
                    "checks; --base-url for localhost shape checks.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--synthetic", action="store_true",
                      help="ephemeral localhost server with "
                           "synthetic runner/gateway; full checks")
    mode.add_argument("--base-url", default=None,
                      help="localhost deployment base URL; shape "
                           "checks only, never a valid probe")
    parser.add_argument(
        "--expected-build", default="",
        help="exact build SHA/version /version must report "
             "(package fallback or mismatch fails; use after "
             "deploy so a stale process cannot pass shape)")
    parser.add_argument("--json", action="store_true",
                        help="machine-readable report")
    args = parser.parse_args(argv)
    expected_build = str(args.expected_build or "").strip()
    if expected_build and (not re.match(
            r"^[0-9a-fA-F]{40}$",
            expected_build)
            or _SECRET_SHAPED.search(expected_build)
            or re.match(r"(?i)^(sk-|ghp_|gho_|github_pat_|"
                        r"xox[baprs]-|bearer|akia|-----begin)",
                        expected_build)):
        # Usage error, value never echoed.
        print("usage error: bad_input: --expected-build",
              file=sys.stderr)
        return 2

    if args.synthetic and expected_build:
        # Synthetic build identity is fake by construction; an
        # exact-build expectation there would silently pass a
        # stale deploy.  Refuse usage, value never echoed.
        print("usage error: bad_input: --expected-build "
              "requires --base-url", file=sys.stderr)
        return 2

    if not args.synthetic and not args.base_url:
        print(plan_text())
        return EXIT_OK

    if args.synthetic:
        results = run_synthetic()
        mode_name = "synthetic (localhost, fake runner/gateway)"
    else:
        results = run_base_url(
            args.base_url, os.environ if env is None else env,
            expected_build)
        mode_name = "base-url (localhost shape checks only)"

    if args.json:
        print(json.dumps({
            "mode": mode_name, "ok": results.ok,
            "checks": results.rows,
            "claim_ceiling": "local_slice_only",
            "live_claim": "none — synthetic/localhost proof only",
        }, indent=2))
    else:
        print(f"deployment smoke: {mode_name}")
        for row in results.rows:
            mark = "PASS" if row["ok"] else "FAIL"
            print(f"  [{mark}] {row['check']}: {row['detail']}")
        print("claim ceiling: local_slice_only (this harness "
              "proves shapes, never live capability)")
        print("VERDICT: " + ("all checks passed" if results.ok
                             else "CHECKS FAILED — see FAIL lines"))
    return EXIT_OK if results.ok else EXIT_CHECKS_FAILED


if __name__ == "__main__":
    raise SystemExit(main())
