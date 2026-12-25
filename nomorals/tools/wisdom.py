"""wisdom — agent tool for WisdomKeeper.

Lets the brain answer esoteric/wisdom questions from natural language
("when was the earth created?") without the user needing /wisdom.
Uses dynamic import to respect layering.
"""

from __future__ import annotations

from typing import Any

__all__ = ["register", "wisdom_query", "format_wisdom_query"]


def register(registry: Any) -> None:
    # Closure pattern: context comes from the registry, never as a tool
    # parameter. (The old signature took `context` positionally, which
    # broke every call through registry.call — the spine couldn't reach
    # these tools at all.)
    context = registry.context

    @registry.register(
        "wisdom_ask",
        description=(
            "Ask the WisdomKeeper corpus: esoteric, metaphysical, religious "
            "and wisdom texts (scriptures, hermetic, gnostic, apocrypha, "
            "philosophy). USE THIS when the user asks about spiritual / "
            "esoteric / religious topics, the nature of reality, ancient "
            "texts, or wisdom traditions. Returns passages with provenance. "
            "Args: query (the question, plain language)."
        ),
        capability="net.out",
        parameters={
            "query": "str — the wisdom/esoteric question",
        },
    )
    def wisdom_ask(query: str) -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.wisdom.keeper")
        keeper = mod.WisdomKeeper(context)
        try:
            st = keeper.status()["corpus"]
        except Exception:  # noqa: BLE001
            st = {}
        if not st.get("ingested"):
            return {"ok": False,
                    "error": "corpus empty — run /wisdom seed first",
                    "query": query}
        ans = keeper.ask(query, top=5)
        return {"ok": True,
                "query": query,
                "synthesis": ans.synthesis,
                "passages": [{"work": p.work, "section": p.section,
                              "snippet": p.snippet.strip(),
                              "url": p.url or "",
                              "canon": p.canon_status}
                             for p in ans.passages[:5]]}

    @registry.register(
        "wisdom_status",
        description=(
            "Check the WisdomKeeper corpus: how many texts are ingested, "
            "by tradition. Use to answer 'is wisdom ready?' questions."
        ),
        capability="net.out",
        parameters={},
    )
    def wisdom_status() -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.wisdom.keeper")
        keeper = mod.WisdomKeeper(context)
        return {"ok": True, **keeper.status()["corpus"]}

    @registry.register(
        "wisdom_ingest",
        description=(
            "Queue a text for the WisdomKeeper corpus: the autonomous "
            "wisdom organ ingests it (fetch, parse, index) on its own tick. "
            "Use when the owner shares a sacred/philosophical text, or when "
            "research turns up something worth keeping. Args: url, title, "
            "tradition (optional)."
        ),
        capability="net.out",
        parameters={
            "url": "str — the text's URL",
            "title": "str — human title",
            "tradition": "str (optional) — e.g. christianity, sufism, philosophy",
        },
    )
    def wisdom_ingest(url: str, title: str,
                      tradition: str = "") -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.wisdom.autonomy")
        organ = mod.WisdomOrgan(context)
        qid = organ.queue_ingest(url, title, tradition)
        return {"ok": True, "queued_id": qid, "title": title,
                "note": "the wisdom organ ingests it on its own tick"}

    @registry.register(
        "wisdom_digest",
        description=(
            "Digest an ingested wisdom text into its key passages "
            "(extractive, no model needed). Use to brief the owner on what "
            "a text actually contains. Args: slug (from wisdom_status)."
        ),
        capability="net.out",
        parameters={"slug": "str — the manifest slug, e.g. bible-kjv"},
    )
    def wisdom_digest(slug: str) -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.wisdom.autonomy")
        organ = mod.WisdomOrgan(context)
        digest = organ.get_digest(slug) or organ.digest_work(slug)
        return {"ok": True, **digest}

    @registry.register(
        "wisdom_synthesize",
        description=(
            "Cross-tradition wisdom synthesis: asks the corpus across all "
            "traditions and fuses passages with shared-concept notes from "
            "the link graph. USE THIS for 'what do traditions say about X' "
            "questions. Args: query."
        ),
        capability="net.out",
        parameters={"query": "str — the question, plain language"},
    )
    def wisdom_synthesize(query: str) -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.wisdom.autonomy")
        organ = mod.WisdomOrgan(context)
        return {"ok": True, **organ.synthesize(query)}

    @registry.register(
        "wisdom_brief",
        description=(
            "What the wisdom organ has been doing on its own: recent "
            "ingestions, digests, and cross-tradition links. Use to answer "
            "'what has wisdom been learning?'"
        ),
        capability="net.out",
        parameters={},
    )
    def wisdom_brief() -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.wisdom.autonomy")
        organ = mod.WisdomOrgan(context)
        keeper_mod = importlib.import_module("nomorals.wisdom.keeper")
        keeper = keeper_mod.WisdomKeeper(context)
        return {"ok": True,
                "corpus": keeper.status()["corpus"],
                "recent_digests": organ.recent_digests(),
                "ingest_queue": organ.db.query(
                    "SELECT COUNT(*) AS n FROM wisdom_ingest_queue"
                    " WHERE status = 'queued'")[0]["n"]}

    @registry.register(
        "wisdom_read",
        description=(
            "Read the ACTUAL full text of an ingested wisdom work, "
            "paginated (page ends at sentence boundaries; page N+1 "
            "continues page N). USE THIS when the owner wants to read a "
            "text, not just ask about it. Args: work (slug or title), "
            "chapter (number or title search, optional), page (1-based)."
        ),
        capability="net.out",
        parameters={
            "work": "str — slug or title, e.g. gospel-of-thomas",
            "chapter": "int|str|null — chapter number or title search",
            "page": "int — 1-based page",
        },
    )
    def wisdom_read(work: str, chapter=None, page: int = 1) -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.wisdom.keeper")
        keeper = mod.WisdomKeeper(context)
        try:
            got = keeper.read_work(work, chapter=chapter, page=int(page))
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return {"ok": True, **got}

    @registry.register(
        "wisdom_organ_tick",
        description=(
            "Run one autonomous wisdom-organ cycle: ingest pending texts, "
            "digest new works, cross-link traditions. This is what the "
            "scheduler runs — the owner never calls it directly."
        ),
        capability="net.out",
        parameters={},
    )
    def wisdom_organ_tick() -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.wisdom.autonomy")
        organ = mod.WisdomOrgan(context)
        return {"ok": True, **organ.tick()}

    @registry.register(
        "wisdom_sources",
        description=(
            "Wisdom archive source registry — the WisdomKeeper hunt's "
            "backends (Gutendex, Wikisource, archive.org, DuckDuckGo "
            "Lite) in the ONE source registry (pass #94, same registry "
            "as download_sources): action=status (per-backend "
            "origin/health, served / failed / blocked / rate-limited / "
            "no-result counts, grown archive sources, wisdom "
            "candidates pending) | health (run the shared source "
            "health loop: the archive backends are verified — the "
            "new seeds through their real search endpoints — and "
            "discovered archive candidates are promoted or shed)."
        ),
        capability="net.out",
        parameters={
            "action": "str — status|health (default status)",
        },
    )
    def wisdom_sources(*, action: str = "status") -> dict[str, Any]:
        import importlib
        ing_mod = importlib.import_module("nomorals.wisdom.ingestor")
        reg = ing_mod.wisdom_registry_for_context(context)
        if reg is None:
            from ..media.source_registry import DEFAULT_REGISTRY

            reg = DEFAULT_REGISTRY
        act = (action or "status").strip().lower()
        if act == "health":
            return reg.verify_health()
        if act == "status":
            return reg.wisdom_status()
        return {"error": f"unknown action {act!r} — status|health"}


