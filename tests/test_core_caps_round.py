"""Core caps round: 0 = unlimited, env knobs read at call time.

Probes the priority fixes: failures/grant-registry unlimited by
default, operations 0 semantics, tool_render bounds reaching
structured rendering, policy audit_log(0), egress 0 (not
deny-everything), antivirus truncated verdict, pdf page cap marker,
plus the rest of the sweep in brief.
"""

from __future__ import annotations

import time
import uuid
from types import SimpleNamespace

import pytest


# ── limits helper ────────────────────────────────────────────────────

def test_env_limit_zero_is_unlimited(monkeypatch):
    from nomorals.core.limits import clip_display, env_limit, tail

    monkeypatch.delenv("NM_CORE_TEST_LIMIT", raising=False)
    assert env_limit("NM_CORE_TEST_LIMIT", 7) == 7
    monkeypatch.setenv("NM_CORE_TEST_LIMIT", "0")
    assert env_limit("NM_CORE_TEST_LIMIT", 7) == 0
    monkeypatch.setenv("NM_CORE_TEST_LIMIT", "-3")
    assert env_limit("NM_CORE_TEST_LIMIT", 7) == 0
    monkeypatch.setenv("NM_CORE_TEST_LIMIT", "junk")
    assert env_limit("NM_CORE_TEST_LIMIT", 7) == 7
    assert tail([1, 2, 3], 0) == [1, 2, 3]  # not the [-0:] accident
    assert tail([1, 2, 3], 2) == [2, 3]
    monkeypatch.setenv("NM_CORE_DISPLAY_MAX_CHARS", "0")
    assert clip_display("x" * 50, 10) == "x" * 50
    monkeypatch.setenv("NM_CORE_DISPLAY_MAX_CHARS", "10")
    assert clip_display("x" * 50, 500).endswith("(+40 more chars)")


# ── failures ─────────────────────────────────────────────────────────

def test_failures_unlimited_by_default(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    monkeypatch.delenv("NM_CORE_FAILURES_MAX_ENTRIES", raising=False)
    from nomorals.core import failures

    failures.clear_failures()
    try:
        for i in range(250):  # past the old 200 ring
            failures.record_failure("probe", RuntimeError(f"boom {i}"))
        assert failures.failure_count() == 250
        assert len(failures.recent_failures(0)) == 250  # 0 = all
        assert len(failures.recent_failures(5)) == 5
        # Persisted store kept everything too.
        from nomorals.core.failure_store import Store

        entries, total = Store("core").load()
        assert len(entries) == 250 and total == 250
        # A finite env cap trims at record time.
        monkeypatch.setenv("NM_CORE_FAILURES_MAX_ENTRIES", "10")
        failures.record_failure("probe", RuntimeError("one more"))
        assert len(failures.recent_failures(0)) == 10
        entries, _ = Store("core").load()
        assert len(entries) == 10
    finally:
        monkeypatch.delenv("NM_CORE_FAILURES_MAX_ENTRIES", raising=False)
        failures.clear_failures()


def test_failure_store_explicit_zero_unlimited(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path))
    from nomorals.core.failure_store import Store

    store = Store("probe", max_entries=0)
    rows = [{"ts": float(i), "site": "s", "exc_type": "E",
             "message": str(i)} for i in range(300)]
    assert store.save(rows, 300)
    entries, total = store.load()
    assert len(entries) == 300 and total == 300


# ── grant registry ───────────────────────────────────────────────────

def _fake_grant(i: int):
    return SimpleNamespace(
        grant_id=f"grt_{i}", ttl_s=3600.0,
        expires_at=time.time() + 3600, patterns=["net.out"],
        actor="probe", note="")


