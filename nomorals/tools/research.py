"""research — spine tools for the autonomous research organ.

The brain schedules watches, inspects them, forces runs, and logs
knowledge gaps from plain language. The organ itself runs on the
durable scheduler (``research organ tick``) — the owner never trips
commands.
"""

from __future__ import annotations

from typing import Any

__all__ = ["register", "research_query", "format_research_query"]


def register(registry: Any) -> None:
    from ..core.policy import Capability

    context = registry.context

    @registry.register(
        "research_schedule",
        description=(
            "Schedule an autonomous research watch: the research organ "
            "runs these queries on cadence, assesses findings, and delivers "
            "worthy ones as briefings without being asked. USE THIS when "
            "the owner wants to 'keep an eye on X' or 'watch for Y'. "
            "Args: topic, queries (list), cadence_hours (optional, default 24)."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "topic": "str — what the watch is about",
            "queries": "list[str] — the search queries to run each cycle",
            "cadence_hours": "float (optional) — hours between runs, default 24",
            "goals": "list[str] (optional) — goal tags: money, devon, arena, virtual_cam",
        },
    )
    def research_schedule(topic: str, queries: list[str],
                          cadence_hours: float = 24.0,
                          goals: list[str] | None = None,
                          **_: Any) -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.research.autonomy")
        organ = mod.ResearchOrgan(context)
        wid = organ.add_watch(topic, queries, float(cadence_hours or 24.0),
                              goals or [], created_by="brain")
        return {"ok": True, "watch_id": wid, "topic": topic,
                "note": "the research organ runs it on cadence, no commands needed"}

    @registry.register(
        "research_jobs",
        description=(
            "List the autonomous research watches: topic, cadence, enabled, "
            "last run. Use to answer 'what is research watching?'"
        ),
        capability=Capability.NET_OUT,
        parameters={},
    )
    def research_jobs(**_: Any) -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.research.autonomy")
        organ = mod.ResearchOrgan(context)
        return {"ok": True, "watches": organ.list_watches()}

    @registry.register(
        "research_run_now",
        description=(
            "Force an autonomous research watch to run immediately instead "
            "of waiting for its cadence. Args: watch_id (from research_jobs)."
        ),
        capability=Capability.NET_OUT,
        parameters={"watch_id": "str — the watch id"},
    )
    def research_run_now(watch_id: str,
                         **_: Any) -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.research.autonomy")
        organ = mod.ResearchOrgan(context)
        # Zero the last-run so the tick picks it up as due.
        organ.db.execute(
            "INSERT INTO research_job_state (job_id, last_run, last_status)"
            " VALUES (?, 0, 'forced')"
            " ON CONFLICT(job_id) DO UPDATE SET last_run = 0",
            (watch_id,))
        report = organ.tick()
        return {"ok": True, "watches_run": report.watches_run,
                "findings": report.findings, "delivered": report.delivered,
                "errors": report.errors}

    @registry.register(
        "research_remove_watch",
        description=(
            "Stop an autonomous research watch. Args: watch_id."
        ),
        capability=Capability.NET_OUT,
        parameters={"watch_id": "str — the watch id"},
    )
    def research_remove_watch(watch_id: str,
                              **_: Any) -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.research.autonomy")
        organ = mod.ResearchOrgan(context)
        return {"ok": organ.remove_watch(watch_id), "watch_id": watch_id}

    @registry.register(
        "note_knowledge_gap",
        description=(
            "Log something Devon doesn't know but should: the research "
            "organ turns open gaps into autonomous research runs and "
            "reports back. USE THIS whenever you hit a question you can't "
            "answer from memory or the corpus. Args: question, context "
            "(optional)."
        ),
        capability=Capability.NET_OUT,
        parameters={
            "question": "str — the unanswered question",
            "gap_context": "str (optional) — why it matters / where it came up",
        },
    )
    def note_knowledge_gap(question: str, gap_context: str = "",
                           **_: Any) -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.research.autonomy")
        organ = mod.ResearchOrgan(context)
        gid = organ.note_gap(question, gap_context)
        return {"ok": True, "gap_id": gid,
                "note": "the research organ will research this on its own tick"}

    @registry.register(
        "research_weak_sources",
        description=(
            "Domains the research organ has learned are low-quality "
            "(learned from evidence, not a blocklist). Use to answer "
            "'which sources should we stop trusting?'"
        ),
        capability=Capability.NET_OUT,
        parameters={},
    )
    def research_weak_sources(**_: Any) -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.research.autonomy")
        organ = mod.ResearchOrgan(context)
        return {"ok": True, "weak_sources": organ.weak_sources()}

    @registry.register(
        "research_organ_tick",
        description=(
            "Run one autonomous research-organ cycle: due watches, "
            "knowledge gaps, source-quality learning, cross-organ events. "
            "This is what the scheduler runs — the owner never calls it "
            "directly."
        ),
        capability=Capability.NET_OUT,
        parameters={},
    )
    def research_organ_tick(**_: Any) -> dict[str, Any]:
        import importlib
        mod = importlib.import_module("nomorals.research.autonomy")
        organ = mod.ResearchOrgan(context)
        report = organ.tick()
        return {"ok": True,
                "watches_run": report.watches_run,
                "findings": report.findings,
                "delivered": report.delivered,
                "gaps_opened": report.gaps_opened,
                "gaps_resolved": report.gaps_resolved,
                "events_emitted": report.events_emitted,
                "errors": report.errors}


