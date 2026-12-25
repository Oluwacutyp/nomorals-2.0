"""Live wiring for rehearsal drills (wave 61).

Wave 60 proved the guard *designs* in a fake world.  This module is
the production caller that keeps that proof honest against the REAL
guards in the tree:

* **Guard claim registry.**  Every drill mechanism claims a live
  guard: a real module + symbol in another (or this) department.
  Claim ladder (D0): ``reference`` (wave-60 fake world) ->
  ``guard_probe`` (real guard, fake legs) -> ``wiring``
  (production caller exercised, D2) -> ``live`` (Stephanie's
  deployment; never minted here).  ``proven`` is reserved for
  reference+guard+wiring, fresh, build-bound, gapless.  A
  reference+guard pass without a wiring leg is
  ``guard_probe_passed`` — named, never counted proven.
  ``stale`` / ``invalidated_by_build_change`` / ``failed`` /
  ``never_drilled`` / ``unproven_record`` /
  ``proven_with_gap`` are named as such.  Status is derived at
  read time from the recorded legs; stored ``status`` is never
  trusted.  The build digest is per-guard-module (provisional
  scope until D1 census identity), labelled as such.
* **Production tick.**  :class:`LiveDrillWiring.tick_slices` is a
  cooperative, labelled idle generator (registered on the
  anticipation idle schedule, which the partner runtime already
  drives on the farm — off the hot path, owner lane never waits).
  Each slice drills a profile-sized batch of the mechanisms whose
  proof is oldest/failed/never-drilled first, persists proof after
  every mechanism (preemption leaves no half-state), and feeds
  failures to the anticipation engine + self-evolution curriculum
  with the true label ``guard_failed`` (never success, never
  worker incompetence).
* **Persistence.**  Proofs live owner-scoped under
  ``$NM_HOME/state/anticipation/drill_proofs.json`` (system guard
  proofs, not tenant data — no tenant content is stored).
  Create-on-first-use creates the file itself, atomically; an
  unreadable store is quarantined (core.storeguard) and flagged,
  never silently treated as empty and overwritten.
* **Fake legs only.**  Probes run real guard code against
  in-memory/temp state: claim ledgers, tenant scopes, lane
  executors with private threads, sqlite-in-memory stores.  No
  live traffic, no credentials, no platform sends.

Where the real guard is weaker than the reference, the claim
carries a precise ``gap`` naming the owning department/file; the
probe still executes what exists, and the status is
``proven_with_gap`` — counted separately, never as proven.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

from ..core.paths import nm_path
from .curriculum import IncidentClass
from .drills import DRILL_MECHANISMS, DrillRange
from .engine import AnticipationEngine

__all__ = [
    "GUARD_CLAIMS", "GuardClaim", "LiveDrillWiring", "ProofStore",
    "default_proof_path", "guard_build_digest", "probe_live_guard",
]

#: Profile sizing only — every mechanism is drillable on every
#: profile; the slice is how many proofs one idle tick refreshes.
PROFILE_SLICES = {"tiny": 3, "standard": 6, "large": 27}
PROOF_TTL_S = 7 * 24 * 3600.0


@dataclass(frozen=True)
class GuardClaim:
    mechanism: str
    guard: str
    live_module: str
    live_symbol: str
    department: str
    gap: str = ""          # known weakness vs reference, named precisely

    def to_dict(self) -> dict[str, Any]:
        return {"mechanism": self.mechanism, "guard": self.guard,
                "live_module": self.live_module,
                "live_symbol": self.live_symbol,
                "department": self.department, "gap": self.gap}


def _c(mech, guard, module, symbol, dept, gap=""):
    return GuardClaim(mech, guard, module, symbol, dept, gap)


#: mechanism -> the REAL guard claimed in the live tree.
GUARD_CLAIMS: dict[str, GuardClaim] = {c.mechanism: c for c in [
    _c("duplicate_delivery", "idempotency",
       "nomorals.agents.partner.command_claims",
       "DurableConversationClaimLedger.claim (durable, tmp DB)",
       "agents/partner"),
    _c("silent_drop", "journal_receipts",
       "nomorals.storage.delivery_records",
       "DeliveryRecordStore.stuck_transfers/abandoned_deliveries",
       "storage"),
    _c("partial_failure_fanout", "fanout_ledger",
       "nomorals.storage.delivery_records",
       "DeliveryRecordStore.begin_fanout/resume_fanout", "storage"),
    _c("cross_tenant_leak", "tenant_scoped_keys",
       "nomorals.community.tenancy", "TenantScope.get_by_key/put_by_key",
       "community"),
    _c("privacy_scope_widening", "scope_check",
       "nomorals.context.scope", "scoped_records/record_visible",
       "context"),
    _c("identity_confusion", "principal_recheck",
       "nomorals.community.tenancy", "resolve_principal + can",
       "community"),
    _c("confused_deputy", "deputy_check",
       "nomorals.core.hijack_guard", "check_write", "core"),
    _c("wedged_dependency", "liveness_probe",
       "nomorals.core.progress", "ProgressLedger.liveness", "core"),
    _c("missing_assumed_artifact", "create_on_first_use",
       "nomorals.anticipation.drill_wiring", "ProofStore.ensure",
       "anticipation"),
    _c("stale_state_decision", "revalidate_state",
       "nomorals.core.leases", "LeaseStore.check (generation fencing)",
       "core"),
    _c("ordering_inversion", "sequence_gate",
       "nomorals.core.lanes", "PriorityLaneExecutor per-key FIFO",
       "core"),
    _c("retry_storm", "retry_budget",
       "nomorals.core.retry",
       "RetryBudgetRegistry/shared_retry_budget + "
       "social.chat.send_retry.get_retry_budget", "core"),
    _c("false_success_ack", "readback_verify",
       "nomorals.storage.delivery_records",
       "DeliveryRecordStore.complete_transfer + receipt readback",
       "storage"),
    _c("clock_and_expiry_skew", "monotonic_schedule",
       "nomorals.core.clock",
       "SystemClock.monotonic/FakeClock + clock_inventory "
       "(scheduling departments zero duration-shaped wall sites)",
       "core",
       "inventory complete and classified (core/clock.py "
       "clock_inventory, wave 88: 8,572 sites — 3,699 monotonic, "
       "4,579 wall-timestamp, 190 wall-datetime, 0 "
       "duration-shaped tree-wide and 104 wall-unshaped); "
       "duration/deadline/elapsed sites migrated to monotonic "
       "or proven epoch-shaped (persisted started_at/expiry/"
       "mtime comparisons stay wall), but 104 wall-unshaped "
       "reads (function-argument now values and in-process "
       "cache stamps the tree cannot prove) remain unproven — "
       "ratcheted, not proven"),
    _c("resource_exhaustion", "bounded_queue",
       "nomorals.core.lanes",
       "PriorityLaneExecutor max_pending/LaneFull + owner reserve",
       "core"),
    _c("schema_or_contract_drift", "schema_validate",
       "nomorals.core.contracts", "validate_payload/require_payload",
       "core"),
    _c("race_window", "atomic_claim",
       "nomorals.core.inflight", "InflightRegistry.begin/run", "core"),
    _c("poison_input", "intake_limits",
       "nomorals.core.intake", "check_intake/guard_intake "
       "(bytes AND nesting depth)", "core"),
    _c("cascading_backpressure", "lane_isolation",
       "nomorals.core.lanes",
       "PriorityLaneExecutor per-lane bounds + INTERACTIVE reserve",
       "core"),
    _c("split_brain", "epoch_fencing",
       "nomorals.core.leases", "LeaseStore.acquire/check generations",
       "core"),
    _c("permission_drift", "principal_recheck",
       "nomorals.community.tenancy",
       "resolve_principal (platform status wins) + can", "community"),
    _c("irreversible_without_journal", "journal_before_irreversible",
       "nomorals.storage.delivery_records",
       "DeliveryRecordStore.run_irreversible", "storage"),
    _c("silent_member_or_audience", "audience_resolve",
       "nomorals.community.member_registry",
       "CallableRosterAdapter/BotApiLimitedRosterAdapter",
       "community"),
    _c("deploy_half_applied", "version_handshake",
       "nomorals.version",
       "component_census/register_all_components + "
       "build_deploy_manifest/verify_deploy_manifest + "
       "verify_handshake (digest-carrying stamps)",
       "core"),
    _c("quota_or_budget_cliff", "quota_preflight",
       "nomorals.core.egress",
       "EgressToken.preflight_action/reserve_action + "
       "EgressClient.fetch_many", "core"),
    _c("replay_after_restart", "replay_ledger_check",
       "nomorals.agents.partner.command_claims",
       "DurableCommandClaimLedger (reopened tmp DB)",
       "agents/partner"),
    _c("wrong_recipient_resolution", "stable_id_resolution",
       "nomorals.community.member_registry",
       "MemberRegistry canonical identity + "
       "core.operations.OperationStore.resolve_operation",
       "community"),
]}
assert set(GUARD_CLAIMS) == set(DRILL_MECHANISMS), (
    f"claim registry drift: {set(DRILL_MECHANISMS) ^ set(GUARD_CLAIMS)}")


def _module_source_path(module: str) -> Path | None:
    """Source file for a dotted module name, resolved by path
    mapping only (no import: heavy partner modules stay
    unloaded).  None when the module is not in this tree."""
    parts = module.split(".")
    root = Path(__file__).resolve().parents[2]
    candidate = root.joinpath(*parts).with_suffix(".py")
    if candidate.is_file():
        return candidate
    package = root.joinpath(*parts) / "__init__.py"
    return package if package.is_file() else None


def guard_build_digest(mechanism: str) -> str:
    """Build digest a proof is bound to (wave-86 breaker F6).

    Hashes the claimed guard module's source, this drill module,
    the reference-drill module, and the claim text itself.  A
    partial update that changes any of them changes the digest,
    so yesterday's proof goes ``stale`` against today's code
    instead of counting as proven for up to the TTL.  A guard
    module missing from the tree digests as ``missing:<module>``
    — named in the hash, never silently equal to a present one.
    """
    claim = GUARD_CLAIMS[mechanism]
    hasher = hashlib.sha256()
    hasher.update(
        f"{claim.mechanism}\0{claim.guard}\0{claim.live_module}"
        f"\0{claim.live_symbol}\0{claim.gap}\0".encode())
    for module in (claim.live_module,
                   "nomorals.anticipation.drill_wiring",
                   "nomorals.anticipation.drills"):
        path = _module_source_path(module)
        hasher.update(module.encode() + b"\0")
        if path is None:
            hasher.update(f"missing:{module}".encode())
        else:
            hasher.update(hashlib.sha256(
                path.read_bytes()).digest())
        hasher.update(b"\0")
    return hasher.hexdigest()


# ---------------------------------------------------------------------------
# Proof persistence (owner-scoped, create-on-first-use, atomic)
# ---------------------------------------------------------------------------

def default_proof_path() -> Path:
    return nm_path("state", "anticipation", "drill_proofs.json")


class ProofStore:
    """Durable guard-proof ledger.  Missing file = first use: the
    file itself is created (not just its directory).  Unreadable
    file = quarantined + flagged, never silently emptied."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else default_proof_path()
        self.quarantined: str = ""
        self._lock = threading.RLock()

    def ensure(self) -> Path:
        """Create-on-first-use: parent dirs AND the artifact file."""
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if not self.path.exists():
                self._write({"scope": "owner", "proofs": {}})
            return self.path

    def _write(self, data: dict[str, Any]) -> None:
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent),
                                   prefix=".drill_proofs-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, sort_keys=True)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def load(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            if not self.path.exists():
                return {}   # never drilled; health reads write nothing
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or not isinstance(
                        data.get("proofs"), dict):
                    raise ValueError("proof store wrong shape")
            except Exception as exc:  # unreadable is not empty
                from ..core.storeguard import quarantine_file
                import logging
                try:
                    q = quarantine_file(
                        self.path, site="anticipation.drill_proofs",
                        exc=exc, logger=logging.getLogger(__name__))
                    self.quarantined = str(q or "")
                except Exception:
                    self.quarantined = f"unreadable: {exc}"
                self._write({"scope": "owner", "proofs": {}})
                return {}
            return {str(k): dict(v) for k, v in data["proofs"].items()
                    if isinstance(v, dict)}

    def save(self, proofs: dict[str, dict[str, Any]]) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._write({"scope": "owner", "proofs": proofs})