# --- wisdom_query: composed parity surface (wave 125) ---
_ACTIONS = ("status", "home", "corpus", "traditions", "seeds",
            "ask", "synthesize", "read", "digest", "brief",
            "ingest", "sources")
_MODES = ("keyword", "semantic", "hybrid")
_SOURCE = "WisdomKeeper corpus (provenance per passage)"


def _bad(msg):
    return {"ok": False, "error_kind": "bad_input", "error": msg,
            "source": _SOURCE}


def _page(rows, limit, offset):
    rows = list(rows or [])
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def wisdom_query(action="status", *, query="", tradition="",
                 mode="keyword", work="", chapter=None, page=1,
                 slug="", url="", title="", sub="status",
                 limit=10, offset=0, context=None, keeper=None,
                 organ=None):
    """Composed wisdom surface: paged traditions/seeds/passages,
    validation before any corpus/store touch, passage provenance
    preserved, empty corpus named unavailable — never a faked
    synthesis. Mutations (ingest queue) delegate to the organ."""
    action = str(action or "status").strip().lower()
    if action not in _ACTIONS:
        return _bad(f"unknown wisdom action {action!r}")
    for name, val in (("limit", limit), ("offset", offset),
                      ("page", page)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _bad(f"{name} must be an integer")
    if limit < 1 or offset < 0 or page < 1:
        return _bad("limit >= 1, offset >= 0, page >= 1")
    mode = str(mode or "keyword").strip().lower()
    if mode not in _MODES:
        return _bad(f"mode must be among {', '.join(_MODES)}")
    if action in ("status", "home"):
        return {"ok": True, "action": action,
                "actions": list(_ACTIONS), "modes": list(_MODES),
                "source": _SOURCE,
                "note": "ask/synthesize/read hit the ingested "
                        "corpus; ingest queues for the organ tick"}
    if action in ("ask", "synthesize") and not str(query).strip():
        return _bad(f"wisdom {action} needs query")
    if action == "read" and not str(work).strip():
        return _bad("wisdom read needs work")
    if action == "digest" and not str(slug).strip():
        return _bad("wisdom digest needs slug")
    if action == "ingest" and not (str(url).strip()
                                   and str(title).strip()):
        return _bad("wisdom ingest needs url and title")
    if action == "ingest" and not str(url).strip().startswith(
            ("http://", "https://")):
        return _bad("wisdom ingest url must be http(s)")
    if action == "sources" and str(sub).strip().lower() not in (
            "status", "health"):
        return _bad("wisdom sources sub must be status|health")
    try:
        if keeper is None and action not in ("ingest", "sources"):
            import importlib
            if context is None:
                import os
                from types import SimpleNamespace
                home = (os.environ.get("NM_HOME")
                        or os.path.expanduser("~/.nomorals"))
                context = SimpleNamespace(
                    settings=SimpleNamespace(home_path=home))
            keeper = importlib.import_module(
                "nomorals.wisdom.keeper").WisdomKeeper(context)
        if action == "corpus":
            return {"ok": True, "action": action,
                    **keeper.status()["corpus"], "source": _SOURCE}
        if action == "traditions":
            rows = keeper.traditions()
            if tradition:
                rows = [r for r in rows if str(
                    r.get("tradition", "")).lower()
                    == str(tradition).strip().lower()]
                if not rows:
                    return {"ok": False,
                            "error_kind": "not_found",
                            "error": f"unknown tradition "
                                     f"{tradition!r}",
                            "source": _SOURCE}
            page_rows, meta = _page(rows, limit, offset)
            return {"ok": True, "action": action,
                    "traditions": page_rows, **meta,
                    "source": _SOURCE}
        if action == "seeds":
            page_rows, meta = _page(keeper.seeds(), limit, offset)
            return {"ok": True, "action": action,
                    "seeds": page_rows, **meta, "source": _SOURCE}
        if action == "ask":
            st = keeper.status()["corpus"]
            if not st.get("ingested"):
                return {"ok": False, "error_kind": "unavailable",
                        "error": "corpus empty — run /wisdom "
                                 "seed first", "source": _SOURCE}
            ans = keeper.ask(query, top=offset + limit + 1,
                             tradition=str(tradition or ""),
                             mode=mode)
            rows = [{"work": p.work, "section": p.section,
                     "snippet": (p.snippet or "").strip(),
                     "url": p.url or "", "canon": p.canon_status}
                    for p in ans.passages]
            page_rows, meta = _page(rows, limit, offset)
            meta["total_is_floor"] = len(rows) > offset + limit
            return {"ok": True, "action": action, "query": query,
                    "synthesis": ans.synthesis,
                    "passages": page_rows, **meta,
                    "source": _SOURCE}
        if action == "synthesize":
            if organ is None:
                import importlib
                organ = importlib.import_module(
                    "nomorals.wisdom.autonomy").WisdomOrgan(context)
            out = organ.synthesize(query, top=limit)
            return {"ok": True, "action": action, **out,
                    "source": _SOURCE}
        if action == "read":
            try:
                got = keeper.read_work(work, chapter=chapter,
                                       page=page)
            except Exception as exc:  # unknown/un-ingested named
                return {"ok": False, "error_kind": "not_found",
                        "error": f"{type(exc).__name__}: {exc}"[:400],
                        "source": _SOURCE}
            return {"ok": True, "action": action, **got,
                    "source": _SOURCE}
        if action == "digest":
            got = keeper.digest(slug)
            if not got:
                return {"ok": False, "error_kind": "not_found",
                        "error": f"no digest for {slug!r}",
                        "source": _SOURCE}
            return {"ok": True, "action": action, **got,
                    "source": _SOURCE}
        if action == "brief":
            if organ is None:
                import importlib
                organ = importlib.import_module(
                    "nomorals.wisdom.autonomy").WisdomOrgan(context)
            rows, meta = _page(
                organ.recent_digests(limit=offset + limit + 1),
                limit, offset)
            return {"ok": True, "action": action,
                    "corpus": keeper.status()["corpus"],
                    "recent_digests": rows, **meta,
                    "source": _SOURCE}
        if action == "ingest":
            if organ is None:
                import importlib
                organ = importlib.import_module(
                    "nomorals.wisdom.autonomy").WisdomOrgan(context)
            qid = organ.queue_ingest(url, title, tradition)
            return {"ok": True, "action": action,
                    "queued_id": qid, "title": title,
                    "note": "the wisdom organ ingests it on "
                            "its own tick", "source": _SOURCE}
        # sources
        import importlib
        reg = importlib.import_module(
            "nomorals.wisdom.ingestor"
        ).wisdom_registry_for_context(context)
        if reg is None:
            from ..media.source_registry import DEFAULT_REGISTRY
            reg = DEFAULT_REGISTRY
        out = (reg.verify_health()
               if str(sub).strip().lower() == "health"
               else reg.wisdom_status())
        return {"ok": True, "action": action, **out,
                "source": _SOURCE}
    except Exception as exc:  # upstream named, never faked
        return {"ok": False, "error_kind": "upstream",
                "error": f"{type(exc).__name__}: {exc}"[:400],
                "source": _SOURCE}


def format_wisdom_query(out):
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return f"Wisdom: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action in ("status", "home"):
        return ("Wisdom ready — ask/synthesize/read/digest "
                "over the ingested corpus, provenance named.")
    if action == "ask":
        lines = [str(out.get("synthesis") or "")]
        for p in out.get("passages") or []:
            lines.append(f"- {p.get('work')} "
                         f"{p.get('section')}: "
                         f"{str(p.get('snippet') or '')[:200]}")
        return "\n".join(x for x in lines if x)
    for key in ("traditions", "seeds", "recent_digests"):
        if key in out:
            rows = out.get(key) or []
            lines = [f"Wisdom {action}: "
                     f"{out.get('count', len(rows))} shown"
                     + (" (more available)"
                        if out.get("has_more") else "")]
            for r in rows[:10]:
                if isinstance(r, dict):
                    lines.append("- " + str(
                        r.get("tradition") or r.get("name")
                        or r.get("id") or r.get("slug")
                        or r.get("title") or r))
                else:
                    lines.append(f"- {r}")
            return "\n".join(lines)
    return f"Wisdom {action}: done (source: {out.get('source')})."
