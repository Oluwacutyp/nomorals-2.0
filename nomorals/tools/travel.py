"""travel — the whole travel organ as an agent tool.

Devon drives price watchers, itineraries, visa answers, airport
data and white-label clients through her own tool loop instead of
only through chat handlers.  One tool, action-dispatched, over
:mod:`nomorals.travel.control`: the organ owns watchers, trips,
visa, airports and clients; this module is only the surface.

Prices are advisory — a fare check that finds no provider says so
instead of inventing a price.  Visa answers come from the curated
table only; an unknown route stays unknown, never guessed.  Group
trips live in the ``gtrip`` tool (group-scoped state, needs a
group key); live flight tracking stays on ``flight_track``.
"""

from __future__ import annotations

from typing import Any

from ..core.errors import ToolError

__all__ = ["register", "travel_query", "format_travel_query"]

_QUERY_ACTIONS = ("status", "home", "visa", "airport", "airports",
                  "watches", "trips", "clients", "templates",
                  "watch", "unwatch", "check", "history",
                  "forecast", "grid", "trip", "client")

def _page(rows, limit, offset):
    chunk = rows[offset:offset + limit]
    return {"rows": chunk, "count": len(chunk), "total": len(rows),
            "has_more": offset + len(chunk) < len(rows),
            "limit": limit, "offset": offset}

