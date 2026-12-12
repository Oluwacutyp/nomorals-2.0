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
