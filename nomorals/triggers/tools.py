"""Brain tool for triggers: one action-dispatched ``trigger`` tool.

Organ pattern (books/tools.py exemplar): ``register(registry)`` closes
over ``registry.context`` and resolves the LIVE engine per call via
``engine.resolve_engine`` — never a fresh twin that lost send_message.
Webhook secrets are masked via ``public_condition`` in every result;
a generated webhook secret is returned exactly once, at creation.
"""

from __future__ import annotations

from typing import Any

from .chat import public_trigger, resolve_trigger_ref
from .engine import resolve_engine
from .failures import failure_count, recent_failures, record_failure
from .models import TriggerError
from .templates import list_templates

__all__ = ["register", "trigger_dispatch"]


def trigger_dispatch(context: Any, action: str = "list", *,
                     id: str = "", name: str = "", source: str = "",
                     condition: dict[str, Any] | None = None,
                     trigger_action: str = "",
                     action_params: dict[str, Any] | None = None,
                     template: str = "",
                     params: dict[str, Any] | None = None,
                     cooldown_s: float = 0.0, limit: int = 20,
                     engine: Any = None) -> dict[str, Any]:
    """The tool body, callable directly (tests, other organs)."""
    eng = resolve_engine(context, engine)
    if eng is None:
        return {"ok": False,
                "error": "no live trigger engine and no context db"}
    act = (action or "list").strip().lower()
    try:
        if act == "list":
            return {"ok": True, "triggers": [
                public_trigger(t)
                for t in eng.list(source=source or None)]}
        if act in ("department", "metrics", "learning", "qa", "proof"):
            from .department import (run_triggers_department,
                                     suppress_learning)
            with suppress_learning():
                return run_triggers_department(
                    {"department": "health"}.get(act, act))
        if act == "templates":
            return {"ok": True, "templates": list_templates()}
        if act == "failures":
            return {"ok": True, "total": failure_count(),
                    "failures": [
                        {"ts": f.ts, "site": f.site,
                         "exc_type": f.exc_type, "message": f.message}
                        for f in recent_failures(limit)]}
        if act == "status" and not id:
            from . import config as _cfg

            triggers = eng.list()
            return {"ok": True, "total": len(triggers),
                    "enabled": sum(1 for t in triggers if t.enabled),
                    "failures_total": failure_count(),
                    "caps": _cfg.all_caps(),
                    "triggers": [public_trigger(t) for t in triggers]}
        if act == "create":
            supplied_secret = bool((params or {}).get("secret")
                                   or (condition or {}).get("secret"))
            if template:
                t = eng.add_from_template(
                    template, params or {},
                    **({"name": name} if name else {}))
            else:
                if not (name and source and trigger_action):
                    return {"ok": False, "error":
                            "create needs template=... or "
                            "name+source+trigger_action"}
                t = eng.add(name, source, condition or {}, trigger_action,
                            action_params or {}, cooldown_s=cooldown_s)
            out: dict[str, Any] = {"ok": True,
                                   "trigger": public_trigger(t)}
            if t.source == "webhook":
                secret = t.condition.get("secret")
                if secret and not supplied_secret:
                    out["generated_secret"] = secret
                    out["note"] = ("webhook secret generated; shown "
                                   "once, masked everywhere else")
                elif not secret:
                    out["warning"] = ("OPEN webhook: anyone who can "
                                      "reach the endpoint can fire it")
            return out
        # everything below needs a trigger ref
        t = resolve_trigger_ref(eng, id)
        if act in ("show", "status"):
            status = eng.status(t.id)
            status["condition"] = public_trigger(t)["condition"]
            return {"ok": True, "trigger": status}
        if act == "remove":
            return {"ok": eng.remove(t.id), "id": t.id}
        if act == "enable":
            return {"ok": True,
                    "trigger": public_trigger(eng.set_enabled(t.id, True))}
        if act == "disable":
            return {"ok": True,
                    "trigger": public_trigger(eng.set_enabled(t.id, False))}
        if act == "run":
            result = eng.manual_fire(t.id)
            return {"ok": bool(result.get("fired")), "id": t.id,
                    "outcome": result.get("outcome"),
                    "error": result.get("error", ""),
                    "result": result.get("result")}
        if act == "history":
            return {"ok": True, "id": t.id,
                    "history": eng.history(t.id, limit=limit)}
        return {"ok": False, "error": f"unknown trigger action {act!r}; "
                "expected list|show|create|remove|enable|disable|run|"
                "history|status|templates|failures"}
    except TriggerError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        record_failure("triggers.tools.trigger", exc)
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    from ..core.policy import Capability

    context = getattr(registry, "context", None)

    @registry.register(
        "trigger",
        description=(
            "Event-condition-action automations (/trigger): when a "
            "source fires (schedule|file|price|message|webhook|"
            "entity_state|bus|url), do an action (notify|message|"
            "command|mission). action=list|show|create|remove|enable|"
            "disable|run|history|status|templates|failures. Create "
            "from a template (template='price_alert', params={...}) or "
            "directly (name+source+condition+trigger_action+"
            "action_params). Webhook secrets are masked; a generated "
            "one is returned once at creation."),
        capability=Capability.DB_WRITE,
        result_protocol="dict_ok",
        parameters={
            "action": "str — list|show|create|remove|enable|disable|run|history|status|templates|failures",
            "id": "str (optional) — trigger id or unique prefix/name",
            "name": "str (optional) — new trigger name",
            "source": "str (optional) — schedule|file|price|message|webhook|entity_state|bus|url",
            "condition": "dict (optional) — source condition",
            "trigger_action": "str (optional) — notify|message|command|mission",
            "action_params": "dict (optional) — action parameters",
            "template": "str (optional) — template name (see action=templates)",
            "params": "dict (optional) — template inputs",
            "cooldown_s": "float (optional) — min seconds between fires",
            "limit": "int (optional, 20) — history/failures rows; <=0 = all",
        },
    )
    def trigger(action: str = "list", *, id: str = "", name: str = "",
                source: str = "",
                condition: dict[str, Any] | None = None,
                trigger_action: str = "",
                action_params: dict[str, Any] | None = None,
                template: str = "",
                params: dict[str, Any] | None = None,
                cooldown_s: float = 0.0,
                limit: int = 20) -> dict[str, Any]:
        return trigger_dispatch(
            context, action, id=id, name=name, source=source,
            condition=condition, trigger_action=trigger_action,
            action_params=action_params, template=template,
            params=params, cooldown_s=cooldown_s, limit=limit)
