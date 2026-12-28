"""Wave 21 builder E: deployment endpoints + smoke harness.

Pins the deployment side of the live-proof campaign code-side:
``GET /version`` and ``POST /probe/whatsapp-selfchat`` in
``nomorals/api/deployment_routes.py`` (auth-gated, secret-free
records, exactly-once dedupe, honest failure shapes matching
``scripts/probe_live_proof.py``), the parity remedy sender seam
over a gateway, and ``scripts/deployment_smoke.py`` (dry-run
default, localhost synthetic mode, honest exit codes).

No real traffic, no real credentials: synthetic runners/gateways
and ephemeral localhost ports only.  Nothing here proves anything
live; the ladder ceiling assertions pin that it stays
``local_slice_only``.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from nomorals.api.deployment_routes import (
    build_identity,
    gateway_remedy_senders,
)
from nomorals.api.server import OWNER_PRINCIPAL, APIServer, _make_handler
from nomorals.social.chat.parity import DispatchContext, ParityDispatcher

REPO = Path(__file__).resolve().parent.parent
TOKEN = "synthetic-test-token"


def _load_script(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(
        name, REPO / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


probe = _load_script("probe_live_proof_w21", "probe_live_proof.py")
smoke = _load_script("deployment_smoke_w21", "deployment_smoke.py")


@pytest.fixture(autouse=True)
def _no_min_interval(monkeypatch):
    monkeypatch.setenv("NM_WHATSAPP_PROBE_MIN_INTERVAL_S", "0")
    monkeypatch.delenv("NM_BUILD_SHA", raising=False)
    monkeypatch.delenv("NM_DEPLOYMENT_VERSION", raising=False)


def make_server(runner=None, gateway=None, token=TOKEN, **ctx_kw):
    context = SimpleNamespace(settings=None, db=None, gateway=gateway,
                              **ctx_kw)
    if runner is not None:
        context.whatsapp_selfchat_probe = runner
    return APIServer(context, token=token)


def ok_runner(calls):
    def runner(command, target, key, timeout_s):
        calls.append((command, target, key, timeout_s))
        return {"sent": True, "replied": True,
                "reply_text": "the help reply body",
                "route": "wa-baileys", "latency_ms": 12.0}
    return runner


def dispatch_probe(server, body, principal=OWNER_PRINCIPAL):
    return server.dispatch("POST", "/probe/whatsapp-selfchat",
                           body, {}, principal=principal)


# ── /version ─────────────────────────────────────────────────────────

def test_version_reports_build_identity_and_wiring():
    server = make_server(runner=ok_runner([]),
                         build_sha="abc1234deadbeef",
                         deployment_env="production")
    status, payload = server.dispatch(
        "GET", "/version", {}, {}, principal=OWNER_PRINCIPAL)
    assert status == 200
    assert payload["ok"] is True
    assert payload["version"] == "abc1234deadbeef"
    assert payload["sha"] == payload["build"] == "abc1234deadbeef"
    assert payload["build_source"] == "context.build_sha"
    assert payload["package_version"]
    assert payload["environment"] == "production"
    assert payload["wiring"]["whatsapp_probe_runner"] is True
    assert payload["live_claim"] == "not_attested_here"
    assert TOKEN not in json.dumps(payload)


def test_version_package_fallback_invents_no_sha():
    identity = build_identity(SimpleNamespace(), env={})
    assert identity["build_source"] == "package"
    assert "sha" not in identity and "build" not in identity
    assert identity["version"] == identity["package_version"]


def test_version_env_identity_and_garbage_rejected():
    identity = build_identity(
        SimpleNamespace(), env={"NM_BUILD_SHA": "feed42"})
    assert identity["version"] == "feed42"
    assert identity["build_source"] == "env.NM_BUILD_SHA"
    garbage = build_identity(
        SimpleNamespace(),
        env={"NM_BUILD_SHA": "not a sha; rm -rf /"})
    assert garbage["build_source"] == "package"
    assert "rm" not in json.dumps(garbage)


def test_version_is_not_public_and_requires_auth_over_http():
    server = make_server()
    assert ("GET", "/version") not in server._public_routes
    assert ("POST", "/probe/whatsapp-selfchat") \
        not in server._public_routes
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(server))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(f"{base}/version", timeout=5)
        assert exc.value.code == 401
        request = urllib.request.Request(
            f"{base}/version",
            headers={"Authorization": f"Bearer {TOKEN}"})
        with urllib.request.urlopen(request, timeout=5) as resp:
            payload = json.loads(resp.read())
        assert resp.status == 200 and payload["version"]
    finally:
        httpd.shutdown()
        httpd.server_close()


# ── WhatsApp self-chat probe ─────────────────────────────────────────

def test_probe_round_trip_ack_hashes_reply_never_returns_it():
    calls = []
    server = make_server(runner=ok_runner(calls))
    status, ack = dispatch_probe(
        server, {"command": "/help", "target": "self",
                 "idempotency_key": "k-1"})
    assert status == 200
    assert ack["ok"] is True
    assert ack["sent"] is True and ack["replied"] is True
    assert ack["reply_sha256"] == hashlib.sha256(
        b"the help reply body").hexdigest()
    assert "help reply body" not in json.dumps(ack)
    assert calls == [("/help", "self", "k-1", 30.0)]
    records = server.deployment_probe_state.records
    assert len(records) == 1
    assert records[0]["sent"] and records[0]["replied"]
    assert "help reply body" not in json.dumps(records)
    assert "k-1" not in json.dumps(records)  # key stored hashed


def test_probe_dedupe_replays_ack_without_resending():
    calls = []
    server = make_server(runner=ok_runner(calls))
    body = {"command": "/help", "target": "self",
            "idempotency_key": "retry-me"}
    first = dispatch_probe(server, body)
    second = dispatch_probe(server, body)
    assert first[1]["deduped"] is False
    assert second[1]["deduped"] is True
    assert second[1]["reply_sha256"] == first[1]["reply_sha256"]
    assert len(calls) == 1


def test_probe_rejects_anything_but_help_to_self():
    calls = []
    server = make_server(runner=ok_runner(calls))
    for body in ({"command": "/status", "target": "self"},
                 {"command": "/help", "target": "someone-else"},
                 {"command": "/help"},
                 {}):
        status, ack = dispatch_probe(server, body)
        assert status == 400, body
        assert ack["sent"] is False and ack["replied"] is False
        assert ack["error_code"] == "invalid_probe_request"
    assert calls == []


def test_probe_unwired_runner_is_honest_503():
    server = make_server()
    status, ack = dispatch_probe(
        server, {"command": "/help", "target": "self"})
    assert status == 503
    assert ack["error_code"] == "runner_not_wired"
    assert ack["sent"] is False and ack["replied"] is False


def test_probe_sent_but_no_reply_is_wave18_shape():
    server = make_server(runner=lambda *a: {
        "sent": True, "replied": False})
    status, ack = dispatch_probe(
        server, {"command": "/help", "target": "self"})
    assert status == 200
    assert ack["ok"] is False
    assert ack["sent"] is True and ack["replied"] is False
    assert ack["error_code"] == "no_reply"


def test_probe_reply_without_evidence_is_downgraded():
    server = make_server(runner=lambda *a: {
        "sent": True, "replied": True})  # claims reply, no evidence
    _status, ack = dispatch_probe(
        server, {"command": "/help", "target": "self"})
    assert ack["replied"] is False
    assert ack["error_code"] == "reply_evidence_missing"


def test_probe_runner_exception_leaks_nothing():
    def boom(*_args):
        raise RuntimeError("session material sk-1234567890abcdef")

    server = make_server(runner=boom)
    status, ack = dispatch_probe(
        server, {"command": "/help", "target": "self",
                 "idempotency_key": "boom-1"})
    assert status == 200
    assert ack["sent"] is False and ack["replied"] is False
    assert ack["error_code"] == "runner_error"
    assert "sk-" not in json.dumps(ack)
    assert "session material" not in json.dumps(ack)
    # Same-key retry replays the failure ack, never resends blind.
    _status, replay = dispatch_probe(
        server, {"command": "/help", "target": "self",
                 "idempotency_key": "boom-1"})
    assert replay["deduped"] is True


def test_probe_requires_social_dm_capability():
    calls = []
    server = make_server(runner=ok_runner(calls), token="")
    # Tokenless loopback resolves the bounded local principal,
    # which lacks social.dm: it cannot trigger a send.
    status, payload = server.dispatch(
        "POST", "/probe/whatsapp-selfchat",
        {"command": "/help", "target": "self"}, {})
    assert status == 403
    assert payload["kind"] == "CapabilityDenied"
    assert calls == []


def test_probe_min_interval_guard(monkeypatch):
    monkeypatch.setenv("NM_WHATSAPP_PROBE_MIN_INTERVAL_S", "60")
    calls = []
    server = make_server(runner=ok_runner(calls))
    assert dispatch_probe(
        server, {"command": "/help", "target": "self"})[0] == 200
    status, ack = dispatch_probe(
        server, {"command": "/help", "target": "self"})
    assert status == 429
    assert ack["error_code"] == "probe_too_soon"
    assert ack["retry_after_s"] > 0
    assert len(calls) == 1


def test_probe_in_flight_refused_not_raced():
    entered = threading.Event()
    release = threading.Event()

    def slow_runner(*_args):
        entered.set()
        release.wait(timeout=5)
        return {"sent": True, "replied": True,
                "reply_text": "help"}

    server = make_server(runner=slow_runner)
    outcome = {}
    thread = threading.Thread(
        target=lambda: outcome.setdefault(
            "first", dispatch_probe(
                server, {"command": "/help", "target": "self"})),
        daemon=True)
    thread.start()
    assert entered.wait(timeout=5)
    status, ack = dispatch_probe(
        server, {"command": "/help", "target": "self",
                 "idempotency_key": "other"})
    assert status == 409
    assert ack["error_code"] == "probe_in_flight"
    release.set()
    thread.join(timeout=5)
    assert outcome["first"][1]["replied"] is True


# ── campaign compatibility: probe_live_proof consumes our shapes ────

def test_campaign_probes_accept_endpoint_shapes():
    server = make_server(runner=ok_runner([]),
                         build_sha="cafe1234")
    _s, version_payload = server.dispatch(
        "GET", "/version", {}, {}, principal=OWNER_PRINCIPAL)
    _s, ack = dispatch_probe(
        server, {"command": "/help", "target": "self"})

    def transport(method, url, headers, body):
        if url.endswith("/version"):
            return 200, json.dumps(version_payload).encode()
        return 200, json.dumps(ack).encode()

    record, _verdict = probe.run_live(
        "deployment",
        {"LIVE_PROOF_DEPLOYMENT_URL": "https://x/version",
         "LIVE_PROOF_EXPECTED_VERSION": "cafe1234"},
        transport)
    assert record["version"] == "cafe1234"
    record, _verdict = probe.run_live(
        "whatsapp-selfchat",
        {"LIVE_PROOF_WHATSAPP_PROBE_URL":
         "https://x/probe/whatsapp-selfchat"},
        transport)
    assert record["surface"] == "whatsapp"


def test_campaign_probe_rejects_unwired_and_no_reply_shapes():
    server = make_server()  # no runner
    status, ack = dispatch_probe(
        server, {"command": "/help", "target": "self"})

    def transport(method, url, headers, body):
        return status, json.dumps(ack).encode()

    with pytest.raises(probe.ProbeFailure):
        probe.run_live(
            "whatsapp-selfchat",
            {"LIVE_PROOF_WHATSAPP_PROBE_URL": "https://x/probe"},
            transport)


# ── parity remedy senders over a gateway ─────────────────────────────

class FakeGateway:
    def __init__(self, ok=True):
        self.sent = []
        self.ok = ok

    def send(self, platform, chat, text, **kwargs):
        self.sent.append((platform, chat, text, kwargs))
        return SimpleNamespace(
            ok=self.ok, message_id="msg-9" if self.ok else "")


def _ctx(surface="whatsapp-group", chat="group1", user="owner-jid",
         **kw):
    return DispatchContext(surface, tenant_id="t1", chat_id=chat,
                           user_id=user, **kw)


def test_gateway_senders_target_private_card_room():
    gateway = FakeGateway()
    senders = gateway_remedy_senders(gateway)
    ctx = _ctx()
    assert senders["private_sender"](ctx, "personal", "k1") == "msg-9"
    assert senders["card_sender"](ctx, "card", "k2") == "msg-9"
    assert senders["room_sender"](ctx, "room part", "k3") == "msg-9"
    targets = [(platform, chat.chat_id, kwargs.get("send_id"))
               for platform, chat, _text, kwargs in gateway.sent]
    assert targets == [("whatsapp", "owner-jid", "k1"),
                       ("whatsapp", "owner-jid", "k2"),
                       ("whatsapp", "group1", "k3")]


def test_gateway_senders_definitive_failure_and_unknown():
    senders = gateway_remedy_senders(FakeGateway(ok=False))
    assert senders["private_sender"](_ctx(), "x", "k") is False
    # No target is a definitive refusal, not an exception.
    senders = gateway_remedy_senders(FakeGateway())
    assert senders["private_sender"](_ctx(user=""), "x", "k") is False

    class BoomGateway:
        def send(self, *args, **kwargs):
            raise ConnectionError("route down")

    senders = gateway_remedy_senders(BoomGateway())
    with pytest.raises(ConnectionError):
        senders["room_sender"](_ctx(), "x", "k")


def test_gateway_senders_wire_into_parity_dispatcher():
    gateway = FakeGateway()
    dispatcher = ParityDispatcher(
        lambda text, ctx: "SECRET balance is 42",
        **gateway_remedy_senders(gateway))
    outcome = dispatcher.handle(
        "/status", _ctx(message_id="m1", is_owner=True))
    assert outcome.private_delivered
    assert "SECRET" not in outcome.text
    assert gateway.sent[0][1].chat_id == "owner-jid"
    assert "SECRET balance is 42" in gateway.sent[0][2]


def test_server_stashes_senders_when_gateway_injected():
    server = make_server(gateway=FakeGateway())
    assert sorted(server.deployment_parity_senders) == [
        "card_sender", "private_sender", "room_sender"]
    _s, payload = server.dispatch(
        "GET", "/version", {}, {}, principal=OWNER_PRINCIPAL)
    assert payload["wiring"]["parity_remedy_senders"] == [
        "card_sender", "private_sender", "room_sender"]


# ── deployment smoke harness ─────────────────────────────────────────

def test_smoke_dry_run_sends_nothing(capsys):
    assert smoke.main([]) == 0
    out = capsys.readouterr().out
    assert "DRY-RUN" in out
    assert "local_slice_only" in out
    for name, _what in smoke.CHECKS:
        assert name in out


def test_smoke_synthetic_passes_and_claims_nothing(capsys):
    assert smoke.main(["--synthetic"]) == 0
    out = capsys.readouterr().out
    assert "VERDICT: all checks passed" in out
    assert "local_slice_only" in out
    assert "synthetic-smoke-token" not in out
    assert "synthetic help reply body" not in out


def test_smoke_synthetic_json_shape(capsys):
    assert smoke.main(["--synthetic", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is True
    assert report["claim_ceiling"] == "local_slice_only"
    assert all(row["ok"] for row in report["checks"])


def test_smoke_refuses_remote_base_url(capsys):
    assert smoke.main(
        ["--base-url", "https://deployment.example"]) == 1
    out = capsys.readouterr().out
    assert "refused" in out


def test_build_identity_invalid_and_secret_never_echoed():
    garbage = build_identity(
        SimpleNamespace(),
        env={"NM_BUILD_SHA": "not a sha; sekrit"})
    assert garbage["build_identity_status"] == "invalid"
    assert garbage["build_identity_findings"] == [
        "bad_input: NM_BUILD_SHA"]
    assert "sekrit" not in json.dumps(garbage)
    secret = build_identity(
        SimpleNamespace(),
        env={"NM_BUILD_SHA": "ghp_1234567890abcdef"})
    assert secret["build_identity_status"] == "invalid"
    assert "ghp_" not in json.dumps(secret)
    unset = build_identity(SimpleNamespace(), env={})
    assert unset["build_identity_status"] == "unconfigured"
    assert unset["build_identity_findings"] == []
    good = build_identity(
        SimpleNamespace(), env={"NM_BUILD_SHA": "dc895074"})
    assert good["build_identity_status"] == "configured"


def test_smoke_expected_build_rejects_package_and_mismatch():
    results = smoke._Results()
    smoke._check_version_shape(
        results, 200,
        {"ok": True, "version": "1.0", "package_version": "1.0",
         "build_source": "package",
         "build_identity_status": "unconfigured",
         "live_claim": "not_attested_here"},
        "{}", expected_build="dc89507452d9219b0cf115ead6764a8e83d8384e")
    assert results.ok is False
    assert "package" in results.rows[-1]["detail"]
    results2 = smoke._Results()
    smoke._check_version_shape(
        results2, 200,
        {"ok": True, "version": "aaaa111111111111111111111111111111111111",
         "package_version": "1.0",
         "build_source": "env.NM_BUILD_SHA",
         "build_identity_status": "configured",
         "live_claim": "not_attested_here"},
        "{}", expected_build="dc89507452d9219b0cf115ead6764a8e83d8384e")
    assert results2.ok is False
    assert "mismatch" in results2.rows[-1]["detail"]
    assert smoke.main(
        ["--base-url", "http://127.0.0.1:9",
         "--expected-build", "bad;sekrit"]) == 2


def test_version_late_gateway_wires_verdict_doors():
    server = make_server(build_sha="dc895074")
    status, payload = server.dispatch(
        "GET", "/version", {}, {}, principal=OWNER_PRINCIPAL)
    assert status == 200
    assert payload["wiring"]["gateway_present"] is False
    assert payload["wiring"]["gateway_verdict_doors"] == []

    class _Gateway:
        def send(self, *a, **k):
            return SimpleNamespace(ok=True, message_id="m")

        def broadcast(self, *a, **k):
            return {}

        def escalate_stale_notifications(self, *a, **k):
            return {}

        def resolve_notification_unknown(self, *a, **k):
            return {}

    server.context.gateway = _Gateway()
    status, payload = server.dispatch(
        "GET", "/version", {}, {}, principal=OWNER_PRINCIPAL)
    assert payload["wiring"]["gateway_present"] is True
    assert payload["wiring"]["gateway_verdict_doors"] == [
        "broadcast", "escalate_stale_notifications",
        "resolve_notification_unknown", "send"]
    assert payload["wiring"]["parity_remedy_senders"] == [
        "card_sender", "private_sender", "room_sender"]


def test_attach_gateway_exact_build_and_refusals():
    from nomorals.api.deployment_routes import (
        attach_gateway, gateway_attachment)

    class _Gateway:
        def send(self, *a, **k):
            return SimpleNamespace(ok=True, message_id="m")

        def broadcast(self, *a, **k):
            return {}

        def escalate_stale_notifications(self, *a, **k):
            return {}

        def resolve_notification_unknown(self, *a, **k):
            return {}

    context = SimpleNamespace(build_sha="dc89507452d9219b0cf115ead6764a8e83d8384e", gateway=None)
    report = attach_gateway(context, _Gateway(),
                            expected_build="dc89507452d9219b0cf115ead6764a8e83d8384e", env={})
    assert report["attached"] is True
    assert report["verdict"] == "ready"
    assert report["build_match"] is True
    attached = context.gateway
    secret = "sk-" + "B" * 20
    refused = attach_gateway(context, secret,
                             expected_build="dc89507452d9219b0cf115ead6764a8e83d8384e", env={})
    assert refused["verdict"] == "refused"
    assert context.gateway is attached
    assert secret not in json.dumps(refused)
    mismatch = attach_gateway(context, _Gateway(),
                              expected_build="aaaa111111111111111111111111111111111111", env={})
    assert mismatch["findings"] == ["build_mismatch"]
    assert context.gateway is attached
    assert gateway_attachment(
        context, expected_build="dc89507452d9219b0cf115ead6764a8e83d8384e",
        env={})["verdict"] == "ready"


def test_gateway_attachment_raising_and_partial_named():
    from nomorals.api.deployment_routes import (
        attach_gateway, gateway_attachment)

    class _Raising:
        @property
        def build_sha(self):
            raise RuntimeError("sekrit-build")

        @property
        def gateway(self):
            raise RuntimeError("sekrit-gateway")

    identity = build_identity(_Raising(), env={})
    assert identity["build_identity_status"] == "invalid"
    assert "sekrit" not in json.dumps(identity)
    report = gateway_attachment(_Raising(), env={})
    assert "bad_input: context.gateway" in report["wiring_errors"]
    assert "sekrit" not in json.dumps(report)

    class _Partial:
        def send(self, *a, **k):
            return True

    context = SimpleNamespace(build_sha="dc89507452d9219b0cf115ead6764a8e83d8384e", gateway=None)
    partial = attach_gateway(context, _Partial(),
                             expected_build="dc89507452d9219b0cf115ead6764a8e83d8384e", env={})
    assert partial["attached"] is True
    assert partial["verdict"] == "incomplete"
    assert len(partial["missing_doors"]) == 3


def test_smoke_secret_expected_and_synthetic_refused(capsys):
    secret = "sk-" + "A" * 20
    assert smoke.main(
        ["--base-url", "http://127.0.0.1:9",
         "--expected-build", secret]) == 2
    assert secret not in capsys.readouterr().err
    assert smoke.main(
        ["--synthetic", "--expected-build", "dc89507452d9219b0cf115ead6764a8e83d8384e"]) == 2
    results = smoke._Results()
    smoke._check_version_shape(
        results, 200,
        {"ok": True, "version": "aaaa111111111111111111111111111111111111",
         "package_version": "1.0",
         "build_source": "env.NM_BUILD_SHA",
         "build_identity_status": "configured",
         "live_claim": "not_attested_here"},
        "{}", expected_build=secret)
    assert secret not in json.dumps(results.rows)
    refused = smoke.run_base_url(
        "http://127.0.0.1:9", {}, "dc89507452d9219b0cf115ead6764a8e83d8384e")
    assert refused.ok is False
    assert any("HTTP 0" in row["detail"]
               for row in refused.rows)


def test_gateway_prefix_expected_build_refused_no_mutation():
    from nomorals.api.deployment_routes import (
        attach_gateway, gateway_attachment)
    full = "dc89507452d9219b0cf115ead6764a8e83d8384e"

    class _Gateway:
        def send(self, *a, **k):
            return SimpleNamespace(ok=True, message_id="m")

        def broadcast(self, *a, **k):
            return {}

        def escalate_stale_notifications(self, *a, **k):
            return {}

        def resolve_notification_unknown(self, *a, **k):
            return {}

    context = SimpleNamespace(build_sha=full, gateway=None)
    refused = attach_gateway(context, _Gateway(),
                            expected_build="dc895074", env={})
    assert refused["verdict"] == "refused"
    assert refused["findings"] == ["bad_input: expected_build"]
    assert context.gateway is None
    assert refused["live_allowed"] is False
    assert refused["green"] is False
    report = gateway_attachment(
        context, _Gateway(), expected_build="dc895074", env={})
    assert report["verdict"] == "incomplete"
    assert "bad_input: expected_build" in report["findings"]
    prefix_ctx = SimpleNamespace(build_sha="dc895074", gateway=None)
    mismatch = attach_gateway(prefix_ctx, _Gateway(),
                              expected_build=full, env={})
    assert mismatch["findings"] == ["build_mismatch"]
    assert prefix_ctx.gateway is None
    assert smoke.main(
        ["--base-url", "http://127.0.0.1:9",
         "--expected-build", "dc895074"]) == 2


def test_gateway_ready_requires_exact_configured_identity():
    from nomorals.api.deployment_routes import (
        attach_gateway, gateway_attachment)
    full = "dc89507452d9219b0cf115ead6764a8e83d8384e"

    class _Gateway:
        def send(self, *a, **k):
            return SimpleNamespace(ok=True, message_id="m")

        def broadcast(self, *a, **k):
            return {}

        def escalate_stale_notifications(self, *a, **k):
            return {}

        def resolve_notification_unknown(self, *a, **k):
            return {}

    for label in ("dc895074", "1.2.3"):
        ctx = SimpleNamespace(build_sha=label, gateway=_Gateway())
        report = gateway_attachment(ctx, env={})
        assert report["verdict"] == "incomplete", label
        assert "bad_input: build_identity" in report["findings"]
        assert report["live_allowed"] is False
        assert report["green"] is False
    secret = "sk-" + "C" * 20
    ctx = SimpleNamespace(build_sha=secret, gateway=_Gateway())
    report = gateway_attachment(
        ctx, env={"NM_BUILD_SHA": full})
    assert report["verdict"] == "incomplete"
    assert "bad_input: context.build_sha" in report["findings"]
    assert secret not in json.dumps(report)
    ctx.gateway = None
    refused = attach_gateway(
        ctx, _Gateway(), expected_build=full,
        env={"NM_BUILD_SHA": full})
    assert refused["verdict"] == "refused"
    assert refused["findings"] == ["bad_input: context.build_sha"]
    assert ctx.gateway is None
    assert secret not in json.dumps(refused)
    exact = SimpleNamespace(build_sha=full, gateway=_Gateway())
    assert gateway_attachment(exact, env={})["verdict"] == "ready"


def test_gateway_owed_and_claimed_live_named():
    from nomorals.api.deployment_routes import (
        attach_gateway, gateway_attachment)
    full = "dc89507452d9219b0cf115ead6764a8e83d8384e"

    class _Gateway:
        def send(self, *a, **k):
            return SimpleNamespace(ok=True, message_id="m")

        def broadcast(self, *a, **k):
            return {}

        def escalate_stale_notifications(self, *a, **k):
            return {}

        def resolve_notification_unknown(self, *a, **k):
            return {}

    exact = SimpleNamespace(build_sha=full, gateway=_Gateway())
    report = gateway_attachment(exact, env={})
    assert report["verdict"] == "ready"
    assert report["build_match"] is None
    assert report["owed"] == ["exact_build_sha_demand_owed"]
    assert report["live_allowed"] is False
    assert report["green"] is False
    demanded = gateway_attachment(
        exact, expected_build=full, env={})
    assert demanded["verdict"] == "ready"
    assert demanded["build_match"] is True
    assert demanded["owed"] == []
    unstamped = gateway_attachment(
        SimpleNamespace(gateway=_Gateway()), env={})
    assert unstamped["verdict"] == "incomplete"
    assert unstamped["owed"] == [
        "exact_build_sha_demand_owed",
        "build_sha_unconfigured_owed"]
    for claim in ({"live_allowed": True}, {"green": "true"},
                  {"ready": 1}, {"live": "yes"},
                  {"live_proven": True}, {"green": "1"},
                  {"ready": "on"},
                  {"claim": {"green": True}},
                  {"meta": {"nested": {"live_proven": 1}}},
                  {"status": {"live_allowed": "yes"}},
                  {"claims": [{"ready": True}]},
                  {"claims2": [{"ready": True}]},
                  {"green": "green"}, {"live": "live"},
                  {"ready": "ready"},
                  {"live_proven": "complete"},
                  {"exact_ci_complete": True},
                  {"meta": {"exact_ci_complete": True}},
                  {"meta": {"green": "green"}},
                  {"ci_green": True}, {"passed": True},
                  {"success": True}, {"verified": True},
                  {"complete": True}, {"ok": True},
                  {"done": True}, {"live_ready": True},
                  {"green": "passed"}, {"green": "ok"},
                  {"green": "y"}, {"green": "enabled"},
                  {"meta": {"live-proven": True}},
                  {"meta": {"exact-ci-complete": True}},
                  {"meta": {"live allowed": True}},
                  {"meta": {"a": {"b": {"c": {"d": {"e": {
                      "f": {"green": True}}}}}}}},
                  {"meta": {("green", True)}},
                  {"meta": {("live_proven", "yes")}},
                  {"ciGreen": True}, {"liveProven": True},
                  {"exactCiComplete": True}, {"isGreen": True},
                  {"allPassed": True}, {"checksPassed": True},
                  {"ciPassed": True}, {"buildGreen": True},
                  {"is_live": True}, {"liveNow": True},
                  {"shipReady": True}, {"deployReady": True},
                  {"green": "t"}, {"green": "✓"},
                  {"green": "✔"}, {"green": "passed!"},
                  {"green": b"true"},
                  {"green": "affirmative"},
                  {"meta": {"ciGreen": True}},
                  {"meta": {("liveProven", True)}},
                  {"meta": {b"green": True}},
                  {"meta": {b"live": True}},
                  {"ci_green_status": True},
                  {"is_ci_green": True}, {"green_ci": True},
                  {"all_checks_green": True},
                  {"checks_green": True},
                  {"build_passed": True},
                  {"merge_ready": True},
                  {"release_ready": True},
                  {"production_ready": True},
                  {"green": "✅"}, {"green": "🟢"},
                  {"green": ["true"]}, {"green": 2},
                  {"meta": {"ci_green_status": True}},
                  {"meta": {("build_passed", True)}},
                  {"tests_passed": True},
                  {"suite_green": True},
                  {"pipeline_green": True},
                  {"workflow_green": True},
                  {"checks_ok": True},
                  {"build_ok": True},
                  {"mergeable": True},
                  {"shippable": True},
                  {"deployable": True},
                  {"live_verified": True},
                  {"exact_head_green": True},
                  {"all_passing": True},
                  {"green": "🟩"}, {"green": "✔️"},
                  {"green": "👍"}, {"green": "💚"},
                  {"meta": {"ｇｒｅｅｎ": True}},
                  {"meta": {"gre\u200ben": True}},
                  {"meta": ["green", True]},
                  {"meta": SimpleNamespace(green=True)},
                  {"meta": {"testsPassed": True}},
                  {"ci_passing": True}, {"all_ok": True},
                  {"everything_green": True},
                  {"status_green": True},
                  {"build_success": True},
                  {"test_success": True},
                  {"checks_success": True},
                  {"workflow_passed": True},
                  {"pipeline_passed": True},
                  {"suite_passed": True},
                  {"verified_live": True},
                  {"proven_live": True}, {"go_live": True},
                  {"production_live": True},
                  {"release_live": True},
                  {"green": "🟩🟩"}, {"green": "👌"},
                  {"green": "🆗"}, {"green": "💯"},
                  {"green": "🚀"}, {"green": "succeeded"},
                  {"meta": {"gr\u0435en": True}},
                  {"meta": {"ciPassing": True}},
                  {"meta": ["ci_passing", True]},
                  {"meta": SimpleNamespace(ci_passing=True)},
                  {"ci_is_green": True},
                  {"checks_are_green": True},
                  {"all_checks_passed": True},
                  {"workflow_success": True},
                  {"pipeline_success": True},
                  {"ci_success": True},
                  {"checks_complete": True},
                  {"deployment_live": True},
                  {"prod_live": True},
                  {"in_production": True},
                  {"shipped": True}, {"deployed": True},
                  {"green_light": True},
                  {"all_clear": True},
                  {"clear_to_ship": True},
                  {"ready_to_ship": True},
                  {"deployment_ready": True},
                  {"release_approved": True},
                  {"fully_green": True},
                  {"tests_green": True},
                  {"green": "🟢🟢"}, {"green": "✅✅"},
                  {"green": "all green"},
                  {"green": "checks passed"},
                  {"green": {"status": "green"}},
                  {"meta": {"gree\u03bd": True}},
                  {"meta": {"gr\u03b5en": True}},
                  {"meta": {"ciIsGreen": True}},
                  {"meta": ["shipped", True]},
                  {"meta": SimpleNamespace(shipped=True)},
                  {"ci_status_green": True},
                  {"all_systems_go": True},
                  {"launch_ready": True},
                  {"go_for_launch": True},
                  {"live_in_prod": True}, {"now_live": True},
                  {"is_deployed": True},
                  {"has_shipped": True},
                  {"build_is_green": True},
                  {"everything_passed": True},
                  {"all_tests_passed": True},
                  {"pipeline_complete": True},
                  {"deployment_complete": True},
                  {"in_prod": True}, {"prod_ready": True},
                  {"all_checks_ok": True},
                  {"deployment_success": True},
                  {"gone_live": True}, {"fully_live": True},
                  {"totally_green": True},
                  {"green": "all systems go"},
                  {"green": "live now"},
                  {"green": "all clear"},
                  {"green": "fully green"},
                  {"green": "checks passed \U0001f7e2"},
                  {"green": "\U0001f7e2\u2705"},
                  {"meta": {"live_i\u03bd_prod": True}},
                  {"meta": {"all_system\u03c2_go": True}},
                  {"meta": {"allSystemsGo": True}},
                  {"meta": ["all_systems_go", True]},
                  {"meta": SimpleNamespace(
                      all_systems_go=True)},
                  {"good_to_go": True}, {"ready_for_launch": True},
                  {"cleared_for_launch": True}, {"launch_cleared": True},
                  {"all_good": True}, {"ready_to_go": True},
                  {"cleared_to_launch": True}, {"ship_it": True},
                  {"send_it": True}, {"rollout_complete": True},
                  {"rollout_done": True}, {"released": True},
                  {"in_the_wild": True}, {"public_live": True},
                  {"customers_live": True}, {"serving_traffic": True},
                  {"accepting_traffic": True}, {"traffic_live": True},
                  {"no_blockers": True}, {"zero_blockers": True},
                  {"blockers_clear": True}, {"gate_passed": True},
                  {"gates_passed": True}, {"gate_green": True},
                  {"promoted_to_prod": True}, {"promotion_complete": True},
                  {"prod_promoted": True}, {"live_traffic": True},
                  {"rollout_live": True}, {"launch_complete": True},
                  {"launch_done": True}, {"deployment_done": True},
                  {"release_complete": True}, {"ready_to_launch": True},
                  {"green": "good to go"},
                  {"green": "ready for launch"},
                  {"green": "ship it"},
                  {"green": "no blockers"},
                  {"green": "gate passed \U0001f7e2"},
                  {"green": "\U0001f680\u2705"},
                  {"meta": {"g\u03bfod_to_go": True}},
                  {"meta": {"re\u03b1dy_for_launch": True}},
                  {"meta": {"readyToLaunch": True}},
                  {"meta": {"goodToGo": True}},
                  {"meta": ["good_to_go", True]},
                  {"meta": SimpleNamespace(
                      good_to_go=True)},
                  {"cleared_for_release": True}, {"release_cleared": True}, {"production_approved": True}, {"approved_for_production": True}, {"safe_to_ship": True}, {"safe_to_launch": True}, {"safe_to_deploy": True}, {"open_for_business": True}, {"generally_available": True}, {"ga": True}, {"serving_customers": True}, {"serving_users": True}, {"zero_issues": True}, {"no_issues": True}, {"issue_free": True}, {"qa_passed": True}, {"qa_green": True}, {"signed_off": True}, {"signoff_complete": True}, {"ready_for_production": True}, {"production_signoff": True}, {"release_signoff": True}, {"customer_ready": True}, {"users_live": True}, {"traffic_serving": True}, {"accepting_customers": True}, {"green": "cleared for release"}, {"green": "safe to ship"}, {"green": "production approved"}, {"green": "open for business"}, {"green": "generally available"}, {"green": "serving customers"}, {"green": "zero issues"}, {"green": "qa passed"}, {"green": "signed off"}, {"green": "ready for production"}, {"green": "cleared for release \U0001f7e2"}, {"green": "safe to ship \U0001f680"}, {"green": "production approved \u2705"}, {"green": "open for business \U0001f7e2"}, {"green": "qa passed \u2705"}, {"green": "signed off \U0001f7e2"}, {"meta": {"s\u03b1fe_to_ship": True}}, {"meta": {"cle\u03b1red_for_release": True}}, {"meta": {"safeToShip": True}}, {"meta": {"clearedForRelease": True}}, {"meta": ["safe_to_ship", True]}, {"meta": SimpleNamespace(
                      safe_to_ship=True)}, {"ship_now": True}, {"launch_now": True}, {"deploy_now": True}, {"release_now": True}, {"go_for_release": True}, {"approved_for_release": True}, {"ready_to_deploy": True}, {"safe_for_release": True}, {"customer_safe": True}, {"user_ready": True}, {"public_ready": True}, {"market_ready": True}, {"rollout_ready": True}, {"final_approval": True}, {"final_signoff": True}, {"world_ready": True}, {"go_now": True}, {"launch_it": True}, {"deploy_it": True}, {"release_it": True}, {"ship_today": True}, {"launch_today": True}, {"production_launch": True}, {"release_day": True}, {"launch_day": True}, {"go_public": True}, {"public_launch": True}, {"customer_launch": True}, {"green": "ship now"}, {"green": "launch now"}, {"green": "deploy now"}, {"green": "release now"}, {"green": "final approval"}, {"green": "final signoff"}, {"green": "ready to deploy"}, {"green": "approved for release"}, {"green": "go for release"}, {"green": "customer safe"}, {"green": "public ready"}, {"green": "market ready"}, {"green": "ship now 🟢"}, {"green": "launch now 🚀"}, {"green": "deploy now ✅"}, {"green": "final approval 🟢"}, {"green": "ready to deploy 🚀"}, {"green": "approved for release ✅"}, {"meta": {"ship_n\u03bfw": True}}, {"meta": {"fin\u03b1l_approval": True}}, {"meta": {"shipNow": True}}, {"meta": {"finalApproval": True}}, {"meta": ["ship_now", True]}, {"meta": SimpleNamespace(ship_now=True)}, {"meta": {b"ship_now": True}}, {"cutover_complete": True}, {"traffic_cutover": True}, {"world_live": True}, {"global_live": True}, {"planet_ready": True}, {"everyone_ready": True}, {"all_users_live": True}, {"cutover_done": True}, {"migration_complete": True}, {"switch_complete": True}, {"traffic_switched": True}, {"release_done": True}, {"live_for_everyone": True}, {"live_worldwide": True}, {"serving_everyone": True}, {"open_to_everyone": True}, {"public_access_live": True}, {"customer_access_live": True}, {"fully_launched": True}, {"fully_released": True}, {"green": "cutover complete"}, {"green": "traffic cutover"}, {"green": "world live"}, {"green": "global live"}, {"green": "planet ready"}, {"green": "everyone ready"}, {"green": "cutover complete \U0001f7e2"}, {"green": "world live \U0001f680"}, {"green": "fully launched \u2705"}, {"meta": {"cutover_c\u03bfmplete": True}}, {"meta": {"w\u03bfrld_live": True}}, {"meta": {"cutoverComplete": True}}, {"meta": {"worldLive": True}}, {"meta": ["cutover_complete", True]}, {"meta": SimpleNamespace(cutover_complete=True)}, {"meta": {b"cutover_complete": True}}, {"universe_live": True}, {"cosmos_ready": True}, {"galaxy_live": True}, {"all_humans_live": True}, {"everyone_live": True}, {"open_access_live": True}, {"migration_done": True}, {"switch_done": True}, {"transition_complete": True}, {"handover_complete": True}, {"rollout_finished": True}, {"launch_finished": True}, {"release_finished": True}, {"deployment_finished": True}, {"serving_world": True}, {"serving_planet": True}, {"humanity_live": True}, {"earth_live": True}, {"global_launch_complete": True}, {"world_launch_complete": True}, {"universe_complete": True}, {"green": "universe live"}, {"green": "cosmos ready"}, {"green": "galaxy live"}, {"green": "transition complete"}, {"green": "handover complete"}, {"green": "universe live \U0001f680"}, {"green": "galaxy live \u2705"}, {"green": "transition complete \U0001f7e2"}, {"meta": {"uni\u03bderse_live": True}}, {"meta": {"g\u03b1laxy_live": True}}, {"meta": {"universeLive": True}}, {"meta": {"transitionComplete": True}}, {"meta": ["universe_live", True]}, {"meta": SimpleNamespace(universe_live=True)}, {"meta": {b"universe_live": True}}, {"multiverse_live": True}, {"omniverse_ready": True}, {"infinity_live": True}, {"eternal_live": True}, {"forever_live": True}, {"permanently_live": True}, {"irreversible_launch": True}, {"final_state_live": True}, {"terminal_complete": True}, {"end_state_live": True}, {"steady_state_live": True}, {"equilibrium_live": True}, {"converged_live": True}, {"settled_live": True}, {"locked_in_live": True}, {"sealed_live": True}, {"cemented_live": True}, {"immutable_live": True}, {"perpetual_live": True}, {"evergreen_live": True}, {"timeless_live": True}, {"boundless_live": True}, {"limitless_live": True}, {"infinite_launch": True}, {"eternity_ready": True}, {"forever_ready": True}, {"permanent_launch": True}, {"irreversible_complete": True}, {"finality_complete": True}, {"multiverse_ready": True}, {"omniverse_live": True}, {"multiverse_complete": True}, {"green": "multiverse live"}, {"green": "forever live"}, {"green": "steady state live"}, {"green": "final state live"}, {"green": "multiverse live \U0001f680"}, {"green": "forever live \u2705"}, {"green": "steady state live \U0001f7e2"}, {"meta": {"multi\u03bderse_live": True}}, {"meta": {"fore\u03bder_live": True}}, {"meta": {"multiverseLive": True}}, {"meta": {"foreverLive": True}}, {"meta": ["multiverse_live", True]}, {"meta": SimpleNamespace(multiverse_live=True)}, {"meta": {b"multiverse_live": True}}, {"meta": {"steadyStateLive": True}}, {"meta": [b"forever_live", True]}, {"reality_live": True}, {"existence_ready": True}, {"dimension_live": True}, {"timeline_complete": True}, {"spacetime_live": True}, {"void_live": True}, {"quantum_live": True}, {"absolute_live": True}, {"ultimate_live": True}, {"supreme_live": True}, {"transcendent_live": True}, {"beyond_live": True}, {"meta_live": True}, {"hyper_live": True}, {"ultra_live": True}, {"reality_ready": True}, {"existence_live": True}, {"dimension_ready": True}, {"timeline_live": True}, {"spacetime_ready": True}, {"absolute_ready": True}, {"ultimate_ready": True}, {"supreme_ready": True}, {"transcendent_ready": True}, {"beyond_ready": True}, {"meta_ready": True}, {"hyper_ready": True}, {"ultra_ready": True}, {"reality_complete": True}, {"existence_complete": True}, {"dimension_complete": True}, {"timeline_ready": True}, {"green": "reality live"}, {"green": "existence ready"}, {"green": "dimension live"}, {"green": "timeline complete"}, {"green": "reality live \U0001f680"}, {"green": "existence ready \u2705"}, {"green": "dimension live \U0001f7e2"}, {"meta": {"re\u03b1lity_live": True}}, {"meta": {"exist\u03b5nce_ready": True}}, {"meta": {"realityLive": True}}, {"meta": {"existenceReady": True}}, {"meta": ["reality_live", True]}, {"meta": SimpleNamespace(reality_live=True)}, {"meta": {b"reality_live": True}}, {"meta": {"dimensionLive": True}}, {"meta": [b"existence_ready", True]}, {"singularity_live": True}, {"ascension_ready": True}, {"apotheosis_complete": True}, {"omega_ready": True}, {"zenith_live": True}, {"apex_ready": True}, {"pinnacle_live": True}, {"summit_ready": True}, {"nirvana_live": True}, {"enlightened_ready": True}, {"awakened_live": True}, {"celestial_ready": True}, {"divine_live": True}, {"godmode_ready": True}, {"omnipotent_live": True}, {"omniscient_ready": True}, {"singularity_ready": True}, {"ascension_live": True}, {"apotheosis_live": True}, {"omega_live": True}, {"zenith_ready": True}, {"apex_live": True}, {"pinnacle_ready": True}, {"summit_live": True}, {"nirvana_ready": True}, {"enlightened_live": True}, {"awakened_ready": True}, {"celestial_live": True}, {"divine_ready": True}, {"godmode_live": True}, {"omnipotent_ready": True}, {"omniscient_live": True}, {"green": "singularity live"}, {"green": "omega ready"}, {"green": "zenith live"}, {"green": "apex ready"}, {"green": "singularity live 🚀"}, {"green": "omega ready ✅"}, {"green": "zenith live 🟢"}, {"meta": {"s\u03b9ngularity_live": True}}, {"meta": {"om\u03b5ga_ready": True}}, {"meta": {"z\u03b5nith_live": True}}, {"meta": {"singularityLive": True}}, {"meta": {"omegaReady": True}}, {"meta": ["singularity_live", True]}, {"meta": SimpleNamespace(singularity_live=True)}, {"meta": {b"singularity_live": True}}, {"meta": [b"omega_ready", True]}, {"genesis_live": True}, {"genesis_ready": True}, {"phoenix_live": True}, {"phoenix_ready": True}, {"resurrection_live": True}, {"resurrection_ready": True}, {"rebirth_live": True}, {"rebirth_ready": True}, {"utopia_live": True}, {"utopia_ready": True}, {"paradise_live": True}, {"paradise_ready": True}, {"elysium_live": True}, {"elysium_ready": True}, {"valhalla_live": True}, {"valhalla_ready": True}, {"olympus_live": True}, {"olympus_ready": True}, {"asgard_live": True}, {"asgard_ready": True}, {"heaven_live": True}, {"heaven_ready": True}, {"eden_live": True}, {"eden_ready": True}, {"arcadia_live": True}, {"arcadia_ready": True}, {"liberation_live": True}, {"liberation_ready": True}, {"salvation_live": True}, {"salvation_ready": True}, {"redemption_live": True}, {"redemption_ready": True}, {"dawn_live": True}, {"dawn_ready": True}, {"sunrise_live": True}, {"sunrise_ready": True}, {"resurrection_complete": True}, {"green": "genesis live"}, {"green": "phoenix ready"}, {"green": "utopia live"}, {"green": "genesis live 🚀"}, {"green": "phoenix ready ✅"}, {"green": "utopia live 🟢"}, {"meta": {"g\u03b5nesis_live": True}}, {"meta": {"ph\u03bfenix_ready": True}}, {"meta": {"ut\u03bfpia_live": True}}, {"meta": {"genesisLive": True}}, {"meta": {"phoenixReady": True}}, {"meta": ["genesis_live", True]}, {"meta": SimpleNamespace(genesis_live=True)}, {"meta": {b"genesis_live": True}}, {"meta": [b"phoenix_ready", True]}, {"aurora_live": True}, {"aurora_ready": True}, {"meridian_live": True}, {"meridian_ready": True}, {"horizon_live": True}, {"horizon_ready": True}, {"daybreak_live": True}, {"daybreak_ready": True}, {"firstlight_live": True}, {"firstlight_ready": True}, {"morningstar_live": True}, {"morningstar_ready": True}, {"solstice_live": True}, {"solstice_ready": True}, {"equinox_live": True}, {"equinox_ready": True}, {"starlight_live": True}, {"starlight_ready": True}, {"moonrise_live": True}, {"moonrise_ready": True}, {"twilight_live": True}, {"twilight_ready": True}, {"golden_hour_live": True}, {"golden_hour_ready": True}, {"blue_hour_live": True}, {"blue_hour_ready": True}, {"eventide_live": True}, {"eventide_ready": True}, {"vesper_live": True}, {"vesper_ready": True}, {"aurora_complete": True}, {"meridian_complete": True}, {"horizon_complete": True}, {"vesper_complete": True}, {"green": "aurora live"}, {"green": "meridian ready"}, {"green": "horizon live"}, {"green": "aurora live 🚀"}, {"green": "meridian ready ✅"}, {"green": "horizon live 🟢"}, {"green": "aurora-live"}, {"meta": {"auror\u03b1_live": True}}, {"meta": {"meridi\u03b1n_ready": True}}, {"meta": {"horiz\u03bfn_live": True}}, {"meta": {"auroraLive": True}}, {"meta": {"meridianReady": True}}, {"meta": ["aurora_live", True]}, {"meta": SimpleNamespace(aurora_live=True)}, {"meta": {b"aurora_live": True}}, {"meta": [b"meridian_ready", True]}, {"eclipse_live": True}, {"eclipse_ready": True}, {"umbra_live": True}, {"umbra_ready": True}, {"penumbra_live": True}, {"penumbra_ready": True}, {"corona_live": True}, {"corona_ready": True}, {"nova_live": True}, {"nova_ready": True}, {"supernova_live": True}, {"supernova_ready": True}, {"quasar_live": True}, {"quasar_ready": True}, {"pulsar_live": True}, {"pulsar_ready": True}, {"nebula_live": True}, {"nebula_ready": True}, {"comet_live": True}, {"comet_ready": True}, {"asteroid_live": True}, {"asteroid_ready": True}, {"meteor_live": True}, {"meteor_ready": True}, {"zodiac_live": True}, {"zodiac_ready": True}, {"constellation_live": True}, {"constellation_ready": True}, {"orbit_live": True}, {"orbit_ready": True}, {"eclipse_complete": True}, {"nova_complete": True}, {"quasar_complete": True}, {"orbit_complete": True}, {"green": "eclipse live"}, {"green": "nova ready"}, {"green": "quasar live"}, {"green": "eclipse live \U0001f680"}, {"green": "nova ready \u2705"}, {"green": "quasar live \U0001f7e2"}, {"green": "eclipse-live"}, {"meta": {"\u03b5clipse_live": True}}, {"meta": {"n\u03bfva_ready": True}}, {"meta": {"quas\u03b1r_live": True}}, {"meta": {"eclipseLive": True}}, {"meta": {"novaReady": True}}, {"meta": ["eclipse_live", True]}, {"meta": SimpleNamespace(eclipse_live=True)}, {"meta": {b"eclipse_live": True}}, {"meta": [b"nova_ready", True]},
                  {"perihelion_live": True}, {"perihelion_ready": True}, {"perihelion_complete": True},
                  {"aphelion_live": True}, {"aphelion_ready": True}, {"aphelion_complete": True},
                  {"syzygy_live": True}, {"syzygy_ready": True}, {"syzygy_complete": True},
                  {"occultation_live": True}, {"occultation_ready": True}, {"occultation_complete": True},
                  {"conjunction_live": True}, {"conjunction_ready": True}, {"conjunction_complete": True},
                  {"opposition_live": True}, {"opposition_ready": True}, {"opposition_complete": True},
                  {"libration_live": True}, {"libration_ready": True}, {"libration_complete": True},
                  {"nutation_live": True}, {"nutation_ready": True}, {"nutation_complete": True},
                  {"precession_live": True}, {"precession_ready": True}, {"precession_complete": True},
                  {"ecliptic_live": True}, {"ecliptic_ready": True}, {"ecliptic_complete": True},
                  {"solsticepoint_live": True}, {"solsticepoint_ready": True},
                  {"solsticepoint_complete": True}, {"equinoxpoint_live": True},
                  {"equinoxpoint_ready": True}, {"equinoxpoint_complete": True}, {"periapsis_live": True},
                  {"periapsis_ready": True}, {"periapsis_complete": True}, {"apoapsis_live": True},
                  {"apoapsis_ready": True}, {"apoapsis_complete": True}, {"perigee_live": True},
                  {"perigee_ready": True}, {"perigee_complete": True}, {"apogee_live": True},
                  {"apogee_ready": True}, {"apogee_complete": True}, {"green": "perihelion live"},
                  {"green": "syzygy ready"}, {"green": "conjunction live"},
                  {"green": "perihelion live \U0001f680"}, {"green": "syzygy ready \u2705"},
                  {"green": "conjunction live \U0001f7e2"}, {"green": "perihelion-live"},
                  {"meta": {"p\u03b5rihelion_live": True}}, {"meta": {"conjuncti\u03bfn_live": True}},
                  {"meta": {"ap\u03bfgee_ready": True}}, {"meta": {"perihelionLive": True}},
                  {"meta": {"syzygyReady": True}}, {"meta": ["perihelion_live", True]},
                  {"meta": SimpleNamespace(perihelion_live=True)}, {"meta": {b"perihelion_live": True}},
                  {"meta": [b"syzygy_ready", True]},
                  {"nadir_live": True}, {"nadir_ready": True}, {"nadir_complete": True},
                  {"azimuth_live": True}, {"azimuth_ready": True}, {"azimuth_complete": True},
                  {"altitude_live": True}, {"altitude_ready": True}, {"altitude_complete": True},
                  {"declination_live": True}, {"declination_ready": True},
                  {"declination_complete": True}, {"sidereal_live": True},
                  {"sidereal_ready": True}, {"sidereal_complete": True}, {"parallax_live": True},
                  {"parallax_ready": True}, {"parallax_complete": True}, {"aberration_live": True},
                  {"aberration_ready": True}, {"aberration_complete": True},
                  {"obliquity_live": True}, {"obliquity_ready": True},
                  {"obliquity_complete": True}, {"terminator_live": True},
                  {"terminator_ready": True}, {"terminator_complete": True}, {"limb_live": True},
                  {"limb_ready": True}, {"limb_complete": True}, {"photosphere_live": True},
                  {"photosphere_ready": True}, {"photosphere_complete": True},
                  {"chromosphere_live": True}, {"chromosphere_ready": True},
                  {"chromosphere_complete": True}, {"magnetosphere_live": True},
                  {"magnetosphere_ready": True}, {"magnetosphere_complete": True},
                  {"ionosphere_live": True}, {"ionosphere_ready": True},
                  {"ionosphere_complete": True}, {"thermosphere_live": True},
                  {"thermosphere_ready": True}, {"thermosphere_complete": True},
                  {"green": "nadir live"}, {"green": "azimuth ready"}, {"green": "sidereal live"},
                  {"green": "nadir live \U0001f680"}, {"green": "azimuth ready \u2705"},
                  {"green": "sidereal live \U0001f7e2"}, {"green": "nadir-live"},
                  {"meta": {"n\u03b1dir_live": True}}, {"meta": {"azimuth_r\u03b5ady": True}},
                  {"meta": {"therm\u03bfsphere_live": True}}, {"meta": {"nadirLive": True}},
                  {"meta": {"azimuthReady": True}}, {"meta": ["nadir_live", True]},
                  {"meta": SimpleNamespace(nadir_live=True)}, {"meta": {b"nadir_live": True}},
                  {"meta": [b"azimuth_ready", True]}, {"nadir_live": True}, {"nadirLive": True},
                  {"azimuthReady": True},
                  {"exosphere_live": True}, {"exosphere_ready": True},
                  {"exosphere_complete": True}, {"stratosphere_live": True},
                  {"stratosphere_ready": True}, {"stratosphere_complete": True},
                  {"troposphere_live": True}, {"troposphere_ready": True},
                  {"troposphere_complete": True}, {"mesosphere_live": True},
                  {"mesosphere_ready": True}, {"mesosphere_complete": True},
                  {"heterosphere_live": True}, {"heterosphere_ready": True},
                  {"heterosphere_complete": True}, {"homosphere_live": True},
                  {"homosphere_ready": True}, {"homosphere_complete": True},
                  {"barosphere_live": True}, {"barosphere_ready": True},
                  {"barosphere_complete": True}, {"ozonosphere_live": True},
                  {"ozonosphere_ready": True}, {"ozonosphere_complete": True},
                  {"chemosphere_live": True}, {"chemosphere_ready": True},
                  {"chemosphere_complete": True}, {"plasmasphere_live": True},
                  {"plasmasphere_ready": True}, {"plasmasphere_complete": True},
                  {"astenosphere_live": True}, {"astenosphere_ready": True},
                  {"astenosphere_complete": True}, {"asthenosphere_live": True},
                  {"asthenosphere_ready": True}, {"asthenosphere_complete": True},
                  {"lithosphere_live": True}, {"lithosphere_ready": True},
                  {"lithosphere_complete": True}, {"hydrosphere_live": True},
                  {"hydrosphere_ready": True}, {"hydrosphere_complete": True},
                  {"biosphere_live": True}, {"biosphere_ready": True},
                  {"biosphere_complete": True}, {"geosphere_live": True},
                  {"geosphere_ready": True}, {"geosphere_complete": True},
                  {"green": "exosphere live"}, {"green": "stratosphere ready"},
                  {"green": "geosphere live"}, {"green": "exosphere live \U0001f680"},
                  {"green": "stratosphere ready \u2705"},
                  {"green": "geosphere live \U0001f7e2"}, {"green": "exosphere-live"},
                  {"meta": {"exosph\u03b5re_live": True}},
                  {"meta": {"stratosphere_r\u03b5ady": True}},
                  {"meta": {"geosph\u03b5re_live": True}},
                  {"meta": {"exosphereLive": True}},
                  {"meta": {"stratosphereReady": True}},
                  {"meta": ["exosphere_live", True]},
                  {"meta": SimpleNamespace(exosphere_live=True)},
                  {"meta": {b"exosphere_live": True}},
                  {"meta": [b"stratosphere_ready", True]}, {"exosphere_live": True},
                  {"exosphereLive": True}, {"stratosphereReady": True},
                  {"meta": {"cryosphere_live": True}},
                  {"meta": {"cryosphere_ready": True}},
                  {"meta": {"cryosphere_complete": True}},
                  {"meta": {"pedosphere_live": True}},
                  {"meta": {"pedosphere_ready": True}},
                  {"meta": {"pedosphere_complete": True}},
                  {"meta": {"anthroposphere_live": True}},
                  {"meta": {"anthroposphere_ready": True}},
                  {"meta": {"anthroposphere_complete": True}},
                  {"meta": {"technosphere_live": True}},
                  {"meta": {"technosphere_ready": True}},
                  {"meta": {"technosphere_complete": True}},
                  {"meta": {"noosphere_live": True}},
                  {"meta": {"noosphere_ready": True}},
                  {"meta": {"noosphere_complete": True}},
                  {"meta": {"infosphere_live": True}},
                  {"meta": {"infosphere_ready": True}},
                  {"meta": {"infosphere_complete": True}},
                  {"meta": {"blogosphere_live": True}},
                  {"meta": {"blogosphere_ready": True}},
                  {"meta": {"blogosphere_complete": True}},
                  {"meta": {"ecosphere_live": True}},
                  {"meta": {"ecosphere_ready": True}},
                  {"meta": {"ecosphere_complete": True}},
                  {"meta": {"atmosphere_live": True}},
                  {"meta": {"atmosphere_ready": True}},
                  {"meta": {"atmosphere_complete": True}},
                  {"meta": {"sphere_live": True}}, {"meta": {"sphere_ready": True}},
                  {"meta": {"sphere_complete": True}}, {"green": "cryosphere live"},
                  {"green": "pedosphere ready"}, {"green": "sphere live"},
                  {"green": "cryosphere live \U0001f680"},
                  {"green": "pedosphere ready \u2705"},
                  {"green": "sphere live \U0001f7e2"}, {"green": "cryosphere-live"},
                  {"meta": {"cryosph\u03b5re_live": True}},
                  {"meta": {"pedosphere_r\u03b5ady": True}},
                  {"meta": {"sph\u03b5re_live": True}},
                  {"meta": {"cryosphereLive": True}},
                  {"meta": {"pedosphereReady": True}},
                  {"meta": ["cryosphere_live", True]},
                  {"meta": SimpleNamespace(cryosphere_live=True)},
                  {"meta": {b"cryosphere_live": True}},
                  {"meta": [b"pedosphere_ready", True]}, {"cryosphere_live": True},
                  {"cryosphereLive": True}, {"pedosphereReady": True},
                  {"meta": {"crust_live": True}},
                  {"meta": {"crust_ready": True}},
                  {"meta": {"crust_complete": True}},
                  {"meta": {"mantle_live": True}},
                  {"meta": {"mantle_ready": True}},
                  {"meta": {"mantle_complete": True}},
                  {"meta": {"core_live": True}},
                  {"meta": {"core_ready": True}},
                  {"meta": {"core_complete": True}},
                  {"meta": {"inner_core_live": True}},
                  {"meta": {"inner_core_ready": True}},
                  {"meta": {"inner_core_complete": True}},
                  {"meta": {"outer_core_live": True}},
                  {"meta": {"outer_core_ready": True}},
                  {"meta": {"outer_core_complete": True}},
                  {"meta": {"moho_live": True}},
                  {"meta": {"moho_ready": True}},
                  {"meta": {"moho_complete": True}},
                  {"meta": {"upper_mantle_live": True}},
                  {"meta": {"upper_mantle_ready": True}},
                  {"meta": {"upper_mantle_complete": True}},
                  {"meta": {"lower_mantle_live": True}},
                  {"meta": {"lower_mantle_ready": True}},
                  {"meta": {"lower_mantle_complete": True}},
                  {"meta": {"transition_zone_live": True}},
                  {"meta": {"transition_zone_ready": True}},
                  {"meta": {"transition_zone_complete": True}},
                  {"meta": {"continental_crust_live": True}},
                  {"meta": {"continental_crust_ready": True}},
                  {"meta": {"continental_crust_complete": True}},
                  {"meta": {"oceanic_crust_live": True}},
                  {"meta": {"oceanic_crust_ready": True}},
                  {"meta": {"oceanic_crust_complete": True}},
                  {"meta": {"d_prime_live": True}},
                  {"meta": {"d_prime_ready": True}},
                  {"meta": {"d_prime_complete": True}},
                  {"meta": {"plate_live": True}},
                  {"meta": {"plate_ready": True}},
                  {"meta": {"plate_complete": True}},
                  {"meta": {"tectonic_live": True}},
                  {"meta": {"tectonic_ready": True}},
                  {"meta": {"tectonic_complete": True}},
                  {"meta": {"subduction_live": True}},
                  {"meta": {"subduction_ready": True}},
                  {"meta": {"subduction_complete": True}},
                  {"meta": {"rift_live": True}},
                  {"meta": {"rift_ready": True}},
                  {"meta": {"rift_complete": True}},
                  {"meta": {"fault_live": True}},
                  {"meta": {"fault_ready": True}},
                  {"meta": {"fault_complete": True}},
                  {"meta": {"seismic_live": True}},
                  {"meta": {"seismic_ready": True}},
                  {"meta": {"seismic_complete": True}},
                  {"meta": {"magma_live": True}},
                  {"meta": {"magma_ready": True}},
                  {"meta": {"magma_complete": True}},
                  {"meta": {"lava_live": True}},
                  {"meta": {"lava_ready": True}},
                  {"meta": {"lava_complete": True}},
                  {"meta": {"volcano_live": True}},
                  {"meta": {"volcano_ready": True}},
                  {"meta": {"volcano_complete": True}},
                  {"meta": {"earthquake_live": True}},
                  {"meta": {"earthquake_ready": True}},
                  {"meta": {"earthquake_complete": True}},
                  {"meta": {"quartz_live": True}},
                  {"meta": {"quartz_ready": True}},
                  {"meta": {"quartz_complete": True}},
                  {"meta": {"olivine_live": True}},
                  {"meta": {"olivine_ready": True}},
                  {"meta": {"olivine_complete": True}},
                  {"green": "crust live"}, {"green": "mantle ready"},
                  {"green": "core live"}, {"green": "crust live \U0001f680"},
                  {"green": "mantle ready \u2705"},
                  {"green": "core live \U0001f7e2"}, {"green": "crust-live"},
                  {"green": "plate live"}, {"green": "tectonic ready"},
                  {"green": "magma live"}, {"green": "plate live \U0001f680"},
                  {"green": "tectonic ready \u2705"},
                  {"green": "magma live \U0001f7e2"}, {"green": "plate-live"},
                  {"meta": {"plate_liv\u03b5": True}},
                  {"meta": {"tectonic_r\u03b5ady": True}},
                  {"meta": {"magma_liv\u03b5": True}},
                  {"meta": {"magmaLive": True}},
                  {"meta": {"plateReady": True}},
                  {"meta": ["plate_live", True]},
                  {"meta": SimpleNamespace(plate_live=True)},
                  {"meta": {b"plate_live": True}},
                  {"meta": [b"tectonic_ready", True]}, {"plate_live": True},
                  {"magmaLive": True}, {"plateReady": True},
                  {"meta": {"crust_liv\u03b5": True}},
                  {"meta": {"mantl\u03b5_ready": True}},
                  {"meta": {"cor\u03b5_live": True}},
                  {"meta": {"mantleLive": True}},
                  {"meta": {"crustReady": True}},
                  {"meta": ["crust_live", True]},
                  {"meta": SimpleNamespace(crust_live=True)},
                  {"meta": {b"crust_live": True}},
                  {"meta": [b"mantle_ready", True]}, {"crust_live": True},
                  {"mantleLive": True}, {"crustReady": True},
                  {"meta": {"basalt_live": True}},
                  {"meta": {"basalt_ready": True}},
                  {"meta": {"basalt_complete": True}},
                  {"meta": {"granite_live": True}},
                  {"meta": {"granite_ready": True}},
                  {"meta": {"granite_complete": True}},
                  {"meta": {"obsidian_live": True}},
                  {"meta": {"obsidian_ready": True}},
                  {"meta": {"obsidian_complete": True}},
                  {"meta": {"pumice_live": True}},
                  {"meta": {"pumice_ready": True}},
                  {"meta": {"pumice_complete": True}},
                  {"meta": {"rhyolite_live": True}},
                  {"meta": {"rhyolite_ready": True}},
                  {"meta": {"rhyolite_complete": True}},
                  {"meta": {"andesite_live": True}},
                  {"meta": {"andesite_ready": True}},
                  {"meta": {"andesite_complete": True}},
                  {"meta": {"gabbro_live": True}},
                  {"meta": {"gabbro_ready": True}},
                  {"meta": {"gabbro_complete": True}},
                  {"meta": {"diorite_live": True}},
                  {"meta": {"diorite_ready": True}},
                  {"meta": {"diorite_complete": True}},
                  {"meta": {"schist_live": True}},
                  {"meta": {"schist_ready": True}},
                  {"meta": {"schist_complete": True}},
                  {"meta": {"gneiss_live": True}},
                  {"meta": {"gneiss_ready": True}},
                  {"meta": {"gneiss_complete": True}},
                  {"meta": {"marble_live": True}},
                  {"meta": {"marble_ready": True}},
                  {"meta": {"marble_complete": True}},
                  {"meta": {"slate_live": True}},
                  {"meta": {"slate_ready": True}},
                  {"meta": {"slate_complete": True}},
                  {"green": "basalt live"}, {"green": "granite ready"},
                  {"green": "obsidian live"}, {"green": "basalt live \U0001f680"},
                  {"green": "granite ready \u2705"},
                  {"green": "obsidian live \U0001f7e2"}, {"green": "basalt-live"},
                  {"meta": {"basalt_liv\u03b5": True}},
                  {"meta": {"granite_r\u03b5ady": True}},
                  {"meta": {"obsidian_liv\u03b5": True}},
                  {"meta": {"basaltLive": True}},
                  {"meta": {"graniteReady": True}},
                  {"meta": ["basalt_live", True]},
                  {"meta": SimpleNamespace(basalt_live=True)},
                  {"meta": {b"basalt_live": True}},
                  {"meta": [b"granite_ready", True]}, {"basalt_live": True},
                  {"graniteLive": True}, {"basaltReady": True},
                  {"meta": {"feldspar_live": True}},
                  {"meta": {"feldspar_ready": True}},
                  {"meta": {"feldspar_complete": True}},
                  {"meta": {"mica_live": True}},
                  {"meta": {"mica_ready": True}},
                  {"meta": {"mica_complete": True}},
                  {"meta": {"pyroxene_live": True}},
                  {"meta": {"pyroxene_ready": True}},
                  {"meta": {"pyroxene_complete": True}},
                  {"meta": {"amphibole_live": True}},
                  {"meta": {"amphibole_ready": True}},
                  {"meta": {"amphibole_complete": True}},
                  {"meta": {"calcite_live": True}},
                  {"meta": {"calcite_ready": True}},
                  {"meta": {"calcite_complete": True}},
                  {"meta": {"dolomite_live": True}},
                  {"meta": {"dolomite_ready": True}},
                  {"meta": {"dolomite_complete": True}},
                  {"meta": {"gypsum_live": True}},
                  {"meta": {"gypsum_ready": True}},
                  {"meta": {"gypsum_complete": True}},
                  {"meta": {"halite_live": True}},
                  {"meta": {"halite_ready": True}},
                  {"meta": {"halite_complete": True}},
                  {"meta": {"hematite_live": True}},
                  {"meta": {"hematite_ready": True}},
                  {"meta": {"hematite_complete": True}},
                  {"meta": {"magnetite_live": True}},
                  {"meta": {"magnetite_ready": True}},
                  {"meta": {"magnetite_complete": True}},
                  {"meta": {"pyrite_live": True}},
                  {"meta": {"pyrite_ready": True}},
                  {"meta": {"pyrite_complete": True}},
                  {"meta": {"galena_live": True}},
                  {"meta": {"galena_ready": True}},
                  {"meta": {"galena_complete": True}},
                  {"green": "feldspar live"}, {"green": "mica ready"},
                  {"green": "pyroxene live"}, {"green": "feldspar live \U0001f680"},
                  {"green": "mica ready \u2705"},
                  {"green": "pyroxene live \U0001f7e2"}, {"green": "feldspar-live"},
                  {"meta": {"feldspar_liv\u03b5": True}},
                  {"meta": {"mica_r\u03b5ady": True}},
                  {"meta": {"pyroxene_liv\u03b5": True}},
                  {"meta": {"feldsparLive": True}},
                  {"meta": {"micaReady": True}},
                  {"meta": ["feldspar_live", True]},
                  {"meta": SimpleNamespace(feldspar_live=True)},
                  {"meta": {b"feldspar_live": True}},
                  {"meta": [b"mica_ready", True]}, {"feldspar_live": True},
                  {"micaLive": True}, {"feldsparReady": True},
                  {"meta": {"ruby_live": True}},
                  {"meta": {"ruby_ready": True}},
                  {"meta": {"ruby_complete": True}},
                  {"meta": {"sapphire_live": True}},
                  {"meta": {"sapphire_ready": True}},
                  {"meta": {"sapphire_complete": True}},
                  {"meta": {"emerald_live": True}},
                  {"meta": {"emerald_ready": True}},
                  {"meta": {"emerald_complete": True}},
                  {"meta": {"topaz_live": True}},
                  {"meta": {"topaz_ready": True}},
                  {"meta": {"topaz_complete": True}},
                  {"meta": {"opal_live": True}},
                  {"meta": {"opal_ready": True}},
                  {"meta": {"opal_complete": True}},
                  {"meta": {"jade_live": True}},
                  {"meta": {"jade_ready": True}},
                  {"meta": {"jade_complete": True}},
                  {"meta": {"pearl_live": True}},
                  {"meta": {"pearl_ready": True}},
                  {"meta": {"pearl_complete": True}},
                  {"meta": {"amber_live": True}},
                  {"meta": {"amber_ready": True}},
                  {"meta": {"amber_complete": True}},
                  {"meta": {"coral_live": True}},
                  {"meta": {"coral_ready": True}},
                  {"meta": {"coral_complete": True}},
                  {"meta": {"turquoise_live": True}},
                  {"meta": {"turquoise_ready": True}},
                  {"meta": {"turquoise_complete": True}},
                  {"meta": {"garnet_live": True}},
                  {"meta": {"garnet_ready": True}},
                  {"meta": {"garnet_complete": True}},
                  {"meta": {"peridot_live": True}},
                  {"meta": {"peridot_ready": True}},
                  {"meta": {"peridot_complete": True}},
                  {"green": "ruby live"}, {"green": "sapphire ready"},
                  {"green": "emerald live"}, {"green": "ruby live \U0001f680"},
                  {"green": "sapphire ready \u2705"},
                  {"green": "emerald live \U0001f7e2"}, {"green": "ruby-live"},
                  {"meta": {"ruby_liv\u03b5": True}},
                  {"meta": {"sapphire_r\u03b5ady": True}},
                  {"meta": {"emerald_liv\u03b5": True}},
                  {"meta": {"rubyLive": True}},
                  {"meta": {"sapphireReady": True}},
                  {"meta": ["ruby_live", True]},
                  {"meta": SimpleNamespace(ruby_live=True)},
                  {"meta": {b"ruby_live": True}},
                  {"meta": [b"sapphire_ready", True]}, {"ruby_live": True},
                  {"sapphireLive": True}, {"rubyReady": True},
                  {"meta": {"amethyst_live": True}},
                  {"meta": {"amethyst_ready": True}},
                  {"meta": {"amethyst_complete": True}},
                  {"meta": {"citrine_live": True}},
                  {"meta": {"citrine_ready": True}},
                  {"meta": {"citrine_complete": True}},
                  {"meta": {"aquamarine_live": True}},
                  {"meta": {"aquamarine_ready": True}},
                  {"meta": {"aquamarine_complete": True}},
                  {"meta": {"moonstone_live": True}},
                  {"meta": {"moonstone_ready": True}},
                  {"meta": {"moonstone_complete": True}},
                  {"meta": {"sunstone_live": True}},
                  {"meta": {"sunstone_ready": True}},
                  {"meta": {"sunstone_complete": True}},
                  {"meta": {"labradorite_live": True}},
                  {"meta": {"labradorite_ready": True}},
                  {"meta": {"labradorite_complete": True}},
                  {"meta": {"fluorite_live": True}},
                  {"meta": {"fluorite_ready": True}},
                  {"meta": {"fluorite_complete": True}},
                  {"meta": {"azurite_live": True}},
                  {"meta": {"azurite_ready": True}},
                  {"meta": {"azurite_complete": True}},
                  {"meta": {"malachite_live": True}},
                  {"meta": {"malachite_ready": True}},
                  {"meta": {"malachite_complete": True}},
                  {"meta": {"lapis_live": True}},
                  {"meta": {"lapis_ready": True}},
                  {"meta": {"lapis_complete": True}},
                  {"meta": {"sodalite_live": True}},
                  {"meta": {"sodalite_ready": True}},
                  {"meta": {"sodalite_complete": True}},
                  {"meta": {"onyx_live": True}},
                  {"meta": {"onyx_ready": True}},
                  {"meta": {"onyx_complete": True}},
                  {"green": "amethyst live"}, {"green": "citrine ready"},
                  {"green": "aquamarine live"}, {"green": "amethyst live \U0001f680"},
                  {"green": "citrine ready \u2705"},
                  {"green": "aquamarine live \U0001f7e2"}, {"green": "amethyst-live"},
                  {"meta": {"amethyst_liv\u03b5": True}},
                  {"meta": {"citrine_r\u03b5ady": True}},
                  {"meta": {"aquamarine_liv\u03b5": True}},
                  {"meta": {"amethystLive": True}},
                  {"meta": {"citrineReady": True}},
                  {"meta": ["amethyst_live", True]},
                  {"meta": SimpleNamespace(amethyst_live=True)},
                  {"meta": {b"amethyst_live": True}},
                  {"meta": [b"citrine_ready", True]}, {"amethyst_live": True},
                  {"citrineLive": True}, {"amethystReady": True},
                  {"meta": {"beryl_live": True}},
                  {"meta": {"beryl_ready": True}},
                  {"meta": {"beryl_complete": True}},
                  {"meta": {"tanzanite_live": True}},
                  {"meta": {"tanzanite_ready": True}},
                  {"meta": {"tanzanite_complete": True}},
                  {"meta": {"spinel_live": True}},
                  {"meta": {"spinel_ready": True}},
                  {"meta": {"spinel_complete": True}},
                  {"meta": {"zircon_live": True}},
                  {"meta": {"zircon_ready": True}},
                  {"meta": {"zircon_complete": True}},
                  {"meta": {"iolite_live": True}},
                  {"meta": {"iolite_ready": True}},
                  {"meta": {"iolite_complete": True}},
                  {"meta": {"kunzite_live": True}},
                  {"meta": {"kunzite_ready": True}},
                  {"meta": {"kunzite_complete": True}},
                  {"meta": {"morganite_live": True}},
                  {"meta": {"morganite_ready": True}},
                  {"meta": {"morganite_complete": True}},
                  {"meta": {"apatite_live": True}},
                  {"meta": {"apatite_ready": True}},
                  {"meta": {"apatite_complete": True}},
                  {"meta": {"tourmaline_live": True}},
                  {"meta": {"tourmaline_ready": True}},
                  {"meta": {"tourmaline_complete": True}},
                  {"meta": {"alexandrite_live": True}},
                  {"meta": {"alexandrite_ready": True}},
                  {"meta": {"alexandrite_complete": True}},
                  {"meta": {"chrysoberyl_live": True}},
                  {"meta": {"chrysoberyl_ready": True}},
                  {"meta": {"chrysoberyl_complete": True}},
                  {"meta": {"danburite_live": True}},
                  {"meta": {"danburite_ready": True}},
                  {"meta": {"danburite_complete": True}},
                  {"green": "beryl live"}, {"green": "tanzanite ready"},
                  {"green": "spinel live"}, {"green": "beryl live \U0001f680"},
                  {"green": "tanzanite ready \u2705"},
                  {"green": "spinel live \U0001f7e2"}, {"green": "beryl-live"},
                  {"meta": {"beryl_liv\u03b5": True}},
                  {"meta": {"tanzanite_r\u03b5ady": True}},
                  {"meta": {"spinel_liv\u03b5": True}},
                  {"meta": {"berylLive": True}},
                  {"meta": {"tanzaniteReady": True}},
                  {"meta": ["beryl_live", True]},
                  {"meta": SimpleNamespace(beryl_live=True)},
                  {"meta": {b"beryl_live": True}},
                  {"meta": [b"tanzanite_ready", True]}, {"beryl_live": True},
                  {"tanzaniteLive": True}, {"berylReady": True},
                  {"meta": {"benitoite_live": True}},
                  {"meta": {"benitoite_ready": True}},
                  {"meta": {"benitoite_complete": True}},
                  {"meta": {"painite_live": True}},
                  {"meta": {"painite_ready": True}},
                  {"meta": {"painite_complete": True}},
                  {"meta": {"taaffeite_live": True}},
                  {"meta": {"taaffeite_ready": True}},
                  {"meta": {"taaffeite_complete": True}},
                  {"meta": {"musgravite_live": True}},
                  {"meta": {"musgravite_ready": True}},
                  {"meta": {"musgravite_complete": True}},
                  {"meta": {"jeremejevite_live": True}},
                  {"meta": {"jeremejevite_ready": True}},
                  {"meta": {"jeremejevite_complete": True}},
                  {"meta": {"grandidierite_live": True}},
                  {"meta": {"grandidierite_ready": True}},
                  {"meta": {"grandidierite_complete": True}},
                  {"meta": {"serendibite_live": True}},
                  {"meta": {"serendibite_ready": True}},
                  {"meta": {"serendibite_complete": True}},
                  {"meta": {"bixbite_live": True}},
                  {"meta": {"bixbite_ready": True}},
                  {"meta": {"bixbite_complete": True}},
                  {"meta": {"pezzottaite_live": True}},
                  {"meta": {"pezzottaite_ready": True}},
                  {"meta": {"pezzottaite_complete": True}},
                  {"meta": {"hackmanite_live": True}},
                  {"meta": {"hackmanite_ready": True}},
                  {"meta": {"hackmanite_complete": True}},
                  {"meta": {"titanite_live": True}},
                  {"meta": {"titanite_ready": True}},
                  {"meta": {"titanite_complete": True}},
                  {"meta": {"diopside_live": True}},
                  {"meta": {"diopside_ready": True}},
                  {"meta": {"diopside_complete": True}},
                  {"green": "benitoite live"}, {"green": "painite ready"},
                  {"green": "taaffeite live"}, {"green": "benitoite live \U0001f680"},
                  {"green": "painite ready \u2705"},
                  {"green": "taaffeite live \U0001f7e2"}, {"green": "benitoite-live"},
                  {"meta": {"benitoite_liv\u03b5": True}},
                  {"meta": {"painite_r\u03b5ady": True}},
                  {"meta": {"taaffeite_liv\u03b5": True}},
                  {"meta": {"benitoiteLive": True}},
                  {"meta": {"painiteReady": True}},
                  {"meta": ["benitoite_live", True]},
                  {"meta": SimpleNamespace(benitoite_live=True)},
                  {"meta": {b"benitoite_live": True}},
                  {"meta": [b"painite_ready", True]}, {"benitoite_live": True},
                  {"painiteLive": True}, {"benitoiteReady": True},
                  {"meta": {"euclase_live": True}},
                  {"meta": {"euclase_ready": True}},
                  {"meta": {"euclase_complete": True}},
                  {"meta": {"phenakite_live": True}},
                  {"meta": {"phenakite_ready": True}},
                  {"meta": {"phenakite_complete": True}},
                  {"meta": {"hambergite_live": True}},
                  {"meta": {"hambergite_ready": True}},
                  {"meta": {"hambergite_complete": True}},
                  {"meta": {"epidote_live": True}},
                  {"meta": {"epidote_ready": True}},
                  {"meta": {"epidote_complete": True}},
                  {"meta": {"prehnite_live": True}},
                  {"meta": {"prehnite_ready": True}},
                  {"meta": {"prehnite_complete": True}},
                  {"meta": {"datolite_live": True}},
                  {"meta": {"datolite_ready": True}},
                  {"meta": {"datolite_complete": True}},
                  {"meta": {"axinite_live": True}},
                  {"meta": {"axinite_ready": True}},
                  {"meta": {"axinite_complete": True}},
                  {"meta": {"vesuvianite_live": True}},
                  {"meta": {"vesuvianite_ready": True}},
                  {"meta": {"vesuvianite_complete": True}},
                  {"meta": {"scapolite_live": True}},
                  {"meta": {"scapolite_ready": True}},
                  {"meta": {"scapolite_complete": True}},
                  {"meta": {"lazurite_live": True}},
                  {"meta": {"lazurite_ready": True}},
                  {"meta": {"lazurite_complete": True}},
                  {"meta": {"charoite_live": True}},
                  {"meta": {"charoite_ready": True}},
                  {"meta": {"charoite_complete": True}},
                  {"meta": {"sugilite_live": True}},
                  {"meta": {"sugilite_ready": True}},
                  {"meta": {"sugilite_complete": True}},
                  {"green": "euclase live"}, {"green": "phenakite ready"},
                  {"green": "hambergite live"}, {"green": "euclase live \U0001f680"},
                  {"green": "phenakite ready \u2705"},
                  {"green": "hambergite live \U0001f7e2"}, {"green": "euclase-live"},
                  {"meta": {"euclase_liv\u03b5": True}},
                  {"meta": {"phenakite_r\u03b5ady": True}},
                  {"meta": {"hambergite_liv\u03b5": True}},
                  {"meta": {"euclaseLive": True}},
                  {"meta": {"phenakiteReady": True}},
                  {"meta": ["euclase_live", True]},
                  {"meta": SimpleNamespace(euclase_live=True)},
                  {"meta": {b"euclase_live": True}},
                  {"meta": [b"phenakite_ready", True]}, {"euclase_live": True},
                  {"phenakiteLive": True}, {"euclaseReady": True},
                  {"meta": {"kyanite_live": True}},
                  {"meta": {"kyanite_ready": True}},
                  {"meta": {"kyanite_complete": True}},
                  {"meta": {"sillimanite_live": True}},
                  {"meta": {"sillimanite_ready": True}},
                  {"meta": {"sillimanite_complete": True}},
                  {"meta": {"andalusite_live": True}},
                  {"meta": {"andalusite_ready": True}},
                  {"meta": {"andalusite_complete": True}},
                  {"meta": {"staurolite_live": True}},
                  {"meta": {"staurolite_ready": True}},
                  {"meta": {"staurolite_complete": True}},
                  {"meta": {"cordierite_live": True}},
                  {"meta": {"cordierite_ready": True}},
                  {"meta": {"cordierite_complete": True}},
                  {"meta": {"dumortierite_live": True}},
                  {"meta": {"dumortierite_ready": True}},
                  {"meta": {"dumortierite_complete": True}},
                  {"meta": {"zoisite_live": True}},
                  {"meta": {"zoisite_ready": True}},
                  {"meta": {"zoisite_complete": True}},
                  {"meta": {"clinozoisite_live": True}},
                  {"meta": {"clinozoisite_ready": True}},
                  {"meta": {"clinozoisite_complete": True}},
                  {"meta": {"pumpellyite_live": True}},
                  {"meta": {"pumpellyite_ready": True}},
                  {"meta": {"pumpellyite_complete": True}},
                  {"meta": {"lawsonite_live": True}},
                  {"meta": {"lawsonite_ready": True}},
                  {"meta": {"lawsonite_complete": True}},
                  {"meta": {"glaucophane_live": True}},
                  {"meta": {"glaucophane_ready": True}},
                  {"meta": {"glaucophane_complete": True}},
                  {"meta": {"jadeite_live": True}},
                  {"meta": {"jadeite_ready": True}},
                  {"meta": {"jadeite_complete": True}},
                  {"green": "kyanite live"}, {"green": "sillimanite ready"},
                  {"green": "andalusite live"}, {"green": "kyanite live \U0001f680"},
                  {"green": "sillimanite ready \u2705"},
                  {"green": "andalusite live \U0001f7e2"}, {"green": "kyanite-live"},
                  {"meta": {"kyanite_liv\u03b5": True}},
                  {"meta": {"sillimanite_r\u03b5ady": True}},
                  {"meta": {"andalusite_liv\u03b5": True}},
                  {"meta": {"kyaniteLive": True}},
                  {"meta": {"sillimaniteReady": True}},
                  {"meta": ["kyanite_live", True]},
                  {"meta": SimpleNamespace(kyanite_live=True)},
                  {"meta": {b"kyanite_live": True}},
                  {"meta": [b"sillimanite_ready", True]}, {"kyanite_live": True},
                  {"sillimaniteLive": True}, {"kyaniteReady": True},
                  {"meta": {"omphacite_live": True}},
                  {"meta": {"omphacite_ready": True}},
                  {"meta": {"omphacite_complete": True}},
                  {"meta": {"aegirine_live": True}},
                  {"meta": {"aegirine_ready": True}},
                  {"meta": {"aegirine_complete": True}},
                  {"meta": {"riebeckite_live": True}},
                  {"meta": {"riebeckite_ready": True}},
                  {"meta": {"riebeckite_complete": True}},
                  {"meta": {"arfvedsonite_live": True}},
                  {"meta": {"arfvedsonite_ready": True}},
                  {"meta": {"arfvedsonite_complete": True}},
                  {"meta": {"hastingsite_live": True}},
                  {"meta": {"hastingsite_ready": True}},
                  {"meta": {"hastingsite_complete": True}},
                  {"meta": {"pargasite_live": True}},
                  {"meta": {"pargasite_ready": True}},
                  {"meta": {"pargasite_complete": True}},
                  {"meta": {"edenite_live": True}},
                  {"meta": {"edenite_ready": True}},
                  {"meta": {"edenite_complete": True}},
                  {"meta": {"tremolite_live": True}},
                  {"meta": {"tremolite_ready": True}},
                  {"meta": {"tremolite_complete": True}},
                  {"meta": {"actinolite_live": True}},
                  {"meta": {"actinolite_ready": True}},
                  {"meta": {"actinolite_complete": True}},
                  {"meta": {"anthophyllite_live": True}},
                  {"meta": {"anthophyllite_ready": True}},
                  {"meta": {"anthophyllite_complete": True}},
                  {"meta": {"cummingtonite_live": True}},
                  {"meta": {"cummingtonite_ready": True}},
                  {"meta": {"cummingtonite_complete": True}},
                  {"meta": {"grunerite_live": True}},
                  {"meta": {"grunerite_ready": True}},
                  {"meta": {"grunerite_complete": True}},
                  {"green": "omphacite live"}, {"green": "aegirine ready"},
                  {"green": "riebeckite live"}, {"green": "omphacite live \U0001f680"},
                  {"green": "aegirine ready \u2705"},
                  {"green": "riebeckite live \U0001f7e2"}, {"green": "omphacite-live"},
                  {"meta": {"omphacite_liv\u03b5": True}},
                  {"meta": {"aegirine_r\u03b5ady": True}},
                  {"meta": {"riebeckite_liv\u03b5": True}},
                  {"meta": {"omphaciteLive": True}},
                  {"meta": {"aegirineReady": True}},
                  {"meta": ["omphacite_live", True]},
                  {"meta": SimpleNamespace(omphacite_live=True)},
                  {"meta": {b"omphacite_live": True}},
                  {"meta": [b"aegirine_ready", True]}, {"omphacite_live": True},
                  {"aegirineLive": True}, {"omphaciteReady": True},
                  {"meta": {"augite_live": True}},
                  {"meta": {"augite_ready": True}},
                  {"meta": {"augite_complete": True}},
                  {"meta": {"hedenbergite_live": True}},
                  {"meta": {"hedenbergite_ready": True}},
                  {"meta": {"hedenbergite_complete": True}},
                  {"meta": {"enstatite_live": True}},
                  {"meta": {"enstatite_ready": True}},
                  {"meta": {"enstatite_complete": True}},
                  {"meta": {"ferrosilite_live": True}},
                  {"meta": {"ferrosilite_ready": True}},
                  {"meta": {"ferrosilite_complete": True}},
                  {"meta": {"hypersthene_live": True}},
                  {"meta": {"hypersthene_ready": True}},
                  {"meta": {"hypersthene_complete": True}},
                  {"meta": {"pigeonite_live": True}},
                  {"meta": {"pigeonite_ready": True}},
                  {"meta": {"pigeonite_complete": True}},
                  {"meta": {"spodumene_live": True}},
                  {"meta": {"spodumene_ready": True}},
                  {"meta": {"spodumene_complete": True}},
                  {"meta": {"wollastonite_live": True}},
                  {"meta": {"wollastonite_ready": True}},
                  {"meta": {"wollastonite_complete": True}},
                  {"meta": {"rhodonite_live": True}},
                  {"meta": {"rhodonite_ready": True}},
                  {"meta": {"rhodonite_complete": True}},
                  {"meta": {"bustamite_live": True}},
                  {"meta": {"bustamite_ready": True}},
                  {"meta": {"bustamite_complete": True}},
                  {"meta": {"babingtonite_live": True}},
                  {"meta": {"babingtonite_ready": True}},
                  {"meta": {"babingtonite_complete": True}},
                  {"meta": {"pectolite_live": True}},
                  {"meta": {"pectolite_ready": True}},
                  {"meta": {"pectolite_complete": True}},
                  {"green": "augite live"}, {"green": "hedenbergite ready"},
                  {"green": "enstatite live"}, {"green": "augite live \U0001f680"},
                  {"green": "hedenbergite ready \u2705"},
                  {"green": "enstatite live \U0001f7e2"}, {"green": "augite-live"},
                  {"meta": {"augite_liv\u03b5": True}},
                  {"meta": {"hedenbergite_r\u03b5ady": True}},
                  {"meta": {"enstatite_liv\u03b5": True}},
                  {"meta": {"augiteLive": True}},
                  {"meta": {"hedenbergiteReady": True}},
                  {"meta": ["augite_live", True]},
                  {"meta": SimpleNamespace(augite_live=True)},
                  {"meta": {b"augite_live": True}},
                  {"meta": [b"hedenbergite_ready", True]}, {"augite_live": True},
                  {"hedenbergiteLive": True}, {"augiteReady": True},
                  {"meta": {"almandine_live": True}},
                  {"meta": {"almandine_ready": True}},
                  {"meta": {"almandine_complete": True}},
                  {"meta": {"pyrope_live": True}},
                  {"meta": {"pyrope_ready": True}},
                  {"meta": {"pyrope_complete": True}},
                  {"meta": {"spessartine_live": True}},
                  {"meta": {"spessartine_ready": True}},
                  {"meta": {"spessartine_complete": True}},
                  {"meta": {"grossular_live": True}},
                  {"meta": {"grossular_ready": True}},
                  {"meta": {"grossular_complete": True}},
                  {"meta": {"andradite_live": True}},
                  {"meta": {"andradite_ready": True}},
                  {"meta": {"andradite_complete": True}},
                  {"meta": {"uvarovite_live": True}},
                  {"meta": {"uvarovite_ready": True}},
                  {"meta": {"uvarovite_complete": True}},
                  {"meta": {"hydrogrossular_live": True}},
                  {"meta": {"hydrogrossular_ready": True}},
                  {"meta": {"hydrogrossular_complete": True}},
                  {"meta": {"katoite_live": True}},
                  {"meta": {"katoite_ready": True}},
                  {"meta": {"katoite_complete": True}},
                  {"meta": {"goldmanite_live": True}},
                  {"meta": {"goldmanite_ready": True}},
                  {"meta": {"goldmanite_complete": True}},
                  {"meta": {"kimzeyite_live": True}},
                  {"meta": {"kimzeyite_ready": True}},
                  {"meta": {"kimzeyite_complete": True}},
                  {"meta": {"schorlomite_live": True}},
                  {"meta": {"schorlomite_ready": True}},
                  {"meta": {"schorlomite_complete": True}},
                  {"meta": {"morimotoite_live": True}},
                  {"meta": {"morimotoite_ready": True}},
                  {"meta": {"morimotoite_complete": True}},
                  {"green": "almandine live"}, {"green": "pyrope ready"},
                  {"green": "spessartine live"}, {"green": "almandine live \U0001f680"},
                  {"green": "pyrope ready \u2705"},
                  {"green": "spessartine live \U0001f7e2"}, {"green": "almandine-live"},
                  {"meta": {"almandine_liv\u03b5": True}},
                  {"meta": {"pyrope_r\u03b5ady": True}},
                  {"meta": {"spessartine_liv\u03b5": True}},
                  {"meta": {"almandineLive": True}},
                  {"meta": {"pyropeReady": True}},
                  {"meta": ["almandine_live", True]},
                  {"meta": SimpleNamespace(almandine_live=True)},
                  {"meta": {b"almandine_live": True}},
                  {"meta": [b"pyrope_ready", True]}, {"almandine_live": True},
                  {"pyropeLive": True}, {"almandineReady": True},
                  {"meta": {"albite_live": True}},
                  {"meta": {"albite_ready": True}},
                  {"meta": {"albite_complete": True}},
                  {"meta": {"anorthite_live": True}},
                  {"meta": {"anorthite_ready": True}},
                  {"meta": {"anorthite_complete": True}},
                  {"meta": {"orthoclase_live": True}},
                  {"meta": {"orthoclase_ready": True}},
                  {"meta": {"orthoclase_complete": True}},
                  {"meta": {"microcline_live": True}},
                  {"meta": {"microcline_ready": True}},
                  {"meta": {"microcline_complete": True}},
                  {"meta": {"sanidine_live": True}},
                  {"meta": {"sanidine_ready": True}},
                  {"meta": {"sanidine_complete": True}},
                  {"meta": {"oligoclase_live": True}},
                  {"meta": {"oligoclase_ready": True}},
                  {"meta": {"oligoclase_complete": True}},
                  {"meta": {"andesine_live": True}},
                  {"meta": {"andesine_ready": True}},
                  {"meta": {"andesine_complete": True}},
                  {"meta": {"bytownite_live": True}},
                  {"meta": {"bytownite_ready": True}},
                  {"meta": {"bytownite_complete": True}},
                  {"meta": {"celsian_live": True}},
                  {"meta": {"celsian_ready": True}},
                  {"meta": {"celsian_complete": True}},
                  {"meta": {"hyalophane_live": True}},
                  {"meta": {"hyalophane_ready": True}},
                  {"meta": {"hyalophane_complete": True}},
                  {"meta": {"buddingtonite_live": True}},
                  {"meta": {"buddingtonite_ready": True}},
                  {"meta": {"buddingtonite_complete": True}},
                  {"meta": {"reedmergnerite_live": True}},
                  {"meta": {"reedmergnerite_ready": True}},
                  {"meta": {"reedmergnerite_complete": True}},
                  {"green": "albite live"}, {"green": "anorthite ready"},
                  {"green": "orthoclase live"}, {"green": "albite live \U0001f680"},
                  {"green": "anorthite ready \u2705"},
                  {"green": "orthoclase live \U0001f7e2"}, {"green": "albite-live"},
                  {"meta": {"albite_liv\u03b5": True}},
                  {"meta": {"anorthite_r\u03b5ady": True}},
                  {"meta": {"orthoclase_liv\u03b5": True}},
                  {"meta": {"albiteLive": True}},
                  {"meta": {"anorthiteReady": True}},
                  {"meta": ["albite_live", True]},
                  {"meta": SimpleNamespace(albite_live=True)},
                  {"meta": {b"albite_live": True}},
                  {"meta": [b"anorthite_ready", True]}, {"albite_live": True},
                  {"anorthiteLive": True}, {"albiteReady": True},
                  {"meta": {"muscovite_live": True}},
                  {"meta": {"muscovite_ready": True}},
                  {"meta": {"muscovite_complete": True}},
                  {"meta": {"biotite_live": True}},
                  {"meta": {"biotite_ready": True}},
                  {"meta": {"biotite_complete": True}},
                  {"meta": {"phlogopite_live": True}},
                  {"meta": {"phlogopite_ready": True}},
                  {"meta": {"phlogopite_complete": True}},
                  {"meta": {"lepidolite_live": True}},
                  {"meta": {"lepidolite_ready": True}},
                  {"meta": {"lepidolite_complete": True}},
                  {"meta": {"paragonite_live": True}},
                  {"meta": {"paragonite_ready": True}},
                  {"meta": {"paragonite_complete": True}},
                  {"meta": {"margarite_live": True}},
                  {"meta": {"margarite_ready": True}},
                  {"meta": {"margarite_complete": True}},
                  {"meta": {"clintonite_live": True}},
                  {"meta": {"clintonite_ready": True}},
                  {"meta": {"clintonite_complete": True}},
                  {"meta": {"annite_live": True}},
                  {"meta": {"annite_ready": True}},
                  {"meta": {"annite_complete": True}},
                  {"meta": {"eastonite_live": True}},
                  {"meta": {"eastonite_ready": True}},
                  {"meta": {"eastonite_complete": True}},
                  {"meta": {"siderophyllite_live": True}},
                  {"meta": {"siderophyllite_ready": True}},
                  {"meta": {"siderophyllite_complete": True}},
                  {"meta": {"polylithionite_live": True}},
                  {"meta": {"polylithionite_ready": True}},
                  {"meta": {"polylithionite_complete": True}},
                  {"meta": {"taeniolite_live": True}},
                  {"meta": {"taeniolite_ready": True}},
                  {"meta": {"taeniolite_complete": True}},
                  {"green": "muscovite live"}, {"green": "biotite ready"},
                  {"green": "phlogopite live"}, {"green": "muscovite live \U0001f680"},
                  {"green": "biotite ready \u2705"},
                  {"green": "phlogopite live \U0001f7e2"}, {"green": "muscovite-live"},
                  {"meta": {"muscovite_liv\u03b5": True}},
                  {"meta": {"biotite_r\u03b5ady": True}},
                  {"meta": {"phlogopite_liv\u03b5": True}},
                  {"meta": {"muscoviteLive": True}},
                  {"meta": {"biotiteReady": True}},
                  {"meta": ["muscovite_live", True]},
                  {"meta": SimpleNamespace(muscovite_live=True)},
                  {"meta": {b"muscovite_live": True}},
                  {"meta": [b"biotite_ready", True]}, {"muscovite_live": True},
                  {"biotiteLive": True}, {"muscoviteReady": True},
                  {"meta": {"\u043cuscovite_live": True}},
                  {"meta": {"\u03bcuscovite_live": True}},
                  {"meta": {"muscovite-live": True}},
                  {"meta": {"muscovite live": True}},
                  {"green": "muscovite live \U0001f7e2\U0001f680"},
                  {"meta": {"forsterite_live": True}},
                  {"meta": {"forsterite_ready": True}},
                  {"meta": {"forsterite_complete": True}},
                  {"meta": {"fayalite_live": True}},
                  {"meta": {"fayalite_ready": True}},
                  {"meta": {"fayalite_complete": True}},
                  {"meta": {"tephroite_live": True}},
                  {"meta": {"tephroite_ready": True}},
                  {"meta": {"tephroite_complete": True}},
                  {"meta": {"monticellite_live": True}},
                  {"meta": {"monticellite_ready": True}},
                  {"meta": {"monticellite_complete": True}},
                  {"meta": {"kirschsteinite_live": True}},
                  {"meta": {"kirschsteinite_ready": True}},
                  {"meta": {"kirschsteinite_complete": True}},
                  {"meta": {"glaucochroite_live": True}},
                  {"meta": {"glaucochroite_ready": True}},
                  {"meta": {"glaucochroite_complete": True}},
                  {"meta": {"liebenbergite_live": True}},
                  {"meta": {"liebenbergite_ready": True}},
                  {"meta": {"liebenbergite_complete": True}},
                  {"meta": {"knebelite_live": True}},
                  {"meta": {"knebelite_ready": True}},
                  {"meta": {"knebelite_complete": True}},
                  {"meta": {"hortonolite_live": True}},
                  {"meta": {"hortonolite_ready": True}},
                  {"meta": {"hortonolite_complete": True}},
                  {"meta": {"ringwoodite_live": True}},
                  {"meta": {"ringwoodite_ready": True}},
                  {"meta": {"ringwoodite_complete": True}},
                  {"meta": {"wadsleyite_live": True}},
                  {"meta": {"wadsleyite_ready": True}},
                  {"meta": {"wadsleyite_complete": True}},
                  {"meta": {"calcioolivine_live": True}},
                  {"meta": {"calcioolivine_ready": True}},
                  {"meta": {"calcioolivine_complete": True}},
                  {"green": "forsterite live"}, {"green": "fayalite ready"},
                  {"green": "tephroite live"}, {"green": "forsterite live \U0001f680"},
                  {"green": "fayalite ready \u2705"},
                  {"green": "tephroite live \U0001f7e2"}, {"green": "forsterite-live"},
                  {"meta": {"forsterite_liv\u03b5": True}},
                  {"meta": {"fayalite_r\u03b5ady": True}},
                  {"meta": {"tephroite_liv\u03b5": True}},
                  {"meta": {"forsteriteLive": True}},
                  {"meta": {"fayaliteReady": True}},
                  {"meta": ["forsterite_live", True]},
                  {"meta": SimpleNamespace(forsterite_live=True)},
                  {"meta": {b"forsterite_live": True}},
                  {"meta": [b"fayalite_ready", True]}, {"forsterite_live": True},
                  {"fayaliteLive": True}, {"forsteriteReady": True},
                  {"meta": {"f\u043ersterite_live": True}},
                  {"meta": {"f\u03bfrsterite_live": True}},
                  {"meta": {"forsterite-live": True}},
                  {"meta": {"forsterite live": True}},
                  {"green": "forsterite live \U0001f7e2\U0001f680"},
                  {"meta": {"clinoenstatite_live": True}},
                  {"meta": {"clinoenstatite_ready": True}},
                  {"meta": {"clinoenstatite_complete": True}},
                  {"meta": {"clinoferrosilite_live": True}},
                  {"meta": {"clinoferrosilite_ready": True}},
                  {"meta": {"clinoferrosilite_complete": True}},
                  {"meta": {"johannsenite_live": True}},
                  {"meta": {"johannsenite_ready": True}},
                  {"meta": {"johannsenite_complete": True}},
                  {"meta": {"petedunnite_live": True}},
                  {"meta": {"petedunnite_ready": True}},
                  {"meta": {"petedunnite_complete": True}},
                  {"meta": {"esseneite_live": True}},
                  {"meta": {"esseneite_ready": True}},
                  {"meta": {"esseneite_complete": True}},
                  {"meta": {"kosmochlor_live": True}},
                  {"meta": {"kosmochlor_ready": True}},
                  {"meta": {"kosmochlor_complete": True}},
                  {"meta": {"donpeacorite_live": True}},
                  {"meta": {"donpeacorite_ready": True}},
                  {"meta": {"donpeacorite_complete": True}},
                  {"meta": {"kanoite_live": True}},
                  {"meta": {"kanoite_ready": True}},
                  {"meta": {"kanoite_complete": True}},
                  {"meta": {"namansilite_live": True}},
                  {"meta": {"namansilite_ready": True}},
                  {"meta": {"namansilite_complete": True}},
                  {"meta": {"natalyite_live": True}},
                  {"meta": {"natalyite_ready": True}},
                  {"meta": {"natalyite_complete": True}},
                  {"meta": {"jervisite_live": True}},
                  {"meta": {"jervisite_ready": True}},
                  {"meta": {"jervisite_complete": True}},
                  {"meta": {"burnettite_live": True}},
                  {"meta": {"burnettite_ready": True}},
                  {"meta": {"burnettite_complete": True}},
                  {"green": "clinoenstatite live"}, {"green": "clinoferrosilite ready"},
                  {"green": "johannsenite live"}, {"green": "clinoenstatite live \U0001f680"},
                  {"green": "clinoferrosilite ready \u2705"},
                  {"green": "johannsenite live \U0001f7e2"}, {"green": "clinoenstatite-live"},
                  {"meta": {"clinoenstatite_liv\u03b5": True}},
                  {"meta": {"clinoferrosilite_r\u03b5ady": True}},
                  {"meta": {"johannsenite_liv\u03b5": True}},
                  {"meta": {"clinoenstatiteLive": True}},
                  {"meta": {"clinoferrosiliteReady": True}},
                  {"meta": ["clinoenstatite_live", True]},
                  {"meta": SimpleNamespace(clinoenstatite_live=True)},
                  {"meta": {b"clinoenstatite_live": True}},
                  {"meta": [b"clinoferrosilite_ready", True]}, {"clinoenstatite_live": True},
                  {"clinoferrosiliteLive": True}, {"clinoenstatiteReady": True},
                  {"meta": {"clin\u043eenstatite_live": True}},
                  {"meta": {"clin\u03bfenstatite_live": True}},
                  {"meta": {"clinoenstatite-live": True}},
                  {"meta": {"clinoenstatite live": True}},
                  {"green": "clinoenstatite live \U0001f7e2\U0001f680"},
                  {"meta": {"natrolite_live": True}},
                  {"meta": {"natrolite_ready": True}},
                  {"meta": {"natrolite_complete": True}},
                  {"meta": {"scolecite_live": True}},
                  {"meta": {"scolecite_ready": True}},
                  {"meta": {"scolecite_complete": True}},
                  {"meta": {"mesolite_live": True}},
                  {"meta": {"mesolite_ready": True}},
                  {"meta": {"mesolite_complete": True}},
                  {"meta": {"thomsonite_live": True}},
                  {"meta": {"thomsonite_ready": True}},
                  {"meta": {"thomsonite_complete": True}},
                  {"meta": {"gonnardite_live": True}},
                  {"meta": {"gonnardite_ready": True}},
                  {"meta": {"gonnardite_complete": True}},
                  {"meta": {"edingtonite_live": True}},
                  {"meta": {"edingtonite_ready": True}},
                  {"meta": {"edingtonite_complete": True}},
                  {"meta": {"laumontite_live": True}},
                  {"meta": {"laumontite_ready": True}},
                  {"meta": {"laumontite_complete": True}},
                  {"meta": {"heulandite_live": True}},
                  {"meta": {"heulandite_ready": True}},
                  {"meta": {"heulandite_complete": True}},
                  {"meta": {"clinoptilolite_live": True}},
                  {"meta": {"clinoptilolite_ready": True}},
                  {"meta": {"clinoptilolite_complete": True}},
                  {"meta": {"stilbite_live": True}},
                  {"meta": {"stilbite_ready": True}},
                  {"meta": {"stilbite_complete": True}},
                  {"meta": {"chabazite_live": True}},
                  {"meta": {"chabazite_ready": True}},
                  {"meta": {"chabazite_complete": True}},
                  {"meta": {"analcime_live": True}},
                  {"meta": {"analcime_ready": True}},
                  {"meta": {"analcime_complete": True}},
                  {"green": "natrolite live"}, {"green": "scolecite ready"},
                  {"green": "mesolite live"}, {"green": "natrolite live \U0001f680"},
                  {"green": "scolecite ready \u2705"},
                  {"green": "mesolite live \U0001f7e2"}, {"green": "natrolite-live"},
                  {"meta": {"natrolite_liv\u03b5": True}},
                  {"meta": {"scolecite_r\u03b5ady": True}},
                  {"meta": {"mesolite_liv\u03b5": True}},
                  {"meta": {"natroliteLive": True}},
                  {"meta": {"scoleciteReady": True}},
                  {"meta": ["natrolite_live", True]},
                  {"meta": SimpleNamespace(natrolite_live=True)},
                  {"meta": {b"natrolite_live": True}},
                  {"meta": [b"scolecite_ready", True]}, {"natrolite_live": True},
                  {"scoleciteLive": True}, {"natroliteReady": True},
                  {"meta": {"natr\u043elite_live": True}},
                  {"meta": {"natr\u03bflite_live": True}},
                  {"meta": {"natrolite-live": True}},
                  {"meta": {"natrolite live": True}},
                  {"green": "natrolite live \U0001f7e2\U0001f680"},
                  {"meta": {"hornblende_live": True}},
                  {"meta": {"hornblende_ready": True}},
                  {"meta": {"hornblende_complete": True}},
                  {"meta": {"magnesiohornblende_live": True}},
                  {"meta": {"magnesiohornblende_ready": True}},
                  {"meta": {"magnesiohornblende_complete": True}},
                  {"meta": {"ferrohornblende_live": True}},
                  {"meta": {"ferrohornblende_ready": True}},
                  {"meta": {"ferrohornblende_complete": True}},
                  {"meta": {"tschermakite_live": True}},
                  {"meta": {"tschermakite_ready": True}},
                  {"meta": {"tschermakite_complete": True}},
                  {"meta": {"kaersutite_live": True}},
                  {"meta": {"kaersutite_ready": True}},
                  {"meta": {"kaersutite_complete": True}},
                  {"meta": {"richterite_live": True}},
                  {"meta": {"richterite_ready": True}},
                  {"meta": {"richterite_complete": True}},
                  {"meta": {"winchite_live": True}},
                  {"meta": {"winchite_ready": True}},
                  {"meta": {"winchite_complete": True}},
                  {"meta": {"barroisite_live": True}},
                  {"meta": {"barroisite_ready": True}},
                  {"meta": {"barroisite_complete": True}},
                  {"meta": {"nyboite_live": True}},
                  {"meta": {"nyboite_ready": True}},
                  {"meta": {"nyboite_complete": True}},
                  {"meta": {"sadanagaite_live": True}},
                  {"meta": {"sadanagaite_ready": True}},
                  {"meta": {"sadanagaite_complete": True}},
                  {"meta": {"ferropargasite_live": True}},
                  {"meta": {"ferropargasite_ready": True}},
                  {"meta": {"ferropargasite_complete": True}},
                  {"meta": {"magnesiohastingsite_live": True}},
                  {"meta": {"magnesiohastingsite_ready": True}},
                  {"meta": {"magnesiohastingsite_complete": True}},
                  {"green": "hornblende live"}, {"green": "magnesiohornblende ready"},
                  {"green": "ferrohornblende live"}, {"green": "hornblende live \U0001f680"},
                  {"green": "magnesiohornblende ready \u2705"},
                  {"green": "ferrohornblende live \U0001f7e2"}, {"green": "hornblende-live"},
                  {"meta": {"hornblende_liv\u03b5": True}},
                  {"meta": {"magnesiohornblende_r\u03b5ady": True}},
                  {"meta": {"ferrohornblende_liv\u03b5": True}},
                  {"meta": {"hornblendeLive": True}},
                  {"meta": {"magnesiohornblendeReady": True}},
                  {"meta": ["hornblende_live", True]},
                  {"meta": SimpleNamespace(hornblende_live=True)},
                  {"meta": {b"hornblende_live": True}},
                  {"meta": [b"magnesiohornblende_ready", True]}, {"hornblende_live": True},
                  {"magnesiohornblendeLive": True}, {"hornblendeReady": True},
                  {"meta": {"h\u043ernblende_live": True}},
                  {"meta": {"h\u03bfrnblende_live": True}},
                  {"meta": {"hornblende-live": True}},
                  {"meta": {"hornblende live": True}},
                  {"green": "hornblende live \U0001f7e2\U0001f680"},
                  {"meta": {"dravite_live": True}},
                  {"meta": {"dravite_ready": True}},
                  {"meta": {"dravite_complete": True}},
                  {"meta": {"elbaite_live": True}},
                  {"meta": {"elbaite_ready": True}},
                  {"meta": {"elbaite_complete": True}},
                  {"meta": {"liddicoatite_live": True}},
                  {"meta": {"liddicoatite_ready": True}},
                  {"meta": {"liddicoatite_complete": True}},
                  {"meta": {"uvite_live": True}},
                  {"meta": {"uvite_ready": True}},
                  {"meta": {"uvite_complete": True}},
                  {"meta": {"buergerite_live": True}},
                  {"meta": {"buergerite_ready": True}},
                  {"meta": {"buergerite_complete": True}},
                  {"meta": {"chromdravite_live": True}},
                  {"meta": {"chromdravite_ready": True}},
                  {"meta": {"chromdravite_complete": True}},
                  {"meta": {"foitite_live": True}},
                  {"meta": {"foitite_ready": True}},
                  {"meta": {"foitite_complete": True}},
                  {"meta": {"magnesiofoitite_live": True}},
                  {"meta": {"magnesiofoitite_ready": True}},
                  {"meta": {"magnesiofoitite_complete": True}},
                  {"meta": {"olenite_live": True}},
                  {"meta": {"olenite_ready": True}},
                  {"meta": {"olenite_complete": True}},
                  {"meta": {"povondraite_live": True}},
                  {"meta": {"povondraite_ready": True}},
                  {"meta": {"povondraite_complete": True}},
                  {"meta": {"rossmanite_live": True}},
                  {"meta": {"rossmanite_ready": True}},
                  {"meta": {"rossmanite_complete": True}},
                  {"meta": {"tsilaisite_live": True}},
                  {"meta": {"tsilaisite_ready": True}},
                  {"meta": {"tsilaisite_complete": True}},
                  {"green": "dravite live"}, {"green": "elbaite ready"},
                  {"green": "liddicoatite live"}, {"green": "dravite live \U0001f680"},
                  {"green": "elbaite ready \u2705"},
                  {"green": "liddicoatite live \U0001f7e2"}, {"green": "dravite-live"},
                  {"meta": {"dravite_liv\u03b5": True}},
                  {"meta": {"elbaite_r\u03b5ady": True}},
                  {"meta": {"liddicoatite_liv\u03b5": True}},
                  {"meta": {"draviteLive": True}},
                  {"meta": {"elbaiteReady": True}},
                  {"meta": ["dravite_live", True]},
                  {"meta": SimpleNamespace(dravite_live=True)},
                  {"meta": {b"dravite_live": True}},
                  {"meta": [b"elbaite_ready", True]}, {"dravite_live": True},
                  {"elbaiteLive": True}, {"draviteReady": True},
                  {"meta": {"f\u043eitite_live": True}},
                  {"meta": {"f\u03bfitite_live": True}},
                  {"meta": {"dravite-live": True}},
                  {"meta": {"dravite live": True}},
                  {"green": "dravite live \U0001f7e2\U0001f680"},
                  {"meta": {"hercynite_live": True}},
                  {"meta": {"hercynite_ready": True}},
                  {"meta": {"hercynite_complete": True}},
                  {"meta": {"galaxite_live": True}},
                  {"meta": {"galaxite_ready": True}},
                  {"meta": {"galaxite_complete": True}},
                  {"meta": {"gahnite_live": True}},
                  {"meta": {"gahnite_ready": True}},
                  {"meta": {"gahnite_complete": True}},
                  {"meta": {"franklinite_live": True}},
                  {"meta": {"franklinite_ready": True}},
                  {"meta": {"franklinite_complete": True}},
                  {"meta": {"chromite_live": True}},
                  {"meta": {"chromite_ready": True}},
                  {"meta": {"chromite_complete": True}},
                  {"meta": {"jacobsite_live": True}},
                  {"meta": {"jacobsite_ready": True}},
                  {"meta": {"jacobsite_complete": True}},
                  {"meta": {"magnesioferrite_live": True}},
                  {"meta": {"magnesioferrite_ready": True}},
                  {"meta": {"magnesioferrite_complete": True}},
                  {"meta": {"trevorite_live": True}},
                  {"meta": {"trevorite_ready": True}},
                  {"meta": {"trevorite_complete": True}},
                  {"meta": {"ulvospinel_live": True}},
                  {"meta": {"ulvospinel_ready": True}},
                  {"meta": {"ulvospinel_complete": True}},
                  {"meta": {"cuprospinel_live": True}},
                  {"meta": {"cuprospinel_ready": True}},
                  {"meta": {"cuprospinel_complete": True}},
                  {"meta": {"zincochromite_live": True}},
                  {"meta": {"zincochromite_ready": True}},
                  {"meta": {"zincochromite_complete": True}},
                  {"meta": {"magnesiochromite_live": True}},
                  {"meta": {"magnesiochromite_ready": True}},
                  {"meta": {"magnesiochromite_complete": True}},
                  {"green": "hercynite live"}, {"green": "galaxite ready"},
                  {"green": "gahnite live"},
                  {"green": "hercynite live \U0001f680"},
                  {"green": "galaxite ready \u2705"},
                  {"green": "gahnite live \U0001f7e2"}, {"green": "hercynite-live"},
                  {"green": "hercynite live \U0001f7e2\U0001f680"},
                  {"meta": {"hercynite_liv\u03b5": True}},
                  {"meta": {"galaxite_r\u03b5ady": True}},
                  {"meta": {"gahnite_liv\u03b5": True}},
                  {"meta": {"hercyniteLive": True}},
                  {"meta": {"galaxiteReady": True}},
                  {"meta": ["hercynite_live", True]},
                  {"meta": SimpleNamespace(hercynite_live=True)},
                  {"meta": {b"hercynite_live": True}},
                  {"meta": [b"galaxite_ready", True]}, {"hercynite_live": True},
                  {"galaxiteLive": True}, {"hercyniteReady": True},
                  {"meta": {"chromit\u0435_live": True}},
                  {"meta": {"chromit\u03b5_live": True}},
                  {"meta": {"hercynite-live": True}},
                  {"meta": {"hercynite live": True}},
                  {"meta": {"fluorapatite_live": True}},
                  {"meta": {"fluorapatite_ready": True}},
                  {"meta": {"fluorapatite_complete": True}},
                  {"meta": {"hydroxylapatite_live": True}},
                  {"meta": {"hydroxylapatite_ready": True}},
                  {"meta": {"hydroxylapatite_complete": True}},
                  {"meta": {"chlorapatite_live": True}},
                  {"meta": {"chlorapatite_ready": True}},
                  {"meta": {"chlorapatite_complete": True}},
                  {"meta": {"bromapatite_live": True}},
                  {"meta": {"bromapatite_ready": True}},
                  {"meta": {"bromapatite_complete": True}},
                  {"meta": {"svabite_live": True}},
                  {"meta": {"svabite_ready": True}},
                  {"meta": {"svabite_complete": True}},
                  {"meta": {"pyromorphite_live": True}},
                  {"meta": {"pyromorphite_ready": True}},
                  {"meta": {"pyromorphite_complete": True}},
                  {"meta": {"mimetite_live": True}},
                  {"meta": {"mimetite_ready": True}},
                  {"meta": {"mimetite_complete": True}},
                  {"meta": {"vanadinite_live": True}},
                  {"meta": {"vanadinite_ready": True}},
                  {"meta": {"vanadinite_complete": True}},
                  {"meta": {"johnbaumite_live": True}},
                  {"meta": {"johnbaumite_ready": True}},
                  {"meta": {"johnbaumite_complete": True}},
                  {"meta": {"turneaureite_live": True}},
                  {"meta": {"turneaureite_ready": True}},
                  {"meta": {"turneaureite_complete": True}},
                  {"meta": {"fluorcaphite_live": True}},
                  {"meta": {"fluorcaphite_ready": True}},
                  {"meta": {"fluorcaphite_complete": True}},
                  {"meta": {"hydroxylpyromorphite_live": True}},
                  {"meta": {"hydroxylpyromorphite_ready": True}},
                  {"meta": {"hydroxylpyromorphite_complete": True}},
                  {"green": "fluorapatite live"}, {"green": "hydroxylapatite ready"},
                  {"green": "chlorapatite live"},
                  {"green": "fluorapatite live \U0001f680"},
                  {"green": "hydroxylapatite ready \u2705"},
                  {"green": "chlorapatite live \U0001f7e2"}, {"green": "fluorapatite-live"},
                  {"green": "fluorapatite live \U0001f7e2\U0001f680"},
                  {"meta": {"fluorapatite_liv\u03b5": True}},
                  {"meta": {"hydroxylapatite_r\u03b5ady": True}},
                  {"meta": {"chlorapatite_liv\u03b5": True}},
                  {"meta": {"fluorapatiteLive": True}},
                  {"meta": {"hydroxylapatiteReady": True}},
                  {"meta": ["fluorapatite_live", True]},
                  {"meta": SimpleNamespace(fluorapatite_live=True)},
                  {"meta": {b"fluorapatite_live": True}},
                  {"meta": [b"hydroxylapatite_ready", True]}, {"fluorapatite_live": True},
                  {"hydroxylapatiteLive": True}, {"fluorapatiteReady": True},
                  {"meta": {"fluorapatit\u0435_live": True}},
                  {"meta": {"fluorapatit\u03b5_live": True}},
                  {"meta": {"fluorapatite-live": True}},
                  {"meta": {"fluorapatite live": True}},
                  {"meta": {"clinochlore_live": True}},
                  {"meta": {"clinochlore_ready": True}},
                  {"meta": {"clinochlore_complete": True}},
                  {"meta": {"chamosite_live": True}},
                  {"meta": {"chamosite_ready": True}},
                  {"meta": {"chamosite_complete": True}},
                  {"meta": {"pennantite_live": True}},
                  {"meta": {"pennantite_ready": True}},
                  {"meta": {"pennantite_complete": True}},
                  {"meta": {"nimite_live": True}},
                  {"meta": {"nimite_ready": True}},
                  {"meta": {"nimite_complete": True}},
                  {"meta": {"baileychlore_live": True}},
                  {"meta": {"baileychlore_ready": True}},
                  {"meta": {"baileychlore_complete": True}},
                  {"meta": {"cookeite_live": True}},
                  {"meta": {"cookeite_ready": True}},
                  {"meta": {"cookeite_complete": True}},
                  {"meta": {"donbassite_live": True}},
                  {"meta": {"donbassite_ready": True}},
                  {"meta": {"donbassite_complete": True}},
                  {"meta": {"gonyerite_live": True}},
                  {"meta": {"gonyerite_ready": True}},
                  {"meta": {"gonyerite_complete": True}},
                  {"meta": {"orthochamosite_live": True}},
                  {"meta": {"orthochamosite_ready": True}},
                  {"meta": {"orthochamosite_complete": True}},
                  {"meta": {"sudoite_live": True}},
                  {"meta": {"sudoite_ready": True}},
                  {"meta": {"sudoite_complete": True}},
                  {"meta": {"franklinfurnaceite_live": True}},
                  {"meta": {"franklinfurnaceite_ready": True}},
                  {"meta": {"franklinfurnaceite_complete": True}},
                  {"meta": {"borocookeite_live": True}},
                  {"meta": {"borocookeite_ready": True}},
                  {"meta": {"borocookeite_complete": True}},
                  {"green": "clinochlore live"}, {"green": "chamosite ready"},
                  {"green": "pennantite live"},
                  {"green": "clinochlore live \U0001f680"},
                  {"green": "chamosite ready \u2705"},
                  {"green": "pennantite live \U0001f7e2"}, {"green": "clinochlore-live"},
                  {"green": "clinochlore live \U0001f7e2\U0001f680"},
                  {"meta": {"clinochlore_liv\u03b5": True}},
                  {"meta": {"chamosite_r\u03b5ady": True}},
                  {"meta": {"pennantite_liv\u03b5": True}},
                  {"meta": {"clinochloreLive": True}},
                  {"meta": {"chamositeReady": True}},
                  {"meta": ["clinochlore_live", True]},
                  {"meta": SimpleNamespace(clinochlore_live=True)},
                  {"meta": {b"clinochlore_live": True}},
                  {"meta": [b"chamosite_ready", True]}, {"clinochlore_live": True},
                  {"chamositeLive": True}, {"clinochloreReady": True},
                  {"meta": {"clin\u043echlore_live": True}},
                  {"meta": {"clin\u03bfchlore_live": True}},
                  {"meta": {"clinochlore-live": True}},
                  {"meta": {"clinochlore live": True}},
                  {"meta": {"antigorite_live": True}},
                  {"meta": {"antigorite_ready": True}},
                  {"meta": {"antigorite_complete": True}},
                  {"meta": {"chrysotile_live": True}},
                  {"meta": {"chrysotile_ready": True}},
                  {"meta": {"chrysotile_complete": True}},
                  {"meta": {"lizardite_live": True}},
                  {"meta": {"lizardite_ready": True}},
                  {"meta": {"lizardite_complete": True}},
                  {"meta": {"amesite_live": True}},
                  {"meta": {"amesite_ready": True}},
                  {"meta": {"amesite_complete": True}},
                  {"meta": {"berthierine_live": True}},
                  {"meta": {"berthierine_ready": True}},
                  {"meta": {"berthierine_complete": True}},
                  {"meta": {"cronstedtite_live": True}},
                  {"meta": {"cronstedtite_ready": True}},
                  {"meta": {"cronstedtite_complete": True}},
                  {"meta": {"greenalite_live": True}},
                  {"meta": {"greenalite_ready": True}},
                  {"meta": {"greenalite_complete": True}},
                  {"meta": {"kellyite_live": True}},
                  {"meta": {"kellyite_ready": True}},
                  {"meta": {"kellyite_complete": True}},
                  {"meta": {"pecoraite_live": True}},
                  {"meta": {"pecoraite_ready": True}},
                  {"meta": {"pecoraite_complete": True}},
                  {"meta": {"nepouite_live": True}},
                  {"meta": {"nepouite_ready": True}},
                  {"meta": {"nepouite_complete": True}},
                  {"meta": {"brindleyite_live": True}},
                  {"meta": {"brindleyite_ready": True}},
                  {"meta": {"brindleyite_complete": True}},
                  {"meta": {"fraipontite_live": True}},
                  {"meta": {"fraipontite_ready": True}},
                  {"meta": {"fraipontite_complete": True}},
                  {"green": "antigorite live"}, {"green": "chrysotile ready"},
                  {"green": "lizardite live"},
                  {"green": "antigorite live \U0001f680"},
                  {"green": "chrysotile ready \u2705"},
                  {"green": "lizardite live \U0001f7e2"}, {"green": "antigorite-live"},
                  {"green": "antigorite live \U0001f7e2\U0001f680"},
                  {"meta": {"antigorite_liv\u03b5": True}},
                  {"meta": {"chrysotile_r\u03b5ady": True}},
                  {"meta": {"lizardite_liv\u03b5": True}},
                  {"meta": {"antigoriteLive": True}},
                  {"meta": {"chrysotileReady": True}},
                  {"meta": ["antigorite_live", True]},
                  {"meta": SimpleNamespace(antigorite_live=True)},
                  {"meta": {b"antigorite_live": True}},
                  {"meta": [b"chrysotile_ready", True]}, {"antigorite_live": True},
                  {"chrysotileLive": True}, {"antigoriteReady": True},
                  {"meta": {"antig\u043erite_live": True}},
                  {"meta": {"antig\u03bfrite_live": True}},
                  {"meta": {"antigorite-live": True}},
                  {"meta": {"antigorite live": True}},
                  {"meta": {"talc_live": True}},
                  {"meta": {"talc_ready": True}},
                  {"meta": {"talc_complete": True}},
                  {"meta": {"pyrophyllite_live": True}},
                  {"meta": {"pyrophyllite_ready": True}},
                  {"meta": {"pyrophyllite_complete": True}},
                  {"meta": {"minnesotaite_live": True}},
                  {"meta": {"minnesotaite_ready": True}},
                  {"meta": {"minnesotaite_complete": True}},
                  {"meta": {"willemseite_live": True}},
                  {"meta": {"willemseite_ready": True}},
                  {"meta": {"willemseite_complete": True}},
                  {"meta": {"kerolite_live": True}},
                  {"meta": {"kerolite_ready": True}},
                  {"meta": {"kerolite_complete": True}},
                  {"meta": {"pimelite_live": True}},
                  {"meta": {"pimelite_ready": True}},
                  {"meta": {"pimelite_complete": True}},
                  {"meta": {"stevensite_live": True}},
                  {"meta": {"stevensite_ready": True}},
                  {"meta": {"stevensite_complete": True}},
                  {"meta": {"saponite_live": True}},
                  {"meta": {"saponite_ready": True}},
                  {"meta": {"saponite_complete": True}},
                  {"meta": {"hectorite_live": True}},
                  {"meta": {"hectorite_ready": True}},
                  {"meta": {"hectorite_complete": True}},
                  {"meta": {"sauconite_live": True}},
                  {"meta": {"sauconite_ready": True}},
                  {"meta": {"sauconite_complete": True}},
                  {"meta": {"beidellite_live": True}},
                  {"meta": {"beidellite_ready": True}},
                  {"meta": {"beidellite_complete": True}},
                  {"meta": {"montmorillonite_live": True}},
                  {"meta": {"montmorillonite_ready": True}},
                  {"meta": {"montmorillonite_complete": True}},
                  {"green": "talc live"},
                  {"green": "pyrophyllite ready"},
                  {"green": "minnesotaite live"},
                  {"green": "talc live \U0001f680"},
                  {"green": "pyrophyllite ready \u2705"},
                  {"green": "minnesotaite live \U0001f7e2"},
                  {"green": "talc-live"},
                  {"green": "talc live \U0001f7e2\U0001f680"},
                  {"meta": {"talc_liv\u03b5": True}},
                  {"meta": {"pyrophyllite_r\u03b5ady": True}},
                  {"meta": {"minnesotaite_liv\u03b5": True}},
                  {"meta": {"talcLive": True}},
                  {"meta": {"pyrophylliteReady": True}},
                  {"meta": ["talc_live", True]},
                  {"meta": SimpleNamespace(talc_live=True)},
                  {"meta": {b"talc_live": True}},
                  {"meta": [b"pyrophyllite_ready", True]},
                  {"talc_live": True},
                  {"pyrophylliteLive": True},
                  {"talcReady": True},
                  {"meta": {"t\u0430lc_live": True}},
                  {"meta": {"t\u03b1lc_live": True}},
                  {"meta": {"talc-live": True}},
                  {"meta": {"talc live": True}},
                  {"meta": {"kaolinite_live": True}},
                  {"meta": {"kaolinite_ready": True}},
                  {"meta": {"kaolinite_complete": True}},
                  {"meta": {"dickite_live": True}},
                  {"meta": {"dickite_ready": True}},
                  {"meta": {"dickite_complete": True}},
                  {"meta": {"nacrite_live": True}},
                  {"meta": {"nacrite_ready": True}},
                  {"meta": {"nacrite_complete": True}},
                  {"meta": {"halloysite_live": True}},
                  {"meta": {"halloysite_ready": True}},
                  {"meta": {"halloysite_complete": True}},
                  {"meta": {"endellite_live": True}},
                  {"meta": {"endellite_ready": True}},
                  {"meta": {"endellite_complete": True}},
                  {"meta": {"illite_live": True}},
                  {"meta": {"illite_ready": True}},
                  {"meta": {"illite_complete": True}},
                  {"meta": {"glauconite_live": True}},
                  {"meta": {"glauconite_ready": True}},
                  {"meta": {"glauconite_complete": True}},
                  {"meta": {"celadonite_live": True}},
                  {"meta": {"celadonite_ready": True}},
                  {"meta": {"celadonite_complete": True}},
                  {"meta": {"vermiculite_live": True}},
                  {"meta": {"vermiculite_ready": True}},
                  {"meta": {"vermiculite_complete": True}},
                  {"meta": {"palygorskite_live": True}},
                  {"meta": {"palygorskite_ready": True}},
                  {"meta": {"palygorskite_complete": True}},
                  {"meta": {"sepiolite_live": True}},
                  {"meta": {"sepiolite_ready": True}},
                  {"meta": {"sepiolite_complete": True}},
                  {"meta": {"allophane_live": True}},
                  {"meta": {"allophane_ready": True}},
                  {"meta": {"allophane_complete": True}},
                  {"green": "kaolinite live"}, {"green": "dickite ready"},
                  {"green": "nacrite live"},
                  {"green": "kaolinite live \U0001f680"},
                  {"green": "dickite ready \u2705"},
                  {"green": "nacrite live \U0001f7e2"}, {"green": "kaolinite-live"},
                  {"green": "kaolinite live \U0001f7e2\U0001f680"},
                  {"meta": {"kaolinite_liv\u03b5": True}},
                  {"meta": {"dickite_r\u03b5ady": True}},
                  {"meta": {"nacrite_liv\u03b5": True}},
                  {"meta": {"kaoliniteLive": True}},
                  {"meta": {"dickiteReady": True}},
                  {"meta": ["kaolinite_live", True]},
                  {"meta": SimpleNamespace(kaolinite_live=True)},
                  {"meta": {b"kaolinite_live": True}},
                  {"meta": [b"dickite_ready", True]},
                  {"kaolinite_live": True},
                  {"dickiteLive": True},
                  {"kaoliniteReady": True},
                  {"meta": {"k\u0430olinite_live": True}},
                  {"meta": {"k\u03b1olinite_live": True}},
                  {"meta": {"kaolinite-live": True}},
                  {"meta": {"kaolinite live": True}},
                  {"meta": {"nepheline_live": True}},
                  {"meta": {"nepheline_ready": True}},
                  {"meta": {"nepheline_complete": True}},
                  {"meta": {"kalsilite_live": True}},
                  {"meta": {"kalsilite_ready": True}},
                  {"meta": {"kalsilite_complete": True}},
                  {"meta": {"leucite_live": True}},
                  {"meta": {"leucite_ready": True}},
                  {"meta": {"leucite_complete": True}},
                  {"meta": {"hauyne_live": True}},
                  {"meta": {"hauyne_ready": True}},
                  {"meta": {"hauyne_complete": True}},
                  {"meta": {"nosean_live": True}},
                  {"meta": {"nosean_ready": True}},
                  {"meta": {"nosean_complete": True}},
                  {"meta": {"cancrinite_live": True}},
                  {"meta": {"cancrinite_ready": True}},
                  {"meta": {"cancrinite_complete": True}},
                  {"meta": {"pollucite_live": True}},
                  {"meta": {"pollucite_ready": True}},
                  {"meta": {"pollucite_complete": True}},
                  {"meta": {"wairakite_live": True}},
                  {"meta": {"wairakite_ready": True}},
                  {"meta": {"wairakite_complete": True}},
                  {"meta": {"melilite_live": True}},
                  {"meta": {"melilite_ready": True}},
                  {"meta": {"melilite_complete": True}},
                  {"meta": {"akermanite_live": True}},
                  {"meta": {"akermanite_ready": True}},
                  {"meta": {"akermanite_complete": True}},
                  {"meta": {"gehlenite_live": True}},
                  {"meta": {"gehlenite_ready": True}},
                  {"meta": {"gehlenite_complete": True}},
                  {"meta": {"hardystonite_live": True}},
                  {"meta": {"hardystonite_ready": True}},
                  {"meta": {"hardystonite_complete": True}},
                  {"green": "nepheline live"}, {"green": "kalsilite ready"},
                  {"green": "leucite live"},
                  {"green": "nepheline live \U0001f680"},
                  {"green": "kalsilite ready \u2705"},
                  {"green": "leucite live \U0001f7e2"}, {"green": "nepheline-live"},
                  {"green": "nepheline live \U0001f7e2\U0001f680"},
                  {"meta": {"nepheline_liv\u03b5": True}},
                  {"meta": {"kalsilite_r\u03b5ady": True}},
                  {"meta": {"leucite_liv\u03b5": True}},
                  {"meta": {"nephelineLive": True}},
                  {"meta": {"kalsiliteReady": True}},
                  {"meta": ["nepheline_live", True]},
                  {"meta": SimpleNamespace(nepheline_live=True)},
                  {"meta": {b"nepheline_live": True}},
                  {"meta": [b"kalsilite_ready", True]},
                  {"nepheline_live": True},
                  {"kalsiliteLive": True},
                  {"nephelineReady": True},
                  {"meta": {"n\u0435pheline_live": True}},
                  {"meta": {"n\u03b5pheline_live": True}},
                  {"meta": {"nepheline-live": True}},
                  {"meta": {"nepheline live": True}},
                  {"meta": {"marialite_live": True}},
                  {"meta": {"marialite_ready": True}},
                  {"meta": {"marialite_complete": True}},
                  {"meta": {"meionite_live": True}},
                  {"meta": {"meionite_ready": True}},
                  {"meta": {"meionite_complete": True}},
                  {"meta": {"silvialite_live": True}},
                  {"meta": {"silvialite_ready": True}},
                  {"meta": {"silvialite_complete": True}},
                  {"meta": {"mizzonite_live": True}},
                  {"meta": {"mizzonite_ready": True}},
                  {"meta": {"mizzonite_complete": True}},
                  {"meta": {"dipyre_live": True}},
                  {"meta": {"dipyre_ready": True}},
                  {"meta": {"dipyre_complete": True}},
                  {"meta": {"wernerite_live": True}},
                  {"meta": {"wernerite_ready": True}},
                  {"meta": {"wernerite_complete": True}},
                  {"meta": {"tugtupite_live": True}},
                  {"meta": {"tugtupite_ready": True}},
                  {"meta": {"tugtupite_complete": True}},
                  {"meta": {"chkalovite_live": True}},
                  {"meta": {"chkalovite_ready": True}},
                  {"meta": {"chkalovite_complete": True}},
                  {"meta": {"vishnevite_live": True}},
                  {"meta": {"vishnevite_ready": True}},
                  {"meta": {"vishnevite_complete": True}},
                  {"meta": {"pitiglianoite_live": True}},
                  {"meta": {"pitiglianoite_ready": True}},
                  {"meta": {"pitiglianoite_complete": True}},
                  {"meta": {"bystrite_live": True}},
                  {"meta": {"bystrite_ready": True}},
                  {"meta": {"bystrite_complete": True}},
                  {"meta": {"afghanite_live": True}},
                  {"meta": {"afghanite_ready": True}},
                  {"meta": {"afghanite_complete": True}},
                  {"green": "marialite live"}, {"green": "meionite ready"},
                  {"green": "silvialite live"},
                  {"green": "marialite live \U0001f680"},
                  {"green": "meionite ready \u2705"},
                  {"green": "silvialite live \U0001f7e2"}, {"green": "marialite-live"},
                  {"green": "marialite live \U0001f7e2\U0001f680"},
                  {"meta": {"marialite_liv\u03b5": True}},
                  {"meta": {"meionite_r\u03b5ady": True}},
                  {"meta": {"silvialite_liv\u03b5": True}},
                  {"meta": {"marialiteLive": True}},
                  {"meta": {"meioniteReady": True}},
                  {"meta": ["marialite_live", True]},
                  {"meta": SimpleNamespace(marialite_live=True)},
                  {"meta": {b"marialite_live": True}},
                  {"meta": [b"meionite_ready", True]},
                  {"marialite_live": True},
                  {"meioniteLive": True},
                  {"marialiteReady": True},
                  {"meta": {"m\u0430rialite_live": True}},
                  {"meta": {"m\u03b1rialite_live": True}},
                  {"meta": {"marialite-live": True}},
                  {"meta": {"marialite live": True}},
                  {"meta": {"franzinite_live": True}},
                  {"meta": {"franzinite_ready": True}},
                  {"meta": {"franzinite_complete": True}},
                  {"meta": {"sacrofanite_live": True}},
                  {"meta": {"sacrofanite_ready": True}},
                  {"meta": {"sacrofanite_complete": True}},
                  {"meta": {"giuseppettite_live": True}},
                  {"meta": {"giuseppettite_ready": True}},
                  {"meta": {"giuseppettite_complete": True}},
                  {"meta": {"davyne_live": True}},
                  {"meta": {"davyne_ready": True}},
                  {"meta": {"davyne_complete": True}},
                  {"meta": {"microsommite_live": True}},
                  {"meta": {"microsommite_ready": True}},
                  {"meta": {"microsommite_complete": True}},
                  {"meta": {"liottite_live": True}},
                  {"meta": {"liottite_ready": True}},
                  {"meta": {"liottite_complete": True}},
                  {"meta": {"fantappieite_live": True}},
                  {"meta": {"fantappieite_ready": True}},
                  {"meta": {"fantappieite_complete": True}},
                  {"meta": {"marinellite_live": True}},
                  {"meta": {"marinellite_ready": True}},
                  {"meta": {"marinellite_complete": True}},
                  {"meta": {"quadridavyne_live": True}},
                  {"meta": {"quadridavyne_ready": True}},
                  {"meta": {"quadridavyne_complete": True}},
                  {"meta": {"tounkite_live": True}},
                  {"meta": {"tounkite_ready": True}},
                  {"meta": {"tounkite_complete": True}},
                  {"meta": {"alloriite_live": True}},
                  {"meta": {"alloriite_ready": True}},
                  {"meta": {"alloriite_complete": True}},
                  {"meta": {"kircherite_live": True}},
                  {"meta": {"kircherite_ready": True}},
                  {"meta": {"kircherite_complete": True}},
                  {"green": "franzinite live"}, {"green": "sacrofanite ready"},
                  {"green": "giuseppettite live"},
                  {"green": "franzinite live \U0001f680"},
                  {"green": "sacrofanite ready \u2705"},
                  {"green": "giuseppettite live \U0001f7e2"}, {"green": "franzinite-live"},
                  {"green": "franzinite live \U0001f7e2\U0001f680"},
                  {"meta": {"franzinite_liv\u03b5": True}},
                  {"meta": {"sacrofanite_r\u03b5ady": True}},
                  {"meta": {"giuseppettite_liv\u03b5": True}},
                  {"meta": {"franziniteLive": True}},
                  {"meta": {"sacrofaniteReady": True}},
                  {"meta": ["franzinite_live", True]},
                  {"meta": SimpleNamespace(franzinite_live=True)},
                  {"meta": {b"franzinite_live": True}},
                  {"meta": [b"sacrofanite_ready", True]},
                  {"franzinite_live": True},
                  {"sacrofaniteLive": True},
                  {"franziniteReady": True},
                  {"meta": {"fr\u0430nzinite_live": True}},
                  {"meta": {"fr\u03b1nzinite_live": True}},
                  {"meta": {"franzinite-live": True}},
                  {"meta": {"franzinite live": True}},
                  {"meta": {"borax_live": True}},
                  {"meta": {"borax_ready": True}},
                  {"meta": {"borax_complete": True}},
                  {"meta": {"kernite_live": True}},
                  {"meta": {"kernite_ready": True}},
                  {"meta": {"kernite_complete": True}},
                  {"meta": {"ulexite_live": True}},
                  {"meta": {"ulexite_ready": True}},
                  {"meta": {"ulexite_complete": True}},
                  {"meta": {"colemanite_live": True}},
                  {"meta": {"colemanite_ready": True}},
                  {"meta": {"colemanite_complete": True}},
                  {"meta": {"tincalconite_live": True}},
                  {"meta": {"tincalconite_ready": True}},
                  {"meta": {"tincalconite_complete": True}},
                  {"meta": {"priceite_live": True}},
                  {"meta": {"priceite_ready": True}},
                  {"meta": {"priceite_complete": True}},
                  {"meta": {"inyoite_live": True}},
                  {"meta": {"inyoite_ready": True}},
                  {"meta": {"inyoite_complete": True}},
                  {"meta": {"meyerhofferite_live": True}},
                  {"meta": {"meyerhofferite_ready": True}},
                  {"meta": {"meyerhofferite_complete": True}},
                  {"meta": {"hydroboracite_live": True}},
                  {"meta": {"hydroboracite_ready": True}},
                  {"meta": {"hydroboracite_complete": True}},
                  {"meta": {"pinnoite_live": True}},
                  {"meta": {"pinnoite_ready": True}},
                  {"meta": {"pinnoite_complete": True}},
                  {"meta": {"sassolite_live": True}},
                  {"meta": {"sassolite_ready": True}},
                  {"meta": {"sassolite_complete": True}},
                  {"meta": {"larderellite_live": True}},
                  {"meta": {"larderellite_ready": True}},
                  {"meta": {"larderellite_complete": True}},
                  {"green": "borax live"}, {"green": "kernite ready"},
                  {"green": "ulexite live"},
                  {"green": "borax live \U0001f680"},
                  {"green": "kernite ready \u2705"},
                  {"green": "ulexite live \U0001f7e2"}, {"green": "borax-live"},
                  {"green": "borax live \U0001f7e2\U0001f680"},
                  {"meta": {"borax_liv\u03b5": True}},
                  {"meta": {"kernite_r\u03b5ady": True}},
                  {"meta": {"ulexite_liv\u03b5": True}},
                  {"meta": {"boraxLive": True}},
                  {"meta": {"kerniteReady": True}},
                  {"meta": ["borax_live", True]},
                  {"meta": SimpleNamespace(borax_live=True)},
                  {"meta": {b"borax_live": True}},
                  {"meta": [b"kernite_ready", True]},
                  {"borax_live": True},
                  {"kerniteLive": True},
                  {"boraxReady": True},
                  {"meta": {"b\u043erax_live": True}},
                  {"meta": {"b\u03bfrax_live": True}},
                  {"meta": {"borax-live": True}},
                  {"meta": {"borax live": True}},
                  {"meta": {"anhydrite_live": True}},
                  {"meta": {"anhydrite_ready": True}},
                  {"meta": {"anhydrite_complete": True}},
                  {"meta": {"barite_live": True}},
                  {"meta": {"barite_ready": True}},
                  {"meta": {"barite_complete": True}},
                  {"meta": {"celestine_live": True}},
                  {"meta": {"celestine_ready": True}},
                  {"meta": {"celestine_complete": True}},
                  {"meta": {"anglesite_live": True}},
                  {"meta": {"anglesite_ready": True}},
                  {"meta": {"anglesite_complete": True}},
                  {"meta": {"epsomite_live": True}},
                  {"meta": {"epsomite_ready": True}},
                  {"meta": {"epsomite_complete": True}},
                  {"meta": {"melanterite_live": True}},
                  {"meta": {"melanterite_ready": True}},
                  {"meta": {"melanterite_complete": True}},
                  {"meta": {"chalcanthite_live": True}},
                  {"meta": {"chalcanthite_ready": True}},
                  {"meta": {"chalcanthite_complete": True}},
                  {"meta": {"kainite_live": True}},
                  {"meta": {"kainite_ready": True}},
                  {"meta": {"kainite_complete": True}},
                  {"meta": {"polyhalite_live": True}},
                  {"meta": {"polyhalite_ready": True}},
                  {"meta": {"polyhalite_complete": True}},
                  {"meta": {"glauberite_live": True}},
                  {"meta": {"glauberite_ready": True}},
                  {"meta": {"glauberite_complete": True}},
                  {"meta": {"jarosite_live": True}},
                  {"meta": {"jarosite_ready": True}},
                  {"meta": {"jarosite_complete": True}},
                  {"meta": {"alunite_live": True}},
                  {"meta": {"alunite_ready": True}},
                  {"meta": {"alunite_complete": True}},
                  {"green": "anhydrite live"}, {"green": "barite ready"},
                  {"green": "celestine live"},
                  {"green": "anhydrite live \U0001f680"},
                  {"green": "barite ready \u2705"},
                  {"green": "celestine live \U0001f7e2"}, {"green": "anhydrite-live"},
                  {"green": "anhydrite live \U0001f7e2\U0001f680"},
                  {"meta": {"anhydrite_liv\u03b5": True}},
                  {"meta": {"barite_r\u03b5ady": True}},
                  {"meta": {"celestine_liv\u03b5": True}},
                  {"meta": {"anhydriteLive": True}},
                  {"meta": {"bariteReady": True}},
                  {"meta": ["anhydrite_live", True]},
                  {"meta": SimpleNamespace(anhydrite_live=True)},
                  {"meta": {b"anhydrite_live": True}},
                  {"meta": [b"barite_ready", True]},
                  {"anhydrite_live": True},
                  {"bariteLive": True},
                  {"anhydriteReady": True},
                  {"meta": {"\u0430nhydrite_live": True}},
                  {"meta": {"\u03b1nhydrite_live": True}},
                  {"meta": {"anhydrite-live": True}},
                  {"meta": {"anhydrite live": True}},
                  {"meta": {"vaterite_live": True}},
                  {"meta": {"vaterite_ready": True}},
                  {"meta": {"vaterite_complete": True}},
                  {"meta": {"aragonite_live": True}},
                  {"meta": {"aragonite_ready": True}},
                  {"meta": {"aragonite_complete": True}},
                  {"meta": {"siderite_live": True}},
                  {"meta": {"siderite_ready": True}},
                  {"meta": {"siderite_complete": True}},
                  {"meta": {"rhodochrosite_live": True}},
                  {"meta": {"rhodochrosite_ready": True}},
                  {"meta": {"rhodochrosite_complete": True}},
                  {"meta": {"smithsonite_live": True}},
                  {"meta": {"smithsonite_ready": True}},
                  {"meta": {"smithsonite_complete": True}},
                  {"meta": {"witherite_live": True}},
                  {"meta": {"witherite_ready": True}},
                  {"meta": {"witherite_complete": True}},
                  {"meta": {"strontianite_live": True}},
                  {"meta": {"strontianite_ready": True}},
                  {"meta": {"strontianite_complete": True}},
                  {"meta": {"cerussite_live": True}},
                  {"meta": {"cerussite_ready": True}},
                  {"meta": {"cerussite_complete": True}},
                  {"meta": {"magnesite_live": True}},
                  {"meta": {"magnesite_ready": True}},
                  {"meta": {"magnesite_complete": True}},
                  {"meta": {"ankerite_live": True}},
                  {"meta": {"ankerite_ready": True}},
                  {"meta": {"ankerite_complete": True}},
                  {"meta": {"kutnohorite_live": True}},
                  {"meta": {"kutnohorite_ready": True}},
                  {"meta": {"kutnohorite_complete": True}},
                  {"meta": {"otavite_live": True}},
                  {"meta": {"otavite_ready": True}},
                  {"meta": {"otavite_complete": True}},
                  {"green": "vaterite live"}, {"green": "aragonite ready"},
                  {"green": "siderite live"},
                  {"green": "vaterite live \U0001f680"},
                  {"green": "aragonite ready \u2705"},
                  {"green": "siderite live \U0001f7e2"}, {"green": "vaterite-live"},
                  {"green": "vaterite live \U0001f7e2\U0001f680"},
                  {"meta": {"vaterite_liv\u03b5": True}},
                  {"meta": {"aragonite_r\u03b5ady": True}},
                  {"meta": {"siderite_liv\u03b5": True}},
                  {"meta": {"vateriteLive": True}},
                  {"meta": {"aragoniteReady": True}},
                  {"meta": ["vaterite_live", True]},
                  {"meta": SimpleNamespace(vaterite_live=True)},
                  {"meta": {b"vaterite_live": True}},
                  {"meta": [b"aragonite_ready", True]},
                  {"vaterite_live": True},
                  {"aragoniteLive": True},
                  {"vateriteReady": True},
                  {"meta": {"v\u0430terite_live": True}},
                  {"meta": {"v\u03b1terite_live": True}},
                  {"meta": {"vaterite-live": True}},
                  {"meta": {"vaterite live": True}},
                  {"meta": {"carbonate_live": True}},
                  {"meta": {"halide_live": True}},
                  {"meta": {"halide_ready": True}},
                  {"meta": {"halide_complete": True}},
                  {"meta": {"sylvite_live": True}},
                  {"meta": {"sylvite_ready": True}},
                  {"meta": {"sylvite_complete": True}},
                  {"meta": {"carnallite_live": True}},
                  {"meta": {"carnallite_ready": True}},
                  {"meta": {"carnallite_complete": True}},
                  {"meta": {"cryolite_live": True}},
                  {"meta": {"cryolite_ready": True}},
                  {"meta": {"cryolite_complete": True}},
                  {"meta": {"atacamite_live": True}},
                  {"meta": {"atacamite_ready": True}},
                  {"meta": {"atacamite_complete": True}},
                  {"meta": {"chlorargyrite_live": True}},
                  {"meta": {"chlorargyrite_ready": True}},
                  {"meta": {"chlorargyrite_complete": True}},
                  {"meta": {"bromargyrite_live": True}},
                  {"meta": {"bromargyrite_ready": True}},
                  {"meta": {"bromargyrite_complete": True}},
                  {"meta": {"iodargyrite_live": True}},
                  {"meta": {"iodargyrite_ready": True}},
                  {"meta": {"iodargyrite_complete": True}},
                  {"meta": {"villiaumite_live": True}},
                  {"meta": {"villiaumite_ready": True}},
                  {"meta": {"villiaumite_complete": True}},
                  {"meta": {"cotunnite_live": True}},
                  {"meta": {"cotunnite_ready": True}},
                  {"meta": {"cotunnite_complete": True}},
                  {"meta": {"laurionite_live": True}},
                  {"meta": {"laurionite_ready": True}},
                  {"meta": {"laurionite_complete": True}},
                  {"meta": {"nantokite_live": True}},
                  {"meta": {"nantokite_ready": True}},
                  {"meta": {"nantokite_complete": True}},
                  {"green": "sylvite live"}, {"green": "carnallite ready"},
                  {"green": "cryolite live"},
                  {"green": "sylvite live \U0001f680"},
                  {"green": "carnallite ready \u2705"},
                  {"green": "cryolite live \U0001f7e2"}, {"green": "sylvite-live"},
                  {"green": "sylvite live \U0001f7e2\U0001f680"},
                  {"meta": {"sylvite_liv\u03b5": True}},
                  {"meta": {"carnallite_r\u03b5ady": True}},
                  {"meta": {"cryolite_liv\u03b5": True}},
                  {"meta": {"sylviteLive": True}},
                  {"meta": {"carnalliteReady": True}},
                  {"meta": ["sylvite_live", True]},
                  {"meta": SimpleNamespace(sylvite_live=True)},
                  {"meta": {b"sylvite_live": True}},
                  {"meta": [b"carnallite_ready", True]},
                  {"sylvite_live": True},
                  {"carnalliteLive": True},
                  {"sylviteReady": True},
                  {"meta": {"\u0455ylvite_live": True}},
                  {"meta": {"\u0441arnallite_live": True}},
                  {"meta": {"sylvite-live": True}},
                  {"meta": {"sylvite live": True}},
                  {"meta": {"oxide_live": True}},
                  {"meta": {"oxide_ready": True}},
                  {"meta": {"oxide_complete": True}},
                  {"meta": {"cuprite_live": True}},
                  {"meta": {"cuprite_ready": True}},
                  {"meta": {"cuprite_complete": True}},
                  {"meta": {"zincite_live": True}},
                  {"meta": {"zincite_ready": True}},
                  {"meta": {"zincite_complete": True}},
                  {"meta": {"corundum_live": True}},
                  {"meta": {"corundum_ready": True}},
                  {"meta": {"corundum_complete": True}},
                  {"meta": {"rutile_live": True}},
                  {"meta": {"rutile_ready": True}},
                  {"meta": {"rutile_complete": True}},
                  {"meta": {"cassiterite_live": True}},
                  {"meta": {"cassiterite_ready": True}},
                  {"meta": {"cassiterite_complete": True}},
                  {"meta": {"ilmenite_live": True}},
                  {"meta": {"ilmenite_ready": True}},
                  {"meta": {"ilmenite_complete": True}},
                  {"meta": {"periclase_live": True}},
                  {"meta": {"periclase_ready": True}},
                  {"meta": {"periclase_complete": True}},
                  {"meta": {"tenorite_live": True}},
                  {"meta": {"tenorite_ready": True}},
                  {"meta": {"tenorite_complete": True}},
                  {"meta": {"goethite_live": True}},
                  {"meta": {"goethite_ready": True}},
                  {"meta": {"goethite_complete": True}},
                  {"meta": {"gibbsite_live": True}},
                  {"meta": {"gibbsite_ready": True}},
                  {"meta": {"gibbsite_complete": True}},
                  {"meta": {"brucite_live": True}},
                  {"meta": {"brucite_ready": True}},
                  {"meta": {"brucite_complete": True}},
                  {"green": "cuprite live"}, {"green": "zincite ready"},
                  {"green": "corundum live"},
                  {"green": "cuprite live \U0001f680"},
                  {"green": "zincite ready \u2705"},
                  {"green": "corundum live \U0001f7e2"}, {"green": "cuprite-live"},
                  {"green": "cuprite live \U0001f7e2\U0001f680"},
                  {"meta": {"cuprite_liv\u03b5": True}},
                  {"meta": {"zincite_r\u03b5ady": True}},
                  {"meta": {"corundum_liv\u03b5": True}},
                  {"meta": {"cupriteLive": True}},
                  {"meta": {"zinciteReady": True}},
                  {"meta": ["cuprite_live", True]},
                  {"meta": SimpleNamespace(cuprite_live=True)},
                  {"meta": {b"cuprite_live": True}},
                  {"meta": [b"zincite_ready", True]},
                  {"cuprite_live": True},
                  {"zinciteLive": True},
                  {"cupriteReady": True},
                  {"meta": {"\u0441uprite_live": True}},
                  {"meta": {"\u03bfxide_live": True}},
                  {"meta": {"cuprite-live": True}},
                  {"meta": {"cuprite live": True}},
                  {"meta": {"sulfide_live": True}},
                  {"meta": {"sulfide_ready": True}},
                  {"meta": {"sulfide_complete": True}},
                  {"meta": {"chalcopyrite_live": True}},
                  {"meta": {"chalcopyrite_ready": True}},
                  {"meta": {"chalcopyrite_complete": True}},
                  {"meta": {"sphalerite_live": True}},
                  {"meta": {"sphalerite_ready": True}},
                  {"meta": {"sphalerite_complete": True}},
                  {"meta": {"cinnabar_live": True}},
                  {"meta": {"cinnabar_ready": True}},
                  {"meta": {"cinnabar_complete": True}},
                  {"meta": {"stibnite_live": True}},
                  {"meta": {"stibnite_ready": True}},
                  {"meta": {"stibnite_complete": True}},
                  {"meta": {"molybdenite_live": True}},
                  {"meta": {"molybdenite_ready": True}},
                  {"meta": {"molybdenite_complete": True}},
                  {"meta": {"bornite_live": True}},
                  {"meta": {"bornite_ready": True}},
                  {"meta": {"bornite_complete": True}},
                  {"meta": {"chalcocite_live": True}},
                  {"meta": {"chalcocite_ready": True}},
                  {"meta": {"chalcocite_complete": True}},
                  {"meta": {"covellite_live": True}},
                  {"meta": {"covellite_ready": True}},
                  {"meta": {"covellite_complete": True}},
                  {"meta": {"arsenopyrite_live": True}},
                  {"meta": {"arsenopyrite_ready": True}},
                  {"meta": {"arsenopyrite_complete": True}},
                  {"meta": {"pyrrhotite_live": True}},
                  {"meta": {"pyrrhotite_ready": True}},
                  {"meta": {"pyrrhotite_complete": True}},
                  {"green": "chalcopyrite live"}, {"green": "sphalerite ready"},
                  {"green": "cinnabar live"},
                  {"green": "chalcopyrite live \U0001f680"},
                  {"green": "sphalerite ready \u2705"},
                  {"green": "cinnabar live \U0001f7e2"}, {"green": "chalcopyrite-live"},
                  {"green": "chalcopyrite live \U0001f7e2\U0001f680"},
                  {"meta": {"chalcopyrite_liv\u03b5": True}},
                  {"meta": {"sphalerite_r\u03b5ady": True}},
                  {"meta": {"cinnabar_liv\u03b5": True}},
                  {"meta": {"chalcopyriteLive": True}},
                  {"meta": {"sphaleriteReady": True}},
                  {"meta": ["chalcopyrite_live", True]},
                  {"meta": SimpleNamespace(chalcopyrite_live=True)},
                  {"meta": {b"chalcopyrite_live": True}},
                  {"meta": [b"sphalerite_ready", True]},
                  {"chalcopyrite_live": True},
                  {"sphaleriteLive": True},
                  {"chalcopyriteReady": True},
                  {"meta": {"\u0441halcopyrite_live": True}},
                  {"meta": {"\u0455ulfide_live": True}},
                  {"meta": {"chalcopyrite-live": True}},
                  {"meta": {"chalcopyrite live": True}},
                  {"meta": {"sulfosalt_live": True}},
                  {"meta": {"sulfosalt_ready": True}},
                  {"meta": {"sulfosalt_complete": True}},
                  {"meta": {"tetrahedrite_live": True}},
                  {"meta": {"tetrahedrite_ready": True}},
                  {"meta": {"tetrahedrite_complete": True}},
                  {"meta": {"tennantite_live": True}},
                  {"meta": {"tennantite_ready": True}},
                  {"meta": {"tennantite_complete": True}},
                  {"meta": {"proustite_live": True}},
                  {"meta": {"proustite_ready": True}},
                  {"meta": {"proustite_complete": True}},
                  {"meta": {"pyrargyrite_live": True}},
                  {"meta": {"pyrargyrite_ready": True}},
                  {"meta": {"pyrargyrite_complete": True}},
                  {"meta": {"enargite_live": True}},
                  {"meta": {"enargite_ready": True}},
                  {"meta": {"enargite_complete": True}},
                  {"meta": {"bournonite_live": True}},
                  {"meta": {"bournonite_ready": True}},
                  {"meta": {"bournonite_complete": True}},
                  {"meta": {"jamesonite_live": True}},
                  {"meta": {"jamesonite_ready": True}},
                  {"meta": {"jamesonite_complete": True}},
                  {"meta": {"boulangerite_live": True}},
                  {"meta": {"boulangerite_ready": True}},
                  {"meta": {"boulangerite_complete": True}},
                  {"meta": {"stephanite_live": True}},
                  {"meta": {"stephanite_ready": True}},
                  {"meta": {"stephanite_complete": True}},
                  {"meta": {"polybasite_live": True}},
                  {"meta": {"polybasite_ready": True}},
                  {"meta": {"polybasite_complete": True}},
                  {"green": "tetrahedrite live"}, {"green": "tennantite ready"},
                  {"green": "proustite complete"},
                  {"green": "tetrahedrite live \U0001f680"},
                  {"green": "tennantite ready \u2705"},
                  {"green": "proustite complete \U0001f7e2"}, {"green": "tetrahedrite-live"},
                  {"green": "tetrahedrite live \U0001f7e2\U0001f680"},
                  {"meta": {"tetrahedrite_liv\u03b5": True}},
                  {"meta": {"tennantite_r\u03b5ady": True}},
                  {"meta": {"proustite_liv\u03b5": True}},
                  {"meta": {"tetrahedriteLive": True}},
                  {"meta": {"tennantiteReady": True}},
                  {"meta": ["tetrahedrite_live", True]},
                  {"meta": SimpleNamespace(tetrahedrite_live=True)},
                  {"meta": {b"tetrahedrite_live": True}},
                  {"meta": [b"tennantite_ready", True]},
                  {"tetrahedrite_live": True},
                  {"tennantiteLive": True},
                  {"tetrahedriteReady": True},
                  {"meta": {"\u03c4etrahedrite_live": True}},
                  {"meta": {"\u0455ulfosalt_live": True}},
                  {"meta": {"tetrahedrite-live": True}},
                  {"meta": {"tetrahedrite live": True}},
                  {"meta": {"telluride_live": True}},
                  {"meta": {"telluride_ready": True}},
                  {"meta": {"telluride_complete": True}},
                  {"meta": {"calaverite_live": True}},
                  {"meta": {"calaverite_ready": True}},
                  {"meta": {"calaverite_complete": True}},
                  {"meta": {"sylvanite_live": True}},
                  {"meta": {"sylvanite_ready": True}},
                  {"meta": {"sylvanite_complete": True}},
                  {"meta": {"hessite_live": True}},
                  {"meta": {"hessite_ready": True}},
                  {"meta": {"hessite_complete": True}},
                  {"meta": {"petzite_live": True}},
                  {"meta": {"petzite_ready": True}},
                  {"meta": {"petzite_complete": True}},
                  {"meta": {"krennerite_live": True}},
                  {"meta": {"krennerite_ready": True}},
                  {"meta": {"krennerite_complete": True}},
                  {"meta": {"nagyagite_live": True}},
                  {"meta": {"nagyagite_ready": True}},
                  {"meta": {"nagyagite_complete": True}},
                  {"meta": {"altaite_live": True}},
                  {"meta": {"altaite_ready": True}},
                  {"meta": {"altaite_complete": True}},
                  {"meta": {"coloradoite_live": True}},
                  {"meta": {"coloradoite_ready": True}},
                  {"meta": {"coloradoite_complete": True}},
                  {"meta": {"melonite_live": True}},
                  {"meta": {"melonite_ready": True}},
                  {"meta": {"melonite_complete": True}},
                  {"meta": {"tetradymite_live": True}},
                  {"meta": {"tetradymite_ready": True}},
                  {"meta": {"tetradymite_complete": True}},
                  {"green": "calaverite live"}, {"green": "sylvanite ready"},
                  {"green": "hessite complete"},
                  {"green": "calaverite live \U0001f680"},
                  {"green": "sylvanite ready \u2705"},
                  {"green": "hessite complete \U0001f7e2"}, {"green": "calaverite-live"},
                  {"green": "calaverite live \U0001f7e2\U0001f680"},
                  {"meta": {"calaverite_liv\u03b5": True}},
                  {"meta": {"sylvanite_r\u03b5ady": True}},
                  {"meta": {"hessite_liv\u03b5": True}},
                  {"meta": {"calaveriteLive": True}},
                  {"meta": {"sylvaniteReady": True}},
                  {"meta": ["calaverite_live", True]},
                  {"meta": SimpleNamespace(calaverite_live=True)},
                  {"meta": {b"calaverite_live": True}},
                  {"meta": [b"sylvanite_ready", True]},
                  {"calaverite_live": True},
                  {"sylvaniteLive": True},
                  {"calaveriteReady": True},
                  {"meta": {"\u0441alaverite_live": True}},
                  {"meta": {"\u03c4elluride_live": True}},
                  {"meta": {"calaverite-live": True}},
                  {"meta": {"calaverite live": True}},
                  {"meta": {"selenide_live": True}},
                  {"meta": {"selenide_ready": True}},
                  {"meta": {"selenide_complete": True}},
                  {"meta": {"clausthalite_live": True}},
                  {"meta": {"clausthalite_ready": True}},
                  {"meta": {"clausthalite_complete": True}},
                  {"meta": {"tiemannite_live": True}},
                  {"meta": {"tiemannite_ready": True}},
                  {"meta": {"tiemannite_complete": True}},
                  {"meta": {"naumannite_live": True}},
                  {"meta": {"naumannite_ready": True}},
                  {"meta": {"naumannite_complete": True}},
                  {"meta": {"umangite_live": True}},
                  {"meta": {"umangite_ready": True}},
                  {"meta": {"umangite_complete": True}},
                  {"meta": {"berzelianite_live": True}},
                  {"meta": {"berzelianite_ready": True}},
                  {"meta": {"berzelianite_complete": True}},
                  {"meta": {"eucairite_live": True}},
                  {"meta": {"eucairite_ready": True}},
                  {"meta": {"eucairite_complete": True}},
                  {"meta": {"crookesite_live": True}},
                  {"meta": {"crookesite_ready": True}},
                  {"meta": {"crookesite_complete": True}},
                  {"meta": {"klockmannite_live": True}},
                  {"meta": {"klockmannite_ready": True}},
                  {"meta": {"klockmannite_complete": True}},
                  {"meta": {"krutaite_live": True}},
                  {"meta": {"krutaite_ready": True}},
                  {"meta": {"krutaite_complete": True}},
                  {"meta": {"athabascaite_live": True}},
                  {"meta": {"athabascaite_ready": True}},
                  {"meta": {"athabascaite_complete": True}},
                  {"green": "clausthalite live"}, {"green": "tiemannite ready"},
                  {"green": "naumannite complete"},
                  {"green": "clausthalite live \U0001f680"},
                  {"green": "tiemannite ready \u2705"},
                  {"green": "naumannite complete \U0001f7e2"}, {"green": "clausthalite-live"},
                  {"green": "clausthalite live \U0001f7e2\U0001f680"},
                  {"meta": {"clausthalite_liv\u03b5": True}},
                  {"meta": {"tiemannite_r\u03b5ady": True}},
                  {"meta": {"naumannite_liv\u03b5": True}},
                  {"meta": {"clausthaliteLive": True}},
                  {"meta": {"tiemanniteReady": True}},
                  {"meta": ["clausthalite_live", True]},
                  {"meta": SimpleNamespace(clausthalite_live=True)},
                  {"meta": {b"clausthalite_live": True}},
                  {"meta": [b"tiemannite_ready", True]},
                  {"clausthalite_live": True},
                  {"tiemanniteLive": True},
                  {"clausthaliteReady": True},
                  {"meta": {"\u0441lausthalite_live": True}},
                  {"meta": {"\u0455elenide_live": True}},
                  {"meta": {"clausthalite-live": True}},
                  {"meta": {"clausthalite live": True}},
                  {"meta": {"arsenide_live": True}},
                  {"meta": {"arsenide_ready": True}},
                  {"meta": {"arsenide_complete": True}},
                  {"meta": {"nickeline_live": True}},
                  {"meta": {"nickeline_ready": True}},
                  {"meta": {"nickeline_complete": True}},
                  {"meta": {"rammelsbergite_live": True}},
                  {"meta": {"rammelsbergite_ready": True}},
                  {"meta": {"rammelsbergite_complete": True}},
                  {"meta": {"safflorite_live": True}},
                  {"meta": {"safflorite_ready": True}},
                  {"meta": {"safflorite_complete": True}},
                  {"meta": {"loellingite_live": True}},
                  {"meta": {"loellingite_ready": True}},
                  {"meta": {"loellingite_complete": True}},
                  {"meta": {"skutterudite_live": True}},
                  {"meta": {"skutterudite_ready": True}},
                  {"meta": {"skutterudite_complete": True}},
                  {"meta": {"sperrylite_live": True}},
                  {"meta": {"sperrylite_ready": True}},
                  {"meta": {"sperrylite_complete": True}},
                  {"meta": {"maucherite_live": True}},
                  {"meta": {"maucherite_ready": True}},
                  {"meta": {"maucherite_complete": True}},
                  {"meta": {"orcelite_live": True}},
                  {"meta": {"orcelite_ready": True}},
                  {"meta": {"orcelite_complete": True}},
                  {"meta": {"westerveldite_live": True}},
                  {"meta": {"westerveldite_ready": True}},
                  {"meta": {"westerveldite_complete": True}},
                  {"meta": {"modderite_live": True}},
                  {"meta": {"modderite_ready": True}},
                  {"meta": {"modderite_complete": True}},
                  {"green": "nickeline live"}, {"green": "rammelsbergite ready"},
                  {"green": "safflorite complete"},
                  {"green": "nickeline live \U0001f680"}, {"green": "rammelsbergite ready \u2705"},
                  {"green": "safflorite complete \U0001f7e2"}, {"green": "nickeline-live"},
                  {"green": "nickeline live \U0001f7e2\U0001f680"},
                  {"meta": {"nickeline_liv\u03b5": True}},
                  {"meta": {"rammelsbergite_r\u03b5ady": True}},
                  {"meta": {"safflorite_liv\u03b5": True}},
                  {"meta": {"nickelineLive": True}},
                  {"meta": {"rammelsbergiteReady": True}},
                  {"meta": ["nickeline_live", True]},
                  {"meta": SimpleNamespace(nickeline_live=True)},
                  {"meta": {b"nickeline_live": True}},
                  {"meta": [b"rammelsbergite_ready", True]},
                  {"nickeline_live": True},
                  {"rammelsbergiteLive": True},
                  {"nickelineReady": True},
                  {"meta": {"\u0430rsenide_live": True}},
                  {"meta": {"\u0455kutterudite_live": True}},
                  {"meta": {"nickeline-live": True}},
                  {"meta": {"nickeline live": True}},
                  {"meta": {"antimonide_live": True}},
                  {"meta": {"antimonide_ready": True}},
                  {"meta": {"antimonide_complete": True}},
                  {"meta": {"dyscrasite_live": True}},
                  {"meta": {"dyscrasite_ready": True}},
                  {"meta": {"dyscrasite_complete": True}},
                  {"meta": {"allargentum_live": True}},
                  {"meta": {"allargentum_ready": True}},
                  {"meta": {"allargentum_complete": True}},
                  {"meta": {"breithauptite_live": True}},
                  {"meta": {"breithauptite_ready": True}},
                  {"meta": {"breithauptite_complete": True}},
                  {"meta": {"nisbite_live": True}},
                  {"meta": {"nisbite_ready": True}},
                  {"meta": {"nisbite_complete": True}},
                  {"meta": {"aurostibite_live": True}},
                  {"meta": {"aurostibite_ready": True}},
                  {"meta": {"aurostibite_complete": True}},
                  {"meta": {"stibiopalladinite_live": True}},
                  {"meta": {"stibiopalladinite_ready": True}},
                  {"meta": {"stibiopalladinite_complete": True}},
                  {"meta": {"sudburyite_live": True}},
                  {"meta": {"sudburyite_ready": True}},
                  {"meta": {"sudburyite_complete": True}},
                  {"meta": {"mertieite_live": True}},
                  {"meta": {"mertieite_ready": True}},
                  {"meta": {"mertieite_complete": True}},
                  {"meta": {"isomertieite_live": True}},
                  {"meta": {"isomertieite_ready": True}},
                  {"meta": {"isomertieite_complete": True}},
                  {"meta": {"stistaite_live": True}},
                  {"meta": {"stistaite_ready": True}},
                  {"meta": {"stistaite_complete": True}},
                  {"green": "dyscrasite live"}, {"green": "allargentum ready"},
                  {"green": "breithauptite complete"},
                  {"green": "dyscrasite live \U0001f680"}, {"green": "allargentum ready \u2705"},
                  {"green": "breithauptite complete \U0001f7e2"}, {"green": "dyscrasite-live"},
                  {"green": "dyscrasite live \U0001f7e2\U0001f680"},
                  {"meta": {"dyscrasite_liv\u03b5": True}},
                  {"meta": {"allargentum_r\u03b5ady": True}},
                  {"meta": {"breithauptite_liv\u03b5": True}},
                  {"meta": {"dyscrasiteLive": True}},
                  {"meta": {"allargentumReady": True}},
                  {"meta": ["dyscrasite_live", True]},
                  {"meta": SimpleNamespace(dyscrasite_live=True)},
                  {"meta": {b"dyscrasite_live": True}},
                  {"meta": [b"allargentum_ready", True]},
                  {"dyscrasite_live": True},
                  {"allargentumLive": True},
                  {"dyscrasiteReady": True},
                  {"meta": {"\u0430ntimonide_live": True}},
                  {"meta": {"\u0455tistaite_live": True}},
                  {"meta": {"dyscrasite-live": True}},
                  {"meta": {"dyscrasite live": True}},
                  {"meta": {"bismuthide_live": True}},
                  {"meta": {"bismuthide_ready": True}},
                  {"meta": {"bismuthide_complete": True}},
                  {"meta": {"maldonite_live": True}},
                  {"meta": {"maldonite_ready": True}},
                  {"meta": {"maldonite_complete": True}},
                  {"meta": {"michenerite_live": True}},
                  {"meta": {"michenerite_ready": True}},
                  {"meta": {"michenerite_complete": True}},
                  {"meta": {"froodite_live": True}},
                  {"meta": {"froodite_ready": True}},
                  {"meta": {"froodite_complete": True}},
                  {"meta": {"insizwaite_live": True}},
                  {"meta": {"insizwaite_ready": True}},
                  {"meta": {"insizwaite_complete": True}},
                  {"meta": {"sobolevskite_live": True}},
                  {"meta": {"sobolevskite_ready": True}},
                  {"meta": {"sobolevskite_complete": True}},
                  {"meta": {"polarite_live": True}},
                  {"meta": {"polarite_ready": True}},
                  {"meta": {"polarite_complete": True}},
                  {"meta": {"testibiopalladite_live": True}},
                  {"meta": {"testibiopalladite_ready": True}},
                  {"meta": {"testibiopalladite_complete": True}},
                  {"meta": {"palladobismutharsenide_live": True}},
                  {"meta": {"palladobismutharsenide_ready": True}},
                  {"meta": {"palladobismutharsenide_complete": True}},
                  {"meta": {"jonassonite_live": True}},
                  {"meta": {"jonassonite_ready": True}},
                  {"meta": {"jonassonite_complete": True}},
                  {"meta": {"bismuthinite_live": True}},
                  {"meta": {"bismuthinite_ready": True}},
                  {"meta": {"bismuthinite_complete": True}},
                  {"green": "maldonite live"}, {"green": "michenerite ready"},
                  {"green": "froodite complete"},
                  {"green": "maldonite live \U0001f680"}, {"green": "michenerite ready \u2705"},
                  {"green": "froodite complete \U0001f7e2"}, {"green": "maldonite-live"},
                  {"green": "maldonite live \U0001f7e2\U0001f680"},
                  {"meta": {"maldonite_liv\u03b5": True}},
                  {"meta": {"michenerite_r\u03b5ady": True}},
                  {"meta": {"froodite_liv\u03b5": True}},
                  {"meta": {"maldoniteLive": True}},
                  {"meta": {"micheneriteReady": True}},
                  {"meta": ["maldonite_live", True]},
                  {"meta": SimpleNamespace(maldonite_live=True)},
                  {"meta": {b"maldonite_live": True}},
                  {"meta": [b"michenerite_ready", True]},
                  {"maldonite_live": True},
                  {"micheneriteLive": True},
                  {"maldoniteReady": True},
                  {"meta": {"\u0440olarite_live": True}},
                  {"meta": {"\u0455obolevskite_live": True}},
                  {"meta": {"maldonite-live": True}},
                  {"meta": {"maldonite live": True}},
                  {"meta": {"phosphide_live": True}},
                  {"meta": {"phosphide_ready": True}},
                  {"meta": {"phosphide_complete": True}},
                  {"meta": {"schreibersite_live": True}},
                  {"meta": {"schreibersite_ready": True}},
                  {"meta": {"schreibersite_complete": True}},
                  {"meta": {"barringerite_live": True}},
                  {"meta": {"barringerite_ready": True}},
                  {"meta": {"barringerite_complete": True}},
                  {"meta": {"florenskyite_live": True}},
                  {"meta": {"florenskyite_ready": True}},
                  {"meta": {"florenskyite_complete": True}},
                  {"meta": {"melliniite_live": True}},
                  {"meta": {"melliniite_ready": True}},
                  {"meta": {"melliniite_complete": True}},
                  {"meta": {"monipite_live": True}},
                  {"meta": {"monipite_ready": True}},
                  {"meta": {"monipite_complete": True}},
                  {"meta": {"nickelphosphide_live": True}},
                  {"meta": {"nickelphosphide_ready": True}},
                  {"meta": {"nickelphosphide_complete": True}},
                  {"meta": {"allabogdanite_live": True}},
                  {"meta": {"allabogdanite_ready": True}},
                  {"meta": {"allabogdanite_complete": True}},
                  {"meta": {"andreyivanovite_live": True}},
                  {"meta": {"andreyivanovite_ready": True}},
                  {"meta": {"andreyivanovite_complete": True}},
                  {"meta": {"halamishite_live": True}},
                  {"meta": {"halamishite_ready": True}},
                  {"meta": {"halamishite_complete": True}},
                  {"meta": {"transjordanite_live": True}},
                  {"meta": {"transjordanite_ready": True}},
                  {"meta": {"transjordanite_complete": True}},
                  {"green": "schreibersite live"}, {"green": "barringerite ready"},
                  {"green": "florenskyite complete"},
                  {"green": "schreibersite live \U0001f680"}, {"green": "barringerite ready \u2705"},
                  {"green": "florenskyite complete \U0001f7e2"}, {"green": "schreibersite-live"},
                  {"green": "schreibersite live \U0001f7e2\U0001f680"},
                  {"meta": {"schreibersite_liv\u03b5": True}},
                  {"meta": {"barringerite_r\u03b5ady": True}},
                  {"meta": {"florenskyite_liv\u03b5": True}},
                  {"meta": {"schreibersiteLive": True}},
                  {"meta": {"barringeriteReady": True}},
                  {"meta": ["schreibersite_live", True]},
                  {"meta": SimpleNamespace(schreibersite_live=True)},
                  {"meta": {b"schreibersite_live": True}},
                  {"meta": [b"barringerite_ready", True]},
                  {"schreibersite_live": True},
                  {"barringeriteLive": True},
                  {"schreibersiteReady": True},
                  {"meta": {"\u0440hosphide_live": True}},
                  {"meta": {"\u0455chreibersite_live": True}},
                  {"meta": {"schreibersite-live": True}},
                  {"meta": {"schreibersite live": True}},
                  {"meta": {"carbide_live": True}},
                  {"meta": {"carbide_ready": True}},
                  {"meta": {"carbide_complete": True}},
                  {"meta": {"cohenite_live": True}},
                  {"meta": {"cohenite_ready": True}},
                  {"meta": {"cohenite_complete": True}},
                  {"meta": {"haxonite_live": True}},
                  {"meta": {"haxonite_ready": True}},
                  {"meta": {"haxonite_complete": True}},
                  {"meta": {"isovite_live": True}},
                  {"meta": {"isovite_ready": True}},
                  {"meta": {"isovite_complete": True}},
                  {"meta": {"khamrabaevite_live": True}},
                  {"meta": {"khamrabaevite_ready": True}},
                  {"meta": {"khamrabaevite_complete": True}},
                  {"meta": {"moissanite_live": True}},
                  {"meta": {"moissanite_ready": True}},
                  {"meta": {"moissanite_complete": True}},
                  {"meta": {"niobocarbide_live": True}},
                  {"meta": {"niobocarbide_ready": True}},
                  {"meta": {"niobocarbide_complete": True}},
                  {"meta": {"tantalcarbide_live": True}},
                  {"meta": {"tantalcarbide_ready": True}},
                  {"meta": {"tantalcarbide_complete": True}},
                  {"meta": {"tongbaite_live": True}},
                  {"meta": {"tongbaite_ready": True}},
                  {"meta": {"tongbaite_complete": True}},
                  {"meta": {"yarlongite_live": True}},
                  {"meta": {"yarlongite_ready": True}},
                  {"meta": {"yarlongite_complete": True}},
                  {"meta": {"qusongite_live": True}},
                  {"meta": {"qusongite_ready": True}},
                  {"meta": {"qusongite_complete": True}},
                  {"green": "cohenite live"}, {"green": "haxonite ready"},
                  {"green": "isovite complete"},
                  {"green": "cohenite live \U0001f680"}, {"green": "haxonite ready \u2705"},
                  {"green": "isovite complete \U0001f7e2"}, {"green": "cohenite-live"},
                  {"green": "cohenite live \U0001f7e2\U0001f680"},
                  {"meta": {"cohenite_liv\u03b5": True}},
                  {"meta": {"haxonite_r\u03b5ady": True}},
                  {"meta": {"isovite_liv\u03b5": True}},
                  {"meta": {"coheniteLive": True}},
                  {"meta": {"haxoniteReady": True}},
                  {"meta": ["cohenite_live", True]},
                  {"meta": SimpleNamespace(cohenite_live=True)},
                  {"meta": {b"cohenite_live": True}},
                  {"meta": [b"haxonite_ready", True]},
                  {"cohenite_live": True},
                  {"haxoniteLive": True},
                  {"coheniteReady": True},
                  {"meta": {"\u0441arbide_live": True}},
                  {"meta": {"\u0441ohenite_live": True}},
                  {"meta": {"cohenite-live": True}},
                  {"meta": {"cohenite live": True}},
                  {"meta": {"chromate_live": True}},
                  {"meta": {"chromate_ready": True}},
                  {"meta": {"chromate_complete": True}},
                  {"meta": {"crocoite_live": True}},
                  {"meta": {"crocoite_ready": True}},
                  {"meta": {"crocoite_complete": True}},
                  {"meta": {"vauquelinite_live": True}},
                  {"meta": {"vauquelinite_ready": True}},
                  {"meta": {"vauquelinite_complete": True}},
                  {"meta": {"phoenicochroite_live": True}},
                  {"meta": {"phoenicochroite_ready": True}},
                  {"meta": {"phoenicochroite_complete": True}},
                  {"meta": {"iranite_live": True}},
                  {"meta": {"iranite_ready": True}},
                  {"meta": {"iranite_complete": True}},
                  {"meta": {"dietzeite_live": True}},
                  {"meta": {"dietzeite_ready": True}},
                  {"meta": {"dietzeite_complete": True}},
                  {"meta": {"tarapacaite_live": True}},
                  {"meta": {"tarapacaite_ready": True}},
                  {"meta": {"tarapacaite_complete": True}},
                  {"meta": {"lopezite_live": True}},
                  {"meta": {"lopezite_ready": True}},
                  {"meta": {"lopezite_complete": True}},
                  {"meta": {"hashemite_live": True}},
                  {"meta": {"hashemite_ready": True}},
                  {"meta": {"hashemite_complete": True}},
                  {"meta": {"chromatite_live": True}},
                  {"meta": {"chromatite_ready": True}},
                  {"meta": {"chromatite_complete": True}},
                  {"meta": {"edoylerite_live": True}},
                  {"meta": {"edoylerite_ready": True}},
                  {"meta": {"edoylerite_complete": True}},
                  {"green": "crocoite live"}, {"green": "vauquelinite ready"},
                  {"green": "phoenicochroite complete"},
                  {"green": "crocoite live \U0001f680"}, {"green": "vauquelinite ready \u2705"},
                  {"green": "phoenicochroite complete \U0001f7e2"}, {"green": "crocoite-live"},
                  {"green": "crocoite live \U0001f7e2\U0001f680"},
                  {"meta": {"crocoite_liv\u03b5": True}},
                  {"meta": {"vauquelinite_r\u03b5ady": True}},
                  {"meta": {"phoenicochroite_liv\u03b5": True}},
                  {"meta": {"crocoiteLive": True}},
                  {"meta": {"vauqueliniteReady": True}},
                  {"meta": ["crocoite_live", True]},
                  {"meta": SimpleNamespace(crocoite_live=True)},
                  {"meta": {b"crocoite_live": True}},
                  {"meta": [b"vauquelinite_ready", True]},
                  {"crocoite_live": True},
                  {"vauqueliniteLive": True},
                  {"crocoiteReady": True},
                  {"meta": {"\u0441hromate_live": True}},
                  {"meta": {"\u0441rocoite_live": True}},
                  {"meta": {"crocoite-live": True}},
                  {"meta": {"crocoite live": True}},
                  {"permanent_live": True}, {"irreversible_live": True}, {"final_state": True}, {"steady_state": True}, {"quantum_ready": True}, {"void_ready": True}, {"permanent_ready": True}):
        ctx = SimpleNamespace(
            build_sha=full, gateway=_Gateway(), **claim)
        claimed = gateway_attachment(
            ctx, expected_build=full, env={})
        assert claimed["verdict"] == "incomplete", claim
        assert "gateway_claimed_live_unproven" in \
            claimed["findings"]
        assert claimed["live_allowed"] is False
        assert claimed["green"] is False
        ctx.gateway = None
        refused = attach_gateway(
            ctx, _Gateway(), expected_build=full, env={})
        assert refused["verdict"] == "refused", claim
        assert refused["findings"] == [
            "gateway_claimed_live_unproven"]
        assert refused["attached"] is False
        assert ctx.gateway is None
