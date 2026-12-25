"""map — Devon Atlas as an agent tool (docs 19+21 M7).

ONE tool with an ``operation`` dispatch — the registry's
multi-op precedent (``decoder_agent``'s action dispatch) over a
single organ.  Every operation returns the MapAgent's TICKET:
the structured result plus the MapReceipt id(s) that evidence
it (doc 21 §6).  The tool owns no map logic: it parses the
operation's parameters and forwards to
:class:`nomorals.agents.map.MapAgent` verbatim, so tool results
and agent results are the same dicts by construction.  The
module is pinned L5 in the layering map because it composes
the L5 agent (the tools.weather / tools.braineval precedent).

    map(operation="find", query="Ilawe")
    map(operation="near", point="7.6211,5.2214")
    map(operation="route", start="Ilawe", end="Ado Ekiti")
    map(operation="view", point="7.6211,5.2214", zoom=13)
    map(operation="overlay", overlay="delivery stops")

Operations: ``packs`` (the verified shelf) · ``find`` /
``near`` (the local gazetteer — local first; federation is
owner policy and off by default) · ``route`` (the local road
graph; a no-route answers with its reason) · ``view`` (a static
map rendered from a local pack, answered with the PNG's file
path; with ``query=`` naming one of the owner's marks and no
``point=``, the mark's view — the basemap centered on it, its
marker drawn) · ``overlays`` (the owner's saved overlay
documents) · ``overlay`` (render one named overlay over its
pack) · ``marks`` (the owner's personal marks, M9).

M9: the owner's marks are first-class places on this plane —
``find`` resolves a mark ahead of the gazetteer, ``route``
accepts a mark label as either endpoint, and ``marks`` lists
them.  Mark CAPTURE is not a tool operation: it is the armed
``/map mark`` chat flow (the M6 posture — the owner's location
moves only through chat-owner surfaces, never agent calls).
"""

from __future__ import annotations

from typing import Any

from ..core.errors import ToolError
from ..core.policy import Capability

_OPERATIONS = ("packs", "find", "near", "route", "view",
               "overlays", "overlay", "marks")

_QUERY_ACTIONS = _OPERATIONS + ("status", "home")

__all__ = ["register", "map_query", "format_map_query"]


def _point(point: str, op: str) -> tuple[float, float]:
    raw = (point or "").strip()
    try:
        nums = [float(v) for v in raw.split(",")]
    except ValueError:
        nums = []
    if len(nums) != 2:
        raise ToolError(
            "map operation " + repr(op) + " needs point= as "
            "\"lat,lon\", got " + repr(point))
    return nums[0], nums[1]


def _page(rows: list, limit: int, offset: int, *,
          probe: bool = False) -> dict[str, Any]:
    chunk = rows[offset:offset + limit]
    if probe:
        has_more = len(rows) > offset + limit
        total = offset + len(chunk)
        return {"rows": chunk, "count": len(chunk), "total": total,
                "total_is_floor": has_more, "has_more": has_more,
                "limit": limit, "offset": offset}
    total = len(rows)
    return {"rows": chunk, "count": len(chunk), "total": total,
            "has_more": offset + len(chunk) < total,
            "limit": limit, "offset": offset}


