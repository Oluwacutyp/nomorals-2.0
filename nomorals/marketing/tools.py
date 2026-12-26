"""``marketing`` brain tool — one front door over the marketing organ.

Same shape as ``matching/tools.py``: the chat controls
(/aeo /send /brief /content /guardrails /competitor) already exist;
this tool is the same surface for the brain, action-dispatched, over
the same stores — so a provider registered in chat is the provider
the tool drains, and vice versa. It delegates to the chat controls
instead of duplicating their logic, with two honesty gates the chat
surface historically lacked:

* ``send`` / ``send-queue`` refuse (``ok: False``, reason named)
  when no real backend is configured — nothing is fake-sent through
  the mock, and queued rows keep waiting untouched.
* ``status`` returns the honest standalone status dict
  (``marketing.standalone.marketing_status``).

``register(registry)`` also registers the three scheduler-internal
tick tools the marketing jobs dispatch to
(``__marketing_aeo_tick__`` / ``__marketing_guardrails_tick__`` /
``__marketing_send_drain_tick__``), so registering this one module
wires both the brain tool and the job handlers. The coordinator
registers it in ``tools/registry.py`` exactly like matching:

    _marketing = _importlib.import_module("nomorals.marketing.tools")
    _marketing.register(self)
"""

from __future__ import annotations

import time
from typing import Any

from ..core.policy import Capability
from .jobs import (
    AEO_TICK_TOOL,
    GUARDRAILS_TICK_TOOL,
    SEND_DRAIN_TICK_TOOL,
    run_aeo_tick_once,
    run_guardrails_tick_once,
    run_send_drain_tick_once,
)

__all__ = ["register", "ACTIONS", "marketing_action"]

ACTIONS = ("status", "aeo", "send", "send-queue", "brief", "content",
           "guardrails", "competitor", "help")


def _send_gate() -> dict[str, Any] | None:
    """Refusal dict when no real send backend is configured, else None."""
    from .send import get_engine
    engine = get_engine()
    providers = engine.provider_backend_status()
    if any(p["configured"] and p["enabled"] for p in providers):
        return None
    return {
        "ok": False,
        "error": "no send backend configured — refusing to fake-send; "
                 "queued sends keep waiting",
        "providers": providers,
        "missing_env_hint": "DEVON_SMTP_HOST (+DEVON_SMTP_FROM) / "
                            "AWS_ACCESS_KEY_ID+AWS_SECRET_ACCESS_KEY+"
                            "DEVON_SES_FROM / TWILIO_ACCOUNT_SID+"
                            "TWILIO_AUTH_TOKEN+TWILIO_FROM, plus a "
                            "registered provider of that kind",
        "queued": engine.queue_depth(),
    }


def _learn(act: str, success: bool, *, detail: str = "",
           status: str | None = None,
           started: float | None = None) -> None:
    """True-label learning for the brain tool (wave-12E remainder:
    department pipelines learned, the front door did not). Action
    name only — args/content never recorded."""
    try:
        from ..core.department_learning import record_outcome
        record_outcome(
            "marketing", f"tool_{act or 'unknown'}", success,
            detail=detail, status=status,
            latency_ms=((time.perf_counter() - started) * 1000
                        if started is not None else None))
    except Exception:  # noqa: BLE001 — learning never breaks a send
        pass


def marketing_action(action: str, args: str = "",
                     context: Any = None) -> dict[str, Any]:
    """Dispatch one marketing action, learning under its true label:
    ok=False is failure, the no-backend send gate is ``denied``
    (access path, never success), a crash is ``errored`` and
    re-raises, an unknown action is failure and raises ValueError
    (registry convention)."""
    started = time.perf_counter()
    act = (action or "").strip().lower().replace("_", "-")
    try:
        result = _marketing_action_inner(action, args, context=context)
    except ValueError:
        _learn(act, False, detail="unknown action", started=started)
        raise
    except Exception as exc:
        _learn(act, False, status="errored",
               detail=f"errored: {type(exc).__name__}", started=started)
        raise
    ok = bool(result.get("ok", True)) if isinstance(result, dict) else True
    gate = (not ok and "no send backend" in str(
        result.get("error", ""))) if isinstance(result, dict) else False
    _learn(act, ok, status="denied" if gate else None,
           detail="send gate: no backend (access path)" if gate
           else ("" if ok else "action reported not-ok"),
           started=started)
    return result


