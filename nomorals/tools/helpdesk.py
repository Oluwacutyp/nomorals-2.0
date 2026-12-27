"""Brain help tools: ``help`` and ``tools_list``.

The registry's ranked listing has always promised these two core
tools (``core = {"memory_recall", "help", "tools_list"}``) — they
did not exist, so the promise was dead. Now they do:

* ``help(query)`` — search the chat command catalog by intent
  (the helpdesk ranking) and answer with copyable commands, so
  Devon cites a real ``/command`` instead of inventing one.
* ``tools_list(query)`` — browse this registry's own tools,
  ranked by the same token relevance the listing uses.

Both are read-only and capability ``none``: knowing what exists
must never need a grant.
"""

from __future__ import annotations

from typing import Any

__all__ = ["register"]


def register(registry: Any) -> None:
    @registry.register(
        "help",
        description=(
            "Find the chat command for something the user wants "
            "to do, by intent ('save a song to my list', 'remind "
            "me tomorrow', 'ban someone'). Returns ranked "
            "commands with copyable examples — cite the command "
            "exactly as returned, in backticks, one per span. "
            "Use before answering any 'how do I…' about Devon "
            "itself; never invent a command name."),
        capability="none",
        annotations={"read_only": True, "idempotent": True},
        kind="io",
        needs_brain=False,
        cancellation="cooperative",
        lease_needs=(),
        examples=["help(query='save a song to my list')",
                  "help(query='how do i download a video')"],
    )
    def help(query: str = "", *, public_only: bool = False,
             limit: int = 5) -> dict[str, Any]:
        from ..social.chat.helpdesk import answer_how
        result = answer_how(str(query or ""),
                            public_only=bool(public_only),
                            limit=int(limit) if limit else None)
        return {"ok": result["ok"], **result}

    @registry.register(
        "tools_list",
        description=(
            "Browse the brain's own tool catalog, optionally "
            "filtered/ranked by a query ('send a message', "
            "'download'). Returns tool names with one-line "
            "descriptions. Use when the ranked listing does not "
            "show a tool for the task at hand."),
        capability="none",
        annotations={"read_only": True, "idempotent": True},
        kind="io",
        needs_brain=False,
        cancellation="cooperative",
        lease_needs=(),
        examples=["tools_list(query='download video')",
                  "tools_list()"],
    )
    def tools_list(query: str = "", *, limit: int = 40,
                   ) -> dict[str, Any]:
        schemas = registry.schemas()
        q = str(query or "").strip().lower()
        rows = []
        for schema in schemas:
            name = str(schema.get("name", ""))
            desc = str(schema.get("description", "") or "")
            score = 0.0
            if q:
                for tok in q.replace("_", " ").split():
                    if tok in name.replace("_", " ").split():
                        score += 3.0
                    elif tok in name:
                        score += 1.5
                    if tok in desc.lower():
                        score += 1.0
                if score <= 0:
                    continue
            rows.append((score, name, desc))
        rows.sort(key=lambda r: (-r[0], r[1]))
        total = len(rows)
        if limit:
            rows = rows[: int(limit)]
        return {
            "ok": True, "query": q, "total": total,
            "tools": [{"name": name, "description": desc}
                      for _score, name, desc in rows],
            "text": "\n".join(f"- {name}: {desc}"
                              for _score, name, desc in rows),
        }

# --- Wave 139: composed parity query ---
HELPDESK_QUERY_ACTIONS = (
    "status", "home", "groups", "catalogue", "search", "how",
    "command", "related", "suggest", "gaps", "gap_summary",
    "recent", "frequent", "config", "accuracy")
_HQ_SOURCE = ("live command catalog (control tables via helpdesk "
              "organ); commands cited exactly, never invented")
_HQ_PLATFORMS = ("", "telegram", "tg", "whatsapp", "wa")


def _hq_err(msg, kind="bad_input", action=""):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _HQ_SOURCE}


