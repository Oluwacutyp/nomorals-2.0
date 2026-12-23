"""``nm heal`` — headless triage of recorded errors.

The console twin of ``/heal`` for what the console can honestly do:
``/heal`` probes live commands and applies fixes; the console has no
live runtime to probe, so ``nm heal`` triages the RECORDED errors
instead — for each top error group it reconstructs the exception from
the journal row (type + the newest recorded message for that
signature), runs the error doctor, checks the safe auto-fix
strategies (their predicates are pure functions of exception type
and message, so a reconstructed exception matches honestly), and
shows the learned fix when the KB already knows one.

``nm heal`` — triage the top recorded error groups
``nm heal [--json]`` — the same triage, machine-readable

Applying a fix needs the live traceback and a verify probe, so it
stays a chat operation: the report names the live step (``/heal`` in
chat) for every auto-fixable group.
"""

from __future__ import annotations

__all__ = [
    "_cmd_heal",
]

from typing import Any

from ..emit import _emit


def _reconstruct(row: dict[str, Any]) -> BaseException:
    """Synthetic exception from a journal row (type + message only).

    Enough for the doctor and the fix-strategy predicates, which read
    type and message — never presented as the original exception.
    """
    from ...core.error_surface import _exc_class

    exc_type = str(row.get("exc_type") or "Exception")
    message = str(row.get("message") or "")
    cls = _exc_class(exc_type.split(".")[-1])
    if cls is None:
        return Exception(f"{exc_type}: {message}")
    try:
        return cls(message)
    except Exception:  # noqa: BLE001
        return Exception(f"{exc_type}: {message}")


def _triage(es: Any, limit: int = 10) -> list[dict[str, Any]]:
    """Triage the top recorded error groups. Never raises."""
    from ...core.error_doctor import diagnose
    from ...core.error_intelligence import shared_intelligence
    from ...core.self_heal import FIX_STRATEGIES

    out: list[dict[str, Any]] = []
    try:
        rows = es.journal.top_failing(window_s=86400 * 30, limit=limit)
    except Exception:  # noqa: BLE001
        rows = []
    # Representative messages per signature (newest recorded) — the
    # predicates read the message, and top_failing carries no message.
    messages: dict[str, str] = {}
    try:
        for r in es.journal.recent_incidents(limit=100):
            messages.setdefault(str(r.get("signature") or ""),
                                str(r.get("message") or ""))
    except Exception:  # noqa: BLE001
        pass
    intel = None
    try:
        intel = shared_intelligence()
    except Exception:  # noqa: BLE001
        intel = None
    for row in rows:
        entry: dict[str, Any] = {
            "signature": row.get("signature"),
            "subsystem": row.get("subsystem"),
            "exc_type": row.get("exc_type"),
            "failures": row.get("n"),
            "last": row.get("last_ts"),
            "auto_fixable": "",
            "learned_fix": "",
            "suggested_fix": "",
        }
        try:
            exc = _reconstruct({
                "exc_type": row.get("exc_type"),
                "message": messages.get(str(row.get("signature") or ""), ""),
            })
            # The predicate match is the honest signal: it reads type
            # and message, both recorded. The fix itself is NOT run
            # here — it needs the live traceback.
            for strategy in FIX_STRATEGIES:
                try:
                    if strategy.predicate(exc):
                        entry["auto_fixable"] = strategy.kind
                        if strategy.fix is None:
                            entry["auto_fixable"] += (
                                " (report-only: "
                                + (strategy.report_reason
                                   or "needs a human") + ")")
                        break
                except Exception:  # noqa: BLE001 - one bad predicate never blocks triage
                    continue
            diag = diagnose(exc, context={
                "subsystem": row.get("subsystem") or ""})
            entry["suggested_fix"] = str(
                diag.get("suggested_fix") or "")[:300]
            if intel is not None:
                # Learned fix, matched read-only by (type + normalized
                # message) against the groups' recorded examples —
                # never analyze() on the synthetic exception (that
                # would record a phantom group in the KB).
                try:
                    from ...core.error_intelligence import ErrorFingerprint

                    norm = ErrorFingerprint.normalized_message(exc)
                    for g in intel.groups():
                        if g.get("exc_type") != row.get("exc_type"):
                            continue
                        matched = any(
                            ErrorFingerprint.normalized_message(
                                Exception(str(ex))) == norm
                            for ex in (g.get("examples") or []))
                        if not matched:
                            continue
                        fix = intel.suggest_fix(
                            str(g.get("fingerprint") or ""))
                        if fix is not None and fix.fix:
                            entry["learned_fix"] = fix.fix[:300]
                        break
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001 - one bad row never blocks triage
            pass
        out.append(entry)
    return out


def _cmd_heal(args: Any, context: Any) -> int:
    """``nm heal [--json]`` — see the module docstring."""
    from .errors import _error_system

    es = _error_system(context)
    if es is None:
        print("error system unavailable (no settings, no live system)")
        return 1
    rows = _triage(es)
    if not rows:
        text = ("🩹 no recorded errors in the last 30 days — "
                "nothing to triage.")
        _emit(args, {"triaged": []}, text)
        return 0
    lines = ["🩹 heal triage — recorded errors (last 30 days):"]
    for r in rows:
        lines.append(f"  {r.get('subsystem')} {r.get('exc_type')} "
                     f"x{r.get('failures')} — "
                     f"{str(r.get('signature') or '')[:60]}")
        if r.get("learned_fix"):
            lines.append(f"    💡 learned fix: {r['learned_fix'][:160]}")
        elif r.get("suggested_fix"):
            lines.append(f"    fix: {r['suggested_fix'][:160]}")
        if r.get("auto_fixable"):
            lines.append(f"    🔧 auto-fixable ({r['auto_fixable']}) — "
                         "run /heal in chat to apply it live")
        else:
            lines.append("    no safe auto-fix pattern matches — needs a human")
    _emit(args, {"triaged": rows}, "\n".join(lines))
    return 0
