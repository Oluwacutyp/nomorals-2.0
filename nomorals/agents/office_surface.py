"""3D office surface: first-person floor + live receipt feed binding.

Slice 2 over :mod:`nomorals.agents.office_truth` (log646/651/653).
The truth layer derives desk state from receipts; this layer binds a
live feed (board log / GitHub receipts) into desk inputs and renders
the floor a person walks: glass rooms, a desk per agent, approach to
inspect.  Truth-first rules are structural, not cosmetic:

* The feed can only *supply evidence*.  An asserted ``busy`` with no
  receipt stays ``fake_activity``; a relayed receipt names its
  relayer separately and never makes the relayer the performer;
  events for agents off the roster are named findings, never new
  desks invented by the feed.
* Animation is copied from the truth layer (``animated`` only for
  proven ``working``) into scene pose and HTML class; this layer
  cannot animate a desk the truth layer left still.
* ``unknown``/``stale``/``idle``/``fake_activity`` render named and
  still.  Absent evidence is never rendered as presence.

Pure stdlib, caller clock, no I/O.  Garbage is ``bad_input`` naming
the field without echoing its value; secret-shaped text is refused
the same way (via the truth layer's validation on every desk).
"""
from __future__ import annotations

import hashlib
import html
import math
from typing import Any, Mapping, Sequence

from nomorals.agents.office_truth import (
    OfficeTruthError, floor_layout, inspect_desk)

__all__ = ["bind_feed", "office_scene", "walk_to",
           "render_office_html", "live_office", "FEED_SOURCES"]

FEED_SOURCES = ("board", "github")
_MAX_EVENTS = 512
_EVENT_FIELDS = {"agent_id", "source", "kind", "at_s", "performer",
                 "relayed_by", "head_sha", "evidence_hash", "note",
                 "claim_title", "claim_head_sha", "claimed_at_s",
                 "board_log", "asserted_status"}


def _bad(field: str, why: str) -> OfficeTruthError:
    return OfficeTruthError("bad_input", f"{field}: {why}")


def _seq(value: Any, field: str, cap: int) -> list:
    if isinstance(value, (str, bytes, Mapping)) \
            or not isinstance(value, Sequence):
        raise _bad(field, "must be a sequence")
    if len(value) > cap:
        raise _bad(field, "too many entries")
    return list(value)


