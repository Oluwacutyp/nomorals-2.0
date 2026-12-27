"""Decisions brain tool — the decision journal for Devon herself.

Census #20: ``nomorals/decisions`` had chat + CLI twins, but no
brain tool — Devon could render the journal, never log or resolve a
decision from her own tool loop. This registers the ``decisions``
tool over the same journal chat ``/decisions`` and ``nm decisions``
run. The what-if comparison runs through
``planning.counterfactual`` against the live world graph and never
writes.

Wave 224 parity composition: this tool delegates to the one
composed ``decisions_query`` (in :mod:`nomorals.decisions.query`,
so the endpoint, CLI and chat handler compose the same organ
without a second store), legacy shapes kept, garbage types and
irrelevant fields refused by name instead of coerced or silently
ignored.  Legacy string forms are parsed here, once: options
``"a; b"``, tags ``"a,b"``, success ``good``/``bad``.
"""

from __future__ import annotations

import os
from typing import Any

from ..core.policy import Capability
from ..decisions.query import (
    DECISIONS_QUERY_ACTIONS,
    decisions_is_write,
    decisions_query,
    format_decisions_query,
)

__all__ = ["DECISIONS_QUERY_ACTIONS", "decisions_is_write",
           "decisions_query", "decisions_tool",
           "format_decisions_query", "register", "ACTIONS"]

ACTIONS = DECISIONS_QUERY_ACTIONS + ("help",)
_FIELDS = {"home", "root", "decision", "chosen", "prediction",
           "predicted_outcome", "confidence", "options", "stakes",
           "context", "tags", "id", "decision_id", "outcome",
           "success", "note", "period", "tag", "text", "tail",
           "query", "q", "state", "limit", "offset"}