def _marketing_action_inner(action: str, args: str = "",
                            context: Any = None) -> dict[str, Any]:
    act = (action or "").strip().lower().replace("_", "-")
    rest = (args or "").strip()
    if act not in ACTIONS:
        # Parity query actions delegate to the same composition
        # the endpoint/CLI use; the brain tool is owner-authorized
        # (SOCIAL_BULK), so scope is the local owner. No new
        # registered tool — the census does not move.
        from .query import (MARKETING_QUERY_ACTIONS,
                            format_marketing_query,
                            marketing_query)
        if act.replace("-", "_") in MARKETING_QUERY_ACTIONS:
            out = marketing_query(
                act, text=rest, context=context,
                tenant_id="brain", owner_id="owner")
            return {**out, "reply": format_marketing_query(out)}
        raise ValueError(
            f"unknown marketing action {action!r} — " + " | ".join(ACTIONS))
    if act == "help":
        return {"ok": True, "action": act, "actions": list(ACTIONS),
                "reply": "actions: " + " | ".join(ACTIONS)
                         + " — args are the chat verb's tail, e.g. "
                           "aeo 'track <brand>', send 'status', "
                           "guardrails 'list', competitor 'list'"}
    if act == "status":
        from .standalone import format_status, marketing_status
        status = marketing_status()
        return {"ok": True, "action": act, "status": status,
                "reply": format_status(status)}
    if act == "send-queue":
        # Drain-or-refuse: the tick handler owns the honesty gate.
        result = run_send_drain_tick_once()
        return {"action": act, **result}
    if act == "send":
        # Read-only send verbs stay available unconfigured; anything
        # that would deliver (process/campaign/seed/ab) is gated.
        verb = rest.lower().split(None, 1)[0] if rest else ""
        if verb in ("process", "campaign", "seed", "ab"):
            refusal = _send_gate()
            if refusal is not None:
                return {"action": act, **refusal}
        from .send import control_send
        return {"ok": True, "action": act,
                "reply": control_send(rest, context=context)}
    if act == "aeo":
        from .aeo import control_aeo
        return {"ok": True, "action": act,
                "reply": control_aeo(rest, context=context)}
    if act == "brief":
        from .briefs import control_brief
        return {"ok": True, "action": act,
                "reply": control_brief(rest, context=context)}
    if act == "content":
        from .briefs import control_content
        return {"ok": True, "action": act,
                "reply": control_content(rest, context=context)}
    if act == "guardrails":
        from .guardrails import control_guardrails
        return {"ok": True, "action": act,
                "reply": control_guardrails(rest, context=context)}
    # competitor
    from .competitor import control_competitor
    return {"ok": True, "action": act,
            "reply": control_competitor(rest, context=context)}


def register(registry: Any) -> None:
    context = getattr(registry, "context", None)

    @registry.register(
        "marketing",
        description=(
            "Marketing organ: AEO/GEO visibility, self-hosted send "
            "queue (SMTP/SES/Twilio), content briefs, ad-spend "
            "guardrails, competitor intel — the brain front door over "
            "/aeo /send /brief /content /guardrails /competitor, same "
            "stores. Actions: status (honest configured-ness, env "
            "names only), aeo, send, send-queue (drain or honest "
            "refusal), brief, content, guardrails, competitor, help. "
            "args = the chat verb's tail. Send actions refuse when "
            "no real backend is configured — never fake-sends."
        ),
        capability=Capability.SOCIAL_BULK,
        parameters={
            "action": "str — status | aeo | send | send-queue | brief "
                      "| content | guardrails | competitor | help",
            "args": "str (optional) — the verb's remaining arguments, "
                    "exactly as the chat command takes them (e.g. "
                    "'track <brand>' for aeo, 'status' for send, "
                    "'list' for guardrails/competitor)",
        },
        result_protocol="dict_ok",
    )
    def marketing(action: str, args: str = "") -> dict[str, Any]:
        return marketing_action(action, args, context=context)

    @registry.register(
        AEO_TICK_TOOL,
        description="Weekly AEO visibility tick (Mon 09:00): tracks "
                    "NM_MARKETING_AEO_BRAND across configured engines; "
                    "skips honestly when no brand is configured. "
                    "Scheduler-internal.",
        capability=Capability.NET_OUT,
        result_protocol="dict_ok",
    )
    def _aeo_tick() -> dict[str, Any]:
        return run_aeo_tick_once()

    @registry.register(
        GUARDRAILS_TICK_TOOL,
        description="Daily guardrail evaluation tick (06:00) over "
                    "recorded metric snapshots; fired actions report "
                    "not-executed until an ad-platform executor is "
                    "wired. Scheduler-internal.",
        capability=Capability.FS_WRITE,
        result_protocol="dict_ok",
    )
    def _guardrails_tick() -> dict[str, Any]:
        return run_guardrails_tick_once()

    @registry.register(
        SEND_DRAIN_TICK_TOOL,
        description="Send-queue drain tick (every 15m): processes due "
                    "sends when a real backend is configured; "
                    "otherwise the queue waits untouched. "
                    "Scheduler-internal.",
        capability=Capability.SOCIAL_BULK,
        result_protocol="dict_ok",
    )
    def _send_drain_tick() -> dict[str, Any]:
        return run_send_drain_tick_once()
