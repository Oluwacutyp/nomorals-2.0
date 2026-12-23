"""Commerce dunning driver: the scheduled tick that retries failed charges.

Register §8 L969: "subscriptions are records, not live billing, dunning
has no scheduled driver yet." ``PaymentGateway.dunning_due()`` lists the
subscriptions whose retry time has arrived, ``record_failed_charge()``
advances the 1/3/7-day schedule, ``record_successful_charge()`` clears
it — but nothing ever called any of them. This module is the driver:

* :func:`run_dunning_tick_once` — one tick: load the durable commerce
  store, charge every due subscription through the real gateway,
  journal every attempt (``charged`` / ``failed_retry`` / ``past_due`` /
  ``skipped_no_key`` / ``skipped_bad_record``) into the store's dunning
  journal, and explain the firing into the why store when the
  boot-built autonomy stack is on the context (duck-typed — commerce
  is L4, autonomy is L5, so no import crosses the layer).
* :func:`ensure_dunning_job` — one durable "dunning tick" job (daily
  09:00), idempotent by name, replacing a stale spec.

Honesty rules (the payments module's own):
* a missing provider key is a WALL, not a failed charge — the attempt
  is skipped, the wall is named (the env var), and the retry is NOT
  burned;
* a bad record (amount <= 0, unknown provider) is likewise skipped,
  never charged;
* a live charge needs the provider's real key AND a real HTTP
  round-trip — without either the gateway raises and the tick records
  the failure, never a fabricated success.

Stdlib only, besides the commerce organs themselves.
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any

from ..core.logging_setup import get_logger
from ..core.paths import nm_home
from ..scheduler.ensure import ensure_job
from .payments import PaymentError
from .store import CommerceStore, default_commerce_path

_log = get_logger(__name__)

__all__ = [
    "DUNNING_JOB",
    "DUNNING_SPEC",
    "DUNNING_TOOL",
    "ensure_dunning_job",
    "run_dunning_tick_once",
]

DUNNING_JOB = "dunning tick"
DUNNING_SPEC = "daily 09:00"
DUNNING_TOOL = "__dunning_tick__"

#: Outcomes the tick counts (and journals) per subscription.
#: Journal outcome → result count key (a failed retry counts as "failed").
_OUTCOME_COUNTS: dict[str, str] = {
    "charged": "charged",
    "failed_retry": "failed",
    "past_due": "past_due",
    "skipped_no_key": "skipped_no_key",
    "skipped_bad_record": "skipped_bad_record",
}


def _home(context: Any) -> Path:
    """The nomorals home for this context (settings, else the default)."""
    settings = getattr(context, "settings", None) if context is not None else None
    home = getattr(settings, "home", None) or getattr(
        settings, "home_path", None) or str(nm_home())
    return Path(str(home)).expanduser()


def _explain(context: Any, result: dict[str, Any]) -> None:
    """Explain this firing into the why store, when one is on the context.

    The boot-built autonomy stack rides on ``context.extras`` (the same
    seam the unified-scheduler tick tool reads). Duck-typed on purpose:
    commerce must not import autonomy. When boot never ran there is no
    stack — the tick still runs and the durable scheduler still journals
    the run itself; the why record is best-effort, never fatal.
    """
    try:
        stack = (getattr(context, "extras", None) or {}).get("autonomy_stack")
        why = getattr(stack, "why_store", None) if stack is not None else None
        if why is None:
            return
        evidence = {key: result.get(key, 0)
                    for key in ("charged", "failed", "past_due",
                                "skipped_no_key", "skipped_bad_record")}
        evidence["attempted"] = result.get("attempted", 0)
        did = (f"ran dunning over {result.get('attempted', 0)} due "
               f"subscription(s)")
        happened = (f"charged {result.get('charged', 0)}, "
                    f"failed {result.get('failed', 0)}, "
                    f"past_due {result.get('past_due', 0)}, "
                    f"skipped_no_key {result.get('skipped_no_key', 0)}, "
                    f"skipped_bad_record "
                    f"{result.get('skipped_bad_record', 0)}")
        why.record("dunning tick", evidence=evidence, did=did,
                   happened=happened)
    except Exception:  # noqa: BLE001 - explanation never breaks execution
        _log.debug("dunning why record failed", exc_info=True)


def _attempt_one(gw: Any, http: Any, clock: Any, sub: Any) -> dict[str, Any]:
    """One subscription's dunning attempt on its own gateway clone.

    Charges are network round-trips: they run in parallel lanes, each
    worker with a private gateway (shared http/keys/clock, private
    payment list) so no list mutation races.  The subscription object
    is mutated only by its own worker.  Merge + persistence happen
    once, deterministically, on the tick thread.
    """
    from .payments import PaymentGateway

    clone = PaymentGateway(keys=dict(getattr(gw, "_keys", {}) or {}),
                           http=http, now=clock)
    attempt_no = sub.failed_attempts
    reference = f"{sub.id}-retry-{attempt_no}"
    outcome = ""
    reason = ""
    try:
        clone.require_configured(sub.provider)
    except PaymentError as exc:
        reason = str(exc)
        outcome = ("skipped_no_key" if "secret key missing" in reason
                   else "skipped_bad_record")
    else:
        if sub.amount_minor <= 0:
            outcome = "skipped_bad_record"
            reason = (f"amount_minor {sub.amount_minor} is not "
                      "chargeable — refusing to charge a bad record")
        else:
            try:
                payment = clone.charge(
                    sub.provider, sub.amount_minor,
                    currency=sub.currency, customer=sub.customer,
                    reference=reference, channel="online")
            except PaymentError as exc:
                reason = str(exc)
                clone.record_failed_charge(sub)
                outcome = ("past_due" if sub.status == "past_due"
                           else "failed_retry")
            else:
                clone.record_successful_charge(sub)
                outcome = "charged"
                reference = payment.reference
                reason = f"payment {payment.id}"
    return {"sub": sub, "outcome": outcome, "reason": reason,
            "attempt": attempt_no, "reference": reference,
            "payments": list(clone.payments)}


def run_dunning_tick_once(context: Any, *, http: Any = None,
                          now: Any = None,
                          workers: int = 8) -> dict[str, Any]:
    """Run one dunning tick. Never raises.

    ``http`` is the gateway's HTTP client (``http(method, url, headers,
    json_body)``). None builds the live HttpClient adapter — production.
    Tests inject a fake. ``now`` is an injectable ``() -> float`` clock.

    Wave 9: due subscriptions charge in parallel lanes (one slow
    gateway no longer queues every retry behind it) and the whole
    tick persists with ONE durable store write (it used to rewrite
    the whole commerce file twice per subscription).  Crash safety
    rests on the same idempotent reference as before
    (``<sub>-retry-<attempt>``): a crash before the flush retries the
    same reference, never a second distinct charge.  Outcomes teach
    the commerce department under true labels: charged=success,
    failed/past_due=failure, skipped_no_key=denied (access path,
    never incompetence), skipped_bad_record=failure.
    """
    clock = now or time.time
    result: dict[str, Any] = {
        "ok": True, "attempted": 0, "charged": 0, "failed": 0,
        "past_due": 0, "skipped_no_key": 0, "skipped_bad_record": 0,
        "outcomes": [],
    }
    try:
        store = CommerceStore(default_commerce_path(_home(context)))
        if http is None:
            from .commands import _gateway_http

            http = _gateway_http()
        gw = store.gateway(http=http, now=clock)
        due = gw.dunning_due()
        result["attempted"] = len(due)
        if due:
            from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
            with ThreadPoolExecutor(
                    max_workers=max(1, min(int(workers), len(due))),
                    thread_name_prefix="nm-dunning", work_kind="io") as pool:
                attempts = list(pool.map(
                    lambda sub: _attempt_one(gw, http, clock, sub), due))
            entries = []
            for attempt in attempts:
                sub = attempt["sub"]
                gw.payments.extend(attempt["payments"])
                result[_OUTCOME_COUNTS[attempt["outcome"]]] += 1
                entries.append({
                    "id": "dun_" + uuid.uuid4().hex[:12],
                    "subscription_id": sub.id,
                    "customer": sub.customer,
                    "provider": sub.provider,
                    "amount_minor": sub.amount_minor,
                    "currency": sub.currency,
                    "outcome": attempt["outcome"],
                    "attempt": attempt["attempt"],
                    "reference": attempt["reference"],
                    "reason": attempt["reason"],
                    "ts": clock(),
                })
                result["outcomes"].append({
                    "subscription_id": sub.id,
                    "outcome": attempt["outcome"],
                    "attempt": attempt["attempt"],
                    "reason": attempt["reason"],
                })
                _log.info("dunning %s %s (%s): %s",
                          sub.id, sub.customer, attempt["outcome"],
                          attempt["reason"])
            with store.batch():
                store.save_gateway(gw)
                store.record_many("dunning", entries)
            _learn(attempts)
    except Exception as exc:  # noqa: BLE001 - the tick never dies
        return {"ok": False, "error": f"dunning tick failed: {exc}"}
    _explain(context, result)
    return result


def _learn(attempts: list[dict[str, Any]]) -> None:
    try:
        from .department import record_commerce_outcome
        for attempt in attempts:
            outcome = attempt["outcome"]
            if outcome == "charged":
                record_commerce_outcome("dunning_charge", True)
            elif outcome == "skipped_no_key":
                record_commerce_outcome("dunning_charge", False,
                                        status="denied",
                                        detail=attempt["reason"])
            else:
                record_commerce_outcome("dunning_charge", False,
                                        detail=attempt["reason"])
    except Exception:  # noqa: BLE001 - learning never breaks the tick
        _log.debug("dunning learning record failed", exc_info=True)


def ensure_dunning_job(scheduler: Any, *,
                       spec: str = DUNNING_SPEC) -> Any:
    """Register the durable dunning tick job.

    Idempotent — mirrors ``ensure_delegation_manager_job``: an existing
    job at the requested cadence is returned as-is, a stale one is
    replaced. Best-effort: never raises.
    """
    if scheduler is None:
        return None
    try:
        return ensure_job(scheduler, DUNNING_JOB, spec, "tool",
                             {"tool": DUNNING_TOOL, "args": {}},
                             routine=True)
    except Exception:  # noqa: BLE001 - scheduling is best-effort
        return None