def travel_query(action="status", *, sub="", origin="",
                 destination="", passport="", code="", id="",
                 date="", days="", text="", name="", kind="",
                 limit=10, offset=0, runner=None, paths=None,
                 group=None):
    """Composed travel surface over control_travel — same organ,
    stores and honesty: prices advisory, visa curated-only unknown
    stays unknown, airports never guessed. Validation before any
    store/network touch; status/home touch nothing. Group trips
    stay on gtrip chat (group-scoped state)."""
    import datetime as _dt
    import re as _re
    action = (action or "status").lower().strip()
    sub = (sub or "").lower().strip()
    origin = (origin or "").strip().upper()
    destination = (destination or "").strip().upper()
    passport = (passport or "").strip().upper()
    code = (code or "").strip().upper()
    ident = str(id or "").strip()
    date = (date or "").strip()
    def bad(msg):
        return {"ok": False, "action": action,
                "error_kind": "bad_input", "error": msg,
                "source": "Devon travel organ (control_travel)"}
    if action not in _QUERY_ACTIONS:
        return bad(f"unknown travel action {action!r} — "
                   + " | ".join(_QUERY_ACTIONS))
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or not 1 <= limit <= 100:
        return bad("limit must be an integer 1-100")
    if isinstance(offset, bool) or not isinstance(offset, int) \
            or offset < 0:
        return bad("offset must be a non-negative integer")
    if days not in ("", None):
        if isinstance(days, bool) or not str(days).isdigit() \
                or not 1 <= int(days) <= 366:
            return bad("days must be an integer 1-366")
    def _code_ok(v, lo=2, hi=3):
        return lo <= len(v) <= hi and v.isalpha()
    def _date_ok(v):
        try:
            _dt.date.fromisoformat(v); return True
        except ValueError:
            return False
    # Build + validate the control tail before touching the organ.
    if action in ("status", "home"):
        tail = ""
    elif action == "visa":
        if ident:
            if not _code_ok(passport, 2, 2):
                return bad("travel visa for a trip needs passport= (ISO2)")
            tail = f"visa {ident} {passport}"
        else:
            if not (_code_ok(origin, 2, 2)
                    and _code_ok(destination, 2, 2)
                    and _code_ok(passport, 2, 2)):
                return bad("travel visa needs origin=, destination= "
                           "and passport= (ISO2 codes)")
            tail = f"visa {origin} {destination} {passport}"
    elif action == "airport":
        if not _code_ok(code, 3, 3):
            return bad("travel airport needs code= (3-letter IATA)")
        tail = f"airports {code}"
    elif action == "airports":
        tail = "airports refresh" if sub == "refresh" else "airports"
        if sub not in ("", "status", "refresh"):
            return bad("travel airports sub must be status | refresh")
    elif action == "watches":
        tail = "watches"
    elif action == "trips":
        tail = "trip list"
    elif action == "clients":
        tail = "client list"
    elif action == "templates":
        tail = "client templates"
    elif action == "watch":
        if not (_code_ok(origin, 3, 3)
                and _code_ok(destination, 3, 3) and _date_ok(date)):
            return bad("travel watch needs origin=, destination= "
                       "(IATA) and date= (YYYY-MM-DD)")
        tail = f"watch add {origin} {destination} {date}"
    elif action == "grid":
        if not (_code_ok(origin, 3, 3)
                and _code_ok(destination, 3, 3) and _date_ok(date)):
            return bad("travel grid needs origin=, destination= "
                       "(IATA) and date= (YYYY-MM-DD)")
        tail = f"grid {origin} {destination} {date} {days or ''}".strip()
    elif action in ("unwatch", "history", "forecast"):
        if not ident or not _re.fullmatch(r"[A-Za-z0-9_-]+", ident):
            return bad(f"travel {action} needs id=")
        tail = f"{action} {ident} {days or ''}".strip() \
            if action == "history" else f"{action} {ident}"
    elif action == "check":
        if ident and not _re.fullmatch(r"[A-Za-z0-9_-]+", ident):
            return bad("travel check id= is malformed")
        tail = f"check {ident}".strip()
    elif action == "trip":
        if sub == "add":
            if not (text or "").strip():
                return bad("travel trip add needs text=")
            tail = f"trip add {text.strip()}"
        elif sub in ("", "show", "status", "timeline", "conflicts",
                     "packing", "ics", "docs", "delete"):
            if not ident:
                return bad("travel trip needs id= (or sub=add text=)")
            tail = f"trip {ident}" if sub in ("", "show") \
                else f"trip {sub} {ident}"
        else:
            return bad("travel trip sub must be add | show | status | "
                       "timeline | conflicts | packing | ics | docs | delete")
    else:  # client
        if sub == "create":
            tail = f"client create {(name or 'Unnamed').strip()}"
        elif sub == "template":
            tail = f"client template {(kind or 'airline').strip()} " \
                   f"{(name or '').strip()}".strip()
        elif sub in ("spend", "onboard", "stats", "docs"):
            if not ident:
                return bad(f"travel client {sub} needs id=")
            tail = f"client {sub} {ident}"
        else:
            return bad("travel client sub must be create | template | "
                       "spend | onboard | stats | docs")
    base = {"ok": True, "action": action,
            "source": "Devon travel organ (control_travel)",
            "advisory": "prices advisory, never invented; visa "
                        "curated-table only, unknown stays unknown; "
                        "airports never guessed"}
    if action in ("status", "home") and runner is None and not paths:
        # No-store catalogue: naming the surface touches no store.
        return {**base, "actions": list(_QUERY_ACTIONS),
                "group_state": "group trips stay on gtrip chat "
                               "(group-scoped state)"}
    try:
        run = runner
        if run is None:
            from ..travel.control import control_travel
            def run(t):
                return control_travel(t, group=group, paths=paths)
        text_out = str(run(tail) or "")
    except Exception as exc:  # noqa: BLE001 - named upstream
        return {**base, "ok": False, "error_kind": "upstream",
                "error": str(exc)[:400]}
    lines = [ln for ln in text_out.splitlines() if ln.strip()]
    page = _page(lines, limit, offset)
    out = {**base, "text": text_out, "lines": page}
    low = text_out.lower()
    if action == "visa" and ("unknown" in low or "no trip" in low):
        out.update(ok=False, error_kind="not_found",
                   error=text_out[:400])
    elif action == "airport" and "does not know" in low:
        out.update(ok=False, error_kind="not_found",
                   error=text_out[:400])
    return out

def format_travel_query(out):
    """Plain-words rendering for TG/WA parity."""
    if out.get("action") in ("status", "home") and out.get("actions"):
        return ("Travel: " + " | ".join(out["actions"])
                + f"\n{out['advisory']}")
    page = out.get("lines") or {}
    rows = page.get("rows") or []
    if rows:
        head = f"travel {out.get('action')} ({page.get('count')} of {page.get('total')}):"
        return "\n".join([head, *rows])
    return str(out.get("error") or out.get("text") or "travel failed")