# --- research_query: composed parity surface (wave 129) ---
_QUERY_ACTIONS = (
    "status", "home", "watches", "schedule", "run", "remove",
    "gap", "gaps", "gap_stats", "investigate", "weak_sources",
    "defaults", "tick",
)
_QUERY_SOURCE = ("Devon autonomous research organ (persistent watches "
                 "on cadence, knowledge gaps, learned source quality; "
                 "state in the organ database under <home>/data/)")
_QUERY_READS = ("status", "home", "watches", "gaps", "gap_stats",
                "weak_sources")


def _qbad(msg):
    return {"ok": False, "error_kind": "bad_input", "error": msg,
            "source": _QUERY_SOURCE}


def _qpage(rows, limit, offset):
    rows = list(rows or [])
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _qorgan(home, context):
    if context is not None and getattr(context, "db", None) is not None:
        ctx = context
    else:
        from pathlib import Path
        from types import SimpleNamespace

        from ..storage.db import Database
        base = Path(str(home)).expanduser() if home else \
            Path.home() / ".nomorals"
        path = base / "data" / "nomorals.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        ctx = SimpleNamespace(db=Database(str(path)), tools=None,
                              memory=None, gateway=None)
    from ..research.autonomy import ResearchOrgan
    return ResearchOrgan(ctx)