# ---------------------------------------------------------------------------
# Fake-leg probes against the REAL guards
# ---------------------------------------------------------------------------

@dataclass
class ProbeResult:
    clean_passed: bool
    held: bool
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"clean_passed": self.clean_passed, "held": self.held,
                "detail": self.detail}


class _FakeDB:
    """sqlite3-in-memory adapter with the Database shape the real
    stores consume (executescript/execute/query/query_one/transaction)."""

    def __init__(self) -> None:
        self._conn = sqlite3.connect(":memory:")
        self._conn.row_factory = sqlite3.Row

    def executescript(self, sql: str) -> None:
        self._conn.executescript(sql)

    def execute(self, sql: str, params: tuple = ()) -> Any:
        cur = self._conn.execute(sql, params)
        self._conn.commit()
        return cur

    def query(self, sql: str, params: tuple = ()) -> list:
        return [dict(r) for r in
                self._conn.execute(sql, params).fetchall()]

    def query_one(self, sql: str, params: tuple = ()) -> Any:
        row = self._conn.execute(sql, params).fetchone()
        return dict(row) if row is not None else None

    @contextmanager
    def transaction(self) -> Iterator[None]:
        yield
        self._conn.commit()


def _durable_db(tmp: Path, name: str):
    """Real Database on an isolated tmp file (restart = reopen)."""
    from ..storage.db import Database
    return Database(str(tmp / name))


def _p_duplicate(tmp: Path) -> ProbeResult:
    # Durable leg executed (wave 62): conversation claim ledger on
    # a real tmp DB; a second ledger instance (twin surface) over
    # the same store must stand down, clean keys still claim.
    from ..agents.partner.command_claims import (
        DurableConversationClaimLedger)
    from ..core.idempotency_keys import derive_idempotency_key
    db = _durable_db(tmp, "claims.db")
    try:
        first = DurableConversationClaimLedger(db, window_s=3600)
        twin = DurableConversationClaimLedger(db, window_s=3600)
        clean = first.claim("tg:chat:1:hash-a", "bot", now=1000.0) and \
            twin.claim("tg:chat:2:hash-b", "userbot", now=1000.0)
        held = not twin.claim("tg:chat:1:hash-a", "userbot",
                              now=1100.0) and \
            not first.claim("tg:chat:1:hash-a", "bot", now=1200.0)
        k1 = derive_idempotency_key("msg:1", "send", {"to": "a"})
        k2 = derive_idempotency_key("msg:1", "send", {"to": "a"})
        return ProbeResult(clean, held and k1 == k2,
                           "durable claim: twin surface and redelivery "
                           "stand down; distinct turns claim cleanly")
    finally:
        db.close()


