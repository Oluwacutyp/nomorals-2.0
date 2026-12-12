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

__all__ = ["register"]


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
