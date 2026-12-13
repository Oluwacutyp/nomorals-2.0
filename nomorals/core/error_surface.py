"""Human surfaces for the error system — one implementation, three callers.

Chat (``/errors``, ``/diagnose``), the console (``nm errors``) and the
brain tool (``error_diagnose``) all render from these functions, so the
ledger an operator sees in Telegram is the same ledger ``nm`` prints.

Before this module there was no human error surface at all: the
journal, the learned-fix KB and the budget policy were only visible
in logs. The functions here are read-mostly and never raise — a
surface that crashes is worse than no surface.
"""

from __future__ import annotations

import re
import time
from typing import Any

from .logging_setup import get_logger

_log = get_logger(__name__)

# ── shared accessors ─────────────────────────────────────────────────────

def get_system(context: Any = None) -> Any | None:
    """The live ErrorSystem: the context's, else the module-level one."""
    if context is not None:
        es = getattr(context, "error_system", None)
        if es is not None:
            return es
    try:
        from .error_system import get_error_system

        return get_error_system()
    except Exception:  # noqa: BLE001 - surface never raises
        return None


def _ei() -> Any | None:
    try:
        from .error_intelligence import shared_intelligence

        return shared_intelligence()
    except Exception:  # noqa: BLE001
        return None


def _when(epoch: Any) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(epoch)))
    except Exception:  # noqa: BLE001
        return str(epoch)


# ── /errors ──────────────────────────────────────────────────────────────

def errors_summary(es: Any = None) -> str:
    """One-screen error-system summary: health, top failures, groups,
    budgets, frozen subsystems."""
    es = es if es is not None else get_system()
    if es is None:
        return "🩹 error system not wired in this process."
    try:
        snap = es.health()
    except Exception as exc:  # noqa: BLE001
        return f"🩹 error health unavailable: {exc}"
    lines = ["🩹 error system — "
             + ("all quiet" if snap.get("ok") else "needs attention")]
    frozen = snap.get("frozen_subsystems") or []
    if frozen:
        lines.append(f"  🧊 frozen by error budget: {', '.join(frozen)}")
    for a in (snap.get("alerts") or [])[:5]:
        lines.append(f"  ⚠️ {a.get('subsystem')} [{a.get('severity')}] "
                     f"{a.get('rule')}: {a.get('detail')}")
    for f in (snap.get("top_failing_24h") or [])[:5]:
        lines.append(f"  🔥 {f.get('subsystem')} "
                     f"{str(f.get('signature') or '')[:60]} "
                     f"x{f.get('failures')} (last {_when(f.get('last'))})")
    for g in (snap.get("top_error_groups") or [])[:5]:
        lines.append(f"  📌 [{g.get('status')}] {g.get('exc_type')} "
                     f"x{g.get('count')} "
                     f"({str(g.get('fingerprint') or '')[:12]})")
    budgets = snap.get("budgets") or {}
    blown = []
    try:
        from .error_system import get_error_system as _ges

        _es = _ges()
        _pol = _es.budgets.policy_actions() if _es is not None else {}
    except Exception:  # noqa: BLE001
        _pol = {}
    for s, b in budgets.items():
        if isinstance(b, dict) and _pol.get(s, ("ok", ""))[0] in ("freeze", "warn"):
            blown.append(f"{s}: {b.get('budget_remaining', '?')} remaining")
    if blown:
        lines.append("  budgets: " + "; ".join(blown))
    if len(lines) == 1:
        lines.append("  no alerts, no incidents in 24h")
    lines.append("  /errors list · /errors top · /errors budgets · "
                 "/errors ack <fp> · /errors resolve <fp>")
    return "\n".join(lines)