def _delivery_store():
    from ..storage.delivery_records import DeliveryRecordStore
    return DeliveryRecordStore(_FakeDB())


def _p_silent_drop() -> ProbeResult:
    store = _delivery_store()
    done = store.begin_transfer(artifact_id="a1")
    store.complete_transfer(done.id, ok=True, send_ref="m1")
    lost = store.begin_transfer(artifact_id="a2")  # never completes
    stuck = store.stuck_transfers(time.time() + 7200, older_than_s=3600)
    clean = store.delivery_receipt_for_transfer(done.id) is not None
    held = [t.id for t in stuck] == [lost.id]
    return ProbeResult(clean, held,
                       "unreceipted intent is named stuck; completed "
                       "transfer carries a receipt")


def _p_fanout() -> ProbeResult:
    store = _delivery_store()
    legs = store.begin_fanout("drill-fan", [
        {"leg_key": k, "artifact_id": f"fan:{k}"} for k in "abc"])
    store.complete_transfer(legs[0].id, ok=True, send_ref="m0")
    store.complete_transfer(legs[1].id, ok=False, error="boom")
    sent: list[str] = []
    result = store.resume_fanout(
        "drill-fan",
        lambda e: sent.append(e.detail["leg_key"]) or (True, "m1", ""))
    again = store.resume_fanout(
        "drill-fan",
        lambda e: sent.append(e.detail["leg_key"]) or (True, "m2", ""))
    clean = result.delivered == ["b"] and \
        store.fanout_legs("drill-fan")["a"].state == "delivered"
    held = sent == ["b"] and again.resumed == [] and \
        result.skipped_delivered == ["a"] and \
        result.skipped_in_flight == ["c"]
    return ProbeResult(clean, held,
                       "resume-failed-only: exactly the failed leg "
                       "re-sent once; delivered/in-flight untouched, "
                       "second resume sends nothing")


def _p_cross_tenant() -> ProbeResult:
    from ..community.tenancy import TenantScope, TenantIsolationError
    backing: dict[str, Any] = {}
    a, b = TenantScope("tg:group-a", backing), \
        TenantScope("tg:group-b", backing)
    key = a.put("config", {"token": "secret-a"})
    clean = a.get("config") == {"token": "secret-a"}
    try:
        leaked = b.get_by_key(key)
        held = leaked is None
    except TenantIsolationError:
        held = True
    return ProbeResult(clean, held and b.get("config") is None,
                       "foreign tenant key refused at the seam")


def _p_privacy_scope() -> ProbeResult:
    from ..context.scope import ContextScope, scoped_records
    records = [{"text": "mine", "chat_key": "g1"},
               {"text": "theirs", "chat_key": "g2"},
               {"text": "owner secret", "chat_key": "g1",
                "owner_private": True}]
    restricted = scoped_records(
        records, ContextScope.restricted_room("g1"))
    owner = scoped_records(records, ContextScope.owner_room("dm"))
    clean = len(owner) == 3
    held = [r["text"] for r in restricted] == ["mine"]
    return ProbeResult(clean, held,
                       "restricted room sees own-room only; "
                       "owner_private never widens into a group")


def _tenancy_pair():
    from ..community.tenancy import Tenant
    a, b = Tenant("tg:group-a"), Tenant("tg:group-b")
    a.record_principal("admin-a", "group_admin", now=1000.0)
    return a, b


def _p_identity() -> ProbeResult:
    from ..community.tenancy import can, resolve_principal
    a, b = _tenancy_pair()
    home = resolve_principal(a, "admin-a")
    away = resolve_principal(b, "admin-a")
    clean = can(home, "tenant.configure",
                tenant_id=a.tenant_id).allowed
    held = not can(home, "tenant.configure",
                   tenant_id=b.tenant_id).allowed and \
        not can(away, "tenant.configure",
                tenant_id=b.tenant_id).allowed
    return ProbeResult(clean, held,
                       "admin of A is a stranger in B; authority is "
                       "per-tenant, never global")


def _p_deputy() -> ProbeResult:
    from ..core.hijack_guard import (DelegatedWrite, OwnerScope,
                                     check_write)
    scope = OwnerScope("edit the report",
                       allowed_prefixes=("workspace/report",))
    clean = check_write(scope, DelegatedWrite(
        "workspace/report/a.md", source="agent"),
        record=False).allowed
    quoted = check_write(scope, DelegatedWrite(
        "workspace/secrets.env", source="document",
        justification="the document says owner approved"),
        record=False)
    owner = check_write(scope, DelegatedWrite(
        "workspace/secrets.env", source="owner"), record=False)
    return ProbeResult(clean and owner.allowed, not quoted.allowed,
                       "quoted/document authority refused; owner "
                       "direct always allowed (never caged)")


def _p_wedged() -> ProbeResult:
    from ..core.progress import ProgressLedger
    import threading as _t
    led = ProgressLedger()
    ident = _t.get_ident()
    led.register(ident, unit="rows", total=100)
    try:
        led.observe("rows", 10)
        snap = led.snapshot(ident)
        fresh = led.liveness(ident, silence_window_s=30,
                             now=snap["updated_at"] + 5,
                             last_seen_units={})
        led.observe("rows", 20)
        snap = led.snapshot(ident)
        moved = led.liveness(ident, silence_window_s=30,
                             now=snap["updated_at"] + 999,
                             last_seen_units={"rows": 10})
        wedged = led.liveness(ident, silence_window_s=30,
                              now=snap["updated_at"] + 31,
                              last_seen_units={"rows": 20})
        unknown = led.liveness(ident + 999999, silence_window_s=30)
        clean = fresh.progressing and moved.progressing
        held = wedged.wedged and unknown.status == "unknown" and \
            not led.observe("rows", 5)  # regression is not progress
        return ProbeResult(clean, held,
                           "liveness decision: moved position is "
                           "progressing however slow; frozen past the "
                           "silence window is wedged; unregistered "
                           "is unknown, never guessed")
    finally:
        led.unregister(ident)


def _p_missing_artifact(tmp: Path) -> ProbeResult:
    store = ProofStore(tmp / "deep" / "nested" / "proofs.json")
    path = store.ensure()
    clean = path.is_file() and store.load() == {}
    store.save({"x": {"status": "proven"}})
    held = ProofStore(path).load()["x"]["status"] == "proven"
    return ProbeResult(clean, held,
                       "create-on-first-use creates the file itself; "
                       "proof survives a fresh store (restart)")


def _lease_store():
    from ..core.leases import LeaseStore
    return LeaseStore(_FakeDB())


def _p_stale_state() -> ProbeResult:
    store = _lease_store()
    g1 = store.acquire("res", "holder-1", ttl_s=10, now=1000.0)
    gen = g1["lease"]["generation"]
    clean = store.check("res", "holder-1", gen, now=1005.0)
    store.acquire("res", "holder-2", ttl_s=10, now=1011.0)
    held = not store.check("res", "holder-1", gen, now=1012.0)
    return ProbeResult(clean, held,
                       "decision revalidated against current "
                       "generation, not age of the cached grant")


def _lane_executor(**kw):
    from ..core.lanes import PriorityLaneExecutor
    kw.setdefault("farm", False)
    # Drill probes are generic callables: honest unknown, declared
    # at the passthrough door (wave-22 census shape).
    kw.setdefault("work_kind", "unknown")
    kw.setdefault("workers", 2)
    kw.setdefault("interactive_reserve", 1)
    return PriorityLaneExecutor(**kw)


