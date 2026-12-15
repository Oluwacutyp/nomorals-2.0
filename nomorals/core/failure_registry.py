"""One failure status surface for the whole error system.

Canonical map (verified this slice — census §2.2 called four modules
overlapping, but a probe of each shows a real split, not duplication):

* :mod:`nomorals.core.errors` — the error *taxonomy*: typed exceptions,
  stable codes, ``classify`` / ``http_status_of`` / ``is_auth_error``.
  784 import lines. Canonical for "what kind of error is this".
* :mod:`nomorals.core.error_system` — the runtime *wiring bundle*:
  incident journal + budgets + degradation ladders + self-heal
  supervisors, built once at boot (``build_error_system`` /
  ``set_error_system``). Canonical for "what is failing right now".
* :mod:`nomorals.core.error_intelligence` — the classify / diagnose /
  learn pipeline (fingerprints, learned fixes, spike detection).
  Canonical for "why did it fail and what fixed it before".
* :mod:`nomorals.core.error_doctor` — the traceback diagnostician
  (``diagnose`` never raises). Canonical for "what exactly broke in
  the code".
* ``*failures.py`` ledgers (58 of them, one per failure domain) — the
  never-raises rings where degrade-instead-of-raise paths record what
  they swallowed. Canonical for "what did we swallow and survive".
  All 58 bind :mod:`nomorals.core.failure_store` ``Store(namespace)``
  for durability; none of them is a duplicate of another (each
  namespace appears exactly once — see :data:`KNOWN_LEDGERS`).
* :mod:`nomorals.core.selfheal` (one word) vs
  :mod:`nomorals.core.self_heal` (two words) — NOT a decoy pair:
  the first is runtime recovery of a failed operation (retry /
  fallback / degraded, never edits source); the second is source
  repair of broken chat commands (AST fix on disk + git commit).
  Both are live (``error_system`` + ``agents/scheduler.py`` use the
  executor; ``agents/partner/runtime_meta.py`` ``/heal`` uses source
  repair). Deleting either would remove the other's complement.

The problem this module fixes: the four recording organs above (the
incident journal, the 58 ledgers, the download-failure memory, the
recovery records) each had their own read path, and the only CLI
(``nm failures list``) read the ``agents`` ledger alone. A failure
recorded anywhere else was invisible from every status surface.

This module is the single read surface. It reads every ledger store
file on disk (plus any extra namespace a store file names, e.g. the
``media-download-failures`` memory, which is not a ledger module),
dedupes identical rows recorded into two namespaces, and joins the
incident journal's open / verified-recovered state so the same view
answers: recent failures, counts by domain, which are unresolved,
what was auto-healed (verified) vs what still needs a human.

Read-only and never-raising: a broken ledger file, a missing journal,
or a corrupt row degrades to an empty section, never to a crash in
the status path itself. It needs no boot: the error system may be
unwired and the status still reads the durable stores.
"""

from __future__ import annotations

import os
import sqlite3
import time
from typing import Any

from . import failure_store as _failure_store
from .limits import env_limit, register_cap

__all__ = [
    "KNOWN_LEDGERS",
    "discover_namespaces",
    "failure_status",
    "format_failure_status",
]

