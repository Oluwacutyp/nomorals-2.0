"""Decisions brain tool — the decision journal for Devon herself.

Census #20: ``nomorals/decisions`` had chat + CLI twins, but no
brain tool — Devon could render the journal, never log or resolve a
decision from her own tool loop. This registers the ``decisions``
tool delegating :class:`~nomorals.decisions.service.DecisionService`
(the same service chat ``/decisions`` and ``nm decisions`` run),
over the same journal. The what-if comparison runs through
``planning.counterfactual`` against the live world graph and never
writes.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..decisions.service import DecisionService, handle_decisions_command

__all__ = ["register", "decisions_tool", "ACTIONS"]

ACTIONS = ("status", "list", "add", "resolve", "show", "review",
           "calibration", "whatif", "rfc", "help")


def _home_of(context: Any, params: dict) -> Path | None:
    if params.get("home"):
        return Path(str(params["home"]))
    if params.get("root"):
        return Path(str(params["root"]))
    settings = getattr(context, "settings", None) if context else None
    home = None
    if settings is not None:
        home = getattr(settings, "home_path", None) or \
            getattr(settings, "home", None)
    if home:
        return Path(str(home))
    # Slice 196: was ``NOMORALS_HOME`` only — NM_HOME was never
    # consulted, so the tool raised "needs a home" with NM_HOME set.
    # Legacy name still wins when set (matching health/form.py); NM_HOME
    # is the fallback. Neither set still returns None (the tool raises).
    env = os.environ.get("NOMORALS_HOME") or os.environ.get("NM_HOME")
    return Path(env) if env else None


def _service(params: dict, context: Any = None) -> DecisionService:
    home = _home_of(context, params)
    if home is None:
        raise ValueError(
            "decisions tool needs a home: pass params.home or run "
            "with a registry context carrying settings.home_path")
    return DecisionService(home=home)


def _success_flag(raw: Any) -> bool | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    if text in ("good", "true", "yes", "1", "success"):
        return True
    if text in ("bad", "false", "no", "0", "failure"):
        return False
    return None


def decisions_tool(action: str = "status",
                   params: dict | None = None,
                   context: Any = None,
                   **kw: Any) -> dict[str, Any]:
    """Direct-callable handler (the registered tool wraps this).

    params: home/root (state location), decision, chosen, prediction,
    confidence (0..1 or percent), options (list or "a; b"), stakes,
    context, tags, id, outcome, success (good/bad), period
    (weekly/monthly), text (rfc tail).
    """
    p = dict(params or {})
    p.update({k: v for k, v in kw.items() if v not in (None, "")})
    action = (action or "status").strip().lower()
    if action not in ACTIONS:
        raise ValueError(f"unknown decisions action {action!r}; "
                         f"use one of {', '.join(ACTIONS)}")
    svc = _service(p, context)
    if action == "status":
        return {"ok": True, **svc.status()}
    if action in ("list", "review", "calibration", "show", "whatif"):
        tail = action
        if action == "list" and p.get("tag"):
            tail = f"list {p['tag']}"
        if action == "review" and p.get("period"):
            tail = f"review {p['period']}"
        if action == "show":
            ref = str(p.get("id") or "")
            if not ref:
                raise ValueError("show needs params.id")
            tail = f"show {ref}"
        if action == "whatif":
            ref = str(p.get("id") or "")
            if ref:
                tail = f"whatif {ref}"
            elif p.get("decision") and p.get("options"):
                opts = p["options"]
                if isinstance(opts, str):
                    opts = [o.strip() for o in opts.split(";") if o.strip()]
                return {"ok": True,
                        **svc.whatif(str(p["decision"]), list(opts))}
            else:
                raise ValueError(
                    "whatif needs params.id or params.decision + "
                    "params.options")
        return {"ok": True, "reply": handle_decisions_command(tail, svc)}
    if action == "add":
        decision = str(p.get("decision") or p.get("text") or "").strip()
        if not decision:
            raise ValueError("add needs params.decision")
        options = p.get("options") or []
        if isinstance(options, str):
            options = [o.strip() for o in options.split(";") if o.strip()]
        confidence = p.get("confidence")
        if confidence is not None and confidence != "":
            try:
                confidence = float(confidence)
            except (TypeError, ValueError):
                raise ValueError(
                    "confidence must be a number 0..1 or a percent")
            if confidence > 1.0:
                confidence = confidence / 100.0
        else:
            confidence = None
        tags = p.get("tags") or []
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]
        d = svc.record(decision=decision,
                       chosen=str(p.get("chosen") or ""),
                       prediction=str(p.get("prediction") or ""),
                       confidence=confidence, options=list(options),
                       context=str(p.get("context") or ""),
                       stakes=str(p.get("stakes") or ""),
                       tags=list(tags))
        out: dict[str, Any] = {"ok": True, "decision": d.to_dict(),
                               "reply": f"recorded: {d.id}: {d.decision}"}
        if options:
            out["whatif"] = svc.whatif_block(d.decision, list(options))
        return out
    if action == "resolve":
        ref = str(p.get("id") or "")
        if not ref:
            raise ValueError("resolve needs params.id")
        outcome = str(p.get("outcome") or p.get("text") or "")
        d = svc.resolve(ref, outcome=outcome,
                        success=_success_flag(p.get("success")),
                        note=str(p.get("note") or ""))
        return {"ok": True, "decision": d.to_dict(),
                "reply": f"resolved: {d.decision} → "
                         f"{d.outcome or 'no outcome noted'}",
                "calibration": svc.journal.calibration_sentence()}
    if action == "rfc":
        tail = str(p.get("text") or p.get("tail") or "")
        return {"ok": True,
                "reply": handle_decisions_command(f"rfc {tail}".strip(), svc)}
    return {"ok": True, "reply": handle_decisions_command("help", svc)}


def register(registry: Any) -> None:
    """Attach the decisions tool to a registry (tools/show.py pattern)."""
    context = registry.context

    @registry.register(
        "decisions",
        description=(
            "The owner's decision journal: predictions recorded "
            "BEFORE outcomes, so judgement calibrates honestly. "
            "Actions: status (open/resolved + calibration sentence); "
            "list (params.tag); add (params.decision, chosen, "
            "prediction, confidence 0..1 or percent, options list or "
            "'a; b', stakes, context, tags — records the what-if "
            "comparison at record time); resolve (params.id, outcome, "
            "success good/bad); show (params.id, full detail); review "
            "(params.period weekly/monthly); calibration (buckets + "
            "over/under-confidence); whatif (params.id, or "
            "params.decision + params.options — read-only simulation "
            "against the live world graph); rfc (params.text — the "
            "RFC-0000 process verbs). No caps by default "
            "(NM_DECISIONS_MAX_LIST, 0=unlimited)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — " + " | ".join(ACTIONS),
            "decision": "str — the decision (add) ",
            "chosen": "str — what was chosen",
            "prediction": "str — what was predicted to happen",
            "confidence": "number — 0..1 or percent",
            "options": "list|str — options, list or 'a; b'",
            "stakes": "str — free text stakes",
            "context": "str — decision context",
            "tags": "list|str — tags",
            "id": "str — decision id or unique prefix",
            "outcome": "str — what actually happened",
            "success": "str — good/bad",
            "note": "str — resolution note",
            "period": "str — weekly/monthly",
            "tag": "str — list filter tag",
            "text": "str — rfc tail",
            "home": "str — home dir (state location override)",
        },
    )
    def decisions(action: str = "status",
                  params: dict | None = None,
                  **kw: Any) -> dict[str, Any]:
        return decisions_tool(action, params, context, **kw)