def errors_list(es: Any = None, subsystem: str | None = None,
                limit: int = 10) -> str:
    """Newest incidents, optionally filtered by subsystem."""
    es = es if es is not None else get_system()
    if es is None:
        return "🩹 error system not wired in this process."
    try:
        rows = es.journal.recent_incidents(subsystem or None,
                                           limit=max(1, int(limit)))
    except Exception as exc:  # noqa: BLE001
        return f"🩹 incident list unavailable: {exc}"
    if not rows:
        return "🩹 no incidents recorded" + (
            f" for {subsystem}" if subsystem else "") + "."
    lines = [f"🩹 recent incidents"
             + (f" — {subsystem}" if subsystem else "") + ":"]
    for r in rows:
        lines.append(f"  #{r.get('id')} [{r.get('severity')}] "
                     f"{r.get('subsystem')} {r.get('exc_type')}: "
                     f"{str(r.get('message') or '')[:100]} "
                     f"({_when(r.get('first_seen'))})")
    return "\n".join(lines)


def errors_top(es: Any = None, limit: int = 10) -> str:
    """Top failing signatures + top learned groups (the prevention list)."""
    es = es if es is not None else get_system()
    if es is None:
        return "🩹 error system not wired in this process."
    lines = ["🩹 top failures (24h):"]
    try:
        failing = es.journal.top_failing(window_s=86400,
                                         limit=max(1, int(limit)))
    except Exception:  # noqa: BLE001
        failing = []
    if not failing:
        lines.append("  none in 24h")
    for f in failing:
        lines.append(f"  {f.get('subsystem')} "
                     f"{str(f.get('signature') or '')[:70]} "
                     f"x{f.get('n')} (last {_when(f.get('last_ts'))})")
    lines.append("🩹 top learned groups:")
    intel = _ei()
    groups: list[dict[str, Any]] = []
    if intel is not None:
        try:
            groups = intel.top_groups(max(1, int(limit)))
        except Exception:  # noqa: BLE001
            groups = []
    if not groups:
        lines.append("  none learned yet")
    for g in groups:
        lines.append(f"  [{g.get('status')}] {g.get('exc_type')} "
                     f"x{g.get('count')} "
                     f"({str(g.get('fingerprint') or '')[:16]})")
    return "\n".join(lines)


def errors_budgets(es: Any = None) -> str:
    """Budget status + policy actions for every subsystem."""
    es = es if es is not None else get_system()
    if es is None:
        return "🩹 error system not wired in this process."
    try:
        status = es.budgets.status_all()
        policies = es.budgets.policy_actions()
    except Exception as exc:  # noqa: BLE001
        return f"🩹 budget status unavailable: {exc}"
    if not status:
        return ("🩹 no error budgets yet — budgets appear once a "
                "subsystem has recorded traffic.")
    lines = ["🩹 error budgets:"]
    for sub, st in sorted(status.items()):
        action, msg = policies.get(sub, ("ok", ""))
        mark = {"freeze": "🧊 FREEZE", "warn": "⚠️ warn"}.get(action, "ok")
        remaining = st.get("budget_remaining", "?")
        lines.append(f"  {sub}: {mark} — {remaining} budget remaining"
                     + (f" — {msg}" if action != "ok" else ""))
    frozen = sorted(getattr(es, "_frozen", set()) or set())
    if frozen:
        lines.append(f"  frozen now: {', '.join(frozen)} "
                     "(breakers held open; thaw when the policy recovers)")
    return "\n".join(lines)


def _match_group(prefix: str) -> tuple[dict[str, Any] | None, str]:
    """Match a fingerprint prefix against open learned groups.

    Returns (group, error): group None + error "" when no match, error
    text when the prefix is ambiguous.
    """
    intel = _ei()
    if intel is None:
        return None, "error intelligence unavailable"
    prefix = (prefix or "").strip()
    if not prefix:
        return None, "give a fingerprint (or its first characters)"
    try:
        groups = intel.groups()
    except Exception as exc:  # noqa: BLE001
        return None, f"group lookup failed: {exc}"
    exact = [g for g in groups
             if str(g.get("fingerprint") or "") == prefix]
    if exact:
        return exact[0], ""
    matches = [g for g in groups
               if str(g.get("fingerprint") or "").startswith(prefix)]
    if len(matches) == 1:
        return matches[0], ""
    if len(matches) > 1:
        return None, (f"ambiguous prefix {prefix!r} — {len(matches)} "
                      "groups match; paste more characters")
    return None, f"no error group starts with {prefix!r}"


