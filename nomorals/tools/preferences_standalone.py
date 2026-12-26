"""Preferences brain tool: the ``preferences`` surface over the organ.

Devon's learned cross-domain taste (music / media / search / books /
food / travel / games / news): teach it with like/dislike/record,
inspect it with status/list/show/signals, rank supplied candidates
with it, pull owner feedback from the representation ledger with
learn, erase one domain with clear.  The same weights are read back
by music version choice and federated search ranking
(``NM_PREFS_READER_MODE=boost|filter|off``), so what Devon learns
here visibly moves real rankings.

Wave 229: every verb delegates to the one composed
``preferences_query`` over the same store the chat ``/prefs`` board
and the ``nm prefs`` CLI use; legacy result shapes are rebuilt at
this surface.  Garbage types refuse by name (a non-string action,
an approve of ``"false"``, a non-integer limit) instead of crashing
or silently defaulting.
"""

from __future__ import annotations

import json
from typing import Any

_ACTIONS = ("status", "home", "actions", "list", "search", "show",
            "weights", "signals", "adapters", "capabilities",
            "config", "health", "metrics", "learning",
            "department", "qa", "doctor", "like", "dislike",
            "record", "rank", "reader_rank", "score", "learn",
            "clear", "batch_record", "batch_rank")


def _parse_item(pairs: str, item_json: str) -> dict[str, Any] | None:
    if not isinstance(pairs, str) or not isinstance(item_json, str):
        return None
    if item_json.strip():
        try:
            parsed = json.loads(item_json)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None
    if pairs.strip():
        from ..preferences.service import parse_pairs

        fields = [f.strip() for f in pairs.replace("|", ",").split(",")
                  if f.strip()]
        return parse_pairs(fields)
    return None