#: ``(namespace, ledger module)`` for every ``*failures.py`` ledger
#: that binds a :class:`failure_store.Store`. Generated from the
#: codebase; ``tests/test_slice7_error_system_unification.py`` re-scans
#: the source and fails if this list drifts (a new ledger, a renamed
#: namespace, or a removed module must update it here, not silently
#: vanish from the status view).
KNOWN_LEDGERS: tuple[tuple[str, str], ...] = (
    ("accounts", "nomorals.accounts.failures"),
    ("agency", "nomorals.agency.failures"),
    ("agents.apkforge", "nomorals.agents.apkforge.failures"),
    ("agents.arena", "nomorals.agents.arena.failures"),
    ("agents.betdesk", "nomorals.agents.betdesk.failures"),
    ("agents", "nomorals.agents.failures"),
    ("agents.identities", "nomorals.agents.identities_failures"),
    ("agents.marketdesk", "nomorals.agents.marketdesk.failures"),
    ("agents.morning_briefing", "nomorals.agents.morning_briefing_failures"),
    ("agents.partner", "nomorals.agents.partner.failures"),
    ("agents.proactive", "nomorals.agents.proactive_failures"),
    ("agents.pumpdesk", "nomorals.agents.pumpdesk.failures"),
    ("agents.reverse", "nomorals.agents.reverse.failures"),
    ("agents.trial", "nomorals.agents.trial.failures"),
    ("workflow", "nomorals.agents.workflow.failures"),
    ("audio", "nomorals.audio.failures"),
    ("autonomy", "nomorals.autonomy.failures"),
    ("books", "nomorals.books.failures"),
    ("browser", "nomorals.browser.failures"),
    ("characters", "nomorals.characters.failures"),
    ("community", "nomorals.community.failures"),
    ("computer", "nomorals.computer.failures"),
    ("console", "nomorals.console.failures"),
    ("core", "nomorals.core.failures"),
    ("games.engine", "nomorals.games.engine_failures"),
    ("games", "nomorals.games.failures"),
    ("health", "nomorals.health.failures"),
    ("legal", "nomorals.legal.failures"),
    ("llm", "nomorals.llm.swallow_failures"),
    ("marketing", "nomorals.marketing.failures"),
    ("matching", "nomorals.matching.failures"),
    ("media.contentops", "nomorals.media.contentops.failures"),
    ("media.directed", "nomorals.media.directed.failures"),
    ("media.download_kit", "nomorals.media.download_kit_failures"),
    ("media.downloader", "nomorals.media.downloader_failures"),
    ("media.edit_engine", "nomorals.media.edit_engine.failures"),
    ("media", "nomorals.media.failures"),
    ("media.imggen", "nomorals.media.imggen.failures"),
    ("media.render", "nomorals.media.render_failures"),
    ("media.scene_intel", "nomorals.media.scene_intel.failures"),
    ("media.source_registry", "nomorals.media.source_registry_failures"),
    ("media.studio_automation", "nomorals.media.studio_automation_failures"),
    ("media.vocal_lite", "nomorals.media.vocal_lite_failures"),
    ("memory", "nomorals.memory.failures"),
    ("museum", "nomorals.museum_failures"),
    ("os.resources", "nomorals.os.resources_failures"),
    ("planning", "nomorals.planning.failures"),
    ("property", "nomorals.property.failures"),
    ("scheduler", "nomorals.scheduler.failures"),
    ("social.chat", "nomorals.social.chat.failures"),
    ("social", "nomorals.social.failures"),
    ("storage", "nomorals.storage.failures"),
    ("tools.imagedb", "nomorals.tools.imagedb_failures"),
    ("tools.proxylab", "nomorals.tools.proxylab_failures"),
    ("tools.registry", "nomorals.tools.registry_failures"),
    ("travel", "nomorals.travel.failures"),
    ("triggers", "nomorals.triggers.failures"),
    ("voice", "nomorals.voice.failures"),
)

#: Default rows shown in the recent list. ``0`` = unlimited.
#: ``NM_FAILURE_STATUS_LIMIT`` (already env-driven at the call
#: site; registered here so the caps-status view sees it).
_DEFAULT_LIMIT = register_cap(
    "NM_FAILURE_STATUS_LIMIT", 20, area="failure",
    what="most rows shown in the failure-status recent list")


def _status_limit(limit: int | None) -> int:
    if limit is not None:
        return int(limit)
    return env_limit("NM_FAILURE_STATUS_LIMIT", _DEFAULT_LIMIT)


def discover_namespaces() -> list[str]:
    """Every ledger namespace with durable state, known or on disk.

    Known ledgers first (in :data:`KNOWN_LEDGERS` order), then any
    extra namespace a store file on disk names (e.g. the
    ``media-download-failures`` memory, which has no ledger module).
    Never raises; a missing/unreadable failures dir yields just the
    known list.
    """
    names = [ns for ns, _ in KNOWN_LEDGERS]
    seen = set(names)
    try:
        failures_dir = _failure_store.home_dir() / "failures"
        if failures_dir.is_dir():
            for path in sorted(failures_dir.glob("*.json")):
                ns = path.stem
                if ns and ns not in seen:
                    seen.add(ns)
                    names.append(ns)
    except Exception:  # noqa: BLE001 - discovery must never break status
        pass
    return names


def _journal_path() -> Any:
    """Path of the incident journal, or ``None`` when it is absent."""
    try:
        path = _failure_store.home_dir() / "data" / "error_journal.db"
        return path if path.is_file() else None
    except Exception:  # noqa: BLE001
        return None