def errors_ack(prefix: str) -> str:
    """Acknowledge an error group (operator has seen it)."""
    group, err = _match_group(prefix)
    if group is None:
        return f"🩹 ack failed: {err}"
    intel = _ei()
    try:
        ok = bool(intel.acknowledge(str(group["fingerprint"])))
    except Exception as exc:  # noqa: BLE001
        return f"🩹 ack failed: {exc}"
    if not ok:
        return (f"🩹 ack failed: group "
                f"{str(group['fingerprint'])[:16]} not found")
    return (f"🩹 acknowledged {group.get('exc_type')} "
            f"x{group.get('count')} "
            f"({str(group['fingerprint'])[:16]})")


def errors_resolve(prefix: str) -> str:
    """Mark an error group resolved (the fix landed)."""
    group, err = _match_group(prefix)
    if group is None:
        return f"🩹 resolve failed: {err}"
    intel = _ei()
    try:
        ok = bool(intel.resolve(str(group["fingerprint"])))
    except Exception as exc:  # noqa: BLE001
        return f"🩹 resolve failed: {exc}"
    if not ok:
        return (f"🩹 resolve failed: group "
                f"{str(group['fingerprint'])[:16]} not found")
    return (f"🩹 resolved {group.get('exc_type')} "
            f"x{group.get('count')} "
            f"({str(group['fingerprint'])[:16]})")


# ── /diagnose ────────────────────────────────────────────────────────────

_FRAME_RE = re.compile(r'File "([^"]+)", line (\d+)')
_LAST_LINE_RE = re.compile(r"^([A-Za-z_][\w.]*): (.*)$", re.DOTALL)

_BUILTIN_EXC = {
    "ValueError": ValueError, "TypeError": TypeError,
    "KeyError": KeyError, "IndexError": IndexError,
    "AttributeError": AttributeError, "RuntimeError": RuntimeError,
    "FileNotFoundError": FileNotFoundError, "PermissionError": PermissionError,
    "ConnectionError": ConnectionError, "TimeoutError": TimeoutError,
    "ImportError": ImportError, "ModuleNotFoundError": ModuleNotFoundError,
    "ZeroDivisionError": ZeroDivisionError, "NameError": NameError,
    "UnboundLocalError": UnboundLocalError,
    "LookupError": LookupError, "OSError": OSError, "IOError": OSError,
    "Exception": Exception,
}


def _exc_class(name: str) -> type[BaseException] | None:
    """Exception class for a short type name.

    The map above first (it carries aliases like IOError → OSError),
    then any builtin exception by name — a synthetic reconstruction
    must not silently downgrade a real type (UnboundLocalError →
    generic Exception) or the fix-strategy predicates, which read the
    type, can never match. Returns None for unknown names.
    """
    import builtins

    cls = _BUILTIN_EXC.get(name)
    if cls is not None:
        return cls
    candidate = getattr(builtins, name, None)
    if isinstance(candidate, type) and issubclass(candidate, BaseException):
        return candidate
    return None


def exception_from_traceback(text: str) -> tuple[BaseException, dict[str, Any]]:
    """Build a synthetic exception from pasted traceback text.

    Takes the last ``File ... line N`` frame as the location and the
    final ``ExcType: message`` line as the exception. Unknown types
    become a generic Exception carrying the full text. Never raises.
    """
    text = (text or "").strip()
    context: dict[str, Any] = {"source": "pasted traceback"}
    frames = _FRAME_RE.findall(text)
    if frames:
        context["location"] = f"{frames[-1][0]}:{frames[-1][1]}"
    lines = [ln for ln in text.splitlines() if ln.strip()]
    last = lines[-1].strip() if lines else ""
    m = _LAST_LINE_RE.match(last)
    if m:
        exc_name, message = m.group(1).strip(), m.group(2).strip()
    else:
        exc_name, message = "Exception", last or text
    short = exc_name.split(".")[-1]
    cls = _exc_class(short)
    if cls is None:
        # Unknown type: keep the name in the message so the diagnosis
        # still names the real error.
        exc: BaseException = Exception(f"{exc_name}: {message}")
    else:
        try:
            exc = cls(message)
        except Exception:  # noqa: BLE001 - exotic ctors fall back
            exc = Exception(f"{exc_name}: {message}")
    return exc, context