def test_grant_registry_unlimited(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_CORE_GRANTS_MAX_EVENTS", raising=False)
    monkeypatch.delenv("NM_CORE_GRANTS_MAX_LIVE", raising=False)
    from nomorals.core.grant_registry import GrantRegistry

    reg = GrantRegistry(None)
    for i in range(1100):  # past old 1000 events / 512 live
        reg.record_issuance(_fake_grant(i), source="probe")
    assert len(reg.events()) == 1100
    assert len(reg._live) == 1100
    reg.path = tmp_path / "grants.json"
    reg.save()
    reloaded = GrantRegistry(reg.path)
    assert len(reloaded.events()) == 1100
    # Finite env caps bind.
    monkeypatch.setenv("NM_CORE_GRANTS_MAX_LIVE", "5")
    reg2 = GrantRegistry(None)
    for i in range(20):
        reg2.record_issuance(_fake_grant(i), source="probe")
    assert len(reg2._live) == 5


# ── operations ───────────────────────────────────────────────────────

def test_operations_zero_slots_and_ttl():
    from nomorals.core.operations import OperationStore

    store = OperationStore(ttl_s=0, max_slots=0)
    op = store.open("chat", ["a", "b"], now=1000.0)
    assert op is not None
    # Just-opened slot is not evicted by the 0 bound, and the
    # operation never expires.
    assert store.current("chat", now=10**12) is op
    for i in range(600):  # past the old 512 slots
        store.open(f"chat{i}", ["x"], now=1000.0)
    assert store.current("chat", now=1000.0) is op
    result = store.resolve_number("chat", 2, now=10**12)
    assert result.command == "b"


def test_operations_env_knobs(monkeypatch):
    monkeypatch.setenv("NM_CORE_OPERATIONS_MAX_SLOTS", "2")
    monkeypatch.setenv("NM_CORE_OPERATIONS_TTL_S", "0")
    from nomorals.core.operations import OperationStore

    store = OperationStore()
    store.open("a", ["x"], now=0.0)
    store.open("b", ["x"], now=0.0)
    store.open("c", ["x"], now=0.0)
    assert store.current("a", now=10**9) is None  # LRU-evicted
    assert store.current("c", now=10**9) is not None  # ttl 0


# ── tool_render ──────────────────────────────────────────────────────

def test_tool_render_params_reach_structured():
    from nomorals.core.tool_render import render_tool_value

    value = {"items": list(range(100))}
    capped = render_tool_value(value, max_lines=5)
    assert len(capped.splitlines()) <= 6
    assert "more" in capped
    full = render_tool_value(value, max_lines=0, max_items=0)
    assert "• 99" in full and "more)" not in full
    deep = {"a": {"b": {"c": {"d": {"e": {"f": 1}}}}}}
    assert "f: 1" in render_tool_value(deep, max_depth=0)
    assert "f: 1" not in render_tool_value(deep)  # default depth cap
    long_scalar = {"x": "y" * 600}
    assert len(render_tool_value(long_scalar, max_line_chars=0)) > 600
    assert "more chars" in render_tool_value(long_scalar)
    # Plain-string max_lines=0 is unlimited too.
    text = "\n".join(str(i) for i in range(100))
    assert render_tool_value(text, max_lines=0) == text


def test_tool_render_env_knobs(monkeypatch):
    monkeypatch.setenv("NM_CORE_TOOL_RENDER_MAX_ITEMS", "0")
    monkeypatch.setenv("NM_CORE_TOOL_RENDER_MAX_LINES", "0")
    from nomorals.core.tool_render import render_tool_value

    assert "• 99" in render_tool_value(list(range(100)))
    # Explicit param beats env.
    assert "• 99" not in render_tool_value(list(range(100)),
                                           max_items=3)


# ── policy audit ─────────────────────────────────────────────────────

def test_policy_audit_log_zero_is_all():
    from nomorals.core.policy import Policy

    policy = Policy(audit_mode="memory")
    for _ in range(5):
        policy.check("fs.read", actor="probe")
    assert len(policy.audit_log(0)) == 5
    assert len(policy.audit_log(-1)) == 5
    assert len(policy.audit_log(2)) == 2


def test_policy_audit_ring_unlimited_and_env(monkeypatch):
    from nomorals.core.policy import Policy

    monkeypatch.delenv("NM_CORE_POLICY_AUDIT_LIMIT", raising=False)
    policy = Policy(audit_mode="memory")
    for _ in range(2100):  # past the old 2000 ring
        policy.check("fs.read", actor="probe")
    assert len(policy.audit_log(0)) == 2100
    monkeypatch.setenv("NM_CORE_POLICY_AUDIT_LIMIT", "10")
    policy.check("fs.read", actor="probe")
    assert len(policy.audit_log(0)) == 10
    capped = Policy(audit_mode="memory", audit_limit=3)
    for _ in range(5):
        capped.check("fs.read", actor="probe")
    assert len(capped.audit_log(0)) == 3


# ── egress ───────────────────────────────────────────────────────────

def test_egress_zero_is_unlimited_not_deny_all():
    from nomorals.core.egress import EgressToken

    token = EgressToken.mint("probe", domains=["example.com"],
                             max_requests=0, max_bytes=0)
    for _ in range(150):  # past the finite defaults
        token.check_url("https://example.com/x")
        token.consume_request()
        token.consume_bytes(10_000_000)
    assert token.requests_used == 150
    assert token.denied == 0


def test_egress_defaults_and_env(monkeypatch):
    from nomorals.core.egress import EgressToken

    monkeypatch.delenv("NM_CORE_EGRESS_MAX_REQUESTS", raising=False)
    monkeypatch.delenv("NM_CORE_EGRESS_MAX_BYTES", raising=False)
    token = EgressToken.mint("probe", domains=["example.com"])
    assert token.max_requests == 100
    assert token.max_bytes == 10_000_000
    monkeypatch.setenv("NM_CORE_EGRESS_MAX_REQUESTS", "0")
    token2 = EgressToken.mint("probe", domains=["example.com"])
    assert token2.max_requests == 0  # unlimited via env


# ── antivirus ────────────────────────────────────────────────────────

def test_antivirus_truncated_verdict_not_clean(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_CORE_ANTIVIRUS_MAX_FILES", raising=False)
    from nomorals.core.antivirus import scan_path

    for i in range(5):
        (tmp_path / f"f{i}.txt").write_text("hello")
    capped = scan_path(tmp_path, engine="builtin", max_files=2)
    assert capped.truncated is True
    assert capped.verdict == "unknown"  # never plain clean
    assert "TRUNCATED" in capped.detail
    assert capped.to_dict()["truncated"] is True
    full = scan_path(tmp_path, engine="builtin")  # default unlimited
    assert full.truncated is False
    # Honest-unknown law: the builtin signature set is EICAR-only,
    # so a no-match is UNVERIFIED, never "clean" — truncation is
    # the only difference between the capped and full verdicts.
    assert full.verdict == "unknown"
    assert len(full.results) == 5
    exact = scan_path(tmp_path, engine="builtin", max_files=5)
    assert exact.truncated is False and exact.verdict == "unknown"


# ── pdf ──────────────────────────────────────────────────────────────

def test_pdf_pages_unlimited_and_marker(monkeypatch):
    monkeypatch.delenv("NM_CORE_PDF_MAX_PAGES", raising=False)
    from nomorals.core.pdf import read_pdf_page_texts, render_pdf

    data = render_pdf("\n".join(f"line {i} hello" for i in range(300)))
    pages = read_pdf_page_texts(data)
    assert len(pages) > 1
    assert not any("truncated" in p for p in pages)
    capped = read_pdf_page_texts(data, max_pages=1)
    assert "truncated" in capped[-1]
    assert "not extracted" in capped[-1]
    monkeypatch.setenv("NM_CORE_PDF_MAX_PAGES", "2")
    env_capped = read_pdf_page_texts(data)
    assert "truncated" in env_capped[-1]
    assert read_pdf_page_texts(data, max_pages=0) == pages


# ── events ───────────────────────────────────────────────────────────

def test_events_zero_unlimited_and_global_env(monkeypatch):
    from nomorals.core.events import Event, EventBus, _global_bus_from_env

    bus = EventBus(max_queue=0, history=0, dead_letter_limit=0,
                   journal_max_bytes=0)
    for i in range(300):  # past the finite history default
        bus.publish(Event(topic="probe.tick", data={"i": i}))
    assert len(bus.history(0)) == 300
    assert len(bus.history(5)) == 5
    monkeypatch.delenv("NM_CORE_EVENTS_HISTORY", raising=False)
    global_bus = _global_bus_from_env()
    assert global_bus._history_limit == 0
    assert global_bus._dead_letter_limit == 0
    monkeypatch.setenv("NM_CORE_EVENTS_HISTORY", "9")
    assert _global_bus_from_env()._history_limit == 9


# ── progress / inflight / degradation ────────────────────────────────

def test_progress_events_kept_unlimited(monkeypatch):
    monkeypatch.delenv("NM_CORE_PROGRESS_EVENTS_KEPT", raising=False)
    monkeypatch.delenv("NM_CORE_PROGRESS_MAX_ATTEMPTS_PER_SOURCE",
                       raising=False)
    from nomorals.core.progress_events import (
        ProgressTracker,
        max_attempts_per_source,
    )

    tracker = ProgressTracker("probe-op", title="probe")
    for i in range(600):  # past the old 500
        tracker.note(f"n{i}")
    assert len(tracker.events) >= 600
    assert max_attempts_per_source() == 3  # owner-ordered default
    monkeypatch.setenv("NM_CORE_PROGRESS_MAX_ATTEMPTS_PER_SOURCE", "0")
    assert max_attempts_per_source() == 0  # unlimited


def test_inflight_and_degradation_unlimited(monkeypatch):
    monkeypatch.delenv("NM_CORE_INFLIGHT_EVENTS_KEPT", raising=False)
    from nomorals.core.inflight import InflightRegistry

    reg = InflightRegistry()
    for i in range(250):  # past the old 200
        reg._record("completed", f"k{i}")
    assert len(reg.events) == 250

    from nomorals.core.degradation import DegradationLadder, Rung

    ladder = DegradationLadder("probe", [
        Rung("full", lambda: 1),
        Rung("down", lambda: 2, honesty="down"),
    ])
    for i in range(120):  # past the old 50
        ladder._set_rung(1 if i % 2 == 0 else 0, "probe")
    assert len(ladder.transitions()) == 120


# ── inference jobs / jobs ────────────────────────────────────────────

def test_inference_bills_and_max_attempts_zero(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_CORE_INFERENCE_BILLS_KEPT", raising=False)
    from nomorals.core.inference_jobs import (
        InferenceJobStore,
        WalletStore,
    )

    wallet = WalletStore(path=tmp_path / "wallet.json")
    for _ in range(5):
        wallet.credit(10)
    assert len(WalletStore(path=tmp_path / "wallet.json").bills()) == 5
    monkeypatch.setenv("NM_CORE_INFERENCE_BILLS_KEPT", "2")
    wallet.credit(10)
    assert len(WalletStore(path=tmp_path / "wallet.json").bills()) == 2
    monkeypatch.delenv("NM_CORE_INFERENCE_BILLS_KEPT", raising=False)

    store = InferenceJobStore()
    job = store.submit("text_generation", "probe-model",
                       idempotency_token=str(uuid.uuid4()),
                       max_attempts=0)
    assert job.max_attempts == 0
    store.transition(job.token, "started")
    for _ in range(10):  # never dead from exhaustion
        store.record_attempt_failure(job.token)
        store.transition(job.token, "started")
    assert store.get(job.token).status == "started"
    with pytest.raises(Exception):
        store.submit("text_generation", "m",
                     idempotency_token=str(uuid.uuid4()),
                     max_attempts=-1)


def test_jobs_ttl_and_missed_heartbeats_env(monkeypatch):
    from nomorals.core.jobs import Job, JobRegistry

    registry = JobRegistry()
    job = Job(id="j1", tool="probe", status="done",
              started_at=0.0, ended_at=1.0)
    registry._jobs["j1"] = job
    monkeypatch.setenv("NM_CORE_JOBS_TERMINAL_TTL_S", "0")
    assert registry.sweep() == 0  # never sweep
    assert "j1" in registry._jobs
    monkeypatch.delenv("NM_CORE_JOBS_TERMINAL_TTL_S", raising=False)
    assert registry.sweep() == 1


# ── barcode / decoder ────────────────────────────────────────────────

def test_barcode_truncated_flag():
    from nomorals.core.barcode import recover_code128, recover_ean

    capped = recover_ean("5193??345678?", max_candidates=2)
    assert capped["truncated"] is True
    assert len(capped["candidates"]) == 2
    full = recover_ean("5193??345678?", max_candidates=0)
    assert full["truncated"] is False
    assert len(full["candidates"]) == 100
    c128 = recover_code128("AB?D", max_candidates=1)
    assert "truncated" in c128


def test_decoder_env_zero_semantics(monkeypatch):
    from nomorals.core import decoder

    monkeypatch.setenv("NM_DECODER_MATERIALIZE_BYTES", "0")
    assert decoder.materialize_limit() == 0  # unlimited materialize
    monkeypatch.setenv("NM_DECODER_MATERIALIZE_BYTES", "12345")
    assert decoder.materialize_limit() == 12345
    monkeypatch.delenv("NM_DECODER_MATERIALIZE_BYTES")
    assert decoder.materialize_limit() == decoder.MATERIALIZE_LIMIT
    monkeypatch.setenv("NM_DECODER_MIN_FREE_DISK_BYTES", "0")
    assert decoder.min_free_disk_bytes() == 0  # reserve disabled
    monkeypatch.setenv("NM_DECODER_QUARANTINE_BUDGET_BYTES", "0")
    assert decoder.quarantine_budget_bytes() > decoder.QUARANTINE_BUDGET_BYTES


# ── observability / error intelligence / self-heal / shutdown ───────

def test_observability_traces_zero(monkeypatch):
    monkeypatch.delenv("NM_CORE_OBSERVABILITY_MAX_TRACES", raising=False)
    from nomorals.core.observability import Tracer

    tracer = Tracer()
    for i in range(600):  # past the old 512
        with tracer.span(f"s{i}"):
            pass
    assert len(tracer.traces(0)) == 600  # 0 = all
    assert len(tracer.traces(3)) == 3
    capped = Tracer(max_traces=5)
    for i in range(20):
        with capped.span(f"s{i}"):
            pass
    assert len(capped.traces(0)) == 5


def test_error_intelligence_max_groups(tmp_path, monkeypatch):
    monkeypatch.delenv("NM_CORE_ERROR_INTELLIGENCE_MAX_GROUPS",
                       raising=False)
    from nomorals.core.error_intelligence import ErrorIntelligence

    ei = ErrorIntelligence(store_path=str(tmp_path / "kb.json"),
                           max_groups=0)
    assert ei.learning.max_groups == 0
    ei2 = ErrorIntelligence(store_path=str(tmp_path / "kb2.json"))
    assert ei2.learning.max_groups == 0  # unlimited default
    monkeypatch.setenv("NM_CORE_ERROR_INTELLIGENCE_MAX_GROUPS", "42")
    ei3 = ErrorIntelligence(store_path=str(tmp_path / "kb3.json"))
    assert ei3.learning.max_groups == 42


def test_self_heal_probe_budget_zero(monkeypatch):
    from nomorals.core.self_heal import _probe_budget

    monkeypatch.setenv("NM_HEAL_PROBE_MAX_OUTSTANDING", "0")
    assert _probe_budget() == 0  # unlimited
    monkeypatch.setenv("NM_HEAL_PROBE_MAX_OUTSTANDING", "7")
    assert _probe_budget() == 7


def test_shutdown_hook_timeout_zero_waits():
    from nomorals.core.shutdown import ShutdownCoordinator

    coord = ShutdownCoordinator(default_hook_timeout_s=0)
    ran = []
    coord.on_shutdown("probe", timeout_s=0)(
        lambda: ran.append(True))
    report = coord.run("probe")
    assert ran == [True]
    assert report["hooks"][0]["status"] == "ok"
    with pytest.raises(ValueError):
        coord.on_shutdown("bad", timeout_s=-1)(lambda: None)