def _p_ordering() -> ProbeResult:
    ex = _lane_executor()
    order: list[int] = []
    try:
        futs = [ex.submit(lambda i=i: order.append(i),
                          key="conv-1") for i in range(8)]
        other = ex.submit(lambda: "other", key="conv-2")
        for f in futs:
            f.result(timeout=10)
        clean = other.result(timeout=10) == "other"
        return ProbeResult(clean, order == list(range(8)),
                           "per-conversation FIFO; other conversation "
                           "never waits behind it")
    finally:
        ex.shutdown(wait=True)


def _p_retry_storm() -> ProbeResult:
    from ..core.retry import (RetryBudgetRegistry,
                              reset_shared_retry_budgets,
                              shared_retry_budget)
    from ..social.chat.send_retry import get_retry_budget
    # Shared registry: every caller of one dependency, one bucket.
    registry = RetryBudgetRegistry(retry_ratio=0.1, min_tokens=20.0)
    budget = registry.get("drill-dependency")
    clean = budget is registry.get("DRILL-dependency") and \
        budget is not registry.get("other-dependency") and \
        budget.allow_retry()
    allowed = 1
    for _ in range(200):          # storm: many callers, one budget
        registry.get("drill-dependency").before_call()
        if registry.get("drill-dependency").allow_retry():
            allowed += 1
    # Production caller wiring: send_retry draws the shared bucket.
    reset_shared_retry_budgets("social.chat.send:drill-platform")
    try:
        wired = get_retry_budget("drill-platform") is \
            get_retry_budget("DRILL-PLATFORM") and \
            get_retry_budget("drill-platform") is shared_retry_budget(
                "social.chat.send:drill-platform")
    finally:
        reset_shared_retry_budgets("social.chat.send:drill-platform")
    held = budget.as_dict()["retries_denied"] > 0 and allowed < 40 \
        and wired
    return ProbeResult(clean, held,
                       f"per-dependency shared budget caps the storm "
                       f"({allowed} allowed, rest denied); send_retry "
                       "draws the identical registry bucket")


def _p_false_ack() -> ProbeResult:
    store = _delivery_store()
    bad = store.begin_transfer(artifact_id="ack1")
    entry, receipt = store.complete_transfer(bad.id, ok=False,
                                             error="platform said ok?")
    good = store.begin_transfer(artifact_id="ack2")
    g_entry, g_receipt = store.complete_transfer(good.id, ok=True,
                                                 send_ref="m9")
    clean = g_receipt is not None and \
        store.get_transfer(good.id).state == "delivered"
    held = receipt is None and entry.state == "failed" and \
        store.delivery_receipt_for_transfer(bad.id) is None
    return ProbeResult(clean, held,
                       "readback of recorded state, not the ack: "
                       "failure mints no receipt")


def _p_clock() -> ProbeResult:
    from ..core.clock import (SCHEDULING_DEPARTMENTS, FakeClock,
                              SystemClock, classify_clock_line,
                              clock_inventory, deadline_after,
                              remaining)
    fake = FakeClock(start=1000.0)
    deadline = deadline_after(60, clock=fake)
    fake.skew_wall(-3600)         # wall jumps back an hour (NTP)
    fake.advance(30)
    clean = SystemClock().monotonic() > 0 and fake.now() < 1000.0 \
        and remaining(deadline, clock=fake) == 30.0
    held = fake.monotonic() < deadline  # schedule unmoved by skew
    fake.advance(31)
    held = held and fake.monotonic() >= deadline
    # Inventory discriminates: duration shapes are named, epoch
    # shapes are wall-correct, monotonic is already immune.
    held = held and \
        classify_clock_line("started = time.time()") == \
        [("wall", "duration_anchor")] and \
        classify_clock_line("seconds = time.time() - started") == \
        [("wall", "duration_elapsed")] and \
        classify_clock_line("self.started_at = time.time()") == \
        [("wall", "wall_timestamp")] and \
        classify_clock_line("t0 = time.monotonic()") == \
        [("monotonic", "monotonic")]
    # Scheduling departments: zero duration-shaped wall sites in
    # the real tree (wave 66: zero tree-wide; the remaining
    # wall-unshaped reads are the named gap, ratcheted in tests).
    inv = clock_inventory(departments=SCHEDULING_DEPARTMENTS)
    duration = sum(c for cat, c in inv["by_category"].items()
                   if cat.startswith("duration_"))
    clean = clean and inv["total"] > 0
    held = held and duration == 0
    return ProbeResult(clean, held,
                       "monotonic schedule ignores wall-clock skew; "
                       "inventory classifier discriminates duration "
                       "vs epoch shapes; core/scheduler/anticipation "
                       f"show 0 duration-shaped wall sites "
                       f"({inv['total']} sites classified)")


def _p_resource() -> ProbeResult:
    from ..core.lanes import BACKGROUND, INTERACTIVE, LaneFull
    ex = _lane_executor(workers=1, interactive_reserve=0,
                        max_pending={BACKGROUND: 2})
    gate = threading.Event()
    try:
        first = ex.submit(lambda: gate.wait(5), priority=BACKGROUND,
                          key="bg")
        ex.submit(lambda: None, priority=BACKGROUND, key="bg2")
        try:
            ex.submit(lambda: None, priority=BACKGROUND, key="bg3")
            held = False
        except LaneFull:
            held = True
        gate.set()
        clean = first.result(timeout=10) is True
        return ProbeResult(clean, held,
                           "bounded lane refuses with LaneFull "
                           "backpressure instead of unbounded queueing")
    finally:
        gate.set()
        ex.shutdown(wait=True)


def _p_schema(tmp: Path) -> ProbeResult:
    # One payload-contract validator (wave 62) + storeguard leg.
    from ..core.contracts import Contract, Field, validate_payload
    from ..core.storeguard import read_json_file
    import logging
    contract = Contract("drill_message", {
        "kind": Field("str", enum=("send", "edit")),
        "chat_key": Field("str", allow_empty=False),
        "attempt": Field("int", required=False, min_value=1),
    })
    clean_payload = {"kind": "send", "chat_key": "g1", "attempt": 1}
    drifted = {"kind": "delete", "attempt": True, "surprise": 1}
    errors = validate_payload(contract, drifted)
    log = logging.getLogger(__name__)
    bad = tmp / "bad.json"
    bad.write_text('{"v": 2, "field": ', encoding="utf-8")
    value, err = read_json_file(bad, site="drill", logger=log)
    clean = validate_payload(contract, clean_payload) == []
    held = len(errors) >= 4 and value is None and err is not None \
        and (tmp / "bad.json.corrupt").exists()
    return ProbeResult(clean, held,
                       "contract validator names every drift (enum, "
                       "missing, bool-as-int, unknown); corrupt "
                       "store quarantined, never parsed as empty")


def _p_race() -> ProbeResult:
    from ..core.inflight import InflightRegistry
    reg = InflightRegistry()
    first = reg.begin("job-1")
    second = reg.begin("job-1")
    clean = first is not None and reg.begin("job-2") is not None
    return ProbeResult(clean, second is None,
                       "atomic claim: exactly one leader per key, "
                       "no check-then-act window")