def bind_feed(roster: Any, events: Any) -> dict:
    """Bind board/GitHub receipt events onto a fixed desk roster.

    Returns desk inputs for :func:`floor_layout` plus named feed
    findings.  Latest receipt per agent wins (ties: higher board
    log); latest claim fields win independently.  An event with no
    verified ``performer`` contributes no receipt -- asserted busy
    alone can never manufacture proof.
    """
    desks: dict[str, dict] = {}
    order: list[str] = []
    for entry in _seq(roster, "roster", 64):
        if isinstance(entry, str):
            entry = {"agent_id": entry}
        if not isinstance(entry, Mapping) \
                or set(entry) - {"agent_id", "label"}:
            raise _bad("roster", "entries are agent_id/label mappings")
        agent = entry.get("agent_id")
        if not isinstance(agent, str) or not agent.strip():
            raise _bad("roster.agent_id", "must be a non-empty string")
        agent = agent.strip()
        if agent in desks:
            raise _bad("roster", "duplicate agent_id")
        desks[agent] = {"agent_id": agent,
                        "label": entry.get("label") or agent,
                        "asserted_status": None, "claim": None,
                        "receipt": None}
        order.append(agent)
    if not order:
        raise _bad("roster", "must not be empty")
    findings: list[dict] = []
    best: dict[str, tuple] = {}
    for event in _seq(events, "events", _MAX_EVENTS):
        if not isinstance(event, Mapping):
            raise _bad("events", "entries must be mappings")
        if set(event) - _EVENT_FIELDS:
            raise _bad("events", "unknown field")
        agent = event.get("agent_id")
        if not isinstance(agent, str) or not agent.strip():
            raise _bad("events.agent_id", "must be a non-empty string")
        agent = agent.strip()
        if event.get("source") not in FEED_SOURCES:
            raise _bad("events.source", "must be board or github")
        if agent not in desks:
            findings.append({"agent_id": agent,
                             "finding": "unknown_agent"})
            continue
        desk = desks[agent]
        if event.get("asserted_status") is not None:
            desk["asserted_status"] = event["asserted_status"]
        if event.get("claim_title") is not None:
            desk["claim"] = {
                "title": event["claim_title"],
                "head_sha": event.get("claim_head_sha"),
                "claimed_at_s": event.get("claimed_at_s"),
                "board_log": event.get("board_log")}
        if event.get("kind") is None:
            continue
        if not event.get("performer"):
            findings.append({"agent_id": agent,
                             "finding": "receipt_without_performer"})
            continue
        at = event.get("at_s")
        if isinstance(at, bool) or not isinstance(at, (int, float)) \
                or not math.isfinite(at):
            raise _bad("events.at_s", "must be a finite number")
        key = (float(at), event.get("board_log") or 0)
        if agent in best and key < best[agent]:
            findings.append({"agent_id": agent,
                             "finding": "superseded_receipt"})
            continue
        best[agent] = key
        desk["receipt"] = {
            "kind": event["kind"], "at_s": at,
            "performer": event["performer"],
            "relayed_by": event.get("relayed_by"),
            "head_sha": event.get("head_sha"),
            "evidence_hash": event.get("evidence_hash"),
            "note": event.get("note")}
        if desk["claim"] is None and event.get("board_log") is not None \
                and event.get("claim_title") is None:
            findings.append({"agent_id": agent,
                             "finding": "receipt_without_claim"})
    return {"desks": [desks[a] for a in order],
            "feed_findings": findings}


def _floor(floor: Any) -> dict:
    if not isinstance(floor, Mapping) \
            or floor.get("verdict") != "floor_ready" \
            or not isinstance(floor.get("rooms"), list):
        raise _bad("floor", "must be a floor_layout result")
    return floor


def office_scene(floor: Any, *, viewpoint: Any = None) -> dict:
    """First-person scene graph over a laid-out floor.

    Camera defaults to the corridor origin facing the rooms; each
    room gets distance/bearing from the camera, a desk pose whose
    ``animated`` is copied from the truth layer, and the nearest
    desk inside inspect radius (or a named ``none_in_range``).
    """
    floor = _floor(floor)
    cam = {"x": -1.0, "y": 0.0, "z": 1.6, "yaw_deg": 0.0}
    if viewpoint is not None:
        if not isinstance(viewpoint, Mapping) \
                or set(viewpoint) - set(cam):
            raise _bad("viewpoint", "unknown field")
        for key, value in viewpoint.items():
            if isinstance(value, bool) \
                    or not isinstance(value, (int, float)) \
                    or not math.isfinite(value):
                raise _bad(f"viewpoint.{key}", "must be finite")
            cam[key] = float(value)
    rooms = []
    for room in floor["rooms"]:
        pos = room["position"]
        dx, dy = pos["x"] - cam["x"], pos["y"] - cam["y"]
        dist = math.hypot(dx, dy)
        bearing = math.degrees(math.atan2(dy, dx)) - cam["yaw_deg"]
        rooms.append({
            "agent_id": room["agent_id"], "label": room["label"],
            "room": room["room"], "state": room["state"],
            "animated": room["animated"] is True
            and room["state"] == "working",
            "position": pos, "distance": round(dist, 3),
            "bearing_deg": round(bearing, 1),
            "visible": abs(bearing) <= 90,
            "findings": list(room["findings"])})
    rooms.sort(key=lambda r: (r["distance"], r["agent_id"]))
    near = [r for r in rooms if r["distance"] <= 2.5 and r["visible"]]
    return {"verdict": "scene_ready", "camera": cam, "rooms": rooms,
            "animated_desks": [r["agent_id"] for r in rooms
                               if r["animated"]],
            "inspect_target": near[0]["agent_id"] if near else None,
            "inspect_finding": None if near else "none_in_range",
            "floor_hash": floor.get("floor_hash")}