def format_diagnosis(diag: dict[str, Any]) -> str:
    """One diagnosis dict → chat/console prose. Never raises."""
    try:
        lines = [f"🩺 {diag.get('summary') or diag.get('root_cause') or '?'}"]
        if diag.get("location") and diag["location"] != "?":
            lines.append(f"  where: {diag['location']}")
        if diag.get("root_cause"):
            lines.append(f"  cause: {diag['root_cause'][:300]}")
        if diag.get("suggested_fix"):
            lines.append(f"  fix: {diag['suggested_fix'][:400]}")
        learned = diag.get("learned_fix") or ""
        if learned:
            lines.append(f"  💡 learned fix: {learned[:300]}")
        if diag.get("fingerprint"):
            lines.append(
                f"  fingerprint: {str(diag['fingerprint'])[:16]} "
                f"(seen {diag.get('group_count', 1)}x, "
                f"{diag.get('group_status', 'new')})")
        return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        return f"🩺 diagnosis render failed: {exc}"


def diagnose_text(text: str) -> str:
    """Diagnose pasted traceback / error text. Never raises."""
    text = (text or "").strip()
    if not text:
        return ("usage: /diagnose <pasted traceback or error line>\n"
                "       /diagnose last — diagnose the newest incident")
    try:
        from .error_doctor import diagnose
        from .error_intelligence import ErrorFingerprint, shared_intelligence

        exc, context = exception_from_traceback(text)
        diag = diagnose(exc, context=context)
        # The doctor alone never sees the learned KB: enrich with the
        # fix the system already learned for this error, if any.
        # Read-only match by (type + normalized message) against the
        # groups' recorded examples — deliberately NOT analyze(): that
        # would record a group occurrence for a SYNTHETIC exception
        # (no traceback → "<no-app-frames>" stack signature) and
        # pollute the KB with a phantom group.
        try:
            intel = shared_intelligence()
            norm = ErrorFingerprint.normalized_message(exc)
            for g in intel.groups():
                if g.get("exc_type") != type(exc).__name__:
                    continue
                matched = any(
                    ErrorFingerprint.normalized_message(Exception(str(ex))) == norm
                    for ex in (g.get("examples") or []))
                if not matched:
                    continue
                diag["fingerprint"] = g.get("fingerprint")
                diag["group_count"] = g.get("count")
                diag["group_status"] = g.get("status")
                fix = intel.suggest_fix(str(g.get("fingerprint") or ""))
                if fix is not None and fix.fix:
                    diag["learned_fix"] = fix.fix
                break
        except Exception:  # noqa: BLE001 - enrichment is best-effort
            pass
        return format_diagnosis(diag)
    except Exception as exc:  # noqa: BLE001 - the doctor never gets sick
        return f"🩺 diagnose failed safely: {exc}"


def diagnose_last(es: Any = None) -> str:
    """Diagnose the newest recorded incident. Never raises."""
    es = es if es is not None else get_system()
    if es is None:
        return "🩹 error system not wired in this process."
    try:
        rows = es.journal.recent_incidents(limit=1)
    except Exception as exc:  # noqa: BLE001
        return f"🩹 incident lookup failed: {exc}"
    if not rows:
        return "🩹 no incidents recorded yet — nothing to diagnose."
    row = rows[0]
    text = f"{row.get('exc_type')}: {row.get('message') or ''}"
    out = diagnose_text(text)
    return (f"🩺 newest incident #{row.get('id')} "
            f"[{row.get('subsystem')}] {row.get('location') or ''}\n" + out)