def _hq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def helpdesk_query(action="status", *, query="", kind="",
                   group="", chat_key="", public_only=False,
                   platform="", home=None, context=None,
                   limit=20, offset=0):
    """Composed surface over the helpdesk organ exactly
    (command_docs/search_commands/answer_how/doc_for/suggest_for/
    suggest_unknown/HelpLedger/accuracy_probe); validation before
    any catalog/ledger touch, no second catalog or store, read-only
    (knowing what exists never needs a grant)."""
    from ..social.chat.helpdesk import (
        HelpLedger,
        accuracy_probe,
        answer_how,
        command_docs,
        default_ledger,
        doc_for,
        help_config,
        search_commands,
        suggest_for,
        suggest_unknown,
    )
    action = str(action or "status").strip().lower()
    if action not in HELPDESK_QUERY_ACTIONS:
        return _hq_err(f"unknown helpdesk action {action!r} — one of "
                       f"{', '.join(HELPDESK_QUERY_ACTIONS)}",
                       action=action)
    for n, v in (("limit", limit), ("offset", offset)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _hq_err(f"{n} must be an integer", action=action)
    if limit < 1 or offset < 0:
        return _hq_err("limit must be >= 1 and offset >= 0",
                       action=action)
    for n, v in (("query", query), ("kind", kind), ("group", group),
                 ("chat_key", chat_key), ("platform", platform)):
        if v is not None and not isinstance(v, str):
            return _hq_err(f"{n} must be a string", action=action)
    if not isinstance(public_only, bool):
        return _hq_err("public_only must be a boolean", action=action)
    query = (query or "").strip()
    kind = (kind or "").strip().lstrip("/").lower()
    group = (group or "").strip()
    chat_key = (chat_key or "").strip()
    platform = (platform or "").strip().lower()
    if platform not in _HQ_PLATFORMS:
        return _hq_err(f"platform must be one of "
                       f"{', '.join(p for p in _HQ_PLATFORMS if p)}",
                       action=action)
    if action in ("search", "how") and not query:
        return _hq_err(f"{action} needs a query", action=action)
    if action in ("command", "related") and not kind:
        return _hq_err(f"{action} needs a kind", action=action)
    if action == "suggest" and not (kind or query):
        return _hq_err("suggest needs a kind (the typed command)",
                       action=action)
    if action in ("recent", "frequent") and not chat_key:
        return _hq_err(f"{action} needs a chat_key", action=action)
    base = {"ok": True, "action": action,
            "actions": list(HELPDESK_QUERY_ACTIONS),
            "source": _HQ_SOURCE, "public_only": public_only,
            "platform": platform}
    try:
        if action in ("status", "home"):
            docs = command_docs()
            groups = sorted({d.group for d in docs if d.group})
            return {**base, "commands": len(docs),
                    "public": sum(1 for d in docs if d.public),
                    "groups": groups, "config": help_config(),
                    "note": "ask how (query='download a video') or "
                            "browse catalogue/groups; every command "
                            "cited is real"}
        if action == "config":
            return {**base, "config": help_config()}
        if action == "groups":
            counts: dict[str, int] = {}
            for d in command_docs():
                if public_only and not d.public:
                    continue
                if d.group:
                    counts[d.group] = counts.get(d.group, 0) + 1
            rows = [{"group": g, "commands": counts[g]}
                    for g in sorted(counts)]
            page, meta = _hq_page(rows, limit, offset)
            return {**base, "groups": page, **meta}
        if action == "catalogue":
            docs = [d for d in command_docs()
                    if (not public_only or d.public)
                    and (not group or d.group == group)]
            if group and not docs:
                return _hq_err(f"no commands in group {group!r}",
                               kind="not_found", action=action)
            rows = [d.to_dict() for d in docs]
            page, meta = _hq_page(rows, limit, offset)
            return {**base, "commands": page, **meta}
        if action == "search":
            hits = search_commands(query, public_only=public_only,
                                   platform=platform, limit=None)
            rows = [h.to_dict() for h in hits]
            page, meta = _hq_page(rows, limit, offset)
            return {**base, "query": query, "hits": page, **meta}
        if action == "how":
            out = answer_how(query, public_only=public_only,
                             platform=platform,
                             limit=offset + limit)
            if not out.get("ok"):
                return {**_hq_err(str(out.get("text") or
                                      "no command matches"),
                                  kind="not_found", action=action),
                        "query": query, "best": None,
                        "alternatives": []}
            alts = out["alternatives"][max(0, offset - 1):] \
                if offset else out["alternatives"]
            return {**base, "query": query, "best": out["best"],
                    "alternatives": alts[:limit],
                    "confidence": out["confidence"],
                    "text": out["text"]}
        if action == "command":
            doc = doc_for(kind)
            if doc is None or (public_only and not doc.public):
                return _hq_err(f"no command /{kind}",
                               kind="not_found", action=action)
            return {**base, "command": doc.to_dict(),
                    "related": [d.to_dict() for d in suggest_for(
                        kind, public_only=public_only,
                        platform=platform, limit=4)]}
        if action == "related":
            if doc_for(kind) is None:
                return _hq_err(f"no command /{kind}",
                               kind="not_found", action=action)
            rows = [d.to_dict() for d in suggest_for(
                kind, public_only=public_only, platform=platform,
                limit=None)]
            page, meta = _hq_page(rows, limit, offset)
            return {**base, "kind": kind, "related": page, **meta}
        if action == "suggest":
            typed = kind or query
            hits = suggest_unknown(typed, public_only=public_only,
                                   platform=platform, limit=None)
            rows = [h.to_dict() for h in hits]
            page, meta = _hq_page(rows, limit, offset)
            return {**base, "typed": typed, "hits": page, **meta}
        if action == "accuracy":
            out = accuracy_probe(public_only=public_only)
            page, meta = _hq_page(out.pop("rows"), limit, offset)
            return {**base, **out, "rows": page, **meta}
        # Ledger reads: same helpdesk.json the chat organ writes.
        if home:
            from pathlib import Path
            ledger = HelpLedger(path=Path(str(home)) / "helpdesk.json")
        elif context is not None and getattr(
                getattr(context, "settings", None), "home", None):
            from pathlib import Path
            ledger = HelpLedger(path=Path(str(
                context.settings.home)) / "helpdesk.json")
        else:
            ledger = default_ledger()
        if action == "gaps":
            rows = ledger.gaps(limit=None)
            page, meta = _hq_page(rows, limit, offset)
            return {**base, "gaps": page, **meta}
        if action == "gap_summary":
            rows = [{"query": q, "count": c}
                    for q, c in ledger.gap_summary(limit=None)]
            page, meta = _hq_page(rows, limit, offset)
            return {**base, "gap_summary": page, **meta}
        if action == "recent":
            rows = [{"kind": k, "command": f"/{k}"}
                    for k in ledger.recent(chat_key, limit=None)]
            page, meta = _hq_page(rows, limit, offset)
            return {**base, "chat_key": chat_key,
                    "recent": page, **meta}
        rows = [{"kind": k, "command": f"/{k}", "count": c}
                for k, c in ledger.frequent(chat_key, limit=None)]
        page, meta = _hq_page(rows, limit, offset)
        return {**base, "chat_key": chat_key,
                "frequent": page, **meta}
    except Exception as exc:  # noqa: BLE001 - honest upstream
        return _hq_err(f"{type(exc).__name__}: {exc}",
                       kind="upstream", action=action)


def format_helpdesk_query(out):
    if not out.get("ok"):
        return f"Help: {out.get('error', 'failed')}"
    a = out.get("action")
    if a in ("status", "home"):
        return (f"Devon has {out['commands']} commands "
                f"({out['public']} public) in "
                f"{len(out['groups'])} groups — ask how, e.g. "
                f"'how do I download a video?'")
    if a == "config":
        return "\n".join(f"{k}: {v}"
                         for k, v in out["config"].items())
    if a == "groups":
        return "\n".join(f"{r['group']}: {r['commands']} commands"
                         for r in out["groups"]) or "No groups."
    if a == "catalogue":
        return "\n".join(f"{r['command']} — {r['oneliner']}"
                         for r in out["commands"]) or "No commands."
    if a in ("search", "suggest"):
        if not out["hits"]:
            return "No command matches — /help shows the catalog."
        return "\n".join(f"{r['command']} — {r['oneliner']}"
                         for r in out["hits"])
    if a == "how":
        return out.get("text") or ""
    if a == "command":
        c = out["command"]
        return (f"{c['command']} — {c['oneliner']}\n"
                f"usage: {c['usage']}\nexample: {c['example']}")
    if a == "related":
        return "\n".join(f"{r['command']} — {r['oneliner']}"
                         for r in out["related"]) or "Nothing related."
    if a == "gaps":
        return "\n".join(f"{r['query']!r} — asked, not found"
                         for r in out["gaps"]) or \
            "No help gaps logged."
    if a == "gap_summary":
        return "\n".join(f"{r['query']!r} ×{r['count']}"
                         for r in out["gap_summary"]) or \
            "No help gaps logged."
    if a == "recent":
        return "\n".join(r["command"] for r in out["recent"]) or \
            "No recent commands for that chat."
    if a == "frequent":
        return "\n".join(f"{r['command']} ×{r['count']}"
                         for r in out["frequent"]) or \
            "No frequent commands for that chat."
    if a == "accuracy":
        return (f"Help accuracy: top-1 {out['top1']}/{out['total']}, "
                f"top-5 {out['top5']}/{out['total']}")
    return "Help done."