def map_query(action: str = "status", *, query: str = "",
              point: str = "", start: str = "", end: str = "",
              zoom: int | None = None, overlay: str = "",
              limit: int = 10, offset: int = 0,
              context: Any = None,
              agent: Any = None) -> dict[str, Any]:
    """Composed Atlas surface: structured paged tickets over the
    same MapAgent the brain tool and /map chat call — receipts and
    provenance preserved, unavailable never dressed as success.
    Validation runs before any agent/store touch; status/home
    touch nothing. Mark capture stays on the armed chat flow."""
    import math

    action = (action or "status").lower().strip()
    query, point = (query or "").strip(), (point or "").strip()
    start, end = (start or "").strip(), (end or "").strip()
    overlay = (overlay or "").strip()

    def bad(msg: str) -> dict[str, Any]:
        return {"ok": False, "action": action,
                "error_kind": "bad_input", "error": msg,
                "source": "Devon Atlas (local packs)"}

    if action not in _QUERY_ACTIONS:
        return bad(f"unknown map action {action!r} — "
                   + " | ".join(_QUERY_ACTIONS))
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or not 1 <= limit <= 100:
        return bad("limit must be an integer 1-100")
    if isinstance(offset, bool) or not isinstance(offset, int) \
            or offset < 0:
        return bad("offset must be a non-negative integer")
    if zoom is not None and (isinstance(zoom, bool)
                             or not isinstance(zoom, int)
                             or not 0 <= zoom <= 22):
        return bad("zoom must be an integer 0-22")
    lat = lon = None
    if point:
        try:
            nums = [float(v) for v in point.split(",")]
        except ValueError:
            nums = []
        if len(nums) != 2 or not all(math.isfinite(v) for v in nums) \
                or not -90 <= nums[0] <= 90 \
                or not -180 <= nums[1] <= 180:
            return bad('point must be "lat,lon" within '
                       "lat -90..90, lon -180..180")
        lat, lon = nums
    if action == "find" and not query:
        return bad("map find needs a query (a place name)")
    if action == "near" and lat is None:
        return bad('map near needs point="lat,lon"')
    if action == "route" and not (start and end):
        return bad("map route needs start and end "
                   "(place names, marks, or lat,lon)")
    if action == "view" and lat is None and not query:
        return bad('map view needs point="lat,lon" or query= '
                   "naming one of your marks")
    if action == "overlay" and not overlay:
        return bad("map overlay needs an overlay name")

    base = {"ok": True, "action": action,
            "source": "Devon Atlas (local packs)"}
    if action in ("status", "home"):
        return {**base, "actions": list(_QUERY_ACTIONS),
                "posture": "local first; federation only when "
                           "the owner enables it, provider named "
                           "on the ticket when used",
                "marks": "find resolves your marks first; mark "
                         "capture stays on the armed /map mark "
                         "chat flow, never an agent/endpoint call",
                "receipts": "every ticket carries its MapReceipt "
                            "id(s) as evidence"}

    if agent is None:
        from ..agents.map import MapAgent

        agent = MapAgent(context)
    fetch = offset + limit + 1  # probe row: honest has_more
    try:
        if action == "packs":
            ticket = agent.packs()
        elif action == "find":
            ticket = agent.find(query, limit=fetch)
        elif action == "near":
            ticket = agent.near(lat, lon, limit=fetch)
        elif action == "route":
            ticket = agent.route(start, end)
        elif action == "view":
            if lat is None:
                ticket = agent.view_mark(query, zoom=zoom or None)
            else:
                ticket = agent.view(lat, lon, zoom=zoom or None)
        elif action == "marks":
            ticket = agent.marks()
        elif action == "overlays":
            ticket = agent.overlays()
        else:  # overlay
            ticket = agent.overlay_render(overlay,
                                          zoom=zoom or None)
    except ValueError as exc:
        return bad(str(exc))

    ticket = dict(ticket or {})
    out: dict[str, Any] = {**base, "ticket": ticket}
    row_key = {"packs": "packs", "find": "candidates",
               "near": "candidates", "route": "steps",
               "marks": "marks", "overlays": "overlays"}.get(action)
    if row_key and isinstance(ticket.get(row_key), list):
        page = _page(ticket[row_key], limit, offset,
                     probe=action in ("find", "near"))
        ticket[row_key] = page["rows"]
        out[row_key] = page
    if ticket.get("outcome") != "ok":
        detail = str(ticket.get("detail") or
                     f"map {action} unavailable")
        return {**out, "ok": False, "error_kind": "unavailable",
                "error": detail}
    return out