def _success_flag(raw: Any) -> bool | None:
    """Legacy good/bad words, or a real boolean; garbage refuses."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        text = raw.strip().lower()
        if text in ("good", "true", "yes", "success"):
            return True
        if text in ("bad", "false", "no", "failure"):
            return False
    raise ValueError("success must be good/bad or a boolean")


def _list_field(raw: Any, name: str, sep: str) -> list[str] | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        return [item.strip() for item in raw.split(sep)
                if item.strip()]
    if isinstance(raw, (list, tuple)) and all(
            isinstance(item, str) for item in raw):
        return list(raw)
    raise ValueError(f"{name} must be a list of strings")


def _int_field(raw: Any, name: str, default: int) -> int:
    if raw is None or raw == "":
        return default
    if isinstance(raw, bool):
        raise ValueError(f"{name} must be an integer")
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str) and raw.strip().lstrip("+-").isdigit():
        return int(raw.strip())
    raise ValueError(f"{name} must be an integer")


def decisions_tool(action: str = "status",
                   params: dict | None = None,
                   context: Any = None,
                   **kw: Any) -> dict[str, Any]:
    """Direct-callable handler (the registered tool wraps this).

    params: home/root (state location), decision, chosen,
    prediction, confidence (0..1 or percent), options (list or
    "a; b"), stakes, context, tags (list or "a,b"), id, outcome,
    success (good/bad), period (weekly/monthly), tag, query,
    state, text (rfc tail), limit/offset.
    """
    if params is not None and not isinstance(params, dict):
        return {"ok": False, "error_kind": "bad_input",
                "error": "params must be an object"}
    p = dict(params or {})
    for key, value in kw.items():
        if value is not None:
            if key in p and p[key] != value:
                return {"ok": False, "error_kind": "bad_input",
                        "error": f"{key} supplied twice, "
                                 "disagreeing"}
            p[key] = value
    unknown = sorted(set(p) - _FIELDS)
    if unknown:
        return {"ok": False, "error_kind": "bad_input",
                "error": "unknown field(s): " + ", ".join(unknown)}
    if action is not None and not isinstance(action, str):
        return {"ok": False, "error_kind": "bad_input",
                "error": "action must be a string"}
    action = str(action or "status").strip().lower() \
        .replace("-", "_")
    try:
        home = p.get("home")
        root = p.get("root")
        if home is not None and root is not None and home != root:
            raise ValueError("home and root disagree")
        home = home if home is not None else root
        if home is not None and (not isinstance(
                home, (str, os.PathLike)) or not str(home).strip()):
            raise ValueError("home must be a non-blank path")
        decision_id = p.get("decision_id")
        if p.get("id") is not None:
            if decision_id is not None and p["id"] != decision_id:
                raise ValueError("id and decision_id disagree")
            decision_id = p["id"]
        query = p.get("query")
        if p.get("q") is not None:
            if query is not None and p["q"] != query:
                raise ValueError("q and query disagree")
            query = p["q"]
        text = p.get("text")
        if p.get("tail") is not None:
            if text is not None and p["tail"] != text:
                raise ValueError("text and tail disagree")
            text = p["tail"]
        confidence = p.get("confidence")
        if isinstance(confidence, str) and confidence.strip():
            try:
                confidence = float(confidence.strip().rstrip("%"))
            except ValueError:
                raise ValueError(
                    "confidence must be a number 0..1 or a "
                    "percent") from None
        elif confidence == "":
            confidence = None
        out = decisions_query(
            action, query=query or "", tag=p.get("tag"),
            state=p.get("state"), decision_id=decision_id,
            decision=p.get("decision"), chosen=p.get("chosen"),
            prediction=p.get("prediction"),
            predicted_outcome=p.get("predicted_outcome"),
            decision_context=p.get("context"),
            stakes=p.get("stakes"),
            options=_list_field(p.get("options"), "options", ";"),
            tags=_list_field(p.get("tags"), "tags", ","),
            confidence=confidence, outcome=p.get("outcome"),
            success=_success_flag(p.get("success")),
            note=p.get("note"), period=p.get("period"),
            text=text,
            limit=_int_field(p.get("limit"), "limit", 1_000_000),
            offset=_int_field(p.get("offset"), "offset", 0),
            home=home, context=context)
    except ValueError as exc:
        return {"ok": False, "error_kind": "bad_input",
                "error": str(exc)}
    if not out.get("ok"):
        return {"ok": False, "action": out.get("action", action),
                "error": out.get("error") or "decisions failed",
                "error_kind": out.get("error_kind") or "upstream",
                "source": out.get("source"),
                "reply": out.get("reply")}
    # Legacy shapes for the original verbs.
    if action == "status":
        return {"ok": True, **out["status"],
                "reply": out["reply"], "source": out["source"]}
    if action in ("add", "record"):
        result: dict[str, Any] = {
            "ok": True, "decision": out["decision"],
            "reply": f"recorded: {out['decision']['id']}: "
                     f"{out['decision']['decision']}",
            "framed_reply": out["reply"], "source": out["source"]}
        if out.get("whatif"):
            result["whatif"] = out["whatif"]
        return result
    if action == "resolve":
        entry = out["decision"]
        outcome = (entry["history"][-1]["outcome"]
                   if entry.get("history") else "")
        return {"ok": True, "decision": entry,
                "reply": f"resolved: {entry['decision']} → "
                         f"{outcome or 'no outcome noted'}",
                "framed_reply": out["reply"],
                "calibration": out.get("calibration"),
                "source": out["source"]}
    return out


def register(registry: Any) -> None:
    """Attach the decisions tool to a registry (tools/show.py pattern)."""
    context = registry.context

    @registry.register(
        "decisions",
        description=(
            "The owner's decision journal: predictions recorded "
            "BEFORE outcomes, so judgement calibrates honestly. "
            "Actions: status (open/resolved + calibration "
            "sentence); home; actions; list (params.tag/state); "
            "search (params.query); add (params.decision, chosen, "
            "prediction, confidence 0..1 or percent, options list "
            "or 'a; b', stakes, context, tags — records the "
            "what-if comparison at record time); resolve "
            "(params.id, outcome, success good/bad); show "
            "(params.id, full detail); tags; review "
            "(params.period weekly/monthly); calibration (buckets "
            "+ over/under-confidence); whatif (params.id, or "
            "params.decision + params.options — read-only "
            "simulation against the live world graph); rfc "
            "(params.text — the RFC-0000 process verbs). No caps "
            "by default (NM_DECISIONS_MAX_LIST, 0=unlimited)."
        ),
        capability=Capability.FS_WRITE,
        parameters={
            "action": "str — " + " | ".join(ACTIONS),
            "decision": "str — the decision (add)",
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
            "query": "str — search text",
            "text": "str — rfc tail",
            "home": "str — home dir (state location override)",
            "limit": "int — page size",
            "offset": "int — page offset",
        },
    )
    def decisions(action: Any = 'status', decision: Any = None, chosen: Any = None,
            prediction: Any = None, confidence: Any = None, options: Any = None,
            stakes: Any = None, context: Any = None, tags: Any = None, id: Any = None,
            outcome: Any = None, success: Any = None, note: Any = None,
            period: Any = None, tag: Any = None, query: Any = None, text: Any = None,
            home: Any = None, limit: Any = None, offset: Any = None) -> dict[str, Any]:
        _params = {k: v for k, v in {"decision": decision, "chosen": chosen, "prediction": prediction, "confidence": confidence, "options": options, "stakes": stakes, "context": context, "tags": tags, "id": id, "outcome": outcome, "success": success, "note": note, "period": period, "tag": tag, "query": query, "text": text, "home": home, "limit": limit, "offset": offset}.items()
                   if v is not None}
        return decisions_tool(action, _params, registry.context)