def _journal_state(window_s: float, now: float) -> dict[str, Any]:
    """Open vs verified-recovered incidents, read-only.

    An incident is *unresolved* while no verified recovery exists for
    its id (the same rule :meth:`IncidentJournal.mttr` uses); a
    verified recovery is an *auto-heal* that closed the loop. Returns
    empty sections (``journal: "absent"``) when there is no journal
    file, and (``journal: "unreadable"``) when it cannot be read —
    never raises.
    """
    empty = {"journal": "absent", "unresolved": [], "unresolved_count": 0,
             "auto_healed": [], "auto_healed_count": 0}
    path = _journal_path()
    if path is None:
        return empty
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except Exception:  # noqa: BLE001
        return {**empty, "journal": "unreadable"}
    try:
        db.row_factory = sqlite3.Row
        since = now - window_s
        open_rows = db.execute(
            "SELECT i.id, i.subsystem, i.signature, i.exc_type,"
            " i.severity, i.message, i.ts FROM incidents i"
            " WHERE i.ts >= ? AND i.signature NOT LIKE 'heartbeat:%'"
            " AND NOT EXISTS (SELECT 1 FROM recoveries r"
            "  WHERE r.incident_id = i.id AND r.verified = 1)"
            " ORDER BY i.ts DESC LIMIT 50",
            (since,),
        ).fetchall()
        healed_rows = db.execute(
            "SELECT r.incident_id, r.signature, r.strategy,"
            " r.verify_note, r.ts, i.subsystem FROM recoveries r"
            " LEFT JOIN incidents i ON i.id = r.incident_id"
            " WHERE r.verified = 1 AND r.ts >= ?"
            " ORDER BY r.ts DESC LIMIT 50",
            (since,),
        ).fetchall()
        open_count = db.execute(
            "SELECT COUNT(*) FROM incidents i"
            " WHERE i.ts >= ? AND i.signature NOT LIKE 'heartbeat:%'"
            " AND NOT EXISTS (SELECT 1 FROM recoveries r"
            "  WHERE r.incident_id = i.id AND r.verified = 1)",
            (since,),
        ).fetchone()[0]
        healed_count = db.execute(
            "SELECT COUNT(*) FROM recoveries"
            " WHERE verified = 1 AND ts >= ?",
            (since,),
        ).fetchone()[0]
    except Exception:  # noqa: BLE001 - a journal without the tables
        return {**empty, "journal": "unreadable"}
    finally:
        try:
            db.close()
        except Exception:  # noqa: BLE001
            pass
    return {
        "journal": "ok",
        "unresolved": [
            {"id": r["id"], "subsystem": r["subsystem"],
             "signature": r["signature"], "exc_type": r["exc_type"],
             "severity": r["severity"], "message": r["message"],
             "ts": r["ts"]}
            for r in open_rows
        ],
        "unresolved_count": int(open_count),
        "auto_healed": [
            {"incident_id": r["incident_id"],
             "subsystem": r["subsystem"],
             "signature": r["signature"], "strategy": r["strategy"],
             "verify_note": r["verify_note"], "ts": r["ts"]}
            for r in healed_rows
        ],
        "auto_healed_count": int(healed_count),
    }