def walk_to(floor: Any, agent_id: Any) -> dict:
    """Walk path corridor -> glass door -> desk, then inspect read."""
    floor = _floor(floor)
    card = inspect_desk(floor, agent_id)
    if card.get("findings") == ["no_such_desk"]:
        return {**card, "path": [], "distance": None}
    pos = card["position"]
    path = [{"x": -1, "y": pos["y"], "at": "corridor"},
            {"x": pos["x"], "y": pos["y"], "at": f"door:{card['room']}"},
            {"x": pos["x"], "y": pos["y"], "at": f"desk:{agent_id}"}]
    return {**card, "path": path,
            "distance": round(abs(pos["x"] + 1) + abs(pos["y"]), 3)}


_STATE_LABEL = {"working": "working (proven)", "idle": "idle",
                "stale": "stale", "unknown": "unknown — no evidence",
                "fake_activity": "fake activity — asserted, unproven",
                "performer_mismatch": "performer mismatch",
                "head_mismatch": "head mismatch",
                "future_receipt": "future receipt"}


def render_office_html(floor: Any, *, viewpoint: Any = None) -> str:
    """Escaped standalone HTML floor; animated class = proven only."""
    scene = office_scene(floor, viewpoint=viewpoint)
    cards = []
    for room in scene["rooms"]:
        cls = "desk animated" if room["animated"] else "desk still"
        findings = ", ".join(room["findings"]) or "none"
        cards.append(
            f'<section class="{cls}" data-agent="'
            f'{html.escape(room["agent_id"], quote=True)}">'
            f'<h2>{html.escape(room["label"])}</h2>'
            f'<p class="room">{html.escape(room["room"])} · '
            f'{room["distance"]}m · {room["bearing_deg"]}°</p>'
            f'<p class="state">{html.escape(_STATE_LABEL.get(room["state"], room["state"]))}</p>'
            f'<p class="findings">findings: {html.escape(findings)}</p>'
            f'</section>')
    target = scene["inspect_target"] or scene["inspect_finding"]
    return (
        "<!doctype html><html><head><meta charset=utf-8>"
        "<title>Devon office — truth floor</title><style>"
        "body{font-family:system-ui;background:#0b1220;color:#e5edf7}"
        ".floor{display:grid;grid-template-columns:repeat(auto-fit,"
        "minmax(220px,1fr));gap:12px}.desk{border:1px solid #7dd3fc55;"
        "border-radius:16px;padding:14px;background:#ffffff10;"
        "backdrop-filter:blur(6px)}.animated{outline:2px solid #34d399;"
        "animation:pulse 1.6s infinite}.still{opacity:.75}"
        "@keyframes pulse{50%{outline-offset:4px}}</style></head><body>"
        "<h1>Devon office</h1>"
        f"<p>inspect target: {html.escape(str(target))} · animated "
        "only with claim + fresh receipt + verified performer</p>"
        f'<main class="floor">{"".join(cards)}</main>'
        "</body></html>")


def live_office(roster: Any, events: Any, *, now_s: float,
                stale_after_s: float = 900,
                viewpoint: Any = None) -> dict:
    """Feed -> floor -> scene -> HTML, one deterministic packet."""
    bound = bind_feed(roster, events)
    floor = floor_layout(bound["desks"], now_s=now_s,
                         stale_after_s=stale_after_s)
    page = render_office_html(floor, viewpoint=viewpoint)
    return {"verdict": "office_ready", "floor": floor,
            "scene": office_scene(floor, viewpoint=viewpoint),
            "feed_findings": bound["feed_findings"],
            "html": page,
            "html_hash": hashlib.sha256(page.encode()).hexdigest()}