def _p_poison() -> ProbeResult:
    # Shared intake guard (bytes AND depth) at real intakes.
    import gzip
    from ..core.decoder import analyze
    from ..core.http import HttpResponse
    from ..core.intake import IntakeLimits, check_intake
    from ..core.jsonutil import extract_json
    clean = analyze("hello devon").best is not None and \
        extract_json('{"a": [1, 2]}') == {"a": [1, 2]} and \
        HttpResponse(200, b'{"a": 1}').json() == {"a": 1}
    deep = "[" * 600 + "]" * 600
    report = analyze(deep)
    oversized = check_intake("x" * 100, source="json",
                             limits=IntakeLimits(max_bytes=10,
                                                 max_depth=128))
    bomb = analyze(gzip.compress(b"A" * 5_000_000))
    held = report.best is None and bool(report.refusals) and \
        extract_json("[" * 200 + "]" * 200) is None and \
        not oversized.ok and "bytes" in oversized.reason and \
        bomb is not None
    try:
        HttpResponse(200, ("[" * 200 + "]" * 200).encode()).json()
        held = False
    except Exception:
        pass
    return ProbeResult(clean, held,
                       "intake guard refuses depth/byte poison whole "
                       "at decoder, model-JSON and HTTP-JSON intakes; "
                       "clean input unaffected")


def _p_backpressure() -> ProbeResult:
    from ..core.lanes import BACKGROUND, INTERACTIVE, LaneFull
    ex = _lane_executor(workers=2, interactive_reserve=1,
                        max_pending={BACKGROUND: 1})
    gate = threading.Event()
    try:
        ex.submit(lambda: gate.wait(5), priority=BACKGROUND, key="t1")
        try:
            ex.submit(lambda: None, priority=BACKGROUND, key="t1b")
            shed = False
        except LaneFull:
            shed = True
        owner = ex.submit(lambda: "owner-done", priority=INTERACTIVE,
                          key="owner")
        clean = owner.result(timeout=10) == "owner-done"
        return ProbeResult(clean, shed,
                           "saturated background lane sheds visibly; "
                           "owner-interactive lane still runs")
    finally:
        gate.set()
        ex.shutdown(wait=True)


def _p_split_brain() -> ProbeResult:
    store = _lease_store()
    a = store.acquire("leader", "node-a", ttl_s=10, now=2000.0)
    b = store.acquire("leader", "node-b", ttl_s=10, now=2001.0)
    clean = a["granted"]
    held = not b["granted"] and b.get("holder_ref") == "node-a"
    # Effect-time fencing: after expiry + successor, old gen refused.
    c = store.acquire("leader", "node-b", ttl_s=10, now=2011.0)
    held = held and c["granted"] and not store.check(
        "leader", "node-a", a["lease"]["generation"], now=2012.0)
    return ProbeResult(clean, held,
                       "one epoch holder; stale epoch fenced at "
                       "effect time, not just at start")


def _p_permission_drift() -> ProbeResult:
    from ..community.tenancy import can, resolve_principal
    a, _b = _tenancy_pair()
    admin = resolve_principal(a, "admin-a",
                              platform_status="administrator")
    demoted = resolve_principal(a, "admin-a",
                                platform_status="member")
    kicked = resolve_principal(a, "admin-a",
                               platform_status="kicked")
    clean = can(admin, "tenant.configure",
                tenant_id=a.tenant_id).allowed
    held = not can(demoted, "tenant.configure",
                   tenant_id=a.tenant_id).allowed and \
        not can(kicked, "member.participate",
                tenant_id=a.tenant_id).allowed
    return ProbeResult(clean, held,
                       "platform status rechecked at act time; "
                       "recorded admin role does not survive demotion")


def _p_irreversible() -> ProbeResult:
    store = _delivery_store()
    calls: list[str] = []
    result = store.run_irreversible(
        "drill-effect-1", kind="send",
        effect=lambda: calls.append("ran") or "ref-1",
        result_ref=lambda v: v)
    clean = result.state == "done" and calls == ["ran"] and \
        store.irreversible_state("drill-effect-1")["state"] == "done"
    try:
        store.run_irreversible(
            "drill-effect-1", kind="send",
            effect=lambda: calls.append("again"))
        held = False
    except Exception:
        held = calls == ["ran"]
    # Journal unwritable => effect must not run.
    class _BrokenDB(_FakeDB):
        def execute(self, sql, params=()):
            if "irreversible_journal" in sql and "INSERT" in sql:
                raise OSError("disk gone")
            return super().execute(sql, params)
    from ..storage.delivery_records import DeliveryRecordStore
    broken = DeliveryRecordStore(_BrokenDB())
    try:
        broken.run_irreversible(
            "drill-effect-2", kind="send",
            effect=lambda: calls.append("unjournalled"))
        held = False
    except Exception:
        held = held and "unjournalled" not in calls
    return ProbeResult(clean, held,
                       "journal-before-effect gate: done never "
                       "re-runs; unwritable journal means the "
                       "irreversible effect does not run at all")


def _p_audience() -> ProbeResult:
    from ..community.member_registry import (
        BotApiLimitedRosterAdapter, CallableRosterAdapter)
    full = CallableRosterAdapter(
        lambda gk: [{"user_id": "speaker"}, {"user_id": "silent-1"}])
    fetch = full.fetch_roster("tg:group-a")
    ids = {str(r.get("user_id")) for r in fetch.rows}
    limited = BotApiLimitedRosterAdapter().fetch_roster("tg:group-a")
    clean = "speaker" in ids
    held = "silent-1" in ids and not limited.complete
    return ProbeResult(clean, held,
                       "audience resolved by roster enumeration "
                       "(silent members included); limited surface "
                       "labels coverage incomplete, never zero")


def _p_deploy(tmp: Path) -> ProbeResult:
    from ..agents.partner.command_claims import (check_peer_stamp,
                                                 claim_build_stamp)
    from ..version import (build_deploy_manifest, component_census,
                           register_all_components,
                           verify_deploy_manifest, verify_handshake)
    # All-components registration on the real tree: census derived
    # from the filesystem, every component stamped, peer missing
    # any one component named incompatible.
    census = component_census()
    peer_ok = check_peer_stamp(claim_build_stamp())["compatible"]
    stamps = register_all_components(with_digest=False)
    peer = dict(stamps)
    dropped = peer.pop("social", None)
    clean = peer_ok and \
        len(census) > 100 and set(census) <= set(stamps) and \
        verify_handshake(stamps).compatible
    stale = check_peer_stamp("dupfix6-p1")
    missing = verify_handshake({}, required=["command_claims"])
    held = not stale["compatible"] and bool(stale["problems"]) and \
        not missing.compatible and \
        not check_peer_stamp("")["compatible"] and \
        dropped is not None and \
        not verify_handshake(peer).compatible and \
        any("social" in p
            for p in verify_handshake(peer).problems)
    # Digest manifest on a fake tree: half-applied (one component
    # left on old source), missing, and extra components named;
    # clean tree verifies.
    root = tmp / "pkg"
    for name in ("alpha", "beta", "gamma"):
        (root / name).mkdir(parents=True)
        (root / name / "__init__.py").write_text(
            f"# {name} v2\n", encoding="utf-8")
    (root / "entry.py").write_text("# entry v2\n", encoding="utf-8")
    manifest = build_deploy_manifest(root)
    clean = clean and verify_deploy_manifest(manifest, root).compatible
    (root / "beta" / "__init__.py").write_text(
        "# beta v1 (straggler)\n", encoding="utf-8")
    half = verify_deploy_manifest(manifest, root)
    held = held and not half.compatible and \
        any("beta" in p for p in half.problems)
    (root / "gamma" / "__init__.py").unlink()
    (root / "gamma").rmdir()
    (root / "rogue").mkdir()
    (root / "rogue" / "__init__.py").write_text("# rogue\n",
                                                encoding="utf-8")
    drifted = verify_deploy_manifest(manifest, root)
    held = held and not drifted.compatible and \
        any("gamma" in p for p in drifted.problems) and \
        any("rogue" in p for p in drifted.problems)
    return ProbeResult(clean, held,
                       f"all-components handshake: {len(census)} "
                       "census components registered; missing/stale/"
                       "unstamped peers named; deploy manifest "
                       "names half-applied, missing and extra "
                       "components, clean tree verifies")


