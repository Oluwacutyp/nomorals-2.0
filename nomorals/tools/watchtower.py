"""Watchtower brain tool (Downdetector native build, 52-websites #45).

``service_watch`` — watch an external service the owner depends on
and ask whether it is down, from this host's own probes plus public
status-page feeds. Ask it as "is Binance down?" or "watch X and tell
me if it drops". Every verdict carries the narrow claim: one host's
probes + public feeds, not Downdetector's crowd of millions.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability
from ..sources.watchtower import (
    KINDS,
    MIN_SAMPLES,
    STATES,
    VANTAGE,
    WatchTarget,
    WatchtowerStore,
    _resolve_home,
    check_target,
    evaluate_verdict,
    format_watchtower_reply,
)

__all__ = ["register", "service_watch"]


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    if settings is None:
        return None
    home = getattr(settings, "home_path", None) or getattr(
        settings, "home", None)
    return str(home) if home else None


def _store(context: Any) -> WatchtowerStore:
    home = _home_from_context(context)
    return WatchtowerStore(_resolve_home(home, context))


def _status_for(store: WatchtowerStore, target: WatchTarget,
                *, now: float | None = None) -> dict[str, Any]:
    verdict = evaluate_verdict(target.name,
                               store.samples_for(target.name), now=now)
    result = {"ok": True, "target": target.name, "state": verdict.state,
              "reason": verdict.reason, "evidence": verdict.evidence,
              "vantage": VANTAGE, "error": ""}
    result["reply"] = format_watchtower_reply(result)
    return result


def service_watch(action: str = "status", name: str = "", url: str = "",
                  kind: str = "http", critical: bool = False,
                  signals: list[str] | None = None,
                  context: Any = None) -> dict[str, Any]:
    """The ``service_watch`` implementation (also called by the tool
    wrapper below, so tests can drive it without a registry)."""
    import time

    action = (action or "status").strip().lower()
    name = (name or "").strip()
    try:
        store = _store(context)
        if action == "watch":
            if not name or not url:
                return {"ok": False, "error": "watch needs a name and a url",
                        "reply": "To watch a service I need a name and a url."}
            kind = (kind or "http").strip().lower()
            if kind not in KINDS:
                return {"ok": False,
                        "error": f"unknown probe kind: {kind!r}",
                        "reply": (f"I can probe http, tcp or feed — "
                                  f"{kind!r} is not one of those.")}
            target = WatchTarget(name=name, url=url.strip(), kind=kind,
                                 critical=bool(critical),
                                 added_at=time.time())
            if not store.add_target(target):
                return {"ok": False,
                        "error": f"{name} is already watched",
                        "reply": f"{name} is already on the watchlist."}
            return {"ok": True, "target": name, "state": "unknown",
                    "reason": "insufficient baseline (0/30 samples) — "
                              "report-only, never a confident verdict",
                    "evidence": {}, "vantage": VANTAGE, "error": "",
                    "reply": (f"Watching {name} ({url.strip()}). "
                              f"No verdict yet — the baseline needs 30 "
                              f"probes first, so early answers stay honest.")}
        if action == "unwatch":
            if not name:
                return {"ok": False, "error": "unwatch needs a name",
                        "reply": "Which service should I stop watching?"}
            if not store.remove_target(name):
                return {"ok": False, "error": f"{name} is not watched",
                        "reply": f"{name} is not on the watchlist."}
            return {"ok": True, "target": name,
                    "reply": f"Stopped watching {name}."}
        if action == "list":
            targets = store.list_targets()
            rows = []
            for target in targets:
                verdict = evaluate_verdict(
                    target.name, store.samples_for(target.name))
                rows.append({"name": target.name, "url": target.url,
                             "kind": target.kind,
                             "critical": target.critical,
                             "state": verdict.state,
                             "samples": verdict.samples})
            if not rows:
                return {"ok": True, "targets": [],
                        "reply": "Nothing is on the watchlist yet."}
            lines = ["Watchlist:"]
            for row in rows:
                flag = " (critical)" if row["critical"] else ""
                lines.append(f"- {row['name']}: {row['state']}"
                             f"{flag} — {row['samples']} probes")
            return {"ok": True, "targets": rows,
                    "reply": "\n".join(lines)}
        if action == "check":
            if not name:
                return {"ok": False, "error": "check needs a name",
                        "reply": "Which service should I check?"}
            target = store.get_target(name)
            if target is None:
                return {"ok": False, "error": f"{name} is not watched",
                        "reply": (f"{name} is not on the watchlist — "
                                  f"watch it first.")}
            result = check_target(store, target, signals=signals)
            result["reply"] = format_watchtower_reply(result)
            return result
        if action == "status":
            if name:
                target = store.get_target(name)
                if target is None:
                    return {"ok": False,
                            "error": f"{name} is not watched",
                            "reply": (f"{name} is not on the watchlist — "
                                      f"watch it first.")}
                return _status_for(store, target)
            targets = store.list_targets()
            if not targets:
                return {"ok": True, "targets": [],
                        "reply": "Nothing is on the watchlist yet."}
            rows = [_status_for(store, t) for t in targets]
            lines = ["Service status:"]
            for row in rows:
                lines.append(f"- {row['target']}: {row['reply']}")
            return {"ok": True, "targets": rows,
                    "reply": "\n".join(lines)}
        return {"ok": False, "error": f"unknown action: {action!r}",
                "reply": ("I can watch, unwatch, list, status or check "
                          "a service.")}
    except Exception as exc:  # noqa: BLE001 — the tool never raises
        return {"ok": False, "error": f"service_watch failed: {exc}",
                "reply": f"Could not do that: {exc}"}


def register(registry: Any) -> None:
    """Attach the ``service_watch`` tool to a registry."""
    context = registry.context

    @registry.register(
        "service_watch",
        description=(
            "Watch an external service the owner depends on and say "
            "whether it is down, from this host's own probes plus "
            "public status-page feeds — Downdetector's baseline-"
            "deviation idea without its crowd. Ask it as 'is Binance "
            "down?' or 'watch X and tell me if it drops'. "
            "action=<watch|unwatch|list|status|check>; "
            "watch needs name=<service name> url=<probe url> "
            "kind=<http|tcp|feed, default http> critical=<true when "
            "the owner trades through it — a critical target going "
            "down pages him once>; status/check take name=<service>. "
            "Verdicts are ok / possible / down / unknown; below 30 "
            "probes the verdict is honestly 'unknown', never a "
            "confident call. Every verdict is labelled single-host "
            "probe + public feed, not crowd reports."
        ),
        capability=Capability.NET_OUT,
    )
    def service_watch_tool(action: str = "status", name: str = "",
                           url: str = "", kind: str = "http",
                           critical: bool = False,
                           signals: list[str] | None = None) -> dict[str, Any]:
        return service_watch(action=action, name=name, url=url,
                             kind=kind, critical=critical,
                             signals=signals, context=context)


# ── Wave 151: watchtower parity composition ─────────────────────────
# One composed query over the watchtower organ exactly (the same
# WatchtowerStore / check_target / evaluate_verdict the brain tool
# drives; no second watchlist, probe or verdict). Validation runs
# before any store/network touch. Every verdict keeps the organ's
# narrow vantage claim and its honest unknown below the baseline.
# No moral/artificial limits: kinds/states are the organ's own,
# page size is the caller's, critical is the owner's flag.

WATCHTOWER_QUERY_ACTIONS = (
    "status", "home", "actions", "kinds", "states", "list",
    "verdict", "samples", "incidents", "health",
    "watch", "unwatch", "check",
)
_WQ_WRITES = ("watch", "unwatch", "check")
_WQ_SOURCE = ("watchtower organ (WatchtowerStore watchlist + probe "
              "samples + incidents; same store service_watch "
              "drives; " + VANTAGE + ")")
_WQ_CATALOGUE = (
    {"name": "status", "action": "status",
     "does": "watchlist health + paged verdicts, or one service "
             "with name="},
    {"name": "list", "action": "list",
     "does": "paged watched services with state/probe counts, "
             "filterable by state/kind/critical"},
    {"name": "verdict", "action": "verdict",
     "does": "is it down? one service judged against its own "
             "baseline, evidence + vantage named"},
    {"name": "samples", "action": "samples",
     "does": "paged probe history for one service, newest first"},
    {"name": "incidents", "action": "incidents",
     "does": "paged incidents, active_only for open ones"},
    {"name": "health", "action": "health",
     "does": "store census: targets, samples, incidents, "
             "last tick, save state"},
    {"name": "watch", "action": "watch",
     "does": "watch a service: name + url, kind http|tcp|feed, "
             "critical pages the owner once when down (POST)"},
    {"name": "unwatch", "action": "unwatch",
     "does": "stop watching a service, samples dropped (POST)"},
    {"name": "check", "action": "check",
     "does": "probe one service now, record the sample, judge "
             "the verdict, maintain its incident (POST)"},
    {"name": "kinds", "action": "kinds",
     "does": "probe kinds: " + "|".join(KINDS)},
    {"name": "states", "action": "states",
     "does": "verdict states: " + "|".join(STATES)
             + f" (unknown below {MIN_SAMPLES} probes)"},
)


def _wq_err(msg, kind="bad_input", action="", **extra):
    return {"ok": False, "action": action, "error": msg,
            "error_kind": kind, "source": _WQ_SOURCE,
            "vantage": VANTAGE, **extra}


def _wq_page(rows, limit, offset):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _wq_row(store, target):
    verdict = evaluate_verdict(target.name,
                               store.samples_for(target.name))
    return {"name": target.name, "url": target.url,
            "kind": target.kind, "critical": target.critical,
            "note": target.note, "added_at": target.added_at,
            "state": verdict.state, "reason": verdict.reason,
            "samples": verdict.samples,
            "evidence": verdict.evidence}


def watchtower_query(action="status", *, limit=20, offset=0,
                     name="", url="", kind="", state="",
                     critical=False, critical_only=False,
                     active_only=False, note="", signals=None,
                     context=None, home=None, store=None,
                     fetcher=None, connector=None):
    """Composed surface over the watchtower organ exactly;
    validation before any store/network touch, no second store.
    Writes are the endpoint's POST-only set. ``store`` injects
    the organ (tests); otherwise it resolves from home/context
    exactly as ``service_watch`` resolves it."""
    import time

    action = str(action or "status").strip().lower()
    if action not in WATCHTOWER_QUERY_ACTIONS:
        return _wq_err(
            f"unknown watchtower action {action!r} — one of "
            f"{', '.join(WATCHTOWER_QUERY_ACTIONS)}", action=action)
    for field, v in (("limit", limit), ("offset", offset)):
        if isinstance(v, bool) or not isinstance(v, int):
            return _wq_err(f"{field} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _wq_err("limit must be >= 1, offset >= 0",
                       action=action)
    for field, v in (("critical", critical),
                     ("critical_only", critical_only),
                     ("active_only", active_only)):
        if not isinstance(v, bool):
            return _wq_err(f"{field} must be a boolean",
                           action=action)
    for field, v in (("name", name), ("url", url), ("kind", kind),
                     ("state", state), ("note", note)):
        if not isinstance(v, str):
            return _wq_err(f"{field} must be a string",
                           action=action)
    if signals is not None and (
            not isinstance(signals, list)
            or not all(isinstance(s, str) for s in signals)):
        return _wq_err("signals must be a list of strings",
                       action=action)
    kind_v = kind.strip().lower()
    if kind_v and kind_v not in KINDS:
        return _wq_err(f"kind must be one of {', '.join(KINDS)}",
                       action=action)
    state_v = state.strip().lower()
    if state_v and state_v not in STATES:
        return _wq_err(f"state must be one of {', '.join(STATES)}",
                       action=action)
    name_v = name.strip()
    url_v = url.strip()
    if action in ("verdict", "samples", "unwatch", "check") \
            and not name_v:
        return _wq_err(f"{action} needs a service name",
                       action=action)
    if action == "watch":
        if not name_v or not url_v:
            return _wq_err("watch needs a name and a url",
                           action=action)
        watch_kind = kind_v or "http"
        if watch_kind in ("http", "feed") and not url_v.startswith(
                ("http://", "https://")):
            return _wq_err(
                f"{watch_kind} url must start http:// or https://",
                action=action)
        if watch_kind == "tcp" and (
                "://" in url_v
                or any(c.isspace() for c in url_v)):
            return _wq_err(
                "tcp url is host[:port], no scheme or spaces",
                action=action)
    base = {"ok": True, "action": action, "source": _WQ_SOURCE,
            "vantage": VANTAGE}
    if action in ("home", "actions", "kinds", "states"):
        rows = [dict(r) for r in _WQ_CATALOGUE]
        page, meta = _wq_page(rows, limit, offset)
        return {**base, "catalogue": page, **meta,
                "actions": list(WATCHTOWER_QUERY_ACTIONS),
                "writes": list(_WQ_WRITES),
                "kinds": list(KINDS), "states": list(STATES),
                "min_samples": MIN_SAMPLES}
    try:
        if store is not None:
            if not hasattr(store, "list_targets"):
                return _wq_err("store must be a WatchtowerStore",
                               action=action)
            organ = store
        elif home is not None:
            organ = WatchtowerStore(_resolve_home(home, context))
        else:
            organ = _store(context)
        if action == "health":
            return {**base, "health": organ.health()}
        if action in ("status", "list"):
            if action == "status" and name_v:
                target = organ.get_target(name_v)
                if target is None:
                    return _wq_err(f"{name_v} is not watched",
                                   kind="not_found", action=action)
                row = _wq_row(organ, target)
                incident = organ.active_incident(name_v)
                return {**base, "target": row,
                        "state": row["state"],
                        "incident": (incident.to_dict()
                                     if incident else None)}
            rows = [_wq_row(organ, t)
                    for t in organ.list_targets()]
            matched = [r for r in rows
                       if (not state_v or r["state"] == state_v)
                       and (not kind_v or r["kind"] == kind_v)
                       and (not critical_only or r["critical"])]
            page, meta = _wq_page(matched, limit, offset)
            out = {**base, "targets": page, **meta,
                   "matched": len(matched),
                   "by_state": {s: sum(1 for r in rows
                                       if r["state"] == s)
                                for s in STATES}}
            if action == "status":
                out["health"] = organ.health()
            return out
        if action == "verdict":
            target = organ.get_target(name_v)
            if target is None:
                return _wq_err(f"{name_v} is not watched",
                               kind="not_found", action=action)
            row = _wq_row(organ, target)
            incident = organ.active_incident(name_v)
            return {**base, "target": row, "state": row["state"],
                    "reason": row["reason"],
                    "evidence": row["evidence"],
                    "samples": row["samples"],
                    "incident": (incident.to_dict()
                                 if incident else None)}
        if action == "samples":
            if organ.get_target(name_v) is None:
                return _wq_err(f"{name_v} is not watched",
                               kind="not_found", action=action)
            rows = [s.to_dict() for s in reversed(
                organ.samples_for(name_v))]
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "name": name_v, "samples": page, **meta}
        if action == "incidents":
            rows = [i.to_dict() for i in organ.list_incidents(
                active_only=active_only)
                if not name_v or i.target == name_v]
            rows.sort(key=lambda r: r.get("since") or 0,
                      reverse=True)
            page, meta = _wq_page(rows, limit, offset)
            return {**base, "incidents": page, **meta}
        if action == "watch":
            target = WatchTarget(
                name=name_v, url=url_v, kind=kind_v or "http",
                critical=critical, added_at=time.time(),
                note=note.strip())
            if not organ.add_target(target):
                return _wq_err(f"{name_v} is already watched",
                               kind="refused", action=action)
            return {**base, "target": _wq_row(organ, target),
                    "state": "unknown",
                    "reason": (f"insufficient baseline "
                               f"(0/{MIN_SAMPLES} samples) — "
                               "report-only, never a confident "
                               "verdict")}
        if action == "unwatch":
            if not organ.remove_target(name_v):
                return _wq_err(f"{name_v} is not watched",
                               kind="not_found", action=action)
            return {**base, "removed": True, "name": name_v}
        if action == "check":
            target = organ.get_target(name_v)
            if target is None:
                return _wq_err(f"{name_v} is not watched",
                               kind="not_found", action=action)
            result = check_target(organ, target, signals=signals,
                                  fetcher=fetcher,
                                  connector=connector)
            if not result.get("ok"):
                return _wq_err(
                    str(result.get("error")
                        or "check failed"),
                    kind="upstream", action=action,
                    result=result)
            return {**base, **result,
                    "samples": len(organ.samples_for(name_v))}
    except Exception as exc:  # noqa: BLE001 — honest upstream
        return _wq_err(f"{type(exc).__name__}: {exc}",
                       kind="upstream", action=action)
    return _wq_err(f"unhandled watchtower action {action!r}",
                   kind="upstream", action=action)


def format_watchtower_query(out):
    """Plain-words rendering for TG/WA parity — names only what
    the query actually returned, vantage always carried."""
    if not out.get("ok"):
        return f"Watchtower: {out.get('error') or 'failed'}"
    action = out.get("action")
    if action in ("home", "actions", "kinds", "states"):
        lines = ["Watchtower — is it down, judged from here:"]
        lines += [f"• {row['name']}: {row['does']}"
                  for row in out.get("catalogue") or []]
        lines.append(f"[{VANTAGE}]")
        return "\n".join(lines)
    if action in ("status", "list") and "targets" in out:
        rows = out.get("targets") or []
        if not rows:
            return ("Nothing is on the watchlist yet.\n"
                    f"[{VANTAGE}]")
        lines = [f"• {r['name']}: {r['state']}"
                 + (" (critical)" if r.get("critical") else "")
                 + f" — {r['samples']} probes"
                 for r in rows]
        if out.get("has_more"):
            lines.append("… more — ask for the next page")
        lines.append(f"[{VANTAGE}]")
        return "\n".join(lines)
    if action in ("status", "verdict", "watch", "check"):
        target = out.get("target") or {}
        if isinstance(target, dict):
            name = target.get("name") or ""
            state = out.get("state") or target.get(
                "state", "unknown")
        else:  # check result carries the target name as a string
            name = str(target)
            state = out.get("state", "unknown")
        lines = [f"{name}: {state}."]
        reason = out.get("reason") or target.get("reason")
        if reason:
            lines.append(str(reason))
        if out.get("incident"):
            lines.append("Incident open since "
                         f"{out['incident'].get('since')}.")
        lines.append(f"[{VANTAGE}]")
        return "\n".join(lines)
    if action == "samples":
        rows = out.get("samples") or []
        if not rows:
            return f"No probes recorded for {out.get('name')} yet."
        return "\n".join(
            f"• {'ok' if r.get('ok') else 'failed'}"
            + (f" {r['latency_ms']:.0f}ms"
               if r.get("latency_ms") is not None else "")
            + (f" — {r['error']}" if r.get("error") else "")
            for r in rows)
    if action == "incidents":
        rows = out.get("incidents") or []
        if not rows:
            return "No incidents recorded."
        return "\n".join(
            f"• {r.get('target')}: {r.get('state')}"
            + (" (open)" if not r.get("resolved_at")
               else " (resolved)")
            for r in rows)
    if action == "health":
        health = out.get("health") or {}
        return (f"Watchtower: {health.get('targets', 0)} "
                f"service(s), {health.get('samples', 0)} probes, "
                f"{health.get('active_incidents', 0)} open "
                f"incident(s). [{VANTAGE}]")
    if action == "unwatch":
        return f"Stopped watching {out.get('name')}."
    return "Watchtower done."