def failure_status(*, limit: int | None = None, domain: str = "",
                   window_s: float = 86400.0) -> dict[str, Any]:
    """One status snapshot across every failure ledger + the journal.

    ``limit`` caps the recent-failures list (``0``/``None`` with
    ``NM_FAILURE_STATUS_LIMIT`` unset = 20 shown; ``<= 0`` passed
    explicitly = all). ``domain`` restricts the ledger read to one
    namespace. ``window_s`` is the "recent / unresolved" window
    (default 24h). Never raises.
    """
    show = _status_limit(limit)
    now = time.time()
    domains: list[dict[str, Any]] = []
    recent: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    duplicates_removed = 0
    total_ever = 0
    try:
        namespaces = ([domain] if domain else discover_namespaces())
        module_of = dict(KNOWN_LEDGERS)
        for ns in namespaces:
            try:
                entries, total = _failure_store.Store(ns).load()
            except Exception:  # noqa: BLE001 - one bad store, not all
                entries, total = [], 0
            total_ever += int(total)
            recent_24h = sum(1 for e in entries
                             if e.get("ts", 0) >= now - window_s)
            domains.append({
                "namespace": ns,
                "module": module_of.get(ns, ""),
                "total": int(total),
                "kept": len(entries),
                "recent_24h": recent_24h,
                "latest_ts": max((e.get("ts", 0) for e in entries),
                                 default=None),
            })
            for e in entries:
                # Same failure recorded into two namespaces (a caller
                # hedging its bets) must not count twice in one view.
                key = (e.get("ts"), e.get("site"), e.get("exc_type"),
                       e.get("message"))
                if key in seen:
                    duplicates_removed += 1
                    continue
                seen.add(key)
                recent.append({"namespace": ns, "ts": e.get("ts"),
                               "site": e.get("site"),
                               "exc_type": e.get("exc_type"),
                               "message": e.get("message")})
    except Exception as exc:  # noqa: BLE001 - status must never raise
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}",
                "domains": [], "recent": [], "total_ever": 0,
                "duplicates_removed": 0,
                "unresolved": [], "unresolved_count": 0,
                "auto_healed": [], "auto_healed_count": 0,
                "journal": "error",
                "store_write_failures": _failure_store.write_failures(),
                "store_last_error": _failure_store.last_error()}
    recent.sort(key=lambda r: (r.get("ts") or 0), reverse=True)
    if show > 0:
        recent = recent[:show]
    journal = _journal_state(window_s, now)
    return {
        "ok": True,
        "domains": domains,
        "total_ever": total_ever,
        "recent": recent,
        "recent_shown": len(recent),
        "duplicates_removed": duplicates_removed,
        "window_s": window_s,
        **journal,
        "store_write_failures": _failure_store.write_failures(),
        "store_last_error": _failure_store.last_error(),
    }


def format_failure_status(status: dict[str, Any],
                          limit: int = 20) -> str:
    """One human-readable block for chat / CLI from :func:`failure_status`."""
    if not status.get("ok", True):
        return f"failure status unavailable: {status.get('error', '?')}"
    lines = [f"failures: {status['total_ever']} ever recorded, "
             f"{status['duplicates_removed']} duplicate row(s) folded"]
    active = [d for d in status["domains"] if d["total"] > 0]
    if active:
        lines.append("by domain:")
        for d in sorted(active, key=lambda x: -x["total"]):
            lines.append(f"  {d['namespace']}: {d['total']} total, "
                         f"{d['recent_24h']} in 24h")
    else:
        lines.append("no failures recorded in any domain.")
    lines.append("")
    recent = status["recent"][:limit] if limit > 0 else status["recent"]
    if recent:
        lines.append(f"recent ({len(recent)} newest):")
        for r in recent:
            ts = time.strftime("%m-%d %H:%M",
                               time.localtime(r["ts"] or 0))
            lines.append(f"  • {ts} [{r['namespace']}] {r['site']}: "
                         f"{r['exc_type']}: {r['message']}")
    else:
        lines.append("no recent failures.")
    lines.append("")
    if status.get("journal") == "ok":
        lines.append(f"unresolved (24h, no verified fix yet): "
                     f"{status['unresolved_count']}")
        for u in status["unresolved"][:10]:
            ts = time.strftime("%m-%d %H:%M", time.localtime(u["ts"]))
            lines.append(f"  • {ts} [{u['subsystem']}] {u['signature']} "
                         f"({u['exc_type']}, {u['severity']})")
        lines.append(f"auto-healed (24h, verified recovery): "
                     f"{status['auto_healed_count']}")
        for h in status["auto_healed"][:10]:
            ts = time.strftime("%m-%d %H:%M", time.localtime(h["ts"]))
            lines.append(f"  • {ts} [{h['subsystem']}] {h['signature']} "
                         f"via {h['strategy']}")
        if not status["unresolved"] and not status["auto_healed"]:
            lines.append("no open incidents and no verified recoveries "
                         "in the last 24h.")
    elif status.get("journal") == "absent":
        lines.append("incident journal: absent (error system never booted "
                     "in this home — ledger counts above are the whole "
                     "picture; nothing is hidden, nothing is resolved).")
    else:
        lines.append("incident journal: unreadable — open/healed counts "
                     "unavailable, ledger counts above still stand.")
    wf = status.get("store_write_failures") or 0
    if wf:
        lines.append(f"store write failures: {wf} "
                     f"(last: {status.get('store_last_error') or '?'}) — "
                     f"recorded failures may be missing from disk.")
    return "\n".join(lines).rstrip()