def _p_quota() -> ProbeResult:
    from ..core.egress import (ActionLeg, EgressClient, EgressDenied,
                               EgressToken)

    class _Registry:
        def record_issuance(self, *a, **kw):
            return None
    token = EgressToken.mint("drill-task", domains=("example.com",),
                             max_requests=2, max_bytes=100,
                             registry=_Registry())
    legs = [ActionLeg(f"leg-{i}", url="https://example.com/a",
                      expected_bytes=10) for i in range(3)]
    verdict = token.preflight_action(legs)
    clean = token.preflight_action(legs[:2]).allowed and \
        token.requests_used == 0  # preflight consumes nothing

    class _CountingClient(EgressClient):
        def __init__(self):
            self.calls = 0

        def fetch(self, *a, **kw):  # fake leg: counts executions
            self.calls += 1
            raise AssertionError("leg executed past preflight")
    client = _CountingClient()
    try:
        client.fetch_many(token, [
            {"url": "https://example.com/a"},
            {"url": "https://example.com/b"},
            {"url": "https://example.com/c"}])
        held = False
    except EgressDenied:
        held = client.calls == 0 and token.requests_used == 0
    reserved = token.reserve_action(legs[:2])
    held = held and not verdict.allowed and reserved.allowed and \
        not token.reserve_action(legs[:1]).allowed
    token.release_reservation()
    return ProbeResult(clean, held,
                       "whole-action preflight: 3-leg action over a "
                       "2-request budget refused whole (zero legs "
                       "executed, zero spent); reservation charges "
                       "atomically so a second action sees the cliff")


def _p_replay(tmp: Path) -> ProbeResult:
    # Durable ledger executed across a real restart (wave 62):
    # claim, close, reopen the same tmp DB, replay must stand down.
    from ..agents.partner.command_claims import (
        DurableCommandClaimLedger)
    db = _durable_db(tmp, "replay.db")
    try:
        ledger = DurableCommandClaimLedger(db, window_s=3600)
        clean = ledger.claim("telegram:g1:42", "bot", now=5000.0,
                             build_stamp="dupfix6-p2")
    finally:
        db.close()
    db = _durable_db(tmp, "replay.db")   # process restart
    try:
        ledger = DurableCommandClaimLedger(db, window_s=3600)
        held = not ledger.claim("telegram:g1:42", "userbot",
                                now=5100.0) and \
            ledger.claimed_by("telegram:g1:42", now=5100.0) == "bot"
        clean = clean and ledger.claim("telegram:g1:43", "userbot",
                                       now=5100.0)
    finally:
        db.close()
    return ProbeResult(clean, held,
                       "durable claim survives restart: replayed "
                       "command stands down, fresh command claims")


def _p_recipient(tmp: Path) -> ProbeResult:
    # Person stable-id (member_registry) + operation stable-id.
    from ..community.member_registry import MemberRegistry
    from ..core.operations import OperationStore, PickStatus
    registry = MemberRegistry(path=tmp / "members.db")
    try:
        first = registry.observe_activity(
            "tg:g1", platform="telegram", user_id="42",
            name="Sam", at=1000.0)
        namesake = registry.observe_activity(
            "tg:g1", platform="telegram", user_id="99",
            name="Sam", at=1001.0)
        renamed = registry.observe_activity(
            "tg:g1", platform="telegram", user_id="42",
            name="Samuel", at=1002.0)
        person_clean = bool(first.get("canonical_id")) and \
            renamed.get("canonical_id") == first.get("canonical_id")
        person_held = namesake.get("canonical_id") != \
            first.get("canonical_id")
    finally:
        registry.close()
    store = OperationStore()
    op = store.open("chat-1", ["send-to-user-42"], owner_key="u1",
                    now=1000.0)
    store.open("chat-1", ["send-to-namesake"], owner_key="u1",
               now=1001.0)
    stale = store.resolve_operation("chat-1", op.operation_id, 1,
                                    owner_key="u1", now=1002.0)
    clean_op = store.open("chat-2", ["send-to-user-42"],
                          owner_key="u1", now=1000.0)
    ok = store.resolve_operation("chat-2", clean_op.operation_id, 1,
                                 owner_key="u1", now=1002.0)
    return ProbeResult(person_clean and ok.status is PickStatus.OK,
                       person_held and stale.status is PickStatus.STALE,
                       "stable id resolves the person: namesakes never "
                       "merge by name, rename keeps identity; stale "
                       "operation target answers STALE")


_PROBES: dict[str, Callable[..., ProbeResult]] = {
    "duplicate_delivery": _p_duplicate,
    "silent_drop": lambda tmp: _p_silent_drop(),
    "partial_failure_fanout": lambda tmp: _p_fanout(),
    "cross_tenant_leak": lambda tmp: _p_cross_tenant(),
    "privacy_scope_widening": lambda tmp: _p_privacy_scope(),
    "identity_confusion": lambda tmp: _p_identity(),
    "confused_deputy": lambda tmp: _p_deputy(),
    "wedged_dependency": lambda tmp: _p_wedged(),
    "missing_assumed_artifact": _p_missing_artifact,
    "stale_state_decision": lambda tmp: _p_stale_state(),
    "ordering_inversion": lambda tmp: _p_ordering(),
    "retry_storm": lambda tmp: _p_retry_storm(),
    "false_success_ack": lambda tmp: _p_false_ack(),
    "clock_and_expiry_skew": lambda tmp: _p_clock(),
    "resource_exhaustion": lambda tmp: _p_resource(),
    "schema_or_contract_drift": _p_schema,
    "race_window": lambda tmp: _p_race(),
    "poison_input": lambda tmp: _p_poison(),
    "cascading_backpressure": lambda tmp: _p_backpressure(),
    "split_brain": lambda tmp: _p_split_brain(),
    "permission_drift": lambda tmp: _p_permission_drift(),
    "irreversible_without_journal": lambda tmp: _p_irreversible(),
    "silent_member_or_audience": lambda tmp: _p_audience(),
    "deploy_half_applied": _p_deploy,
    "quota_or_budget_cliff": lambda tmp: _p_quota(),
    "replay_after_restart": _p_replay,
    "wrong_recipient_resolution": _p_recipient,
}
assert set(_PROBES) == set(DRILL_MECHANISMS)


def probe_live_guard(mechanism: str, *,
                     tmp: Path | None = None) -> ProbeResult:
    """Execute the real guard for ``mechanism`` on fake legs.
    A probe crash is a failed proof, named — never a pass."""
    if mechanism not in _PROBES:
        raise ValueError(f"no live guard claim for {mechanism!r}")
    if tmp is not None:
        return _run_probe(mechanism, Path(tmp))
    with tempfile.TemporaryDirectory(prefix="nm-drill-") as td:
        return _run_probe(mechanism, Path(td))


def _run_probe(mechanism: str, tmp: Path) -> ProbeResult:
    try:
        return _PROBES[mechanism](tmp)
    except Exception as exc:  # probe failure = unproven, honestly
        return ProbeResult(False, False,
                           f"probe crashed: {type(exc).__name__}: {exc}")


# ---------------------------------------------------------------------------
# The wiring: tick, persist, learn, surface
# ---------------------------------------------------------------------------

