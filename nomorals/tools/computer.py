"""The ``computer`` tool: Devon's own desktop, brain-callable.

Actions: status | open | close | sessions | perceive | act | run |
takeover | handback | stop | resume, plus the department
corporation surface: health | metrics | learning | targets | qa |
capabilities | specialists | doctor | demo | speed-proof | fairness
(nomorals.computer.department).

The tool is a thin face on nomorals/computer: persistent desktop
sessions on the host she runs on, driven through her own bridge
(raw X11 on Linux, raw Win32 on Windows — no third-party
automation). ``act`` performs ONE gated action; ``run`` hands the
desktop to the brain for a goal under the verified control loop.
The personal-surface gate binds here exactly as in chat: a sticky
owner stop, an owner takeover, or a degraded brain (this context's
model power not fully healthy) makes acting refuse — watching
(perceive/status) always works. Wave 288: parity verbs / parity
fields delegate to nomorals.computer.query (redacted, scoped);
legacy verbs with legacy fields keep their exact shapes.
"""

from __future__ import annotations

import json
from typing import Any


def _service(registry: Any) -> Any:
    from ..computer.service import default_service

    context = getattr(registry, "context", None)
    return default_service(context=context)


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "computer",
        description=(
            "Devon's own computer: a persistent desktop on the host "
            "she runs on, driven end-to-end (screenshot, windows, "
            "mouse, keyboard, app launch/focus). Sessions survive "
            "between tasks. Actions: status (availability + "
            "sessions + gate), open (new session), close, sessions, "
            "perceive (screenshot + window list + pointer — always "
            "allowed), act (ONE action: kind click|move|drag|scroll|"
            "key|type|launch|focus|close_window|kill with args), "
            "run (the brain drives toward a goal under the verified "
            "control loop), takeover/handback (owner control), "
            "stop/resume (the owner's sticky stop). Acting is "
            "refused while the owner has stopped or taken over the "
            "desktop, or while the model power in this context is "
            "degraded — observe-only then."
        ),
        capability=Capability.EXEC_SHELL,
        parameters={
            "action": "str — status|open|close|sessions|perceive|act|run|takeover|handback|stop|resume|health|metrics|learning|targets|qa|capabilities|specialists|doctor|demo|speed-proof|fairness|home|actions|help|catalog|department|store|sizing|pipeline|protocol|action_kinds|availability|journal|failures|windows|outcome_record|proof|command|dispatch (parity fields limit/offset/contains/tenant_id/owner_id/home delegate to the redacted query)",
            "session": "str — session id (default: latest open session)",
            "kind": "str — for act: click|move|drag|scroll|key|type|launch|focus|close_window|kill",
            "args": "str — for act: JSON object of action args, e.g. {\"x\": 100, \"y\": 50} or {\"text\": \"hello\"} or {\"keys\": \"ctrl+l\"} or {\"argv\": [\"xterm\"]}",
            "goal": "str — for run: what the desktop should achieve",
            "mission": "str — for open: the owning mission label",
            "max_steps": "int — for run: step budget (default 25)",
        },
    )
    def computer(action: str = "status", session: str = "",
                 kind: str = "", args: Any = "", goal: str = "",
                 mission: str = "", max_steps: int = 25,
                 **extra: Any) -> dict[str, Any]:
        if not isinstance(action, str):
            return {"ok": False, "error_kind": "bad_input",
                    "error": "action must be a string"}
        for label, val in (("session", session), ("kind", kind),
                           ("goal", goal), ("mission", mission)):
            if not isinstance(val, str):
                return {"ok": False, "error_kind": "bad_input",
                        "error": f"{label} must be a string"}
        if isinstance(max_steps, bool) or not isinstance(
                max_steps, int) or max_steps < 0:
            return {"ok": False, "error_kind": "bad_input",
                    "error": "max_steps must be a whole number "
                             ">= 0 (0 = no steps)"}
        verb = (action or "status").strip().lower()
        parity_fields = {
            "text", "contains", "query", "name", "detail",
            "profile_kind", "state", "mode", "event", "site",
            "success", "latency_ms", "workers", "items", "home",
            "tenant_id", "owner_id", "actor_id", "limit",
            "offset"}
        legacy = {
            "status", "open", "close", "sessions", "perceive",
            "act", "run", "takeover", "handback", "stop",
            "resume", "health", "metrics", "learning", "targets",
            "qa", "capabilities", "specialists", "doctor", "demo",
            "speed-proof", "fairness"}
        if verb not in legacy or parity_fields & set(extra) \
                or isinstance(args, dict):
            from ..computer.query import (
                COMPUTER_QUERY_ACTIONS, computer_query)
            act = verb.replace("-", "_")
            act = {"demo": "proof", "fairness": "speed_proof",
                   "speed_proof": "speed_proof"}.get(act, act)
            if act not in COMPUTER_QUERY_ACTIONS:
                return {"ok": False,
                        "error": "unknown computer action",
                        "actions": sorted(legacy)
                        + list(COMPUTER_QUERY_ACTIONS)}
            fields = dict(extra)
            fields.setdefault("tenant_id", "local-tool")
            fields.setdefault("owner_id", "owner")
            if session:
                fields.setdefault("session", session)
            if kind:
                fields.setdefault("kind", kind)
            if goal:
                fields.setdefault("goal", goal)
            if mission:
                fields.setdefault("mission", mission)
            if act == "run":
                fields.setdefault("max_steps", max_steps)
            if args:
                if isinstance(args, dict):
                    fields.setdefault("args", args)
                elif isinstance(args, str):
                    try:
                        fields.setdefault("args", json.loads(args))
                    except ValueError:
                        return {"ok": False,
                                "error": "args is not valid JSON"}
                else:
                    return {"ok": False, "error_kind": "bad_input",
                            "error": "args must be a JSON object"}
            return computer_query(
                act, context=getattr(registry, "context", None),
                **fields)
        if extra:
            return {"ok": False, "error_kind": "bad_input",
                    "error": "unknown field(s): "
                             + ", ".join(sorted(extra))}
        if verb in ("health", "metrics", "learning", "targets", "qa",
                    "capabilities", "specialists", "doctor", "demo",
                    "speed-proof", "fairness"):
            from ..computer.department import run_computer_department
            return run_computer_department(verb)
        svc = _service(registry)
        if verb == "status":
            return {"ok": True, "text": svc.status_text(),
                    **svc.status()}
        if verb == "sessions":
            rows = [rec.describe() for rec in svc.manager.sessions()]
            return {"ok": True, "sessions": rows}
        if verb == "open":
            return svc.open(mission=mission)
        if verb == "close":
            return svc.close(session)
        if verb == "perceive":
            return svc.perceive(session)
        if verb == "act":
            parsed: dict[str, Any] = {}
            if args:
                if not isinstance(args, str):
                    return {"ok": False,
                            "error": "args must be a JSON object"}
                try:
                    decoded = json.loads(args)
                except ValueError as exc:
                    return {"ok": False,
                            "error": f"args is not valid JSON: {exc}"}
                if not isinstance(decoded, dict):
                    return {"ok": False,
                            "error": "args must be a JSON object"}
                parsed = decoded
            if not kind:
                return {"ok": False,
                        "error": "act needs a kind (click|type|key|...)"}
            return svc.act(kind, parsed, session)
        if verb == "run":
            if not goal:
                return {"ok": False, "error": "run needs a goal"}
            return svc.run(goal, session, max_steps=max_steps)
        if verb == "takeover":
            return svc.takeover(session, by="owner via tool")
        if verb == "handback":
            return svc.handback(session)
        if verb == "stop":
            return svc.stop(session)
        if verb == "resume":
            return svc.resume(session)
        return {"ok": False, "error": "unknown computer action"}
