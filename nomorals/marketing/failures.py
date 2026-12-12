"""Failure ledger for the marketing subsystem.

``guardrails`` and ``competitor`` are deliberately never-raises modules:
every public function is wrapped and returns a safe default on error.
``send``'s queue/delivery pipeline shares the contract: a failed enqueue,
rate gate, cost gate, or status/cost write returns its safe default.
``send``'s campaigns/variants region shares it too: a failed estimate,
variant write, A/B report, or campaign funnel returns its empty shape.
``send``'s suppression/warmup/blocklist region shares it as well: a
failed unsubscribe, warmup write, or blocklist write returns ``False``,
and a failed suppression/blocklist read returns ``False`` — the
fail-open shape, indistinguishable from "not suppressed / not
blocklisted / no warmup" on a healthy DB. The gates that refuse sends
(``enqueue``/``process`` consult ``is_suppressed``,
``is_blocklisted``, and ``_warmup_ok``) fail open on a dead DB, so a
suppressed or hard-bounced address keeps receiving until the record
says otherwise.
``send``'s templates/providers region shares it as well: a failed
template save returns ``False`` like an invalid name, a failed
template/provider list returns ``[]`` like "nothing configured yet",
and a failed template lookup returns ``None`` like "no such
template" — on a dead config store the engine looks unconfigured
rather than broken, and a failed provider registration silently
leaves the provider unregistered.
``send``'s module helpers share it too: a failed profile import
degrades every batch decision to "pc", a failed cost-tracker import
silently disables cost tracking, a failed default-DB path swaps the
persistent queue for an in-memory one, a failed warmup plan uncaps
the ramp (``warmup_status`` falls back to the full daily target
when the plan is empty), and failed spam/grade/DNS helpers return
their empty shapes — all without a trace until now. The deliberate
non-conversions in the region stay pinned in the pass #137 pins:
``parse_dsn`` (unparseable input is the documented "unknown"
verdict), the ``_dns_txt`` per-resolver fall-throughs (the other
resolver still answers), and the ``deliverability_check`` DNS
inner (the resolution failure is itself reported as a check with
``ok: False``, lowering the grade).
``send``'s tail region shares it too: a failed spam-template check
returned score 0 with verdict ``unknown`` — and the ``/send
spamcheck`` caller blesses any score under 30 as "clean enough for
bulk", so an unchecked template went to bulk with a clean bill; a
failed status read returned its half-built dict, so zero spend and
no providers read as "nothing spent / nothing configured"; and a
failed engine singleton quietly retried the same constructor and
handed back a non-singleton engine with the cause lost.
``send``'s engine-construction region shares it too: a failed
cost-tracker build left the engine untracked with no trace (the
same silently-disabled shape as the failed cost-tracker import),
and a failed sweep migration — a column ALTER that was not the
routine duplicate-column answer, or a commit that never landed —
left the engine running on a half-migrated queue table with no
trace. The duplicate-column answer itself stays quiet: it is the
migration's idempotency mechanism, firing on every restart of an
already-migrated database, and recording it would spam the ledger
with routine startups.
That contract is sound for ad-spend safety — but until now the caught
failures vanished without a trace: a guardrail that silently failed to
evaluate, or a store method silently returning ``False`` on a dead DB,
looked identical to a healthy no-op. This ledger fixes that half of the
contract without touching the other half: failures are recorded, never
re-raised, and readable via ``/guardrails failures`` /
``/competitor failures``.

Stdlib only. ``record`` itself never raises — a ledger that can crash
its callers would defeat the purpose.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from nomorals.core import failure_store as _failure_store

from .limits import env_int

__all__ = ["Failure", "record_failure", "recent_failures",
           "failure_count", "clear_failures", "format_failures", "ledger_cap"]

#: Legacy default ring size. Live size is ``ledger_cap()``:
#: NM_MARKETING_FAILURE_LEDGER unset = 200 (protective), 0 = unlimited,
#: N = keep newest N. Read at record time, so the knob is live.
_MAX_FAILURES = 200
#: Ring size: unlimited by default (core round — no silent drop);
#: NM_CORE_FAILURES_MAX_ENTRIES caps it when set (>0).
_MAX_FAILURES = 0


def _max_failures() -> int:
    from nomorals.core.limits import env_limit
    return env_limit("NM_CORE_FAILURES_MAX_ENTRIES", 0)


def _trim_ledger() -> None:
    cap = _max_failures()
    if cap > 0:
        while len(_ledger) > cap:
            _ledger.popleft()


def ledger_cap() -> int:
    return max(0, env_int("NM_MARKETING_FAILURE_LEDGER", _MAX_FAILURES))


@dataclass(frozen=True)
class Failure:
    """One recorded failure: where, what, and when."""

    ts: float
    site: str
    exc_type: str
    message: str


_ledger: deque[Failure] = deque()  # trimmed to ledger_cap() on record
_ledger: deque[Failure] = deque()
_lock = threading.Lock()
_total = 0

_store = _failure_store.Store('marketing')
_loaded = False


def _ensure_loaded() -> None:
    """Load persisted entries once per process. Caller must hold ``_lock``.

    Runs on first access only: the ring is empty at that point (every
    path through this module loads first), so no duplication is
    possible. ``clear_failures`` sets ``_loaded`` without loading.
    """
    global _loaded, _total
    if _loaded:
        return
    _loaded = True
    entries, total = _store.load()
    for row in entries:
        _ledger.append(Failure(ts=row["ts"], site=row["site"],
                               exc_type=row["exc_type"], message=row["message"]))
    _trim_ledger()
    _total = max(_total, total, len(_ledger))

def record_failure(site: str, exc: BaseException) -> None:
    """Append ``exc`` to the ledger under ``site``. Never raises."""
    try:
        message = str(exc)
    except Exception as _err:  # noqa: BLE001 — pathological __str__; stay silent-proof
        message = f"<unprintable {type(_err).__name__}>"
    entry = Failure(ts=time.time(), site=site,
                    exc_type=type(exc).__name__, message=message)
    global _total
    with _lock:
        _ensure_loaded()
        _ledger.append(entry)
        cap = ledger_cap()
        if cap:
            while len(_ledger) > cap:
                _ledger.popleft()
        _trim_ledger()
        _total += 1
        _store.save(
            [{"ts": f.ts, "site": f.site, "exc_type": f.exc_type,
              "message": f.message} for f in _ledger], _total)


def recent_failures(limit: int = 20) -> list[Failure]:
    """Newest-first slice of the ledger; limit <= 0 = all retained."""
    with _lock:
        _ensure_loaded()
        items = list(_ledger)
    items.reverse()
    return items if limit is None or int(limit) <= 0 else items[:int(limit)]


def failure_count() -> int:
    """Total failures ever recorded (ledger length is capped; this is not)."""
    with _lock:
        _ensure_loaded()
        return _total


def clear_failures() -> None:
    """Empty the ledger and reset the counter. Tests only."""
    global _total, _loaded
    with _lock:
        _ledger.clear()
        _total = 0
        _loaded = True
        _store.clear()


def format_failures(limit: int = 20) -> str:
    """One human-readable block for the ``failures`` chat subcommands."""
    items = recent_failures(limit)
    if not items:
        return "no marketing failures recorded."
    lines = [f"⚠️ marketing failures ({failure_count()} total, "
             f"showing {len(items)} newest):"]
    for f in items:
        ts = time.strftime("%m-%d %H:%M", time.localtime(f.ts))
        lines.append(f"• {ts} {f.site}: {f.exc_type}: {f.message}")
    return "\n".join(lines)