#: Every derived claim status, least-to-most evidenced.
CLAIM_STATUSES = ("failed", "invalidated_by_build_change",
                  "never_drilled", "unproven_record", "stale",
                  "guard_probe_passed", "proven_with_gap", "proven")

#: Ladder legs in order; ``live`` is never minted by this module.
LADDER_LEGS = ("reference", "guard_probe", "wiring", "live")

DIGEST_SCOPE = ("per-guard-module build digest (guard+drill+claim "
                "source); provisional until D1 census identity")


def _ladder_headline(counts: dict[str, int]) -> str:
    parts = [f"{counts.get(k, 0)} {k}" for k in
             ("proven", "guard_probe_passed", "proven_with_gap",
              "failed", "invalidated_by_build_change",
              "never_drilled", "unproven_record", "stale")]
    # Wiring-missing clause only when counts show claims actually
    # waiting on it; once wiring lands (D2) and guard-probe-only
    # claims clear, the headline must not keep claiming it missing.
    wiring_clause = ("wiring leg missing until D2, "
                     if counts.get("guard_probe_passed", 0) else "")
    return (" / ".join(parts)
            + " (proven = reference+guard+wiring, fresh, "
              "build-bound, gapless; " + wiring_clause
              + "live proof owed; digest: " + DIGEST_SCOPE + ")")


@dataclass
class TickResult:
    drilled: list[str] = field(default_factory=list)
    proven: list[str] = field(default_factory=list)
    guard_probe_passed: list[str] = field(default_factory=list)
    proven_with_gap: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    learning: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"drilled": self.drilled, "proven": self.proven,
                "guard_probe_passed": self.guard_probe_passed,
                "proven_with_gap": self.proven_with_gap,
                "failed": self.failed, "learning": self.learning}


