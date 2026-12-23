"""Self-healing executor: the error catcher that fights back.

Scope (M-8 — this module is NOT :mod:`nomorals.core.self_heal`):

* THIS module (``selfheal``, one word) — RUNTIME recovery of a failed
  operation, in-process, without editing source: analyze → consult
  memory → recover (retry / fallback / degraded) → verify → record.
  Used by :mod:`nomorals.core.error_system` and the mission/agent
  recovery paths. It never writes source files.
* :mod:`nomorals.core.self_heal` (two words) — SOURCE repair of broken
  chat commands: probe → diagnose → AST fix on disk → re-probe →
  git commit. Used by the partner runtime's ``/heal`` surface. It
  never runs a live operation's recovery ladder.

Both are kept, deliberately scoped, and selectable: see
:data:`HEALING_MODES` and :func:`healing_scope` below. Deleting one
would remove the other's complement, not a duplicate.

The old ``error_intelligence`` classified and explained. This module
*attempts recovery*:

    analyze → consult memory → recover → verify → record

Recovery ladder (tried in order):
1. Known verified fix from the incident journal (mined rule: memory first).
2. Retry with exponential backoff + jitter (uses ``core.retry``).
3. Fallback chain — alternative implementations, best quality first.
4. Degraded mode — partial result, honestly labeled.
5. Escalation — structured failure with everything the human needs.

Every recovery ends with a verification probe. A recovery that doesn't
verify is recorded as *unverified*, never promoted to the fix journal.

Design target: t3.small CPU. No new dependencies.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .error_doctor import diagnose
from .error_intelligence import (
    ErrorAnalysis,
    ErrorCategory,
    ErrorIntelligence,
    ErrorSeverity,
)
from .incidents import Incident, IncidentJournal, RecoveryRecord
from .logging_setup import get_logger
from .retry import BackoffPolicy, CircuitBreaker, default_retryable

__all__ = [
    "HEALING_MODES",
    "RecoveryOutcome",
    "RecoveryStatus",
    "SelfHealingExecutor",
    "SubsystemSupervisor",
    "RestartStrategy",
    "healing_scope",
    "BANNED_AS_HEAL",
    "DriftForecast",
    "Intervention",
    "HealDecision",
    "PredictiveHealer",
    "predict_drift",
]

#: The two self-healing implementations and what each owns (M-8).
#: ``"executor"`` is this module (runtime recovery, no source edits);
#: ``"source_repair"`` is :mod:`nomorals.core.self_heal` (AST fixes on
#: disk + git commit, only for broken chat commands); ``"both"`` runs
#: the executor first and hands unfixable-by-retry failures to source
#: repair. Default is ``"executor"`` for runtime callers; source repair
#: is only entered through an explicit :func:`heal_one` /
#: :func:`heal_all` call (or ``NM_SELF_HEAL_SOURCE_REPAIR=1`` — see
#: :mod:`nomorals.core.self_heal`).
HEALING_MODES: tuple[str, ...] = ("executor", "source_repair", "both")


def healing_scope(mode: str = "executor") -> dict[str, Any]:
    """Describe the self-healing implementation(s) selected by ``mode``.

    Returns ``{"mode", "implementations", "source_edits"}``. Raises
    :class:`ValueError` for an unknown mode.
    """
    if mode not in HEALING_MODES:
        raise ValueError(
            f"unknown healing mode {mode!r}; known: {list(HEALING_MODES)}")
    impls = {
        "executor": ["nomorals.core.selfheal.SelfHealingExecutor"],
        "source_repair": ["nomorals.core.self_heal.heal_one",
                          "nomorals.core.self_heal.heal_all"],
        "both": ["nomorals.core.selfheal.SelfHealingExecutor",
                 "nomorals.core.self_heal.heal_one",
                 "nomorals.core.self_heal.heal_all"],
    }[mode]
    return {"mode": mode, "implementations": impls,
            "source_edits": mode in ("source_repair", "both")}

_log = get_logger(__name__)

#: Seconds one (subsystem, exception, explanation) signature stays quiet
#: after its ESCALATE line: the incident is still journalled every time,
#: but a chronic rung must not print an ESCALATE line per failure — the
#: hundreds-of-lines storm is what starved the box.
_ESCALATE_LOG_SUPPRESS_S = 600.0


class RecoveryStatus:
    OK = "ok"                    # primary succeeded, no recovery needed
    RECOVERED = "recovered"      # a strategy fixed it, verifier confirmed
    DEGRADED = "degraded"        # partial result, honestly labeled
    FAILED = "failed"            # nothing worked; structured escalation


@dataclass
class RecoveryOutcome:
    """The result of a healed (or unhealable) operation."""

    status: str
    result: Any = None
    analysis: ErrorAnalysis | None = None
    incident: Incident | None = None
    strategy_used: str = ""
    attempts: int = 0
    verified: bool = False
    verify_note: str = ""
    degraded_reason: str = ""
    similar_past: int = 0          # how many times we've seen this before
    chronic: bool = False          # recurring pattern flag

    @property
    def ok(self) -> bool:
        return self.status in (RecoveryStatus.OK, RecoveryStatus.RECOVERED)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "strategy_used": self.strategy_used,
            "attempts": self.attempts,
            "verified": self.verified,
            "verify_note": self.verify_note,
            "degraded_reason": self.degraded_reason,
            "similar_past": self.similar_past,
            "chronic": self.chronic,
            "analysis": self.analysis.to_dict() if self.analysis else None,
        }

    def format_outcome(self, *, color: bool | None = None,
                       theme: Any = None) -> str:
        """A styled one-screen recovery report."""
        from .style import paint, supports_color, status_dot, header

        if color is None:
            color = supports_color()
        dot = status_dot("ok" if self.ok else "error", theme, color=color)
        head = {RecoveryStatus.OK: "primary succeeded",
                RecoveryStatus.RECOVERED: "recovered",
                RecoveryStatus.DEGRADED: "degraded",
                RecoveryStatus.FAILED: "FAILED"}.get(self.status, self.status)
        lines = [header(f"{dot} recovery: {head}", theme, color=color), ""]
        if self.strategy_used:
            lines.append(f"  strategy: {paint(self.strategy_used, 'info', theme, color=color)}"
                         f" ({self.attempts} attempt(s))")
        if self.verify_note:
            mark = paint("verified", "ok", theme, color=color) if self.verified \
                else paint("unverified", "warn", theme, color=color)
            lines.append(f"  {mark}: {self.verify_note}")
        if self.degraded_reason:
            lines.append(f"  degraded: {self.degraded_reason}")
        if self.chronic:
            lines.append(f"  {paint('chronic pattern', 'warn', theme, color=color)}"
                         f" — seen {self.similar_past}x before")
        elif self.similar_past:
            lines.append(f"  seen {self.similar_past}x before")
        if self.analysis is not None:
            lines.append(f"  error: {type(self.analysis).__name__}")
        return "\n".join(lines).rstrip()


# ── recovery strategies ──────────────────────────────────────────────────

class RecoveryStrategy:
    """One way to recover. Subclass and override ``attempt``."""

    name = "base"

    def can_handle(self, analysis: ErrorAnalysis) -> bool:
        return True

    def attempt(self, fn: Callable[[], Any], analysis: ErrorAnalysis,
                ctx: dict[str, Any]) -> tuple[bool, Any, str]:
        """Try to recover. Returns (recovered, result_or_none, note)."""
        raise NotImplementedError


class RetryStrategy(RecoveryStrategy):
    """Retry with exponential backoff + jitter. For transient failures."""

    name = "retry"

    def __init__(self, policy: BackoffPolicy | None = None) -> None:
        self.policy = policy or BackoffPolicy()

    def can_handle(self, analysis: ErrorAnalysis) -> bool:
        return analysis.retryable

    def attempt(self, fn, analysis, ctx):
        last: BaseException | None = None
        for attempt in range(1, self.policy.max_attempts + 1):
            try:
                return True, fn(), f"succeeded on attempt {attempt}"
            except Exception as exc:  # noqa: BLE001 - classified per attempt
                last = exc
                if attempt >= self.policy.max_attempts:
                    break
                retry_after = getattr(exc, "retry_after", None)
                delay = self.policy.delay(attempt, retry_after)
                if delay > 0:
                    time.sleep(delay)
        return False, None, f"exhausted {self.policy.max_attempts} attempts ({last})"


class FallbackChainStrategy(RecoveryStrategy):
    """Try alternative implementations, best quality first.

    ``fallbacks``: ordered list of (name, callable). The first that
    produces an acceptable result wins. Mirrors the mined degradation
    pattern: each rung sacrifices some quality for reliability.
    """

    name = "fallback_chain"

    def __init__(self, fallbacks: list[tuple[str, Callable[[], Any]]]) -> None:
        self.fallbacks = fallbacks

    def can_handle(self, analysis: ErrorAnalysis) -> bool:
        return bool(self.fallbacks)

    def attempt(self, fn, analysis, ctx):
        errors: list[str] = []
        for fb_name, fb_fn in self.fallbacks:
            try:
                result = fb_fn()
                return True, result, f"fallback {fb_name!r} succeeded"
            except Exception as exc:  # noqa: BLE001 - next rung
                errors.append(f"{fb_name}: {type(exc).__name__}: {exc}")
        return False, None, "all fallbacks failed: " + " | ".join(errors)


class CredentialRefreshStrategy(RecoveryStrategy):
    """For auth failures: run the refresh hook, then retry once."""

    name = "credential_refresh"

    def __init__(self, refresh: Callable[[dict[str, Any]], bool]) -> None:
        self._refresh = refresh

    def can_handle(self, analysis: ErrorAnalysis) -> bool:
        return analysis.category == ErrorCategory.AUTH

    def attempt(self, fn, analysis, ctx):
        try:
            refreshed = self._refresh(ctx)
        except Exception as exc:  # noqa: BLE001 - refresh itself failed
            return False, None, f"credential refresh raised {exc}"
        if not refreshed:
            return False, None, "credential refresh declined"
        try:
            return True, fn(), "retry after credential refresh succeeded"
        except Exception as exc:  # noqa: BLE001
            return False, None, f"retry after refresh failed: {exc}"


class DegradedResultStrategy(RecoveryStrategy):
    """Last resort before escalation: produce a partial, honest result."""

    name = "degraded"

    def __init__(self, degrade: Callable[[ErrorAnalysis, dict], Any]) -> None:
        self._degrade = degrade

    def attempt(self, fn, analysis, ctx):
        try:
            result = self._degrade(analysis, ctx)
            return True, result, "degraded result produced"
        except Exception as exc:  # noqa: BLE001
            return False, None, f"degraded path failed: {exc}"


# ── the executor ─────────────────────────────────────────────────────────

class SelfHealingExecutor:
    """Runs an operation with full analyze → recover → verify → record.

    Usage:
        ex = SelfHealingExecutor(subsystem="telegram", journal=journal)
        out = ex.execute(
            lambda: send_message(...),
            context={"operation": "send_message", "chat_id": 123},
            fallbacks=[("queue_for_later", lambda: enqueue(...))],
            verify=lambda r: r is not None,
        )
        if out.status == RecoveryStatus.DEGRADED:
            ...  # result is partial; out.degraded_reason says why
    """

    def __init__(
        self,
        subsystem: str,
        *,
        journal: IncidentJournal | None = None,
        intelligence: ErrorIntelligence | None = None,
        breaker: CircuitBreaker | None = None,
        strategies: list[RecoveryStrategy] | None = None,
    ) -> None:
        self.subsystem = subsystem
        self.journal = journal or IncidentJournal()
        self.intel = intelligence or ErrorIntelligence()
        self.breaker = breaker
        self.strategies = strategies or [RetryStrategy()]
        self._lock = threading.RLock()
        #: per-strategy track record: name → {attempts, recovered}
        self.strategy_stats: dict[str, dict[str, int]] = {}
        #: (subsystem, exception_type, explanation) → monotonic second the
        #: ESCALATE line was last printed for that signature.
        self._escalation_last_logged: dict[tuple[str, str, str], float] = {}

    def execute(
        self,
        fn: Callable[[], Any],
        *,
        context: dict[str, Any] | None = None,
        fallbacks: list[tuple[str, Callable[[], Any]]] | None = None,
        verify: Callable[[Any], bool] | None = None,
        on_credential_refresh: Callable[[dict], bool] | None = None,
        on_degrade: Callable[[ErrorAnalysis, dict], Any] | None = None,
    ) -> RecoveryOutcome:
        """Execute ``fn`` with self-healing. Never raises for *handled*
        failures — returns a FAILED outcome instead. Programming errors
        (bugs in ``fn`` itself, e.g. TypeError from our own code) are still
        recorded but also returned, not raised: the caller decides.
        """
        ctx = {"subsystem": self.subsystem, **(context or {})}

        # Fast path: breaker already open.
        if self.breaker is not None:
            try:
                self.breaker.before_call()
            except Exception as exc:  # noqa: BLE001 - CircuitOpen
                return self._escalate(exc, ctx, strategy_used="circuit_open")

        # Primary attempt.
        error: BaseException | None = None
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001 - the whole point
            error = exc
        else:
            if self.breaker is not None:
                self.breaker.record_success()
            self.journal.record_heartbeat(self.subsystem, ok=True)
            return RecoveryOutcome(status=RecoveryStatus.OK, result=result,
                                   attempts=1, verified=True,
                                   verify_note="primary succeeded")

        # Failure path: analyze deeply.
        assert error is not None  # noqa: S101 - except always sets it
        exc = error
        analysis = self.intel.analyze(exc, context=ctx)
        # Learning loop, read side: a fix that worked before for this exact
        # fingerprint goes into the analysis up front, so the strategies,
        # the escalation message and the operator all see it — the KB is
        # consulted on every failure, not only when a human remembers to ask.
        try:
            learned = self.intel.suggest_fix(analysis.fingerprint)
        except Exception:  # noqa: BLE001 - learning never breaks healing
            learned = None
        if learned is not None and learned.fix:
            analysis.suggested_fix = (
                f"Learned fix (worked {learned.successes}x, "
                f"confidence {learned.confidence:.2f}): {learned.fix} — "
                f"{analysis.suggested_fix}")
        try:
            doctor = diagnose(exc)  # deep AST-level diagnosis, never raises
        except Exception:  # noqa: BLE001 - diagnose is bulletproofed anyway
            doctor = {}
        incident = self.journal.record_incident(
            exc, subsystem=self.subsystem,
            category=analysis.category.value,
            severity=analysis.severity.value, context=ctx)
        if self.breaker is not None:
            self.breaker.record_failure(exc)
        # Note: no heartbeat(ok=False) here — the incident row above is the
        # failure signal. Heartbeats are for operations that don't raise.

        similar = self.journal.find_similar(exc, self.subsystem)
        chronic = self.journal.is_chronic(exc, self.subsystem)

        # Strategy 0: memory — a verified fix for this exact shape goes first.
        known = self.journal.known_fix(exc, self.subsystem)
        strategies: list[RecoveryStrategy] = list(self.strategies)
        if known:
            # Move the strategy that produced the verified fix to the front.
            match = [s for s in strategies if s.name == known["strategy"]]
            rest = [s for s in strategies if s.name != known["strategy"]]
            if match:
                _log.info("selfheal: known verified fix %r for %s — trying first",
                          known["strategy"], incident.signature)
                strategies = match + rest
        if fallbacks:
            strategies.append(FallbackChainStrategy(fallbacks))
        if on_credential_refresh:
            strategies.append(CredentialRefreshStrategy(on_credential_refresh))
        degraded_strategy: DegradedResultStrategy | None = None
        if on_degrade:
            degraded_strategy = DegradedResultStrategy(on_degrade)
            strategies.append(degraded_strategy)

        attempts = 1  # the primary attempt
        last_strategy = ""
        for strategy in strategies:
            if not strategy.can_handle(analysis):
                continue
            last_strategy = strategy.name
            # Memory-first: if we know a verified fix and this strategy
            # matches its name, it goes first (already ordered by caller,
            # but the known fix is authoritative).
            ok, result, note = strategy.attempt(fn, analysis, ctx)
            attempts += 1
            with self._lock:
                stat = self.strategy_stats.setdefault(
                    strategy.name, {"attempts": 0, "recovered": 0})
                stat["attempts"] += 1
                if ok:
                    stat["recovered"] += 1
            verified, vnote = self._verify(result, ok, verify)
            rec = RecoveryRecord(
                incident_id=incident.id,
                signature=incident.signature,
                strategy=strategy.name, detail=note,
                verified=verified, verify_note=vnote)
            self.journal.record_recovery(rec)
            if ok and verified:
                status = (RecoveryStatus.DEGRADED
                          if strategy is degraded_strategy
                          else RecoveryStatus.RECOVERED)
                # Learning loop, write side: a verified recovery is a
                # fix that worked — promote it so the next identical
                # error is answered from memory, not re-derived. The
                # fix identity is the STRATEGY name, not the attempt
                # note: notes vary run to run ("attempt 2" vs
                # "attempt 3"), and a fix whose identity shifts can
                # never be demoted when it later fails. The note
                # lives in the journal's recovery row, where detail
                # belongs.
                try:
                    self.intel.record_outcome(
                        analysis, fixed=True, fix=strategy.name)
                except Exception:  # noqa: BLE001 - learning never breaks healing
                    pass
                return RecoveryOutcome(
                    status=status, result=result, analysis=analysis,
                    incident=incident, strategy_used=strategy.name,
                    attempts=attempts, verified=True, verify_note=vnote,
                    degraded_reason=(note if status == RecoveryStatus.DEGRADED
                                     else ""),
                    similar_past=len(similar), chronic=chronic)
            _log.warning("selfheal: strategy %s failed for %s: %s",
                         strategy.name, incident.signature, note)

        # Nothing worked: structured escalation.
        # Learning loop, write side (failure): record that the tried fix(es)
        # did NOT work, so a stored fix that keeps failing gets demoted
        # instead of being suggested forever. Safe when nothing is stored
        # (record_fix_outcome is a no-op for unknown fingerprints).
        try:
            self.intel.record_outcome(
                analysis, fixed=False,
                fix=last_strategy or "no strategy could handle this error")
        except Exception:  # noqa: BLE001 - learning never breaks healing
            pass
        if known:
            analysis.suggested_fix = (
                f"Known fix ({known['strategy']}, worked"
                f" {known['successes']}x): {known['detail']}"
                f" — {analysis.suggested_fix}")
        return self._escalate(exc, ctx, analysis=analysis,
                              incident=incident, attempts=attempts,
                              similar_past=len(similar), chronic=chronic,
                              doctor=doctor)

    def _verify(self, result: Any, ok: bool,
                verify: Callable[[Any], bool] | None) -> tuple[bool, str]:
        """Independent verification gate. Unverified recoveries are never
        promoted to the fix journal (mined rule 3)."""
        if not ok:
            return False, "strategy reported failure"
        if verify is None:
            return True, "no verifier supplied; strategy success accepted"
        try:
            if verify(result):
                return True, "verifier confirmed"
            return False, "verifier rejected the result"
        except Exception as exc:  # noqa: BLE001 - verifier itself broke
            return False, f"verifier raised {type(exc).__name__}: {exc}"

    def _escalate(self, exc: BaseException, ctx: dict[str, Any], *,
                  analysis: ErrorAnalysis | None = None,
                  incident: Incident | None = None,
                  strategy_used: str = "",
                  attempts: int = 0,
                  similar_past: int = 0,
                  chronic: bool = False,
                  doctor: dict[str, Any] | None = None) -> RecoveryOutcome:
        analysis = analysis or self.intel.analyze(exc, context=ctx)
        if incident is None:
            incident = self.journal.record_incident(
                exc, subsystem=self.subsystem,
                category=analysis.category.value,
                severity=analysis.severity.value, context=ctx)
        level = {
            ErrorSeverity.CRITICAL: "critical",
            ErrorSeverity.HIGH: "error",
            ErrorSeverity.MEDIUM: "warning",
            ErrorSeverity.LOW: "info",
        }[analysis.severity]
        # One console line per signature per window: the incident above is
        # still journalled every time, but a chronic rung must not print an
        # ESCALATE line per failure — the hundreds-of-lines storm is what
        # starved the box.
        _outcome = RecoveryOutcome(
            status=RecoveryStatus.FAILED, analysis=analysis,
            incident=incident, strategy_used=strategy_used,
            attempts=attempts, verified=False,
            similar_past=similar_past, chronic=chronic)
        sig = (self.subsystem, analysis.exception_type, analysis.explanation)
        now = time.monotonic()
        with self._lock:
            # None means "never logged": a 0.0 sentinel is wrong because
            # time.monotonic() starts near 0 at boot, so a first failure
            # within the window of boot would be swallowed as a repeat.
            last = self._escalation_last_logged.get(sig)
            if last is not None and now - last < _ESCALATE_LOG_SUPPRESS_S:
                return _outcome
            self._escalation_last_logged[sig] = now
        getattr(_log, level)(
            "selfheal ESCALATE [%s] %s: %s (chronic=%s, seen=%dx)",
            self.subsystem, analysis.exception_type,
            analysis.explanation, chronic, similar_past + 1)
        return _outcome


# ── OTP-inspired subsystem supervisor ────────────────────────────────────

class RestartStrategy:
    """How a supervisor restarts a crashed worker (Erlang/OTP, adapted)."""
    ONE_FOR_ONE = "one_for_one"    # restart just the crashed worker
    ONE_FOR_ALL = "one_for_all"    # restart all workers (shared state)
    REST_FOR_ONE = "rest_for_one"  # restart crashed + workers started after it


class SubsystemSupervisor:
    """Watches worker callables; restarts them on crash per strategy.

    This is the "let it crash" half of the design: workers focus on the
    happy path, the supervisor owns recovery. Thread-safe, stdlib only.

    Usage:
        sup = SubsystemSupervisor("scheduler")
        sup.add_worker("ticker", tick_loop, strategy=RestartStrategy.ONE_FOR_ONE)
        sup.start_all()   # each worker runs on a daemon thread, supervised
    """

    def __init__(self, subsystem: str, *,
                 journal: IncidentJournal | None = None,
                 max_restarts: int = 5,
                 restart_window_s: float = 300.0) -> None:
        self.subsystem = subsystem
        self.journal = journal or IncidentJournal()
        self.max_restarts = max_restarts
        self.restart_window_s = restart_window_s
        self._workers: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()

    def add_worker(self, name: str, fn: Callable[[], None], *,
                   strategy: str = RestartStrategy.ONE_FOR_ONE,
                   restart_delay_s: float = 2.0) -> None:
        with self._lock:
            self._workers[name] = {
                "fn": fn, "strategy": strategy,
                "restart_delay_s": restart_delay_s,
                "restarts": [],  # timestamps of restarts in window
                "thread": None, "running": False,
                "stop": threading.Event(),
                "accepts_stop": self._fn_accepts_stop(fn),
            }

    @staticmethod
    def _fn_accepts_stop(fn: Callable) -> bool:
        """True if the worker declares a ``stop_event`` parameter.

        Cooperative workers get the event and should exit their loop when
        it is set — this is what makes ONE_FOR_ALL / REST_FOR_ONE real
        restarts instead of hopeful ones.
        """
        try:
            import inspect as _inspect
            return "stop_event" in _inspect.signature(fn).parameters
        except Exception:  # noqa: BLE001 - uninspectable callable
            return False

    def start_all(self) -> None:
        with self._lock:
            names = list(self._workers.keys())
        for name in names:
            self._start_worker(name)

    def stop_all(self, timeout_s: float = 5.0) -> None:
        self._stop.set()
        with self._lock:
            names = list(self._workers.keys())
        for name in names:
            self._stop_worker(name, timeout_s=timeout_s)

    def _start_worker(self, name: str) -> None:
        with self._lock:
            w = self._workers[name]
            if w["running"]:
                return
            w["stop"].clear()
            w["running"] = True
            t = threading.Thread(target=self._supervise, args=(name,),
                                 name=f"sup-{self.subsystem}-{name}",
                                 daemon=True)
            w["thread"] = t
        t.start()

    def _stop_worker(self, name: str, timeout_s: float = 5.0) -> bool:
        """Signal a worker to stop and wait for its thread. Returns True
        if the thread exited cleanly."""
        with self._lock:
            w = self._workers[name]
            t = w["thread"]
            w["stop"].set()
        if t is not None and t is not threading.current_thread():
            t.join(timeout=timeout_s)
            alive = t.is_alive()
        else:
            alive = False
        with self._lock:
            if not alive:
                w["running"] = False
                w["thread"] = None
        if alive:
            _log.error("supervisor: worker %s/%s ignored stop signal",
                       self.subsystem, name)
        return not alive

    def _supervise(self, name: str) -> None:
        order = self._worker_order()
        w = self._workers[name]
        stop_ev: threading.Event = w["stop"]
        call_kwargs: dict[str, Any] = (
            {"stop_event": stop_ev} if w["accepts_stop"] else {})
        while not stop_ev.is_set() and not self._stop.is_set():
            try:
                w["fn"](**call_kwargs)
                # Worker returned cleanly: not a crash, don't restart.
                with self._lock:
                    w["running"] = False
                return
            except Exception as exc:  # noqa: BLE001 - supervise, don't die
                self.journal.record_incident(
                    exc, subsystem=f"{self.subsystem}/{name}",
                    category="supervisor", severity="high",
                    context={"worker": name})
                _log.error("supervisor: worker %s/%s crashed: %s",
                           self.subsystem, name, exc)
                if not self._note_restart(name):
                    _log.critical(
                        "supervisor: worker %s/%s exceeded %d restarts in %.0fs"
                        " — giving up (escalate to human)",
                        self.subsystem, name, self.max_restarts,
                        self.restart_window_s)
                    with self._lock:
                        w["running"] = False
                    return
                targets = self._restart_targets(name, order,
                                                w["strategy"])
                delay = w["restart_delay_s"]
                _log.warning("supervisor: restarting %s (strategy %s) in %.1fs",
                             targets, w["strategy"], delay)
                # Stop sibling targets first so ONE_FOR_ALL / REST_FOR_ONE
                # are real restarts, not hopeful ones.
                for t in targets:
                    if t != name:
                        self._stop_worker(t)
                # Interruptible: an owner stop during restart delay
                # must not wait out the sleep then restart siblings.
                if stop_ev.wait(delay) or self._stop.is_set():
                    with self._lock:
                        w["running"] = False
                    return
                for t in targets:
                    if t != name and not self._stop.is_set():
                        self._start_worker(t)
                # loop continues: this worker's fn runs again

    def _worker_order(self) -> list[str]:
        with self._lock:
            return list(self._workers.keys())

    def _restart_targets(self, crashed: str, order: list[str],
                         strategy: str) -> list[str]:
        if strategy == RestartStrategy.ONE_FOR_ALL:
            return list(order)
        if strategy == RestartStrategy.REST_FOR_ONE:
            idx = order.index(crashed)
            return order[idx:]
        return [crashed]

    def _note_restart(self, name: str) -> bool:
        """True if another restart is allowed (within budget)."""
        now = time.time()
        with self._lock:
            w = self._workers[name]
            w["restarts"] = [t for t in w["restarts"]
                             if now - t < self.restart_window_s]
            if len(w["restarts"]) >= self.max_restarts:
                return False
            w["restarts"].append(now)
            return True

    def watch(self, name: str,
              is_alive: Callable[[], bool],
              restart: Callable[[], None], *,
              check_interval_s: float = 30.0,
              strategy: str = RestartStrategy.ONE_FOR_ONE) -> None:
        """Watchdog for an externally-managed thread.

        Some components (scheduler, autonomy) own their threads already —
        rewriting their lifecycle would be invasive. Instead the supervisor
        watches: ``is_alive()`` reports thread health, ``restart()`` brings
        it back. A dead thread records an incident, counts against the
        restart budget, and triggers ``restart()``. Exceeding the budget
        escalates (logs critical, stops watching).

        The watcher itself runs on a daemon thread owned by the supervisor.
        """
        def _watch_loop(stop_event: threading.Event) -> None:
            while not stop_event.is_set():
                try:
                    alive = is_alive()
                except Exception:  # noqa: BLE001 - a broken probe is a failure
                    alive = False
                if not alive and not stop_event.is_set():
                    try:
                        raise RuntimeError(
                            f"watched thread {self.subsystem}/{name} died")
                    except RuntimeError as exc:
                        self.journal.record_incident(
                            exc, subsystem=f"{self.subsystem}/{name}",
                            category="supervisor", severity="high",
                            context={"worker": name, "mode": "watchdog"})
                    _log.error("supervisor: watched %s/%s died", self.subsystem, name)
                    if not self._note_restart(name):
                        _log.critical(
                            "supervisor: watched %s/%s exceeded %d restarts "
                            "in %.0fs — giving up (escalate to human)",
                            self.subsystem, name, self.max_restarts,
                            self.restart_window_s)
                        with self._lock:
                            if name in self._workers:
                                self._workers[name]["running"] = False
                        return
                    _log.warning("supervisor: restarting watched %s/%s",
                                 self.subsystem, name)
                    try:
                        restart()
                    except Exception:  # noqa: BLE001
                        _log.exception("supervisor: restart of %s/%s failed",
                                       self.subsystem, name)
                stop_event.wait(check_interval_s)

        with self._lock:
            self._workers[name] = {
                "fn": _watch_loop, "strategy": strategy,
                "restart_delay_s": 0.0,
                "restarts": [],
                "thread": None, "running": False,
                "stop": threading.Event(),
                "accepts_stop": True,
                "watchdog": True,
            }
        self._start_worker(name)

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                name: {
                    "running": w["running"],
                    "strategy": w["strategy"],
                    "restarts_in_window": len(w["restarts"]),
                    "watchdog": w.get("watchdog", False),
                }
                for name, w in self._workers.items()
            }


# ── Wave 17: predictive self-heal ────────────────────────────────────────
#
# Stephanie: self-heal that is not intelligent is the worst.  Restart
# loops and quarantine are not healing; they are hiding.  Intelligent
# self-heal: predict drift before failure → simulate interventions →
# choose by expected capability → act within the autonomy seam →
# verify with a capability probe → roll back if worse → learn.

#: Intervention kinds that are never a heal on their own.  They may be
#: emergency containment while a root fix lands, but presenting them
#: as healing is banned: the root cause is the fix.
BANNED_AS_HEAL = frozenset({"restart_loop", "quarantine", "suppress",
                            "silence", "ignore"})


@dataclass
class DriftForecast:
    """Where a signal is heading, and when it crosses the line."""
    signal: str
    current: float
    slope_per_s: float
    threshold: float
    eta_s: float | None          # seconds to threshold; None = never
    confidence: float
    verdict: str                 # stable | drifting | critical

    def to_dict(self) -> dict[str, Any]:
        return {"signal": self.signal, "current": round(self.current, 4),
                "slope_per_s": round(self.slope_per_s, 6),
                "threshold": self.threshold,
                "eta_s": None if self.eta_s is None
                else round(self.eta_s, 1),
                "confidence": round(self.confidence, 3),
                "verdict": self.verdict}


def predict_drift(signal: str, samples: list[tuple[float, float]],
                  threshold: float, *,
                  horizon_s: float = 3600.0) -> DriftForecast:
    """Forecast threshold crossing from (timestamp, value) samples.

    Least-squares slope + fit quality; honest confidence (few/noisy
    samples → low confidence, never a fabricated ETA)."""
    if len(samples) < 2:
        cur = samples[-1][1] if samples else 0.0
        return DriftForecast(signal, cur, 0.0, threshold, None, 0.1,
                             "stable")
    xs = [s[0] - samples[0][0] for s in samples]
    ys = [s[1] for s in samples]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    denom = sum((x - mx) ** 2 for x in xs)
    slope = (sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom
             if denom else 0.0)
    # Fit quality → confidence.
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (my + slope * (x - mx))) ** 2
                 for x, y in zip(xs, ys))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    confidence = max(0.05, min(0.95, 0.3 + 0.6 * max(0.0, r2)
                               + min(0.1, n / 100)))
    current = ys[-1]
    eta: float | None = None
    if slope > 0 and current < threshold:
        eta = (threshold - current) / slope
    elif current >= threshold:
        eta = 0.0
    if eta is not None and eta <= horizon_s * 0.25:
        verdict = "critical"
    elif eta is not None and eta <= horizon_s:
        verdict = "drifting"
    else:
        verdict = "stable"
    return DriftForecast(signal, current, slope, threshold, eta,
                         confidence, verdict)


@dataclass
class Intervention:
    """One candidate heal: what it does, what it should restore, how
    to undo it, and how much autonomy it needs."""
    name: str
    kind: str                    # root_fix | reconfigure | drain | ...
    apply: Callable[[], Any] | None = None
    rollback: Callable[[], Any] | None = None
    predicted_delta: float = 0.5     # expected capability gain 0..1
    risk: float = 0.2                # 0..1
    autonomy: int = 0                # 0 auto, 1 notify, 2 approval
    root_cause: str = ""             # the cause this addresses


@dataclass
class HealDecision:
    forecast: DriftForecast | None
    chosen: str = ""
    simulated: list[dict[str, Any]] = field(default_factory=list)
    refused: list[dict[str, str]] = field(default_factory=list)
    acted: bool = False
    capability_before: float | None = None
    capability_after: float | None = None
    verified: bool | None = None
    rolled_back: bool = False
    learned: str = ""
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"forecast": self.forecast.to_dict()
                if self.forecast else None,
                "chosen": self.chosen, "simulated": self.simulated,
                "refused": self.refused, "acted": self.acted,
                "capability_before": self.capability_before,
                "capability_after": self.capability_after,
                "verified": self.verified,
                "rolled_back": self.rolled_back,
                "learned": self.learned, "reason": self.reason}


class PredictiveHealer:
    """Drift → simulate → choose → act (autonomy seam) → verify →
    rollback-if-worse → learn.  Capability is measured by a probe the
    caller supplies (0..1: can the thing actually do its job?), never
    by process existence."""

    def __init__(self, *, max_autonomy: int = 1,
                 approver: Callable[[Intervention], bool] | None = None,
                 intelligence: Any = None) -> None:
        self.max_autonomy = max_autonomy
        self.approver = approver
        self.intelligence = intelligence
        self._stats: dict[str, dict[str, int]] = {}
        self._lock = threading.RLock()
        self.history: list[HealDecision] = []

    def _success_rate(self, name: str) -> float:
        st = self._stats.get(name, {"attempts": 0, "verified": 0})
        # Laplace-smoothed: unknown interventions start neutral.
        return (st["verified"] + 1) / (st["attempts"] + 2)

    def simulate(self, interventions: list[Intervention],
                 forecast: DriftForecast | None = None,
                 ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        """Score every candidate without touching the world.  Banned
        kinds are refused here, with the reason named."""
        simulated, refused = [], []
        urgency = 1.0
        if forecast is not None and forecast.verdict == "critical":
            urgency = 1.5
        for iv in interventions:
            if iv.kind in BANNED_AS_HEAL:
                refused.append({
                    "name": iv.name, "kind": iv.kind,
                    "reason": (f"{iv.kind} is containment, not healing; "
                               "fix the root cause instead"
                               + (f" ({iv.root_cause})"
                                  if iv.root_cause else ""))})
                continue
            expected = (iv.predicted_delta * self._success_rate(iv.name)
                        * urgency - 0.5 * iv.risk
                        - 0.05 * iv.autonomy)
            simulated.append({"name": iv.name, "kind": iv.kind,
                              "expected_gain": round(expected, 4),
                              "predicted_delta": iv.predicted_delta,
                              "risk": iv.risk, "autonomy": iv.autonomy,
                              "learned_success_rate": round(
                                  self._success_rate(iv.name), 3),
                              "root_cause": iv.root_cause})
        simulated.sort(key=lambda d: -d["expected_gain"])
        return simulated, refused

    def heal(self, *, signal: str = "",
             samples: list[tuple[float, float]] | None = None,
             threshold: float = 1.0,
             interventions: list[Intervention],
             capability_probe: Callable[[], float],
             force: bool = False) -> HealDecision:
        """One full predictive-heal cycle.  Acts only when drift is
        forecast (or ``force``), the chosen intervention is within
        the autonomy seam, and a capability probe can verify it."""
        forecast = (predict_drift(signal, samples or [], threshold)
                    if samples else None)
        decision = HealDecision(forecast=forecast)
        simulated, refused = self.simulate(interventions, forecast)
        decision.simulated, decision.refused = simulated, refused
        if forecast is not None and forecast.verdict == "stable" \
                and not force:
            decision.reason = ("no drift forecast within horizon; "
                               "watching, not acting")
            self.history.append(decision)
            return decision
        if not simulated:
            decision.reason = ("no legitimate intervention available"
                               + ("; refused: " + ", ".join(
                                   r["name"] for r in refused)
                                  if refused else ""))
            self.history.append(decision)
            return decision
        chosen = next(iv for iv in interventions
                      if iv.name == simulated[0]["name"])
        decision.chosen = chosen.name
        if chosen.autonomy > self.max_autonomy:
            approved = bool(self.approver and self.approver(chosen))
            if not approved:
                decision.reason = (
                    f"chosen {chosen.name!r} needs autonomy "
                    f"{chosen.autonomy} > seam {self.max_autonomy} "
                    "and no approval — prepared, not applied")
                self.history.append(decision)
                return decision
        try:
            before = float(capability_probe())
        except Exception as exc:  # noqa: BLE001
            decision.reason = f"capability probe failed before: {exc}"
            self.history.append(decision)
            return decision
        decision.capability_before = before
        if chosen.apply is None:
            decision.reason = f"{chosen.name!r} has no apply callable"
            self.history.append(decision)
            return decision
        try:
            chosen.apply()
            decision.acted = True
        except Exception as exc:  # noqa: BLE001
            decision.reason = (f"apply raised {type(exc).__name__}: "
                               f"{exc}")
            self._learn(chosen.name, False)
            decision.learned = f"{chosen.name} apply-failure recorded"
            self.history.append(decision)
            return decision
        try:
            after = float(capability_probe())
        except Exception as exc:  # noqa: BLE001
            after = before - 1.0
            decision.reason = f"capability probe failed after: {exc}"
        decision.capability_after = after
        decision.verified = after > before
        if not decision.verified and chosen.rollback is not None:
            try:
                chosen.rollback()
                decision.rolled_back = True
                decision.reason = (
                    f"capability {before:.2f}→{after:.2f} did not "
                    "improve; rolled back")
            except Exception as exc:  # noqa: BLE001
                decision.reason = (f"capability did not improve and "
                                   f"rollback raised: {exc}")
        elif decision.verified:
            decision.reason = (f"capability {before:.2f}→{after:.2f} "
                               "verified by probe")
        else:
            decision.reason = ("capability did not improve and no "
                               "rollback supplied — recorded as failed")
        self._learn(chosen.name, bool(decision.verified))
        decision.learned = (
            f"{chosen.name} success rate now "
            f"{self._success_rate(chosen.name):.2f}")
        if self.intelligence is not None:
            try:
                self.intelligence.learn_fix(
                    f"heal:{chosen.name}",
                    chosen.root_cause or chosen.name) \
                    if decision.verified else None
            except Exception:  # noqa: BLE001 - learning never breaks heal
                pass
        self.history.append(decision)
        return decision

    def _learn(self, name: str, verified: bool) -> None:
        with self._lock:
            st = self._stats.setdefault(name, {"attempts": 0,
                                               "verified": 0})
            st["attempts"] += 1
            if verified:
                st["verified"] += 1

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {"interventions": {
                        k: {**v, "success_rate": round(
                            self._success_rate(k), 3)}
                        for k, v in self._stats.items()},
                    "cycles": len(self.history),
                    "max_autonomy": self.max_autonomy}