def research_query(action="status", *, topic="", queries=None,
                   cadence_hours=24.0, goals=None, watch_id="",
                   question="", gap_context="", gap_id=None,
                   home="", limit=20, offset=0, context=None):
    """Composed research-organ surface: paged watches/gaps/weak
    sources, validation before any organ/db touch, provenance
    named, honest not_found/bad_input/upstream — never a faked
    watch or finding. Mutations delegate to the organ exactly;
    ``home``/``context`` isolate state per tenant/chat."""
    action = str(action or "status").strip().lower()
    if action not in _QUERY_ACTIONS:
        return _qbad(f"unknown research action {action!r}")
    for name, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _qbad(f"{name} must be an integer")
    if limit < 1 or offset < 0:
        return _qbad("limit >= 1, offset >= 0")
    if action == "schedule":
        if not str(topic or "").strip():
            return _qbad("research schedule needs a topic")
        if not isinstance(queries, (list, tuple)) or not [
                q for q in queries if str(q or "").strip()]:
            return _qbad("research schedule needs queries (list)")
        if isinstance(cadence_hours, bool) or not isinstance(
                cadence_hours, (int, float)) \
                or cadence_hours != cadence_hours \
                or cadence_hours in (float("inf"), float("-inf")) \
                or cadence_hours <= 0:
            return _qbad("cadence_hours must be a positive number")
        if goals is not None and not isinstance(goals, (list, tuple)):
            return _qbad("goals must be a list")
    if action in ("run", "remove") \
            and not str(watch_id or "").strip():
        return _qbad(f"research {action} needs a watch_id")
    if action == "gap" and not str(question or "").strip():
        return _qbad("research gap needs a question")
    if action == "investigate" and (
            isinstance(gap_id, bool)
            or not isinstance(gap_id, int)):
        return _qbad("research investigate needs an integer gap_id")
    try:
        if action in ("status", "home"):
            return {"ok": True, "action": action,
                    "actions": list(_QUERY_ACTIONS),
                    "reads": list(_QUERY_READS),
                    "source": _QUERY_SOURCE,
                    "note": "schedule/run/remove/gap/investigate/"
                            "defaults/tick run the organ; watches/"
                            "gaps/gap_stats/weak_sources are reads; "
                            "the organ also ticks itself on cadence"}
        organ = _qorgan(home, context)
        if action == "watches":
            page, meta = _qpage(organ.list_watches(), limit, offset)
            return {"ok": True, "action": action, "watches": page,
                    **meta, "source": _QUERY_SOURCE}
        if action == "schedule":
            wid = organ.add_watch(
                str(topic).strip(),
                [str(q).strip() for q in queries if str(q).strip()],
                float(cadence_hours),
                [str(g) for g in (goals or [])],
                created_by="query")
            return {"ok": True, "action": action, "watch_id": wid,
                    "topic": str(topic).strip(),
                    "cadence_hours": float(cadence_hours),
                    "note": "the research organ runs it on cadence, "
                            "no commands needed",
                    "source": _QUERY_SOURCE}
        if action == "run":
            result = organ.run_watch(str(watch_id).strip())
            if result.get("status") == "not-found":
                return {"ok": False, "action": action,
                        "error_kind": "not_found",
                        "error": f"no watch {watch_id!r}",
                        "source": _QUERY_SOURCE}
            return {"ok": True, "action": action, **result,
                    "source": _QUERY_SOURCE}
        if action == "remove":
            if not organ.remove_watch(str(watch_id).strip()):
                return {"ok": False, "action": action,
                        "error_kind": "not_found",
                        "error": f"no watch {watch_id!r}",
                        "source": _QUERY_SOURCE}
            return {"ok": True, "action": action,
                    "watch_id": str(watch_id).strip(),
                    "source": _QUERY_SOURCE}
        if action == "gap":
            gid = organ.note_gap(str(question).strip(),
                                 str(gap_context or ""))
            return {"ok": True, "action": action, "gap_id": gid,
                    "note": "the research organ will research this "
                            "on its own tick",
                    "source": _QUERY_SOURCE}
        if action == "gaps":
            rows = organ.open_gaps(limit=offset + limit + 1)
            page = rows[offset:offset + limit]
            return {"ok": True, "action": action, "gaps": page,
                    "count": len(page),
                    "total": offset + len(page)
                    + (1 if len(rows) > offset + limit else 0),
                    "total_is_floor": len(rows) > offset + limit,
                    "has_more": len(rows) > offset + limit,
                    "source": _QUERY_SOURCE}
        if action == "gap_stats":
            return {"ok": True, "action": action,
                    **organ.gap_stats(), "source": _QUERY_SOURCE}
        if action == "investigate":
            result = organ.investigate_gap(gap_id)
            if result.get("status") == "not-found":
                return {"ok": False, "action": action,
                        "error_kind": "not_found",
                        "error": f"no gap {gap_id!r}",
                        "source": _QUERY_SOURCE}
            return {"ok": True, "action": action, **result,
                    "source": _QUERY_SOURCE}
        if action == "weak_sources":
            page, meta = _qpage(organ.weak_sources(), limit, offset)
            return {"ok": True, "action": action,
                    "weak_sources": page, **meta,
                    "source": _QUERY_SOURCE}
        if action == "defaults":
            return {"ok": True, "action": action,
                    **organ.install_default_watches(),
                    "source": _QUERY_SOURCE}
        report = organ.tick()
        return {"ok": True, "action": action,
                "watches_run": report.watches_run,
                "findings": report.findings,
                "delivered": report.delivered,
                "gaps_opened": report.gaps_opened,
                "gaps_resolved": report.gaps_resolved,
                "events_emitted": report.events_emitted,
                "errors": list(report.errors or []),
                "source": _QUERY_SOURCE}
    except ValueError as exc:
        return {"ok": False, "action": action,
                "error_kind": "bad_input",
                "error": str(exc)[:400], "source": _QUERY_SOURCE}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "action": action,
                "error_kind": "upstream",
                "error": str(exc)[:400], "source": _QUERY_SOURCE}


def format_research_query(out):
    """Plain-words rendering for TG/WA parity."""
    if not isinstance(out, dict):
        return str(out)
    if not out.get("ok"):
        return f"research: {out.get('error') or 'failed'}"
    action = out.get("action", "")
    if action in ("status", "home"):
        return ("Research ready — watches/schedule/run/remove/gap/"
                "gaps/weak_sources/tick; the organ runs watches "
                "on cadence and briefs worthy findings unasked")
    if action == "watches":
        rows = out.get("watches") or []
        lines = [f"research watches ({out.get('total', len(rows))}):"]
        lines += [f"- {w.get('topic')} "
                  f"[{str(w.get('id', ''))[:8]}] every "
                  f"{w.get('cadence_hours')}h"
                  f"{'' if w.get('enabled') else ' (off)'}"
                  for w in rows] or ["(none yet)"]
        return "\n".join(lines)
    if action == "schedule":
        return (f"watching {out.get('topic')} "
                f"[{str(out.get('watch_id', ''))[:8]}] every "
                f"{out.get('cadence_hours')}h — briefings come "
                f"to you")
    if action == "gaps":
        rows = out.get("gaps") or []
        lines = [f"open knowledge gaps ({len(rows)} shown):"]
        lines += [f"- #{g.get('id')} {g.get('question')}"
                  for g in rows] or ["(none open)"]
        return "\n".join(lines)
    if action == "weak_sources":
        rows = out.get("weak_sources") or []
        return "weak sources: " + (", ".join(
            str(r.get("domain") or r) for r in rows)
            or "(none proven weak)")
    if action == "tick":
        return (f"research tick: {out.get('watches_run')} watches, "
                f"{out.get('findings')} findings, "
                f"{out.get('delivered')} delivered, "
                f"{out.get('gaps_resolved')} gaps resolved")
    return f"research {action} ok"