def register(registry: Any) -> None:
    @registry.register(
        "travel",
        description=(
            "Travel organ: price watchers, itineraries, visa, "
            "airports, white-label clients. action: status | watch "
            "(add|watches|unwatch|check|history|forecast|grid) | "
            "trip (list|show|add|status|timeline|conflicts|packing|"
            "ics|docs|delete) | visa | airports (status|lookup|"
            "refresh) | client (list|create|ask|knowledge|spend|"
            "onboard|templates|template|escalate) | gtrip (needs "
            "group=<platform:chat_id>). Prices are advisory; visa "
            "answers come from the curated table only."
        ),
        capability="travel.manage",
        parameters={
            "action": "str — status|watch|trip|visa|airports|client|gtrip",
            "sub": "str — sub-verb",
            "origin": "str — origin airport/country",
            "destination": "str — destination airport/country",
            "passport": "str — passport country (visa)",
            "group": "str — platform:chat_id (gtrip)",
            "id": "str — trip/watch/client id",
            "trip_id": "str — trip id",
            "tail": "str — free-text tail",
            "code": "str — airport code",
            "date": "str — travel date",
            "days": "int — day count",
            "kind": "str — kind",
            "name": "str — name",
            "notify_on": "str — notify trigger",
            "question": "str — question",
            "target_kobo": "int — target price kobo",
            "text": "str — text",
            "threshold_pct": "number — threshold percent",
            "title": "str — title",
        },
        annotations={"destructive": False, "idempotent": False,
                     "read_only": False, "open_world": True},
        examples=[
            "travel(action=\"watch\", sub=\"add\", origin=\"LOS\", "
            "destination=\"LHR\", date=\"2027-01-15\")",
            "travel(action=\"trip\", sub=\"list\")",
            "travel(action=\"visa\", origin=\"NG\", destination=\"GH\", "
            "passport=\"NG\")",
            "travel(action=\"airports\", sub=\"lookup\", code=\"LOS\")",
        ],
    )
    def travel(action: str = "status", **kw: Any) -> str:
        from ..travel.control import control_travel

        verb = (action or "status").lower()
        paths = {}
        for key in ("watchers", "trips", "clients"):
            if kw.get(key):
                paths[key] = str(kw[key])
        group = str(kw.get("group", "") or "") or None

        def run(tail: str) -> str:
            return control_travel(tail, group=group, paths=paths)

        if verb == "status":
            return run("")
        if verb == "watch":
            sub = str(kw.get("sub", "") or "").lower()
            if sub == "add":
                origin = str(kw.get("origin", "") or "")
                dest = str(kw.get("destination", "") or "")
                date = str(kw.get("date", "") or "")
                if not origin or not dest or not date:
                    raise ToolError(
                        "travel watch add needs origin=, destination= "
                        "and date= (YYYY-MM-DD)")
                tail = f"watch add {origin} {dest} {date}"
                if kw.get("target_kobo"):
                    tail += f" target {kw['target_kobo']}"
                if kw.get("threshold_pct"):
                    tail += f" threshold {kw['threshold_pct']}"
                if kw.get("notify_on"):
                    tail += f" notify {kw['notify_on']}"
                return run(tail)
            if sub == "watches":
                return run("watches")
            if sub == "unwatch":
                if not kw.get("id"):
                    raise ToolError("travel watch unwatch needs id=")
                return run(f"unwatch {kw['id']}")
            if sub == "check":
                return run(f"check {kw.get('id', '')}".strip())
            if sub == "history":
                if not kw.get("id"):
                    raise ToolError("travel watch history needs id=")
                return run(f"history {kw['id']} {kw.get('days', '')}"
                           .strip())
            if sub == "forecast":
                if not kw.get("id"):
                    raise ToolError("travel watch forecast needs id=")
                return run(f"forecast {kw['id']}")
            if sub == "grid":
                origin = str(kw.get("origin", "") or "")
                dest = str(kw.get("destination", "") or "")
                date = str(kw.get("date", "") or "")
                if not origin or not dest or not date:
                    raise ToolError(
                        "travel watch grid needs origin=, destination= "
                        "and date=")
                return run(f"grid {origin} {dest} {date} "
                           f"{kw.get('days', '')}".strip())
            raise ToolError(
                "travel watch sub must be add | watches | unwatch | "
                "check | history | forecast | grid")
        if verb == "trip":
            sub = str(kw.get("sub", "") or "").lower()
            tid = str(kw.get("id", "") or "")
            if sub == "list":
                return run("trip list")
            if sub == "add":
                text = str(kw.get("text", "") or "")
                if not text:
                    raise ToolError("travel trip add needs text=")
                return run(f"trip add {text}")
            if sub in ("show", "status", "timeline", "conflicts",
                       "packing", "ics", "docs", "delete"):
                if not tid:
                    raise ToolError(f"travel trip {sub} needs id=")
                if sub == "show":
                    return run(f"trip {tid}")
                return run(f"trip {sub} {tid}")
            raise ToolError(
                "travel trip sub must be list | show | add | status | "
                "timeline | conflicts | packing | ics | docs | delete")
        if verb == "visa":
            trip_id = str(kw.get("trip_id", "") or "")
            if trip_id:
                passport = str(kw.get("passport", "") or "")
                if not passport:
                    raise ToolError(
                        "travel visa for a trip needs passport=")
                return run(f"visa {trip_id} {passport}")
            origin = str(kw.get("origin", "") or "")
            dest = str(kw.get("destination", "") or "")
            passport = str(kw.get("passport", "") or "")
            if not origin or not dest or not passport:
                raise ToolError(
                    "travel visa needs origin=, destination= and "
                    "passport= (ISO codes)")
            return run(f"visa {origin} {dest} {passport}")
        if verb == "airports":
            sub = str(kw.get("sub", "") or "").lower()
            if sub == "refresh":
                return run("airports refresh")
            if sub == "lookup":
                code = str(kw.get("code", "") or "")
                if not code:
                    raise ToolError("travel airports lookup needs code=")
                return run(f"airports {code}")
            return run("airports")
        if verb == "client":
            sub = str(kw.get("sub", "") or "").lower()
            cid = str(kw.get("id", "") or "")
            if sub == "list":
                return run("client list")
            if sub == "create":
                return run(f"client create {kw.get('name', 'Unnamed')}")
            if sub == "ask":
                if not cid or not kw.get("question"):
                    raise ToolError(
                        "travel client ask needs id= and question=")
                return run(f"client ask {cid} {kw['question']}")
            if sub == "knowledge":
                if not cid or not kw.get("title") \
                        or not kw.get("text"):
                    raise ToolError(
                        "travel client knowledge needs id=, title= "
                        "and text=")
                return run(f"client knowledge {cid} {kw['title']} | "
                           f"{kw['text']}")
            if sub in ("spend", "onboard", "stats", "docs"):
                if not cid:
                    raise ToolError(f"travel client {sub} needs id=")
                return run(f"client {sub} {cid}")
            if sub == "templates":
                return run("client templates")
            if sub == "template":
                kind = str(kw.get("kind", "airline") or "airline")
                return run(f"client template {kind} "
                           f"{kw.get('name', '')}".strip())
            if sub == "escalate":
                if not kw.get("text"):
                    raise ToolError("travel client escalate needs text=")
                return run(f"client escalate {kw['text']}")
            raise ToolError(
                "travel client sub must be list | create | ask | "
                "knowledge | spend | onboard | stats | docs | "
                "templates | template | escalate")
        if verb == "gtrip":
            tail = str(kw.get("tail", "") or "")
            sub = str(kw.get("sub", "") or "")
            full = f"gtrip {sub} {tail}".strip()
            return run(full)
        raise ToolError(
            "unknown travel action " + repr(action) + " — status | "
            "watch | trip | visa | airports | client | gtrip")