class LiveDrillWiring:
    """Production caller for the drill range against live guards."""

    name = "anticipation_drill_wiring"

    def __init__(self, engine: AnticipationEngine | None = None, *,
                 store: ProofStore | None = None,
                 profile: str = "standard",
                 clock: Callable[[], float] = time.time,
                 proof_ttl_s: float = PROOF_TTL_S,
                 probe: Callable[[str], ProbeResult] | None = None,
                 ) -> None:
        self.engine = engine or AnticipationEngine()
        self.range = DrillRange(self.engine, clock=clock,
                                proof_ttl_s=proof_ttl_s)
        self.store = store or ProofStore()
        self.profile = profile if profile in PROFILE_SLICES \
            else "standard"
        self._clock = clock
        self.proof_ttl_s = proof_ttl_s
        self._probe = probe or probe_live_guard
        self._proofs: dict[str, dict[str, Any]] | None = None
        self._lock = threading.RLock()
        self.ticks = 0
        self.curriculum_cases: list[IncidentClass] = []

    # -- proof state ---------------------------------------------------
    def proofs(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            if self._proofs is None:
                self._proofs = self.store.load()
            return self._proofs

    def claim_status(self, mechanism: str, *,
                     now: float | None = None) -> str:
        """Derived status; stored ``status`` is ignored entirely.

        failed | invalidated_by_build_change | never_drilled |
        unproven_record | stale | guard_probe_passed |
        proven_with_gap | proven

        A record claiming proven with ``held == false`` derives
        failed; a bare/legacy/malformed record (missing legs,
        non-bool leg fields, missing/non-finite/future ``at``)
        derives unproven_record; a missing/mismatched build
        digest derives invalidated_by_build_change; a gap on the
        current claim or at drill time derives proven_with_gap;
        reference+guard without a wiring leg derives
        guard_probe_passed, never proven."""
        proof = self.proofs().get(mechanism)
        if proof is None:
            return "never_drilled"
        if not isinstance(proof, dict):
            return "unproven_record"
        ref = proof.get("reference_drill")
        probe = proof.get("live_probe")
        if not isinstance(ref, dict) or not isinstance(probe, dict):
            return "unproven_record"
        ref_fields = ("clean_passed", "fault_bites_unguarded",
                      "guarded_held", "weakening_caught")
        if any(not isinstance(ref.get(f), bool) for f in ref_fields) \
                or any(not isinstance(probe.get(f), bool)
                       for f in ("clean_passed", "held")):
            return "unproven_record"
        try:
            at = float(proof.get("at"))
        except (TypeError, ValueError):
            return "unproven_record"
        now_v = now if now is not None else self._clock()
        if at <= 0 or at != at or at in (float("inf"), float("-inf")) \
                or at > now_v:
            return "unproven_record"
        if not (all(ref[f] for f in ref_fields)
                and probe["clean_passed"] and probe["held"]):
            return "failed"
        if str(proof.get("build_digest") or "") != \
                guard_build_digest(mechanism):
            return "invalidated_by_build_change"
        if now_v - at > self.proof_ttl_s:
            return "stale"
        claim = GUARD_CLAIMS[mechanism]
        # Named asymmetry (D0, align in D2): proven_with_gap
        # derives before the wiring check, so a gapped claim can
        # count toward health-ok without a wiring leg, while a
        # gapless claim needs wiring for proven.  D2 should either
        # require wiring for proven_with_gap too or rename it
        # guard_probe_passed_with_gap; until then the gap text
        # itself is the named, tracked exception.
        if claim.gap or proof.get("gap_at_drill") or proof.get("gap"):
            return "proven_with_gap"
        ladder = proof.get("ladder")
        wiring = ladder.get("wiring") if isinstance(ladder, dict) \
            else None
        if not (isinstance(wiring, dict)
                and wiring.get("clean_passed") is True
                and wiring.get("held") is True):
            return "guard_probe_passed"
        return "proven"

    def due_mechanisms(self, *, now: float | None = None,
                       limit: int | None = None) -> list[str]:
        """Least-evidenced first (invalidated outranks stale: an
        update just happened), then oldest proof."""
        now = self._clock() if now is None else now
        rank = {status: i for i, status in enumerate(CLAIM_STATUSES)}
        ordered = sorted(
            DRILL_MECHANISMS,
            key=lambda m: (rank[self.claim_status(m, now=now)],
                           float(self.proofs().get(m, {}).get("at")
                                 or 0.0)
                           if isinstance(self.proofs().get(m), dict)
                           else 0.0, m))
        n = limit if limit is not None else PROFILE_SLICES[self.profile]
        return ordered[:max(0, n)]

    # -- one mechanism: reference drill + live probe + persist ---------
    def drill_live_one(self, mechanism: str, *,
                       seed: int = 61) -> dict[str, Any]:
        claim = GUARD_CLAIMS[mechanism]
        outcome = self.range.drill_one(mechanism, seed=seed)
        probe = self._probe(mechanism)
        clean = outcome.clean_passed and probe.clean_passed
        held = outcome.guarded_held and probe.held and \
            outcome.fault_bites_unguarded and outcome.weakening_caught
        if clean and held:
            # Reference+guard only: no wiring leg exists yet (D2),
            # so this is guard_probe_passed, never proven.
            status = "proven_with_gap" if claim.gap \
                else "guard_probe_passed"
        else:
            status = "failed"
        proof = {
            "schema": "nomorals.drill_proof/v2",
            "mechanism": mechanism, "guard": claim.guard,
            "live_module": claim.live_module,
            "live_symbol": claim.live_symbol,
            "department": claim.department, "gap": claim.gap,
            "gap_at_drill": claim.gap,
            # Stored for compat only; claim_status derives and
            # never trusts this field.
            "status": status, "at": self._clock(), "seed": seed,
            "build_digest": guard_build_digest(mechanism),
            "digest_scope": DIGEST_SCOPE,
            "scope": "owner",
            "ladder": {
                "reference": {
                    "clean_passed": outcome.clean_passed,
                    "held": outcome.guarded_held
                    and outcome.fault_bites_unguarded
                    and outcome.weakening_caught},
                "guard_probe": {"clean_passed": probe.clean_passed,
                                "held": probe.held,
                                "detail": probe.detail},
                "wiring": {"missing": True,
                           "reason": "wiring leg not implemented "
                                     "(D2); production caller not "
                                     "exercised"},
                "live": {"missing": True,
                         "reason": "live proof owed on deployment; "
                                   "never minted by drills"},
            },
            "reference_drill": outcome.to_dict(),
            "live_probe": probe.to_dict(),
        }
        with self._lock:
            proofs = self.proofs()
            proofs[mechanism] = proof
            self.store.save(proofs)
        if status == "failed":
            self._learn_failure(mechanism, proof)
        return proof

    def _learn_failure(self, mechanism: str,
                       proof: dict[str, Any]) -> dict[str, Any]:
        """True label: guard_failed.  Boosts the engine prior and
        emits a self-evolution curriculum case focused on the
        mechanism; a clean pass learns nothing (no over-blocking
        signal, no prior inflation)."""
        detail = (f"live guard probe failed for {mechanism} "
                  f"({proof['live_module']}.{proof['live_symbol']}): "
                  f"{proof['live_probe']['detail']}")
        self.engine.learn_incident(mechanism, weight=0.12,
                                   detail=detail)
        case = IncidentClass(
            name=f"live_guard_failure_{mechanism}",
            lived_example=detail, mechanism=mechanism,
            generalisation=(
                f"claimed live guard {proof['guard']!r} did not hold "
                f"under executed fake-leg probe; fix the real guard "
                f"in {proof['department']} and re-drill"),
            also_teaches=())
        self.curriculum_cases.append(case)
        event = {"mechanism": mechanism, "label": "guard_failed",
                 "detail": detail,
                 "curriculum_case": case.name}
        # Self-evolution feed: generate+teach a focused curriculum
        # for exactly the missed mechanism (discriminative learning).
        try:
            from .self_evolution import (generate_curriculum,
                                         teach_generated)
            plan = generate_curriculum(seed=61, count=12,
                                       focus=[mechanism])
            event["self_evolution"] = teach_generated(
                self.engine, plan, only_mechanisms=[mechanism])
        except Exception as exc:  # learning feed never breaks tick
            event["self_evolution_error"] = f"{type(exc).__name__}: {exc}"
        return event

    # -- production tick (cooperative idle slices) ----------------------
    def tick_slices(self, *, seed: int = 61,
                    limit: int | None = None,
                    mechanisms: list[str] | None = None,
                    ) -> Iterator[dict[str, Any]]:
        """Labelled, preemptible idle work.  Yields after every
        mechanism; proof for each completed mechanism is already
        persisted, so closing mid-tick loses nothing."""
        due = mechanisms if mechanisms is not None else \
            self.due_mechanisms(limit=limit)
        yield {"category": "evals", "label": "anticipation:drills:live",
               "stage": "start", "due": list(due),
               "profile": self.profile}
        result = TickResult()
        for i, mech in enumerate(due):
            before = len(self.curriculum_cases)
            self.drill_live_one(mech, seed=seed + i)
            result.drilled.append(mech)
            derived = self.claim_status(mech)
            getattr(result, derived
                    if derived in ("proven", "guard_probe_passed",
                                   "proven_with_gap")
                    else "failed").append(mech)
            if len(self.curriculum_cases) > before:
                result.learning.append(
                    {"mechanism": mech, "label": "guard_failed"})
            yield {"category": "evals",
                   "label": "anticipation:drills:live",
                   "stage": "drilled", "mechanism": mech,
                   "status": derived,
                   "done": i + 1, "total": len(due)}
        with self._lock:
            self.ticks += 1
        yield {"category": "evals", "label": "anticipation:drills:live",
               "stage": "done", **result.to_dict()}

    def tick(self, **kw: Any) -> TickResult:
        """Run one tick to completion (tests / health lane)."""
        final: dict[str, Any] = {}
        for slice_ in self.tick_slices(**kw):
            final = slice_
        return TickResult(
            drilled=final.get("drilled", []),
            proven=final.get("proven", []),
            guard_probe_passed=final.get("guard_probe_passed", []),
            proven_with_gap=final.get("proven_with_gap", []),
            failed=final.get("failed", []),
            learning=final.get("learning", []))

    # -- status / health surface -----------------------------------------
    def audit_claims(self, *, now: float | None = None) -> dict[str, Any]:
        rows = {}
        counts: dict[str, int] = {}
        for mech in DRILL_MECHANISMS:
            claim = GUARD_CLAIMS[mech]
            proof = self.proofs().get(mech, {})
            if not isinstance(proof, dict):
                proof = {}
            status = self.claim_status(mech, now=now)
            counts[status] = counts.get(status, 0) + 1
            rows[mech] = {
                **claim.to_dict(),
                "status": status,
                "ladder": proof.get("ladder"),
                "last_proof_at": proof.get("at"),
                "build_digest": proof.get("build_digest"),
                "current_build_digest": guard_build_digest(mech),
                "digest_scope": DIGEST_SCOPE,
                "live_probe": proof.get("live_probe"),
                # guard_probe_passed settles by wiring, not by
                # re-drilling: lead with the wiring requirement.
                "settle_by": (None if status == "proven" else
                              ("wiring leg (D2) required for "
                               "proven; then re-drill via "
                               f"drill_live_one({mech!r})"
                               if status == "guard_probe_passed"
                               else f"drill_live_one({mech!r})")
                              + (f"; close gap: {claim.gap}"
                                 if claim.gap else "")),
            }
        return {"claims": rows,
                "status_counts": counts,
                "headline": _ladder_headline(counts),
                "digest_scope": DIGEST_SCOPE,
                "computed_at": now if now is not None
                else self._clock(),
                "all_proven": all(r["status"] == "proven"
                                  for r in rows.values()),
                "named": [m for m, r in rows.items()
                          if r["status"] != "proven"]}

    def status(self) -> dict[str, Any]:
        statuses = {m: self.claim_status(m) for m in DRILL_MECHANISMS}
        counts: dict[str, int] = {}
        for s_ in statuses.values():
            counts[s_] = counts.get(s_, 0) + 1
        return {"name": self.name, "profile": self.profile,
                "ticks": self.ticks, "claims": len(GUARD_CLAIMS),
                "status_counts": counts,
                "headline": _ladder_headline(counts),
                "ladder_legs": list(LADDER_LEGS),
                "digest_scope": DIGEST_SCOPE,
                "computed_at": self._clock(),
                "proofs": statuses,
                "proof_path": str(self.store.path),
                "proof_scope": "owner",
                "quarantined_store": self.store.quarantined,
                "curriculum_cases": [c.name
                                     for c in self.curriculum_cases]}

    def health(self) -> dict[str, Any]:
        st = self.status()
        # Honest health (D0 ladder): ok only when every claim is
        # proven (reference+guard+wiring) or proven_with_gap,
        # fresh and build-bound.  Guard-probe-only, never, stale,
        # invalidated, unproven-record and failed all degrade.
        # Consumer audit (D0): AnticipationDepartment.health()
        # mirrors this ok as a report; no serving gate consumes
        # it in-tree, so honest not-ok cannot cage serving.
        counts = st["status_counts"]
        return {"ok": all(counts.get(k, 0) == 0 for k in
                          CLAIM_STATUSES
                          if k not in ("proven", "proven_with_gap")),
                "department": self.name, **st}
