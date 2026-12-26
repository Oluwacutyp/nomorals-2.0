"""Wave 221 parity composition: ``webgame_query``.

The webgames organ (runner/config/counters over
``<home>/data/webgames/state.json``, browser provision, Life Sim
adapter) behind one composed query: status/home/actions/counters
reads (paged, creating nothing), target/amount/slots/maxslots/cap
reads-or-writes, and start/stop/provision writes (POST-only, so a
target handle or a start never rides a query string).  The brain
tool, ``nm webgame`` CLI and ``/webgame`` chat verb delegate to
this same query, legacy plain-words shapes kept.

Validation runs before the runner, the store, the browser or the
network is touched; garbage types, a bare-string value, ``"false"``
truthiness and falsy-zero laundering (amount/slots 0, a negative
cap silently becoming unlimited, an explicit maxslots 0 overridden
by the environment) all refuse by name.  A corrupt state file is
named in status and quarantined by name on the next save, never
silently emptied; a symlinked state path is refused; no
filesystem path is echoed outside the explicit ``home`` read.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from .runner import clean_handle, get_runner

__all__ = ["WEBGAME_QUERY_ACTIONS", "format_webgame_query",
           "run_webgame", "webgame_is_write", "webgame_query"]

WEBGAME_QUERY_ACTIONS = (
    "status", "home", "actions", "counters", "target", "amount",
    "slots", "maxslots", "cap", "start", "stop", "provision")
_WG_ALIASES = {"catalogue": "actions", "catalog": "actions",
               "stats": "counters", "max_slots": "maxslots",
               "daily_cap": "cap"}
_WG_WRITE_ACTIONS = frozenset((
    "target", "amount", "slots", "maxslots", "cap",
    "start", "stop", "provision"))
_WG_SETTERS = ("target", "amount", "slots", "maxslots", "cap")
_WG_SOURCE = (
    "Devon webgames organ (nomorals.webgames — the autonomous "
    "web-game farming runner, Life Sim default; provenance the "
    "owner's own runner config and counters under "
    "data/webgames/state.json, minted accounts never listed)")
_NUMERIC = {"amount": ("amount", 1, "amount needs a number"),
            "slots": ("slots", 1, "slots needs a number 1+"),
            "maxslots": ("max_slots", 0,
                         "maxslots needs a number, 0 = unlimited"),
            "cap": ("daily_cap", 0,
                    "cap needs a number, 0 = unlimited")}


def webgame_is_write(action: Any) -> bool:
    """True when the action can write or start work (POST-only):
    the setters, start, stop and provision.  A setter with no
    value is a read; the endpoint admits that on GET."""
    if not isinstance(action, str):
        return False
    act = action.strip().lower().replace("-", "_")
    return _WG_ALIASES.get(act, act) in _WG_WRITE_ACTIONS


def _home_from_context(context: Any) -> str | None:
    settings = getattr(context, "settings", None) if context else None
    candidates = []
    if settings is not None:
        candidates += [getattr(settings, "home_path", None),
                       getattr(settings, "home", None)]
    if context is not None:
        candidates.append(getattr(context, "home", None))
    for home in candidates:
        if isinstance(home, (str, os.PathLike)) \
                and str(home).strip():
            return os.path.expanduser(os.fspath(home).strip())
    return None


def _resolve_home(context: Any, home: Any = None) -> str:
    """Explicit home, then the context's, then a non-blank
    NM_HOME, then ~/.nomorals — never the cwd (wave 221: chat
    used to fall back to ``.`` and farm from wherever Devon
    happened to be standing)."""
    if isinstance(home, (str, os.PathLike)) and str(home).strip():
        return os.path.expanduser(os.fspath(home).strip())
    from_context = _home_from_context(context)
    if from_context:
        return from_context
    env = (os.environ.get("NM_HOME") or "").strip()
    if env:
        return os.path.expanduser(env)
    return os.path.expanduser("~/.nomorals")


def _wg_err(message: str, kind: str = "bad_input",
            action: str = "", **extra: Any) -> dict[str, Any]:
    out = {"ok": False, "action": action, "error": message,
           "error_kind": kind, "source": _WG_SOURCE, **extra}
    out["reply"] = format_webgame_query(out)
    return out


def _wg_page(rows: list, limit: int, offset: int):
    page = rows[offset:offset + limit]
    return page, {"count": len(page), "total": len(rows),
                  "has_more": offset + len(page) < len(rows)}


def _parse_number(action: str, value: Any) -> int:
    _key, minimum, message = _NUMERIC[action]
    if isinstance(value, bool) or isinstance(value, float) \
            or isinstance(value, (list, tuple, dict)):
        raise ValueError(message)
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        text = value.strip().replace(",", "")
        if not re.fullmatch(r"\+?\d+", text):
            raise ValueError(message)
        number = int(text)
    else:
        raise ValueError(message)
    if number < minimum:
        # 0 amount/slots and a negative cap/maxslots refuse;
        # they never launder to 1 or to unlimited.
        raise ValueError(message)
    return number


def webgame_query(action: str = "status", *, query: str = "",
                  value: Any = None, limit: Any = 20,
                  offset: Any = 0, home: Any = None,
                  context: Any = None) -> dict[str, Any]:
    """Compose the webgames organ exactly.  ``limit``/``offset``
    page every list with count/total/has_more and no repeat or
    skip.  Validation runs before the runner/store/browser is
    touched; reads create nothing; setters with a value and
    start/stop/provision are the writes (POST-only)."""
    if action is not None and not isinstance(action, str):
        return _wg_err("action must be a string")
    raw = str(action or "status").strip().lower().replace("-", "_")
    action = _WG_ALIASES.get(raw, raw)
    if action not in WEBGAME_QUERY_ACTIONS:
        return _wg_err(
            "unknown webgame action — "
            + " | ".join(WEBGAME_QUERY_ACTIONS), action=action)
    for fname, val in (("limit", limit), ("offset", offset)):
        if isinstance(val, bool) or not isinstance(val, int):
            return _wg_err(f"{fname} must be an integer",
                           action=action)
    if limit < 1 or offset < 0:
        return _wg_err("limit must be >= 1 and offset >= 0",
                       action=action)
    if home is not None and (not isinstance(
            home, (str, os.PathLike)) or not str(home).strip()):
        return _wg_err("home must be a non-blank path", action=action)
    if query is not None and not isinstance(query, str):
        return _wg_err("query must be a string", action=action)
    query = query or ""
    if query.strip() and action not in ("actions", "counters"):
        return _wg_err(
            f"query does not belong to webgame {action}",
            action=action)
    if value is not None and action not in _WG_SETTERS:
        return _wg_err(
            f"value does not belong to webgame {action}",
            action=action)
    # Validate the setter value before the runner is touched.
    parsed: Any = None
    if action in _WG_SETTERS and value is not None:
        try:
            if action == "target":
                parsed = clean_handle(value)
            else:
                parsed = _parse_number(action, value)
        except ValueError as exc:
            return _wg_err(str(exc), action=action)
    resolved_home = _resolve_home(context, home)
    needle = query.strip().lower()

    def base(**extra: Any) -> dict[str, Any]:
        out = {"ok": True, "action": action,
               "source": _WG_SOURCE, **extra}
        out["reply"] = format_webgame_query(out)
        return out

    try:
        if action == "home":
            state_file = (Path(resolved_home) / "data" / "webgames"
                          / "state.json")
            return base(
                home=resolved_home,
                home_exists=Path(resolved_home).is_dir(),
                store_name="data/webgames/state.json",
                store_exists=state_file.is_file())
        if action == "actions":
            rows = [{"name": act,
                     "write": act in _WG_WRITE_ACTIONS}
                    for act in WEBGAME_QUERY_ACTIONS
                    if needle in act]
            page, paging = _wg_page(rows, limit, offset)
            return base(catalogue=page, post_only=sorted(
                _WG_WRITE_ACTIONS), **paging)
        runner = get_runner(Path(resolved_home))
        if action == "provision":
            from .driver import ensure_browser

            try:
                ensure_browser()
            except Exception as exc:  # noqa: BLE001 - named, scrubbed
                return _wg_err(
                    "provision failed: the browser could not be "
                    f"provisioned ({type(exc).__name__})",
                    kind="unavailable", action=action)
            return base(provisioned=True)
        if action == "start":
            result = runner.start()
            return base(**result, status=runner.status())
        if action == "stop":
            result = runner.stop()
            if not result.get("state_persisted", True):
                return _wg_err(
                    "stopped, but the webgame state could not "
                    "be written", kind="unavailable",
                    action=action, **result)
            return base(**result, status=runner.status())
        if action in _WG_SETTERS and value is not None:
            key = ("target" if action == "target"
                   else _NUMERIC[action][0])
            before = runner.status()
            status = runner.configure(**{key: parsed})
            extra: dict[str, Any] = {"status": status,
                                     "requested": parsed}
            if action == "target":
                extra["target"] = status["target"]
            elif action == "amount":
                extra["amount"] = status["amount"]
            elif action == "slots":
                extra["slots"] = status["slots"]
                extra["max_slots"] = status["max_slots"]
                extra["clamped"] = status["slots"] != parsed
            elif action == "maxslots":
                extra["max_slots"] = status["max_slots"]
                extra["slots"] = status["slots"]
            elif action == "cap":
                extra["daily_cap"] = status["daily_cap"]
            extra["quarantined"] = status.get("quarantined")
            extra["was_corrupt"] = bool(before.get("state_corrupt"))
            return base(**extra)
        # Reads: status, counters, and setter reads.
        status = runner.status()
        if action == "counters":
            rows = [{"name": name, "value": status[name]}
                    for name in ("created", "gifted", "failed",
                                 "walls", "value", "gifted_today")
                    if needle in name]
            page, paging = _wg_page(rows, limit, offset)
            return base(counters=page, gifted_day=status["gifted_day"],
                        running=status["running"],
                        state_corrupt=status["state_corrupt"],
                        **paging)
        if action in _WG_SETTERS:
            key = {"target": "target", "amount": "amount",
                   "slots": "slots", "maxslots": "max_slots",
                   "cap": "daily_cap"}[action]
            read_out = {key: status[key],
                        "slots": status["slots"],
                        "max_slots": status["max_slots"]}
            return base(**read_out, status=status, read=True)
        return base(status=status, **{
            k: status[k] for k in (
                "running", "slots_running", "target", "amount",
                "slots", "max_slots", "daily_cap", "created",
                "gifted", "failed", "walls", "value",
                "gifted_today", "gifted_day", "generation",
                "state_corrupt", "quarantined")})
    except ValueError as exc:
        # Organ refusals (symlinked state, bad ceiling setting)
        # are refused, with the organ's path-free message.
        return _wg_err(str(exc)[:400] or "webgame refused",
                       kind="refused", action=action)
    except OSError:
        return _wg_err("the webgame state could not be written",
                       kind="unavailable", action=action)
    except Exception:  # noqa: BLE001 - honest report, no echo
        return _wg_err("webgame failed", kind="upstream",
                       action=action)


def format_webgame_query(out: dict[str, Any]) -> str:
    """Plain-words reply for chat/CLI/brain surfaces (legacy
    shapes kept)."""
    if not isinstance(out, dict):
        return "webgame: no result"
    if not out.get("ok"):
        return str(out.get("error") or "webgame failed")
    action = out.get("action", "")
    if action == "status":
        s = out.get("status") or out
        ceiling = ("unlimited" if not s.get("max_slots")
                   else str(s["max_slots"]))
        cap = ("unlimited" if not s.get("daily_cap")
               else f"{s['daily_cap']:,}")
        lines = [
            f"{'running' if s.get('running') else 'idle'} · target "
            f"@{s.get('target')} · {s.get('amount', 0):,} each · "
            f"slots {s.get('slots')} (ceiling {ceiling}) · "
            f"daily cap {cap}",
            f"created {s.get('created', 0)} · gifted "
            f"{s.get('gifted', 0)} · failed {s.get('failed', 0)} · "
            f"walls {s.get('walls', 0)} · moved "
            f"{s.get('value', 0):,}"]
        if s.get("state_corrupt"):
            lines.append(
                "state: damaged — named here and quarantined by "
                "name on the next save, never silently emptied.")
        return "\n".join(lines)
    if action == "home":
        return f"webgame home: {out.get('home')}"
    if action == "actions":
        names = ", ".join(r["name"]
                          for r in out.get("catalogue", []))
        return (f"webgame actions ({out.get('count', 0)} of "
                f"{out.get('total', 0)}): {names}")
    if action == "counters":
        rows = out.get("counters", [])
        if not rows:
            return "no counters match."
        return "\n".join(
            [f"counters ({out.get('total', 0)}):"]
            + [f"  {r['name']}: {r['value']:,}" for r in rows])
    if action == "target":
        if out.get("read"):
            return f"target is {out.get('target')}"
        return f"target set to @{out.get('target')}"
    if action == "amount":
        if out.get("read"):
            return f"amount is {out.get('amount', 0):,}"
        return f"amount set to {out.get('amount', 0):,}"
    if action == "slots":
        if out.get("read"):
            return f"slots is {out.get('slots')}"
        if out.get("clamped"):
            return (f"slots set to {out.get('slots')} (ceiling "
                    f"maxslots={out.get('max_slots')}; /webgame "
                    f"maxslots 0 removes it)")
        return f"slots set to {out.get('slots')}"
    if action == "maxslots":
        if out.get("read"):
            ceiling = out.get("max_slots")
            return ("slot ceiling is "
                    f"{'unlimited' if not ceiling else ceiling}")
        ceiling = out.get("max_slots")
        return ("slot ceiling set to "
                f"{'unlimited' if not ceiling else ceiling}")
    if action == "cap":
        if out.get("read"):
            cap = out.get("daily_cap")
            return f"daily cap is {'unlimited' if not cap else f'{cap:,}'}"
        cap = out.get("daily_cap")
        return f"daily cap set to {'unlimited' if not cap else f'{cap:,}'}"
    if action == "start":
        if out.get("already"):
            return f"already running ({out.get('slots')} slots)"
        return (f"started {out.get('slots')} slot(s) → "
                f"@{out.get('target')}")
    if action == "stop":
        return f"stopped {out.get('slots')} slot(s)"
    if action == "provision":
        return "browser provisioned"
    return "webgame: done"


def run_webgame(context: Any, action: str = "status",
                value: Any = "", *, limit: Any = 100000,
                offset: Any = 0) -> dict[str, Any]:
    """Legacy surface shape: the brain tool and CLI call this;
    it delegates to :func:`webgame_query` and returns the
    legacy dict (status/start/stop/setter keys, ``error`` on
    failure) plus ``reply`` and ``error_kind``.

    Legacy field meanings: an empty ``value`` reads the target
    but is an error for the numeric setters, exactly as the old
    surfaces behaved; a value on status/start/stop/provision is
    refused instead of silently ignored.
    """
    raw = (action.strip().lower().replace("-", "_")
           if isinstance(action, str) else action)
    canonical = _WG_ALIASES.get(raw, raw) if isinstance(
        raw, str) else raw
    if canonical in _WG_SETTERS:
        if value is None or (isinstance(value, str)
                             and not value.strip()):
            if canonical != "target":
                message = _NUMERIC[canonical][2]
                return {"error": message, "error_kind": "bad_input",
                        "reply": message}
            value = None
    elif isinstance(value, str) and not value.strip():
        value = None
    out = webgame_query(action, value=value, limit=limit,
                        offset=offset, context=context)
    if not out.get("ok"):
        return {"error": out.get("error"),
                "error_kind": out.get("error_kind"),
                "reply": out.get("reply")}
    if canonical == "status":
        legacy = dict(out["status"])
    elif canonical == "start":
        legacy = {k: out[k] for k in
                  ("started", "already", "slots", "target",
                   "generation") if k in out}
    elif canonical == "stop":
        legacy = {k: out[k] for k in
                  ("stopped", "slots", "alive") if k in out}
    elif canonical == "provision":
        legacy = {"provisioned": True}
    elif canonical == "target":
        legacy = {"target": out["target"]}
    elif canonical == "amount":
        legacy = {"amount": out["amount"]}
    elif canonical == "slots":
        legacy = {"slots": out["slots"],
                  "max_slots": out["max_slots"]}
    elif canonical == "maxslots":
        legacy = {"max_slots": out["max_slots"],
                  "slots": out["slots"]}
    elif canonical == "cap":
        legacy = {"daily_cap": out["daily_cap"]}
    else:
        legacy = {k: v for k, v in out.items()
                  if k not in ("source", "status")}
    legacy["reply"] = out.get("reply")
    return legacy