def _parse_json_list(text: Any, label: str):
    """(rows, error) — a JSON list of objects, never a bare string
    char-split into fake rows."""
    if isinstance(text, (list, tuple)):
        rows = list(text)
    elif isinstance(text, str):
        try:
            rows = json.loads(text or "[]")
        except ValueError:
            return None, f"{label} must be a JSON list"
    else:
        return None, f"{label} must be a JSON list"
    if not isinstance(rows, list) or any(
            not isinstance(r, dict) for r in rows):
        return None, f"{label} must be a JSON list of objects"
    return rows, None


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "preferences",
        description=(
            "Devon's learned cross-domain taste (music/media/search/"
            "books/food/travel/games/news). action='status'|'list' "
            "shows what is learned; 'show' one domain's weights; "
            "'search'/'weights'/'signals' page the learned rows; "
            "'like'/'dislike'/'record' teach it (domain + pairs like "
            "'genre:afrobeats,era:2010s' or item_json; record takes "
            "approve=true/false and a source); 'rank' orders supplied "
            "candidates_json by learned taste, 'reader_rank'/'score' "
            "apply the reader hook (mode/weight); 'learn' pulls owner "
            "feedback from the representation ledger (or entries_json); "
            "'clear' erases one domain; 'batch_record'/'batch_rank' "
            "take batch_json; 'adapters'/'capabilities'/'config'/"
            "'health'/'metrics'/'learning'/'department'/'qa'/"
            "'doctor' are department reads. person_id scopes taste "
            "per person. Learned weights are read back by music "
            "version choice and federated search ranking "
            "(NM_PREFS_READER_MODE=boost|filter|off)."
        ),
        capability=Capability.MEM_WRITE,
        result_protocol="dict_ok",
    )
    def preferences(action: str = "status", *, domain: str = "",
                    pairs: str = "", item_json: str = "",
                    candidates_json: str = "",
                    entries_json: str = "", batch_json: str = "",
                    query: str = "", axis: str = "",
                    approve: bool = True, source: str = "brain",
                    mode: str = "", weight: Any = None,
                    confirm: bool = True,
                    person_id: str = "",
                    limit: int = 0) -> dict[str, Any]:
        from ..preferences import config
        from ..preferences.query import preferences_query

        if action is not None and not isinstance(action, str):
            return {"ok": False, "error": "action must be a string"}
        verb = (action or "status").strip().lower() \
            .replace("-", "_")
        if verb not in _ACTIONS:
            return {"ok": False,
                    "error": "unknown preferences action — "
                             + "|".join(_ACTIONS)}
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 0:
            return {"ok": False,
                    "error": "limit must be an integer >= 0 "
                             "(0 = configured/unlimited)"}
        if not isinstance(domain, str) \
                or not isinstance(person_id, str):
            return {"ok": False,
                    "error": "domain and person_id must be strings"}
        context = getattr(registry, "context", None)
        fields: dict[str, Any] = {
            "context": context,
            "limit": limit if limit > 0 else 1_000_000,
        }
        if person_id.strip():
            fields["person_id"] = person_id.strip()
        if verb in ("actions", "search", "list", "adapters",
                    "capabilities"):
            fields["query"] = query
        if verb in ("show", "weights", "signals", "like",
                    "dislike", "record", "rank", "reader_rank",
                    "score", "clear") and domain.strip():
            fields["domain"] = domain
        if verb in ("weights", "search") and axis.strip():
            fields["axis"] = axis
        if verb in ("like", "dislike", "record", "score"):
            item = _parse_item(pairs, item_json)
            if item is None:
                return {"ok": False,
                        "error": "give pairs='axis:value,...' or "
                                 "item_json='{...}'"}
            fields["item"] = item
        if verb == "record":
            if not isinstance(approve, bool):
                return {"ok": False,
                        "error": "approve must be a boolean"}
            fields["approve"] = approve
        if verb in ("like", "dislike", "record"):
            fields["source"] = source
        if verb in ("rank", "reader_rank"):
            candidates, error = _parse_json_list(
                candidates_json, "candidates_json")
            if error:
                return {"ok": False, "error": error}
            fields["candidates"] = candidates
        if verb in ("reader_rank", "score"):
            if mode.strip():
                fields["mode"] = mode
            if weight is not None:
                fields["weight"] = weight
        if verb == "learn" and entries_json.strip():
            entries, error = _parse_json_list(
                entries_json, "entries_json")
            if error:
                return {"ok": False, "error": error}
            fields["entries"] = entries
        if verb in ("batch_record", "batch_rank"):
            batch, error = _parse_json_list(batch_json, "batch_json")
            if error:
                return {"ok": False, "error": error}
            fields["batch"] = batch
            if verb == "batch_record":
                fields["source"] = source
        if verb == "clear":
            if not isinstance(confirm, bool):
                return {"ok": False,
                        "error": "confirm must be a boolean"}
            # Legacy brain verb is the owner's explicit erase
            # intent; confirm=false is honoured as a refusal.
            fields["confirm"] = confirm
        out = preferences_query(verb, **fields)
        if not out.get("ok"):
            return {"ok": False,
                    "error": out.get("error")
                    or "preferences failed",
                    "error_kind": out.get("error_kind")}
        if verb == "status":
            return {"ok": True, "store": out.get("store"),
                    "learned_weights": out["learned_weights"],
                    "signals": out["signals_total"],
                    "reader_mode": out["reader_mode"],
                    "reader_weight": out["reader_weight"],
                    "approve_weight": out["approve_weight"],
                    "disapprove_weight": out["disapprove_weight"],
                    "adapters": out["adapters"],
                    "domains": out["domains"],
                    "text": out["text"],
                    "buttons": out["buttons"],
                    "ready": out["ready"]}
        if verb == "list":
            return {"ok": True, "domains": out["domains"],
                    "text": out["text"],
                    "buttons": out["buttons"],
                    "count": out["count"], "total": out["total"],
                    "has_more": out["has_more"]}
        if verb == "show":
            return {"ok": True, "domain": out["domain"],
                    "axes": out["axes"],
                    "description": out["description"],
                    "learned_weights": out["learned_weights"],
                    "signals": out["signals_total"],
                    "weights": out["weights"],
                    "text": out["text"],
                    "buttons": out["buttons"]}
        if verb in ("like", "dislike", "record"):
            return {"ok": True, "recorded": out["recorded"],
                    "domain": out["domain"],
                    "approve": out["approve"],
                    "delta": out["delta"],
                    "updates": out["updates"],
                    "text": out["text"],
                    "buttons": out["buttons"]}
        if verb == "rank":
            ranked = out["ranked"]
            if limit == 0 and config.rank_limit() > 0:
                ranked = ranked[:config.rank_limit()]
            return {"ok": True, "domain": out["domain"],
                    "ranked": ranked, "total": out["total"],
                    "text": out["text"],
                    "buttons": out["buttons"]}
        if verb == "signals":
            rows = out["signals"]
            if limit > 0:
                rows = rows[-limit:]
            elif config.signals_limit() > 0:
                rows = rows[-config.signals_limit():]
            return {"ok": True, "domain": out["domain"],
                    "signals": rows, "total": out["total"]}
        if verb == "learn":
            return {"ok": True, "recorded": out["recorded"],
                    "skipped": out["skipped"],
                    "text": out["text"],
                    "buttons": out["buttons"]}
        if verb == "clear":
            return {"ok": True, "domain": out["domain"],
                    "removed": out["removed"],
                    "text": out["text"],
                    "buttons": out["buttons"]}
        return out