def format_map_query(out: dict[str, Any]) -> str:
    """Plain-words rendering for TG/WA parity."""
    if not out.get("ok"):
        return str(out.get("error") or "map failed")
    action = out.get("action")
    ticket = out.get("ticket") or {}
    if action in ("status", "home"):
        return ("Atlas: " + " | ".join(out["actions"])
                + f"\n{out['posture']}")
    if action in ("find", "near"):
        page = out["candidates"]
        lines = [f"places ({page['count']} shown"
                 + (", more available" if page["has_more"] else "")
                 + "):"]
        for c in page["rows"]:
            line = f"  {c.get('name')} ({c.get('kind')}) — {c.get('lat')}, {c.get('lon')}"
            if c.get("distance_km") is not None:
                line += f" — {c['distance_km']} km"
            lines.append(line)
        return "\n".join(lines)
    if action == "route":
        page = out["steps"]
        lines = [f"route: {ticket.get('distance_m')} m, "
                 f"~{ticket.get('duration_s')} s "
                 f"({page['count']} of {page['total']} steps)"]
        lines += [f"  {s}" if isinstance(s, str) else
                  f"  {s.get('name') or 'unnamed road'} "
                  f"({s.get('length_m')} m)"
                  for s in page["rows"]]
        return "\n".join(lines)
    if action == "packs":
        page = out["packs"]
        lines = [f"map packs ({page['count']} of {page['total']}):"]
        lines += [f"  {p.get('name') or p.get('dir')}"
                  + (f" — corrupt: {p['corrupt']}"
                     if p.get("corrupt") else "")
                  for p in page["rows"]]
        return "\n".join(lines)
    if action == "marks":
        page = out["marks"]
        if not page["total"]:
            return "no marks yet — capture one with /map mark."
        lines = [f"your marks ({page['count']} of {page['total']}):"]
        lines += [f"  {m['label']} — {m['lat']}, {m['lon']}"
                  for m in page["rows"]]
        return "\n".join(lines)
    if action == "overlays":
        page = out["overlays"]
        lines = [f"overlays ({page['count']} of {page['total']}):"]
        lines += [f"  {o['name']} ({o['feature_count']} features)"
                  for o in page["rows"]]
        return "\n".join(lines)
    if action in ("view", "overlay"):
        return str(ticket.get("image_path") or
                   ticket.get("detail") or "map rendered")
    return str(ticket.get("detail") or action or "")


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "map",
        description=(
            "Devon Atlas — Devon's own local maps, as tickets "
            "with their MapReceipt ids. operation: packs (the "
            "installed, hash-pinned basemap packs + verify "
            "state) | find (place name -> ranked local "
            "gazetteer candidates) | near (point -> named "
            "places with distances) | route (start/end as "
            "place names or lat,lon -> distance, duration "
            "estimate, steps, geometry, over the local road "
            "graph) | view (point -> a rendered PNG, answered "
            "with its file path; query= may name one of the "
            "owner's marks instead) | overlays (the owner's "
            "saved overlay documents) | overlay (overlay= "
            "name -> that overlay rendered over its pack as a "
            "PNG) | marks (the owner's personal marks). Find "
            "resolves the owner's marks first and route accepts "
            "a mark label as an endpoint. Everything is local: "
            "no provider is ever "
            "consulted silently, and an empty local answer is "
            "returned as outcome 'unavailable' with its reason."
        ),
        capability=Capability.FS_READ,
        annotations={"destructive": False, "idempotent": True,
                     "read_only": True, "open_world": False},
        examples=[
            "map(operation=\"find\", query=\"Ilawe\")",
            "map(operation=\"route\", start=\"Ilawe\", "
            "end=\"Ado Ekiti\")",
            "map(operation=\"view\", point=\"7.6211,5.2214\")",
        ],
    )
    def map_tool(operation: str, query: str = "", point: str = "",
                 start: str = "", end: str = "", zoom: int = 0,
                 overlay: str = "") -> dict[str, Any]:
        from ..agents.map import MapAgent

        op = (operation or "").strip().lower()
        if op not in _OPERATIONS:
            raise ToolError(
                "unknown map operation " + repr(operation)
                + " — " + " | ".join(_OPERATIONS))
        agent = MapAgent(context)
        try:
            if op == "packs":
                return agent.packs()
            if op == "find":
                if not (query or "").strip():
                    raise ToolError(
                        "map operation 'find' needs query= (a "
                        "place name)")
                return agent.find(query)
            if op == "near":
                lat, lon = _point(point, op)
                return agent.near(lat, lon)
            if op == "route":
                if not (start or "").strip() \
                        or not (end or "").strip():
                    raise ToolError(
                        "map operation 'route' needs start= and "
                        "end= (place names or lat,lon)")
                return agent.route(start, end)
            if op == "view":
                if not (point or "").strip() \
                        and (query or "").strip():
                    return agent.view_mark(
                        query, zoom=int(zoom) or None)
                lat, lon = _point(point, op)
                return agent.view(lat, lon,
                                  zoom=int(zoom) or None)
            if op == "marks":
                return agent.marks()
            if op == "overlays":
                return agent.overlays()
            # op == "overlay"
            if not (overlay or "").strip():
                raise ToolError(
                    "map operation 'overlay' needs overlay= "
                    "(the overlay's name)")
            return agent.overlay_render(
                overlay, zoom=int(zoom) or None)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
